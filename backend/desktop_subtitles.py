import hashlib
import os
import shutil
import stat
import tempfile
from pathlib import Path

import pysrt


def _parse_subtitles(content: bytes) -> pysrt.SubRipFile:
    return pysrt.from_string(
        content.decode("utf-8-sig"), error_handling=pysrt.ERROR_RAISE
    )


def read_review(path: Path) -> dict:
    content = path.read_bytes()
    return {
        "source_digest": _digest(content),
        "cues": [
            {"start": cue.start.ordinal, "end": cue.end.ordinal, "text": cue.text}
            for cue in _parse_subtitles(content)
        ],
    }


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _write_review(path: Path, cues: list[dict], *, intervals=None) -> str:
    if not isinstance(cues, list):
        raise TypeError("The subtitle document must contain a list of entries.")
    subtitles = []
    previous_end = 0
    for index, cue in enumerate(cues, 1):
        start, end, text = cue["start"], cue["end"], cue["text"]
        if (
            type(start) is not int
            or type(end) is not int
            or not previous_end <= start < end
        ):
            raise ValueError("The subtitle document contains an invalid interval.")
        if intervals is not None and (start, end) not in intervals:
            raise ValueError(
                "An edited interval no longer matches the extraction result."
            )
        if not isinstance(text, str) or (
            text and any(not line.strip() for line in text.splitlines())
        ):
            raise ValueError("Subtitle text must contain no blank lines.")
        subtitles.append(pysrt.SubRipItem(index=index, start=start, end=end, text=text))
        previous_end = end
    pysrt.SubRipFile(subtitles).save(path, encoding="utf-8")
    return _digest(path.read_bytes())


def write_extraction_review(path: Path, cues: list[dict], extracted: list[dict]) -> str:
    if cues == extracted:
        return _digest(path.read_bytes())
    intervals = {(cue["start"], cue["end"]) for cue in extracted}
    return _write_review(path, cues, intervals=intervals)


def save_review(path: Path, cues: list[dict], source_digest: str) -> str:
    """Replace the document after validating its current content and staging the new SRT."""
    original = path.lstat()
    if (
        not stat.S_ISREG(original.st_mode)
        or _digest(path.read_bytes()) != source_digest
    ):
        raise ValueError("The SRT changed after it was loaded.")
    with tempfile.TemporaryDirectory(prefix=".vse-", dir=path.parent) as stage:
        staged = Path(stage) / "subtitles.srt"
        digest = _write_review(staged, cues)
        shutil.copymode(path, staged)
        current = path.lstat()
        if (
            not stat.S_ISREG(current.st_mode)
            or not os.path.samestat(original, current)
            or _digest(path.read_bytes()) != source_digest
        ):
            raise ValueError("The SRT changed after it was loaded.")
        os.replace(staged, path)
    return digest
