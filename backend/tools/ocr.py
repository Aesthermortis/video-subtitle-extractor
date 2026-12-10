from typing import cast

import numpy as np
from paddleocr import PaddleOCR, TextRecognition
from paddlex.inference.pipelines.components import CropByPolys

from backend.tools.paddle_model_config import PaddleModelConfig


# 加载文本检测+识别模型
class OcrRecogniser:
    def __init__(self, hardware_accelerator):
        self.recogniser = None
        self.region_recogniser = None
        self.crop_by_polys = CropByPolys(det_box_type="quad")
        self.hardware_accelerator = hardware_accelerator

    @staticmethod
    def y_round(y):
        y_min = y + 10 - y % 10
        y_max = y - y % 10
        if abs(y - y_min) < abs(y - y_max):
            return y_min
        else:
            return y_max

    def predict(self, image):
        if not self.recogniser:
            self.recogniser = self.init_model()

        # PaddleOCR 3.x: 使用 predict_iter 获取结果
        results = list(self.recogniser.predict_iter(image))
        if not results:
            return [], []

        res = results[0]
        return self._format_results(
            res.get("rec_polys", []),
            res.get("rec_texts", []),
            res.get("rec_scores", []),
        )

    def recognize_regions(self, image, polygons):
        if self.region_recogniser is None:
            model_config = PaddleModelConfig()
            self.region_recogniser = TextRecognition(
                model_name=model_config.REC_MODEL_NAME,
                model_dir=model_config.REC_MODEL_PATH,
                device=self.hardware_accelerator.paddle_device,
                enable_mkldnn=False,
            )
        # PaddleX crops the quadrilaterals into ndarrays in quad mode.
        crops = cast(list[np.ndarray], self.crop_by_polys(image, polygons))
        regions = [
            (polygon, crop)
            for polygon, crop in zip(polygons, crops, strict=True)
            if crop.size
        ]
        if not regions:
            return [], []

        # Match the OCR pipeline's aspect-ratio batching and restore polygon order.
        ordered = sorted(
            enumerate(regions),
            key=lambda item: item[1][1].shape[1] / item[1][1].shape[0],
        )
        crops = [region[1] for _, region in ordered]
        predictions = self.region_recogniser.predict(crops, batch_size=6)
        by_region = {
            index: prediction
            for (index, _), prediction in zip(ordered, predictions, strict=True)
        }

        rec_polys, rec_texts, rec_scores = [], [], []
        for index, (polygon, _) in enumerate(regions):
            prediction = by_region[index]
            if prediction["rec_score"] >= 0:
                rec_polys.append(polygon)
                rec_texts.append(prediction["rec_text"])
                rec_scores.append(prediction["rec_score"])
        return self._format_results(rec_polys, rec_texts, rec_scores)

    def _format_results(self, rec_polys, rec_texts, rec_scores):

        if len(rec_polys) != len(rec_texts) or len(rec_polys) != len(rec_scores):
            raise RuntimeError("PaddleOCR returned mismatched recognition results.")
        coordinate_list = []
        for poly in rec_polys:
            points = [(int(p[0]), int(p[1])) for p in poly]
            # 取 AABB 用于排序
            xs = [p[0] for p in points]
            ys = [p[1] for p in points]
            xmin, xmax = min(xs), max(xs)
            ymin, ymax = min(ys), max(ys)
            coordinate_list.append([xmin, xmax, ymin, ymax])

        # 将 rec_texts + rec_scores 转换为旧的 rec_res 格式
        rec_res = [(text, float(score)) for text, score in zip(rec_texts, rec_scores)]

        # 计算有多少行字幕，将每行字幕最小的ymin值放入lines
        lines = []
        for i in coordinate_list:
            rounded_y = self.y_round(i[2])
            if not any(abs(rounded_y - line_y) <= 10 for line_y in lines):
                lines.append(rounded_y)
        lines = sorted(lines)

        for i in coordinate_list:
            for j in lines:
                if abs(j - self.y_round(i[2])) <= 10:
                    i[2] = j

        to_rank_res = zip(coordinate_list, rec_res)
        # 用sorted替代冒泡排序：先按ymin，再按xmin
        ranked_res = sorted(to_rank_res, key=lambda x: (x[0][2], x[0][0]))
        # 重建 dt_box 和 rec_res（排序后）
        sorted_dt_box = []
        sorted_rec_res = []
        for coord, rec in ranked_res:
            # 将 coordinate 转换回 4 点格式
            xmin, xmax, ymin, ymax = coord
            sorted_dt_box.append(
                [(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax)]
            )
            sorted_rec_res.append(rec)

        return sorted_dt_box, sorted_rec_res

    def init_model(self):
        model_config = PaddleModelConfig()
        return PaddleOCR(
            text_detection_model_name=model_config.DET_MODEL_NAME,
            text_detection_model_dir=model_config.DET_MODEL_PATH,
            text_recognition_model_name=model_config.REC_MODEL_NAME,
            text_recognition_model_dir=model_config.REC_MODEL_PATH,
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
            text_rec_score_thresh=0,
            device=self.hardware_accelerator.paddle_device,
            enable_mkldnn=False,
        )


def get_coordinates(dt_box):
    """
    从返回的检测框中获取坐标
    :param dt_box 检测框返回结果
    :return list 坐标点列表
    """
    coordinate_list = list()
    if isinstance(dt_box, list):
        for i in dt_box:
            i = list(i)
            (x1, y1) = int(i[0][0]), int(i[0][1])
            (x2, y2) = int(i[1][0]), int(i[1][1])
            (x3, y3) = int(i[2][0]), int(i[2][1])
            (x4, y4) = int(i[3][0]), int(i[3][1])
            xmin = max(x1, x4)
            xmax = min(x2, x3)
            ymin = max(y1, y2)
            ymax = min(y3, y4)
            coordinate_list.append((xmin, xmax, ymin, ymax))
    return coordinate_list
