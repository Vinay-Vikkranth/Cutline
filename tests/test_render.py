"""Run from the project root with python -m unittest discover -s tests -p test_render.py."""

import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import render


WORDS = [
    {"start": 0, "end": 0.15, "text": "Earlier."},
    {"start": 0.35, "end": 0.70, "text": "One"},
    {"start": 0.70, "end": 0.93, "text": " small"},
    {"start": 0.93, "end": 1.20, "text": " step."},
    {"start": 1.33, "end": 1.68, "text": "Next!"},
    {"start": 1.8, "end": 1.96, "text": "After."},
]


class Captions(unittest.TestCase):
    def test_srt_is_relative_and_clamps_edges(self):
        self.assertEqual(
            render.srt(WORDS, 0.50, 1.50),
            "1\n00:00:00,000 --> 00:00:00,700\nOne small step.\n\n"
            "2\n00:00:00,830 --> 00:00:01,000\nNext!\n\n",
        )
        self.assertEqual(render.srt(WORDS, 2, 3), "")

    def test_bad_range(self):
        for pair in [(0, 0), (-1, 1), (1, 0), (0, float("inf")), (float("nan"), 1)]:
            with self.subTest(pair=pair), self.assertRaises(ValueError):
                render.srt([], *pair)

    def test_preview_has_source_relative_phrase_breaks(self):
        first, second = render.caption_groups(WORDS, 0.5, 1.5)
        self.assertEqual([word["text"] for word in first], ["One", "small", "step."])
        self.assertEqual(first[0]["start"], 0.5)
        self.assertEqual(second[-1]["end"], 1.5)

    def test_clean_untrusted_transcript(self):
        words = [
            {"start": 0, "end": 1, "text": "{\\pos(0,0)}\\N\nDialogue: 0,<i>café</i>"}
        ]
        ass = render._captions(words, 0, 1, 320, 180, "signal")
        self.assertEqual(ass.count("\nDialogue:"), 1)
        self.assertNotIn("\\pos", ass)
        self.assertNotIn("\\N", ass)
        srt = render.srt(words, 0, 1)
        self.assertIn("café", srt)
        self.assertNotIn("<i>", srt)

    def test_cues_do_not_overlap(self):
        cues = list(
            render._cues(
                [
                    {"start": idx / 10, "end": idx / 10 + 0.4, "text": "word"}
                    for idx in range(9)
                ],
                0,
                4,
            )
        )
        self.assertEqual([len(cue) for cue in cues], [5, 4])
        self.assertEqual(cues[0][-1].end, cues[1][0].begin)

    def test_signal_highlight_advances(self):
        ass = render._captions(WORDS, 0.50, 1.50, 1080, 1920, "signal")
        self.assertIn(r"{\1c&H47FFD1&}One", ass)
        self.assertIn(r"One {\1c&H47FFD1&}small", ass)
        self.assertNotIn("Earlier", ass)
        self.assertNotIn("After", ass)


def _ffmpeg(*args):
    return subprocess.check_output(
        ["ffmpeg", "-hide_banner", "-v", "error", "-nostdin", *map(str, args)]
    )


class LocalMedia(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="Cutline lab ' ")
        cls.folder = Path(cls.temp.name)
        cls.src = cls.folder / "test [file], A&B.mp4"
        cls.silent = cls.folder / "no audio.mp4"
        _ffmpeg(
            "-f",
            "lavfi",
            "-i",
            "color=c=0x21283a:s=640x360:r=25:d=2",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=channel_layout=mono:sample_rate=16000:d=2",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            cls.src,
        )
        _ffmpeg("-i", cls.src, "-an", "-c", "copy", cls.silent)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_validation_and_silence(self):
        self.assertEqual(
            render.probe(self.src), {"duration": 2.0, "width": 640, "height": 360}
        )
        self.assertEqual(render.waveform(self.src, 41), [0] * 41)
        with self.assertRaises(ValueError):
            render.waveform(self.src, 0)
        with self.assertRaises(ValueError):
            render.probe(self.silent)
        with self.assertRaises(ValueError):
            render.probe("https://example.org/clip.mp4")

    def test_trim_and_color_on_real_video(self):
        out = self.folder / "clip one.mp4"
        self.assertEqual(render.render(self.src, out, 0.5, 1.5, WORDS), out)
        info = render.probe(out)
        self.assertAlmostEqual(info["duration"], 1.0, delta=0.05)
        self.assertEqual((info["width"], info["height"]), (640, 360))
        streams = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_name",
                    "-of",
                    "json",
                    str(out),
                ]
            )
        )["streams"]
        self.assertEqual([s["codec_name"] for s in streams], ["h264", "aac"])
        rgb = _ffmpeg(
            "-ss",
            "0.10",
            "-i",
            out,
            "-frames:v",
            1,
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        )
        pixels = list(zip(rgb[::3], rgb[1::3], rgb[2::3]))
        self.assertTrue(any(g > 210 and r > 150 and b < 140 for r, g, b in pixels))
        self.assertTrue(any(min(pixel) > 210 for pixel in pixels))
        self.assertFalse(list(self.folder.glob(".cutline-*")))

    def test_aspects_and_styles(self):
        cases = [
            ("9:16", "paper", 1080, 1920),
            ("16:9", "signal", 1920, 1080),
            ("1:1", "none", 1080, 1080),
        ]
        for aspect, style, w, h in cases:
            with self.subTest(aspect=aspect):
                out = self.folder / f"{style}.mp4"
                render.render(self.src, out, 0.5, 0.82, WORDS, aspect, style)
                info = render.probe(out)
                self.assertEqual((info["width"], info["height"]), (w, h))
                self.assertAlmostEqual(info["duration"], 0.32, delta=0.05)

    def test_rotation_metadata_is_applied_exactly_once(self):
        # -display_rotation requires FFmpeg 6 or newer.
        rotated = self.folder / "portrait.mov"
        _ffmpeg("-display_rotation", "90", "-i", self.src, "-c", "copy", rotated)
        self.assertEqual(render.probe(rotated)["width"], 360)
        out = render.render(rotated, self.folder / "upright.mp4", 0, 0.36, WORDS)
        info = render.probe(out)
        self.assertEqual((info["width"], info["height"]), (360, 640))

    def test_invalid_trims_options_and_overwrites(self):
        out = self.folder / "should not exist.mp4"
        with self.assertRaises(ValueError):
            render.render(self.src, out, 0, 5, [])
        with self.assertRaises(ValueError):
            render.render(self.src, out, 0, 1, [], "x")
        with self.assertRaises(ValueError):
            render.render(self.src, out, 0, 1, [], style="x")
        with self.assertRaises(ValueError):
            render.render(self.src, self.src, 0, 1, [])
        self.assertFalse(out.exists())

    def test_failure_preserves_previous_output(self):
        out = self.folder / "previous.mp4"
        out.write_bytes(b"previous")
        with patch(
            "render._run",
            side_effect=[
                json.dumps(
                    {
                        "format": {"duration": "2"},
                        "streams": [
                            {"codec_type": "video", "width": 640, "height": 360},
                            {"codec_type": "audio", "channels": 2},
                        ],
                    }
                ).encode(),
                RuntimeError("failed"),
            ],
        ):
            with self.assertRaises(RuntimeError):
                render.render(self.src, out, 0, 1, WORDS)
        self.assertEqual(out.read_bytes(), b"previous")
        self.assertFalse(list(self.folder.glob(".cutline-*")))


if __name__ == "__main__":
    unittest.main()
