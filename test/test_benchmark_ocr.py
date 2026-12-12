import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import numpy as np

from test.ocr_corpus import make_fixture
from test.ocr_fidelity import align, compare_runs, score_cues


class BenchmarkTests(unittest.TestCase):
    def test_exclusive_time_subtracts_the_enclosed_operation(self):
        profile = self.profile("published", edge_fraction=0)
        with (
            patch(
                "test.ocr_profile.perf_counter_ns",
                side_effect=[0, 2_000_000, 5_000_000, 8_000_000],
            ),
            profile.times.phase("recognition"),
            profile.times.phase("crop"),
        ):
            pass
        self.assertEqual(profile.times.samples["crop"], [(3, 3)])
        self.assertEqual(profile.times.samples["recognition"], [(8, 5)])

    def test_vfr_video_decodes_with_the_authored_pts_and_short_cues(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = directory / "vfr.mp4"
        manifest = make_fixture(path, "variable_frame_rate")
        capture = cv2.VideoCapture(str(path))
        self.addCleanup(capture.release)
        actual = []
        while capture.read()[0]:
            actual.append(capture.get(cv2.CAP_PROP_POS_MSEC))
        np.testing.assert_allclose(actual, manifest["pts_ms"], atol=0.01)
        self.assertGreater(len(set(np.diff(actual))), 1)
        self.assertEqual(
            [c["end_frame"] - c["start_frame"] for c in manifest["cues"]], [1, 2, 3]
        )

    def test_matching_cannot_credit_one_observation_for_two_cues(self):
        expected = [{"start_ms": i, "end_ms": i + 10, "text": "a"} for i in (0, 10)]
        observed = [{"start_ms": 0, "end_ms": 20, "text": "a"}]
        self.assertEqual(len(align(expected, observed)), 1)

    def test_language_and_short_cue_recall_expose_a_missing_line(self):
        manifest = {
            "cues": [
                {
                    "start_ms": 0,
                    "end_ms": 40,
                    "start_frame": 0,
                    "end_frame": 1,
                    "lines": ["等等", "Wait!"],
                    "selected": True,
                }
            ]
        }
        metrics = score_cues(manifest, [{"start_ms": 0, "end_ms": 40, "text": "等等"}])
        self.assertEqual(
            [metrics["recall"][k]["recall"] for k in ("zh", "en", "1_frame")], [1, 0, 0]
        )
        self.assertGreater(metrics["cer"], 0)

    def test_same_srt_can_hide_a_stale_region_on_a_reused_frame(self):
        def result(x, reuse):
            line = {
                "text": "a",
                "score": 0.99,
                "coordinate": [x, x + 5, 0, 10],
                "rejection": None,
            }
            return {
                "cues": [],
                "frames": [{"timestamp_ms": 0, "lines": [line], "reuse": reuse}],
            }

        metrics = compare_runs(result(0, None), result(1, "frame"))
        self.assertTrue(metrics["equal_cues"])
        self.assertEqual(metrics["false_reuse_frames"], [0])

    def profile(self, strategy, **kwargs):
        with patch.dict(os.environ, {"PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True"}):
            from test.ocr_profile import Profile
        area = SimpleNamespace(ymin=1, ymax=9, xmin=1, xmax=9)
        ex = SimpleNamespace(
            sub_area=area,
            model_config=Mock(),
            hardware_accelerator=SimpleNamespace(paddle_device="cpu"),
            subtitle_ocr_task_queue=Mock(),
        )
        return Profile(ex, strategy, margin=0, batch_size=2, sync=False, **kwargs)

    def test_roi_exact_invalidates_one_changed_pixel_inside_selection(self):
        p = self.profile("roi_exact", edge_fraction=0)
        img = np.zeros((10, 10, 3), np.uint8)
        moved = img.copy()
        moved[0, 0] = 100
        p.frames = [{"lines": ["known"]}, {}]
        self.assertTrue(p.compare(img, moved))
        self.assertEqual(p.frames[-1]["lines"], ["known"])
        moved[1, 1] = 1
        self.assertFalse(p.compare(img, moved))

    def test_structural_reuse_is_bounded_against_the_last_inference(self):
        p = self.profile("structural", edge_fraction=1 / 64)
        p.frames = [{"lines": []}, {}]
        img = np.zeros((10, 10, 3), np.uint8)
        a = np.zeros((8, 8), np.uint8)
        b, c = a.copy(), a.copy()
        b[0, 0] = 255
        c[0, :2] = 255
        with patch.object(cv2, "Canny", side_effect=[a, b, c]):
            self.assertTrue(p.compare(img, img))
            p.frames.append({})
            self.assertFalse(p.compare(img, img))

    def test_recognition_cache_keeps_batch_context_and_uses_current_coordinates(self):
        p = self.profile("exact_recognition", edge_fraction=0)
        from backend.tools import ocr

        model = Mock()
        inference = model.predict
        inference.side_effect = lambda crops, **kw: [
            {"rec_text": str(int(crop.max())), "rec_score": 1.0} for crop in crops
        ]
        img = np.zeros((40, 100, 3), np.uint8)

        def quad(x):
            return [(x, 0), (x + 12, 0), (x + 12, 10), (x, 10)]

        p.frames.append({})
        with patch.object(ocr, "TextRecognition", return_value=model), p.accurate():
            recognize = p.extractor.ocr.recognize_regions
            boxes, text = recognize(img, [quad(0)])
            moved, again = recognize(img, [quad(20)])
            self.assertNotEqual(boxes, moved)
            self.assertEqual(text, again)
            self.assertEqual(inference.call_count, 1)
            recognize(img, [quad(20), quad(45)])
            img[1, 21] = 255
            recognize(img, [quad(20), quad(45)])
            self.assertEqual(inference.call_count, 3)
