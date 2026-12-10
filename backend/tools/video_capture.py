import math
from typing import NamedTuple

import cv2


class VideoMetadata(NamedTuple):
    frame_count: int
    fps: float
    width: int
    height: int


def read_video_metadata(capture, path):
    if not capture.isOpened():
        raise RuntimeError(f"Could not open video: {path}")

    frame_count = capture.get(cv2.CAP_PROP_FRAME_COUNT)
    fps = capture.get(cv2.CAP_PROP_FPS)
    width = capture.get(cv2.CAP_PROP_FRAME_WIDTH)
    height = capture.get(cv2.CAP_PROP_FRAME_HEIGHT)
    if (
        not all(math.isfinite(value) for value in (frame_count, fps, width, height))
        or min(frame_count, width, height) < 1
        or fps <= 0
    ):
        raise RuntimeError(
            f"Invalid video metadata for {path}: "
            f"{width} x {height}, {frame_count} frames at {fps} fps."
        )
    return VideoMetadata(int(frame_count), fps, int(width), int(height))


def seek_video_frame(capture, frame_number, timestamp=None):
    if timestamp is None:
        positioned = capture.set(cv2.CAP_PROP_POS_FRAMES, frame_number - 1)
    else:
        positioned = capture.set(cv2.CAP_PROP_POS_MSEC, timestamp)
    if not positioned:
        raise RuntimeError(f"Could not seek to video frame {frame_number}.")


def frame_timestamp_ms(capture, frame_number, fps, previous=None):
    position = capture.get(cv2.CAP_PROP_POS_MSEC)
    if math.isfinite(position) and position >= 0:
        timestamp = round(position)
        if previous is None or timestamp > previous[1]:
            return timestamp
    nominal = round((frame_number - 1) * 1000 / fps)
    if previous is None:
        return nominal
    previous_frame, previous_time = previous
    elapsed = max(1, round((frame_number - previous_frame) * 1000 / fps))
    return max(nominal, previous_time + elapsed)
