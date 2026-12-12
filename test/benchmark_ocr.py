"""Run with python -m test.benchmark_ocr --help. All strategies are test-only."""

import argparse
import gc
import hashlib
import json
import os
import platform
import random
import statistics
import subprocess
import sys
import tempfile
import threading
import zipfile
from dataclasses import asdict
from datetime import datetime
from enum import Enum
from importlib.metadata import version
from math import ceil
from pathlib import Path
from time import perf_counter_ns

import cv2
import imageio_ffmpeg
import paddle
import psutil
import pysrt

from test.ocr_corpus import FIXTURES, ROOT, make_fixture
from test.ocr_fidelity import compare_runs, score_cues

REFERENCE = "b0383f82a67f47341403d8b8283e86bbd439d2fa"


def save(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False),
        encoding="utf-8",
    )


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def phase_statistics(samples):
    statistics_by_phase = {}
    for phase, observations in samples.items():
        inclusive, exclusive = zip(*observations, strict=True)
        statistics_by_phase[phase] = {
            "calls": len(inclusive),
            "inclusive_total_ms": sum(inclusive),
            "exclusive_total_ms": sum(exclusive),
            "inclusive_median_ms": statistics.median(inclusive),
            "inclusive_p95_ms": sorted(inclusive)[ceil(len(inclusive) * 0.95) - 1],
        }
    return statistics_by_phase


def metadata(ex, args):
    from backend import BASE_DIR

    def git(*args):
        return subprocess.check_output(
            ["git", "-C", str(ROOT), *args], text=True
        ).strip()

    engine = Path(BASE_DIR)
    files = (
        "main.py",
        "tools/subtitle_ocr.py",
        "tools/ocr.py",
        "tools/subtitle_detect.py",
        "tools/subtitle_timeline.py",
        "tools/video_capture.py",
    )
    # Identify the measured sources even when running against a historical git archive.
    revisions = {git("rev-parse", "HEAD")}
    if (
        subprocess.run(
            ["git", "-C", str(ROOT), "cat-file", "-e", REFERENCE],
            stderr=subprocess.DEVNULL,
            check=False,
        ).returncode
        == 0
    ):
        revisions.add(REFERENCE)

    def matches_source(revision, name):
        blob = subprocess.check_output(
            ["git", "-C", str(ROOT), "show", f"{revision}:backend/{name}"]
        )
        return blob.replace(b"\r\n", b"\n") == (engine / name).read_bytes().replace(
            b"\r\n", b"\n"
        )

    matches = [
        rev for rev in revisions if all(matches_source(rev, name) for name in files)
    ]
    models = {}
    for role in ("DET", "REC"):
        folder = Path(getattr(ex.model_config, f"{role}_MODEL_PATH"))
        models[role] = {
            "name": getattr(ex.model_config, f"{role}_MODEL_NAME"),
            "sha256": {p.name: sha256(p) for p in sorted(folder.glob("inference.*"))},
        }
    cuda = ex.hardware_accelerator.has_cuda()
    return {
        "engine_source_matches": matches,
        "engine_source_sha256": {f: sha256(engine / f) for f in files},
        "benchmark_source_sha256": {
            p.name: sha256(p)
            for p in (
                Path(__file__),
                *(ROOT / "test").glob("ocr_*.py"),
                ROOT / "test/test_extraction.py",
            )
        },
        "device": ex.hardware_accelerator.paddle_device,
        "models": models,
        "gpu": paddle.device.cuda.get_device_name() if cuda else None,
        "cuda_runtime": paddle.version.cuda() if cuda else None,
        "cudnn": paddle.version.cudnn() if cuda else None,
        "ffmpeg": subprocess.check_output(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-version"], text=True
        ).splitlines()[0],
        "python": platform.python_version(),
        "platform": platform.platform(),
        "versions": {
            p: version(p)
            for p in (
                "paddleocr",
                "paddlex",
                "numpy",
                "opencv-contrib-python",
                "pillow",
            )
        }
        | {"paddle": paddle.__version__},
        "options": {
            k: v.value if isinstance(v, Enum) else v
            for k, v in asdict(ex.options).items()
        },
        "arguments": vars(args),
        "memory_scope": "RSS sum of live process tree sampled every 50 ms; VRAM is parent Paddle allocator peak reserved",
        "timing_scope": "wall includes fresh model construction; phase samples are [inclusive_ms, exclusive_ms] on the calling thread",
    }


def video_manifest(path, area):
    from backend.tools.video_capture import read_video_metadata

    cap = cv2.VideoCapture(str(path))
    try:
        n, fps, w, h = read_video_metadata(cap, str(path))
        ymin, ymax, xmin, xmax = area
        if not (0 <= ymin < ymax <= h and 0 <= xmin < xmax <= w):
            raise ValueError(f"Selection {area} lies outside the {w} x {h} source")
        pts = []
        while cap.read()[0]:
            pts.append(cap.get(cv2.CAP_PROP_POS_MSEC))
        if len(pts) != n:
            raise RuntimeError(f"Decoded {len(pts)} of {n} input frames")
        return {
            "frame_count": n,
            "width": w,
            "height": h,
            "pts_ms": pts,
            "selection": area,
            "duration_ms": pts[-1] + 1000 / fps,
        }
    finally:
        cap.release()


def run_once(video, manifest, folder, strategy, args, options):
    from backend import main
    from test.ocr_profile import Profile

    folder.mkdir()
    gc.collect()
    ex = main.SubtitleExtractor(str(video), options=options)
    ex.sub_area = main.SubtitleArea(*manifest["selection"])
    ex.subtitle_output_path = str(folder / "subtitles.srt")
    cuda = ex.hardware_accelerator.has_cuda()
    if cuda != (args.device == "cuda"):
        raise RuntimeError(
            f"Requested {args.device}, got {ex.hardware_accelerator.paddle_device}"
        )
    profile = Profile(
        ex,
        strategy,
        margin=args.margin,
        edge_fraction=args.edge_fraction,
        batch_size=args.batch_size,
        sync=args.sync,
    )
    proc = psutil.Process()
    peak = 0
    stop = threading.Event()

    def sample():
        nonlocal peak
        while True:
            rss = 0
            for child in [proc, *proc.children(recursive=True)]:
                try:
                    rss += child.memory_info().rss
                except psutil.NoSuchProcess:
                    pass
            peak = max(peak, rss)
            if stop.wait(0.05):
                break

    sampler = threading.Thread(target=sample)
    if cuda:
        paddle.device.cuda.reset_max_memory_reserved()
    manager = main.ProcessManager.instance()
    registered = set(manager.processes)
    sampler.start()
    started = perf_counter_ns()
    try:
        profile.run(args.level, folder)
    except RuntimeError as err:
        if (
            str(err) != "No subtitles were recognized in the selected area."
            or Path(ex.subtitle_output_path).exists()
        ):
            raise
    finally:
        elapsed = (perf_counter_ns() - started) / 1e6
        stop.set()
        sampler.join()
        for key in set(manager.processes) - registered:
            manager.remove_process(key)
    frames = profile.frames
    if len(frames) != manifest["frame_count"]:
        raise RuntimeError(
            f"Accurate observed {len(frames)} of {manifest['frame_count']} frames"
        )
    if "cues" in manifest and any(
        abs(frame["timestamp_ms"] - pts) > 1
        for frame, pts in zip(frames, manifest["pts_ms"], strict=True)
    ):
        raise ValueError(f"Decoded timestamps differ from authored PTS in {video}")
    srt = Path(ex.subtitle_output_path)
    cues = (
        [
            {"start_ms": c.start.ordinal, "end_ms": c.end.ordinal, "text": c.text}
            for c in pysrt.open(str(srt), encoding="utf-8")
        ]
        if srt.exists()
        else []
    )
    return {
        "strategy": strategy,
        "wall_time_ms": elapsed,
        "realtime_factor": elapsed / manifest["duration_ms"],
        "peak_ram_bytes": peak,
        "peak_vram_bytes": paddle.device.cuda.max_memory_reserved() if cuda else None,
        "counts": profile.counts,
        "phase_samples_ms": profile.times.samples,
        "phase_statistics": phase_statistics(profile.times.samples),
        "frames": frames,
        "cues": cues,
        "published": srt.exists(),
        "fidelity": score_cues(manifest, cues) if "cues" in manifest else None,
    }


def main_cli():
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    from test.ocr_profile import STRATEGIES

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--historical",
        action="store_true",
        help="Run the engine and models from b0383f82",
    )
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--fixture", choices=(*FIXTURES, "all"), nargs="+")
    source.add_argument(
        "--video", help="Independent local video; requires --area YMIN YMAX XMIN XMAX"
    )
    parser.add_argument("--area", type=int, nargs=4)
    parser.add_argument(
        "--strategy", choices=(*STRATEGIES, "all"), nargs="+", default=["published"]
    )
    parser.add_argument(
        "--level", choices=("micro", "isolated", "end_to_end"), default="isolated"
    )
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    parser.add_argument("--warmup", type=int, default=2)
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument(
        "--cycles", type=int, default=1, help="72 frames per fixture cycle"
    )
    parser.add_argument("--margin", type=int, default=24)
    parser.add_argument(
        "--edge-fraction",
        type=float,
        default=0.001,
        help="Experimental Canny pixel-change fraction",
    )
    parser.add_argument(
        "--batch-size", type=int, default=2, help="Number of frames per detection batch"
    )
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument(
        "--sync", action="store_true", help="Synchronize CUDA for diagnostic timings"
    )
    parser.add_argument(
        "--output", help="New report directory (must not already exist)"
    )
    args = parser.parse_args()
    if (
        args.warmup < 0
        or min(args.repeat, args.cycles, args.batch_size) < 1
        or args.margin < 0
        or not 0 <= args.edge_fraction <= 1
        or bool(args.video) != bool(args.area)
        or (args.device == "cpu" and (args.sync or args.level == "end_to_end"))
    ):
        parser.error(
            "Invalid run counts, strategy parameters, device/level combination or video selection"
        )
    if args.historical:
        if args.video:
            args.video = str(Path(args.video).resolve(strict=True))
        if args.output:
            args.output = str(Path(args.output).resolve())
        with tempfile.TemporaryDirectory(prefix="vse-reference-") as directory:
            archive = Path(directory) / "reference.zip"
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(ROOT),
                    "archive",
                    "-o",
                    str(archive),
                    REFERENCE,
                    "--",
                    "backend/*.py",
                    "backend/tools/*.otf",
                    "backend/interface",
                    "backend/configs",
                    "backend/models/V6/PP-OCRv6_medium_det_infer",
                    "backend/models/V6/PP-OCRv6_medium_rec_infer",
                ],
                check=True,
            )
            with zipfile.ZipFile(archive) as snapshot:
                snapshot.extractall(directory)
            # Spawn also imports the historical backend when the OCR worker starts.
            env = dict(
                os.environ,
                PYTHONPATH=os.pathsep.join(
                    [str(ROOT), os.environ.get("PYTHONPATH", "")]
                ),
            )
            subprocess.run(
                [
                    sys.executable,
                    "-c",
                    (
                        "import argparse,json,sys; from test.benchmark_ocr import run; "
                        "run(argparse.Namespace(**json.load(sys.stdin)))"
                    ),
                ],
                cwd=directory,
                env=env,
                input=json.dumps(vars(args)),
                text=True,
                check=True,
            )
        return
    run(args)


def run(args):
    from backend import main
    from test.ocr_profile import STRATEGIES, Profile

    root = Path(
        args.output or ROOT / "output" / datetime.now().strftime("ocr-%Y%m%d-%H%M%S-%f")
    ).resolve()
    root.mkdir(parents=True)
    options = main.ExtractionOptions(
        mode="accurate",
        language="chinese_cht",
        hardware_acceleration=args.device == "cuda",
        word_segmentation=args.level == "end_to_end",
    )
    save(
        root / "configuration.json",
        metadata(main.SubtitleExtractor("", options=options), args),
    )
    requested = STRATEGIES if "all" in args.strategy else args.strategy
    variants = list(dict.fromkeys(["exhaustive", "published", *requested]))
    if "roi_exact" in variants and "roi" not in variants:
        variants.append("roi")
    fixtures = args.fixture or ["static"]
    scenes = ["input"] if args.video else FIXTURES if "all" in fixtures else fixtures
    rng = random.Random(args.seed)
    summary = {}
    for name in scenes:
        scene = root / name
        scene.mkdir()
        if args.video:
            video = Path(args.video).resolve(strict=True)
            manifest = video_manifest(video, args.area)
        else:
            video = scene / "fixture.mp4"
            manifest = make_fixture(video, name, args.cycles)
        manifest["sha256"] = sha256(video)
        save(scene / "manifest.json", manifest)
        records = {v: [] for v in variants}
        rounds = [
            "first",
            *(f"warm-{i + 1}" for i in range(args.warmup)),
            *(f"sample-{i + 1}" for i in range(args.repeat)),
        ]
        if args.level == "micro":
            ex = main.SubtitleExtractor(str(video), options=options)
            if ex.hardware_accelerator.has_cuda() != (args.device == "cuda"):
                raise RuntimeError(
                    f"Requested {args.device}, got {ex.hardware_accelerator.paddle_device}"
                )
            ex.sub_area = main.SubtitleArea(*manifest["selection"])
            profile = Profile(
                ex,
                "exhaustive",
                margin=args.margin,
                edge_fraction=args.edge_fraction,
                batch_size=1,
                sync=args.sync,
            )
            cue = next(iter(manifest.get("cues", [])), None)
            target = (
                (cue["start_frame"] + cue["end_frame"] - 1) // 2
                if cue
                else manifest["frame_count"] // 2
            )
            save(scene / "micro.json", profile.microbenchmark(target, rounds))
            continue
        for label in rounds:
            order = variants.copy()
            rng.shuffle(order)
            runs = {}
            for variant in order:
                folder = scene / f"{label}-{variant}"
                run = run_once(video, manifest, folder, variant, args, options)
                save(folder / "run.json", run)
                runs[variant] = run
            for variant, run in runs.items():
                comparisons = {"exhaustive": compare_runs(runs["exhaustive"], run)}
                if variant == "roi_exact":
                    comparisons["roi"] = compare_runs(runs["roi"], run)
                save(scene / f"{label}-{variant}" / "comparisons.json", comparisons)
                if label.startswith("sample"):
                    records[variant].append(run["wall_time_ms"])
            print(f"Completed {name} {label}", flush=True)
        summary[name] = {
            v: {
                "wall_time_ms": t,
                "median_ms": statistics.median(t),
                "min_ms": min(t),
                "max_ms": max(t),
            }
            for v, t in records.items()
        }
        save(root / "summary.json", summary)
    print(root)


if __name__ == "__main__":
    main_cli()
