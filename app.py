"""Cutline, a single-user workstation. Run with python app.py on loopback only."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from functools import lru_cache
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.datastructures import UploadFile
from starlette.concurrency import run_in_threadpool
import uvicorn

import engine
import render


ROOT = Path(__file__).resolve().parent
MEDIA, WEB, DATA = ROOT / "media", ROOT / "web", ROOT / ".data"
MAX_FILE = 400 * 1024 * 1024
ID = re.compile(r"[0-9a-f]{32}")
_lock = threading.Lock()
_active: set[str] = set()
_exporting: set[str] = set()
_render_slot = threading.BoundedSemaphore(1)
_upload_slots = threading.BoundedSemaphore(3)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # One worker bounds CPU usage. Only one application process should own DATA.
    DATA.mkdir(mode=0o700, exist_ok=True)
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cutline")
    app.state.pool = pool
    try:
        yield
    finally:
        await run_in_threadpool(pool.shutdown, wait=True)


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def local_only(request: Request, call_next):
    host = request.headers.get("host", "").lower()
    origin = request.headers.get("origin")
    site = request.headers.get("sec-fetch-site")
    # A localhost link can navigate to the UI, never directly to private uploads.
    ui_link = (
        request.method == "GET"
        and request.url.path == "/"
        and request.headers.get("sec-fetch-mode") == "navigate"
    )
    # Enforce the same origin even for multipart uploads that skip a preflight.
    if (
        not re.fullmatch(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::\d{1,5})?", host)
        or (origin and origin != f"http://{host}")
        or (site not in (None, "same-origin", "none") and not ui_link)
    ):
        return JSONResponse({"detail": "Open Cutline on localhost."}, 403)
    if request.method == "POST":
        length = request.headers.get("content-length", "")
        if (
            not re.fullmatch(r"\d{1,12}", length)
            or "transfer-encoding" in request.headers
        ):
            return JSONResponse({"detail": "Include a fixed request size."}, 411)
        uploading = request.url.path == "/api/upload"
        limit = MAX_FILE + 65536 if uploading else 1024 * 1024
        if int(length) > limit:
            return JSONResponse(
                {
                    "detail": "Upload limit is 400 MiB."
                    if uploading
                    else "Reduce the number of edits."
                },
                413,
            )
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    return response


@app.exception_handler(RequestValidationError)
async def bad_input(request, error):
    key = error.errors()[0].get("loc", ["request"])[-1]
    label = key if key in Export.model_fields or key == "query" else "request"
    return JSONResponse({"detail": f"Check the {label} and try again."}, 422)


@app.exception_handler(Exception)
async def internal_error(request, error):
    return JSONResponse(
        {"detail": "Local processing failed. Check your setup and retry."}, 500
    )


def _write(path: Path, value: dict):
    part = path.with_suffix(".part")
    part.write_text(
        json.dumps(value, ensure_ascii=False, allow_nan=False), encoding="utf-8"
    )
    part.replace(path)


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _folder(key: str) -> Path:
    if ID.fullmatch(key):
        path = DATA / key
        if path.is_dir() and path.resolve() == DATA.resolve() / key:
            return path
    raise HTTPException(404, "Project not found on this device.")


def _job(key: str):
    with _lock:
        folder = _folder(key)
        try:
            state = _read(folder / "job.json")
        except (OSError, ValueError):
            state = {"status": "pending", "name": "Interrupted upload"}
        if state["status"] == "pending" and key not in _active:
            state.update(
                status="error",
                progress=0,
                message="Analysis was interrupted. Delete the project and upload again.",
            )
        return state


def _project(key: str):
    if key == "demo":
        return _demo()
    if _job(key)["status"] != "ready":
        raise HTTPException(
            409, "This project is not ready. Check the analysis status."
        )
    try:
        return _read(_folder(key) / "project.json")
    except (OSError, ValueError):
        raise HTTPException(404, "The local transcript is unavailable.") from None


@lru_cache(maxsize=1)
def _demo():
    video = MEDIA / "demo.mp4"
    try:
        result = _read(MEDIA / "demo.json")
        info = render.probe(video)
        peaks = result.get("waveform") or render.waveform(video)
    except (OSError, ValueError, RuntimeError):
        raise HTTPException(
            503, "Demo unavailable. Check the demo files and FFmpeg."
        ) from None
    return {
        **result,
        **info,
        "id": "demo",
        "name": "Apollo 11 · Lunar landing",
        "media": "/api/media/demo",
        "waveform": peaks,
    }


def _source(key: str) -> Path:
    if key == "demo":
        path = MEDIA / "demo.mp4"
    else:
        if _job(key)["status"] != "ready":
            raise HTTPException(409, "Wait until analysis is complete.")
        path = _folder(key) / "source.mp4"
    if not path.is_file():
        raise HTTPException(404, "The local video is unavailable.")
    return path


@app.get("/api/status")
def status():
    result = engine.status()
    unavailable = [tool for tool in ("ffmpeg", "ffprobe") if not shutil.which(tool)]
    if unavailable:
        result = {
            **result,
            "ready": False,
            "missing": result.get("missing", []) + unavailable,
        }
    return result


@app.get("/api/project/{key}")
def project(key: str):
    return _project(key)


@app.get("/api/projects")
def projects():
    result = []
    for folder in DATA.iterdir():
        if not ID.fullmatch(folder.name):
            continue
        try:
            state = _job(folder.name)
            result.append(
                (
                    folder.stat().st_mtime_ns,
                    {
                        "id": folder.name,
                        "name": state["name"],
                        "status": state["status"],
                    },
                )
            )
        except (OSError, HTTPException):
            continue
    return [item for _, item in sorted(result, key=lambda row: row[0], reverse=True)]


@app.api_route("/api/media/{key}", methods=["GET", "HEAD"])
def media(key: str):
    return FileResponse(_source(key), media_type="video/mp4")


@app.get("/api/job/{key}")
def job(key: str):
    return _job(key)


@app.delete("/api/project/{key}")
def delete(key: str):
    if key == "demo":
        raise HTTPException(403, "The shared demo is read only.")
    with _lock:
        folder = _folder(key)
        if key in _active or key in _exporting:
            raise HTTPException(
                409, "Please wait for processing to finish before deleting."
            )
        try:
            _remove(folder)
        except OSError:
            raise HTTPException(
                409, "Close the active video or export and try deleting it again."
            ) from None
    return {"deleted": True}


def _remove(folder: Path):
    # Only remove known files from a previously validated private UUID directory.
    for name in (
        "source.mp4",
        "upload.bin",
        "project.json",
        "project.part",
        "job.part",
        "job.json",
    ):
        (folder / name).unlink(missing_ok=True)
    folder.rmdir()


def _report(
    folder: Path, name: str, percent: int, message: str, state: str = "pending"
):
    with _lock:
        _write(
            folder / "job.json",
            {
                "status": state,
                "name": name,
                "progress": percent,
                "message": message,
            },
        )
        if state != "pending":
            _active.discard(folder.name)


def _analyze(folder: Path, name: str, vocabulary: str):
    source, original = folder / "source.mp4", folder / "upload.bin"

    def progress(percent, message):
        _report(folder, name, min(98, 10 + int(percent * 0.88)), message)

    try:
        _report(folder, name, 3, "Preparing a browser-compatible MP4")
        info = render.normalize(original, source)
        original.unlink()
        _report(folder, name, 8, "Reading the waveform")
        peaks = render.waveform(source)
        result = engine.analyze(source, progress=progress, vocabulary=vocabulary)
        _write(
            folder / "project.json",
            {
                **result,
                **info,
                "id": folder.name,
                "name": name,
                "media": f"/api/media/{folder.name}",
                "waveform": peaks,
            },
        )
        _report(folder, name, 100, "Highlights ready", "ready")
    except Exception as exc:
        # Retain a retry explanation without retaining failed source material.
        cleanup_failed = False
        for path in (
            original,
            source,
            folder / "project.json",
            folder / "project.part",
        ):
            try:
                path.unlink(missing_ok=True)
            except OSError:
                cleanup_failed = True
        safe = (
            "Choose ",
            "Video ",
            "No ",
            "This video ",
            "Cannot decode ",
            "Unreadable ",
            "Processing took ",
            "FFmpeg ",
            "Use an FFmpeg ",
            "Could not convert ",
            "Install FFmpeg ",
        )
        message = (
            str(exc)
            if isinstance(exc, (ValueError, RuntimeError)) and str(exc).startswith(safe)
            else "Analysis failed. Check the local model files and try a video with clear English speech."
        )
        if cleanup_failed:
            message += (
                " Close the video and delete this project to clear the remaining files."
            )
        _report(folder, name, 0, message, "error")
    finally:
        with _lock:
            _active.discard(folder.name)
        _upload_slots.release()


def _queue(file: UploadFile, vocabulary: str):
    name = (
        re.sub(
            r"[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]",
            "",
            re.split(r"[\\/]", file.filename or "Recording")[-1],
        )[:180].strip()
        or "Recording"
    )
    key = uuid4().hex
    folder = DATA / key
    with _lock:
        folder.mkdir(mode=0o700)
        _active.add(key)
    try:
        _report(folder, name, 1, "Queued on this computer")
        with (folder / "upload.bin").open("xb") as out:
            while chunk := file.file.read(1024 * 1024):
                if out.tell() + len(chunk) > MAX_FILE:
                    raise HTTPException(413, "Upload limit is 400 MiB.")
                out.write(chunk)
        app.state.pool.submit(_analyze, folder, name, vocabulary)
    except Exception:
        with _lock:
            _active.discard(key)
            _remove(folder)
        raise
    return {"id": key}


@app.post("/api/upload")
async def upload(request: Request):
    if not status()["ready"]:
        raise HTTPException(
            503, "Complete local model and FFmpeg setup before uploading a recording."
        )
    if not _upload_slots.acquire(blocking=False):
        raise HTTPException(
            429, "Three recordings are already queued. Try again shortly."
        )
    queued = False
    try:
        async with request.form(max_files=1, max_fields=1, max_part_size=8192) as form:
            file = form.get("file")
            vocabulary = form.get("vocabulary", "")
            if not isinstance(file, UploadFile) or not file.size:
                raise HTTPException(422, "Choose a nonempty video file.")
            if file.size > MAX_FILE:
                raise HTTPException(413, "Upload limit is 400 MiB.")
            if not isinstance(vocabulary, str) or len(vocabulary) > 240:
                raise HTTPException(422, "Use at most 240 characters for vocabulary.")
            result = await run_in_threadpool(_queue, file, vocabulary.strip())
            queued = True
            return result
    finally:
        if not queued:
            _upload_slots.release()


class Search(BaseModel):
    query: str = Field(max_length=500)


@app.post("/api/search/{key}")
def search(key: str, body: Search):
    data = _project(key)
    try:
        return engine.search(data, body.query)
    except Exception:
        raise HTTPException(
            503, "Check the local MiniLM model and restart Cutline."
        ) from None


class Export(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    start: float = Field(ge=0)
    end: float = Field(gt=0)
    aspect: Literal["original", "9:16", "1:1", "16:9"] = "original"
    style: Literal["signal", "paper", "none"] = "signal"
    format: Literal["mp4", "srt"] = "mp4"
    edits: dict[str, str] = Field(default_factory=dict, max_length=10000)


def _edited(key: str, body: Export):
    data = _project(key)
    if (
        not 0.099999 <= body.end - body.start <= 180.000001
        or body.end > data["duration"] + 0.05
    ):
        raise HTTPException(422, "Choose 0.1 to 180 seconds inside the video.")
    # Never mutate the cached demo or the saved transcript.
    words = [word.copy() for word in data["words"]]
    for index, text in body.edits.items():
        if (
            not re.fullmatch(r"0|[1-9]\d{0,6}", index)
            or int(index) >= len(words)
            or len(text) > 80
        ):
            raise HTTPException(
                422, "Check edited word numbers and the 80 character limit."
            )
        words[int(index)]["text"] = text.strip()
    return words


@app.post("/api/captions/{key}")
def captions(key: str, body: Export):
    return render.caption_groups(_edited(key, body), body.start, body.end)


class _Download(FileResponse):
    """Clean up temporary exports on both successful downloads and disconnects."""

    def __init__(self, folder, path, filename):
        self.folder = folder
        super().__init__(path, media_type="video/mp4", filename=filename)

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.folder.cleanup()


@app.post("/api/export/{key}")
def export(key: str, body: Export):
    words = _edited(key, body)
    basename = f"cutline-{round(body.start * 1000)}-{round(body.end * 1000)}"
    if body.format == "srt":
        text = render.srt(words, body.start, body.end)
        if not text:
            raise HTTPException(
                422, "Select a section containing speech to export subtitles."
            )
        return Response(
            text,
            media_type="application/x-subrip; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{basename}.srt"'},
        )
    if not _render_slot.acquire(blocking=False):
        raise HTTPException(
            429, "Another clip is rendering. Try again once it finishes."
        )
    folder = None
    try:
        with _lock:
            _exporting.add(key)
        source = _source(key)
        folder = tempfile.TemporaryDirectory(prefix="cutline-export-")
        path = render.render(
            source,
            Path(folder.name) / "clip.mp4",
            body.start,
            body.end,
            words,
            body.aspect,
            body.style,
        )
        return _Download(folder, path, basename + ".mp4")
    except HTTPException:
        raise
    except Exception as error:
        if folder:
            folder.cleanup()
        detail = (
            str(error)
            if isinstance(error, (ValueError, RuntimeError))
            else "Export failed. Check disk space and FFmpeg."
        )
        raise HTTPException(422, detail) from None
    finally:
        with _lock:
            _exporting.discard(key)
        _render_slot.release()


@app.get("/")
def index():
    return FileResponse(WEB / "index.html", media_type="text/html")


app.mount("/web", StaticFiles(directory=WEB, check_dir=False), name="web")
app.mount("/", StaticFiles(directory=WEB, check_dir=False), name="assets")


def configure_event_loop():
    # Chromium cancels HTTP range requests while scrubbing. Windows Proactor
    # can raise WinError 10054 in its socket shutdown callback on Python 3.12.
    # This single-user server only needs sockets. FFmpeg runs in a worker thread.
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


if __name__ == "__main__":
    configure_event_loop()
    uvicorn.run(app, host="127.0.0.1", port=8766, access_log=False, proxy_headers=False)
