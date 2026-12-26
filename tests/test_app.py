"""HTTP integration tests. Files live in private temporary directories for each test."""

import json
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import app


WORDS = [
    {"text": "Ready", "start": 0.1, "end": 0.48},
    {"text": "for", "start": 0.5, "end": 0.65},
    {"text": "liftoff.", "start": 0.67, "end": 1.2},
]


def fixture_analysis(source, progress=None, vocabulary=""):
    if progress:
        progress(45, "Transcribing")
    return {
        "duration": 2.0,
        "language": "en",
        "words": WORDS,
        "clips": [],
        "sentences": [{"text": "Ready for liftoff.", "start": 0.1, "end": 1.2}],
        "models": {"transcriber": "fixture", "embedder": "fixture"},
    }


class AppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.media = cls.root / "media"
        cls.media.mkdir()
        cls.seeds = {}
        for filename, codec in [("demo.mp4", "libx264"), ("upload.mkv", "mpeg4")]:
            dest = cls.media / filename
            subprocess.run(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=0x21283a:s=640x360:r=25:d=2",
                    "-f",
                    "lavfi",
                    "-i",
                    "anullsrc=channel_layout=mono:sample_rate=16000:d=2",
                    "-c:v",
                    codec,
                    "-c:a",
                    "aac",
                    str(dest),
                ],
                check=True,
            )
            cls.seeds[filename] = dest.read_bytes()
        (cls.media / "demo.json").write_text(
            json.dumps(fixture_analysis(None)), encoding="utf-8"
        )
        cls.base = "http://127.0.0.1:8766"

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=self.root)
        self.addCleanup(temp.cleanup)
        local = Path(temp.name)
        app._demo.cache_clear()
        self.addCleanup(app._demo.cache_clear)
        self.enterContext(patch.multiple(app, MEDIA=self.media, DATA=local / "private"))
        self.enterContext(
            patch.object(app.engine, "status", return_value={"ready": True})
        )
        self.transcribe = self.enterContext(
            patch.object(app.engine, "analyze", side_effect=fixture_analysis)
        )
        self.client = self.enterContext(TestClient(app.app, base_url=self.base))

    def _upload(self, payload):
        response = self.client.post(
            "/api/upload",
            files={"file": ("../clip.mp4", payload)},
            data={"vocabulary": "Tranquility"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        key = response.json()["id"]
        for _ in range(100):
            state = self.client.get("/api/job/" + key).json()
            if state["status"] != "pending":
                return key, state
            time.sleep(0.075)
        self.fail("Timed out waiting for local analysis.")

    def test_local_only(self):
        for headers in (
            {"Host": "external.invalid"},
            {"Origin": "https://external.invalid"},
            {"Sec-Fetch-Site": "cross-site"},
            {"Origin": "null"},
        ):
            response = self.client.get("/api/status", headers=headers)
            self.assertEqual(response.status_code, 403)
        status = self.client.get("/api/status", headers={"Origin": self.base})
        self.assertEqual(status.json(), {"ready": True})
        self.assertEqual(status.headers["cache-control"], "no-store")

    def test_demo_media_ranges_and_missing_project(self):
        data = self.client.get("/api/project/demo").json()
        self.assertEqual(data["media"], "/api/media/demo")
        self.assertEqual(data["width"], 640)
        self.assertEqual(len(data["waveform"]), 440)
        sample = self.client.get(data["media"], headers={"Range": "bytes=30-69"})
        self.assertEqual(sample.status_code, 206)
        self.assertEqual(sample.content, self.seeds["demo.mp4"][30:70])
        self.assertEqual(self.client.delete("/api/project/demo").status_code, 403)
        self.assertEqual(self.client.get("/api/project/unknown").status_code, 404)
        self.assertEqual(self.client.get("/api/project/" + "1" * 32).status_code, 404)

    def test_caption_edits_do_not_mutate_source(self):
        export = {"start": 0.31, "end": 1.1, "format": "srt", "edits": {"2": "launch!"}}
        preview = self.client.post("/api/captions/demo", json=export).json()
        self.assertEqual(preview[0][0]["start"], 0.31)
        self.assertEqual(preview[0][-1]["text"], "launch!")
        srt = self.client.post("/api/export/demo", json=export)
        self.assertIn("Ready for launch!", srt.text)
        self.assertIn("00:00:00,000 --> 00:00:00,790", srt.text)
        self.assertIn(".srt", srt.headers["content-disposition"])
        self.assertEqual(self.client.get("/api/project/demo").json()["words"], WORDS)

    def test_real_mp4_file_export(self):
        response = self.client.post(
            "/api/export/demo",
            json={
                "start": 0.3,
                "end": 1.2,
                "format": "mp4",
                "aspect": "original",
                "style": "signal",
                "edits": {"0": "Standby"},
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment", response.headers["content-disposition"])
        self.assertEqual(response.headers["content-type"], "video/mp4")
        path = app.DATA / "export.mp4"
        path.write_bytes(response.content)
        self.assertAlmostEqual(app.render.probe(path)["duration"], 0.9, delta=0.05)

    def test_error_contract(self):
        for bad in [
            {"end": 3.0},
            {"start": -1},
            {"start": 0.95},
            {"aspect": "oops"},
            {"edits": {"-1": "word"}},
            {"edits": {"3": "no"}},
            {"edits": {"2": "a" * 81}},
        ]:
            res = self.client.post(
                "/api/export/demo", json={"start": 0, "end": 1, **bad}
            )
            self.assertEqual(res.status_code, 422)
            self.assertIsInstance(res.json()["detail"], str)
        with patch.object(
            app.engine, "search", side_effect=RuntimeError("sensitive path")
        ):
            res = self.client.post("/api/search/demo", json={"query": "land"})
            self.assertEqual(res.status_code, 503)
            self.assertNotIn("sensitive path", res.text)
        with patch.object(
            app.engine, "search", return_value=[{"text": "matched"}]
        ) as search:
            res = self.client.post("/api/search/demo", json={"query": "moon"})
            self.assertEqual(res.json(), [{"text": "matched"}])
            self.assertEqual(search.call_args.args[1], "moon")

    def test_normalize_upload_list_reopen_delete(self):
        for file in ("demo.mp4", "upload.mkv"):
            with self.subTest(file=file):
                key, state = self._upload(self.seeds[file])
                self.assertEqual(state["status"], "ready", state)
                self.assertEqual(state["progress"], 100)
                self.assertEqual(
                    self.transcribe.call_args.kwargs["vocabulary"], "Tranquility"
                )
                self.assertEqual(
                    self.client.get("/api/projects").json(),
                    [
                        {"name": "clip.mp4", "id": key, "status": "ready"},
                    ],
                )
                project = self.client.get("/api/project/" + key).json()
                self.assertEqual(project["words"], WORDS)
                self.assertEqual(self.client.get(project["media"]).status_code, 200)
                path = app.DATA / key / "source.mp4"
                self.assertEqual(app.render._metadata(path)[1]["codec_name"], "h264")
                self.assertFalse((path.parent / "upload.bin").exists())
                self.assertEqual(
                    self.client.delete("/api/project/" + key).json(), {"deleted": True}
                )
                self.assertFalse(path.parent.exists())
                self.assertEqual(self.client.get("/api/projects").json(), [])

    def test_corrupt_upload_removes_media_and_reports_failure(self):
        key, state = self._upload(b"invalid file contents")
        self.assertEqual(state["status"], "error")
        self.assertEqual([p.name for p in (app.DATA / key).iterdir()], ["job.json"])
        self.assertEqual(self.client.get("/api/project/" + key).status_code, 409)
        self.assertEqual(
            self.client.delete("/api/project/" + key).json(), {"deleted": True}
        )

    def test_early_upload_rejections_do_not_leave_data(self):
        with patch.object(app, "MAX_FILE", 10):
            response = self.client.post(
                "/api/upload", files={"file": ("large.mp4", b"x" * 120)}
            )
            self.assertEqual(response.status_code, 413)
        response = self.client.post("/api/upload", files={"file": ("empty.mp4", b"")})
        self.assertEqual(response.status_code, 422)
        with patch.object(app.engine, "status", return_value={"ready": False}):
            response = self.client.post(
                "/api/upload", files={"file": ("name.mp4", b"video")}
            )
            self.assertEqual(response.status_code, 503)
        self.assertEqual(self.client.get("/api/projects").json(), [])

    def test_interrupted_job_can_be_deleted(self):
        key = "4" * 32
        folder = app.DATA / key
        folder.mkdir()
        app._report(folder, "interrupted", 5, "Analyzing")
        self.assertEqual(self.client.get("/api/job/" + key).json()["status"], "error")
        self.assertEqual(self.client.delete("/api/project/" + key).status_code, 200)


if __name__ == "__main__":
    unittest.main()
