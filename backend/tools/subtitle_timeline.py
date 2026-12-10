import unicodedata
from collections import deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from threading import Lock

Cue = tuple[int, int, str]
ProvisionalCue = tuple[int, str]
SubtitleListener = Callable[[list[Cue], ProvisionalCue | None], None]


@dataclass(frozen=True)
class SubtitleWindow:
    start_ms: int
    end_ms: int
    text_key: int


def normalize_subtitle_text(text: str) -> str:
    return unicodedata.normalize("NFC", " ".join(text.split()))


class SubtitleTimeline:
    """Keep the last interval open until another observation settles its end."""

    def __init__(self, *, keep_empty: bool, inclusive_end: bool):
        self._keep_empty = keep_empty
        self._adjacency_ms = 1 if inclusive_end else 0
        self._previous_start = self._previous_end = 0
        self._pending: Cue | None = None

    def add(self, window: SubtitleWindow, text: str) -> Cue | None:
        start_ms, end_ms = window.start_ms, window.end_ms
        if not 0 <= start_ms < end_ms:
            raise ValueError(f"Invalid subtitle interval [{start_ms}, {end_ms}) ms.")
        if start_ms < self._previous_start:
            raise ValueError(
                f"Subtitle interval starting at {start_ms} ms is out of order."
            )

        pending = self._pending
        closed = None
        if (
            text
            and pending is not None
            and text == pending[2]
            and start_ms <= self._previous_end + self._adjacency_ms
        ):
            end_ms = max(end_ms, self._previous_end)
            self._pending = (pending[0], end_ms, text)
        else:
            if start_ms < self._previous_end:
                raise ValueError(
                    f"Subtitle interval starting at {start_ms} ms overlaps an interval ending at {self._previous_end} ms."
                )
            closed = pending
            self._pending = (
                (start_ms, end_ms, text) if text or self._keep_empty else None
            )
        self._previous_start, self._previous_end = start_ms, end_ms
        return closed

    def finish(self) -> Cue | None:
        pending, self._pending = self._pending, None
        return pending


def consolidate_subtitles(
    windows: Iterable[SubtitleWindow],
    recognized_text: Mapping[int, str],
    *,
    keep_empty: bool = False,
    inclusive_end: bool = False,
) -> list[Cue]:
    timeline = SubtitleTimeline(keep_empty=keep_empty, inclusive_end=inclusive_end)
    cues = []
    for window in windows:
        closed = timeline.add(window, recognized_text.get(window.text_key, ""))
        if closed is not None:
            cues.append(closed)
    if (last := timeline.finish()) is not None:
        cues.append(last)
    return cues


class SubtitleStream:
    """Pair ordered timing windows with OCR observations from the worker."""

    def __init__(self, emit: SubtitleListener, *, use_vsf: bool, keep_empty: bool):
        self._emit = emit
        self._timeline = SubtitleTimeline(keep_empty=keep_empty, inclusive_end=use_vsf)
        self._lock = Lock()
        self._starts: dict[int, int] = {}
        self._windows: deque[SubtitleWindow] = deque()
        self._text: dict[int, str] = {}
        self._latest_start = -1
        self._provisional: ProvisionalCue | None = None
        self._sent_provisional: ProvisionalCue | None = None

    def start(self, key: int, timestamp: int) -> None:
        with self._lock:
            self._starts[key] = timestamp

    def observe(self, key: int, text: str, timestamp: int | None) -> None:
        with self._lock:
            start = timestamp if timestamp is not None else self._starts.pop(key, None)
            if start is None:
                # Accurate also queues the last frame for diagnostics.
                return
            self._text[key] = text
            if start >= self._latest_start:
                self._latest_start = start
                self._provisional = (start, text) if text else None
            self._advance()

    def add(self, windows: Iterable[SubtitleWindow]) -> None:
        with self._lock:
            self._windows.extend(windows)
            self._advance()

    def finish(self) -> None:
        with self._lock:
            self._advance(final=True)

    def _advance(self, *, final: bool = False) -> None:
        closed = []
        while self._windows and (final or self._windows[0].text_key in self._text):
            window = self._windows.popleft()
            cue = self._timeline.add(window, self._text.pop(window.text_key, ""))
            if cue is not None:
                closed.append(cue)
        if final:
            if (cue := self._timeline.finish()) is not None:
                closed.append(cue)
            self._provisional = None
        if closed or self._provisional != self._sent_provisional:
            self._emit(closed, self._provisional)
            self._sent_provisional = self._provisional
