
from qfluentwidgets import (qconfig, ConfigItem, QConfig, OptionsValidator, BoolValidator, OptionsConfigItem, 
                            EnumSerializer, RangeValidator, RangeConfigItem, ConfigValidator)
from backend.extraction_options import (
    EXTRACTION_MODES,
    EXTRACTION_RANGES,
    SUBTITLE_LANGUAGES,
    ExtractionOptions,
)
from backend.localization import (
    DEFAULT_INTERFACE_LANGUAGE,
    INTERFACE_LANGUAGES,
    load_translations,
)
from backend.preferences import (
    PREFERENCES_FILE,
    extraction_options_from_preferences,
    save_preferences,
)
from backend.tools.constant import SubtitleArea, VideoSubFinderDecoder

# 项目版本号
VERSION = "2.2.0"
PROJECT_HOME_URL = "https://github.com/YaoFANGUK/video-subtitle-extractor"
PROJECT_ISSUES_URL = PROJECT_HOME_URL + "/issues"
PROJECT_RELEASES_URL = PROJECT_HOME_URL + "/releases"
PROJECT_UPDATE_URLS = [
    "https://api.github.com/repos/YaoFANGUK/video-subtitle-extractor/releases/latest",
    "https://accelerate.xdow.net/api/repos/YaoFANGUK/video-subtitle-extractor/releases/latest",
] 
# 硬件加速选项开关
_DEFAULTS = ExtractionOptions()
HARDWARD_ACCELERATION_OPTION = _DEFAULTS.hardware_acceleration

class Config(QConfig):
    # 界面语言设置
    intefaceTexts = INTERFACE_LANGUAGES
    interface = OptionsConfigItem("Window", "Interface", DEFAULT_INTERFACE_LANGUAGE, OptionsValidator(intefaceTexts.values()), restart=True)
    
    # 窗口位置和大小
    windowX = ConfigItem("Window", "X", None)
    windowY = ConfigItem("Window", "Y", None)
    windowW = ConfigItem("Window", "Width", 1200)
    windowH = ConfigItem("Window", "Height", 1200)

    # 使用一个配置项存储所有选区
    # 默认值为一个选区，格式为："ymin,ymax,xmin,xmax;ymin,ymax,xmin,xmax;..."，分号分隔不同选区
    subtitleSelectionAreas = ConfigItem("Main", "SubtitleSelectionAreas", "0.78,0.99,0.05,0.95")

    # 字幕语言设置
    language = OptionsConfigItem("Main", "Language", _DEFAULTS.language, OptionsValidator(SUBTITLE_LANGUAGES))
    # 识别模式设置
    mode = OptionsConfigItem("Main", "Mode", _DEFAULTS.mode, OptionsValidator(EXTRACTION_MODES))
    # 是否生成TXT文本字幕
    generateTxt = ConfigItem("Main", "GenerateTxt", _DEFAULTS.generate_txt, BoolValidator())
    # 每张图中同时识别6个文本框中的文本，GPU显存越大，该数值可以设置越大
    recBatchNumber = RangeConfigItem("Main", "RecBatchNumber", 6, RangeValidator(1, 100))
    # DB算法每个batch识别多少张，默认为10
    maxBatchSize = RangeConfigItem("Main", "MaxBatchSize", 10, RangeValidator(1, 256))
    # 字幕出现区域
    subtitleArea = OptionsConfigItem("Main", "SubtitleArea", _DEFAULTS.subtitle_area, OptionsValidator(SubtitleArea), EnumSerializer(SubtitleArea))
    # 每一秒抓取多少帧进行OCR识别
    extractFrequency = RangeConfigItem("Main", "ExtractFrequency", _DEFAULTS.extract_frequency, RangeValidator(*EXTRACTION_RANGES["extract_frequency"]))
    # 容忍的像素点偏差
    tolerantPixelY = RangeConfigItem("Main", "TolerantPixelY", _DEFAULTS.tolerant_pixel_y, RangeValidator(*EXTRACTION_RANGES["tolerant_pixel_y"]))
    tolerantPixelX = RangeConfigItem("Main", "TolerantPixelX", _DEFAULTS.tolerant_pixel_x, RangeValidator(*EXTRACTION_RANGES["tolerant_pixel_x"]))
    # 字幕区域偏移量
    subtitleAreaDeviationPixel = RangeConfigItem("Main", "SubtitleAreaDeviationPixel", _DEFAULTS.subtitle_area_deviation_pixel, RangeValidator(*EXTRACTION_RANGES["subtitle_area_deviation_pixel"]))
    # 最有可能出现的水印区域
    waterarkAreaNum = RangeConfigItem("Main", "WaterarkAreaNum", _DEFAULTS.watermark_area_count, RangeValidator(*EXTRACTION_RANGES["watermark_area_count"]))
    # Similarity required when bridging an isolated low-confidence observation.
    thresholdTextSimilarity = RangeConfigItem("Main", "ThresholdTextSimilarity", _DEFAULTS.threshold_text_similarity, RangeValidator(*EXTRACTION_RANGES["threshold_text_similarity"]))
    # 字幕提取中置信度低于0.75的不要
    dropScore = RangeConfigItem("Main", "DropScore", _DEFAULTS.drop_score, RangeValidator(*EXTRACTION_RANGES["drop_score"]))
    # 字幕区域允许偏差, 0为不允许越界, 0.03表示可以越界3%
    subtitleAreaDeviationRate = RangeConfigItem("Main", "SubtitleAreaDeviationRate", _DEFAULTS.subtitle_area_deviation_rate, RangeValidator(*EXTRACTION_RANGES["subtitle_area_deviation_rate"]))
    # 输出丢失的字幕帧, 仅简体中文,繁体中文,日文,韩语有效, 默认将调试信息输出到: 视频路径/loss
    debugOcrLoss = ConfigItem("Main", "DebugOcrLoss", _DEFAULTS.debug_ocr_loss, BoolValidator())
    # 是否不删除缓存数据，以方便调试
    debugNoDeleteCache = ConfigItem("Main", "DebugNoDeleteCache", _DEFAULTS.debug_no_delete_cache, BoolValidator())
    # 是否删除空时间轴
    deleteEmptyTimeStamp = ConfigItem("Main", "DeleteEmptyTimeStamp", _DEFAULTS.delete_empty_timestamp, BoolValidator())
    # 是否重新分词, 用于解决没有语句没有空格
    wordSegmentation = ConfigItem("Main", "WordSegmentation", _DEFAULTS.word_segmentation, BoolValidator())
    # 是否使用硬件加速
    hardwareAcceleration = ConfigItem("Main", "HardwareAcceleration", HARDWARD_ACCELERATION_OPTION, BoolValidator())
    # 启动时检查应用更新
    checkUpdateOnStartup = ConfigItem("Main", "CheckUpdateOnStartup", True, BoolValidator())
    # 视频保存目录
    saveDirectory = ConfigItem("Main", "SaveDirectory", "", ConfigValidator())
    # VideoSubFinder CPU核心数
    videoSubFinderCpuCores = RangeConfigItem("Main", "VideoSubFinderCpuCores", _DEFAULTS.video_sub_finder_cpu_cores, RangeValidator(*EXTRACTION_RANGES["video_sub_finder_cpu_cores"]))
    # VideoSubFinder 视频解码组件
    videoSubFinderDecoder = OptionsConfigItem("Main", "VideoSubFinderDecoder", _DEFAULTS.video_sub_finder_decoder, OptionsValidator(VideoSubFinderDecoder), EnumSerializer(VideoSubFinderDecoder))

    def extraction_options(self) -> ExtractionOptions:
        return extraction_options_from_preferences(self.toDict())

    def save(self):
        save_preferences(self.toDict(), self.file)


config = Config()
qconfig.load(PREFERENCES_FILE, config)
# The built-in setting cards save through the global QConfig instance.
qconfig.save = config.save

# 读取界面语言配置
tr = load_translations(config.interface.value)
