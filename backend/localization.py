from configparser import ConfigParser
from pathlib import Path

from backend import BASE_DIR


def load_translations(language: str = "en") -> ConfigParser:
    translations = ConfigParser()
    translations.read(
        Path(BASE_DIR) / "interface" / f"{language}.ini", encoding="utf-8"
    )
    return translations
