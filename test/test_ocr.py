import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch


class OCRIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK": "True"}):
            from backend.tools import ocr, paddle_model_config

        cls.ocr = ocr
        cls.models = paddle_model_config

    def test_selects_bundled_models_by_language_and_mode(self):
        cases = (
            ("auto", "chinese_cht", "medium", "PP-OCRv6_medium_rec"),
            ("fast", "es", "small", "PP-OCRv6_small_rec"),
            ("fast", "chinese_cht", "small", "PP-OCRv6_medium_rec"),
            ("accurate", "japan", "medium", "PP-OCRv6_medium_rec"),
            ("fast", "korean", "small", "korean_PP-OCRv5_mobile_rec"),
            ("auto", "pi", "medium", "latin_PP-OCRv5_mobile_rec"),
        )
        for mode, language, size, recognition in cases:
            with self.subTest(mode=mode, language=language):
                settings = SimpleNamespace(
                    mode=SimpleNamespace(value=mode),
                    language=SimpleNamespace(value=language),
                )
                with (
                    patch.object(self.models, "config", settings),
                    patch.object(self.models, "_HAS_PP_OCR_V6", True),
                ):
                    selected = self.models.PaddleModelConfig()
                self.assertEqual(selected.DET_MODEL_NAME, f"PP-OCRv6_{size}_det")
                self.assertEqual(selected.REC_MODEL_NAME, recognition)

    def test_older_packaged_runtime_still_selects_its_bundled_models(self):
        settings = SimpleNamespace(
            mode=SimpleNamespace(value="fast"),
            language=SimpleNamespace(value="chinese_cht"),
        )
        with (
            patch.object(self.models, "config", settings),
            patch.object(self.models, "_HAS_PP_OCR_V6", False),
        ):
            selected = self.models.PaddleModelConfig()
        self.assertEqual(selected.DET_MODEL_NAME, "PP-OCRv5_mobile_det")
        self.assertEqual(selected.REC_MODEL_NAME, "PP-OCRv5_mobile_rec")

    def test_orders_recognized_polygons_with_their_own_text_and_score(self):
        recognizer = self.ocr.OcrRecogniser(Mock())
        first = [(30, 20), (50, 20), (50, 30), (30, 30)]
        second = [(90, 50), (110, 50), (110, 60), (90, 60)]
        filtered = [(0, 0), (10, 0), (10, 10), (0, 10)]
        recognizer.recogniser = Mock()
        recognizer.recogniser.predict_iter.return_value = iter(
            [
                {
                    "dt_polys": [filtered, second, first],
                    "rec_polys": [second, first],
                    "rec_texts": ["second", "first"],
                    "rec_scores": [0.83, 0.97],
                }
            ]
        )

        boxes, text_and_scores = recognizer.predict(object())

        self.assertEqual(boxes, [first, second])
        self.assertEqual(text_and_scores, [("first", 0.97), ("second", 0.83)])
