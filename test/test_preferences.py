import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.extraction_options import ExtractionOptions
from backend.preferences import (
    extraction_options_from_preferences,
    interface_language,
    load_preferences,
    save_preferences,
)
from backend.tools.constant import SubtitleArea, VideoSubFinderDecoder


class ExtractionOptionsTests(unittest.TestCase):
    def test_rejects_invalid_values_before_starting_extraction(self):
        for field, value in (
            ("mode", "invalid"),
            ("language", "unknown"),
            ("extract_frequency", 0),
            ("extract_frequency", True),
            ("drop_score", 150),
            ("tolerant_pixel_x", -1),
            ("hardware_acceleration", 1),
            ("subtitle_area", 0),
            ("video_sub_finder_decoder", "FFmpeg"),
        ):
            with self.subTest(field=field), self.assertRaises(ValueError):
                ExtractionOptions(**{field: value})


class PreferencesTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = directory / "config" / "config.json"

    def test_legacy_preferences_round_trip_with_other_clients_keys(self):
        saved = {
            "Window": {"Interface": "es", "X": 41},
            "QFluentWidgets": {"ThemeMode": "Dark"},
            "Main": {
                "Language": "chinese_cht",
                "Mode": "accurate",
                "SubtitleArea": 0,
                "VideoSubFinderDecoder": "FFmpeg",
                "SaveDirectory": "Vídeos",
                "SubtitleSelectionAreas": "0.78,0.99,0.05,0.95",
                "AdditionalKey": "preserved",
            },
        }
        save_preferences(saved, self.path)
        self.assertEqual(load_preferences(self.path), saved)

        save_preferences({"Main": {"GenerateTxt": True}}, self.path)
        expected = {**saved, "Main": {**saved["Main"], "GenerateTxt": True}}
        preferences = load_preferences(self.path)
        self.assertEqual(preferences, expected)
        self.assertEqual(interface_language(preferences), "es")
        self.assertEqual(
            extraction_options_from_preferences(preferences),
            ExtractionOptions(
                language="chinese_cht",
                mode="accurate",
                subtitle_area=SubtitleArea.LOWER_PART,
                video_sub_finder_decoder=VideoSubFinderDecoder.FFMPEG,
                generate_txt=True,
            ),
        )

    def test_missing_and_malformed_files_return_defaults(self):
        self.assertEqual(load_preferences(self.path), {})
        self.path.parent.mkdir()
        for contents in ("{", json.dumps([])):
            self.path.write_text(contents, encoding="utf-8")
            self.assertEqual(load_preferences(self.path), {})

    def test_qt_setting_cards_save_through_the_shared_preferences_file(self):
        from qfluentwidgets import qconfig

        from backend.config import config

        save_preferences(
            {"Window": {"Interface": "es"}, "Main": {"AdditionalKey": "preserved"}},
            self.path,
        )
        setting = config.generateTxt
        self.addCleanup(setattr, setting, "value", setting.value)
        setting.value = False
        with patch.object(config, "file", self.path):
            qconfig.set(setting, True)

        stored = load_preferences(self.path)
        self.assertTrue(extraction_options_from_preferences(stored).generate_txt)
        self.assertEqual(stored["Main"]["AdditionalKey"], "preserved")

    def test_repairs_invalid_values_independently_on_legacy_load(self):
        preferences = {
            "Window": {"Interface": "../unsupported"},
            "Main": {
                "Mode": "invalid",
                "Language": "en",
                "ExtractFrequency": 0,
                "DropScore": 120,
                "HardwareAcceleration": 0,
                "DebugOcrLoss": "false",
                "SubtitleArea": 80,
            },
        }
        self.assertEqual(
            extraction_options_from_preferences(preferences),
            ExtractionOptions(
                language="en",
                extract_frequency=1,
                drop_score=100,
                hardware_acceleration=False,
            ),
        )
        self.assertEqual(interface_language(preferences), "ch")
