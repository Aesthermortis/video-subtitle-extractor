import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from queue import Queue
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from backend.extraction_options import ExtractionOptions
from backend.tools.subtitle_timeline import (
    SubtitleStream,
    SubtitleWindow,
    consolidate_subtitles,
)


class SubtitleTimelineTests(unittest.TestCase):
    def test_rejects_nonpositive_intervals_even_without_recognized_text(self):
        for start_ms, end_ms in ((40, 20), (40, 40), (-1, 40)):
            with (
                self.subTest(start_ms=start_ms, end_ms=end_ms),
                self.assertRaisesRegex(ValueError, "Invalid subtitle interval"),
            ):
                consolidate_subtitles([SubtitleWindow(start_ms, end_ms, 1)], {})

    def test_merges_overlapping_equal_text_and_preserves_a_gap(self):
        windows = [
            SubtitleWindow(0, 40, 1),
            SubtitleWindow(20, 60, 2),
            SubtitleWindow(60, 80, 3),
            SubtitleWindow(100, 120, 4),
        ]
        self.assertEqual(
            consolidate_subtitles(windows, dict.fromkeys(range(1, 5), "谢谢")),
            [(0, 80, "谢谢"), (100, 120, "谢谢")],
        )

    def test_rejects_out_of_order_starts_even_when_text_matches(self):
        windows = [SubtitleWindow(40, 80, 1), SubtitleWindow(20, 60, 2)]
        with self.assertRaisesRegex(ValueError, "out of order"):
            consolidate_subtitles(windows, {1: "谢谢", 2: "谢谢"})

    def test_decoded_windows_keep_a_one_millisecond_gap(self):
        windows = [SubtitleWindow(0, 40, 1), SubtitleWindow(41, 80, 2)]
        self.assertEqual(
            consolidate_subtitles(windows, {1: "谢谢", 2: "谢谢"}),
            [(0, 40, "谢谢"), (41, 80, "谢谢")],
        )

    def test_rejects_conflicting_overlap_with_a_previous_merged_interval(self):
        windows = [
            SubtitleWindow(0, 80, 1),
            SubtitleWindow(20, 40, 2),
            SubtitleWindow(60, 100, 3),
        ]
        with self.assertRaisesRegex(ValueError, "60 ms overlaps.*80 ms"):
            consolidate_subtitles(windows, {1: "谢谢", 2: "谢谢", 3: "保重"})


class SubtitleStreamTests(unittest.TestCase):
    def test_decoded_subtitles_close_incrementally_with_the_same_timeline_as_export(
        self,
    ):
        events = []
        stream = SubtitleStream(
            lambda *event: events.append(event), use_vsf=False, keep_empty=False
        )
        windows = [SubtitleWindow(i * 40, (i + 1) * 40, i + 1) for i in range(5)]
        text = {1: "谢谢", 2: "谢谢", 3: "", 4: "谢谢", 5: "保重"}
        stream.start(1, 0)
        stream.observe(1, text[1], None)
        self.assertEqual(events, [([], (0, "谢谢"))])
        stream.add(windows[:1])

        for window in windows[1:]:
            stream.start(window.text_key, window.start_ms)
            stream.add([window])
            stream.observe(window.text_key, text[window.text_key], None)

        closed_before_finish = [cue for closed, _ in events for cue in closed]
        self.assertEqual(closed_before_finish, [(0, 80, "谢谢"), (120, 160, "谢谢")])
        self.assertEqual(events[-1][1], (160, "保重"))
        stream.finish()
        self.assertEqual(events[-1], ([(160, 200, "保重")], None))
        self.assertEqual(
            [cue for closed, _ in events for cue in closed],
            consolidate_subtitles(windows, text),
        )

    def test_vsf_observations_wait_for_verified_windows_and_stay_ordered(self):
        events = []
        stream = SubtitleStream(
            lambda *event: events.append(event), use_vsf=True, keep_empty=True
        )
        stream.observe(100, "谢谢", 100)
        stream.observe(0, "谢谢", 0)
        self.assertEqual(events, [([], (100, "谢谢"))])
        windows = [
            SubtitleWindow(0, 99, 0),
            SubtitleWindow(100, 199, 100),
            SubtitleWindow(200, 299, 200),
        ]
        stream.add(windows)
        self.assertEqual(len(events), 1)
        stream.observe(200, "", 200)
        self.assertEqual(events[-1], ([(0, 199, "谢谢")], None))
        stream.finish()
        self.assertEqual(events[-1], ([(200, 299, "")], None))


class ExtractionIntegrityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True"}):
            from backend import main

        cls.main = main

    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.destination = self.directory / "episode.srt"
        self.enterContext(patch.object(self.main, "HardwareAccelerator"))
        self.enterContext(patch.object(self.main, "PaddleModelConfig"))
        self.extractor = self.new_extractor(self.directory)

    def set_options(self, **changes):
        self.extractor.options = replace(self.extractor.options, **changes)

    def new_extractor(self, source_directory, **options):
        extractor = self.main.SubtitleExtractor(
            str(source_directory / "episode.mp4"),
            options=ExtractionOptions(word_segmentation=False, **options),
        )
        extractor.subtitle_output_path = str(self.destination)
        extractor.append_output = Mock()
        extractor.fps = 25.0
        return extractor

    def set_recognized_subtitle(self, extractor, text):
        raw_directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        raw_path = raw_directory / "raw.txt"
        raw_path.write_text(f"1\t(1, 2, 1, 2)\t{text}\n", encoding="utf-8")
        extractor.raw_subtitle_path = raw_path
        extractor.subtitle_windows = [self.main.SubtitleWindow(0, 1000, 1)]

    def valid_capture(self):
        cv2 = self.main.cv2
        capture = Mock()
        metadata = {
            cv2.CAP_PROP_FPS: 25.0,
            cv2.CAP_PROP_FRAME_COUNT: 3.0,
            cv2.CAP_PROP_FRAME_WIDTH: 640.0,
            cv2.CAP_PROP_FRAME_HEIGHT: 480.0,
            cv2.CAP_PROP_POS_MSEC: 0.0,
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
        self.destination.write_bytes(b"existing srt")
        old_txt = self.destination.with_stem("episode (2)").with_suffix(".txt")
        old_txt.write_bytes(b"existing txt")

        for index, name in enumerate(("source_a", "source_b"), start=3):
            extractor = self.new_extractor(self.directory / name, generate_txt=True)
            self.set_recognized_subtitle(extractor, name)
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
        self.set_options(generate_txt=True)
        self.destination.write_bytes(b"existing srt")
        self.set_recognized_subtitle(self.extractor, "text")

        def fail_export(staged_srt):
            staged_srt.with_suffix(".txt").write_bytes(b"partial")
            raise OSError("write failed")

        with (
            patch.object(self.extractor, "srt2txt", side_effect=fail_export),
            self.assertRaisesRegex(OSError, "write failed"),
        ):
            self.extractor._publish_subtitle_files()

        self.assertEqual(self.destination.read_bytes(), b"existing srt")
        self.assertEqual(list(self.directory.iterdir()), [self.destination])

    def test_srt_created_during_publication_is_preserved(self):
        self.set_options(generate_txt=True)
        self.set_recognized_subtitle(self.extractor, "text")
        publish_name = "rename" if os.name == "nt" else "link"
        publish = getattr(os, publish_name)

        def publish_with_collision(source, target):
            if target == self.destination:
                target.write_bytes(b"concurrent writer")
            publish(source, target)

        with (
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
        self.set_options(mode="accurate")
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

    def test_sampled_timeline_keeps_unrecognized_samples_as_gaps(self):
        cv2 = self.main.cv2
        capture, metadata = self.valid_capture()
        positions = iter((0.0, 170.0, 410.0))
        capture.get.side_effect = lambda prop: (
            next(positions) if prop == cv2.CAP_PROP_POS_MSEC else metadata[prop]
        )
        capture.read.return_value = (True, object())
        self.extractor.video_cap = capture
        self.extractor.frame_count = 11
        self.set_options(extract_frequency=5)
        self.extractor.subtitle_ocr_task_queue = Queue()
        self.extractor.extract_frame_by_fps()
        raw_path = self.directory / "raw.txt"
        raw_path.write_text(
            "1\t(1, 2, 1, 2)\t谢谢\n11\t(1, 2, 1, 2)\t谢谢\n", encoding="utf-8"
        )
        self.extractor.raw_subtitle_path = raw_path
        self.extractor.generate_subtitle_file(self.destination)

        subtitles = self.main.pysrt.open(self.destination, encoding="utf-8")
        self.assertEqual(
            [(s.start.ordinal, s.end.ordinal, s.text) for s in subtitles],
            [(0, 170, "谢谢"), (410, 450, "谢谢")],
        )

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
        self.assertEqual(
            self.extractor.subtitle_windows,
            [
                self.main.SubtitleWindow(0, 120, 1),
                self.main.SubtitleWindow(120, 200, 4),
                self.main.SubtitleWindow(240, 280, 7),
            ],
        )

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

    def test_accurate_bridges_isolated_uncertainty_but_keeps_confident_variants(self):
        from backend.tools import subtitle_ocr

        cv2 = self.main.cv2
        capture, metadata = self.valid_capture()
        times = iter((0, 38, 81, 120, 165, 200, 243, 290, 327))
        capture.get.side_effect = lambda prop: (
            next(times) if prop == cv2.CAP_PROP_POS_MSEC else metadata[prop]
        )
        frames = [np.full((120, 120, 3), index, dtype=np.uint8) for index in range(9)]
        capture.read.side_effect = [(True, frame) for frame in frames] + [(False, None)]
        first, second = "今晚必须回家", "今晚必须回乡"
        observations = {
            0: (first, 0.99),
            1: (second, 0.50),
            2: (first, 0.99),
            3: (second, 0.99),
            4: (first, 0.99),
            7: (first, 0.99),
        }
        boxes = np.array([[(15, 20), (40, 20), (40, 32), (15, 32)]])
        self.extractor.video_cap = capture
        self.extractor.frame_count = len(frames)
        self.extractor.sub_area = self.main.SubtitleArea(0, 100, 0, 100)
        self.extractor.subtitle_ocr_task_queue = Queue()
        self.extractor.ocr = Mock()
        self.extractor.ocr.recognize_regions.side_effect = lambda frame, polygons: (
            polygons,
            [observations[int(frame[0, 0, 0])]],
        )

        with patch.object(self.main, "SubtitleDetect") as detector:
            detector.return_value.detect_subtitle.side_effect = lambda frame: (
                boxes if frame[0, 0, 0] in observations else np.array([]),
                0,
            )
            self.extractor.extract_frame_by_det()

        jobs = self.extractor.subtitle_ocr_task_queue
        jobs.put((len(frames), -1, None, None, None, None))
        images = Queue()
        options = self.main.SimpleNamespace(**self.extractor._ocr_options())
        subtitle_ocr.ocr_task_producer(
            images, jobs, Queue(), "video", self.extractor.sub_area, options
        )
        raw_path = self.directory / "raw.txt"
        subtitle_ocr.ocr_task_consumer(
            images, raw_path, self.extractor.sub_area, options, Queue()
        )
        self.extractor.raw_subtitle_path = raw_path
        self.extractor.generate_subtitle_file(self.destination)

        subtitles = self.main.pysrt.open(self.destination, encoding="utf-8")
        self.assertEqual(
            [(s.start.ordinal, s.end.ordinal, s.text) for s in subtitles],
            [(0, 120, first), (120, 165, second), (165, 200, first), (290, 327, first)],
        )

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
        frame_no, crop, _, _, origin, debug_frame, timestamp_ms = images.get_nowait()

        self.assertEqual(crop.shape, (60, 180, 3))
        self.assertFalse(np.shares_memory(crop, frame))
        self.assertEqual(origin, (0, 60))
        self.assertIsNone(debug_frame)
        self.assertIsNone(timestamp_ms)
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
            MESSAGES=self.extractor.messages,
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
        frame_no, image, _, _, origin, debug_frame, _ = images.get_nowait()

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

    def test_minimum_confidence_applies_to_selected_regions_only(self):
        from backend.tools import subtitle_ocr

        boxes = [[(10, 10), (40, 10), (40, 30), (10, 30)]] * 3
        recognition = [("low", 0.74), ("at threshold", 0.75), ("above", 0.76)]
        options = Mock(REC_CHAR_TYPE="ch", DROP_SCORE=0.75, SUB_AREA_DEVIATION_RATE=0)
        area = self.main.SubtitleArea(0, 100, 0, 100)
        for selection, expected in (
            (None, [None, None, None]),
            (area, ["OcrDropConfidentLow", "OcrDropConfidentLow", None]),
        ):
            with self.subTest(region=selection):
                lines = subtitle_ocr.classify_lines(
                    boxes, recognition, selection, options
                )
                self.assertEqual([line.rejection for line in lines], expected)

    def test_accurate_uses_the_same_region_tolerance_as_ocr_without_an_inside_box(self):
        from backend.tools import subtitle_ocr

        for tolerance, expected in ((0, []), (2, []), (3, [(0, 40, 1)])):
            with self.subTest(tolerance=tolerance):
                self.set_options(subtitle_area_deviation_rate=tolerance)
                self.extractor.subtitle_windows.clear()
                capture, _ = self.valid_capture()
                frame = np.ones((120, 120, 3), dtype=np.uint8)
                capture.read.side_effect = [(True, frame), (False, None)]
                self.extractor.video_cap = capture
                self.extractor.frame_count = 1
                area = self.main.SubtitleArea(20, 70, 20, 70)
                self.extractor.sub_area = area
                self.extractor.subtitle_ocr_task_queue = Queue()
                accepted = [(15, 30), (50, 30), (50, 45), (15, 45)]
                rejected = [(14, 30), (50, 30), (50, 45), (14, 45)]
                outside = [(0, 30), (10, 30), (10, 45), (0, 45)]
                boxes = np.array([accepted, rejected, outside])
                recognizer = Mock()
                recognizer.recognize_regions.side_effect = lambda _frame, polygons: (
                    polygons,
                    [("subtitle", 0.99)] * len(polygons),
                )
                self.extractor.ocr = recognizer
                with patch.object(self.main, "SubtitleDetect") as detector:
                    detector.return_value.detect_subtitle.return_value = (boxes, 0)
                    self.extractor.extract_frame_by_det()

                classified = subtitle_ocr.classify_lines(
                    boxes.tolist(),
                    [("subtitle", 0.99)] * len(boxes),
                    area,
                    SimpleNamespace(**self.extractor._ocr_options()),
                )
                self.assertEqual(
                    [line.coordinate for line in classified if line.rejection is None],
                    [(15, 50, 30, 45)] if expected else [],
                )
                self.assertEqual(
                    self.extractor.subtitle_windows,
                    [SubtitleWindow(*window) for window in expected],
                )
                if expected:
                    recognizer.recognize_regions.assert_called_once()
                    self.assertEqual(
                        recognizer.recognize_regions.call_args.args[1],
                        [list(map(list, accepted))],
                    )
                else:
                    recognizer.recognize_regions.assert_not_called()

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
        self.assertEqual(images.get_nowait(), (2, None, [], [], (0, 0), None, None))
        self.assertIsNone(images.get_nowait())

    def test_vsf_timings_without_recognized_text_are_not_published(self):
        self.extractor.use_vsf = True
        source = self.directory / "timings.srt"
        source.write_text(
            "1\n00:00:00,000 --> 00:00:01,000\nplaceholder\n", encoding="utf-8"
        )
        self.extractor.vsf_subtitle = str(source)
        raw_path = self.directory / "raw.txt"
        raw_path.touch()
        self.extractor.raw_subtitle_path = raw_path
        self.set_options(delete_empty_timestamp=False)
        with (
            self.assertRaisesRegex(RuntimeError, "no recognized text matched"),
        ):
            self.extractor._publish_subtitle_files()
        self.assertFalse(self.destination.exists())

    def test_vsf_export_uses_exact_timestamps_when_multiple_cues_share_a_frame(self):
        source = self.directory / "timings.srt"
        self.main.pysrt.SubRipFile(
            [
                self.main.pysrt.SubRipItem(
                    index=index, start=start, end=end, text="placeholder"
                )
                for index, (start, end) in enumerate(
                    ((17, 19), (19, 20), (30, 40), (50, 70)), 1
                )
            ]
        ).save(source, encoding="utf-8")
        raw_path = self.directory / "raw.txt"
        raw_path.write_text(
            "17\t(1, 2, 1, 2)\t今晚回家\n19\t(1, 2, 1, 2)\t今晚回乡\n50\t(1, 2, 1, 2)\t今晚回家\n",
            encoding="utf-8",
        )
        self.extractor.use_vsf = True
        self.extractor.vsf_subtitle = source
        self.extractor.raw_subtitle_path = raw_path
        self.set_options(delete_empty_timestamp=False)
        self.extractor.generate_subtitle_file_vsf(self.destination)

        subtitles = self.main.pysrt.open(self.destination, encoding="utf-8")
        self.assertEqual(
            [(s.start.ordinal, s.end.ordinal, s.text) for s in subtitles],
            [
                (17, 19, "今晚回家"),
                (19, 20, "今晚回乡"),
                (30, 40, ""),
                (50, 70, "今晚回家"),
            ],
        )

    def test_vsf_merges_inclusive_boundary_without_crossing_gaps_or_empty_windows(self):
        timings = self.directory / "timings.srt"
        windows = [
            (273833, 274665, "这不就代表着我们"),
            (274666, 275265, "这不就代表着我们"),
            (275266, 275700, "这不就代表了我们"),
            (275702, 275900, "这不就代表了我们"),
            (275901, 276000, ""),
            (276001, 276200, "这不就代表了我们"),
            (276201, 276300, "café ici"),
            (276301, 276400, "cafe\u0301\u3000  ici"),
        ]
        self.main.pysrt.SubRipFile(
            [
                self.main.pysrt.SubRipItem(
                    index=i, start=start, end=end, text="placeholder"
                )
                for i, (start, end, _) in enumerate(windows, 1)
            ]
        ).save(timings, encoding="utf-8")
        raw_path = self.directory / "raw.txt"
        raw_path.write_text(
            "".join(f"{start}\t(1, 2, 1, 2)\t{text}\n" for start, _, text in windows),
            encoding="utf-8",
        )
        self.extractor.vsf_subtitle = timings
        self.extractor.raw_subtitle_path = raw_path
        self.set_options(delete_empty_timestamp=True)

        self.extractor.generate_subtitle_file_vsf(self.destination)

        subtitles = self.main.pysrt.open(self.destination, encoding="utf-8")
        self.assertEqual(
            [(s.start.ordinal, s.end.ordinal, s.text) for s in subtitles],
            [
                (273833, 275265, "这不就代表着我们"),
                (275266, 275700, "这不就代表了我们"),
                (275702, 275900, "这不就代表了我们"),
                (276001, 276200, "这不就代表了我们"),
                (276201, 276400, "café ici"),
            ],
        )

    def test_vsf_conflicting_overlap_prevents_publication(self):
        timings = self.directory / "timings.srt"
        timings.write_text(
            "1\n00:00:00,000 --> 00:00:00,080\nfirst\n\n"
            "2\n00:00:00,060 --> 00:00:00,120\nsecond\n",
            encoding="utf-8",
        )
        raw_path = self.directory / "raw.txt"
        raw_path.write_text(
            "0\t(1, 2, 1, 2)\t谢谢\n60\t(1, 2, 1, 2)\t保重\n", encoding="utf-8"
        )
        self.extractor.use_vsf = True
        self.extractor.vsf_subtitle = timings
        self.extractor.raw_subtitle_path = raw_path

        with self.assertRaisesRegex(ValueError, "60 ms overlaps.*80 ms"):
            self.extractor._publish_subtitle_files()
        self.assertFalse(self.destination.exists())
        self.assertEqual(set(self.directory.iterdir()), {timings, raw_path})

    def test_bilingual_segmentation_preserves_live_cue_identity_for_review(self):
        from backend.desktop_subtitles import read_review, write_extraction_review

        self.set_options(word_segmentation=True, language="chinese_cht")
        raw_path = self.directory / "raw.txt"
        self.extractor.raw_subtitle_path = raw_path
        texts = [
            "你好 thisisatest",
            "我们继续 wewillcontinuetoday",
            "我是 Herewegoagain",
        ]
        windows = [SubtitleWindow(i * 1000, i * 1000 + 800, i) for i in range(3)]
        raw_path.write_text(
            "".join(f"{i}\t(1, 2, 1, 2)\t{text}\n" for i, text in enumerate(texts)),
            encoding="utf-8",
        )
        self.extractor.subtitle_windows = windows
        live = []
        stream = SubtitleStream(
            lambda closed, _provisional: live.extend(closed),
            use_vsf=False,
            keep_empty=False,
        )
        stream.add(windows)
        for window, text in zip(windows, texts, strict=True):
            stream.start(window.text_key, window.start_ms)
            stream.observe(window.text_key, text, None)

        self.assertEqual([cue[2] for cue in live], texts[:2])
        self.assertFalse(self.destination.exists())
        stream.finish()

        def before_publish(staged):
            self.assertEqual(self.destination.read_bytes(), b"preexisting SRT")
            self.assertFalse(self.destination.with_stem("episode (2)").exists())
            canonical = read_review(staged)["cues"]
            self.assertEqual(
                [(cue["start"], cue["end"]) for cue in canonical],
                [(start, end) for start, end, _ in live],
            )
            self.assertEqual(
                [cue["text"] for cue in canonical],
                [
                    "你好 this is a test",
                    "我们继续 we will continue today",
                    "我是 Here we go again",
                ],
            )
            edited = [
                {**canonical[0], "text": "你好 My manual correction"},
                canonical[2],
            ]
            return write_extraction_review(staged, edited, canonical)

        self.destination.write_bytes(b"preexisting SRT")
        self.extractor.before_publish = before_publish
        self.extractor._publish_subtitle_files()
        self.assertEqual(self.destination.read_bytes(), b"preexisting SRT")
        published = read_review(self.destination.with_stem("episode (2)"))
        self.assertEqual(published["source_digest"], self.extractor.subtitle_digest)
        self.assertEqual(
            published["cues"],
            [
                {"start": 0, "end": 800, "text": "你好 My manual correction"},
                {"start": 2000, "end": 2800, "text": "我是 Here we go again"},
            ],
        )

    def test_export_preserves_single_frame_and_progressive_text(self):
        raw_path = self.directory / "raw.txt"
        original_rows = "1\t(1, 2, 1, 2)\t逐步出 \r\n2\t(1, 2, 1, 2)\t逐步出现\r\n2\t(1, 2, 3, 4)\t示例\r\n"
        raw_path.write_bytes(original_rows.encode("utf-8"))
        self.extractor.raw_subtitle_path = raw_path
        self.extractor.subtitle_windows = [
            self.main.SubtitleWindow(0, 40, 1),
            self.main.SubtitleWindow(40, 80, 2),
        ]
        self.extractor.generate_subtitle_file(self.destination)

        subtitles = self.main.pysrt.open(self.destination, encoding="utf-8")
        self.assertEqual(
            [(s.start.ordinal, s.end.ordinal, s.text) for s in subtitles],
            [(0, 40, "逐步出"), (40, 80, "逐步出现 示例")],
        )
        self.assertEqual(raw_path.read_bytes(), original_rows.encode("utf-8"))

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
        call.remote_call_finish(call.queue, result, None)
        self.assertTrue(call.dispatch_pending())
        self.assertEqual(call.output_path, result)

    def test_gui_does_not_complete_a_task_without_a_published_path(self):
        from ui.home_interface import HomeInterface, TaskStatus

        interface = Mock()
        interface.remote_call.exit_code = 0
        interface.remote_call.dispatch_pending.return_value = True
        interface.remote_call.output_path = None
        task = interface.task_list_component.get_task.return_value
        task.status = TaskStatus.PROCESSING

        HomeInterface.poll_extractor(interface)

        interface.on_task_error.assert_called_once()
        interface.task_list_component.update_task_status.assert_not_called()

    def test_remote_cancel_stops_and_releases_the_worker_tree(self):
        from backend.tools import subtitle_extractor_remote_call as rpc

        with (
            patch.object(rpc.multiprocessing, "Queue"),
            patch.object(rpc.multiprocessing, "Process") as process_factory,
            patch.object(rpc.ProcessManager, "instance") as manager_factory,
        ):
            manager = manager_factory.return_value
            process = process_factory.return_value
            process.pid = 42
            process.is_alive.side_effect = [True, False, False, False]
            call = rpc.SubtitleExtractorRemoteCall()
            call.start("episode.mp4", output_path=self.destination)
            call.cancel()
            call.close()

        manager.terminate_by_pid.assert_called_once_with(42)
        manager.remove_process.assert_called_once_with(42)
        process.close.assert_called_once()
