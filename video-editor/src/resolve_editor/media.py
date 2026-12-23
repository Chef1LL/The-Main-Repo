"""Running ffmpeg, reading media files, and the workspace folder."""

import json
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError


class EditorError(ToolError):
    """A problem worth showing as it is. The server hides the text of every other kind of error."""


def workspace() -> Path:
    """Where edits, transcripts and music go. Source footage is never written to."""
    root = Path(os.environ.get("RESOLVE_EDITOR_HOME") or Path.home() / "Videos" / "AI Editor")
    root.mkdir(parents=True, exist_ok=True)
    return root


def run(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    # Setup records where ffmpeg is, because apps opened before it was installed have an old PATH.
    exe = shutil.which(args[0]) or shutil.which(args[0], path=os.environ.get("RESOLVE_EDITOR_FFMPEG", ""))
    if not exe:
        raise EditorError(f"{args[0]} is not installed or not on PATH. Run the setup script again.")
    # stdin must be closed: the MCP server speaks over it, and ffmpeg would read from it.
    done = subprocess.run(
        [exe, *args[1:]], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
        text=True, encoding="utf-8", errors="replace",
    )
    if done.returncode:
        raise EditorError(f"{args[0]} failed: {done.stderr.strip()[-1500:]}")
    return done


def ffmpeg(*args: str, cwd: Path | None = None) -> str:
    return run(["ffmpeg", "-hide_banner", "-nostats", "-y", *map(str, args)], cwd).stderr


@dataclass(frozen=True)
class Media:
    path: Path
    duration: float
    has_video: bool
    has_audio: bool
    width: int = 0
    height: int = 0
    fps: Fraction = Fraction(0)
    variable_rate: bool = False
    channels: int = 0
    sample_rate: int = 0
    timecode: str | None = None


def _rate(value: str | None) -> Fraction:
    try:
        return Fraction(value or "0")
    except (ValueError, ZeroDivisionError):
        return Fraction(0)


STANDARD_RATES = [Fraction(n * 1000, 1001) for n in (24, 30, 48, 60, 120)] + [
    Fraction(n) for n in (24, 25, 30, 48, 50, 60, 100, 120)
]


def standard_rate(rate: Fraction) -> Fraction:
    """Snap a measured rate to the timeline rate an editor would choose."""
    if rate <= 0:
        return Fraction(30)
    return min(STANDARD_RATES, key=lambda r: abs(r - rate))


def probe(path: str | Path) -> Media:
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise EditorError(f"File not found: {path}")
    out = run(["ffprobe", "-v", "error", "-of", "json", "-show_format", "-show_streams", str(path)]).stdout
    info = json.loads(out)
    streams = info.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    durations = [info.get("format", {}).get("duration"), *(s.get("duration") for s in streams)]
    duration = next((float(d) for d in durations if d not in (None, "N/A")), 0.0)
    if duration <= 0 or not (video or audio):
        raise EditorError(f"{path.name} has no playable video or audio.")
    if not video:
        return Media(path, duration, False, True, channels=audio.get("channels", 2),
                     sample_rate=int(audio.get("sample_rate", 48000)))
    nominal, average = _rate(video.get("r_frame_rate")), _rate(video.get("avg_frame_rate"))
    width, height = video["width"], video["height"]
    rotation = next((d["rotation"] for d in video.get("side_data_list", []) if "rotation" in d), 0)
    if abs(int(rotation)) % 180 == 90:  # phones store vertical video sideways
        width, height = height, width
    tags = [video.get("tags", {}), info.get("format", {}).get("tags", {}), *(s.get("tags", {}) for s in streams)]
    return Media(
        path, duration, True, audio is not None, width, height, average or nominal,
        bool(average and nominal and abs(average - nominal) / nominal > Fraction(1, 200)),
        audio.get("channels", 0) if audio else 0, int(audio.get("sample_rate", 0)) if audio else 0,
        next((t["timecode"] for t in tags if t.get("timecode")), None),
    )


def timecode_seconds(timecode: str | None, fps: Fraction) -> Fraction:
    """Start time of a clip from its embedded timecode, including drop-frame."""
    match = re.fullmatch(r"(\d+):(\d+):(\d+)([:;.])(\d+)", timecode or "")
    if not match or fps <= 0:
        return Fraction(0)
    h, m, s, sep, f = match.groups()
    h, m, s, f = int(h), int(m), int(s), int(f)
    base = round(fps)
    frames = (h * 3600 + m * 60 + s) * base + f
    if sep != ":" and base in (30, 60):
        minutes = h * 60 + m
        frames -= (base // 15) * (minutes - minutes // 10)
    return frames / fps


def slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower()[:60] or "edit"


def contact_sheet(path: str | Path, start: float = 0, end: float | None = None, frames: int = 12) -> bytes:
    """A grid of evenly spaced frames, so Claude can see the footage."""
    media = probe(path)
    if not media.has_video:
        raise EditorError(f"{media.path.name} has no picture.")
    end = min(end or media.duration, media.duration)
    if not 0 <= start < end:
        raise EditorError("start must be before end, and inside the clip.")
    frames = max(1, min(frames, 30))
    columns = min(4, frames)
    folder = workspace() / "cache"
    folder.mkdir(exist_ok=True)
    out = folder / f"sheet-{os.getpid()}.jpg"
    ffmpeg("-ss", str(start), "-t", str(end - start), "-i", str(media.path), "-vf",
           f"fps={frames / (end - start):.6f},scale=400:-2,tile={columns}x{-(-frames // columns)}",
           "-frames:v", "1", "-q:v", "4", str(out))
    data = out.read_bytes()
    out.unlink()
    return data
