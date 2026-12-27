import asyncio
import json
import subprocess
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

import pytest

from resolve_editor import captions, edit, fcpxml, media, music, server, setup, speech
from resolve_editor.media import EditorError


def pixel(video, at, x=0.5, y=0.5):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(at), "-i", str(video), "-frames:v", "1", "-vf",
                          f"crop=2:2:iw*{x}:ih*{y},scale=1:1,format=rgb24", "-f", "rawvideo", "-"], capture_output=True).stdout
    return ["high" if c > 180 else "low" if c < 75 else "mid" for c in raw]


RED, LIME, BLUE = ["high", "low", "low"], ["low", "high", "low"], ["low", "low", "high"]


def when(value):
    return Fraction(value.rstrip("s"))


def said(*words):
    return [{"text": t, "start": s, "end": e} for t, s, e in words]


# --- reading media

def test_probe_reads_rate_and_timecode(footage):
    info = media.probe(footage["talk"])
    assert (info.width, info.height, info.has_audio) == (640, 360, True)
    assert media.standard_rate(info.fps) == Fraction(30000, 1001)
    assert info.timecode == "01:00:00:00"


@pytest.mark.parametrize("code, rate, frames", [
    ("01:00:00:00", Fraction(25), 90000),
    ("01:00:00;00", Fraction(30000, 1001), 107892),
    ("00:01:00;02", Fraction(30000, 1001), 1800),
    (None, Fraction(24), 0),
])
def test_timecode(code, rate, frames):
    assert media.timecode_seconds(code, rate) == frames / rate


def test_contact_sheet_is_a_jpeg(footage):
    assert media.contact_sheet(footage["talk"], frames=5)[:2] == b"\xff\xd8"


# --- finding cuts

def test_tighten_removes_the_silences(footage):
    result = speech.tighten(footage["talk"], keep=0.1)
    assert [(round(s["start"]), round(s["end"])) for s in result["segments"]] == [(0, 2), (4, 6)]
    assert result["new_seconds"] == pytest.approx(4.2, abs=0.15)


def test_sound_is_read_for_transcription(footage):
    sound = speech._samples(footage["talk"])
    assert abs(len(sound) / 16000 - 8.008) < 0.1
    assert abs(sound[8000:24000]).max() > 0.05 and abs(sound[40000:56000]).max() < 0.01  # a tone, then silence


def test_tighten_cuts_filler_words(footage):
    words = said(("Um,", 0.5, 0.8), ("hello", 0.9, 1.4))
    result = speech.tighten(footage["talk"], end=2, transcript={"words": words})
    assert [(s["start"], s["end"]) for s in result["segments"]] == [(0, 0.5), (0.8, 2)]


# --- captions

def test_srt_breaks_at_sentences_and_never_overlaps():
    text = captions.to_srt(said(("Hello", 0, 0.4), ("there.", 0.4, 0.8), ("Next", 0.9, 1.2)))
    assert text == "1\n00:00:00,000 --> 00:00:00,900\nHello there.\n\n2\n00:00:00,900 --> 00:00:01,500\nNext\n"


def test_long_caption_gets_two_balanced_lines():
    words = said(*[(f"word{i}", i * 0.3, i * 0.3 + 0.2) for i in range(10)])
    lines = captions.to_srt(words).split("\n")[2:4]
    assert all(20 < len(line) <= 40 for line in lines)


def test_highlight_marks_one_word_at_a_time_and_neutralises_codes():
    text = captions.to_ass(said(("{\\b1}hi", 0, 0.3), ("you", 0.3, 0.6)), 1080, 1920, "highlight")
    events = [line for line in text.splitlines() if line.startswith("Dialogue")]
    assert len(events) == 2 and "(/B1)HI" in events[0]
    assert events[1].endswith("(/B1)HI {\\c&H00D4FF&}YOU{\\c}")


def test_words_follow_their_clip_when_reordered(footage):
    main = edit._place([{"source": footage["talk"], "start": 4, "end": 6}, {"source": footage["talk"], "start": 0, "end": 2}],
                       Fraction(25), True)
    spoken = {footage["talk"].resolve(): {"words": said(("first", 0.5, 1), ("cut", 3, 3.5), ("second", 5, 5.5))}}
    moved = edit.timeline_words(main, Fraction(25), spoken)
    assert [(w["text"], w["start"]) for w in moved] == [("second", 1.0), ("first", 2.5)]


# --- the whole build

@pytest.fixture
def built(footage, monkeypatch):
    monkeypatch.setattr(edit, "transcribe", lambda *a: {"words": said(("Hello", 0.2, 0.9), ("world", 4.3, 5.2))})
    return edit.build(
        "My Edit", [{"source": footage["talk"], "start": 4.004, "end": 6.006}, {"source": footage["talk"], "start": 0, "end": 2.002}],
        overlays=[{"source": footage["broll"], "start": 1, "end": 2, "at": 2.5}],
        captions="bold", music=str(footage["song"]))


def test_video_shows_the_right_things_at_the_right_time(built):
    video = built["video"]
    assert media.probe(video).duration == pytest.approx(4.004, abs=0.05)
    assert pixel(video, 0.0, y=0.2) == BLUE and pixel(video, 1.96, y=0.2) == BLUE
    assert pixel(video, 2.01, y=0.2) == RED and pixel(video, 3.8, y=0.2) == RED
    assert pixel(video, 3.0, y=0.2) == ["high", "high", "low"]


def test_caption_overlay_is_transparent_except_for_text(built, tmp_path):
    def alpha(at):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(at), "-i", built["caption_overlay"], "-frames:v", "1",
                              "-vf", "alphaextract,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout
        return max(raw), sum(v > 128 for v in raw) / len(raw)
    top, share = alpha(0.7)
    assert top > 240 and 0.001 < share < 0.3
    assert alpha(1.9)[0] < 8


def test_music_bed_covers_the_edit_and_ducks(footage, tmp_path):
    voice, bed = tmp_path / "voice.wav", tmp_path / "bed.wav"
    media.ffmpeg("-i", str(footage["talk"]), "-ac", "2", str(voice))
    music.make_bed(media.probe(footage["song"]), voice, 8.0, bed)
    assert media.probe(bed).duration == pytest.approx(8.0, abs=0.01)

    def level(start):
        cut = tmp_path / "cut.wav"
        media.ffmpeg("-ss", str(start), "-t", "0.8", "-i", str(bed), str(cut))
        return music.loudness(cut)
    assert level(4.8) < level(3.0) - 3  # quieter while someone is speaking


def test_timeline_file(built, footage):
    root = ET.parse(built["timeline"]).getroot()
    resources = root.find("resources")
    assets = {a.get("id"): a for a in resources.findall("asset")}
    ids = [r.get("id") for r in resources]
    assert len(ids) == len(set(ids))
    for asset in assets.values():
        path = urllib.request.url2pathname(urllib.parse.urlsplit(asset.find("media-rep").get("src")).path)
        assert Path(path).is_file()
    clips = root.findall(".//spine/asset-clip")
    frame = Fraction(1001, 30000)
    for node in root.iter("asset-clip"):
        assert node.get("ref") in assets
        for key in ("offset", "duration"):
            assert (when(node.get(key)) / frame).denominator == 1, key
    assert [when(c.get("offset")) for c in clips] == [0, 60 * frame]
    # The source starts at one hour of non-drop timecode, and clip times count from there.
    assert when(clips[0].get("start")) == (108000 + 120) * frame
    lanes = {n.get("lane"): n for c in clips for n in c.findall("asset-clip")}
    assert set(lanes) == {"1", "2", "-1"}
    broll = next(n for n in clips[1].findall("asset-clip"))
    assert when(broll.get("offset")) == (108000 + 15) * frame
    assert broll.find("adjust-volume").get("amount") == "-96dB"


def test_other_shapes_and_silent_sources(footage, tmp_path):
    silent = tmp_path / "silent.mp4"
    media.ffmpeg("-i", str(footage["broll"]), "-an", "-c", "copy", str(silent))
    result = edit.build("Short", [{"source": silent, "start": 0, "end": 1}, {"source": footage["talk"], "start": 0, "end": 1}],
                        width=1080, height=1920, fps=30, music=str(footage["song"]), video="full")
    video = media.probe(result["video"])
    assert (video.width, video.height) == (1080, 1920)
    assert video.duration == pytest.approx(2, abs=0.05)
    assert "subtitles" not in result


def test_many_cuts_do_not_drift(footage):
    cuts = [{"source": footage["talk"], "start": i * 0.17, "end": i * 0.17 + 0.11} for i in range(40)]
    main = edit._place(cuts, Fraction(30000, 1001), True)
    result = edit.build("Fast", cuts, video="none", music=str(footage["song"]))
    expected = float(sum(s["frames"] for s in main) * Fraction(1001, 30000))
    assert media.probe(result["music_bed"]).duration == pytest.approx(expected, abs=0.001)


def test_a_second_build_never_replaces_the_first(footage):
    cut = [{"source": footage["talk"], "start": 0, "end": 0.5}]
    one, two = (edit.build("Same", cut, video="none")["folder"] for _ in range(2))
    assert one != two


@pytest.mark.parametrize("cut", [
    {"start": 0, "end": 99999, "source": "missing.mp4"}, {"start": 3, "end": 1}, {"start": 50, "end": 60}, {"start": 0}])
def test_bad_cuts_are_explained(footage, cut):
    with pytest.raises(EditorError):
        edit.build("Bad", [{"source": str(footage["talk"]), **cut}])


def test_windows_paths_become_file_addresses():
    assert fcpxml.file_url(r"D:\My Clips\it's #1.mp4") == "file:///D:/My%20Clips/it%27s%20%231.mp4"
    assert fcpxml.file_url(r"\\nas\clips\a.mp4") == "file://nas/clips/a.mp4"


# --- music search

TRACK = {"id": "5f7af4b0-3629-4345-83ae-9ca5bca2e9d9", "title": "Intro", "creator": "zero-project", "license": "by",
         "duration": 222000, "genres": None, "tags": [{"name": "calm"}], "foreign_landing_url": "https://example.com/t",
         "url": "https://example.com/t.mp3", "attribution": '"Intro" by zero-project is licensed under CC BY 3.0.'}


def fake_service(monkeypatch, track, audio):
    def get(url, limit):
        if url == track["url"]:
            return audio.read_bytes()
        return json.dumps({"results": [track]} if "?" in url else track).encode()
    monkeypatch.setattr(music, "_get", get)


def test_downloaded_music_keeps_its_credit(footage, monkeypatch):
    fake_service(monkeypatch, TRACK, footage["song"])
    found = music.search("calm")[0]
    assert found["seconds"] == 222 and found["credit_required"]
    saved = music.download(found["id"])
    assert music.list_library()[0]["credit"] == TRACK["attribution"]
    result = edit.build("Scored", [{"source": footage["talk"], "start": 0, "end": 1}], music=saved["path"], video="none")
    assert result["credit_to_publish"] == TRACK["attribution"]


def test_unsuitable_licences_and_addresses_are_refused(footage, monkeypatch):
    with pytest.raises(EditorError):
        music._get("http://example.com/a.mp3", 10)
    fake_service(monkeypatch, {**TRACK, "license": "by-nc"}, footage["song"])
    with pytest.raises(EditorError):
        music.download(TRACK["id"])


# --- the server and setup

def test_server_over_the_protocol(footage, monkeypatch):
    from mcp import Client

    async def session():
        async with Client(server.mcp) as client:
            names = {t.name for t in (await client.list_tools()).tools}
            assert {"build_edit", "transcribe", "search_music", "view_frames", "editing_guide"} <= names
            sheet = await client.call_tool("view_frames", {"path": str(footage["talk"])})
            assert sheet.content[0].type == "image"
            monkeypatch.setattr(server, "WAIT", 0)
            made = await client.call_tool("build_edit", {
                "name": "Via Claude", "segments": [{"source": str(footage["talk"]), "start": 0, "end": 1}]})
            assert made.structured_content["status"] == "running"
            monkeypatch.setattr(server, "WAIT", 60)
            made = await client.call_tool("check_job", {"job": made.structured_content["job"]})
            assert Path(made.structured_content["video"]).is_file()
            bad = await client.call_tool("inspect_media", {"path": "nope.mp4"})
            assert bad.is_error and "File not found" in bad.content[0].text
    asyncio.run(session())


def test_desktop_settings_are_merged_and_backed_up(tmp_path):
    path = tmp_path / "claude_desktop_config.json"
    path.write_text(json.dumps({"theme": "dark", "mcpServers": {"mine": {"command": "x"}, "davinci-resolve": {"command": "own"}}}))
    before = path.read_text()
    setup.connect_desktop(path, {"resolve-editor": {"command": "py", "args": []}, "davinci-resolve": {"command": "new"}})
    after = json.loads(path.read_text())
    assert after["theme"] == "dark" and set(after["mcpServers"]) == {"mine", "davinci-resolve", "resolve-editor"}
    assert after["mcpServers"]["davinci-resolve"]["command"] == "own"
    assert (tmp_path / "claude_desktop_config.json.before-resolve-editor").read_text() == before


def test_broken_desktop_settings_are_left_alone(tmp_path):
    path = tmp_path / "claude_desktop_config.json"
    path.write_text("{oops")
    with pytest.raises(json.JSONDecodeError):
        setup.connect_desktop(path, {})
    assert path.read_text() == "{oops"
