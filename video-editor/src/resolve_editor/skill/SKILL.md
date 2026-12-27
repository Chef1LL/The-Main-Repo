---
name: edit-video
description: Edit video in DaVinci Resolve - cut footage, remove pauses, add captions, add background music, make shorts, colour, render. Use whenever the person asks for any video editing.
---

# Editing video with DaVinci Resolve

You have up to three sets of tools. Check which are connected before you plan.

| Server | What it is | Use it for |
|---|---|---|
| `resolve-editor` | Free local toolkit, always available | Watching footage, transcribing, planning cuts, captions, music, building timelines |
| `davinci-resolve` | Blackmagic's own server (Resolve Studio 21.1 or newer) | Anything inside the open project. Prefer this one |
| `davinci-resolve-community` | Community server (Studio, or free 21.0 and older through its bridge) | Guarded grading, markers, render queue, and jobs the official one can't do |

## Usual order

1. **Look.** `inspect_media`, then `view_frames`. Never cut footage you have not looked at.
2. **Listen.** `transcribe`. Read all of it before choosing what stays.
3. **Plan.** Choose segments by meaning first, then use `tighten` on the ones you keep. Say the plan in two or
   three sentences: what stays, what goes, the final length.
4. **Build.** `build_edit` with `video="draft"`.
5. **Check your own work.** Run `view_frames` on the draft, looking at cuts, caption placement and b-roll. Transcribe
   the draft if words may have been clipped. Fix problems before showing the person.
6. **Put it in Resolve**, then hand over: the draft, the timeline, and any `credit_to_publish`.

## Putting the edit in Resolve

`build_edit` writes a `.fcpxml` with the cuts, b-roll, caption text and music already on their tracks.

- **With a live server:** import it with `MediaPool.ImportTimelineFromFile(path, {"importSourceClips": True})`.
  Then read the timeline back and check that the clip count and length match and that nothing is offline.
- **Free Resolve 21.0 or older:** `davinci-resolve-community` works while its bridge is running. If it can't connect,
  ask the person to open a project and choose Workspace > Scripts > resolve_bridge, which is needed each time Resolve
  starts. Advise against updating to 21.1, which ends this on the free version.
- **Free Resolve 21.1 or newer:** no outside program can control it. Tell the person: File > Import > Timeline, choose
  the `.fcpxml`, and accept the defaults. Set the project frame rate to the edit's `fps` first, because Resolve
  locks it once media is in the project.

## Captions

- The timeline carries styled captions as a picture layer on the top video track. The wording there is fixed.
- For captions that can be edited in Resolve, use `captions.srt`: File > Import > Subtitle, then drag it to the
  timeline and turn the styled layer off.
- **Never add an `.srt` with `AppendToTimeline`. It crashes Resolve 21.** Importing it is a step for the person.
- Studio can also make its own with `Timeline.CreateSubtitlesFromAudio()`.
- `clean` suits talks and long videos. `bold` and `highlight` suit vertical shorts.

## Music

- Look in `list_music` first, then `search_music`. Prefer `cc0`, which needs no credit.
- You cannot hear music. Choose by tags, genre and length, offer two or three with their `listen` links when the
  choice matters, and say that you chose by description.
- Always pass on `credit_to_publish`. A free licence does not rule out an automatic copyright claim on YouTube, so
  mention that when the video will be published there.
- Never download music from YouTube, Spotify or anywhere else that has not licensed it.

## Rules

- Never delete, move or overwrite source footage. Never delete a project or timeline the person made.
- When changing a timeline that already has work in it, duplicate it and edit the copy.
- Save the project before a large change, and read back the result after it. Resolve can report success having
  done nothing.
- Do not spend money or upload footage to an online service unless the person asks for that in particular.
