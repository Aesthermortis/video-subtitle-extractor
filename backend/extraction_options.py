import os
from dataclasses import dataclass, fields

from backend.localization import load_translations
from backend.tools.constant import SubtitleArea, VideoSubFinderDecoder

EXTRACTION_MODES = ("auto", "fast", "accurate")
SUBTITLE_LANGUAGES = tuple(load_translations()["Language"])
EXTRACTION_RANGES = {
    "extract_frequency": (1, 60),
    "tolerant_pixel_x": (1, 1000),
    "tolerant_pixel_y": (1, 1000),
    "subtitle_area_deviation_pixel": (1, 1000),
    "watermark_area_count": (1, 10),
    "threshold_text_similarity": (0, 100),
    "drop_score": (0, 100),
    "subtitle_area_deviation_rate": (0, 100),
    "video_sub_finder_cpu_cores": (0, os.cpu_count() or 1),
}


@dataclass(frozen=True)
class ExtractionOptions:
    language: str = "ch"
    mode: str = "fast"
    hardware_acceleration: bool = True
    generate_txt: bool = False
    subtitle_area: SubtitleArea = SubtitleArea.UNKNOWN
    extract_frequency: int = 3
    tolerant_pixel_x: int = 100
    tolerant_pixel_y: int = 50
    subtitle_area_deviation_pixel: int = 50
    watermark_area_count: int = 5
    threshold_text_similarity: int = 80
    drop_score: int = 75
    subtitle_area_deviation_rate: int = 0
    debug_ocr_loss: bool = False
    debug_no_delete_cache: bool = False
    delete_empty_timestamp: bool = True
    word_segmentation: bool = True
    video_sub_finder_cpu_cores: int = 0
    video_sub_finder_decoder: VideoSubFinderDecoder = VideoSubFinderDecoder.OPENCV

    def __post_init__(self):
        for field in fields(self):
            if type(getattr(self, field.name)) is not type(field.default):
                raise ValueError(
                    f"{field.name} must be {type(field.default).__name__}."
                )
        if self.mode not in EXTRACTION_MODES:
            raise ValueError(f"Unknown extraction mode: {self.mode!r}.")
        if self.language not in SUBTITLE_LANGUAGES:
            raise ValueError(f"Unknown subtitle language: {self.language!r}.")
        for name, (minimum, maximum) in EXTRACTION_RANGES.items():
            if not minimum <= getattr(self, name) <= maximum:
                raise ValueError(f"{name} must be between {minimum} and {maximum}.")
