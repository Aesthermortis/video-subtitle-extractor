# -*- coding: utf-8 -*-
"""
@Author  : Fang Yao
@Time    : 2021/3/24 9:28 上午
@FileName: main.py
@desc: 主程序入口文件
"""
import os
import random
import re
import shutil
import sys
import tempfile
import traceback
from collections import Counter
from collections.abc import Callable, Mapping
from contextlib import nullcontext
from pathlib import Path
from threading import Thread
from types import SimpleNamespace

import cv2
from Levenshtein import ratio
from numpy import array_equal, average, dot, linalg
from PIL import Image
from tqdm import tqdm

sys.path.insert(0, os.path.dirname(__file__))
import multiprocessing
import platform
import subprocess
import threading
import time

import pysrt

from backend import BASE_DIR
from backend.bean.subtitle_area import SubtitleArea
from backend.extraction_options import ExtractionOptions
from backend.localization import load_translations
from backend.tools import reformat, subtitle_ocr
from backend.tools.hardware_accelerator import HardwareAccelerator
from backend.tools.ocr import OcrRecogniser, get_coordinates
from backend.tools.paddle_model_config import PaddleModelConfig
from backend.tools.process_manager import ProcessManager
from backend.tools.subtitle_detect import SubtitleDetect
from backend.tools.constant import VideoSubFinderDecoder
from backend.tools.subtitle_timeline import (
    SubtitleListener,
    SubtitleStream,
    SubtitleWindow,
    consolidate_subtitles,
    normalize_subtitle_text,
)
from backend.tools.video_capture import (
    frame_timestamp_ms,
    read_video_metadata,
    seek_video_frame,
)


class SubtitleExtractor:
    """
    视频字幕提取类
    """

    def __init__(
        self,
        vd_path,
        *,
        options: ExtractionOptions | None = None,
        messages: Mapping[str, str] | None = None,
        confirm: Callable[[str], bool] | None = None,
        subtitle_listener: SubtitleListener | None = None,
        before_publish: Callable[[Path], str] | None = None,
        publication_directory: Path | None = None,
    ):
        # 线程锁
        self.lock = threading.RLock()
        # 用户指定的字幕区域位置
        self.sub_area = None
        self.options = options if options is not None else ExtractionOptions()
        self.messages = messages if messages is not None else load_translations()["Main"]
        self.confirm = confirm
        self.subtitle_listener = subtitle_listener
        self.before_publish = before_publish
        self.publication_directory = publication_directory
        self.subtitle_digest: str | None = None
        self.hardware_accelerator = HardwareAccelerator(
            self.messages, enabled=self.options.hardware_acceleration
        )
        self.model_config = PaddleModelConfig(self.options.language, self.options.mode)
        # 视频路径
        self.video_path = vd_path
        self.video_cap = cv2.VideoCapture()
        # 定义是否使用vsf提取字幕帧
        self.use_vsf = False
        self.subtitle_windows = []
        # 定义输出字幕文件路径
        self.subtitle_output_path = os.path.splitext(self.video_path)[0] + ".srt"
        # 自定义ocr对象
        self.ocr = None
        # 总处理进度（帧提取100 + OCR100 + 后处理100 = 300）
        self.progress_total = 300
        # 视频帧提取进度
        self.progress_frame_extract = 0
        # OCR识别进度
        self.progress_ocr = 0
        # 后处理进度
        self.progress_post = 0
        # 是否完成
        self.isFinished = False
        # 字幕OCR任务队列
        self.subtitle_ocr_task_queue = None
        # 字幕OCR进度队列
        self.subtitle_ocr_progress_queue = None
        self._ocr_progress_thread: Thread | None = None
        self._subtitle_stream: SubtitleStream | None = None
        self._subtitle_stream_error: Exception | None = None
        # vsf运行状态
        self.vsf_running = False
        # 进度监听器列表
        self.progress_listeners = []

    def run(self):
        """
        运行整个提取视频的步骤
        """
        with self.lock:
            self.use_vsf = False
            self.subtitle_windows.clear()
            self.isFinished = False
            self.video_cap = cv2.VideoCapture(self.video_path)
            try:
                (
                    self.frame_count,
                    self.fps,
                    self.frame_width,
                    self.frame_height,
                ) = read_video_metadata(self.video_cap, self.video_path)
                self._run_in_workspace()
            finally:
                self.video_cap.release()

    def _run_in_workspace(self):
        output_dir = Path(BASE_DIR).parent / "output"
        output_dir.mkdir(exist_ok=True)
        workspace = Path(tempfile.mkdtemp(prefix="vse-", dir=output_dir))
        loss_dir = workspace / "loss"
        try:
            self.temp_output_dir = str(workspace)
            self.frame_output_dir = str(workspace / "frames")
            subtitle_dir = workspace / "subtitle"
            subtitle_dir.mkdir()
            self.vsf_subtitle = str(subtitle_dir / "raw_vsf.srt")
            self.raw_subtitle_path = str(subtitle_dir / "raw.txt")
            self._run()
        finally:
            if self.options.debug_no_delete_cache or loss_dir.is_dir():
                self.append_output(f"Extraction cache: {workspace}")
            else:
                shutil.rmtree(workspace, ignore_errors=True)

    def _run(self):
        # 记录开始运行的时间
        start_time = time.time()
        # 重置进度条
        self.update_progress(ocr=0, frame_extract=0, post=0)
        self.append_output("-----------------------------")
        # 打印识别语言与识别模式
        self.append_output(
            f"  {self.messages['RecSubLang']}：{self.options.language}  |  {self.messages['RecMode']}：{self.options.mode}"
        )
        # 如果使用GPU加速，则打印GPU加速提示
        if self.hardware_accelerator.has_accelerator():
            self.append_output(
                f"  {self.messages['AcceleratorON'].format(self.hardware_accelerator.accelerator_name)}"
            )

        # 打印视频帧数与帧率
        self.append_output(
            f"  {self.messages['FrameCount']}：{self.frame_count}"
            f"  |  {self.messages['FrameRate']}：{self.fps}"
        )
        # 打印加载模型信息
        self.append_output(
            f"  DET: {self.model_config.DET_MODEL_NAME}  |  REC: {self.model_config.REC_MODEL_NAME}"
        )
        self.append_output(f"  OCR device: {self.hardware_accelerator.paddle_device}")
        self.append_output("-----------------------------")
        # 打印视频帧提取开始提示
        self.append_output(self.messages["StartProcessFrame"])
        self.capture_frame_with_subtitle_area()
        extract_frames = self.extract_frame_by_fps
        if self.sub_area is not None and platform.system() in (
            "Windows",
            "Linux",
            "Darwin",
        ):
            extract_frames = (
                self.extract_frame_by_det
                if self.hardware_accelerator.has_accelerator()
                and self.options.mode == "accurate"
                else self.extract_frame_by_vsf
            )
        self._subtitle_stream = None
        self._subtitle_stream_error = None
        if self.subtitle_listener and (self.sub_area is not None or self.confirm is None):
            use_vsf = extract_frames == self.extract_frame_by_vsf
            self._subtitle_stream = SubtitleStream(
                self.subtitle_listener,
                use_vsf=use_vsf,
                keep_empty=use_vsf and not self.options.delete_empty_timestamp,
            )
        # 创建一个字幕OCR识别进程
        subtitle_ocr_process = self.start_subtitle_ocr_async()
        ocr_completed = False
        try:
            extract_frames()
            if self._subtitle_stream is not None and self.use_vsf:
                # The verified timing export settles the provisional VSF observations.
                self._subtitle_stream.add(self._vsf_windows())
            self.subtitle_ocr_task_queue.put(
                (self.frame_count, -1, None, None, None, None)
            )
            subtitle_ocr_process.join()
            if subtitle_ocr_process.exitcode != 0:
                raise RuntimeError(
                    f"OCR process exited with code {subtitle_ocr_process.exitcode}"
                )
            ocr_completed = True
        finally:
            if subtitle_ocr_process.is_alive():
                subtitle_ocr_process.terminate()
                subtitle_ocr_process.join()
            self.subtitle_ocr_task_queue.cancel_join_thread()
            self.subtitle_ocr_task_queue.close()
            self.subtitle_ocr_progress_queue.put(None)
            if self._ocr_progress_thread is not None:
                if ocr_completed:
                    self._ocr_progress_thread.join()
                else:
                    # A terminated worker can leave the multiprocessing queue mid-write.
                    self.subtitle_ocr_progress_queue.cancel_join_thread()
                self._ocr_progress_thread = None
        if self._subtitle_stream_error is not None:
            raise self._subtitle_stream_error
        if self._subtitle_stream is not None:
            self._subtitle_stream.finish()
        # 打印完成提示
        self.append_output(self.messages["FinishProcessFrame"])
        self.append_output(self.messages["FinishFindSub"])

        if self.sub_area is None and self.confirm is not None:
            self.append_output(self.messages["StartDetectWaterMark"])
            if self.confirm(self.messages["checkWaterMark"]):
                self.filter_watermark()
                self.append_output(self.messages["FinishDetectWaterMark"])
            else:
                self.append_output("-----------------------------")

            self.append_output(self.messages["StartDeleteNonSub"])
            self.filter_scene_text()
            self.append_output(self.messages["FinishDeleteNonSub"])

        self.update_progress(post=20)

        # 打印开始字幕生成提示
        self.append_output(self.messages["StartGenerateSub"])
        self._publish_subtitle_files()
        self.append_output(
            self.messages["FinishGenerateSub"], f"{round(time.time() - start_time, 2)}s"
        )
        self.append_output("-----------------------------")
        self.isFinished = True
        self.update_progress(ocr=100, frame_extract=100, post=100)

    def capture_frame_with_subtitle_area(self):
        """
        截取视频的一帧，并在上面绘制字幕区域，保存到temp_output_dir/sub_area.jpg
        """
        # 读取第一帧
        ret, frame = self.video_cap.read()
        if not ret:
            raise RuntimeError(f"Could not read the first video frame: {self.video_path}")

        sub_area = self.sub_area
        if sub_area is not None:
            cv2.rectangle(
                frame,
                (sub_area.xmin, sub_area.ymin),
                (sub_area.xmax, sub_area.ymax),
                (0, 255, 0),
                2,
            )
            cv2.putText(
                frame,
                "Subtitle Area",
                (sub_area.xmin, sub_area.ymin - 10),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.9,
                (0, 255, 0),
                2,
            )

        output_path = os.path.join(self.temp_output_dir, "sub_area.jpg")
        cv2.imwrite(output_path, frame)
        seek_video_frame(self.video_cap, 1)

    def _add_subtitle_window(self, window: SubtitleWindow) -> None:
        self.subtitle_windows.append(window)
        if self._subtitle_stream is not None:
            self._subtitle_stream.add((window,))

    def extract_frame_by_fps(self):
        """
        根据帧率，定时提取视频帧，容易丢字幕，但速度快，将提取到的视频帧加入ocr识别任务队列
        """
        # 计算采样间隔（每隔多少帧取一帧）
        frame_interval = int(self.fps // self.options.extract_frequency)
        frame_interval = max(frame_interval, 1)
        previous = None
        for frame_no in range(1, self.frame_count + 1, frame_interval):
            seek_video_frame(self.video_cap, frame_no)
            ret, _ = self.video_cap.read()
            if not ret:
                raise RuntimeError(
                    f"Could not read sampled video frame {frame_no}."
                )
            timestamp = frame_timestamp_ms(
                self.video_cap, frame_no, self.fps, previous
            )
            if previous is not None:
                previous_no, previous_time = previous
                # The next sample bounds the estimated interval between observations.
                self._add_subtitle_window(
                    SubtitleWindow(previous_time, timestamp, previous_no)
                )
            previous = (frame_no, timestamp)

            if self._subtitle_stream is not None:
                self._subtitle_stream.start(frame_no, timestamp)
            self.subtitle_ocr_task_queue.put(
                (self.frame_count, frame_no, None, None, None, self.options.subtitle_area)
            )
            self.update_progress(frame_extract=frame_no / self.frame_count * 100)

        if previous is not None:
            frame_no, timestamp = previous
            remaining = max(
                1, round((self.frame_count - frame_no + 1) * 1000 / self.fps)
            )
            self._add_subtitle_window(
                SubtitleWindow(timestamp, timestamp + remaining, frame_no)
            )

    def extract_frame_by_det(self):
        paddle_device = self.hardware_accelerator.paddle_device
        subtitle_detector = SubtitleDetect(self.model_config, paddle_device)
        if self.ocr is None:
            self.ocr = OcrRecogniser(self.model_config, paddle_device)
        area = self.sub_area
        similarity = self.options.threshold_text_similarity / 100.0
        default_area = self.options.subtitle_area
        options = SimpleNamespace(**self._ocr_options())
        current_frame_no = 0
        last_progress = -1
        start = None
        start_text = ""
        previous_result = (0, [], [])
        previous_timestamp = None
        last_end_ms = 0
        nominal_duration = max(1, round(1000 / self.fps))
        previous_frame = None
        polygons = []
        boxes, recognition, text, provisional_text = [], [], "", ""

        def enqueue(frame_no, boxes, recognition):
            self.subtitle_ocr_task_queue.put(
                (self.frame_count, frame_no, boxes, recognition, None, default_area)
            )

        def finish_interval():
            if start is not None:
                start_frame_no, start_ms = start
                self._add_subtitle_window(
                    SubtitleWindow(start_ms, last_end_ms, start_frame_no)
                )
                if previous_result[0] > start_frame_no:
                    enqueue(*previous_result)

        with tqdm(
            total=int(self.frame_count), unit="f", position=0, file=sys.__stdout__
        ) as progress:
            while self.video_cap.isOpened():
                ok, frame = self.video_cap.read()
                if not ok:
                    break
                current_frame_no += 1
                progress.update(1)
                timestamp = frame_timestamp_ms(
                    self.video_cap, current_frame_no, self.fps, previous_timestamp
                )
                previous_timestamp = (current_frame_no, timestamp)
                if start is not None and previous_result[0] == current_frame_no - 1:
                    last_end_ms = timestamp
                # The detector uses the whole frame. Reuse only identical inputs.
                if previous_frame is None or not array_equal(previous_frame, frame):
                    detected, _ = subtitle_detector.detect_subtitle(frame)
                    polygons = detected.tolist()
                    if area is not None:
                        eligible = [
                            polygon
                            for polygon, coordinate in zip(
                                polygons, get_coordinates(polygons), strict=True
                            )
                            if (overflow := subtitle_ocr.region_overflow(coordinate, area))
                            is not None
                            and overflow <= options.SUB_AREA_DEVIATION_RATE
                        ]
                        if not options.DEBUG_OCR_LOSS or not eligible:
                            polygons = eligible
                    text = provisional_text = ""
                    if polygons:
                        boxes, recognition = self.ocr.recognize_regions(frame, polygons)
                        lines = list(
                            subtitle_ocr.classify_lines(boxes, recognition, area, options)
                        )
                        text = " ".join(
                            line.text for line in lines if line.rejection is None
                        )
                        provisional_text = " ".join(
                            line.text for line in lines if line.rejection == "OcrDropConfidentLow"
                        )
                    previous_frame = frame

                if text:
                    if start is None or start_text != text:
                        finish_interval()
                        start = (current_frame_no, timestamp)
                        start_text = text
                        if self._subtitle_stream is not None:
                            self._subtitle_stream.start(current_frame_no, timestamp)
                        enqueue(current_frame_no, boxes, recognition)
                    previous_result = (current_frame_no, boxes, recognition)
                    last_end_ms = timestamp + nominal_duration
                elif start is not None:
                    # A single uncertain frame can only be bridged by the same trusted text.
                    uncertain = (
                        polygons
                        and current_frame_no == previous_result[0] + 1
                        and (
                            not provisional_text
                            or ratio(start_text, provisional_text) >= similarity
                        )
                    )
                    if not uncertain:
                        finish_interval()
                        start = None

                frame_progress = min(100, current_frame_no * 100 // self.frame_count)
                if frame_progress != last_progress:
                    self.update_progress(frame_extract=frame_progress)
                    last_progress = frame_progress

        if current_frame_no < self.frame_count:
            raise RuntimeError(
                f"Video decoding stopped at frame {current_frame_no} of {self.frame_count}."
            )
        finish_interval()

    def extract_frame_by_vsf(self):
        """
        通过调用videoSubFinder获取字幕帧
        """
        self.use_vsf = True
        is_windows = platform.system() == "Windows"
        decoder = self.options.video_sub_finder_decoder
        decoder_note = ""
        if self.video_cap.isOpened():
            if is_windows and decoder == VideoSubFinderDecoder.OPENCV:
                fourcc = self.video_cap.get(cv2.CAP_PROP_FOURCC)
                if fourcc in (
                    cv2.VideoWriter_fourcc(*"AV01"),
                    cv2.VideoWriter_fourcc(*"av01"),
                ):
                    decoder = VideoSubFinderDecoder.FFMPEG
                    decoder_note = " (AV1 compatibility on Windows)"
            self.video_cap.release()
        seen_timestamps = set()
        time_pattern = re.compile(r"^(\d+)_(\d+)_(\d+)_(\d+)(?:__|$)")

        def enqueue_frame(filename):
            match = time_pattern.match(filename)
            if not match:
                return
            hours, minutes, seconds, ms = map(int, match.groups())
            total_ms = ((hours * 60 + minutes) * 60 + seconds) * 1000 + ms
            if total_ms in seen_timestamps:
                return
            seen_timestamps.add(total_ms)
            frame_no = self._timestamp_to_frameno(total_ms)
            task = (
                self.frame_count,
                frame_no,
                None,
                None,
                total_ms,
                self.options.subtitle_area,
            )
            self.subtitle_ocr_task_queue.put(task)
            self.update_progress(
                frame_extract=min(100, 100 * frame_no / self.frame_count)
            )

        # 定义videoSubFinder所在路径
        if is_windows:
            path_vsf = os.path.join(
                BASE_DIR, "subfinder", "windows", "VideoSubFinderWXW.exe"
            )
        elif platform.system() == "Darwin":
            path_vsf = os.path.join(BASE_DIR, "subfinder", "macos", "VideoSubFinderCli")
            os.chmod(path_vsf, 0o775)
        else:
            path_vsf = os.path.join(
                BASE_DIR, "subfinder", "linux", "VideoSubFinderCli.run"
            )
            os.chmod(path_vsf, 0o775)
        # ：图像上半部分所占百分比，取值【0-1】
        top_end = 1 - self.sub_area.ymin / self.frame_height
        # bottom_end：图像下半部分所占百分比，取值【0-1】
        bottom_end = 1 - self.sub_area.ymax / self.frame_height
        # left_end：图像左半部分所占百分比，取值【0-1】
        left_end = self.sub_area.xmin / self.frame_width
        # re：图像右半部分所占百分比，取值【0-1】
        right_end = self.sub_area.xmax / self.frame_width
        if (not self.hardware_accelerator.has_cuda()) and len(
            self.hardware_accelerator.onnx_providers
        ) > 0:
            cpu_count = multiprocessing.cpu_count()
        else:
            # 留2核心来给其他任务使用
            cpu_count = max(multiprocessing.cpu_count() - 2, 1)
        if self.options.video_sub_finder_cpu_cores > 0:
            cpu_count = self.options.video_sub_finder_cpu_cores
        video_path = os.fspath(self.video_path)
        if (
            is_windows
            and decoder == VideoSubFinderDecoder.OPENCV
            and not video_path.isascii()
        ):
            # The bundled OpenCV decoder cannot open some Unicode filenames.
            import ctypes

            short_path = ctypes.create_unicode_buffer(32768)
            size = ctypes.windll.kernel32.GetShortPathNameW(
                video_path, short_path, len(short_path)
            )
            if 0 < size < len(short_path) and short_path.value.isascii():
                video_path = short_path.value
            else:
                decoder = VideoSubFinderDecoder.FFMPEG
                decoder_note = " (Unicode video path)"

        self.append_output(f"VideoSubFinder decoder: {decoder.value}{decoder_note}")
        cmd = [
            path_vsf,
            "-r",
            "-i",
            video_path,
            "-o",
            self.temp_output_dir,
            "-ces",
            self.vsf_subtitle,
            "-te",
            str(top_end),
            "-be",
            str(bottom_end),
            "-le",
            str(left_end),
            "-re",
            str(right_end),
            "-nthr",
            str(cpu_count),
            f"--open_video_{decoder.value.lower()}",
        ]
        if self.hardware_accelerator.has_cuda():
            cmd.append("--use_cuda")
        if is_windows:
            cmd.extend(["-nocrthr", str(cpu_count)])
            process_options = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
            error_log = Path(path_vsf).with_name("error.log")
            error_log_mtime = self._vsf_error_log_mtime(error_log)
        else:
            cmd.append("-dsi")
            process_options = {"start_new_session": True, "stderr": subprocess.PIPE}

        self.vsf_running = True
        try:
            with subprocess.Popen(cmd, **process_options) as process:
                ProcessManager.instance().add_process(process)
                self.manage_process(process.pid)
                if is_windows:
                    rgb_dir = Path(self.temp_output_dir) / "RGBImages"
                    seen_images = set()
                    while True:
                        finished = process.poll() is not None
                        if rgb_dir.is_dir():
                            new_images = set(os.listdir(rgb_dir)) - seen_images
                            for name in sorted(new_images):
                                enqueue_frame(name)
                            seen_images.update(new_images)
                        if finished:
                            break
                        time.sleep(0.2)
                else:
                    for raw_line in process.stderr:
                        line = raw_line.decode("utf-8", errors="replace").strip()
                        if line.startswith("Frame: "):
                            enqueue_frame(line[len("Frame: ") :])
                        else:
                            self.append_output(line)
                code = process.wait()
            # The bundled Windows CLI also returns 0xffffffff on successful searches.
            success_codes = (0, 0xFFFFFFFF) if is_windows else (0,)
            if code not in success_codes or not os.path.isfile(self.vsf_subtitle):
                raise RuntimeError(
                    f"VideoSubFinder failed to extract subtitle timings (exit code {code})."
                )
            if is_windows and self._vsf_error_log_mtime(error_log) not in (
                None,
                error_log_mtime,
            ):
                raise RuntimeError(
                    f"VideoSubFinder reported an error while extracting subtitle timings. See {error_log}."
                )
        finally:
            self.vsf_running = False

    @staticmethod
    def _vsf_error_log_mtime(path):
        try:
            status = path.stat()
        except FileNotFoundError:
            return None
        return status.st_mtime_ns if status.st_size else None

    def filter_watermark(self):
        """
        去除原始字幕文本中的水印区域的文本
        """
        # 获取潜在水印区域
        watermark_areas = self._detect_watermark_area()

        # 随机选择一帧, 将所水印区域标记出来，用户看图判断是否是水印区域
        cap = cv2.VideoCapture(self.video_path)
        ret, sample_frame = False, None
        for i in range(10):
            frame_no = random.randint(
                int(self.frame_count * 0.1), int(self.frame_count * 0.9)
            )
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_no)
            ret, sample_frame = cap.read()
            if ret:
                break
        cap.release()

        if not ret:
            self.append_output("Error in filter_watermark: reading frame from video")
            return

        # 给潜在的水印区域编号
        area_num = ["E", "D", "C", "B", "A"]

        for watermark_area in watermark_areas:
            ymin = min(watermark_area[0][2], watermark_area[0][3])
            ymax = max(watermark_area[0][3], watermark_area[0][2])
            xmin = min(watermark_area[0][0], watermark_area[0][1])
            xmax = max(watermark_area[0][1], watermark_area[0][0])
            cover = sample_frame[ymin:ymax, xmin:xmax]
            cover = cv2.blur(cover, (10, 10))
            cv2.rectangle(
                cover,
                pt1=(0, cover.shape[0]),
                pt2=(cover.shape[1], 0),
                color=(0, 0, 255),
                thickness=3,
            )
            sample_frame[ymin:ymax, xmin:xmax] = cover
            position = ((xmin + xmax) // 2, ymax)

            cv2.putText(
                sample_frame,
                text=area_num.pop(),
                org=position,
                fontFace=cv2.FONT_HERSHEY_SIMPLEX,
                fontScale=1,
                color=(255, 0, 0),
                thickness=2,
                lineType=cv2.LINE_AA,
            )

        sample_frame_file_path = os.path.join(
            os.path.dirname(self.frame_output_dir), "watermark_area.jpg"
        )
        cv2.imwrite(sample_frame_file_path, sample_frame)
        self.append_output(f"{self.messages['WatchPicture']}: {sample_frame_file_path}")

        area_num = ["E", "D", "C", "B", "A"]
        for watermark_area in watermark_areas:
            prompt = f"{area_num.pop()}{watermark_area!s} {self.messages['QuestionDelete']}"
            if self.confirm is not None and self.confirm(prompt):
                with open(self.raw_subtitle_path, mode="r+", encoding="utf-8") as f:
                    content = f.readlines()
                    f.seek(0)
                    for i in content:
                        if i.find(str(watermark_area[0])) == -1:
                            f.write(i)
                    f.truncate()
                self.append_output(self.messages["FinishDelete"])
        self.append_output(self.messages["FinishWaterMarkFilter"])
        # 删除缓存
        if os.path.exists(sample_frame_file_path):
            os.remove(sample_frame_file_path)

    def filter_scene_text(self):
        """
        将场景里提取的文字过滤，仅保留字幕区域
        """
        # 获取潜在字幕区域
        detected_areas = self._detect_subtitle_area()
        if not detected_areas:
            return
        subtitle_area = detected_areas[0][0]

        # 随机选择一帧，将所水印区域标记出来，用户看图判断是否是水印区域
        cap = cv2.VideoCapture(self.video_path)
        ret, sample_frame = False, None
        for i in range(10):
            frame_no = random.randint(
                int(self.frame_count * 0.1), int(self.frame_count * 0.9)
            )
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_no)
            ret, sample_frame = cap.read()
            if ret:
                break
        cap.release()

        if not ret:
            self.append_output("Error in filter_scene_text: reading frame from video")
            return

        # 为了防止有双行字幕，根据容忍度，将字幕区域y范围加高
        ymin = abs(subtitle_area[0] - self.options.subtitle_area_deviation_pixel)
        ymax = subtitle_area[1] + self.options.subtitle_area_deviation_pixel
        # 画出字幕框的区域
        cv2.rectangle(
            sample_frame,
            pt1=(0, ymin),
            pt2=(sample_frame.shape[1], ymax),
            color=(0, 0, 255),
            thickness=3,
        )
        sample_frame_file_path = os.path.join(
            os.path.dirname(self.frame_output_dir), "subtitle_area.jpg"
        )
        cv2.imwrite(sample_frame_file_path, sample_frame)
        self.append_output(f"{self.messages['CheckSubArea']} {sample_frame_file_path}")

        prompt = f"{(ymin, ymax)} {self.messages['DeleteNoSubArea']}"
        if self.confirm is not None and self.confirm(prompt):
            with open(self.raw_subtitle_path, mode="r+", encoding="utf-8") as f:
                content = f.readlines()
                f.seek(0)
                for i in content:
                    i_ymin = int(
                        i.split("\t")[1].split("(")[1].split(")")[0].split(", ")[2]
                    )
                    i_ymax = int(
                        i.split("\t")[1].split("(")[1].split(")")[0].split(", ")[3]
                    )
                    if ymin <= i_ymin and i_ymax <= ymax:
                        f.write(i)
                f.truncate()
            self.append_output(self.messages["FinishDeleteNoSubArea"])
        # 删除缓存
        if os.path.exists(sample_frame_file_path):
            os.remove(sample_frame_file_path)

    def _publish_subtitle_files(self):
        destination = Path(self.subtitle_output_path).absolute()
        generate_txt = self.options.generate_txt
        stage = (
            tempfile.TemporaryDirectory(prefix=".vse-", dir=destination.parent)
            if self.publication_directory is None
            else nullcontext(self.publication_directory)
        )
        with stage as tmp:
            staged_srt = Path(tmp) / "subtitles.srt"
            if self.use_vsf:
                self.generate_subtitle_file_vsf(staged_srt)
            else:
                self.generate_subtitle_file(staged_srt)
            self.update_progress(post=90)
            if self.options.word_segmentation and not reformat.execute(
                staged_srt, self.options.language
            ):
                raise RuntimeError("Could not complete subtitle word segmentation.")
            if self.before_publish is not None:
                self.subtitle_digest = self.before_publish(staged_srt)
            if generate_txt:
                self.srt2txt(staged_srt)

            srt_path = destination
            txt_path = srt_path.with_suffix(".txt")
            suffix = 2
            while os.path.lexists(srt_path) or (
                generate_txt and os.path.lexists(txt_path)
            ):
                srt_path = destination.with_stem(f"{destination.stem} ({suffix})")
                txt_path = srt_path.with_suffix(".txt")
                suffix += 1

            # Windows rename and POSIX link both fail if the destination already exists.
            publish = os.rename if os.name == "nt" else os.link
            if generate_txt:
                publish(staged_srt.with_suffix(".txt"), txt_path)
            try:
                publish(staged_srt, srt_path)
            except OSError:
                if generate_txt:
                    txt_path.unlink()
                raise

        self.subtitle_output_path = str(srt_path)
        self.append_output(self.messages["SubLocation"].format(srt_path))
        if generate_txt:
            self.append_output(txt_path)

    def generate_subtitle_file(self, output_path):
        self._save_subtitles(
            output_path,
            self.subtitle_windows,
            keep_empty=False,
            missing_text="No subtitles were recognized in the selected area.",
        )

    def _vsf_windows(self):
        timings = pysrt.open(self.vsf_subtitle, error_handling=pysrt.ERROR_RAISE)
        if not timings:
            raise RuntimeError(
                "VideoSubFinder returned no subtitle timings. Check the video decoder and selected area."
            )
        for cue in timings:
            yield SubtitleWindow(cue.start.ordinal, cue.end.ordinal, cue.start.ordinal)

    def generate_subtitle_file_vsf(self, output_path):
        self._save_subtitles(
            output_path,
            self._vsf_windows(),
            keep_empty=not self.options.delete_empty_timestamp,
            # VideoSubFinder can close a cue one millisecond before the next starts.
            inclusive_end=True,
            missing_text=(
                "VideoSubFinder found subtitle timings, but no recognized text matched them in the selected area."
            ),
        )

    def _save_subtitles(
        self, output_path, windows, *, keep_empty, missing_text, inclusive_end=False
    ):
        grouped = {}
        with open(self.raw_subtitle_path, encoding="utf-8") as raw:
            for line in raw:
                fields = line.split("\t", 2)
                if len(fields) == 3:
                    key, _, content = fields
                    grouped.setdefault(int(key), []).append(content.strip())
        recognized_text = {
            key: normalize_subtitle_text(" ".join(lines))
            for key, lines in grouped.items()
        }
        cues = consolidate_subtitles(
            windows, recognized_text, keep_empty=keep_empty, inclusive_end=inclusive_end
        )
        if not any(text for _, _, text in cues):
            raise RuntimeError(missing_text)
        subtitles = [
            pysrt.SubRipItem(index=index, start=start, end=end, text=text)
            for index, (start, end, text) in enumerate(cues, 1)
        ]
        pysrt.SubRipFile(subtitles).save(output_path, encoding="utf-8")

    def _detect_watermark_area(self):
        """
        根据识别出来的raw txt文件中的坐标点信息，查找水印区域
        假定：水印区域（台标）的坐标在水平和垂直方向都是固定的，也就是具有(xmin, xmax, ymin, ymax)相对固定
        根据坐标点信息，进行统计，将一直具有固定坐标的文本区域选出
        :return 返回最有可能的水印区域
        """
        with open(self.raw_subtitle_path, mode="r", encoding="utf-8") as f:
            lines = f.readlines()
        # 一次性解析所有行
        parsed = []
        for line in lines:
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            frame_no = parts[0]
            text_position = parts[1].split("(")[1].split(")")[0].split(", ")
            content = parts[2]
            coordinate = (
                int(text_position[0]),
                int(text_position[1]),
                int(text_position[2]),
                int(text_position[3]),
            )
            parsed.append((frame_no, coordinate, content))

        frame_no_list = [p[0] for p in parsed]
        coordinates_list = [p[1] for p in parsed]
        content_list = [p[2] for p in parsed]
        # 将坐标列表的相似值统一
        coordinates_list = self._unite_coordinates(coordinates_list)

        # 将原txt文件的坐标更新为归一后的坐标
        with open(self.raw_subtitle_path, mode="w", encoding="utf-8") as f:
            for frame_no, coordinate, content in zip(
                frame_no_list, coordinates_list, content_list
            ):
                f.write(f"{frame_no}\t{coordinate}\t{content}")

        count = Counter(coordinates_list).most_common()
        num = min(self.options.watermark_area_count, len(count))
        return count[:num]

    def _detect_subtitle_area(self):
        """
        读取过滤水印区域后的raw txt文件，根据坐标信息，查找字幕区域
        假定：字幕区域在y轴上有一个相对固定的坐标范围，相对于场景文本，这个范围出现频率更高
        :return 返回字幕的区域位置
        """
        with open(self.raw_subtitle_path, mode="r", encoding="utf-8") as f:
            lines = f.readlines()
        y_coordinates_list = []
        for line in lines:
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            text_position = parts[1].split("(")[1].split(")")[0].split(", ")
            y_coordinates_list.append((int(text_position[2]), int(text_position[3])))
        return Counter(y_coordinates_list).most_common(1)

    def _timestamp_to_frameno(self, time_ms):
        return round(time_ms * self.fps / 1000)

    def _unite_coordinates(self, coordinates_list):
        """
        给定一个坐标列表，将这个列表中相似的坐标统一为一个值
        e.g. 由于检测框检测的结果不是一致的，相同位置文字的坐标可能一次检测为(255,123,456,789)，另一次检测为(253,122,456,799)
        因此要对相似的坐标进行值的统一
        :param coordinates_list 包含坐标点的列表
        :return: 返回一个统一值后的坐标列表
        """
        if not coordinates_list:
            return coordinates_list
        # 按xmin排序后用滑动窗口，相似坐标的xmin差值在容忍范围内
        n = len(coordinates_list)
        indexed = sorted(enumerate(coordinates_list), key=lambda x: x[1][0])
        # parent数组用于并查集
        parent = list(range(n))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i

        def union(i, j):
            ri, rj = find(i), find(j)
            if ri != rj:
                # 保留较小索引的坐标作为代表
                if ri > rj:
                    ri, rj = rj, ri
                parent[rj] = ri

        # 滑动窗口：xmin已排序，只要xmin差值超过容忍度就移动左边界
        left = 0
        for right in range(n):
            while (
                left < right
                and indexed[right][1][0] - indexed[left][1][0]
                >= self.options.tolerant_pixel_x
            ):
                left += 1
            # 检查窗口内所有元素与当前元素是否相似
            for k in range(left, right):
                if self.__is_coordinate_similar(indexed[k][1], indexed[right][1]):
                    union(indexed[k][0], indexed[right][0])
        # 将所有坐标统一为其组代表的坐标
        result = list(coordinates_list)
        for i in range(n):
            result[i] = coordinates_list[find(i)]
        return result

    def _compute_image_similarity(self, image1, image2):
        """
        计算两张图片的余弦相似度
        """
        image1 = self.__get_thum(image1)
        image2 = self.__get_thum(image2)
        images = [image1, image2]
        vectors = []
        norms = []
        for image in images:
            vector = []
            for pixel_tuple in image.getdata():
                vector.append(average(pixel_tuple))
            vectors.append(vector)
            # linalg=linear（线性）+algebra（代数），norm则表示范数
            # 求图片的范数
            norms.append(linalg.norm(vector, 2))
        a, b = vectors
        a_norm, b_norm = norms
        # dot返回的是点积，对二维数组（矩阵）进行计算
        res = dot(a / a_norm, b / b_norm)
        return res

    def __is_coordinate_similar(self, coordinate1, coordinate2):
        """
        计算两个坐标是否相似，如果两个坐标点的xmin,xmax,ymin,ymax的差值都在像素点容忍度内
        则认为这两个坐标点相似
        """
        return (
            abs(coordinate1[0] - coordinate2[0]) < self.options.tolerant_pixel_x
            and abs(coordinate1[1] - coordinate2[1]) < self.options.tolerant_pixel_x
            and abs(coordinate1[2] - coordinate2[2]) < self.options.tolerant_pixel_y
            and abs(coordinate1[3] - coordinate2[3]) < self.options.tolerant_pixel_y
        )

    @staticmethod
    def __get_thum(image, size=(64, 64), greyscale=False):
        """
        对图片进行统一化处理
        """
        # 利用image对图像大小重新设置, Image.ANTIALIAS为高质量的
        image = image.resize(size, Image.ANTIALIAS)
        if greyscale:
            # 将图片转换为L模式，其为灰度图，其每个像素用8个bit表示
            image = image.convert("L")
        return image

    def update_progress(self, ocr=None, frame_extract=None, post=None):
        """
        更新进度条
        :param ocr ocr进度
        :param frame_extract 视频帧提取进度
        :param post 后处理进度
        """
        if ocr is not None:
            self.progress_ocr = max(0, min(100, ocr))  # Clamp value between 0 and 100
        if frame_extract is not None:
            self.progress_frame_extract = max(0, min(100, frame_extract))
        if post is not None:
            self.progress_post = max(0, min(100, post))
        # 通知所有监听器
        self.notify_progress_listeners()

    def _ocr_options(self):
        return {
            "REC_CHAR_TYPE": self.options.language,
            "DROP_SCORE": self.options.drop_score / 100.0,
            "SUB_AREA_DEVIATION_RATE": self.options.subtitle_area_deviation_rate / 100.0,
            "DEBUG_OCR_LOSS": self.options.debug_ocr_loss,
            "STREAM_SUBTITLES": self._subtitle_stream is not None,
            "MODEL_CONFIG": self.model_config,
            "PADDLE_DEVICE": self.hardware_accelerator.paddle_device,
            "MESSAGES": self.messages,
        }

    def start_subtitle_ocr_async(self):
        def get_ocr_progress():
            """
            获取ocr识别进度
            生产者在所有帧入队后发送 (-2, total_tasks) 告知总帧数
            消费者每处理一帧发送 (frame_no, processed_count)
            消费者处理完全部帧后发送 (-1, total_tasks)
            """
            notify = True
            total_tasks = None
            while True:
                value = progress_queue.get(block=True)
                if value is None:
                    return
                if isinstance(value, str):
                    self.append_output(value)
                    return
                if isinstance(value, subtitle_ocr.Observation):
                    if (
                        self._subtitle_stream is not None
                        and self._subtitle_stream_error is None
                    ):
                        try:
                            self._subtitle_stream.observe(
                                value.key, value.text, value.timestamp_ms
                            )
                        except Exception as error:  # noqa: BLE001
                            # Keep draining the queue so the worker can exit.
                            self._subtitle_stream_error = error
                    continue
                if notify:
                    self.append_output(self.messages["StartFindSub"])
                    notify = False
                # 生产者告知总帧数 value = (-2, total_tasks)
                if isinstance(value, tuple) and len(value) == 2 and value[0] == -2:
                    total_tasks = value[1]
                    continue
                # 终止条件
                if value == -1:
                    self.update_progress(ocr=100)
                    return
                if isinstance(value, tuple) and value[0] == -1:
                    self.update_progress(ocr=100)
                    return
                # value = (frame_no, processed_count)
                if isinstance(value, tuple) and len(value) == 2:
                    _, processed_count = value
                    if total_tasks and total_tasks > 0:
                        ocr_pct = min(99, processed_count / total_tasks * 100)
                    else:
                        ocr_pct = min(99, processed_count)
                    self.update_progress(ocr=ocr_pct)

        process, task_queue, progress_queue = subtitle_ocr.async_start(
            self.video_path, self.raw_subtitle_path, self.sub_area, self._ocr_options()
        )
        ProcessManager.instance().add_process(process)
        self.manage_process(process.pid)
        self.subtitle_ocr_task_queue = task_queue
        self.subtitle_ocr_progress_queue = progress_queue
        # 开启线程负责更新OCR进度
        self._ocr_progress_thread = Thread(target=get_ocr_progress, daemon=True)
        self._ocr_progress_thread.start()
        return process

    def srt2txt(self, srt_file):
        subs = pysrt.open(srt_file, encoding="utf-8")
        output_path = Path(srt_file).with_suffix(".txt")
        with open(output_path, "w", encoding="utf-8") as f:
            f.writelines(f"{sub.text}\n" for sub in subs)

    def append_output(self, *args):
        """输出信息到控制台
        Args:
            *args: 要输出的内容，多个参数将用空格连接
        """
        print(*args)

    def add_progress_listener(self, listener):
        """
        添加进度监听器

        Args:
            listener: 一个回调函数，接收参数 (progress_ocr, progress_frame_extract, progress_total, isFinished)
        """
        if listener not in self.progress_listeners:
            self.progress_listeners.append(listener)

    def remove_progress_listener(self, listener):
        """
        移除进度监听器

        Args:
            listener: 要移除的监听器函数
        """
        if listener in self.progress_listeners:
            self.progress_listeners.remove(listener)

    def notify_progress_listeners(self):
        """
        通知所有进度监听器当前进度
        """
        for listener in self.progress_listeners:
            try:
                listener(
                    self.progress_ocr,
                    self.progress_frame_extract,
                    self.progress_total,
                    self.isFinished,
                    self.progress_post,
                )
            except Exception:
                traceback.print_exc()

    @staticmethod
    def manage_process(pid):
        pass


if __name__ == "__main__":
    from backend.preferences import (
        extraction_options_from_preferences,
        interface_language,
        load_preferences,
    )

    multiprocessing.set_start_method("spawn")
    preferences = load_preferences()
    tr = load_translations(interface_language(preferences))
    # 提示用户输入视频路径
    video_path = input(f"{tr['Main']['InputVideo']}").strip()
    # 提示用户输入字幕区域
    try:
        y_min, y_max, x_min, x_max = map(
            int, input(f"{tr['Main']['ChooseSubArea']} (ymin ymax xmin xmax)：").split()
        )
        subtitle_area = SubtitleArea(y_min, y_max, x_min, x_max)
    except ValueError:
        subtitle_area = None
    # 新建字幕提取对象
    se = SubtitleExtractor(
        video_path,
        options=extraction_options_from_preferences(preferences),
        messages=tr["Main"],
        confirm=lambda prompt: input(prompt).strip() == "y",
    )
    se.sub_area = subtitle_area
    # 开始提取字幕
    se.run()
