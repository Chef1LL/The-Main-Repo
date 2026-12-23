# Claude as a video editor for DaVinci Resolve

Tell Claude what you want in plain words, such as "cut the pauses out of this, add bold captions and some calm
music", and it builds the edit and puts it on a Resolve timeline.

Everything here runs on your computer and costs nothing. Your Claude plan is the only thing you pay for.

## Set up (Windows)

1. Install [Claude Desktop](https://claude.ai/download) or Claude Code, and open it once.
2. Open PowerShell in this folder and run:

   ```powershell
   powershell -ExecutionPolicy Bypass -File .\setup.ps1
   ```

3. Quit Claude completely and open it again.
4. Resolve Studio only: set **Preferences > System > General > External scripting using** to **Local**.

**Free Resolve 21.0 or older:** add `--bridge` to the command in step 2 so Claude can work inside Resolve. Then, each
time you start Resolve, open a project and choose **Workspace > Scripts > resolve_bridge**. Stay on 21.0: from 21.1
Blackmagic blocks this on the free version.

On a Mac: `brew install uv ffmpeg node`, then `uv sync --no-dev && uv run --no-sync resolve-editor-setup`.

## What your version of Resolve allows

| | Cuts, captions, music, finished video | How it reaches Resolve |
|---|---|---|
| **Studio 21.1 or newer** | Yes | Claude controls Resolve directly through Blackmagic's own connection |
| **Studio, older** | Yes | Claude controls Resolve directly through the community connection |
| **Free, 21.0 or older** | Yes | Claude works inside Resolve through a bridge you start from the Scripts menu |
| **Free, 21.1 or newer** | Yes | You choose File > Import > Timeline. Blackmagic closed outside control of the free version |

## Things to ask for

- "Look through the clips in D:\Footage\Trip and make a two minute highlight."
- "Remove the long pauses and the ums from interview.mp4."
- "Turn the best 40 seconds into a vertical short with highlighted captions."
- "Add calm piano under this and keep my voice clear."

Edits, transcripts and music go in `Videos\AI Editor`. Your footage is never changed. To use your own music, put it in
the `music` folder there.

## What gets installed

| Part | For | Licence |
|---|---|---|
| This toolkit | Cuts, captions, music, timelines | Yours |
| [ffmpeg](https://ffmpeg.org) | Reading and writing video | GPL |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper) | Transcribing on your computer | MIT |
| [davinci-resolve-mcp](https://github.com/samuelgursky/davinci-resolve-mcp) 11.6.0 | Extra control of Resolve | MIT |
| [Openverse](https://openverse.org) | Finding free music (online search, no account) | Per track, recorded for you |

## Limits

- The first transcription downloads a speech model (about 0.5 GB, or 1.6 GB with an NVIDIA card).
- Styled captions sit on the timeline as a picture layer. To edit the wording in Resolve, use the `.srt` beside it.
  The layer takes roughly 250 MB of disk for each minute of 1080p video.
- Some free music needs a credit line. Claude gives it to you, and it is saved as `credits.txt`.
- Claude picks music from its description. It can't hear it, so listen before you publish.

## Working on it

`uv run pytest` makes its own test footage with ffmpeg and needs nothing else.
