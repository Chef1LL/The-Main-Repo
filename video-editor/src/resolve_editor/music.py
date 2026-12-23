"""Free background music: a personal library, plus search and download of openly licensed tracks."""

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .media import EditorError, Media, ffmpeg, probe, slug, workspace

API = "https://api.openverse.org/v1/audio/"
AUDIO_TYPES = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac", ".aif", ".aiff"}
# Both allow commercial use and editing. "by" also needs the artist credited.
LICENSES = "cc0,by"
MAX_BYTES = 100_000_000


def library() -> Path:
    folder = workspace() / "music"
    folder.mkdir(exist_ok=True)
    return folder


def _credits() -> dict:
    index = library() / "credits.json"
    return json.loads(index.read_text("utf-8")) if index.exists() else {}


def _get(url: str, limit: int) -> bytes:
    if urllib.parse.urlsplit(url).scheme != "https":
        raise EditorError(f"Refusing to download over an insecure address: {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "resolve-editor/0.1"})
    try:
        with urllib.request.urlopen(request, timeout=60) as reply:
            data = reply.read(limit + 1)
    except urllib.error.HTTPError as error:
        hint = " The free search has an hourly limit, so try again later." if error.code == 429 else ""
        raise EditorError(f"The music service answered {error.code}.{hint}") from error
    except OSError as error:
        raise EditorError(f"Could not reach the music service: {error}") from error
    if len(data) > limit:
        raise EditorError("That file is too large to be a music track.")
    return data


def search(query: str, max_results: int = 10) -> list[dict]:
    params = urllib.parse.urlencode({"q": query, "license": LICENSES, "category": "music",
                                     "page_size": max(1, min(max_results, 20))})
    results = json.loads(_get(f"{API}?{params}", 5_000_000))["results"]
    return [{
        "id": r["id"], "title": r["title"], "artist": r.get("creator"),
        "seconds": round((r.get("duration") or 0) / 1000), "license": r["license"],
        "credit_required": r["license"] != "cc0", "genres": r.get("genres") or [],
        "tags": [t["name"] for t in r.get("tags") or []][:10], "listen": r.get("foreign_landing_url"),
    } for r in results]


def download(track_id: str) -> dict:
    if not re.fullmatch(r"[0-9a-f-]{36}", track_id):
        raise EditorError("Use an id from search_music.")
    track = json.loads(_get(f"{API}{track_id}/", 5_000_000))
    # Checked again here because an id need not have come from our filtered search.
    if track.get("license") not in LICENSES.split(","):
        raise EditorError(f"That track's licence ({track.get('license')}) doesn't allow this use.")
    target = library() / f"{slug(track['title'])}-{track_id[:8]}.mp3"
    raw = target.with_suffix(".part")
    try:
        raw.write_bytes(_get(track["url"], MAX_BYTES))
        ffmpeg("-i", str(raw), "-vn", "-map_metadata", "-1", "-b:a", "256k", str(target))
    finally:
        raw.unlink(missing_ok=True)
    credits = _credits()
    credits[target.name] = {
        "title": track["title"], "artist": track.get("creator"), "license": track["license"],
        "credit": track.get("attribution"), "page": track.get("foreign_landing_url"),
    }
    (library() / "credits.json").write_text(json.dumps(credits, ensure_ascii=False, indent=1), "utf-8")
    return {"path": str(target), **credits[target.name]}


def list_library() -> list[dict]:
    credits = _credits()
    return [{"path": str(f), "seconds": round(probe(f).duration), **credits.get(f.name, {})}
            for f in sorted(library().iterdir()) if f.suffix.lower() in AUDIO_TYPES]


def credit_for(path: Path) -> str | None:
    """The credit line to publish, for a downloaded track that needs one."""
    if path.parent != library().resolve():
        return None
    entry = _credits().get(path.name, {})
    return entry.get("credit") if entry.get("license") == "by" else None


def loudness(path: Path) -> float:
    """Integrated loudness in LUFS. Silence reads as -70."""
    found = re.findall(r"I:\s+(-?[\d.]+|-?inf|nan) LUFS", ffmpeg("-i", str(path), "-vn", "-af", "ebur128", "-f", "null", "-"))
    try:
        return max(-70.0, float(found[-1]))
    except (IndexError, ValueError):
        return -70.0


def make_bed(track: Media, voice: Path, seconds: float, out: Path, below_voice: float = 12, duck: bool = True) -> None:
    """Loop, level, fade and duck a track so it sits under the voice for exactly `seconds`."""
    if not track.has_audio:
        raise EditorError(f"{track.path.name} has no sound.")
    voice_level = loudness(voice)
    speaking = voice_level > -50
    target = voice_level - below_voice if speaking else -16.0
    gain = min(30.0, target - loudness(track.path))
    fade = min(2.5, seconds / 4)
    chain = (f"[0:a:0]aresample=48000,aformat=channel_layouts=stereo,volume={gain:.2f}dB,"
             f"atrim=0:{seconds:.6f},afade=t=in:d={min(1.0, fade):.3f},"
             f"afade=t=out:st={seconds - fade:.3f}:d={fade:.3f},apad[music]")
    end = "[music]alimiter=limit=0.9:level=0[bed]"
    if duck and speaking:
        # The voice is brought to a known level first, so ducking works the same for quiet recordings.
        # Both are padded, because the compressor drops the tail of whichever input ends first.
        chain += f";[1:a]apad,volume={-16 - voice_level:.2f}dB[key]"
        end = ("[music][key]sidechaincompress=threshold=0.03:ratio=4:attack=40:release=700:makeup=1,"
               "alimiter=limit=0.9:level=0[bed]")
    ffmpeg("-stream_loop", "-1", "-i", str(track.path), "-i", str(voice), "-filter_complex", f"{chain};{end}",
           "-map", "[bed]", "-t", f"{seconds:.6f}", "-c:a", "pcm_s16le", str(out))
