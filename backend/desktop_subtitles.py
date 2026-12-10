import hashlib
import os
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
        "source_digest": hashlib.sha256(content).hexdigest(),
        "cues": [
            {"start": cue.start.ordinal, "end": cue.end.ordinal, "text": cue.text}
            for cue in _parse_subtitles(content)
        ],
    }


def export_review(
    source: Path,
    destination: Path,
    edits: dict[str, str | None],
    source_digest: str | None = None,
) -> str:
    if destination.suffix.lower() != ".srt":
        raise ValueError("The destination must be an SRT file.")
    content = source.read_bytes()
    if (
        source_digest is not None
        and hashlib.sha256(content).hexdigest() != source_digest
    ):
        raise ValueError("The original SRT changed after it was loaded.")
    subtitles = _parse_subtitles(content)
    removed = []
    for key, text in edits.items():
        if not key.isascii() or not key.isdecimal() or int(key) >= len(subtitles):
            raise ValueError(
                "An edited subtitle no longer matches the original result."
            )
        index = int(key)
        if text is None:
            removed.append(index)
            continue
        if (
            not isinstance(text, str)
            or not text.strip()
            or any(not line.strip() for line in text.splitlines())
        ):
            raise ValueError("Subtitle text must contain no blank lines.")
        subtitles[index].text = text.rstrip()

    for index in sorted(set(removed), reverse=True):
        del subtitles[index]
    if removed:
        if not subtitles:
            raise ValueError("At least one subtitle is required to save a copy.")
        for index, cue in enumerate(subtitles, 1):
            cue.index = index

    with tempfile.TemporaryDirectory(prefix=".vse-", dir=destination.parent) as stage:
        staged = Path(stage) / "review.srt"
        subtitles.save(staged, encoding="utf-8")
        publish = os.rename if os.name == "nt" else os.link
        publish(staged, destination)
    return str(destination)
