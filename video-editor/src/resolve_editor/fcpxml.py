"""Writing the timeline file that DaVinci Resolve imports (free and Studio)."""

import urllib.parse
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

from .media import Media, standard_rate, timecode_seconds


def file_url(path: Path) -> str:
    text = str(path).replace("\\", "/")
    if text.startswith("//"):  # network share: the server name is part of the address
        return "file:" + urllib.parse.quote(text, safe="/")
    return "file:///" + urllib.parse.quote(text.lstrip("/"), safe="/:")


def seconds(value: Fraction | int) -> str:
    value = Fraction(value)
    return f"{value.numerator}/{value.denominator}s" if value.denominator != 1 else f"{value.numerator}s"


def write(out: Path, name: str, fps: Fraction, width: int, height: int, segments: list[dict],
          overlays: list[dict], captions: Media | None, music: Media | None, fill: bool) -> None:
    """Segments and overlays carry `media` plus whole-frame `start_frame`, `frames` and, for overlays, `at_frame`."""
    root = ET.Element("fcpxml", version="1.9")
    resources = ET.SubElement(root, "resources")
    formats: dict[tuple, str] = {}
    assets: dict[Path, tuple[str, Fraction]] = {}

    def format_id(rate: Fraction, w: int, h: int) -> str:
        key = (rate, w, h)
        if key not in formats:
            formats[key] = f"r{len(formats) + len(assets) + 1}"
            ET.SubElement(resources, "format", id=formats[key], frameDuration=seconds(1 / rate),
                          width=str(w), height=str(h))
        return formats[key]

    sequence_format = format_id(fps, width, height)

    def asset(media: Media) -> tuple[str, Fraction]:
        if media.path not in assets:
            rate = standard_rate(media.fps) if media.has_video else fps
            picture = {"hasVideo": "1", "videoSources": "1",
                       "format": format_id(rate, media.width, media.height)} if media.has_video else {}
            sound = {"hasAudio": "1", "audioSources": "1", "audioChannels": str(media.channels or 2),
                     "audioRate": str(media.sample_rate or 48000)} if media.has_audio else {}
            start = timecode_seconds(media.timecode, rate)
            ident = f"r{len(formats) + len(assets) + 1}"
            length = Fraction(int(media.duration * rate)) / rate
            node = ET.SubElement(resources, "asset", id=ident, name=media.path.name, start=seconds(start),
                                 duration=seconds(length), **picture, **sound)
            ET.SubElement(node, "media-rep", kind="original-media", src=file_url(media.path))
            assets[media.path] = (ident, start)
        return assets[media.path]

    total = sum(s["frames"] for s in segments)
    # Resources must come first in the file, so register every asset before the timeline is written.
    for item in [*segments, *overlays]:
        asset(item["media"])
    for extra in (captions, music):
        if extra:
            asset(extra)

    event = ET.SubElement(ET.SubElement(root, "library"), "event", name=name)
    sequence = ET.SubElement(ET.SubElement(event, "project", name=name), "sequence", format=sequence_format,
                             duration=seconds(total / fps), tcStart="0s", tcFormat="NDF",
                             audioLayout="stereo", audioRate="48k")
    spine = ET.SubElement(sequence, "spine")

    def clip(parent, media: Media, start_frame: int, frames: int, offset: Fraction, **extra) -> ET.Element:
        ident, base = asset(media)
        node = ET.SubElement(parent, "asset-clip", ref=ident, name=media.path.name, offset=seconds(offset),
                             start=seconds(base + start_frame / fps), duration=seconds(frames / fps), **extra)
        if media.has_video and fill:
            ET.SubElement(node, "adjust-conform", type="fill")
        return node

    placed = []
    position = 0
    for segment in segments:
        node = clip(spine, segment["media"], segment["start_frame"], segment["frames"], position / fps)
        _, base = asset(segment["media"])
        placed.append((position, position + segment["frames"], node, base + segment["start_frame"] / fps))
        position += segment["frames"]

    def connect(media: Media, start_frame: int, frames: int, at: int, lane: int) -> ET.Element:
        """Attach a clip to whichever main clip it starts over; its offset counts in that clip's own time."""
        begin, _, parent, parent_start = next(p for p in placed if p[0] <= at < p[1])
        return clip(parent, media, start_frame, frames, parent_start + (at - begin) / fps, lane=str(lane))

    for overlay in overlays:
        node = connect(overlay["media"], overlay["start_frame"], overlay["frames"], overlay["at_frame"], 1)
        if overlay["media"].has_audio:
            ET.SubElement(node, "adjust-volume", amount="-96dB")
    if captions:
        connect(captions, 0, total, 0, 2)
    if music:
        connect(music, 0, total, 0, -1)

    ET.indent(root)
    out.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n'
                   + ET.tostring(root, encoding="unicode") + "\n", "utf-8")
