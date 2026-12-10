import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from queue import Queue
from threading import Thread
from unittest.mock import patch

from PIL import Image, ImageChops

from backend.desktop_preview import PreviewSession
from backend.preferences import load_preferences, save_preferences
from test.test_extraction import ROOT, write_av1_fixture


class DesktopBridgeTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def run_bridge(self, *requests):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "backend.desktop_bridge"],
            cwd=self.directory,
            env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"},
            input="".join(json.dumps(request) + "\n" for request in requests),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
        return result, [json.loads(line) for line in result.stdout.splitlines()]

    def request(self, **request):
        result, replies = self.run_bridge(request)
        self.assertEqual(len(replies), 1, result.stdout)
        return result, replies[0]

    def test_reads_distinct_av1_frames_from_a_unicode_path(self):
        video = self.directory / "字幕 ଭିଡିଓ.mp4"
        write_av1_fixture(video)
        indices = (0, 1, 10, 48, 0)
        result, replies = self.run_bridge(
            {"action": "preview"},
            *(
                {"action": "frame", "path": str(video), "frame": index}
                for index in indices
            ),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(replies), len(indices), result.stdout)
        images = []
        for index, reply in zip(indices, replies, strict=True):
            with self.subTest(frame=index):
                self.assertEqual(reply["type"], "reply")
                frame = reply["value"]
                self.assertEqual(frame["frame"], index)
                self.assertEqual(frame["video"]["name"], video.name)
                self.assertEqual(frame["video"]["frame_count"], 72)
                self.assertIn(frame["video"]["codec"].lower(), ("av1", "av01"))
                with Image.open(io.BytesIO(base64.b64decode(frame["image"]))) as image:
                    self.assertEqual(image.size, (960, 540))
                    images.append(image.copy())

        self.assertIsNotNone(ImageChops.difference(images[0], images[2]).getbbox())
        self.assertIsNotNone(ImageChops.difference(images[2], images[3]).getbbox())
        self.assertIsNone(ImageChops.difference(images[0], images[4]).getbbox())

    def test_preview_reuses_open_video_and_releases_it_on_switch(self):
        first = self.directory / "first.mp4"
        second = self.directory / "second.mp4"
        write_av1_fixture(first)
        second.write_bytes(first.read_bytes())
        import cv2

        session = PreviewSession()
        self.addCleanup(session.close)
        with patch(
            "backend.desktop_preview.cv2.VideoCapture", wraps=cv2.VideoCapture
        ) as opened:
            session.frame(str(first), 0)
            session.frame(str(first), 1)
            session.frame(str(first), 10)
            self.assertEqual(opened.call_count, 1)
            original = session.capture
            assert original is not None
            self.assertEqual(session.dimensions(str(second))["width"], 960)
            self.assertEqual(opened.call_count, 2)
            self.assertTrue(original.isOpened())
            session.frame(str(first), 11)
            self.assertEqual(opened.call_count, 2)
            session.frame(str(second), 0)
            self.assertFalse(original.isOpened())
            session.release(str(second))
            self.assertIsNone(session.capture)

    def test_interface_locale_is_independent_of_subtitle_language(self):
        config = self.directory / "config" / "config.json"
        save_preferences({"Main": {"Language": "chinese_cht"}}, config)

        result, reply = self.request(action="settings")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(reply["value"]["locale"], "en")
        self.assertIn("chinese_cht", reply["value"]["languages"])
        self.assertNotIn("zh-Hant", reply["value"]["languages"])

        result, reply = self.request(action="set_locale", locale="fr-CA")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(reply["value"], "fr-CA")

        result, reply = self.request(action="settings")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(reply["value"]["locale"], "fr-CA")
        self.assertEqual(reply["value"]["options"]["language"], "chinese_cht")

        result, reply = self.request(action="set_locale", locale="../en")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(reply["code"], "localeFailed")
        self.assertEqual(load_preferences(config)["Desktop"]["Locale"], "fr-CA")

    def test_reads_legacy_interface_preferences_as_bcp47_for_desktop(self):
        config = self.directory / "config" / "config.json"
        for legacy, canonical in (
            ("ch", "zh-Hans"),
            ("chinese_cht", "zh-Hant"),
            ("japan", "ja"),
        ):
            with self.subTest(legacy=legacy):
                save_preferences({"Window": {"Interface": legacy}}, config)
                result, reply = self.request(action="settings")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(reply["value"]["locale"], canonical)
        result, _ = self.request(action="set_locale", locale="ja")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(load_preferences(config)["Window"]["Interface"], "japan")
        self.assertEqual(load_preferences(config)["Desktop"]["Locale"], "ja")

    def test_persists_defaults_and_directory_in_existing_preferences(self):
        config = self.directory / "config" / "config.json"
        save_preferences(
            {
                "Main": {"Language": "chinese_cht", "TolerantPixelX": 4},
                "Desktop": {"Locale": "es"},
            },
            config,
        )
        result, reply = self.request(
            action="save_defaults", options={"mode": "accurate", "generate_txt": True}
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(reply["value"]["options"]["mode"], "accurate")
        self.assertIs(reply["value"]["options"]["generate_txt"], True)
        result, reply = self.request(
            action="set_output_directory", directory=str(self.directory)
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(reply["value"]["output_directory"], str(self.directory))
        result, reply = self.request(action="settings")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(reply["value"]["options"]["language"], "chinese_cht")
        self.assertEqual(reply["value"]["options"]["mode"], "accurate")
        self.assertEqual(reply["value"]["locale"], "es")
        self.assertEqual(load_preferences(config)["Main"]["TolerantPixelX"], 4)
        result, reply = self.request(action="set_output_directory", directory=None)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(reply["value"]["output_directory"])

    def test_persisted_options_outside_desktop_do_not_reach_an_extraction(self):
        from backend.desktop_bridge import _extract
        from backend.extraction_options import ExtractionOptions
        from backend.tools.subtitle_extractor_remote_call import (
            SubtitleExtractorRemoteCall,
        )

        legacy = {
            "TolerantPixelX": 4,
            "TolerantPixelY": 5,
            "SubtitleAreaDeviationPixel": 6,
            "WaterarkAreaNum": 2,
            "DebugOcrLoss": True,
            "DebugNoDeleteCache": True,
        }
        preferences = {"Main": {**legacy, "ExtractFrequency": 7, "DropScore": 82}}
        config = self.directory / "config" / "config.json"
        save_preferences(preferences, config)
        result, reply = self.request(action="settings")
        self.assertEqual(result.returncode, 0, result.stderr)
        settings = reply["value"]
        self.assertEqual(settings["options"]["extract_frequency"], 7)
        self.assertEqual(settings["options"]["drop_score"], 82)
        self.assertNotIn("debug_no_delete_cache", settings["options"])
        self.assertNotIn("tolerant_pixel_x", settings["ranges"])

        with (
            patch("backend.desktop_bridge.load_preferences", return_value=preferences),
            patch("backend.desktop_bridge._control_ready"),
            patch.object(SubtitleExtractorRemoteCall, "start") as start,
            patch.object(SubtitleExtractorRemoteCall, "exit_code", 1),
            self.assertRaisesRegex(RuntimeError, "without publishing an SRT"),
        ):
            _extract(
                {"path": "episode.mp4", "options": {"drop_score": 65}},
                io.StringIO(),
            )
        defaults = ExtractionOptions(extract_frequency=7, drop_score=65)
        self.assertEqual(start.call_args.kwargs["options"], defaults)
        self.assertEqual(load_preferences(config), preferences)

    def test_desktop_rejects_an_override_for_an_unexposed_option(self):
        for action, error in (
            ("save_defaults", "settingsFailed"),
            ("extract", "extractionFailed"),
        ):
            with self.subTest(action=action):
                result, reply = self.request(
                    action=action,
                    path="missing.mp4",
                    options={"debug_no_delete_cache": True},
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(reply["code"], error)
                self.assertIn("debug_no_delete_cache", reply["detail"])
        self.assertFalse((self.directory / "config" / "config.json").exists())

    def test_saves_in_place_and_rejects_stale_or_invalid_edits(self):
        from backend.desktop_subtitles import read_review

        source = self.directory / "字幕.srt"
        source.write_text(
            "1\n00:00:01,350 --> 00:00:02,970\n字幕\n\n"
            "2\n00:03:04,560 --> 00:03:07,890\nSecond line\n",
            encoding="utf-8",
        )
        cues = [
            {"start": 1350, "end": 2970, "text": "Título\nLínea dos"},
            {"start": 184560, "end": 187890, "text": "Second line"},
        ]
        request = {
            "action": "save_review",
            "source": str(source),
            "cues": cues,
            "source_digest": read_review(source)["source_digest"],
        }
        result, reply = self.request(**request)
        self.assertEqual(result.returncode, 0, result.stderr)
        digest = reply["value"]
        self.assertEqual(read_review(source), {"source_digest": digest, "cues": cues})
        saved = source.read_bytes()

        result, reply = self.request(**request)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(reply["code"], "saveSubtitlesFailed")
        self.assertIn("SRT changed", reply["detail"])
        result, reply = self.request(
            **{
                **request,
                "source_digest": digest,
                "cues": [{**cues[0], "text": "line\n\nline"}],
            }
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("blank lines", reply["detail"])
        self.assertEqual(source.read_bytes(), saved)
        self.assertEqual(list(self.directory.iterdir()), [source])

    def test_saves_deletions_and_can_restore_them_from_the_document_on_the_next_save(
        self,
    ):
        from backend.desktop_subtitles import read_review, save_review

        source = self.directory / "original.srt"
        source.write_text(
            "1\n00:00:01,000 --> 00:00:02,000\nFirst\n\n"
            "2\n00:00:03,000 --> 00:00:04,000\nSecond\n\n"
            "3\n00:00:05,000 --> 00:00:06,000\nThird\n",
            encoding="utf-8",
        )
        initial = read_review(source)
        edited = [initial["cues"][1], {**initial["cues"][2], "text": "Third, edited"}]
        digest = save_review(source, edited, initial["source_digest"])
        self.assertEqual(read_review(source)["cues"], edited)
        self.assertTrue(source.read_text(encoding="utf-8").startswith("1\n"))
        digest = save_review(source, [], digest)
        self.assertEqual(read_review(source)["cues"], [])
        save_review(source, [initial["cues"][0], *edited], digest)
        self.assertEqual(read_review(source)["cues"], [initial["cues"][0], *edited])

    def test_save_rechecks_the_srt_after_staging_and_keeps_external_changes(self):
        from backend import desktop_subtitles

        source = self.directory / "episode.srt"
        initial = "1\n00:00:01,000 --> 00:00:02,000\nFirst\n"
        source.write_text(initial, encoding="utf-8")
        snapshot = desktop_subtitles.read_review(source)
        external = initial.replace("First", "External edit")

        def change_source(_source, _destination):
            source.write_text(external, encoding="utf-8")

        with (
            patch.object(
                desktop_subtitles.shutil, "copymode", side_effect=change_source
            ),
            self.assertRaisesRegex(ValueError, "SRT changed"),
        ):
            desktop_subtitles.save_review(
                source,
                [{**snapshot["cues"][0], "text": "Manual"}],
                snapshot["source_digest"],
            )
        self.assertEqual(source.read_text(encoding="utf-8"), external)
        self.assertEqual(list(self.directory.iterdir()), [source])

    @unittest.skipUnless(
        sys.platform == "win32" and os.environ.get("VSE_TEST_CUDA") == "1",
        "requires Windows and VSE_TEST_CUDA=1",
    )
    def test_cancellation_after_preparation_does_not_publish_or_leave_a_staged_srt(
        self,
    ):
        source = self.directory / "episode.mp4"
        write_av1_fixture(source)
        destination = source.with_suffix(".srt")
        request = {
            "action": "extract",
            "path": str(source),
            "options": {"mode": "accurate", "language": "chinese_cht"},
            "region": [42, 423, 920, 535],
        }
        with subprocess.Popen(
            [sys.executable, "-B", "-u", "-m", "backend.desktop_bridge"],
            cwd=self.directory,
            env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8"},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
        ) as worker:
            assert worker.stdin is not None and worker.stdout is not None
            stdout = worker.stdout
            lines: Queue[str] = Queue()

            def receive():
                for line in stdout:
                    lines.put(line)
                lines.put("")

            reader = Thread(target=receive, daemon=True)
            reader.start()
            try:
                worker.stdin.write(json.dumps(request) + "\n")
                worker.stdin.flush()
                while True:
                    event = json.loads(lines.get(timeout=40))
                    if event["type"] in ("reply", "error", "prepared"):
                        self.assertEqual(event["type"], "prepared", event)
                        break
                self.assertFalse(destination.exists())
                self.assertTrue(list(self.directory.glob(".vse-*/subtitles.srt")))
                worker.stdin.close()
                replies = [
                    json.loads(line) for line in iter(lambda: lines.get(timeout=15), "")
                ]
                self.assertEqual(
                    replies[-1], {"type": "reply", "value": {"status": "cancelled"}}
                )
                self.assertEqual(worker.wait(timeout=10), 0)
            finally:
                if worker.poll() is None:
                    worker.kill()
                reader.join(timeout=5)

        self.assertFalse(destination.exists())
        self.assertEqual(list(self.directory.glob(".vse-*")), [])

    def test_invalid_video_returns_a_protocol_error_without_diagnostics_on_stdout(self):
        result, replies = self.run_bridge(
            {"action": "preview"},
            {
                "action": "frame",
                "path": str(self.directory / "missing.mp4"),
                "frame": 0,
            },
            {"action": "release", "path": str(self.directory / "missing.mp4")},
        )
        self.assertEqual(result.returncode, 0)
        reply, after = replies
        self.assertEqual(reply["type"], "error")
        self.assertEqual(reply["code"], "previewFailed")
        self.assertIn("Could not open video", reply["detail"])
        self.assertIn("Desktop engine request failed", result.stderr)
        self.assertEqual(after, {"type": "reply", "value": None})

    def test_worker_reports_a_video_error_while_the_cancel_pipe_is_open(self):
        request = {
            "action": "extract",
            "path": str(self.directory / "missing.mp4"),
            "options": {"hardware_acceleration": False},
        }
        with (
            tempfile.TemporaryFile() as diagnostics,
            subprocess.Popen(
                [sys.executable, "-B", "-m", "backend.desktop_bridge"],
                cwd=self.directory,
                env={
                    **os.environ,
                    "PYTHONPATH": str(ROOT),
                    "PYTHONIOENCODING": "utf-8",
                },
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=diagnostics,
                encoding="utf-8",
            ) as worker,
        ):
            assert worker.stdin is not None and worker.stdout is not None
            worker.stdin.write(json.dumps(request) + "\n")
            worker.stdin.flush()
            try:
                status = worker.wait(timeout=40)
            finally:
                worker.stdin.close()
            self.assertNotEqual(status, 0)
            reply = json.loads(worker.stdout.read())
        self.assertEqual(reply["type"], "error")
        self.assertEqual(reply["code"], "extractionFailed")
        self.assertIn("Could not open video", reply["detail"])
