import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qfluentwidgets import qconfig

from backend.config import config
from backend.preferences import (
    extraction_options_from_preferences,
    load_preferences,
    save_preferences,
)


class QtPreferencesTests(unittest.TestCase):
    def test_qt_setting_cards_save_through_the_shared_preferences_file(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = directory / "config" / "config.json"
        save_preferences(
            {"Window": {"Interface": "es"}, "Main": {"AdditionalKey": "preserved"}},
            path,
        )
        setting = config.generateTxt
        self.addCleanup(setattr, setting, "value", setting.value)
        setting.value = False
        with patch.object(config, "file", path):
            qconfig.set(setting, True)

        stored = load_preferences(path)
        self.assertTrue(extraction_options_from_preferences(stored).generate_txt)
        self.assertEqual(stored["Main"]["AdditionalKey"], "preserved")
