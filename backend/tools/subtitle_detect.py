import numpy as np
from paddleocr import TextDetection

from backend.tools.paddle_model_config import PaddleModelConfig


class SubtitleDetect:
    """
    文本框检测类，用于检测视频帧中是否存在文本框
    """

    def __init__(self, model_config: PaddleModelConfig, paddle_device: str):
        self.text_detector = TextDetection(
            model_name=model_config.DET_MODEL_NAME,
            model_dir=model_config.DET_MODEL_PATH,
            device=paddle_device,
            enable_mkldnn=False,
        )

    def detect_subtitle(self, img):
        """
        检测图像中的文本框
        :param img: 输入图像
        :return: (dt_boxes, elapse) dt_boxes为numpy数组，elapse为耗时
        """
        results = list(self.text_detector.predict(img))
        if not results:
            return np.array([]), 0
        res = results[0]
        dt_polys = res.get("dt_polys", np.array([]))
        return dt_polys, 0
