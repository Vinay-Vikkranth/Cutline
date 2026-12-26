"""Small transcript retrieval sanity check. Run from the project root with -m engine.evaluate."""

import json
from pathlib import Path
import re

from . import search

# Hand-written development cases for this demonstration. No claims of generalization.
CASES = [
    ("moon landing", 117.6),
    ("how much time is left", 53.3),
    ("engine stop", 96.0),
    ("dust", 70.8),
    ("breathing", 124.5),
    ("touchdown", 152.0),
    ("forward movement", 0.2),
    ("the ground", 121.4),
    ("fuel percentage", 39.8),
    ("altitude", 3.8),
]


def _tokens(text):
    return set(re.findall("[a-z0-9]+", text.lower()))


def _baseline(rows, query):
    terms = _tokens(query)
    ranked = [(len(_tokens(row["text"]) & terms), row) for row in rows]
    return [row for count, row in sorted(ranked, key=lambda item: -item[0]) if count]


def evaluate(analysis):
    methods = {
        "word_overlap": lambda q: _baseline(analysis["sentences"], q),
        "minilm": lambda q: search(analysis, q, limit=3),
    }
    results = {}
    for name, lookup in methods.items():
        rows = []
        for query, at in CASES:
            matches = lookup(query)[:3]
            rank = next(
                (i for i, m in enumerate(matches, 1) if m["start"] <= at <= m["end"]),
                None,
            )
            rows.append(
                {"query": query, "target_second": at, "rank_in_first_three": rank}
            )
        results[name] = {
            "top1_hits": sum(r["rank_in_first_three"] == 1 for r in rows),
            "top3_hits": sum(bool(r["rank_in_first_three"]) for r in rows),
            "queries": len(rows),
            "results": rows,
        }
    return results


if __name__ == "__main__":
    source = Path(__file__).resolve().parents[1] / "media" / "demo.json"
    print(
        json.dumps(evaluate(json.loads(source.read_text(encoding="utf-8"))), indent=2)
    )
