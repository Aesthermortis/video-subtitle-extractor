import os
import tempfile
import unittest
from pathlib import Path
from queue import Queue
from unittest.mock import Mock, patch

import numpy as np


class ExtractionIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True"}):
            from backend import main

        cls.main = main

    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.destination = self.directory / "episode.srt"
        self.enterContext(patch.object(self.main.HardwareAccelerator, "instance"))
        self.enterContext(patch.object(self.main, "PaddleModelConfig"))
        for setting in (
            self.main.config.debugNoDeleteCache,
            self.main.config.wordSegmentation,
            self.main.config.generateTxt,
        ):
            self.set_setting(setting, False)
        self.extractor = self.new_extractor(self.directory)

    def set_setting(self, setting, value):
        self.addCleanup(setattr, setting, "value", setting.value)
        setting.value = value

    def new_extractor(self, source_directory):
        extractor = self.main.SubtitleExtractor(str(source_directory / "episode.mp4"))
        extractor.subtitle_output_path = str(self.destination)
        extractor.append_output = Mock()
        extractor.fps = 25.0
        return extractor

    def valid_capture(self):
        cv2 = self.main.cv2
        capture = Mock()
        metadata = {
            cv2.CAP_PROP_FPS: 25.0,
            cv2.CAP_PROP_FRAME_COUNT: 3.0,
            cv2.CAP_PROP_FRAME_WIDTH: 640.0,
            cv2.CAP_PROP_FRAME_HEIGHT: 480.0,
        }
        capture.get.side_effect = metadata.__getitem__
        return capture, metadata

    def test_runs_own_their_workspaces_and_only_remove_their_own_cache(self):
        old_cache = self.directory / "output" / "episode"
        old_cache.mkdir(parents=True)
        unrelated = old_cache / "personal.txt"
        unrelated.write_bytes(b"keep")
        capture, _ = self.valid_capture()
        workspaces = []

        def fail_in_workspace():
            path = Path(self.extractor.temp_output_dir)
            self.assertTrue(path.is_dir())
            workspaces.append(path)
            raise RuntimeError("extraction failed")

        with (
            patch.object(self.main.cv2, "VideoCapture", return_value=capture),
            patch.object(self.main, "BASE_DIR", str(self.directory / "backend")),
            patch.object(self.extractor, "_run", side_effect=fail_in_workspace),
        ):
            for _ in range(2):
                with self.assertRaisesRegex(RuntimeError, "extraction failed"):
                    self.extractor.run()

        self.assertNotEqual(*workspaces)
        self.assertTrue(all(not path.exists() for path in workspaces))
        self.assertEqual(unrelated.read_bytes(), b"keep")

    def test_ocr_preserves_a_loss_directory_beside_the_video(self):
        from backend.tools import subtitle_ocr

        loss = self.directory / "episode" / "loss"
        loss.mkdir(parents=True)
        unrelated = loss / "personal.txt"
        unrelated.write_bytes(b"keep")
        raw_output = self.directory / "cache" / "subtitle" / "raw.txt"
        raw_output.parent.mkdir(parents=True)
        with (
            patch.object(
                subtitle_ocr,
                "ocr_task_producer",
                side_effect=lambda queue, *_: queue.put(None),
            ),
            patch.object(subtitle_ocr, "OcrRecogniser"),
        ):
            subtitle_ocr.subtitle_extract_handler(
                Queue(), Queue(), self.extractor.video_path, raw_output, None, Mock()
            )
        self.assertEqual(unrelated.read_bytes(), b"keep")

    def test_batch_assigns_distinct_paths_and_keeps_existing_srt_and_txt(self):
        self.main.config.generateTxt.value = True
        self.destination.write_bytes(b"existing srt")
        old_txt = self.destination.with_stem("episode (2)").with_suffix(".txt")
        old_txt.write_bytes(b"existing txt")

        for index, name in enumerate(("source_a", "source_b"), start=3):
            extractor = self.new_extractor(self.directory / name)
            with patch.object(
                extractor, "_remove_duplicate_subtitle", return_value=[(1, 26, name)]
            ):
                extractor._publish_subtitle_files()
            result = Path(extractor.subtitle_output_path)
            self.assertEqual(result, self.destination.with_stem(f"episode ({index})"))
            self.assertIn(name, result.read_text(encoding="utf-8"))
            self.assertEqual(
                result.with_suffix(".txt").read_text(encoding="utf-8"), f"{name}\n"
            )

        self.assertEqual(self.destination.read_bytes(), b"existing srt")
        self.assertEqual(old_txt.read_bytes(), b"existing txt")
        self.assertFalse(list(self.directory.glob(".vse-*")))

    def test_failed_txt_export_leaves_existing_files_and_no_partial_result(self):
        self.main.config.generateTxt.value = True
        self.destination.write_bytes(b"existing srt")

        def fail_export(staged_srt):
            staged_srt.with_suffix(".txt").write_bytes(b"partial")
            raise OSError("write failed")

        with (
            patch.object(
                self.extractor,
                "_remove_duplicate_subtitle",
                return_value=[(1, 26, "text")],
            ),
            patch.object(self.extractor, "srt2txt", side_effect=fail_export),
            self.assertRaisesRegex(OSError, "write failed"),
        ):
            self.extractor._publish_subtitle_files()

        self.assertEqual(self.destination.read_bytes(), b"existing srt")
        self.assertEqual(list(self.directory.iterdir()), [self.destination])

    def test_srt_created_during_publication_is_preserved(self):
        self.main.config.generateTxt.value = True
        publish_name = "rename" if os.name == "nt" else "link"
        publish = getattr(os, publish_name)

        def publish_with_collision(source, target):
            if target == self.destination:
                target.write_bytes(b"concurrent writer")
            publish(source, target)

        with (
            patch.object(
                self.extractor,
                "_remove_duplicate_subtitle",
                return_value=[(1, 26, "text")],
            ),
            patch.object(
                self.main.os, publish_name, side_effect=publish_with_collision
            ),
            self.assertRaises(FileExistsError),
        ):
            self.extractor._publish_subtitle_files()

        self.assertEqual(self.destination.read_bytes(), b"concurrent writer")
        self.assertEqual(list(self.directory.iterdir()), [self.destination])

    def test_invalid_video_metadata_prevents_processing_and_releases_capture(self):
        cv2 = self.main.cv2
        for property_id, value in (
            (cv2.CAP_PROP_FPS, 0),
            (cv2.CAP_PROP_FRAME_COUNT, float("inf")),
            (cv2.CAP_PROP_FRAME_WIDTH, float("nan")),
            (cv2.CAP_PROP_FRAME_HEIGHT, 0),
        ):
            with self.subTest(property=property_id):
                capture, metadata = self.valid_capture()
                metadata[property_id] = value
                with (
                    patch.object(cv2, "VideoCapture", return_value=capture),
                    patch.object(self.extractor, "_run_in_workspace") as run_workspace,
                    self.assertRaisesRegex(RuntimeError, "Invalid video metadata"),
                ):
                    self.extractor.run()
                capture.release.assert_called_once()
                run_workspace.assert_not_called()

    def test_incomplete_accurate_decode_stops_before_publishing(self):
        capture, _ = self.valid_capture()
        capture.read.side_effect = [(True, object()), (False, None)]
        process = Mock(exitcode=0)
        self.extractor.sub_area = self.main.SubtitleArea(0, 100, 0, 100)
        self.extractor.subtitle_ocr_task_queue = Mock()
        self.extractor.subtitle_ocr_progress_queue = Mock()
        self.set_setting(self.main.config.mode, "accurate")
        boxes = Mock()
        boxes.tolist.return_value = []
        with (
            patch.object(self.main.cv2, "VideoCapture", return_value=capture),
            patch.object(self.main, "BASE_DIR", str(self.directory / "backend")),
            patch.object(self.extractor, "capture_frame_with_subtitle_area"),
            patch.object(
                self.extractor, "start_subtitle_ocr_async", return_value=process
            ),
            patch.object(self.main, "SubtitleDetect") as detector,
            patch.object(self.main, "OcrRecogniser"),
        ):
            detector.return_value.detect_subtitle.return_value = (boxes, 0)
            with self.assertRaisesRegex(RuntimeError, "stopped at frame 1 of 3"):
                self.extractor.run()
        process.terminate.assert_called_once()
        capture.release.assert_called_once()
        self.assertFalse(self.extractor.isFinished)
        self.assertFalse(self.destination.exists())

    def test_sampling_reports_decode_failure_at_requested_frame(self):
        capture, _ = self.valid_capture()
        capture.read.return_value = (False, None)
        self.extractor.frame_count = 3
        self.extractor.video_cap = capture
        with self.assertRaisesRegex(RuntimeError, "sampled video frame 1"):
            self.extractor.extract_frame_by_fps()

    def test_accurate_reuses_detection_and_queues_original_segment_boundaries(self):
        area = self.main.SubtitleArea(0, 100, 0, 100)
        detections = np.array([[(15, 20), (40, 20), (40, 32), (15, 32)]])
        first = np.full((120, 120, 3), 1, dtype=np.uint8)
        motion = first.copy()
        motion[110, 110] = 9
        different = first.copy()
        different[40, 40] = 2
        short = np.full_like(first, 3)
        blank = np.zeros_like(first)
        frames = (
            first,
            first.copy(),
            motion,
            different,
            different.copy(),
            blank,
            short,
            blank,
        )
        texts = {1: "今晚回家", 2: "今晚回乡", 3: "请等一下"}

        def detect(frame):
            return (detections if frame[0, 0, 0] else np.array([])), 0

        def recognize(frame, polygons):
            return polygons, [(texts[frame[40, 40, 0]], 0.99)]

        capture, _ = self.valid_capture()
        capture.read.side_effect = [(True, frame) for frame in frames] + [(False, None)]
        self.extractor.video_cap = capture
        self.extractor.sub_area = area
        self.extractor.frame_count = len(frames)
        self.set_setting(self.main.config.thresholdTextSimilarity, 80)
        self.extractor.subtitle_ocr_task_queue = Queue()
        self.extractor.ocr = Mock()
        self.extractor.ocr.recognize_regions.side_effect = recognize
        with patch.object(self.main, "SubtitleDetect") as detector:
            detector.return_value.detect_subtitle.side_effect = detect
            self.extractor.extract_frame_by_det()

        self.assertEqual(detector.return_value.detect_subtitle.call_count, 6)
        self.assertEqual(self.extractor.ocr.recognize_regions.call_count, 4)
        queued = self.extractor.subtitle_ocr_task_queue
        observed = []
        while not queued.empty():
            _, frame_no, _, recognition, _, _ = queued.get_nowait()
            observed.append((frame_no, recognition[0][0]))
        self.assertEqual(
            observed,
            [
                (1, "今晚回家"),
                (3, "今晚回家"),
                (4, "今晚回乡"),
                (5, "今晚回乡"),
                (7, "请等一下"),
            ],
        )
        self.extractor.ocr.predict.assert_not_called()

    def test_ocr_producer_propagates_a_failed_seek(self):
        from backend.tools import subtitle_ocr

        capture, _ = self.valid_capture()
        capture.set.return_value = False
        task_queue = Queue()
        task_queue.put((3, 2, None, None, 100, None))
        task_queue.put((3, -1, None, None, None, None))
        ocr_queue = Queue()
        with patch.object(subtitle_ocr.cv2, "VideoCapture", return_value=capture):
            subtitle_ocr.ocr_task_producer(
                ocr_queue,
                task_queue,
                Queue(),
                "video",
                None,
                Mock(DEBUG_OCR_LOSS=False, SUB_AREA_DEVIATION_RATE=0),
            )
        self.assertRegex(str(ocr_queue.get_nowait()), "Could not seek to video frame 2")
        capture.read.assert_not_called()
        capture.release.assert_called_once()

    def test_ocr_producer_transfers_detached_crop_with_original_coordinates(self):
        from backend.tools import subtitle_ocr
        from backend.tools.constant import SubtitleArea

        capture, _ = self.valid_capture()
        frame = np.ones((120, 180, 3), dtype=np.uint8)
        capture.read.return_value = (True, frame)
        options = Mock(
            DEBUG_OCR_LOSS=False,
            SUB_AREA_DEVIATION_RATE=0,
            REC_CHAR_TYPE="ch",
            DROP_SCORE=0.75,
        )
        tasks = Queue()
        tasks.put((3, 2, None, None, None, SubtitleArea.LOWER_PART))
        tasks.put((3, -1, None, None, None, None))
        images = Queue()
        with patch.object(subtitle_ocr.cv2, "VideoCapture", return_value=capture):
            subtitle_ocr.ocr_task_producer(
                images, tasks, Queue(), "video", None, options
            )
        frame_no, crop, _, _, origin, debug_frame = images.get_nowait()

        self.assertEqual(crop.shape, (60, 180, 3))
        self.assertFalse(np.shares_memory(crop, frame))
        self.assertEqual(origin, (0, 60))
        self.assertIsNone(debug_frame)
        recognizer = Mock()
        recognizer.predict.return_value = (
            [[(5, 6), (15, 6), (15, 16), (5, 16)]],
            [("subtitle", 0.96)],
        )
        raw = []
        subtitle_ocr.extract_subtitles(
            {"i": frame_no},
            recognizer,
            crop,
            raw,
            None,
            options,
            None,
            None,
            None,
            origin,
            debug_frame,
        )
        self.assertEqual(raw, ["00000002\t(5, 15, 66, 76)\tsubtitle\n"])

    def test_manual_selection_rejects_text_crossing_its_edge(self):
        from backend.tools import subtitle_ocr

        frame = np.ones((120, 180, 3), dtype=np.uint8)
        capture, _ = self.valid_capture()
        capture.read.return_value = (True, frame)
        area = self.main.SubtitleArea(40, 100, 30, 150)
        options = Mock(
            DEBUG_OCR_LOSS=False,
            SUB_AREA_DEVIATION_RATE=0,
            REC_CHAR_TYPE="ch",
            DROP_SCORE=0.75,
        )
        tasks, images = Queue(), Queue()
        tasks.put((3, 2, None, None, None, None))
        tasks.put((3, -1, None, None, None, None))
        with patch.object(subtitle_ocr.cv2, "VideoCapture", return_value=capture):
            subtitle_ocr.ocr_task_producer(
                images, tasks, Queue(), "video", area, options
            )
        frame_no, image, _, _, origin, debug_frame = images.get_nowait()

        def recognize(input_image):
            if input_image.shape == frame.shape:
                return (
                    [
                        [(10, 48), (86, 48), (86, 59), (10, 59)],
                        [(95, 48), (152, 48), (152, 59), (95, 59)],
                        [(50, 35), (88, 35), (88, 47), (50, 47)],
                        [(50, 92), (88, 92), (88, 108), (50, 108)],
                        [(30, 67), (88, 67), (88, 78), (30, 78)],
                    ],
                    [
                        ("我们必须活下去", 0.99),
                        ("right", 0.99),
                        ("top", 0.99),
                        ("bottom", 0.99),
                        ("完整", 0.98),
                    ],
                )
            return [[(1, 8), (56, 8), (56, 19), (1, 19)]], [("们必须活下", 0.99)]

        raw = []
        subtitle_ocr.extract_subtitles(
            {"i": frame_no},
            Mock(predict=recognize),
            image,
            raw,
            area,
            options,
            None,
            None,
            None,
            origin,
            debug_frame,
        )
        self.assertEqual(raw, ["00000002\t(30, 88, 67, 78)\t完整\n"])

    def test_ocr_producer_reuses_cached_results_without_decoding_images(self):
        from backend.tools import subtitle_ocr

        tasks = Queue()
        tasks.put((3, 2, [], [], None, None))
        tasks.put((3, -1, None, None, None, None))
        images = Queue()
        options = Mock(DEBUG_OCR_LOSS=False, SUB_AREA_DEVIATION_RATE=0)
        with patch.object(subtitle_ocr.cv2, "VideoCapture") as capture:
            subtitle_ocr.ocr_task_producer(
                images, tasks, Queue(), "video", None, options
            )

        capture.assert_not_called()
        self.assertEqual(images.get_nowait(), (2, None, [], [], (0, 0), None))
        self.assertIsNone(images.get_nowait())

    def test_vsf_timings_without_recognized_text_are_not_published(self):
        self.extractor.use_vsf = True
        source = self.directory / "timings.srt"
        source.write_text(
            "1\n00:00:00,000 --> 00:00:01,000\nplaceholder\n", encoding="utf-8"
        )
        self.extractor.vsf_subtitle = str(source)
        self.set_setting(self.main.config.deleteEmptyTimeStamp, False)
        with (
            patch.object(self.extractor, "_remove_duplicate_subtitle", return_value=[]),
            self.assertRaisesRegex(RuntimeError, "no recognized text matched"),
        ):
            self.extractor._publish_subtitle_files()
        self.assertFalse(self.destination.exists())

    @unittest.skipUnless(os.name == "nt", "requires the Windows subprocess flags")
    def test_vsf_error_log_rejects_partial_timings_despite_ambiguous_exit_code(self):
        vsf_dir = self.directory / "backend" / "subfinder" / "windows"
        vsf_dir.mkdir(parents=True)
        error_log = vsf_dir / "error.log"
        error_log.write_text("Old error", encoding="utf-8")
        self.extractor.sub_area = self.main.SubtitleArea(0, 100, 0, 100)
        self.extractor.frame_height = 480
        self.extractor.frame_width = 640
        self.extractor.temp_output_dir = str(self.directory)
        timing_file = self.directory / "timings.srt"
        timing_file.write_text(
            "1\n00:00:00,000 --> 00:00:01,000\nplaceholder\n", encoding="utf-8"
        )
        self.extractor.vsf_subtitle = str(timing_file)
        process = Mock(pid=42)
        process.poll.return_value = 0xFFFFFFFF
        process.wait.return_value = 0xFFFFFFFF

        def finish_with_error():
            with error_log.open("a", encoding="utf-8") as log:
                log.write("\nSubtitle search stopped early")
            return 0xFFFFFFFF

        with (
            patch.object(self.main, "BASE_DIR", str(self.directory / "backend")),
            patch.object(self.main.ProcessManager, "instance"),
            patch.object(self.main.subprocess, "Popen") as start_process,
        ):
            start_process.return_value.__enter__.return_value = process
            self.extractor.extract_frame_by_vsf()
            process.wait.side_effect = finish_with_error
            with self.assertRaisesRegex(RuntimeError, "reported an error"):
                self.extractor.extract_frame_by_vsf()

    def test_finish_message_reports_the_actual_output_path(self):
        from backend.tools import subtitle_extractor_remote_call as rpc

        with patch.object(rpc.multiprocessing, "Queue", Queue):
            call = rpc.SubtitleExtractorRemoteCall()
        result = str(self.destination.with_stem("episode (2)"))
        call.remote_call_finish(call.queue, result)
        self.assertTrue(call.dispatch_pending())
        self.assertEqual(call.output_path, result)

    def test_gui_does_not_complete_a_task_without_a_published_path(self):
        from ui.home_interface import HomeInterface, TaskStatus

        interface = Mock()
        interface.running_process.exitcode = 0
        interface.remote_call.dispatch_pending.return_value = True
        interface.remote_call.output_path = None
        task = interface.task_list_component.get_task.return_value
        task.status = TaskStatus.PROCESSING

        HomeInterface.poll_extractor(interface)

        interface.on_task_error.assert_called_once()
        interface.task_list_component.update_task_status.assert_not_called()
