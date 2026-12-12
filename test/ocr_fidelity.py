"""Compare exported cues with ordered ground truth and per-frame OCR controls."""

import re
from collections import Counter

from Levenshtein import distance, ratio


def align(expected, observed):
    """Maximum total temporal IoU times text similarity, with ordered 1:1 matches."""
    m, n = len(expected), len(observed)
    values = [[0.0] * (n + 1) for _ in range(m + 1)]
    moves = {}
    for i, a in enumerate(expected, 1):
        for j, b in enumerate(observed, 1):
            overlap = min(a["end_ms"], b["end_ms"]) - max(a["start_ms"], b["start_ms"])
            span = max(a["end_ms"], b["end_ms"]) - min(a["start_ms"], b["start_ms"])
            candidates = [
                (values[i - 1][j], (i - 1, j)),
                (values[i][j - 1], (i, j - 1)),
            ]
            if overlap > 0:
                score = overlap / span * ratio(a["text"], b["text"])
                if score > 0:
                    candidates.append((values[i - 1][j - 1] + score, (i - 1, j - 1)))
            values[i][j], moves[i, j] = max(candidates)
    matches = {}
    i, j = m, n
    while i and j:
        prev_i, prev_j = moves[i, j]
        if prev_i < i and prev_j < j:
            matches[i - 1] = j - 1
        i, j = prev_i, prev_j
    return matches


def score_cues(manifest, observed):
    expected = [
        dict(cue, text=" ".join(cue["lines"]))
        for cue in manifest["cues"]
        if cue["selected"]
    ]
    matches = align(expected, observed)
    hits, totals = Counter(), Counter()
    errors = 0
    boundaries = []
    for i, a in enumerate(expected):
        b = observed[matches[i]] if i in matches else None
        text = b["text"] if b else ""
        errors += distance(a["text"], text)
        exact = text == a["text"]
        keys = ["all"]
        length = a["end_frame"] - a["start_frame"]
        if length <= 3:
            keys.append(f"{length}_frame")
        for key in keys:
            totals[key] += 1
            hits[key] += exact
        for line in a["lines"]:
            lang = "zh" if any("\u4e00" <= c <= "\u9fff" for c in line) else "en"
            totals[lang] += 1
            if len(a["lines"]) == 1:
                hits[lang] += text == line
            else:
                # The bilingual fixtures contain separate Han and English lines.
                han = r"[\u4e00-\u9fff]"
                projected = (
                    "".join(re.findall(han, text))
                    if lang == "zh"
                    else re.sub(han, "", text).strip()
                )
                hits[lang] += projected == line
        if b:
            boundaries.append(
                {
                    "expected": i,
                    "observed": matches[i],
                    "start_error_ms": b["start_ms"] - a["start_ms"],
                    "end_error_ms": b["end_ms"] - a["end_ms"],
                }
            )
    extras = sorted(set(range(len(observed))) - set(matches.values()))
    errors += sum(len(observed[j]["text"]) for j in extras)
    chars = sum(len(a["text"]) for a in expected)
    false_positive_ms = sum(
        b["end_ms"]
        - b["start_ms"]
        - sum(
            max(0, min(b["end_ms"], a["end_ms"]) - max(b["start_ms"], a["start_ms"]))
            for a in expected
        )
        for b in observed
    )
    return {
        "cer": errors / chars if chars else None,
        "character_errors": errors,
        "false_positive_ms": false_positive_ms,
        "reference_characters": chars,
        "unmatched_observed": extras,
        "unmatched_expected": sorted(set(range(len(expected))) - matches.keys()),
        "recall": {
            key: {
                "recovered": hits[key],
                "expected": count,
                "recall": hits[key] / count,
            }
            for key, count in totals.items()
        },
        "boundary_errors": boundaries,
    }


def compare_runs(control, candidate):
    differences, false_reuse, score_only = [], [], []
    for i, (a, b) in enumerate(
        zip(control["frames"], candidate["frames"], strict=True)
    ):
        if a["timestamp_ms"] != b["timestamp_ms"]:
            raise ValueError(f"Unaligned timestamps at frame {i}")
        if a["lines"] != b["lines"]:

            def relevant(frame):
                return [
                    (line["text"], line["coordinate"], line["rejection"])
                    for line in frame["lines"]
                ]

            if relevant(a) != relevant(b):
                differences.append(i)
                if b["reuse"]:
                    false_reuse.append(i)
            else:
                score_only.append(i)
    return {
        "equal_cues": control["cues"] == candidate["cues"],
        "different_observations": differences,
        "false_reuse_frames": false_reuse,
        "confidence_only_frames": score_only,
    }
