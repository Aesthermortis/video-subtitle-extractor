from configparser import ConfigParser
from pathlib import Path

from backend import BASE_DIR

INTERFACE_LANGUAGES = {
    "简体中文": "ch",
    "繁體中文": "chinese_cht",
    "English": "en",
    "한국어": "ko",
    "日本語": "japan",
    "Tiếng Việt": "vi",
    "Español": "es",
    "Turkish": "tr",
}
DEFAULT_INTERFACE_LANGUAGE = "ch"


def load_translations(language: str = "en") -> ConfigParser:
    translations = ConfigParser()
    translations.read(
        Path(BASE_DIR) / "interface" / f"{language}.ini", encoding="utf-8"
    )
    return translations
