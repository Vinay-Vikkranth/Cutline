"""Extractive ranking. These inspectable scores estimate edit quality, not virality."""

from bisect import bisect_left
from dataclasses import dataclass
import math
import re

import numpy as np

from .inference import embeddings

_TERMINAL = re.compile(r"""[.?!]["'”’)]*$""")
_HOOK = re.compile(
    r"^(?:how|what|why|when|where|imagine|here['’]s|the first|the biggest|watch|if|most|never)\b",
    re.I,
)
_DEPENDENT = re.compile(r"^(and|but|so|because|also|which|then|um|uh|it|that)\b", re.I)
_WEIGHTS = {
    "relevance": 0.17,
    "coherence": 0.10,
    "pace": 0.15,
    "boundaries": 0.11,
    "duration": 0.14,
    "hook": 0.13,
    "completeness": 0.20,
}


def _join(words):
    text = " ".join(word["text"].strip() for word in words)
    return re.sub(r"\s+([.,:;?!%’'])", r"\1", text)


def sentences_from(words):
    """Favor punctuation, then pauses. Cap length for unpunctuated monologues."""
    sentences = []
    first = 0
    for i, word in enumerate(words):
        elapsed = word["end"] - words[first]["start"]
        last = i + 1 == len(words)
        gap = 0 if last else words[i + 1]["start"] - word["end"]
        text = word["text"]
        if (
            last
            or _TERMINAL.search(text)
            or gap >= 0.85
            or elapsed >= 12
            or (elapsed >= 5 and (gap >= 0.35 or text.endswith((",", ";", ":"))))
        ):
            sentences.append(
                {
                    "start": words[first]["start"],
                    "end": word["end"],
                    "text": _join(words[first : i + 1]),
                }
            )
            first = i + 1
    return sentences


def _clamp(value):
    return min(1.0, max(0.0, float(value)))


def _normalize(v):
    return v / max(1e-8, float(np.linalg.norm(v)))


def _title(text):
    words = text.split()
    short = " ".join(words[:9])
    if len(short) > 61:
        short = short[:61].rsplit(" ", 1)[0]
    title = short.strip(" ,.;:") or short
    return (
        title[:1].upper() + title[1:] + ("…" if len(short) < len(text.strip()) else "")
    )


def _headline(rows, salience):
    """Prefer concise clauses with specific entities over generic greetings."""
    candidates = []
    for row, relevance in zip(rows, salience):
        for clause in re.split(r"[,;:]+\s+", row["text"]):
            tokens = clause.strip().split()
            if not tokens:
                continue
            # Name/number and finite-verb cues help a phrase stand on its own.
            specificity = any(t.istitle() and t != "I" for t in tokens[1:]) or any(
                chr_.isdigit() for chr_ in clause
            )
            statement = re.search(
                r"\b(is|was|are|were|has|have|will|can|should|must|did|do)\b",
                clause,
                re.IGNORECASE,
            )
            trailing = re.search(
                r"\b(in|the|of|and|but|or|to|we|you|my|that|this)$",
                clause.strip(" ,.!?"),
                re.IGNORECASE,
            )
            score = (
                0.5 * float(relevance)
                + 0.15 * _hook(clause)
                + 0.21 * specificity
                + 0.15 * bool(statement)
                + 0.30 * (4 <= len(tokens) <= 9)
                + 0.08 * bool(_TERMINAL.search(clause))
                - 0.38 * bool(trailing)
            )
            candidates.append((score, clause))
    return _title(max(candidates, key=lambda pair: pair[0])[1])


def _hook(text):
    """Transparent opening cues, no generative rewrite."""
    if text.endswith("?") or _HOOK.search(text):
        return 1.0
    if _DEPENDENT.search(text):
        return 0.22
    if len(text.split()) < 3:
        return 0.32
    return 0.78 if any(char.isdigit() for char in text) else 0.65


@dataclass
class _Candidate:
    i: int
    j: int
    quality: float
    signals: dict
    vector: np.ndarray
    pace: float
    confidence: float


def _windows(rows, vecs, target, words):
    n = len(rows)
    starts = [word["start"] for word in words]
    positions = [bisect_left(starts, row["start"]) for row in rows] + [len(words)]
    confidences = np.cumsum([0.0] + [float(w.get("confidence", 1)) for w in words])
    centers = np.vstack(
        (np.zeros(vecs.shape[1], dtype=np.float32), np.cumsum(vecs, axis=0))
    )
    topic = _normalize(centers[-1])
    adjacency = np.cumsum([0.0] + list(np.einsum("ij,ij->i", vecs[1:], vecs[:-1])))
    # Score the span as an edit while retaining whole thought boundaries.
    for i, first in enumerate(rows):
        for j in range(i + 1, min(i + 40, n) + 1):
            last = rows[j - 1]
            if j > i + 1 and rows[j - 1]["start"] - rows[j - 2]["end"] > min(
                4.5, target * 0.28
            ):
                break
            duration = last["end"] - first["start"]
            if duration > target * 1.42 and j > i + 1:
                break
            before = positions[i]
            after = positions[j]
            size = after - before
            if size <= 0 or duration <= 0:
                continue
            if duration < target * 0.44 and (j < n or i > 0):
                continue
            centroid = _normalize(centers[j] - centers[i])
            confidence = (confidences[after] - confidences[before]) / size
            coherence = (
                (adjacency[j - 1] - adjacency[i]) / (j - i - 1) if j > i + 1 else 0.42
            )
            wpm = size / duration * 60
            start_gap = first["start"] - rows[i - 1]["end"] if i else 1
            end_gap = rows[j]["start"] - last["end"] if j < n else 1
            start_clean = (
                i == 0 or start_gap >= 0.3 or _TERMINAL.search(rows[i - 1]["text"])
            )
            end_clean = j == n or end_gap >= 0.3 or _TERMINAL.search(last["text"])
            punctuation = sum(
                1 for line in rows[i:j] if _TERMINAL.search(line["text"])
            ) / (j - i)
            unique = (
                len({w["text"].strip(".,!?:").lower() for w in words[before:after]})
                / size
            )
            signals = {
                "relevance": _clamp((centroid @ topic) / 0.85),
                "coherence": _clamp((coherence + 0.1) / 0.75),
                "pace": math.exp(-(((wpm - 148) / 105) ** 2)),
                "boundaries": 0.5 * bool(start_clean) + 0.5 * bool(end_clean),
                "duration": math.exp(-(((duration / target - 1) / 0.54) ** 2)),
                "hook": _hook(first["text"]),
                "completeness": 0.55 * punctuation + 0.45 * _clamp(unique / 0.76),
            }
            quality = sum(_WEIGHTS[k] * v for k, v in signals.items())
            quality *= 0.78 + 0.22 * _clamp(confidence)
            yield _Candidate(i, j, quality, signals, centroid, wpm, confidence)


def _choose(candidates, limit):
    """Maximal marginal relevance with a hard ban on reused transcript spans."""
    ranked = []
    if not candidates:
        return ranked
    vectors = np.stack([c.vector for c in candidates])
    values = np.array([c.quality for c in candidates])
    redundancy = np.zeros_like(values)
    available = np.ones(len(values), dtype=bool)
    while len(ranked) < limit and np.any(available):
        idx = int(np.argmax(np.where(available, values - 0.24 * redundancy, -np.inf)))
        winner = candidates[idx]
        ranked.append(winner)
        redundancy = np.maximum(redundancy, vectors @ winner.vector)
        available &= np.array(
            [other.j <= winner.i or other.i >= winner.j for other in candidates]
        )
    return ranked


def suggest(analysis, target_seconds=30, limit=5):
    """Re-rank in memory from a stored transcript. No speech inference required."""
    target = max(5, min(120, int(target_seconds)))
    count = max(1, min(int(limit), 12))
    words = analysis["words"]
    rows = analysis.get("sentences") or sentences_from(words)
    if not rows or not words:
        return []
    vectors = embeddings([row["text"] for row in rows])
    options = list(_windows(rows, vectors, target, words))
    if not options:
        # Short isolated utterances can be separated by long stretches of silence.
        longest = max(row["end"] - row["start"] for row in rows)
        options = list(_windows(rows, vectors, max(0.1, longest), words))
    clips = []
    for c in _choose(options, count):
        first, last = rows[c.i], rows[c.j - 1]
        start, end = first["start"], last["end"]
        selected = [
            word for word in words if word["start"] >= start and word["end"] <= end
        ]
        text = _join(selected)
        salient = vectors[c.i : c.j] @ c.vector
        # Use an actual phrase. Prefer a complete short thought for the card title.
        phrases = rows[c.i : c.j]
        reasons = []
        if c.signals["hook"] == 1:
            reasons.append("Opens with a question or a direct lead")
        if c.signals["boundaries"] == 1:
            reasons.append("Starts and ends at speech breaks")
        if c.signals["relevance"] >= 0.82:
            reasons.append("Close to the main topic of this recording")
        if c.signals["coherence"] >= 0.72 and c.j > c.i + 1:
            reasons.append("Adjacent phrases share a theme")
        if c.signals["completeness"] >= 0.8:
            reasons.append("Mostly complete, varied sentences")
        if c.confidence < 0.7:
            reasons.insert(0, "Review uncertain words before posting")
        reasons.append(f"About {round(c.pace)} spoken words per minute")
        reasons.append(f"{len(selected)} words over {end - start:.1f} seconds")
        clips.append(
            {
                "id": f"clip-{len(clips) + 1}",
                "start": start,
                "end": end,
                "title": _headline(phrases, salient),
                "text": text,
                "words": selected,
                "score": round(100 * c.quality),
                "reasons": reasons[:3],
                "signals": {k: round(100 * v) for k, v in c.signals.items()},
            }
        )
    return clips
