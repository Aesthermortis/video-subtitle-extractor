import base64
from pathlib import Path

import cv2

from backend.tools.video_capture import read_video_metadata, seek_video_frame


class PreviewSession:
    def __init__(self) -> None:
        self.capture: cv2.VideoCapture | None = None
        self.path: str | None = None
        self.video: dict = {}
        self.next_frame: int | None = None

    @staticmethod
    def _open(path: str) -> tuple[cv2.VideoCapture, dict]:
        capture = cv2.VideoCapture(path)
        try:
            metadata = read_video_metadata(capture, path)
            fourcc = int(capture.get(cv2.CAP_PROP_FOURCC))
            codec = (
                fourcc.to_bytes(4, "little").decode("ascii", "replace").strip("\x00 ")
                if fourcc > 0
                else ""
            )
            video = {"name": Path(path).name, "codec": codec, **metadata._asdict()}
        except Exception:
            capture.release()
            raise
        return capture, video

    def _select(self, path: str) -> cv2.VideoCapture:
        if self.capture is None or self.path != path:
            self.close()
            self.capture, self.video = self._open(path)
            self.path = path
            self.next_frame = 0
        return self.capture

    def dimensions(self, path: str) -> dict:
        if self.path == path:
            return self.video
        capture, video = self._open(path)
        capture.release()
        return video

    def frame(self, path: str, index: int) -> dict:
        capture = self._select(path)
        if type(index) is not int or not 0 <= index < self.video["frame_count"]:
            raise ValueError(f"Frame index out of range: {index!r}.")
        previous_next = self.next_frame
        self.next_frame = None
        if previous_next != index:
            seek_video_frame(capture, index + 1)
        ok, image = capture.read()
        if not ok:
            raise RuntimeError(f"Could not decode frame {index + 1}.")
        self.next_frame = index + 1

        height, width = image.shape[:2]
        scale = min(1.0, 1440 / width, 960 / height)
        if scale < 1:
            image = cv2.resize(
                image,
                (max(1, round(width * scale)), max(1, round(height * scale))),
                interpolation=cv2.INTER_AREA,
            )
        encoded, buffer = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 88])
        if not encoded:
            raise RuntimeError("Could not encode the preview frame.")
        return {
            "frame": index,
            "image": base64.b64encode(buffer.tobytes()).decode("ascii"),
            "video": self.video,
        }

    def release(self, path: str) -> None:
        if self.path == path:
            self.close()

    def close(self) -> None:
        if self.capture is not None:
            self.capture.release()
        self.capture = None
        self.path = None
        self.video = {}
        self.next_frame = None
