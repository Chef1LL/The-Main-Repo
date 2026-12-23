"""Connects Claude to Resolve and to this toolkit. Safe to run again at any time."""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

# Pinned to a release that has been read through. Look at what changed before raising it.
COMMUNITY = "davinci-resolve-mcp@11.6.0"
RESOLVE_SERVER = {
    "Windows": Path(r"C:\Program Files\Blackmagic Design\DaVinci Resolve\ResolveMCP.exe"),
    "Darwin": Path("/Applications/DaVinci Resolve/DaVinci Resolve.app/Contents/Applications/ResolveMCP"),
}


def npx(*args: str) -> list[str]:
    # On Windows npx is a .cmd file, which can only be started through cmd.
    return (["cmd", "/c"] if platform.system() == "Windows" else []) + ["npx", "-y", COMMUNITY, *args]


def community_folder() -> Path:
    base = {"Windows": Path(os.environ.get("LOCALAPPDATA", "")), "Darwin": Path.home() / "Library/Application Support"}
    return base.get(platform.system(), Path.home() / ".local/share") / "davinci-resolve-mcp"


def servers(community: dict | None) -> dict[str, dict]:
    found = shutil.which("ffmpeg")
    result = {"resolve-editor": {
        "command": sys.executable, "args": ["-m", "resolve_editor.server"],
        "env": {"RESOLVE_EDITOR_FFMPEG": str(Path(found).parent)} if found else {},
    }}
    official = RESOLVE_SERVER.get(platform.system())
    if official and official.exists():
        result["davinci-resolve"] = {"command": str(official), "args": []}
    if community:
        result["davinci-resolve-community"] = community
    return result


def desktop_config() -> Path | None:
    """Claude Desktop's settings file, or None when the app isn't installed."""
    if platform.system() == "Windows":
        local, roaming = Path(os.environ["LOCALAPPDATA"]), Path(os.environ["APPDATA"])
        # The packaged app keeps its settings in a private folder and ignores the usual one.
        folders = [*sorted(local.glob("Packages/Claude_*/LocalCache/Roaming/Claude")), roaming / "Claude"]
    elif platform.system() == "Darwin":
        folders = [Path.home() / "Library/Application Support/Claude"]
    else:
        folders = [Path.home() / ".config/Claude"]
    folder = next((f for f in folders if f.is_dir()), None)
    return folder / "claude_desktop_config.json" if folder else None


def connect_desktop(path: Path, entries: dict[str, dict]) -> list[str]:
    config = {}
    if path.exists():
        text = path.read_text("utf-8-sig")
        config = json.loads(text) if text.strip() else {}  # a broken file stops here rather than being replaced
        backup = path.with_name(path.name + ".before-resolve-editor")
        if not backup.exists():
            shutil.copy2(path, backup)
    existing = config.setdefault("mcpServers", {})
    # A connection Resolve set up for itself is left as it is.
    added = {n: e for n, e in entries.items() if n != "davinci-resolve" or n not in existing}
    existing.update(added)
    temporary = path.with_name(path.name + ".new")
    temporary.write_text(json.dumps(config, indent=2, ensure_ascii=False), "utf-8")
    temporary.replace(path)
    return list(added)


def connect_code(claude: str, entries: dict[str, dict]) -> list[str]:
    def call(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run([claude, "mcp", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL)

    added = []
    for name, entry in entries.items():
        if name == "davinci-resolve" and call("get", name).returncode == 0:
            continue
        call("remove", "--scope", "user", name)
        env = [part for key, value in entry.get("env", {}).items() for part in ("-e", f"{key}={value}")]
        done = call("add", "--scope", "user", name, *env, "--", entry["command"], *entry["args"])
        if done.returncode:
            raise SystemExit(f"Claude Code refused {name}: {done.stderr or done.stdout}")
        added.append(name)
    skill = Path.home() / ".claude" / "skills" / "edit-video"
    shutil.copytree(Path(__file__).parent / "skill", skill, dirs_exist_ok=True)
    return added


def install_community() -> dict | None:
    """Install the community server and return how to start it."""
    if not shutil.which("npx"):
        print("Skipped the community Resolve server: Node.js is not installed.")
        return None
    print("Installing the community Resolve server...")
    env = {**os.environ, "DAVINCI_RESOLVE_MCP_INSTALL_ROOT": str(community_folder()),
           "DAVINCI_RESOLVE_MCP_PYTHON": getattr(sys, "_base_executable", sys.executable)}
    done = subprocess.run(npx("setup", "--clients", "manual", "--update-policy", "never"), env=env,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace")
    python = community_folder() / "venv" / ("Scripts/python.exe" if platform.system() == "Windows" else "bin/python")
    server = community_folder() / "src" / "server.py"
    if not (python.exists() and server.exists()):
        print(f"The community server did not install, so it was left out:\n{(done.stderr or done.stdout)[-800:]}")
        return None
    if done.returncode:  # it also reports failure when it is installed but can't reach Resolve
        print("The community server is installed, but could not reach Resolve. That is expected on free Resolve, "
              "or when Resolve is closed or not installed yet.")
    return {"command": str(python), "args": [str(server)]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-community", action="store_true", help="leave out the community Resolve server")
    parser.add_argument("--check", action="store_true", help="only report what is installed")
    options = parser.parse_args()
    official = RESOLVE_SERVER.get(platform.system())
    claude, desktop = shutil.which("claude"), desktop_config()
    print(f"ffmpeg:               {shutil.which('ffmpeg') or 'MISSING (nothing works without it)'}")
    print(f"Official Resolve link: {'found' if official and official.exists() else 'not found (needs Resolve Studio 21.1 or newer)'}")
    print(f"Claude Code:          {claude or 'not found'}")
    print(f"Claude Desktop:       {desktop.parent if desktop else 'not found'}")
    if options.check:
        return
    if not shutil.which("ffmpeg"):
        raise SystemExit("Install ffmpeg, then run this again.")
    if not claude and not desktop:
        raise SystemExit("Install Claude Desktop or Claude Code, open it once, then run this again.")
    entries = servers(None if options.no_community else install_community())
    if desktop:
        print("Connected to Claude Desktop:", ", ".join(connect_desktop(desktop, entries)))
    if claude:
        print("Connected to Claude Code:", ", ".join(connect_code(claude, entries)))
    print("\nDone. Quit Claude completely and open it again.")
    if official and official.exists():
        print("In Resolve, set Preferences > System > General > External scripting using to Local.")


if __name__ == "__main__":
    main()
