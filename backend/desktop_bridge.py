import ctypes
import json
import logging
import multiprocessing
import os
import re
import select
import sys
import tempfile
import time
from collections.abc import Callable
from enum import Enum
from pathlib import Path
from typing import TextIO

from backend.extraction_options import (
    EXTRACTION_MODES,
    EXTRACTION_RANGES,
    SUBTITLE_LANGUAGES,
)
from backend.localization import load_translations
from backend.preferences import (
    extraction_options_from_preferences,
    extraction_options_with_overrides,
    interface_language,
    load_preferences,
    save_extraction_defaults,
    save_preferences,
)
from backend.tools.constant import VideoSubFinderDecoder

_LEGACY_LOCALES = {"ch": "zh-Hans", "chinese_cht": "zh-Hant", "japan": "ja"}
_DESKTOP_OPTIONS = (
    "language",
    "mode",
    "hardware_acceleration",
    "generate_txt",
    "subtitle_area",
    "extract_frequency",
    "threshold_text_similarity",
    "drop_score",
    "subtitle_area_deviation_rate",
    "delete_empty_timestamp",
    "word_segmentation",
    "video_sub_finder_cpu_cores",
    "video_sub_finder_decoder",
)


def _locale(preferences: dict) -> str:
    desktop = preferences.get("Desktop")
    saved = desktop.get("Locale") if isinstance(desktop, dict) else None
    if isinstance(saved, str):
        return saved

    legacy = interface_language(preferences, default="en")
    return _LEGACY_LOCALES.get(legacy, legacy)


def _protocol_output() -> TextIO:
    # Keep one private writer for JSON. Python, OCR libraries and spawned children
    # can use normal stdout for diagnostic output, which goes to stderr here.
    sys.stdout.flush()
    stream = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8")
    os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
    if sys.platform == "win32":
        from msvcrt import get_osfhandle

        set_handle = ctypes.WinDLL("kernel32", use_last_error=True).SetStdHandle
        set_handle.argtypes = [ctypes.c_ulong, ctypes.c_void_p]
        set_handle.restype = ctypes.c_int
        if not set_handle(-11, get_osfhandle(sys.stderr.fileno())):
            raise ctypes.WinError(ctypes.get_last_error())
    return stream


def _emit(stream: TextIO, message: dict) -> None:
    stream.write(json.dumps(message, ensure_ascii=False, allow_nan=False) + "\n")
    stream.flush()


def _option_values(preferences: dict) -> dict:
    options = extraction_options_from_preferences(preferences)
    values = {}
    for name in _DESKTOP_OPTIONS:
        value = getattr(options, name)
        values[name] = value.value if isinstance(value, Enum) else value
    return values


def _desktop_overrides(options: dict) -> dict:
    if not isinstance(options, dict):
        raise TypeError("Desktop extraction options must be an object.")
    unsupported = options.keys() - _DESKTOP_OPTIONS
    if unsupported:
        names = ", ".join(sorted(unsupported))
        raise ValueError(f"Unknown desktop extraction options: {names}.")
    return options


def _settings() -> dict:
    preferences = load_preferences()
    return {
        "locale": _locale(preferences),
        "options": _option_values(preferences),
        "output_directory": _output_directory(preferences),
        "languages": SUBTITLE_LANGUAGES,
        "modes": EXTRACTION_MODES,
        "decoders": [decoder.value for decoder in VideoSubFinderDecoder],
        "ranges": {
            name: EXTRACTION_RANGES[name]
            for name in _DESKTOP_OPTIONS
            if name in EXTRACTION_RANGES
        },
    }


def _output_directory(preferences: dict) -> str | None:
    main = preferences.get("Main")
    directory = main.get("SaveDirectory") if isinstance(main, dict) else None
    return directory if isinstance(directory, str) and directory else None


def _preview_session(stream: TextIO) -> None:
    from backend.desktop_preview import PreviewSession

    session = PreviewSession()
    try:
        for line in sys.stdin:
            try:
                request = json.loads(line)
                action = request["action"]
                path = request["path"]
                if action == "frame":
                    reply = session.frame(path, request["frame"])
                elif action == "dimensions":
                    reply = session.dimensions(path)
                elif action == "release":
                    session.release(path)
                    reply = None
                else:
                    raise ValueError(f"Unknown preview request: {action!r}.")
            except Exception as error:
                logging.getLogger(__name__).exception("Desktop engine request failed")
                _emit(
                    stream,
                    {"type": "error", "code": "previewFailed", "detail": str(error)},
                )
            else:
                _emit(stream, {"type": "reply", "value": reply})
    finally:
        session.close()


def _subtitle_area(path: str, region):
    if region is None:
        return None

    import cv2

    from backend.bean.subtitle_area import SubtitleArea
    from backend.tools.video_capture import read_video_metadata

    if (
        not isinstance(region, list)
        or len(region) != 4
        or any(type(edge) is not int for edge in region)
    ):
        raise ValueError("A subtitle region requires four integer pixel coordinates.")
    xmin, ymin, xmax, ymax = region
    capture = cv2.VideoCapture(path)
    try:
        metadata = read_video_metadata(capture, path)
    finally:
        capture.release()
    if not (0 <= xmin < xmax <= metadata.width and 0 <= ymin < ymax <= metadata.height):
        raise ValueError("The subtitle region falls outside the video.")
    return SubtitleArea(ymin, ymax, xmin, xmax)


def _control_ready() -> Callable[[], bool]:
    if sys.platform != "win32":
        return lambda: bool(select.select([sys.stdin], [], [], 0)[0])

    from msvcrt import get_osfhandle

    # A blocking read on inherited stdin can stall OpenBLAS loading in a worker.
    handle = get_osfhandle(sys.stdin.fileno())
    peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
    peek.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_ulong,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    peek.restype = ctypes.c_int

    def pipe_ready() -> bool:
        available = ctypes.c_ulong()
        if peek(handle, None, 0, None, ctypes.byref(available), None):
            return available.value > 0
        code = ctypes.get_last_error()
        if code in {109, 232}:  # ERROR_BROKEN_PIPE, ERROR_NO_DATA
            return True
        raise ctypes.WinError(code)

    return pipe_ready


def _extract(request: dict, stream: TextIO) -> dict:
    from backend.tools.subtitle_extractor_remote_call import SubtitleExtractorRemoteCall

    preferences = load_preferences()
    overrides = _desktop_overrides(request["options"])
    options = extraction_options_with_overrides(
        {}, _option_values(preferences) | overrides
    )
    path = request["path"]
    region = _subtitle_area(path, request.get("region"))
    directory = request.get("output_directory", _output_directory(preferences))
    output = (
        str(Path(directory) / Path(path).with_suffix(".srt").name)
        if isinstance(directory, str) and directory
        else None
    )
    messages = load_translations("en")["Main"]

    control_ready = _control_ready()
    cancelled = False
    prepared = False
    publishing = False
    call = SubtitleExtractorRemoteCall()
    errors = []
    call.register_error_callback(errors.append)
    call.register_log_callback(
        lambda args: _emit(stream, {"type": "log", "message": " ".join(map(str, args))})
    )

    def progress(ocr, frames, _total, _finished, post):
        _emit(stream, {"type": "progress", "ocr": ocr, "frames": frames, "post": post})

    def subtitles(closed, provisional):
        _emit(
            stream,
            {
                "type": "subtitles",
                "closed": [
                    {"start": start, "end": end, "text": text}
                    for start, end, text in closed
                ],
                "provisional": (
                    {"start": provisional[0], "text": provisional[1]}
                    if provisional is not None
                    else None
                ),
            },
        )

    def prepare(cues):
        nonlocal prepared
        prepared = True
        _emit(stream, {"type": "prepared", "cues": cues})

    call.register_update_progress_callback(progress)
    call.register_subtitle_callback(subtitles)
    call.register_prepared_callback(prepare)
    stage = tempfile.TemporaryDirectory(prefix=".vse-", dir=Path(output or path).parent)
    try:
        call.start(
            path,
            output_path=output,
            sub_area=region,
            options=options,
            messages=messages,
            publication_directory=Path(stage.name),
        )
        while True:
            exit_code = call.exit_code
            if call.dispatch_pending() and exit_code is not None:
                break
            if not publishing and not cancelled and control_ready():
                line = sys.stdin.readline()
                if not line:
                    call.cancel()
                    cancelled = True
                else:
                    if not prepared:
                        raise RuntimeError("The extraction is not ready to save.")
                    call.publish(json.loads(line)["cues"])
                    publishing = True
            time.sleep(0.04)

        if call.exit_code == 0 and call.output_path and call.output_digest:
            return {
                "status": "completed",
                "path": str(Path(call.output_path).absolute()),
                "source_digest": call.output_digest,
            }
        if cancelled and not errors:
            return {"status": "cancelled"}
        raise RuntimeError(
            errors[-1]
            if errors
            else "The extraction finished without publishing an SRT."
        )
    finally:
        try:
            call.close()
        finally:
            stage.cleanup()


def main() -> int:
    stream = _protocol_output()
    code = "engineFailed"
    try:
        request = json.loads(sys.stdin.readline())
        action = request["action"]
        if action == "settings":
            code = "settingsFailed"
            value = _settings()
        elif action == "save_defaults":
            code = "settingsFailed"
            save_extraction_defaults(_desktop_overrides(request["options"]))
            value = _settings()
        elif action == "set_output_directory":
            code = "settingsFailed"
            directory = request["directory"]
            if directory is not None and not (
                Path(directory).is_absolute() and Path(directory).is_dir()
            ):
                raise ValueError("The selected folder is no longer available.")
            save_preferences({"Main": {"SaveDirectory": directory or ""}})
            value = _settings()
        elif action == "save_review":
            from backend.desktop_subtitles import save_review

            code = "saveSubtitlesFailed"
            value = save_review(
                Path(request["source"]),
                request["cues"],
                request["source_digest"],
            )
        elif action == "set_locale":
            code = "localeFailed"
            locale = request["locale"]
            if (
                not isinstance(locale, str)
                or len(locale) > 255
                or not re.fullmatch(r"[a-z]{2,8}(?:-[a-zA-Z0-9]{1,8})*", locale)
            ):
                raise ValueError("Invalid locale tag.")
            save_preferences({"Desktop": {"Locale": locale}})
            value = locale
        elif action == "preview":
            code = "previewFailed"
            _preview_session(stream)
            return 0
        elif action == "extract":
            code = "extractionFailed"
            os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
            multiprocessing.set_start_method("spawn")
            value = _extract(request, stream)
        else:
            raise ValueError(f"Unknown desktop request: {action!r}.")
        _emit(stream, {"type": "reply", "value": value})
        return 0
    except Exception as error:
        logging.getLogger(__name__).exception("Desktop engine request failed")
        _emit(stream, {"type": "error", "code": code, "detail": str(error)})
        return 1
    finally:
        stream.close()


if __name__ == "__main__":
    raise SystemExit(main())
