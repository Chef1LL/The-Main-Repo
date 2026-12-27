"""Free local transcription, and finding pauses and filler words to cut."""

import ctypes
import hashlib
import json
import re
import sys
import tempfile
from pathlib import Path

from .media import EditorError, ffmpeg, probe, workspace

FILLERS = {"um", "umm", "uh", "uhh", "uhm", "er", "erm", "hmm", "mm"}


def _cache_file(path: Path, language: str | None, model: str | None) -> Path:
    stat = path.stat()
    key = f"{path}|{stat.st_size}|{stat.st_mtime_ns}|{language}|{model}"
    folder = workspace() / "transcripts"
    folder.mkdir(exist_ok=True)
    return folder / f"{path.stem[:60]}-{hashlib.sha256(key.encode()).hexdigest()[:10]}.json"


def _samples(path: Path):
    """The first sound track as 16 kHz mono. Read with ffmpeg, as faster-whisper's own reader breaks with PyAV 19."""
    import numpy

    with tempfile.TemporaryDirectory() as folder:
        raw = Path(folder) / "speech.f32"
        ffmpeg("-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-f", "f32le", str(raw))
        return numpy.fromfile(raw, dtype="<f4")


def _cuda_ready() -> bool:
    """Whether the NVIDIA libraries are there. Failing over to the processor after a CUDA error can hang on Windows."""
    if sys.platform != "win32":
        return True
    try:
        ctypes.WinDLL("cublas64_12.dll")
    except OSError:
        return False
    return True


def _run_whisper(path: Path, language: str | None, model: str | None) -> dict:
    import ctranslate2
    from faster_whisper import WhisperModel

    sound = _samples(path)

    def attempt(device: str) -> dict:
        size = model or ("large-v3-turbo" if device == "cuda" else "small")
        whisper = WhisperModel(size, device=device, compute_type="float16" if device == "cuda" else "int8")
        segments, info = whisper.transcribe(
            sound, language=language, word_timestamps=True, vad_filter=True,
            initial_prompt="Um, uh, so, like, you know." if language in (None, "en") else None,
        )
        words = [{"text": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3)}
                 for s in segments for w in s.words or [] if w.word.strip()]
        return {"language": info.language, "model": size, "device": device, "words": words}

    if ctranslate2.get_cuda_device_count() and _cuda_ready():
        try:
            return attempt("cuda")
        except RuntimeError:  # an NVIDIA card without the CUDA libraries installed
            pass
    return attempt("cpu")


def transcribe(source: str | Path, language: str | None = None, model: str | None = None) -> dict:
    """Word-timed transcript in source seconds. Runs locally; cached per file."""
    media = probe(source)
    if not media.has_audio:
        raise EditorError(f"{media.path.name} has no sound to transcribe.")
    cached = _cache_file(media.path, language, model)
    if cached.exists():
        return json.loads(cached.read_text("utf-8"))
    result = {"source": str(media.path), **_run_whisper(media.path, language, model)}
    cached.write_text(json.dumps(result, ensure_ascii=False, indent=1), "utf-8")
    return result


def readable(transcript: dict, gap: float = 0.8) -> list[str]:
    """Transcript as '[start-end] text' lines, split at pauses and sentence ends."""
    lines, current = [], []

    def flush():
        if current:
            text = " ".join(w["text"] for w in current)
            lines.append(f"[{current[0]['start']:.2f}-{current[-1]['end']:.2f}] {text}")
            current.clear()

    for word in transcript["words"]:
        if current and (word["start"] - current[-1]["end"] > gap or current[-1]["text"][-1] in ".?!"):
            flush()
        current.append(word)
    flush()
    return lines


def find_pauses(source: str | Path, min_pause: float = 0.6, threshold_db: float = -35) -> list[tuple[float, float]]:
    media = probe(source)
    if not media.has_audio:
        raise EditorError(f"{media.path.name} has no sound.")
    log = ffmpeg("-i", str(media.path), "-vn", "-af",
                 f"silencedetect=noise={threshold_db}dB:d={min_pause}", "-f", "null", "-")
    starts = [max(0.0, float(x)) for x in re.findall(r"silence_start: (-?[\d.]+)", log)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", log)]
    ends += [media.duration] * (len(starts) - len(ends))
    return list(zip(starts, ends))


def tighten(source: str | Path, start: float = 0, end: float | None = None, min_pause: float = 0.6,
            keep: float = 0.15, threshold_db: float = -35, transcript: dict | None = None) -> dict:
    """Segments to keep after cutting pauses and, given a transcript, filler words."""
    media = probe(source)
    end = min(end or media.duration, media.duration)
    if not 0 <= start < end:
        raise EditorError("start must be before end, and inside the clip.")
    cuts = []
    for a, b in find_pauses(source, min_pause, threshold_db):
        # Leave a breath on each side, except where the pause runs to the edge of the clip.
        a = start if a <= start + 0.1 else a + keep
        b = end if b >= end - 0.1 else b - keep
        cuts.append((a, b, "pause"))
    for word in (transcript or {}).get("words", []):
        if re.sub(r"\W", "", word["text"]).lower() in FILLERS:
            cuts.append((word["start"], word["end"], word["text"]))
    segments, removed, cursor = [], [], start
    for a, b, why in sorted(cuts):
        a, b = max(a, cursor), min(b, end)
        if b - a <= 0.04:
            continue
        removed.append({"start": round(a, 3), "end": round(b, 3), "why": why})
        if a - cursor >= 0.1:  # anything shorter is a flash frame, so it goes too
            segments.append({"source": str(media.path), "start": round(cursor, 3), "end": round(a, 3)})
        cursor = b
    if end - cursor >= 0.1:
        segments.append({"source": str(media.path), "start": round(cursor, 3), "end": round(end, 3)})
    kept = sum(s["end"] - s["start"] for s in segments)
    return {"segments": segments, "removed": removed,
            "original_seconds": round(end - start, 2), "new_seconds": round(kept, 2)}
