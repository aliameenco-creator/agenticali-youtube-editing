"""Learn from Ali's review of a phase 1 edit.

  python _tools/studio/learn_from_edits.py snapshot "videos/<folder>"   # run right after Claude's cuts, before Ali reviews
  python _tools/studio/learn_from_edits.py diff     "videos/<folder>"   # run after Ali reviewed (he says "I re-edited it")

snapshot: saves the kept source ranges to build/edit/phase1-snapshot.json (what Claude delivered).
diff:     compares that snapshot with the Studio's current edit (recording.studio.json) at word level and writes
          build/edit/review-diff.md  (words Ali removed that Claude kept, words Ali put back that Claude cut)
          _tools/studio/learned/<folder>.json  (same data, machine readable)
Then read review-diff.md, find the pattern behind each group and update _tools/studio/editing-rules.md.
"""
import json, sys, collections
from pathlib import Path

HERE = Path(__file__).resolve().parent


def kept_ranges(studio_json):
    segs = json.loads(Path(studio_json).read_text(encoding="utf8"))["edit"]["segments"]
    out = []
    for s in segs:
        if s["kept"]:
            if out and abs(out[-1][1] - s["start"]) < 1e-6:
                out[-1][1] = s["end"]
            else:
                out.append([s["start"], s["end"]])
    return out


def word_kept(words, ranges):
    return [any(a <= (w["s"] + w["e"]) / 2 <= b for a, b in ranges) for w in words]


def runs(flags_a, flags_b, want_a, want_b):
    """index runs where flags_a==want_a and flags_b==want_b"""
    out, cur = [], []
    for i, (a, b) in enumerate(zip(flags_a, flags_b)):
        if a == want_a and b == want_b:
            cur.append(i)
        elif cur:
            out.append(cur); cur = []
    if cur:
        out.append(cur)
    return out


def main():
    mode, folder = sys.argv[1], Path(sys.argv[2])
    studio = folder / "build/edit/recording.studio.json"
    snap = folder / "build/edit/phase1-snapshot.json"
    if mode == "snapshot":
        snap.write_text(json.dumps({"kept": kept_ranges(studio)}), encoding="utf8")
        print("snapshot saved", snap)
        return
    words = json.loads((folder / "transcript/recording.words.json").read_text(encoding="utf8"))
    before = word_kept(words, json.loads(snap.read_text(encoding="utf8"))["kept"])
    now = word_kept(words, kept_ranges(studio))
    removed = runs(before, now, True, False)    # Claude kept, Ali cut
    restored = runs(before, now, False, True)   # Claude cut, Ali put back
    kept_idx = [i for i, k in enumerate(before) if k]

    def ctx(run, n=5):
        pos = [kept_idx.index(i) for i in run if i in kept_idx]
        lo, hi = (min(pos), max(pos)) if pos else (0, 0)
        pre = " ".join(words[i]["w"] for i in kept_idx[max(0, lo - n):lo])
        post = " ".join(words[i]["w"] for i in kept_idx[hi + 1:hi + 1 + n])
        return pre, post

    def fmt(group, title):
        lines = [f"## {title} ({len(group)} groups)", ""]
        for r in group:
            pre, post = ctx(r)
            text = " ".join(words[i]["w"] for i in r)
            lines.append(f"- {words[r[0]]['s']:.1f}s  ...{pre} **[{text}]** {post}...")
        return lines + [""]

    first = collections.Counter(words[r[0]]["w"].lower().strip(".,") for r in removed)
    md = [f"# Review diff: {folder.name}", "",
          "Claude's phase 1 vs Ali's final edit. Only compare the part Ali actually reviewed.", "",
          f"Removed by Ali: {sum(len(r) for r in removed)} words in {len(removed)} groups.  "
          f"Put back by Ali: {sum(len(r) for r in restored)} words in {len(restored)} groups.", "",
          "First word of each removed group: " + ", ".join(f"{w} x{c}" for w, c in first.most_common(15)), ""]
    md += fmt(removed, "Ali removed (Claude should have cut these)")
    md += fmt(restored, "Ali put back (Claude cut too much)")
    (folder / "build/edit/review-diff.md").write_text("\n".join(md), encoding="utf8")
    (HERE / "learned").mkdir(exist_ok=True)
    (HERE / "learned" / f"{folder.name}.json").write_text(json.dumps(
        {"removed": [[words[i]["w"] for i in r] + [round(words[r[0]]["s"], 2)] for r in removed],
         "restored": [[words[i]["w"] for i in r] + [round(words[r[0]]["s"], 2)] for r in restored]}, indent=1), encoding="utf8")
    print("wrote", folder / "build/edit/review-diff.md")


main()
