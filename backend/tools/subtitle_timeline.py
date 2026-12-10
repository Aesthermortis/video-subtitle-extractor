import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class SubtitleWindow:
    start_ms: int
    end_ms: int
    text_key: int


def normalize_subtitle_text(text):
    return unicodedata.normalize("NFC", " ".join(text.split()))


def consolidate_subtitles(
    windows, recognized_text, *, keep_empty=False, inclusive_end=False
):
    """Merge consecutive observations of the same text in a single-track timeline."""
    cues = []
    previous_start_ms = previous_end_ms = 0
    previous_text = ""
    for window in windows:
        start_ms, end_ms = window.start_ms, window.end_ms
        if not 0 <= start_ms < end_ms:
            raise ValueError(f"Invalid subtitle interval [{start_ms}, {end_ms}) ms.")
        if start_ms < previous_start_ms:
            raise ValueError(
                f"Subtitle interval starting at {start_ms} ms is out of order."
            )

        text = recognized_text.get(window.text_key, "")
        if (
            text
            and text == previous_text
            and start_ms <= previous_end_ms + inclusive_end
        ):
            end_ms = max(end_ms, previous_end_ms)
            cues[-1] = (cues[-1][0], end_ms, text)
        else:
            if start_ms < previous_end_ms:
                raise ValueError(
                    f"Subtitle interval starting at {start_ms} ms overlaps an interval ending at {previous_end_ms} ms."
                )
            if text or keep_empty:
                cues.append((start_ms, end_ms, text))
        previous_start_ms, previous_end_ms = start_ms, end_ms
        previous_text = text
    return cues
