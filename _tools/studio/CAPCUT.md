# Editable CapCut project (optional)

The Studio is the main editor. To finish a video in CapCut instead, sync it first (start screen or `edit.py`), then:

```powershell
python _tools/studio/capcut.py export "videos/<folder>/build/edit/recording.mp4"
```

It detects sustained silence (80 ms kept around speech, cut boundaries on frames) and builds a native CapCut timeline with the synced media in `videos/<folder>/build/capcut/<project>/`.

Copy the **whole project folder**, keeping its name, into:

```text
%LOCALAPPDATA%\CapCut\User Data\Projects\com.lveditor.draft
```

Close and reopen CapCut, then open the project from its home screen. Do not use the Media Import button to import a JSON file. Each kept range is a separate video clip with its main audio embedded. There are no timeline gaps, and the cut edges can be extended to recover discarded footage. The output is an editable project rather than a flattened final export.

Alternatively, close CapCut and double-click the adjacent `... - Install in CapCut.cmd`. This copies the package and registers it in the home-screen index. It also works after you have already pasted the exact generated folder. It refuses to replace other projects, backs up the index before adding its entry, and refuses to run while CapCut is open. It does not launch CapCut or export a final video.

The native format is based on the readable CapCut 9.3.0 / schema 183 project files installed on this machine. Structural tests cover segment timings, media references, metadata, duplicate timeline files, and installer behavior. Opening the generated project in CapCut is still the final compatibility check. New CapCut versions can require changes to the format; this is not an official import API. The [pyCapCut project](https://github.com/GuanYixuan/pyCapCut/blob/main/english_readme.md) documents a similar draft-generation approach.

The folder's media paths target this computer's exact CapCut project location. Keep the generated folder name. Generate again with `--target-root` if your draft location differs; this package is not automatically portable to another computer.

Tune automatic cuts with `--min-pause 0.7 --silence-db -40`: a longer minimum pause keeps more breathing room; a more negative threshold keeps quieter speech. This detects quiet sections, not spoken mistakes or repeated takes.

Project files include `draft_content.json`, `draft_meta_info.json`, `Timelines/`, `Resources/synced.mp4`, and `autocut_manifest.json` with the exact kept source ranges and sync information. No cuts are re-encoded to create the project; CapCut performs the final export when you finish editing.
