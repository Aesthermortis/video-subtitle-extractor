"""Deterministic RGB scenes and independently authored, half-open AV1 cue timings."""

import subprocess
from itertools import groupby

from PIL import Image, ImageDraw, ImageFont

from test.test_extraction import ROOT, SUBTITLES, av1_command, write_av1_fixture

FIXTURES = (
    "static",
    "background_motion",
    "subtitle_background_motion",
    "single_frame",
    "similar_text",
    "bilingual",
    "independent_lines",
    "fade_in_out",
    "progressive_text",
    "reappearing_text",
    "blank_motion",
    "selection_overflow",
    "variable_frame_rate",
)


def lines_at(scene, i):
    a, b = SUBTITLES
    if scene == "blank_motion":
        return ()
    if scene in {"single_frame", "variable_frame_rate"}:
        for start, count, text in [(9, 1, a), (22, 2, b), (36, 3, a)]:
            if start <= i < start + count:
                return (text,)
        return ()
    if scene in {"static", "background_motion", "subtitle_background_motion"}:
        if 5 <= i < 33:
            return (a,)
        return (b,) if 39 <= i < 68 else ()
    if not 5 <= i < 68:
        return ()
    if scene == "similar_text":
        return ("今晚必须回家" if i < 36 else "今晚必须回乡",)
    if scene == "bilingual":
        return (a, "Testing subtitles.")
    if scene == "independent_lines":
        return (
            a if i < 49 else b,
            "We must survive." if i < 30 else "We must stay alive.",
        )
    if scene == "reappearing_text":
        return (b if 28 <= i < 42 else a,)
    if scene == "progressive_text":
        return (a[: min(len(a), 1 + (i - 5) // 6)],)
    return (a,)


def timestamp(scene, frame):
    if scene == "variable_frame_rate":
        return (frame + frame // 2 + frame // 3) * 1000 / 32
    return frame * 1000 / 16


def make_fixture(path, scene, cycles=1):
    if scene not in FIXTURES or cycles < 1:
        raise ValueError("Expected a known fixture and a positive cycle count")
    count = 72 * cycles
    selection = (395, 535, 42, 920)
    if scene == "selection_overflow":
        selection = (395, 535, 480, 920)
    cues = []
    for lines, frames in groupby(range(count), lambda i: lines_at(scene, i % 72)):
        indices = list(frames)
        first, end = indices[0], indices[-1] + 1
        if lines:
            cues.append(
                {
                    "start_frame": first,
                    "end_frame": end,
                    "lines": list(lines),
                    "start_ms": timestamp(scene, first),
                    "end_ms": timestamp(scene, end),
                    "selected": scene != "selection_overflow",
                }
            )

    def render():
        font = ImageFont.truetype(str(ROOT / "backend/tools/NotoSansCJK-Bold.otf"), 44)
        for n in range(count):
            i = n % 72
            image = Image.new("RGB", (960, 540), (36, 37, 48))
            draw = ImageDraw.Draw(image)
            if scene in {
                "background_motion",
                "subtitle_background_motion",
                "blank_motion",
            }:
                x = (n * 17) % 760
                y = 386 if scene == "subtitle_background_motion" else 30
                draw.rectangle((x, y, x + 180, min(539, y + 180)), fill=(90, 110, 150))
            lines = lines_at(scene, i)
            overlay = Image.new("RGBA", image.size)
            ink = ImageDraw.Draw(overlay)
            alpha = 255
            if scene == "fade_in_out" and lines:
                alpha = min(255, 12 * min(i - 4, 68 - i))
            for j, line in enumerate(lines):
                y = 475 if len(lines) == 1 else 435 + j * 62
                ink.text(
                    (480, y),
                    line,
                    font=font,
                    anchor="mm",
                    fill=(255, 255, 255, alpha),
                    stroke_width=2,
                    stroke_fill=(0, 0, 0, alpha),
                )
            image.paste(overlay, mask=overlay.getchannel("A"))
            yield image.tobytes()

    if scene == "static" and cycles == 1:
        write_av1_fixture(path)
    else:
        filters = ()
        if scene == "variable_frame_rate":
            filters = (
                "-vf",
                "settb=1/32,setpts=N+floor(N/2)+floor(N/3)",
                "-fps_mode",
                "vfr",
                "-enc_time_base",
                "1:32",
            )
        with subprocess.Popen(
            av1_command(path, timing_filters=filters), stdin=subprocess.PIPE
        ) as encoder:
            try:
                stream = encoder.stdin
                assert stream is not None  # Popen was given stdin=PIPE.
                with stream:
                    for frame in render():
                        stream.write(frame)
                if code := encoder.wait(timeout=30):
                    raise subprocess.CalledProcessError(code, encoder.args)
            finally:
                if encoder.poll() is None:
                    encoder.kill()
    return {
        "scene": scene,
        "frame_count": count,
        "width": 960,
        "height": 540,
        "selection": selection,
        "pts_ms": [timestamp(scene, i) for i in range(count)],
        "duration_ms": timestamp(scene, count - 1) + 1000 / 16,
        "cues": cues,
    }
