"""Bounded behavioral checks. Use python -m unittest engine.test_engine."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import wave

import numpy as np

from . import analyze, search, suggest, status
from .bootstrap import FILES, MODELS, checked
from .inference import embeddings
from .ranking import sentences_from

_DEMO = Path(__file__).resolve().parents[1] / "media" / "demo.json"


def _recording(lines, gap=0.35):
    words = []
    start = 0
    for line in lines:
        for token in line.split():
            words.append({"start": start, "end": start + 0.35, "text": token})
            start += 0.4
        start += gap
    return {"words": words, "sentences": sentences_from(words), "duration": start}


class TestTimeline(unittest.TestCase):
    def test_pause_and_punctuation(self):
        a = _recording(["This is one phrase", "This is two. Three!"], gap=2.0)
        self.assertEqual(
            [s["text"] for s in a["sentences"]],
            ["This is one phrase", "This is two.", "Three!"],
        )

    def test_long_monologue_is_bounded(self):
        a = _recording([" ".join(["word"] * 100)])
        self.assertGreater(len(a["sentences"]), 2)
        self.assertTrue(all(r["end"] - r["start"] < 13 for r in a["sentences"]))

    def test_no_missing_or_repeated_words(self):
        a = _recording(
            ["How are we doing?", "Very well, thank you.", "Zoom in. Look at this."]
        )
        self.assertEqual(
            " ".join(s["text"] for s in a["sentences"]),
            " ".join(w["text"] for w in a["words"]),
        )

    def test_bad_input(self):
        with self.assertRaisesRegex(ValueError, "existing"):
            analyze("missing-file.mov")
        with self.assertRaisesRegex(ValueError, "shorter"):
            search({}, "!" * 501)
        self.assertEqual(search({}, ""), [])
        self.assertEqual(suggest({"words": []}), [])

    def test_short_input(self):
        a = _recording(["A quick example."])
        with patch("engine.ranking.embeddings", return_value=np.ones((1, 3))):
            clips = suggest(a)
        self.assertEqual(len(clips), 1)
        self.assertEqual(clips[0]["words"], a["words"])

    def test_sparse_recording(self):
        a = _recording(["Good morning!", "Good evening!"], gap=30)
        with patch("engine.ranking.embeddings", return_value=np.eye(2)):
            clips = suggest(a)
        self.assertEqual(len(clips), 2)
        self.assertTrue(all(c["end"] - c["start"] < 2 for c in clips))

    def test_silent_recording(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "silence.wav"
            with wave.open(str(p), "wb") as w:
                w.setnchannels(1)
                w.setframerate(16000)
                w.setsampwidth(2)
                w.writeframes(bytes(32000))
            with (
                patch("engine.status", return_value={"ready": True}),
                self.assertRaisesRegex(ValueError, "audible"),
            ):
                analyze(p)

    def test_invalid_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "invalid.mp4"
            p.write_bytes(b"This is not a video.")
            with (
                patch("engine.status", return_value={"ready": True}),
                self.assertRaisesRegex(ValueError, "decode"),
            ):
                analyze(p)

    def test_checksum_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "truncated.bin"
            p.write_bytes(bytes(2227))
            self.assertFalse(checked("base.en/config.json", p))


@unittest.skipUnless(
    status()["ready"], "Run python engine/bootstrap.py to exercise local models"
)
class TestLocalModels(unittest.TestCase):
    def test_all_model_hashes(self):
        for name in FILES:
            self.assertTrue(checked(name, MODELS / name), name)

    def test_embedding_shape_and_normalization(self):
        matrix = embeddings(["Test", "An audio clip of a train arriving at a station."])
        self.assertEqual(matrix.shape, (2, 384))
        np.testing.assert_allclose(np.linalg.norm(matrix, axis=1), 1, atol=1e-4)

    def test_semantic_query_without_word_overlap(self):
        a = _recording(
            [
                "The bicycle has two wheels.",
                "I love growing tomatoes in my garden.",
                "A dog barked at the postman.",
            ]
        )
        self.assertEqual(
            search(a, "pets making noise", limit=1)[0]["text"],
            "A dog barked at the postman.",
        )

    def test_diverse_nonoverlapping_spans(self):
        source = _recording(
            [
                "A storm is coming.",
                "Bats hunt by sound.",
                "Never split an infinitive.",
                "Is the train on time?",
                "What is your favorite cake?",
                "A new telescope discovered a supernova.",
            ]
            * 3
        )
        clips = suggest(source, target_seconds=7, limit=4)
        self.assertGreaterEqual(len(clips), 2)
        ordered = sorted(clips, key=lambda c: c["start"])
        self.assertTrue(
            all(a["end"] <= b["start"] for a, b in zip(ordered, ordered[1:]))
        )
        for c in clips:
            self.assertEqual(c["start"], c["words"][0]["start"])
            self.assertEqual(c["end"], c["words"][-1]["end"])
            self.assertTrue(0 <= c["score"] <= 100)
            self.assertIn(c["title"].removesuffix("…").lower(), c["text"].lower())
        self.assertEqual(clips, suggest(source, 7, 4))

    @unittest.skipUnless(_DEMO.exists(), "Optional demo transcript is unavailable")
    def test_demo_json_matches_ranking(self):
        a = json.loads(_DEMO.read_text(encoding="utf8"))
        self.assertTrue(a["clips"])
        self.assertTrue(
            all(0 <= w["start"] < w["end"] <= a["duration"] for w in a["words"])
        )
        self.assertEqual(
            [clip["id"] for clip in a["clips"]], [clip["id"] for clip in suggest(a)]
        )
        self.assertIn("landed", search(a, "moon landing", 1)[0]["text"].lower())
