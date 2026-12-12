"""Benchmark-only adapters around the real Accurate loop and Paddle predictors."""

from collections import Counter, defaultdict, deque
from contextlib import ExitStack, contextmanager
from queue import Queue
from time import perf_counter_ns
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np
import paddle

from backend import main
from backend.tools import ocr, subtitle_ocr

STRATEGIES = (
    "exhaustive",
    "published",
    "exact_recognition",
    "roi",
    "roi_exact",
    "structural",
    "batched",
)


class Timings:
    def __init__(self, synchronize=False):
        self.samples = defaultdict(list)
        self.children = []
        self.synchronize = synchronize

    @contextmanager
    def phase(self, name, *, device=False):
        sync = self.synchronize and device
        if sync:
            paddle.device.synchronize("gpu:0")
        start = perf_counter_ns()
        self.children.append(0)
        try:
            yield
        finally:
            if sync:
                paddle.device.synchronize("gpu:0")
            elapsed = perf_counter_ns() - start
            child = self.children.pop()
            self.samples[name].append((elapsed / 1e6, (elapsed - child) / 1e6))
            if self.children:
                self.children[-1] += elapsed

    def wrap(self, name, operation, *, device=False):
        def measured(*args, **kwargs):
            with self.phase(name, device=device):
                return operation(*args, **kwargs)

        return measured


class Capture:
    def __init__(self, source, profile, detector):
        self.source = source
        self.profile = profile
        self.detector = detector
        self.pending = deque()
        self.position = None

    def __getattr__(self, key):
        return getattr(self.source, key)

    def get(self, prop):
        if prop == cv2.CAP_PROP_POS_MSEC and self.position is not None:
            return self.position
        return self.source.get(prop)

    def read(self):
        p = self.profile
        if not self.pending:
            group = []
            batch = p.strategy == "batched"
            for _ in range(p.batch_size if batch else 1):
                with p.times.phase("decode"):
                    ok, frame = self.source.read()
                if not ok:
                    break
                group.append((frame, self.source.get(cv2.CAP_PROP_POS_MSEC)))
            if not group:
                return False, None
            if batch:
                with p.times.phase("detect", device=True):
                    results = list(
                        self.detector.text_detector.predict(
                            [f for f, _ in group], batch_size=p.batch_size
                        )
                    )
                p.counts["detector_calls"] += 1
                p.counts["detected_frames"] += len(group)
                boxes = [r["dt_polys"] for r in results]
            else:
                boxes = [None]
            self.pending.extend(zip(group, boxes, strict=True))
        (frame, self.position), p.batch_boxes = self.pending.popleft()
        p.counts["decoded_frames"] += 1
        return True, frame


class Profile:
    def __init__(self, extractor, strategy, *, margin, edge_fraction, batch_size, sync):
        self.extractor = extractor
        self.strategy = strategy
        self.margin = margin
        self.edge_fraction = edge_fraction
        self.batch_size = batch_size
        self.times = Timings(sync)
        self.counts = Counter(
            dict.fromkeys(
                (
                    "decoded_frames",
                    "detector_calls",
                    "detected_frames",
                    "recognizer_calls",
                    "recognized_regions",
                    "recognition_batches",
                    "cache_hits",
                ),
                0,
            )
        )
        self.frames = []
        self.batch_boxes = None
        self.last_edges = self.anchor_edges = None

    def roi(self, frame):
        h, w = frame.shape[:2]
        a = self.extractor.sub_area
        x, y = max(0, a.xmin - self.margin), max(0, a.ymin - self.margin)
        return frame[
            y : min(h, a.ymax + self.margin), x : min(w, a.xmax + self.margin)
        ], (x, y)

    def compare(self, previous, frame):
        if self.strategy in {"exhaustive", "roi", "batched"}:
            return False
        if self.strategy == "structural":

            def edges(image):
                crop, _ = self.roi(image)
                return cv2.Canny(cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY), 60, 120)

            if self.anchor_edges is None:
                self.anchor_edges = self.last_edges = edges(previous)
            current = edges(frame)
            reuse = all(
                np.count_nonzero(current != reference)
                <= self.edge_fraction * current.size
                for reference in (self.anchor_edges, self.last_edges)
            )
            self.last_edges = current
            if not reuse:
                self.anchor_edges = current
        elif self.strategy == "roi_exact":
            reuse = np.array_equal(self.roi(previous)[0], self.roi(frame)[0])
        else:
            reuse = np.array_equal(previous, frame)
        if reuse:
            self.frames[-1]["lines"] = self.frames[-2]["lines"]
            self.frames[-1]["reuse"] = "frame"
            self.counts["cache_hits"] += 1
        return reuse

    def instrument(self, stack, obj, key, name):
        operation = getattr(obj, key)
        stack.enter_context(patch.object(obj, key, self.times.wrap(name, operation)))

    @contextmanager
    def accurate(self):
        ex = self.extractor
        times = self.times
        with ExitStack() as stack:

            def replace(obj, key, fn):
                stack.enter_context(patch.object(obj, key, fn))

            create_detector = main.SubtitleDetect

            def detector(*args):
                with times.phase("detector_init", device=True):
                    instance = create_detector(*args)
                predictor = instance.text_detector.paddlex_predictor
                replace(
                    predictor,
                    "runner",
                    times.wrap("detector_forward", predictor.runner, device=True),
                )
                detect = instance.detect_subtitle

                def predict(frame):
                    if self.strategy == "batched":
                        return self.batch_boxes, 0
                    crop, origin = (frame, (0, 0))
                    if self.strategy in {"roi", "roi_exact"}:
                        crop, origin = self.roi(frame)
                    with times.phase("detect", device=True):
                        boxes, elapsed = detect(crop)
                    self.counts["detector_calls"] += 1
                    self.counts["detected_frames"] += 1
                    if boxes.size and origin != (0, 0):
                        boxes = boxes.astype(np.int32) + np.asarray(
                            origin, dtype=np.int32
                        )
                    return boxes, elapsed

                replace(instance, "detect_subtitle", predict)
                replace(ex, "video_cap", Capture(ex.video_cap, self, instance))
                return instance

            create_rec = ocr.TextRecognition

            def recognizer(**kwargs):
                with times.phase("recognizer_init", device=True):
                    model = create_rec(**kwargs)
                predictor = model.paddlex_predictor
                replace(
                    predictor,
                    "runner",
                    times.wrap("recognition_forward", predictor.runner, device=True),
                )
                operation = model.predict
                key = saved = None

                def predict(crops, *, batch_size):
                    nonlocal key, saved
                    if self.strategy == "exact_recognition":
                        with times.phase("recognition_cache"):
                            current = (
                                batch_size,
                                tuple(
                                    (c.dtype.str, c.shape, c.tobytes()) for c in crops
                                ),
                            )
                            if current == key:
                                self.frames[-1]["reuse"] = "recognition"
                                self.counts["cache_hits"] += 1
                                return saved
                    with times.phase("recognition_predict", device=True):
                        result = list(operation(crops, batch_size=batch_size))
                    self.counts["recognizer_calls"] += 1
                    self.counts["recognition_batches"] = len(
                        times.samples["recognition_forward"]
                    )
                    self.counts["recognized_regions"] += len(crops)
                    if self.strategy == "exact_recognition":
                        with times.phase("recognition_cache"):
                            key = current
                            saved = [
                                {"rec_score": r["rec_score"], "rec_text": r["rec_text"]}
                                for r in result
                            ]
                    return result

                replace(model, "predict", predict)
                return model

            classify = subtitle_ocr.classify_lines

            def classify_frame(*args):
                with times.phase("classify"):
                    lines = list(classify(*args))
                self.frames[-1]["lines"] = [
                    {
                        "text": l.text,
                        "coordinate": list(l.coordinate),
                        "score": l.prob,
                        "rejection": l.rejection,
                    }
                    for l in lines
                ]
                return lines

            timestamp = main.frame_timestamp_ms

            def begin_frame(*args):
                with times.phase("timestamp"):
                    position = timestamp(*args)
                self.frames.append(
                    {"timestamp_ms": position, "reuse": None, "lines": []}
                )
                return position

            ex.ocr = main.OcrRecogniser(
                ex.model_config, ex.hardware_accelerator.paddle_device
            )
            self.instrument(stack, ex.ocr, "crop_by_polys", "crop")
            self.instrument(stack, ex.ocr, "_format_results", "format_regions")
            self.instrument(stack, ex.ocr, "recognize_regions", "recognize_regions")
            stack.enter_context(
                patch.object(
                    ocr, "sorted", times.wrap("region_sort", sorted), create=True
                )
            )
            self.instrument(stack, main, "SubtitleWindow", "window_construction")
            self.instrument(stack, ex.subtitle_ocr_task_queue, "put", "queue_put")
            replace(main, "SubtitleDetect", detector)
            replace(ocr, "TextRecognition", recognizer)
            replace(main, "array_equal", times.wrap("compare", self.compare))
            replace(subtitle_ocr, "classify_lines", classify_frame)
            replace(main, "frame_timestamp_ms", begin_frame)
            with times.phase("accurate"):
                yield

    def microbenchmark(self, target, rounds):
        """Repeat primitive operations on the same pair of source frames and warm models."""
        ex = self.extractor
        cap = cv2.VideoCapture(ex.video_path)
        ex.video_cap = cap
        ex.subtitle_ocr_task_queue = Queue()
        samples = {}
        try:
            _, fps, _, _ = main.read_video_metadata(cap, ex.video_path)
            options = SimpleNamespace(**ex._ocr_options())
            with self.accurate():
                detector = main.SubtitleDetect(
                    ex.model_config, ex.hardware_accelerator.paddle_device
                )
                for label in rounds:
                    offsets = {k: len(v) for k, v in self.times.samples.items()}
                    main.seek_video_frame(cap, max(1, target))
                    ok, previous = ex.video_cap.read()
                    frame = previous
                    if ok and target:
                        ok, frame = ex.video_cap.read()
                    if not ok:
                        raise RuntimeError(f"Cannot read microbenchmark frame {target}")
                    with self.times.phase("compare"):
                        np.array_equal(previous, frame)
                    timestamp = main.frame_timestamp_ms(ex.video_cap, target + 1, fps)
                    boxes, _ = detector.detect_subtitle(frame)
                    if len(boxes):
                        recognized = ex.ocr.recognize_regions(frame, boxes.tolist())
                        list(
                            subtitle_ocr.classify_lines(
                                *recognized, ex.sub_area, options
                            )
                        )
                    main.SubtitleWindow(
                        timestamp, timestamp + max(1, round(1000 / fps)), target + 1
                    )
                    samples[label] = {
                        k: v[offsets.get(k, 0) :]
                        for k, v in self.times.samples.items()
                        if len(v) > offsets.get(k, 0)
                    }
        finally:
            cap.release()
        return {
            "frame_index": target,
            "rounds_ms": samples,
            "counts": self.counts,
            "detector_init_ms": self.times.samples["detector_init"],
            "frames": self.frames,
        }

    def run(self, level, folder):
        ex = self.extractor
        extract = ex.extract_frame_by_det

        def profiled():
            with self.accurate():
                extract()

        with ExitStack() as stack:
            self.instrument(stack, ex, "generate_subtitle_file", "generate_srt")
            self.instrument(stack, ex, "_publish_subtitle_files", "publish")
            if level == "end_to_end":
                if not ex.hardware_accelerator.has_cuda():
                    raise ValueError(
                        "The normal CPU route uses VideoSubFinder; use --level isolated"
                    )
                start = ex.start_subtitle_ocr_async

                def start_worker():
                    with self.times.phase("worker_start"):
                        worker = start()
                    self.instrument(stack, worker, "join", "worker_join")
                    return worker

                stack.enter_context(patch.object(ex, "extract_frame_by_det", profiled))
                stack.enter_context(
                    patch.object(ex, "start_subtitle_ocr_async", start_worker)
                )
                ex.run()
            else:
                cap = cv2.VideoCapture(ex.video_path)
                stack.callback(cap.release)
                ex.video_cap = cap
                ex.frame_count, ex.fps, ex.frame_width, ex.frame_height = (
                    main.read_video_metadata(cap, ex.video_path)
                )
                tasks, results, progress = Queue(), Queue(), Queue()
                ex.subtitle_ocr_task_queue = tasks
                ex.raw_subtitle_path = str(folder / "raw.txt")
                options = SimpleNamespace(**ex._ocr_options())
                profiled()
                tasks.put((ex.frame_count, -1, None, None, None, None))
                with self.times.phase("producer_local"):
                    subtitle_ocr.ocr_task_producer(
                        results, tasks, progress, ex.video_path, ex.sub_area, options
                    )
                with self.times.phase("consumer_local"):
                    subtitle_ocr.ocr_task_consumer(
                        results, ex.raw_subtitle_path, ex.sub_area, options, progress
                    )
                ex._publish_subtitle_files()
