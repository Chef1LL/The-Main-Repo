import pytest

from resolve_editor.media import ffmpeg


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("RESOLVE_EDITOR_HOME", str(tmp_path / "home"))
    return tmp_path / "home"


@pytest.fixture(scope="session")
def footage(tmp_path_factory):
    folder = tmp_path_factory.mktemp("It's footage & more #1")
    talk = folder / "talk 100%.mp4"
    # Red, green, blue, white, two seconds each. Sound in the first and third colours, silence in the others.
    colours = "".join(f"color={c}:s=640x360:r=30000/1001:d=2.002[v{i}];" for i, c in enumerate(["red", "lime", "blue", "white"]))
    ffmpeg("-filter_complex", colours + "[v0][v1][v2][v3]concat=n=4[v];"
           "sine=440:r=48000:d=8.008,volume='if(between(mod(t,4),0,2),0.5,0)':eval=frame[a]",
           "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-timecode", "01:00:00:00", str(talk))
    broll = folder / "broll.mp4"
    ffmpeg("-f", "lavfi", "-i", "color=yellow:s=1280x720:r=25:d=3", "-f", "lavfi", "-i", "sine=900:d=3",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-shortest", str(broll))
    song = folder / "song.mp3"
    ffmpeg("-f", "lavfi", "-i", "sine=220:d=1.5", str(song))
    return {"talk": talk, "broll": broll, "song": song}
