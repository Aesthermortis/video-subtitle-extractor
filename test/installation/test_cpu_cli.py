import os
import subprocess
import sys
import tempfile
import unittest
from importlib.metadata import distributions
from pathlib import Path

import paddle
import pysrt
from packaging.utils import canonicalize_name

from backend.preferences import save_preferences
from test.test_extraction import ROOT, SUBTITLES, write_av1_fixture


class CpuInstallationTests(unittest.TestCase):
    def test_graphical_distributions_are_absent(self):
        installed = {
            canonicalize_name(distribution.metadata["Name"])
            for distribution in distributions()
        }
        gui_distributions = {
            "darkdetect",
            "je-showinfilemanager",
            "pysidesix-frameless-window",
        }
        unexpected = {
            name
            for name in installed
            if name in gui_distributions
            or name.startswith(("pyside6", "pyqt", "shiboken6"))
        }
        self.assertFalse(unexpected, sorted(unexpected))

    def test_cli_extracts_av1_subtitles_on_cpu(self):
        self.assertFalse(paddle.is_compiled_with_cuda())
        workspace = Path(self.enterContext(tempfile.TemporaryDirectory()))
        video = workspace / "字幕 测试.mp4"
        write_av1_fixture(video)
        save_preferences(
            {
                "Main": {
                    "Language": "chinese_cht",
                    "Mode": "fast",
                    "HardwareAcceleration": False,
                    "ExtractFrequency": 4,
                }
            },
            workspace / "config" / "config.json",
        )
        result = subprocess.run(
            [sys.executable, "-B", "-m", "backend.main"],
            check=False,
            cwd=workspace,
            env={
                **os.environ,
                "PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True",
                "PYTHONIOENCODING": "utf-8",
                "PYTHONPATH": str(ROOT),
            },
            input=f"{video}\n\nn\nn\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=150,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("OCR device: cpu", result.stdout)
        subtitles = pysrt.open(str(video.with_suffix(".srt")), encoding="utf-8")
        self.assertEqual(
            [subtitle.text.replace(" ", "") for subtitle in subtitles], list(SUBTITLES)
        )
        first, second = subtitles
        self.assertTrue(first.start < first.end < second.start < second.end)
        # The fixture has 16 fps and the CLI samples four frames per second.
        for cue, (start_ms, end_ms) in zip(
            subtitles, ((312, 2062), (2438, 4250)), strict=True
        ):
            self.assertAlmostEqual(cue.start.ordinal, start_ms, delta=250)
            self.assertAlmostEqual(cue.end.ordinal, end_ms, delta=250)
