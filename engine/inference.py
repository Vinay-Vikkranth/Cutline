"""CPU-only inference. Both models are fixed, local and loaded on demand."""

import os
import threading
from functools import lru_cache

import numpy as np

from .bootstrap import FILES, MODELS, checked

_RATE = 16_000
_MAX_SECONDS = 90 * 60
_THREADS = min(4, os.cpu_count() or 1)
_LOCK = threading.Lock()
_FORMATS = (
    "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,ogg,mp3,wav,aac,flac,avi,mpeg,mpegts,asf,flv"
)


def _verify(folder):
    for name in FILES:
        if name.startswith(folder + "/") and not checked(name, MODELS / name):
            raise RuntimeError(f"Invalid {name}. Run python engine/bootstrap.py.")


@lru_cache(maxsize=1)
def _whisper():
    _verify("base.en")
    from faster_whisper import WhisperModel

    return WhisperModel(
        str(MODELS / "base.en"),
        device="cpu",
        compute_type="int8",
        local_files_only=True,
        cpu_threads=_THREADS,
        num_workers=1,
    )


@lru_cache(maxsize=1)
def _minilm():
    _verify("minilm")
    import onnxruntime as ort
    from tokenizers import Tokenizer

    options = ort.SessionOptions()
    options.intra_op_num_threads = _THREADS
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(
        str(MODELS / "minilm/model.onnx"),
        sess_options=options,
        providers=["CPUExecutionProvider"],
    )
    tokenizer = Tokenizer.from_file(str(MODELS / "minilm/tokenizer.json"))
    tokenizer.enable_truncation(max_length=256)
    tokenizer.enable_padding()
    return session, tokenizer


@lru_cache(maxsize=8)
def _encode(batch):
    # Cache short batches to avoid encoding the timeline on every search.
    with _LOCK:
        model, tokenizer = _minilm()
        tokens = tokenizer.encode_batch(list(batch))
    mask = np.asarray([t.attention_mask for t in tokens], dtype=np.int64)
    inputs = {
        "input_ids": np.asarray([t.ids for t in tokens], dtype=np.int64),
        "attention_mask": mask,
        "token_type_ids": np.zeros_like(mask),
    }
    hidden = model.run(["last_hidden_state"], inputs)[0]
    # Sentence Transformers' masked mean pooling, then cosine normalization.
    weights = mask[:, :, None].astype(np.float32)
    pooled = (hidden * weights).sum(axis=1) / np.maximum(1, weights.sum(axis=1))
    return pooled / np.maximum(np.linalg.norm(pooled, axis=1, keepdims=True), 1e-8)


def embeddings(texts):
    if not texts:
        return np.empty((0, 384), dtype=np.float32)
    return np.concatenate(
        [_encode(tuple(texts[i : i + 24])) for i in range(0, len(texts), 24)]
    )


def _audio_track(path):
    """Bound decoded samples independently of the container's claimed duration."""
    import av

    chunks = []
    samples = 0

    def append(chunk):
        nonlocal samples
        samples += len(chunk)
        if samples > _MAX_SECONDS * _RATE:
            raise ValueError("Choose a recording under 90 minutes.")
        chunks.append(chunk)

    try:
        # Read from a file handle. Disable nested network and filesystem protocols.
        with (
            path.open("rb") as source,
            av.open(
                source,
                mode="r",
                metadata_errors="ignore",
                options={"protocol_whitelist": "pipe", "format_whitelist": _FORMATS},
            ) as container,
        ):
            if not container.streams.audio:
                raise ValueError(
                    "This video has no audio track. Choose a file with speech."
                )
            media_duration = (container.duration or 0) / av.time_base
            if media_duration > _MAX_SECONDS + 1:
                raise ValueError("Choose a recording under 90 minutes.")
            resampler = av.AudioResampler(format="fltp", layout="mono", rate=_RATE)
            for frame in container.decode(audio=0):
                if samples == 0 and frame.time is not None:
                    delay = max(
                        0, frame.time - (container.start_time or 0) / av.time_base
                    )
                    if delay > _MAX_SECONDS:
                        raise ValueError("Unsupported audio start time.")
                    if delay > 0.02:
                        append(np.zeros(round(delay * _RATE), dtype=np.float32))
                frame.pts = None
                for out in resampler.resample(frame):
                    append(out.to_ndarray().ravel())
            for out in resampler.resample(None):
                append(out.to_ndarray().ravel())
    except (av.FFmpegError, OSError, EOFError) as exc:
        raise ValueError(
            "Cannot decode this recording. Try an MP4, WAV or MP3 file."
        ) from exc
    if not chunks:
        raise ValueError("No audio samples found in this recording.")
    samples = np.concatenate(chunks)
    if not np.isfinite(samples).all() or np.abs(samples).max() < 0.0001:
        raise ValueError(
            "No audible speech found. Try a recording with clear English speech."
        )
    return samples, media_duration or len(samples) / _RATE


def transcribe(path, report, vocabulary):
    samples, duration = _audio_track(path)
    report(8, "Loading Whisper on this device")
    with _LOCK:
        model = _whisper()
    report(12, "Transcribing speech and timing each word")
    segments, _ = model.transcribe(
        samples,
        language="en",
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500, "threshold": 0.32},
        beam_size=4,
        condition_on_previous_text=False,
        temperature=0.0,
        hotwords=str(vocabulary or "")[:240] or None,
    )
    words = []
    last_progress = 12
    for segment in segments:
        for raw in segment.words or ():
            text = raw.word.strip()
            if not text:
                continue
            previous = words[-1]["end"] if words else 0
            start = round(float(max(previous, raw.start, 0)), 3)
            end = min(round(float(raw.end), 3), duration)
            # Whisper occasionally aligns punctuation or repetitions to zero frames.
            if end <= start:
                if words and not text[0].isalnum() and text not in words[-1]["text"]:
                    words[-1]["text"] += text
                continue
            words.append(
                {
                    "start": start,
                    "end": end,
                    "text": text,
                    "confidence": round(float(np.clip(raw.probability, 0, 1)), 3),
                }
            )
        progress = int(min(80, 12 + round(68 * segment.end / duration)))
        if progress > last_progress:
            report(progress, "Transcribing speech and timing each word")
            last_progress = progress
    if not words:
        raise ValueError(
            "No English speech was detected. Try a clearer voice recording."
        )
    return words, duration
