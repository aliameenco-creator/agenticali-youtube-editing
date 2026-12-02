# How Ali edits (learned rules for phase 1 cuts)

Read this before the first `cut_ranges` on any video. Update it after every video Ali re-edits.

## Loop

1. Cut from the transcript (rules below), then run `python _tools/studio/learn_from_edits.py snapshot "videos/<folder>"` so Claude's version is saved.
2. Ali reviews and re-edits in the Studio. When he says he did, run `... learn_from_edits.py diff "videos/<folder>"`, read `build/edit/review-diff.md`, and turn each pattern into a rule here (with the video it came from).
3. Never `restore_ranges` on something Ali cut, and never re-cut something he kept. His state wins; only edit the part he has not reviewed yet (he says "done up to 4:42").

## Rules (video: 2026-11-08 AI SEO)

Cut:
- Repeated takes: keep the LAST take that reads cleanly, remove the earlier attempts whole (also the stray words of the first attempt: "the", "so", "okay").
- Stutters and doubled words: "is is", "questions questions", "little little", "major major", "the the".
- False starts: "so this is so", "so right okay so right now", "you're answering the queries ... you're answering very little question".
- Aborted takes that Ali later redoes better: remove the whole aborted block (2944-2955s "what you can do now ... okay"), including the trailing "okay".
- Talk to the editor / self-talk about the edit: "we can remove don't", "yeah so this is fine", "let's redo this", "okay this is done", "I'll test it live you can see if it worked" (promise cut by Ali).
- Orphan words left alone after cuts ("okay", "team", "your", "AISU", a lone "You" before a sentence).
- Discourse openers at the start of a kept clip: "Okay, so", "So", "And similarly,", "Basically,", "Look", "It", "these". Ali trimmed these from clip starts all through the first 4:42.
- Whisper junk / mishearings that make no sentence ("anyone have the area").

- Empty spaces (Ali's #1 complaint): every clip with no words in it, and silence around words. Ali keeps ~0.04 s before a clip's first word and ~0.18 s after its last, and almost no wordless clips. Run `python _tools/studio/tighten.py "videos/<folder>" --from <src>` after the transcript cuts and apply its `silence-cuts.json` with `cut_ranges`. Never deliver phase 1 without this pass.
- LOW-SIGNAL audio counts as empty space too (Ali, 2026-11-08, screenshots of flat slivers at clip ends and between clips): audio that draws only a thin flat line in the waveform (breath, room tone, a far click) is cut like silence, also when it is attached to a clip's edge or sits alone as a tiny clip. `tighten.py` does this by default (200 ms peak-hold, 20 dB below his loud words); `--no-low` turns it off. Check `--from` so Ali's reviewed part is never touched.

Keep:
- Animation markers Ali says for me: "so here we will have the cards animation", "this will be the animated section". Do NOT cut them; they tell phase 2 where graphics go.
- Lists said on purpose ("AEO is equal to GEO is equal to AI SEO"), the quoted Google example, prompts he reads aloud.
- Both items of a legitimate contrast ("if it's recommending your website / if it's not recommending your website").
- When two takes exist and both are complete sentences, ask which Ali prefers once; his pick on 2026-11-08: "how to do AI SEO for your clients" over "...on your own website".

Method that works:
- Work on word timings (`recording.words.json`), cut from the first word of the bad take to just before the first word of the good take (end = next word start - 0.03).
- After cutting, `read_transcript` and read the surviving text once; fix leftovers (dangling "so", orphan words) in a second pass.
- Only ONE Studio tab may be open. On 2026-11-08 a second, stale tab took Claude's batch and saved over Ali's review (209 s of his cuts came back). After every batch, compare the kept ranges with `phase1-snapshot.json`: Ali's reviewed part must be unchanged.
- A cut call fails when the Studio tab is in the background or closed. Check `studio_status` `page_seen_seconds_ago` (< 5) and ask Ali to keep the tab in the foreground.

## Open questions

- Ali's screenshot of the timeline marks clips 52, 53, 55 red (cut) and 49, 50, 51, 54 green (keep) but the clips could not be identified from the data. Next time he marks clips, ask for the clip start times or a marker (M) so the rule can be written.
