import os
import re
from multiprocessing import Queue, Process
from pathlib import Path
import cv2
from PIL import ImageFont, ImageDraw, Image
from tqdm import tqdm
from backend.tools.ocr import OcrRecogniser, get_coordinates
from backend.tools.constant import SubtitleArea
from backend.tools import constant
from backend.tools.subtitle_timeline import normalize_subtitle_text
from backend.tools.video_capture import seek_video_frame
from threading import Thread
import queue
from types import SimpleNamespace
import numpy as np
from collections import namedtuple
from dataclasses import dataclass


SubtitleLine = namedtuple("SubtitleLine", "text prob coordinate overflow_area_rate rejection")


@dataclass(frozen=True)
class Observation:
    key: int
    text: str
    timestamp_ms: int | None


def region_overflow(coordinate, area) -> float | None:
    """Return overflow relative to the selection, or None without intersection."""
    xmin, xmax, ymin, ymax = coordinate
    width = min(area.xmax, xmax) - max(area.xmin, xmin)
    height = min(area.ymax, ymax) - max(area.ymin, ymin)
    if width <= 0 or height <= 0:
        return None
    selection_size = (area.xmax - area.xmin) * (area.ymax - area.ymin)
    overflow = (xmax - xmin) * (ymax - ymin) - width * height
    return overflow / selection_size


def classify_lines(boxes, recognition, sub_area, options, origin=(0, 0)):
    x_offset, y_offset = origin
    for (text, prob), (xmin, xmax, ymin, ymax) in zip(recognition, get_coordinates(boxes)):
        if options.REC_CHAR_TYPE == "en":
            text = re.sub(r"[\u4e00-\u9fa5]", "", text)
        text = normalize_subtitle_text(text)
        if not text:
            continue
        xmin, xmax = xmin + x_offset, xmax + x_offset
        ymin, ymax = ymin + y_offset, ymax + y_offset
        coordinate = (xmin, xmax, ymin, ymax)
        rejection = None
        overflow_rate = 0.0
        if sub_area is not None:
            overflow = region_overflow(coordinate, sub_area)
            if overflow is None:
                rejection = "OcrDropNoIntercetion"
            else:
                overflow_rate = overflow
                if overflow_rate > options.SUB_AREA_DEVIATION_RATE:
                    rejection = "OcrDropOutOfBoxRate"
                elif prob <= options.DROP_SCORE:
                    rejection = "OcrDropConfidentLow"
        yield SubtitleLine(text, prob, coordinate, overflow_rate, rejection)


def extract_subtitles(data, text_recogniser, img, raw_subtitles,
                      sub_area, options, dt_box_arg, rec_res_arg, ocr_loss_debug_path,
                      origin, debug_frame):
    boxes, recognition = dt_box_arg, rec_res_arg
    if boxes is None or recognition is None:
        if not img.size:
            return ""
        boxes, recognition = text_recogniser.predict(img)

    selected_lines = []
    selected_text = []
    stream_subtitles = getattr(options, "STREAM_SUBTITLES", False)
    loss_list = []
    for line in classify_lines(boxes, recognition, sub_area, options, origin):
        if line.rejection is None:
            selected_lines.append(f'{data["i"]:08d}\t{line.coordinate}\t{line.text}\n')
            if stream_subtitles:
                selected_text.append(line.text)
        if sub_area is None:
            continue

        loss_list.append(line)
        if line.rejection is None:
            tqdm.write(options.MESSAGES["OcrResult"].format(line.text, round(line.prob * 100, 1)))
            continue
        reason = options.MESSAGES[line.rejection]
        if line.rejection == "OcrDropOutOfBoxRate":
            reason = reason.format(
                int(options.SUB_AREA_DEVIATION_RATE * 100),
                int(line.overflow_area_rate * 100),
            )
        elif line.rejection == "OcrDropConfidentLow":
            reason = reason.format(int(options.DROP_SCORE * 100))
        tqdm.write(options.MESSAGES["OcrResultWithDropReason"].format(line.text, round(line.prob * 100, 1), reason))

    raw_subtitles.extend(selected_lines)
    dump_debug_info(options, "".join(selected_lines), debug_frame, loss_list, ocr_loss_debug_path, sub_area, data)
    return " ".join(selected_text)


def dump_debug_info(options, line, img, loss_list, ocr_loss_debug_path, sub_area, data):
    loss = False
    if options.DEBUG_OCR_LOSS and options.REC_CHAR_TYPE in ('ch', 'japan ', 'korea', 'ch_tra'):
        loss = len(line) > 0 and re.search(r'[\u4e00-\u9fa5\u3400-\u4db5\u3130-\u318F\uAC00-\uD7A3\u0800-\u4e00]', line) is None
    if loss:
        if not os.path.exists(ocr_loss_debug_path):
            os.makedirs(ocr_loss_debug_path, mode=0o777, exist_ok=True)
        img = cv2.rectangle(img, (sub_area.xmin, sub_area.ymin), (sub_area.xmax, sub_area.ymax), constant.BGR_COLOR_BLUE, 2)
        for loss_info in loss_list:
            coordinate = loss_info.coordinate
            color = constant.BGR_COLOR_GREEN if loss_info.rejection is None else constant.BGR_COLOR_RED
            text = f"[{loss_info.text}] prob:{loss_info.prob:.4f} or:{loss_info.overflow_area_rate:.2f}"
            img = paint_chinese_opencv(img, text, pos=(coordinate[0], coordinate[2] - 30), color=color)
            img = cv2.rectangle(img, (coordinate[0], coordinate[2]), (coordinate[1], coordinate[3]), color, 2)
        cv2.imwrite(os.path.join(os.path.abspath(ocr_loss_debug_path), f'{str(data["i"]).zfill(8)}.png'), img)


FONT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'NotoSansCJK-Bold.otf')
FONT = ImageFont.truetype(FONT_PATH, 20)


def paint_chinese_opencv(im, chinese, pos, color):
    img_pil = Image.fromarray(im)
    fill_color = color  # (color[2], color[1], color[0])
    position = pos
    draw = ImageDraw.Draw(img_pil)
    draw.text(position, chinese, font=FONT, fill=fill_color)
    img = np.array(img_pil)
    return img


def ocr_task_consumer(ocr_queue, raw_subtitle_path, sub_area, options, progress_queue):
    """Write OCR results using coordinates in the original video frame."""
    data = {'i': 1}
    # 初始化文本识别对象
    text_recogniser = OcrRecogniser(options.MODEL_CONFIG, options.PADDLE_DEVICE)
    # 丢失字幕的存储路径
    ocr_loss_debug_path = Path(raw_subtitle_path).parent.parent / 'loss'

    raw_subtitles = []
    processed_count = 0
    for task in iter(ocr_queue.get, None):
        if isinstance(task, Exception):
            raise task
        frame_no, frame, dt_box, rec_res, origin, debug_frame, timestamp_ms = task
        data['i'] = frame_no if timestamp_ms is None else timestamp_ms
        text = extract_subtitles(
            data, text_recogniser, frame, raw_subtitles, sub_area, options,
            dt_box, rec_res, ocr_loss_debug_path, origin, debug_frame,
        )
        if getattr(options, "STREAM_SUBTITLES", False):
            progress_queue.put(Observation(data["i"], text, timestamp_ms))
        processed_count += 1
        progress_queue.put((frame_no, processed_count))
    with open(raw_subtitle_path, mode='w', encoding='utf-8') as raw_subtitle_file:
        raw_subtitle_file.writelines(raw_subtitles)
    progress_queue.put((-1, processed_count))


def ocr_task_producer(ocr_queue, task_queue, progress_queue, video_path, sub_area, options):
    """Decode and crop only the frames that OCR or diagnostics still need."""
    cap = None
    tbar = None
    frame_count = 0
    try:
        while True:
            # 从任务队列中提取任务信息
            total_frame_count, current_frame_no, dt_box, rec_res, total_ms, default_subtitle_area = task_queue.get(block=True)
            if tbar is None:
                tbar = tqdm(total=round(total_frame_count), position=1)
            # current_frame 等于-1说明所有视频帧已经读完
            if current_frame_no == -1:
                # ocr识别队列加入结束标志，附带总帧数
                # 通过 progress_queue 提前通知总帧数，让主进程可以精确计算进度
                progress_queue.put((-2, frame_count))
                ocr_queue.put(None)
                break
            tbar.update(round(current_frame_no - tbar.n))
            needs_prediction = dt_box is None or rec_res is None
            image = None
            origin = (0, 0)
            debug_frame = None
            if needs_prediction or options.DEBUG_OCR_LOSS:
                if cap is None:
                    cap = cv2.VideoCapture(video_path)
                    if not cap.isOpened():
                        raise RuntimeError(f"Could not open video for OCR: {video_path}")
                seek_video_frame(cap, current_frame_no, total_ms)
                ret, frame = cap.read()
                if not ret:
                    raise RuntimeError(f"Could not read video frame {current_frame_no}")
                if needs_prediction:
                    # Preserve context across a manual selection's edges for overflow checks.
                    default_area = default_subtitle_area if sub_area is None else None
                    image, origin = prepare_ocr_frame(frame, default_area)
                if options.DEBUG_OCR_LOSS:
                    debug_frame = frame
                del frame
            frame_count += 1
            ocr_queue.put((current_frame_no, image, dt_box, rec_res, origin, debug_frame, total_ms))
    except Exception as error:
        ocr_queue.put(error)
    finally:
        if cap is not None:
            cap.release()
        if tbar is not None:
            tbar.close()


def subtitle_extract_handler(task_queue, progress_queue, video_path, raw_subtitle_path, sub_area, options):
    """
    创建并开启一个视频帧提取线程与一个ocr识别线程
    :param task_queue 任务队列，(total_frame_count总帧数, current_frame_no当前帧, dt_box检测框, rec_res识别结果, subtitle_area字幕区域)
    :param progress_queue 进度队列
    :param video_path 视频路径
    :param raw_subtitle_path 原始字幕文件路径
    :param sub_area 字幕区域
    :param options 选项
    """
    # 创建一个OCR队列，大小建议值8-20
    ocr_queue = queue.Queue(20)
    # 创建一个OCR事件生产者线程
    ocr_event_producer_thread = Thread(target=ocr_task_producer,
                                       args=(ocr_queue, task_queue, progress_queue, video_path, sub_area, options),
                                       daemon=True)
    ocr_event_producer_thread.start()
    try:
        ocr_task_consumer(ocr_queue, raw_subtitle_path, sub_area, options, progress_queue)
    except Exception as error:
        progress_queue.put(str(error))
        raise
    ocr_event_producer_thread.join()


def async_start(video_path, raw_subtitle_path, sub_area, options):
    """
    开始进程处理异步任务
    options.REC_CHAR_TYPE
    options.DROP_SCORE
    options.SUB_AREA_DEVIATION_RATE
    options.DEBUG_OCR_LOSS
    options.MODEL_CONFIG
    options.PADDLE_DEVICE
    options.MESSAGES
    """
    assert 'REC_CHAR_TYPE' in options, "options缺少参数：REC_CHAR_TYPE"
    assert 'DROP_SCORE' in options, "options缺少参数: DROP_SCORE'"
    assert 'SUB_AREA_DEVIATION_RATE' in options, "options缺少参数: SUB_AREA_DEVIATION_RATE"
    assert 'DEBUG_OCR_LOSS' in options, "options缺少参数: DEBUG_OCR_LOSS"
    # 创建一个任务队列
    # 任务格式为：(total_frame_count总帧数, current_frame_no当前帧, dt_box检测框, rec_res识别结果, subtitle_area字幕区域)
    task_queue = Queue()
    # 创建一个进度更新队列
    progress_queue = Queue()
    # 新建一个进程
    p = Process(target=subtitle_extract_handler,
                args=(task_queue, progress_queue, video_path, raw_subtitle_path, sub_area, SimpleNamespace(**options),))
    # 启动进程
    p.start()
    return p, task_queue, progress_queue


def prepare_ocr_frame(frame, default_area):
    middle = frame.shape[0] // 2
    if default_area == SubtitleArea.LOWER_PART:
        return frame[middle:].copy(), (0, middle)
    if default_area == SubtitleArea.UPPER_PART:
        return frame[:middle].copy(), (0, 0)
    return frame, (0, 0)


if __name__ == "__main__":
    pass
