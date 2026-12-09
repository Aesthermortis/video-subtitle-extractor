import json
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

ROOT = Path(__file__).resolve().parents[1]
SUBTITLES = ("今天我们开始测试", "字幕识别正常工作")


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
            config_file = workspace / "config/config.json"
            config_file.parent.mkdir()
            settings = {
                "Main": {
                    "HardwareAcceleration": True,
                    "Language": "chinese_cht",
                    "VideoSubFinderDecoder": "OpenCV",
                }
            }

            with (
                chdir(workspace),
                patch.dict(
                    os.environ, {"PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True"}
                ),
            ):
                from backend import main
                from backend.bean.subtitle_area import SubtitleArea
                from backend.tools.constant import VideoSubFinderDecoder
                from backend.tools.process_manager import ProcessManager

                config = main.config
                manager = ProcessManager.instance()
                for setting in (
                    config.mode,
                    config.language,
                    config.hardwareAcceleration,
                    config.videoSubFinderDecoder,
                ):
                    self.addCleanup(setattr, setting, "value", setting.value)
                config.language.value = "chinese_cht"
                config.hardwareAcceleration.value = True
                config.videoSubFinderDecoder.value = VideoSubFinderDecoder.OPENCV
                for mode in ("auto", "fast", "accurate"):
                    with self.subTest(mode=mode):
                        settings["Main"]["Mode"] = mode
                        config_file.write_text(json.dumps(settings), encoding="utf-8")
                        config.mode.value = mode
                        with patch.object(main, "BASE_DIR", str(backend_directory)):
                            extractor = main.SubtitleExtractor(video.as_posix())
                            extractor.sub_area = SubtitleArea(423, 535, 42, 920)
                            extractor.subtitle_output_path = str(
                                workspace / f"{mode}.srt"
                            )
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
                        first, second = subtitles
                        self.assertTrue(
                            first.start < first.end < second.start < second.end
                        )


if __name__ == "__main__":
    unittest.main()
