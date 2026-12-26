"""Local speech-to-clips pipeline. The public contract uses absolute media seconds."""

import importlib.util
import os
import sys
from pathlib import Path

from .bootstrap import FILES, MODELS, ROOT, checked

# Prefer the optional project-local wheels without changing the base installation.
_LOCAL = ROOT / ".deps"
if (
    os.getenv("CUTLINE_IGNORE_LOCAL_WHEELS") != "1"
    and _LOCAL.is_dir()
    and str(_LOCAL) not in sys.path
):
    sys.path.insert(0, str(_LOCAL))

# These modules depend on the optional local wheel path established above.
from .inference import embeddings, transcribe  # noqa: E402
from .ranking import sentences_from, suggest  # noqa: E402

_MODELS = {
    "transcriber": "Whisper base.en (CPU int8)",
    "embedder": "all-MiniLM-L6-v2 (ONNX uint8)",
}


def status():
    """A quick presence check. We verify full artifact hashes at first model load."""
    missing = [k for k in FILES if not checked(k, MODELS / k, checksum=False)]
    for name in (
        "av",
        "numpy",
        "tokenizers",
        "onnxruntime",
        "ctranslate2",
        "faster_whisper",
    ):
        if importlib.util.find_spec(name) is None:
            missing.append(name)
    return {"ready": not missing, "missing": missing, **_MODELS}


def analyze(path, progress=None, *, target_seconds=30, limit=5, vocabulary=""):
    """Transcribe one local English recording and rank its complete thoughts."""
    path = Path(path)
    if path.as_posix().startswith("//") or not path.is_file():
        raise ValueError("Select an existing video or audio file.")
    if not status()["ready"]:
        raise RuntimeError("Local models are missing. Complete the engine setup first.")
    report = progress or (lambda percent, message: None)
    report(2, "Reading the audio track")
    words, duration = transcribe(path, report, vocabulary)
    report(81, "Finding sentence boundaries and pauses")
    result = {
        "duration": duration,
        "language": "en",
        "words": words,
        "sentences": sentences_from(words),
        "models": _MODELS.copy(),
    }
    report(87, "Encoding the transcript with MiniLM")
    result["clips"] = suggest(result, target_seconds=target_seconds, limit=limit)
    report(100, "Highlights ready")
    return result


def search(analysis, query, limit=5):
    """Return the most similar sentences. Cosine scores are not probabilities."""
    query = str(query or "").strip()
    if not query:
        return []
    if len(query) > 500:
        raise ValueError("Use a shorter search phrase (500 characters or fewer).")
    rows = analysis.get("sentences") or []
    if not rows:
        return []
    vectors = embeddings([row["text"] for row in rows])
    query_vector = embeddings([query])[0]
    similarities = vectors @ query_vector
    indices = (-similarities).argsort(kind="stable")[: max(0, min(int(limit), 50))]
    return [
        {**rows[i], "score": round(float(similarities[i].clip(-1, 1)), 4)}
        for i in indices
    ]


__all__ = ["analyze", "suggest", "search", "status"]
