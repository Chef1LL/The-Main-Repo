"""The MCP server: what Claude sees and can call."""

import itertools
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as StillRunning
from pathlib import Path
from typing import Any

from mcp.server import MCPServer
from mcp.server.mcpserver import Image

from . import edit, media, music, speech

mcp = MCPServer(
    "resolve-editor",
    instructions=(
        "Free, local editing tools for DaVinci Resolve. Read editing_guide before the first edit. Usual order: inspect_media and view_frames, transcribe, "
        "tighten, then build_edit, which writes a timeline Resolve can import plus captions, music and a draft video. "
        "All times are in seconds. Source footage is never changed. Slow work returns a job id: pass it to check_job."
    ),
)
_pool = ThreadPoolExecutor(max_workers=1)  # one at a time: each job already uses the whole machine
_jobs: dict[str, Future] = {}
_ids = itertools.count(1)
WAIT = 40  # seconds to hold a call open; some clients give up after a minute


def _finish(job: str) -> dict[str, Any]:
    if job not in _jobs:
        raise media.EditorError(f"No job called {job}. Jobs are forgotten when the editor restarts.")
    try:
        result = _jobs[job].result(timeout=WAIT)
    except StillRunning:
        if not _jobs[job].done():
            return {"status": "running", "job": job, "next": "Call check_job with this job id."}
        raise
    except media.EditorError:
        raise
    except Exception as error:  # for example, the speech model could not be downloaded
        raise media.EditorError(f"{type(error).__name__}: {error}") from error
    return {"status": "done", **result}


def _start(work, *args, **kwargs) -> dict[str, Any]:
    job = f"job-{next(_ids)}"
    _jobs[job] = _pool.submit(work, *args, **kwargs)
    return _finish(job)


@mcp.tool()
def editing_guide() -> str:
    """How to edit well with these tools and get the result into Resolve. Read this before a first edit."""
    return (Path(__file__).parent / "skill" / "SKILL.md").read_text("utf-8")


@mcp.tool()
def check_job(job: str) -> dict[str, Any]:
    """Wait for a slow transcription or build, and get its result."""
    return _finish(job)


@mcp.tool()
def inspect_media(path: str) -> dict[str, Any]:
    """Length, size, frame rate, sound and timecode of a video or audio file."""
    info = media.probe(path)
    return {"path": str(info.path), "seconds": round(info.duration, 3), "has_video": info.has_video,
            "has_audio": info.has_audio, "width": info.width, "height": info.height,
            "fps": round(float(info.fps), 3), "variable_frame_rate": info.variable_rate, "timecode": info.timecode}


@mcp.tool()
def view_frames(path: str, start: float = 0, end: float | None = None, frames: int = 12) -> Image:
    """See the footage: a grid of up to 30 evenly spaced frames, read left to right, top to bottom."""
    return Image(data=media.contact_sheet(path, start, end, frames), format="jpeg")


@mcp.tool()
def transcribe(path: str, language: str | None = None, model: str | None = None) -> dict[str, Any]:
    """Transcribe speech on this computer, free. Lines come back as '[start-end] text' in source seconds.

    language is a code such as 'en', detected when omitted. model is a Whisper size such as 'small', 'medium' or
    'large-v3-turbo'; the default suits the computer. The first run downloads the model.
    """
    def work():
        result = speech.transcribe(path, language, model)
        return {"language": result["language"], "model": result["model"], "lines": speech.readable(result)}
    return _start(work)


@mcp.tool()
def tighten(path: str, start: float = 0, end: float | None = None, min_pause: float = 0.6, keep: float = 0.15,
            threshold_db: float = -35, remove_fillers: bool = False) -> dict[str, Any]:
    """Suggest segments with long pauses (and optionally ums and uhs) cut out. Pass them on to build_edit.

    keep is how much of each pause to leave on either side. Raise threshold_db (say -28) for noisy rooms.
    Nothing is changed by calling this.
    """
    def work():
        words = speech.transcribe(path) if remove_fillers else None
        return speech.tighten(path, start, end, min_pause, keep, threshold_db, words)
    return _start(work)


@mcp.tool()
def search_music(query: str, max_results: int = 10) -> list[dict[str, Any]]:
    """Search free music that may be used and edited commercially. Use plain mood words, such as 'calm piano'.

    Tracks with credit_required need the artist credited wherever the video is published.
    """
    return music.search(query, max_results)


@mcp.tool()
def download_music(track_id: str) -> dict[str, Any]:
    """Save a track found by search_music to the music library, with its licence and credit line."""
    return music.download(track_id)


@mcp.tool()
def list_music() -> dict[str, Any]:
    """Tracks in the music library folder. The person can drop in their own files too."""
    return {"folder": str(music.library()), "tracks": music.list_library()}


@mcp.tool()
def build_edit(name: str, segments: list[dict[str, Any]], overlays: list[dict[str, Any]] | None = None,
               captions: str = "none", music_path: str | None = None, width: int | None = None,
               height: int | None = None, fps: float | None = None, fill: bool = True, video: str = "draft",
               caption_font: str = "Arial", caption_color: str = "FFD400", language: str | None = None,
               music_below_voice: float = 12, duck: bool = True) -> dict[str, Any]:
    """Build an edit into a new folder: a Resolve timeline, captions, music and a watchable video.

    segments: the cut in order, each {"source": path, "start": s, "end": s}.
    overlays: b-roll over the main clips with its sound off, each {"source", "start", "end", "at"}, where at is its
      start time in the finished edit.
    captions: 'none', 'clean' (subtitles), 'bold' (short, large, social style) or 'highlight' (current word coloured
      with caption_color). Written as styled text over the picture, and as an editable .srt.
    music_path: any audio file. It is looped, faded and lowered under speech. music_below_voice is in decibels.
    width, height, fps: taken from the first clip when omitted. Use 1080 by 1920 for vertical video. fill crops to
      cover the frame; false adds bars.
    video: 'draft' is quick to check, 'full' is finished quality, 'none' skips it.
    """
    return _start(edit.build, name, segments, overlays, width, height, fps, captions, caption_font, caption_color,
                  language, music_path, music_below_voice, duck, video, fill)


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
