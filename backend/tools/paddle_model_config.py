from importlib.metadata import version
from pathlib import Path

from packaging.version import Version

from backend.config import BASE_DIR, config

_HAS_PP_OCR_V6 = Version(version("paddleocr")) >= Version("3.7")
_COMMON_LANGUAGES = {"ch", "chinese_cht", "en", "japan"}
_LATIN_LANGUAGES = {
    "af",
    "az",
    "bs",
    "cs",
    "cy",
    "da",
    "de",
    "es",
    "et",
    "fr",
    "ga",
    "hr",
    "hu",
    "id",
    "is",
    "it",
    "ku",
    "la",
    "lt",
    "lv",
    "mi",
    "ms",
    "mt",
    "nl",
    "no",
    "oc",
    "pi",
    "pl",
    "pt",
    "ro",
    "rs_latin",
    "sk",
    "sl",
    "sq",
    "sv",
    "sw",
    "tl",
    "tr",
    "uz",
    "vi",
    "latin",
    "german",
    "french",
    "fi",
    "eu",
    "gl",
    "lb",
    "rm",
    "ca",
    "qu",
}
# The package excludes Pali from PP-OCRv6. Keep the general Latin profile on v5.
_V6_LANGUAGES = _COMMON_LANGUAGES | (_LATIN_LANGUAGES - {"pi", "latin"})
_V5_LANGUAGE_GROUPS = {
    "latin": _LATIN_LANGUAGES,
    "arabic": {"ar", "fa", "ug", "ur", "ps", "sd", "bal"},
    "cyrillic": {
        "ru",
        "rs_cyrillic",
        "be",
        "bg",
        "uk",
        "mn",
        "abq",
        "ady",
        "kbd",
        "ava",
        "dar",
        "inh",
        "che",
        "lez",
        "tab",
        "cyrillic",
        "sr",
        "kk",
        "ky",
        "tg",
        "mk",
        "tt",
        "cv",
        "ba",
        "mhr",
        "mo",
        "udm",
        "kv",
        "os",
        "bua",
        "xal",
        "tyv",
        "sah",
        "kaa",
    },
    "devanagari": {
        "hi",
        "mr",
        "ne",
        "bh",
        "mai",
        "ang",
        "bho",
        "mah",
        "sck",
        "new",
        "gom",
        "sa",
        "bgc",
        "devanagari",
    },
    "korean": {"korean"},
    "th": {"th"},
    "el": {"el"},
    "ta": {"ta"},
    "te": {"te"},
}


class PaddleModelConfig:
    def __init__(self):
        language = config.language.value
        is_fast = config.mode.value == "fast"
        if _HAS_PP_OCR_V6:
            detector_size = "small" if is_fast else "medium"
            # Keep mixed simplified and traditional glyphs distinct in the Chinese model.
            recognizer_size = (
                "small" if is_fast and language != "chinese_cht" else "medium"
            )
            detector = f"PP-OCRv6_{detector_size}_det"
            recognizer = (
                f"PP-OCRv6_{recognizer_size}_rec"
                if language in _V6_LANGUAGES
                else self._v5_recognizer(language, is_fast)
            )
        else:
            detector = self._v5_model("det", is_fast)
            recognizer = self._v5_recognizer(language, is_fast)

        self.DET_MODEL_NAME = detector
        self.REC_MODEL_NAME = recognizer
        self.DET_MODEL_PATH = self._require_model_dir(detector)
        self.REC_MODEL_PATH = self._require_model_dir(recognizer)

    @staticmethod
    def _model_dir(name):
        generation = "V6" if name.startswith("PP-OCRv6_") else "V5"
        return Path(BASE_DIR) / "models" / generation / f"{name}_infer"

    @classmethod
    def _require_model_dir(cls, name):
        directory = cls._model_dir(name)
        for filename in ("inference.json", "inference.pdiparams", "inference.yml"):
            if not (directory / filename).is_file():
                raise FileNotFoundError(
                    f"Incomplete OCR model {name}: missing {directory / filename}"
                )
        return str(directory)

    @classmethod
    def _v5_model(cls, component, is_fast):
        mobile = f"PP-OCRv5_mobile_{component}"
        if is_fast and cls._model_dir(mobile).is_dir():
            return mobile
        return f"PP-OCRv5_server_{component}"

    @classmethod
    def _v5_recognizer(cls, language, is_fast):
        if language in _COMMON_LANGUAGES:
            return cls._v5_model("rec", is_fast)
        for model_prefix, languages in _V5_LANGUAGE_GROUPS.items():
            if language in languages:
                return f"{model_prefix}_PP-OCRv5_mobile_rec"
        raise ValueError(f"No bundled OCR recognizer for language {language!r}.")
