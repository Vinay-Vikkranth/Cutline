"""Run the entire CPU analysis path on the included MP4 without rewriting any file."""

import json
from pathlib import Path
from time import perf_counter

from . import analyze, search

MEDIA = Path(__file__).resolve().parents[1] / "media"


def run():
    recorded = json.loads((MEDIA / "demo.json").read_text(encoding="utf-8"))
    start = perf_counter()
    actual = analyze(MEDIA / "demo.mp4")
    elapsed = perf_counter() - start
    if not actual["clips"] or not actual["sentences"]:
        raise AssertionError("No highlights or sentences produced")
    if any(
        not (0 <= word["start"] < word["end"] <= actual["duration"])
        for word in actual["words"]
    ):
        raise AssertionError("Out-of-bounds word timestamp")
    ordered = sorted(actual["clips"], key=lambda c: c["start"])
    for clip, following in zip(ordered, ordered[1:]):
        if clip["end"] > following["start"]:
            raise AssertionError("Highlights overlap")
    return {
        "recording_seconds": actual["duration"],
        "analysis_seconds": round(elapsed, 3),
        "words": len(actual["words"]),
        "sentences": len(actual["sentences"]),
        "clips": len(actual["clips"]),
        "differences_from_bundled_analysis": [
            key for key in actual if recorded.get(key) != actual[key]
        ],
        "moon_landing_top_hit": search(actual, "moon landing", 1)[0],
    }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, allow_nan=False))
