"""Building an edit: a Resolve timeline, captions, a music bed and a watchable video."""

import tempfile
from fractions import Fraction
from pathlib import Path

from . import captions as cap
from . import fcpxml, music as mus
from .media import EditorError, Media, ffmpeg, probe, slug, standard_rate, workspace
from .speech import transcribe

RATE = 48000


def _new_folder(name: str) -> Path:
    base = workspace() / "edits"
    base.mkdir(exist_ok=True)
    version = 1
    while True:
        folder = base / (slug(name) + (f"-v{version}" if version > 1 else ""))
        try:
            folder.mkdir()
            return folder
        except FileExistsError:
            version += 1


def _place(items: list[dict], fps: Fraction, need_video: bool) -> list[dict]:
    """Check each requested range and snap it to whole frames."""
    cache: dict[str, Media] = {}
    placed = []
    for number, item in enumerate(items, 1):
        try:
            source, start, end = str(item["source"]), float(item["start"]), float(item["end"])
        except (KeyError, TypeError, ValueError) as error:
            raise EditorError(f"Clip {number} needs source, start and end.") from error
        media = cache.setdefault(source, probe(source))
        if need_video and not media.has_video:
            raise EditorError(f"Clip {number} ({media.path.name}) has no picture.")
        if not 0 <= start < end or start >= media.duration:
            raise EditorError(f"Clip {number}: {start}-{end}s is not inside {media.path.name} ({media.duration:.2f}s).")
        first = round(start * fps)
        last = min(round(end * fps), int(media.duration * fps))
        if last <= first:
            raise EditorError(f"Clip {number} is shorter than one frame.")
        placed.append({"media": media, "start_frame": first, "frames": last - first})
    return placed


def timeline_words(segments: list[dict], fps: Fraction, transcripts: dict[Path, dict]) -> list[dict]:
    """Move each spoken word from its place in the source to its place in the edit."""
    words, position = [], 0
    for segment in segments:
        start = float(segment["start_frame"] / fps)
        end = float((segment["start_frame"] + segment["frames"]) / fps)
        at = float(position / fps)
        for word in transcripts.get(segment["media"].path, {}).get("words", []):
            if start <= (word["start"] + word["end"]) / 2 < end:
                words.append({"text": word["text"], "start": at + max(word["start"], start) - start,
                              "end": at + min(word["end"], end) - start})
        position += segment["frames"]
    return words


def _join(parts: list[str], out: str, folder: Path) -> None:
    listing = folder / f"{out}.txt"
    listing.write_text("".join(f"file '{p}'\n" for p in parts), "utf-8")
    ffmpeg("-f", "concat", "-safe", "0", "-i", listing.name, "-c", "copy", out, cwd=folder)


def _voice_track(segments: list[dict], fps: Fraction, folder: Path) -> Path:
    parts, position = [], 0
    for number, segment in enumerate(segments):
        # Sample counts come from the running total, so rounding never builds up into drift.
        samples = round((position + segment["frames"]) / fps * RATE) - round(position / fps * RATE)
        position += segment["frames"]
        length = samples / RATE
        start = float(segment["start_frame"] / fps)
        source = (["-ss", f"{start:.6f}", "-t", f"{length + 0.1:.6f}", "-i", str(segment["media"].path)]
                  if segment["media"].has_audio else ["-f", "lavfi", "-i", f"anullsrc=r={RATE}:cl=stereo"])
        fade = min(0.008, length / 4)  # just enough to stop clicks at the cuts
        part = f"a{number:05d}.wav"
        ffmpeg(*source, "-map", "0:a:0", "-af",
               f"aresample={RATE}:async=1:first_pts=0,aformat=channel_layouts=stereo,apad,atrim=end_sample={samples},"
               f"afade=t=in:d={fade:.4f},afade=t=out:st={length - fade:.5f}:d={fade:.4f}",
               "-c:a", "pcm_s16le", part, cwd=folder)
        parts.append(part)
    _join(parts, "voice.wav", folder)
    return folder / "voice.wav"


def _fit(width: int, height: int, fill: bool) -> str:
    if fill:
        return f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1"
    return (f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1")


def _render(segments, overlays, fps, width, height, fill, ass: Path | None, voice: Path, bed: Path | None,
            out: Path, draft: bool, folder: Path) -> None:
    if draft and max(width, height) > 1280:
        scale = 1280 / max(width, height)
        width, height = round(width * scale / 2) * 2, round(height * scale / 2) * 2
    speed, quality = ("veryfast", "26") if draft else ("medium", "18")
    fit, parts = _fit(width, height, fill), []
    for number, segment in enumerate(segments):
        part = f"v{number:05d}.mkv"
        ffmpeg("-ss", f"{float(segment['start_frame'] / fps):.6f}", "-i", str(segment["media"].path), "-an",
               "-map", "0:v:0", "-vf", f"fps={fps},{fit},tpad=stop=-1:stop_mode=clone,format=yuv420p",
               "-frames:v", str(segment["frames"]), "-c:v", "libx264", "-preset", "veryfast", "-crf",
               "20" if draft else "12", part, cwd=folder)
        parts.append(part)
    _join(parts, "picture.mkv", folder)

    total = sum(s["frames"] for s in segments)
    inputs = ["-i", "picture.mkv", "-i", str(voice)]
    graph, last = [], "0:v"
    if bed:
        inputs += ["-i", str(bed)]
    first_overlay = 3 if bed else 2
    for i, overlay in enumerate(overlays):
        at, length = float(overlay["at_frame"] / fps), float(overlay["frames"] / fps)
        inputs += ["-ss", f"{float(overlay['start_frame'] / fps):.6f}", "-t", f"{length:.6f}",
                   "-i", str(overlay["media"].path)]
        graph.append(f"[{first_overlay + i}:v:0]fps={fps},{fit},setpts=PTS-STARTPTS+{at:.6f}/TB[o{i}]")
        graph.append(f"[{last}][o{i}]overlay=eof_action=pass:enable='between(t,{at:.6f},{at + length - 0.001:.6f})'[b{i}]")
        last = f"b{i}"
    if ass:
        (folder / "captions.ass").write_text(ass.read_text("utf-8"), "utf-8")
        graph.append(f"[{last}]ass=captions.ass[text]")  # a bare file name: Windows paths break this filter
        last = "text"
    mix = "[1:a][2:a]amix=inputs=2:normalize=0," if bed else "[1:a]"
    graph.append(f"{mix}loudnorm=I=-14:TP=-1.5:LRA=11,aresample={RATE}[sound]")
    graph.append(f"[{last}]format=yuv420p[picture]")
    ffmpeg(*inputs, "-filter_complex", ";".join(graph), "-map", "[picture]", "-map", "[sound]",
           "-frames:v", str(total), "-c:v", "libx264", "-preset", speed, "-crf", quality,
           "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out), cwd=folder)


def build(name: str, segments: list[dict], overlays: list[dict] | None = None, width: int | None = None,
          height: int | None = None, fps: float | None = None, captions: str = "none", caption_font: str = "Arial",
          caption_color: str = "FFD400", language: str | None = None, music: str | None = None,
          music_below_voice: float = 12, duck: bool = True, video: str = "draft", fill: bool = True) -> dict:
    if not segments:
        raise EditorError("An edit needs at least one clip.")
    if captions != "none" and captions not in cap.STYLES:
        raise EditorError(f"captions must be none or one of: {', '.join(cap.STYLES)}")
    if video not in ("draft", "full", "none"):
        raise EditorError("video must be draft, full or none.")
    if len(caption_color.lstrip("#")) != 6:
        raise EditorError("caption_color must be six hex digits, like FFD400.")
    if "," in caption_font:
        raise EditorError("caption_font must be a single font name.")
    first = probe(segments[0]["source"])
    rate = standard_rate(Fraction(fps).limit_denominator(1001) if fps else first.fps)
    width, height = width or first.width, height or first.height
    width, height = width - width % 2, height - height % 2
    main = _place(segments, rate, need_video=True)
    total = sum(s["frames"] for s in main)
    top = _place(overlays or [], rate, need_video=True)
    for number, (item, placed) in enumerate(zip(overlays or [], top), 1):
        if "at" not in item:
            raise EditorError(f"Overlay {number} needs 'at', its start time in the edit.")
        placed["at_frame"] = round(float(item["at"]) * rate)
        if not 0 <= placed["at_frame"] < total:
            raise EditorError(f"Overlay {number} starts outside the edit ({float(total / rate):.2f}s long).")
        placed["frames"] = min(placed["frames"], total - placed["at_frame"])
    track = probe(music) if music else None
    duration = float(total / rate)

    warnings = [f"{m.name} has a variable frame rate, so sound may drift in Resolve. Convert it to a constant rate first."
                for m in sorted({s["media"].path for s in [*main, *top] if s["media"].variable_rate})]
    words = []
    if captions != "none":
        transcripts = {p: transcribe(p, language) for p in {s["media"].path for s in main if s["media"].has_audio}}
        words = timeline_words(main, rate, transcripts)
        if not words:
            warnings.append("No speech was found, so there are no captions.")

    folder = _new_folder(name)
    result = {"folder": str(folder), "seconds": round(duration, 2), "fps": round(float(rate), 3),
              "size": f"{width}x{height}", "clips": len(main)}
    ass = overlay = bed = None
    with tempfile.TemporaryDirectory(dir=workspace()) as scratch:
        temp = Path(scratch)
        if words:
            (folder / "captions.srt").write_text(cap.to_srt(words), "utf-8")
            result["subtitles"] = str(folder / "captions.srt")
            ass = temp / "styled.ass"
            ass.write_text(cap.to_ass(words, width, height, captions, caption_font, caption_color), "utf-8")
            overlay = folder / "captions-overlay.mov"
            ffmpeg("-f", "lavfi", "-i", f"color=black@0:s={width}x{height}:r={rate},format=yuva444p10le",
                   "-vf", "ass=styled.ass:alpha=1", "-frames:v", str(total), "-c:v", "prores_ks", "-profile:v",
                   "4444", "-pix_fmt", "yuva444p10le", "-alpha_bits", "16", str(overlay), cwd=temp)
            result["caption_overlay"] = str(overlay)
        voice = _voice_track(main, rate, temp)
        if track:
            bed = folder / "music-bed.wav"
            mus.make_bed(track, voice, duration, bed, music_below_voice, duck)
            result["music_bed"] = str(bed)
            credit = mus.credit_for(track.path)
            if credit:
                (folder / "credits.txt").write_text(credit + "\n", "utf-8")
                result["credit_to_publish"] = credit
        timeline = folder / f"{slug(name)}.fcpxml"
        fcpxml.write(timeline, name, rate, width, height, main, top, probe(overlay) if overlay else None,
                     probe(bed) if bed else None, fill)
        result["timeline"] = str(timeline)
        if video != "none":
            target = folder / ("draft.mp4" if video == "draft" else "finished.mp4")
            _render(main, top, rate, width, height, fill, ass, voice, bed, target, video == "draft", temp)
            result["video"] = str(target)
    if warnings:
        result["warnings"] = warnings
    return result
