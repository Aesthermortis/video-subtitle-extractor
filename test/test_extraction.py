import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

import imageio_ffmpeg
import paddle
import pysrt
from PIL import Image, ImageDraw, ImageFont

from backend.localization import load_translations
from backend.preferences import save_preferences

ROOT = Path(__file__).resolve().parents[1]
SUBTITLES = ("今天我们开始测试", "字幕识别正常工作")
BLOCK_GUI_IMPORTS = """
import sys

class RejectGuiImports:
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split(".")[0] in {
            "PySide6", "PyQt5", "PyQt6", "shiboken6", "qfluentwidgets",
            "qframelesswindow", "showinfm", "darkdetect", "ui",
        } or fullname in {"backend.config", "backend.tools.theme_listener", "gui"}:
            raise AssertionError(f"Extraction imported {fullname}")

sys.meta_path.insert(0, RejectGuiImports())
"""


def write_av1_fixture(path):
    font = ImageFont.truetype(str(ROOT / "backend/tools/NotoSansCJK-Bold.otf"), 44)
    background = Image.new("RGB", (960, 540), (36, 37, 48))
    frames = [background.tobytes()]
    for subtitle in SUBTITLES:
        image = background.copy()
        ImageDraw.Draw(image).text(
            (480, 475),
            subtitle,
            font=font,
            fill="white",
            anchor="mm",
            stroke_width=2,
            stroke_fill="black",
        )
        frames.append(image.tobytes())

    blank, first, second = frames
    video_bytes = blank * 5 + first * 28 + blank * 6 + second * 29 + blank * 4
    subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            "960x540",
            "-r",
            "16",
            "-i",
            "pipe:0",
            "-c:v",
            "libaom-av1",
            "-cpu-used",
            "8",
            "-pix_fmt",
            "yuv420p",
            str(path),
        ],
        input=video_bytes,
        check=True,
        timeout=30,
    )


class ExtractionTests(unittest.TestCase):
    def test_cli_and_extractor_use_the_same_subtitle_area_class(self):
        with patch.dict(os.environ, {"PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True"}):
            from backend.bean.subtitle_area import SubtitleArea
            from backend.main import SubtitleArea as ExtractorArea

        self.assertIs(ExtractorArea, SubtitleArea)

    def test_extractors_can_be_constructed_with_qt_imports_blocked(self):
        source = (
            BLOCK_GUI_IMPORTS
            + """
from backend.extraction_options import ExtractionOptions
from backend.main import SubtitleExtractor

fast = SubtitleExtractor("fast.mp4", options=ExtractionOptions(mode="fast", language="es", hardware_acceleration=False))
accurate = SubtitleExtractor("accurate.mp4", options=ExtractionOptions(mode="accurate", language="chinese_cht"))
assert fast.hardware_accelerator.paddle_device == "cpu"
assert fast.model_config.DET_MODEL_NAME.endswith("small_det")
assert accurate.model_config.DET_MODEL_NAME.endswith("medium_det")
assert fast.confirm is None and accurate.confirm is None
"""
        )
        result = subprocess.run(
            [sys.executable, "-B", "-c", source],
            check=False,
            cwd=ROOT,
            env={**os.environ, "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True"},
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_cli_reads_preferences_and_reports_failure_with_qt_imports_blocked(self):
        workspace = Path(self.enterContext(tempfile.TemporaryDirectory()))
        preferences = workspace / "config" / "config.json"
        save_preferences({"Window": {"Interface": "es"}}, preferences)
        source = (
            BLOCK_GUI_IMPORTS
            + """
import runpy
runpy.run_module("backend.main", run_name="__main__")
"""
        )
        paths = [str(ROOT)]
        if existing := os.environ.get("PYTHONPATH"):
            paths.append(existing)
        result = subprocess.run(
            [sys.executable, "-B", "-c", source],
            check=False,
            cwd=workspace,
            env={
                **os.environ,
                "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True",
                "PYTHONIOENCODING": "utf-8",
                "PYTHONPATH": os.pathsep.join(paths),
            },
            input=f"{workspace / 'missing.mp4'}\n\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Could not open video:", result.stderr)
        self.assertIn(load_translations("es")["Main"]["InputVideo"], result.stdout)
        self.assertFalse((workspace / "missing.srt").exists())

    @unittest.skipUnless(
        sys.platform == "win32" and os.environ.get("VSE_TEST_CUDA") == "1",
        "requires Windows and VSE_TEST_CUDA=1",
    )
    def test_av1_unicode_subtitles_on_cuda_in_all_modes(self):
        self.assertTrue(paddle.is_compiled_with_cuda())
        self.assertGreater(paddle.device.cuda.device_count(), 0)

        with tempfile.TemporaryDirectory(prefix="vse-test-") as directory:
            workspace = Path(directory)
            backend_directory = workspace / "backend"
            video = workspace / "字幕 测试.mp4"
            write_av1_fixture(video)
            shutil.copytree(
                ROOT / "backend/subfinder/windows",
                backend_directory / "subfinder/windows",
                ignore=shutil.ignore_patterns("*.log"),
            )
            with (
                chdir(workspace),
                patch.dict(
                    os.environ, {"PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True"}
                ),
                patch(
                    "builtins.input", side_effect=AssertionError("Unexpected prompt")
                ),
            ):
                from backend import main
                from backend.bean.subtitle_area import SubtitleArea
                from backend.extraction_options import ExtractionOptions
                from backend.tools.process_manager import ProcessManager

                manager = ProcessManager.instance()
                for mode, select_area in (
                    ("auto", True),
                    ("fast", True),
                    ("accurate", True),
                    ("fast", False),
                ):
                    with self.subTest(mode=mode, select_area=select_area):
                        events = []
                        destination = workspace / f"{mode}-{select_area}.srt"

                        def observe(
                            closed,
                            provisional,
                            *,
                            destination=destination,
                            events=events,
                        ):
                            self.assertFalse(destination.exists())
                            events.append((closed, provisional))

                        with patch.object(main, "BASE_DIR", str(backend_directory)):
                            extractor = main.SubtitleExtractor(
                                video.as_posix(),
                                options=ExtractionOptions(
                                    mode=mode, language="chinese_cht"
                                ),
                                subtitle_listener=observe,
                            )
                            if select_area:
                                extractor.sub_area = SubtitleArea(423, 535, 42, 920)
                            extractor.subtitle_output_path = str(destination)
                            self.assertTrue(extractor.hardware_accelerator.has_cuda())
                            registered = set(manager.processes)
                            try:
                                extractor.run()
                            finally:
                                if extractor.video_cap is not None:
                                    extractor.video_cap.release()
                                for name in set(manager.processes) - registered:
                                    manager.remove_process(name)

                        subtitles = pysrt.open(
                            extractor.subtitle_output_path, encoding="utf-8"
                        )
                        self.assertEqual(
                            [subtitle.text.replace(" ", "") for subtitle in subtitles],
                            list(SUBTITLES),
                        )
                        self.assertTrue(any(provisional for _, provisional in events))
                        self.assertIsNone(events[-1][1])
                        self.assertEqual(
                            [cue for closed, _ in events for cue in closed],
                            [
                                (
                                    subtitle.start.ordinal,
                                    subtitle.end.ordinal,
                                    subtitle.text,
                                )
                                for subtitle in subtitles
                            ],
                        )
                        first, second = subtitles
                        self.assertTrue(
                            first.start < first.end < second.start < second.end
                        )


if __name__ == "__main__":
    unittest.main()
