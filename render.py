"""Local video inspection and clip export. Only the Python standard library is required.

Requires FFmpeg and ffprobe on PATH, including libass, libx264 and AAC.
The caller controls local input and output paths. Word times use seconds from
the start of the source. Exports use clip-relative captions.
"""

from __future__ import annotations

import array
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import NamedTuple


_ASPECTS = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080)}
_STYLES = ("signal", "paper", "none")
_INPUT = [
    "-protocol_whitelist",
    "file",
    "-format_whitelist",
    "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpeg,mpegts,ogg",
]
_MAX_SECONDS = 7200


def _file(path: Path) -> Path:
    path = Path(path)
    if path.as_posix().startswith("//"):
        raise ValueError("Choose a local file.")
    resolved = path.resolve()
    if resolved.as_posix().startswith("//") or not resolved.is_file():
        raise ValueError("Choose an existing local file.")
    return resolved


def _run(program: str, args: list[str], timeout: int, cwd: Path | None = None) -> bytes:
    executable = shutil.which(program)
    if not executable:
        raise RuntimeError("Install FFmpeg and ffprobe, then restart Cutline.")
    try:
        proc = subprocess.run(
            [
                str(Path(executable).resolve()),
                "-hide_banner",
                "-loglevel",
                "error",
                *args,
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            cwd=cwd,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Processing took too long. Try a shorter video.") from error
    if proc.returncode:
        if program == "ffprobe":
            raise ValueError("Unreadable or unsupported video. Try an MP4 with audio.")
        if b"No such filter" in proc.stderr or b"Unknown encoder" in proc.stderr:
            raise RuntimeError("Use an FFmpeg build with libass, libx264 and AAC.")
        raise RuntimeError(
            "FFmpeg could not process this clip. Check the media and free space."
        )
    return proc.stdout


def _metadata(path: Path) -> tuple[dict, dict, dict]:
    raw = _run(
        "ffprobe",
        [
            *_INPUT,
            "-show_entries",
            "format=duration:stream=codec_type,codec_name,pix_fmt,width,height,sample_aspect_ratio,channels"
            ":stream_disposition=attached_pic:stream_side_data=rotation",
            "-of",
            "json",
            "-i",
            str(_file(path)),
        ],
        30,
    )
    meta = json.loads(raw)
    streams = meta.get("streams", [])
    video = next(
        (
            s
            for s in streams
            if s.get("codec_type") == "video"
            and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not video or not audio or not audio.get("channels"):
        raise ValueError("Choose a video with an audio track.")
    duration = float(meta.get("format", {}).get("duration", 0))
    if not 0 < duration <= _MAX_SECONDS:
        raise ValueError("Video duration is missing or outside the supported range.")
    width, height = int(video.get("width", 0)), int(video.get("height", 0))
    sar = video.get("sample_aspect_ratio", "")
    if re.fullmatch(r"[1-9]\d*:[1-9]\d*", sar):
        num, denom = map(int, sar.split(":"))
        width = round(width * num / denom)
    if not (2 <= width <= 8192 and 2 <= height <= 8192):
        raise ValueError("Video dimensions are outside the supported range.")
    for item in video.get("side_data_list", []):
        if abs(item.get("rotation", 0)) % 180 == 90:
            width, height = height, width
            break
    return {"width": width, "height": height, "duration": duration}, video, audio


def probe(path: Path) -> dict:
    """Validate local media and return duration and square-pixel display dimensions."""
    return _metadata(path)[0]


def normalize(path: Path, dest: Path, limit: int = 1200) -> dict:
    """Create a browser-compatible local source, preserving compatible streams."""
    info, video, audio = _metadata(path)
    if not 1 <= info["duration"] <= limit:
        raise ValueError(
            f"Choose a video between one second and {limit // 60} minutes."
        )
    if max(info["width"], info["height"], video["width"], video["height"]) > 4096:
        raise ValueError("Choose a video with a longest edge of 4096 pixels or less.")
    copy_video = video.get("codec_name") == "h264" and video.get("pix_fmt") == "yuv420p"
    copy_audio = audio.get("codec_name") == "aac" and audio["channels"] <= 2
    video_args = (
        ["-c:v", "copy"]
        if copy_video
        else [
            "-vf",
            "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-threads",
            "4",
            "-c:v",
            "libx264",
            "-crf",
            "19",
            "-preset",
            "veryfast",
            "-pix_fmt",
            "yuv420p",
        ]
    )
    audio_args = (
        ["-c:a", "copy"] if copy_audio else ["-c:a", "aac", "-b:a", "160k", "-ac", "2"]
    )
    _run(
        "ffmpeg",
        [
            "-nostdin",
            "-n",
            "-filter_threads",
            "3",
            *_INPUT,
            "-threads",
            "3",
            "-i",
            str(_file(path)),
            "-t",
            str(info["duration"]),
            "-map",
            "0:V:0",
            "-map",
            "0:a:0",
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            *video_args,
            *audio_args,
            "-movflags",
            "+faststart",
            "-fs",
            str(900 * 1024 * 1024),
            str(Path(dest).absolute()),
        ],
        timeout=max(180, math.ceil(info["duration"] * 4)),
    )
    result = probe(dest)
    if abs(info["duration"] - result["duration"]) > 0.5:
        raise ValueError("Could not convert the entire video. Try a smaller MP4.")
    return result


def waveform(path: Path, bins: int = 440) -> list[float]:
    """Reduce the first audio stream to peak amplitudes. Silence stays at zero."""
    if not isinstance(bins, int) or not 1 <= bins <= 8192:
        raise ValueError("Choose between 1 and 8192 waveform bins.")
    duration = probe(path)["duration"]
    # Keep waveform bins on the video clock. An audio stream can start late
    # or finish early, in which case stretching its peaks misleads the editor.
    pcm = _run(
        "ffmpeg",
        [
            "-nostdin",
            *_INPUT,
            "-i",
            str(_file(path)),
            "-t",
            str(duration),
            "-map",
            "0:a:0",
            "-af",
            "aresample=4000:async=1:first_pts=0,apad",
            "-ac",
            "1",
            "-ar",
            "4000",
            "-f",
            "s16le",
            "pipe:1",
        ],
        180,
    )
    samples = array.array("h", pcm)
    if sys.byteorder == "big":
        samples.byteswap()
    if not samples:
        raise ValueError("The audio stream contains no decodable samples.")
    peaks = []
    n = len(samples)
    for i in range(bins):
        block = samples[i * n // bins : (i + 1) * n // bins]
        peaks.append(max(max(block, default=0), -min(block, default=0)))
    largest = max(peaks) or 1
    return [round(v / largest, 4) for v in peaks]


def _range(start: float, end: float) -> tuple[float, float]:
    start, end = float(start), float(end)
    if not (0 <= start < end <= _MAX_SECONDS and math.isfinite(end)):
        raise ValueError("Choose a valid start and end time.")
    return start, end


class _Word(NamedTuple):
    begin: int  # milliseconds from clip start
    end: int
    text: str


def _cues(words: list[dict], start: float, end: float):
    """Clamp to the trim, collapse timing overlaps, and split at natural pauses."""
    items = []
    for word in words:
        a, b = float(word["start"]), float(word["end"])
        if not (math.isfinite(a) and math.isfinite(b)):
            raise ValueError("Invalid word timing.")
        a, b = max(a, start), min(b, end)
        if b <= a:
            continue
        text = re.sub(
            r"[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]", " ", str(word["text"])
        )
        text = " ".join(text.split())
        if not text:
            continue
        if len(text) > 128:
            raise ValueError("Use shorter caption words.")
        left, right = round((a - start) * 1000), round((b - start) * 1000)
        if right > left:
            items.append(_Word(left, right, text))
    items.sort(key=lambda w: w.begin)
    group = []
    for i, word in enumerate(items):
        if i + 1 < len(items):
            word = word._replace(end=min(word.end, items[i + 1].begin))
        if word.end <= word.begin:
            continue
        if group and (
            len(group) >= 5
            or word.begin - group[-1].end >= 450
            or group[-1].text.endswith((".", "!", "?"))
            or len(" ".join(w.text for w in group)) + 1 + len(word.text) > 34
        ):
            yield group
            group = []
        group.append(word)
    if group:
        yield group


def _stamp(ms: int, *, ass: bool = False) -> str:
    hours, left = divmod(ms, 3_600_000)
    minutes, left = divmod(left, 60_000)
    seconds, millis = divmod(left, 1000)
    if ass:
        return f"{hours}:{minutes:02}:{seconds:02}.{millis // 10:02}"
    return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"


def caption_groups(words: list[dict], start: float, end: float) -> list[list[dict]]:
    """Give browser previews the same phrase breaks and absolute times as exports."""
    start, end = _range(start, end)
    return [
        [
            {
                "start": start + w.begin / 1000,
                "end": start + w.end / 1000,
                "text": w.text,
            }
            for w in group
        ]
        for group in _cues(words, start, end)
    ]


# Only renderer-created ASS directives may reach libass. Also avoid HTML and
# legacy SSA controls in SRT players. Preserve accented text and punctuation.
_LITERAL = str.maketrans({"\\": "∖", "{": "❴", "}": "❵", "<": "‹", ">": "›"})


def srt(words: list[dict], start: float, end: float) -> str:
    """Return plain, editable SRT, including the overlapping words at both edges."""
    blocks = []
    for i, group in enumerate(_cues(words, *_range(start, end)), 1):
        text = " ".join(w.text for w in group).translate(_LITERAL)
        timing = f"{_stamp(group[0].begin)} --> {_stamp(group[-1].end)}"
        blocks.append(f"{i}\n{timing}\n{text}\n\n")
    return "".join(blocks)


def _captions(words, start, end, width, height, style):
    """One stable text layout per phrase. Only the foreground color changes."""
    portrait = height > width
    size = max(1, round(min(width, height) * 0.072))
    gap = round(width * 0.07)
    bottom = round(height * (0.18 if portrait else 0.12))
    if style == "paper":
        settings = f"3,{size * 0.12:.2f},0"
    else:
        settings = f"1,{size * 0.055:.2f},{size * 0.035:.2f}"
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "ScaledBorderAndShadow: yes",
        "WrapStyle: 0",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
        "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        f"Style: Clip,Arial,{size},&H00FFFFFF,&H00FFFFFF,&H00100D0A,&H660C0905,"
        f"-1,0,0,0,100,100,0,0,{settings},2,{gap},{gap},{bottom},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for group in _cues(words, start, end):
        tokens = [w.text.translate(_LITERAL) for w in group]
        # libass wraps at spaces. Keep unusually long, unbroken words visible.
        fitted = min(size, max(1, int((width - 2 * gap) / max(map(len, tokens)))))
        prefix = "" if fitted == size else r"{\fs" + str(fitted) + "}"
        times = sorted({t for w in group for t in (w.begin, w.end)})
        if style == "paper":
            times = [times[0], times[-1]]
        for left, right in zip(times, times[1:]):
            if left // 10 == right // 10:
                continue
            pieces = list(tokens)
            if style == "signal":
                for i, word in enumerate(group):
                    if word.begin <= left < word.end:
                        pieces[i] = r"{\1c&H47FFD1&}" + tokens[i] + r"{\1c&HFFFFFF&}"
            lines.append(
                f"Dialogue: 0,{_stamp(left, ass=True)},{_stamp(right, ass=True)},"
                f"Clip,,0,0,0,,{prefix}{' '.join(pieces)}"
            )
    return "\n".join(lines) + "\n"


def render(
    source: Path,
    output: Path,
    start: float,
    end: float,
    words: list[dict],
    aspect: str = "original",
    style: str = "signal",
) -> Path:
    """Accurately trim a local video and atomically publish a validated H.264/AAC MP4."""
    start, end = _range(start, end)
    if aspect != "original" and aspect not in _ASPECTS:
        raise ValueError("Unsupported aspect ratio.")
    if style not in _STYLES:
        raise ValueError("Unsupported caption style.")
    source = _file(source)
    output = Path(output).absolute()
    if (
        output.as_posix().startswith("//")
        or output.suffix.lower() != ".mp4"
        or output.resolve() == source
    ):
        raise ValueError("Choose a separate local MP4 output.")
    info = probe(source)
    if end > info["duration"] + 0.05 or start >= info["duration"]:
        raise ValueError("Clip extends beyond the end of the video.")
    end = min(end, info["duration"])
    duration = end - start
    filters = []
    if aspect == "original":
        width, height = info["width"] // 2 * 2, info["height"] // 2 * 2
    else:
        width, height = _ASPECTS[aspect]
        ratio = width / height
        filters.append(f"crop='min(iw,ih*{ratio}/sar)':'min(ih,iw*sar/{ratio})'")
    filters.extend((f"scale={width}:{height}:flags=lanczos", "setsar=1"))
    output.parent.mkdir(parents=True, exist_ok=True)
    # A fixed relative filename avoids injecting Windows paths or caption text
    # into FFmpeg's filter language. Each request has its own working directory.
    with tempfile.TemporaryDirectory(prefix=".cutline-", dir=output.parent) as folder:
        tmp = Path(folder)
        if style != "none":
            captions = _captions(words, start, end, width, height, style)
            if "\nDialogue:" in captions:
                (tmp / "clip.ass").write_text(captions, encoding="utf-8")
                filters.append("ass=clip.ass")
        _run(
            "ffmpeg",
            [
                "-nostdin",
                "-filter_threads",
                "3",
                "-ss",
                f"{start:.6f}",
                *_INPUT,
                "-threads",
                "3",
                "-i",
                str(source),
                "-t",
                f"{duration:.6f}",
                "-map",
                "0:V:0",
                "-map",
                "0:a:0",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-vf",
                ",".join(filters),
                "-c:v",
                "libx264",
                "-crf",
                "18",
                "-preset",
                "veryfast",
                "-threads",
                "4",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "160k",
                "-ar",
                "48000",
                "-ac",
                "2",
                "-movflags",
                "+faststart",
                "clip.mp4",
            ],
            timeout=max(120, round(duration * 5)),
            cwd=tmp,
        )
        result = tmp / "clip.mp4"
        actual = probe(result)
        if (actual["width"], actual["height"]) != (width, height) or abs(
            actual["duration"] - duration
        ) > 0.25:
            raise RuntimeError(
                "Unexpected clip dimensions or duration. Try another trim."
            )
        result.replace(output)
    return output
