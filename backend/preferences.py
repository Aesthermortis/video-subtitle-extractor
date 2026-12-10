import json
import tempfile
from dataclasses import fields, replace
from enum import Enum
from pathlib import Path
from typing import Any

from backend.extraction_options import (
    EXTRACTION_MODES,
    EXTRACTION_RANGES,
    SUBTITLE_LANGUAGES,
    ExtractionOptions,
)
from backend.localization import DEFAULT_INTERFACE_LANGUAGE, INTERFACE_LANGUAGES
from backend.tools.constant import SubtitleArea, VideoSubFinderDecoder

PREFERENCES_FILE = Path("config/config.json")

# Keys from the existing settings file, including its legacy spellings.
_EXTRACTION_KEYS = {
    "language": "Language",
    "mode": "Mode",
    "hardware_acceleration": "HardwareAcceleration",
    "generate_txt": "GenerateTxt",
    "subtitle_area": "SubtitleArea",
    "extract_frequency": "ExtractFrequency",
    "tolerant_pixel_x": "TolerantPixelX",
    "tolerant_pixel_y": "TolerantPixelY",
    "subtitle_area_deviation_pixel": "SubtitleAreaDeviationPixel",
    "watermark_area_count": "WaterarkAreaNum",
    "threshold_text_similarity": "ThresholdTextSimilarity",
    "drop_score": "DropScore",
    "subtitle_area_deviation_rate": "SubtitleAreaDeviationRate",
    "debug_ocr_loss": "DebugOcrLoss",
    "debug_no_delete_cache": "DebugNoDeleteCache",
    "delete_empty_timestamp": "DeleteEmptyTimeStamp",
    "word_segmentation": "WordSegmentation",
    "video_sub_finder_cpu_cores": "VideoSubFinderCpuCores",
    "video_sub_finder_decoder": "VideoSubFinderDecoder",
}


def load_preferences(path: Path = PREFERENCES_FILE) -> dict[str, Any]:
    try:
        with Path(path).open(encoding="utf-8") as source:
            values = json.load(source)
    except (FileNotFoundError, UnicodeError, json.JSONDecodeError):
        return {}
    return values if isinstance(values, dict) else {}


def save_preferences(values: dict[str, Any], path: Path = PREFERENCES_FILE) -> None:
    """Update the existing JSON sections and preserve keys owned by other clients."""
    path = Path(path)
    current = load_preferences(path)
    for section, entries in values.items():
        old_entries = current.get(section)
        if isinstance(old_entries, dict) and isinstance(entries, dict):
            current[section] = {**old_entries, **entries}
        else:
            current[section] = entries

    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as target:
            temporary = Path(target.name)
            json.dump(current, target, ensure_ascii=False, indent=4)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def interface_language(
    preferences: dict[str, Any], *, default: str = DEFAULT_INTERFACE_LANGUAGE
) -> str:
    window = preferences.get("Window")
    language = window.get("Interface") if isinstance(window, dict) else None
    if isinstance(language, str) and language in INTERFACE_LANGUAGES.values():
        return language
    return default


def extraction_options_from_preferences(
    preferences: dict[str, Any],
) -> ExtractionOptions:
    main = preferences.get("Main")
    if not isinstance(main, dict):
        return ExtractionOptions()

    options: dict[str, Any] = {}
    for field in fields(ExtractionOptions):
        name, default = field.name, field.default
        key = _EXTRACTION_KEYS[name]
        if key not in main:
            continue
        value = main[key]
        if isinstance(default, Enum):
            if type(value) is not type(default.value):
                continue
            try:
                value = type(default)(value)
            except ValueError:
                continue
        elif type(default) is bool and type(value) is int and value in (0, 1):
            value = bool(value)
        elif type(value) is not type(default):
            continue

        if name == "mode" and value not in EXTRACTION_MODES:
            continue
        if name == "language" and value not in SUBTITLE_LANGUAGES:
            continue
        if name in EXTRACTION_RANGES and isinstance(value, int):
            minimum, maximum = EXTRACTION_RANGES[name]
            value = max(minimum, min(maximum, value))
        options[name] = value
    return ExtractionOptions(**options)


def extraction_options_with_overrides(
    preferences: dict[str, Any], overrides: dict[str, Any]
) -> ExtractionOptions:
    changes = overrides.copy()
    if "subtitle_area" in changes:
        changes["subtitle_area"] = SubtitleArea(changes["subtitle_area"])
    if "video_sub_finder_decoder" in changes:
        changes["video_sub_finder_decoder"] = VideoSubFinderDecoder(
            changes["video_sub_finder_decoder"]
        )
    return replace(extraction_options_from_preferences(preferences), **changes)


def save_extraction_defaults(overrides: dict[str, Any]) -> None:
    options = extraction_options_with_overrides(load_preferences(), overrides)
    values = {}
    for key in overrides:
        value = getattr(options, key)
        values[_EXTRACTION_KEYS[key]] = (
            value.value if isinstance(value, Enum) else value
        )
    save_preferences({"Main": values})
