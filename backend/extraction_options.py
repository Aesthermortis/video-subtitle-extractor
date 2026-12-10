from dataclasses import dataclass

from backend.tools.constant import SubtitleArea, VideoSubFinderDecoder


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
