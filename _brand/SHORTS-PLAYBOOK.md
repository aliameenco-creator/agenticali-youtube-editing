# AgenticAli shorts playbook

What works in AI-automation short-form right now, and how we post. The `agenticali-shorts` skill reads this before improving a batch. Update it when the numbers say something new.

Research base (2026-11-22): vidIQ outlier search over Instagram Reels, TikTok and YouTube Shorts in the AI automation / Claude / AI tools niche, last 30 days. Posts doing 5x to 900x their creator's median.

## Reference style: Nick Saraev (@nick_saraev): the look we want

Ali picked this on 2026-11-22. 707K followers, 25 to 48 s reels, 65K to 1M plays, often more comments than likes. Frame sheets: `_brand/reference/nick_saraev/`.

**Formula.** One free tool or feature per reel, usually something that plugs into Claude / Claude Code, with checkable proof (GitHub stars, a price going to $0, a token count). The hook shape is "[Something you already use] can now [big outcome]… for completely free." The caption starts with *Comment "WORD" to get [the thing]*. The reel ends on his face saying "comment WORD", and an auto-DM sends the link.

**Layouts, changing every 1.5 to 3 s.** There are three, all on one background:
1. **Split (about 50% of the time):** a UI card on top (about 85% wide, 40 to 45% of the height), a caption of 1 to 3 words in the gap, and his face below in a matching card (about 85% wide, 35 to 45% high, rounded corners).
2. **Card only (about 40%):** a single big UI card in the centre (about 85% wide) with the caption below it. The voice carries on, no face.
3. **Full face (about 10%):** a medium close-up for a pivot and for the final 3 to 4 s CTA. "comment **"API"**" is set in a coloured box.

**The signature "design canvas" look:**
- **Background:** a technical grid like a cutting mat, with degree marks and crosshairs. It's tinted per reel: cream/blue, green, or a dark blurred copy of the face.
- **Every card and the face card wear a selection frame:** a thin blue/white bounding box with square handles at the corners and edge midpoints, like an element selected in Figma. A macOS mouse cursor moves and clicks between elements.
- **The cards are the real thing:** a dark macOS browser window with the real URL bar (the GitHub repo, the tool's site), real app UI, timelines, pricing tables, rounded at 16 to 24 px with a soft shadow.
- **Highlights:** a thin yellow or blue rectangle snaps onto the exact text or button being talked about ($0, the logo, a model row). Lists highlight row by row in sync with the voice. Counters count up (3,000,000).

**Hook title (first 2 to 3 s):** two lines above the top card. Line 1 is plain white bold; line 2 is boxed in the accent colour ("Stop Paying For / **API Keys**", "Reverse Engineer / **Any Viral Video**"). Small logo or pixel icons sit at the sides. The card under it shows the proof (Claude $40 → $0, ChatGPT $100 → $0).

**Captions:**
- 1 to 3 words, bold geometric sans, white, with **no box**. They sit in the gap between the top card and the face, or under the card when there's no face.
- One key word gets the accent colour, or turns into an italic handwritten script for brand names ("use *APInex*", "*DeepSeek V4*"). Upcoming words show dimmed.
- Hard swaps between chunks that land exactly on the words, with no fade and no flicker.

**Sound:** a low tech/lo-fi bed about 20 dB under the voice. Clicks on the cursor and buttons, pops on cards and highlights, soft whooshes on layout changes, a bass hit on a brand reveal.

**Cover:** his face in the middle, two tool logos at the sides, and a two-line title at the bottom with the second line in a red box.

**What our engine has vs needs** (for the rebuild):
- **Have:** split layout, face tracking, real screenshots with focus boxes, logos, counters, lists, karaoke captions, SFX and a ducked music bed.
- **Need:**
  - a canvas grid background with a per-reel tint;
  - a face *card* (rounded, inset, with a selection frame) instead of a full-width bottom half;
  - a `browser` card scene (macOS window, URL bar, real screenshot or scrolling page) with a selection frame, cursor and snap highlight boxes;
  - the hook title with a boxed second line;
  - a box-less caption mode in the gap, with script/colour accents;
  - a full-face CTA with "comment WORD";
  - cursor and click SFX;
  - a cover generator.

## What the breakout shorts have in common

- **Length 20 to 85 s, most 40 to 60 s.**
- **Split screen is the default look:** graphic or screen recording on top, creator talking below. Second most common: faceless motion graphics on a paper/grid background, which is our cream look.
- **Fast pacing:** a visual change every 2 to 4 s, dynamic captions, voice + light music + soft SFX.
- **They're timely.** "Claude just dropped X" / "X changed completely" posts land within days of the release.
- **The hook is a claim on screen in the first 3 s, said out loud at the same time.**

## Content pillars (pick one per short)

| Pillar | Hook pattern (from outliers) | Example |
|---|---|---|
| **New feature, explained** | "Claude just dropped X, and most people have no idea how to use it" | 190K views, Nocode Joshua |
| **List of tools/skills** | "Don't use Claude before adding these 5 connectors" · "5 Claude skills you actually need" | 181K / 185K views |
| **Save money / usage** | "Every PDF you upload to Claude is costing you" · "I cut my Claude usage with this free tool" | 233K views |
| **Build / result proof** | "Claude can make your videos" · "From an empty folder to a finished reel in 3 prompts" | 1.1M views |
| **Myth / contrast** | "Automation is not AI automation" · "Stop doing X, do Y" | our test short |

News shorts lose value fast. Keep 1 or 2 slots a week for "just dropped" topics recorded on the day, outside the weekly batch.

## Hook rules

1. The first words are the claim, with no intro ("So today…", "Okay so…" get cut or covered).
2. On screen in the first 2 s: the claim in 3 to 7 words, the tool's real logo, or a number.
3. Name the tool in the hook (Claude, ChatGPT, n8n…): it's what people search for.
4. Promise one concrete thing: a number, a list length, a before/after.

## Captions (engine defaults, `_brand/tokens.json`)

- Phrase chunks of up to 3 words (2 during the first 3 s hook). They break at pauses and punctuation, keep small words with the next word, and keep a number with its unit.
- Chunks that run on hand over smoothly: the box resizes while the words cross-fade, with no blink between chunks. The box only fades out at a real pause.
- Upcoming words are dimmed, spoken words are full white, and **only key words turn copper** (numbers, tool names, the short's `captions.emphasis` list). Copper on every word tires the eye.
- Big (78 px, 800 weight) on a dark box, inside the safe zones.

## Using the face (face shorts)

- `face`: the hook, opinions and the CTA, when the camera shot fills the frame.
- `split`: explaining; the face stays big.
- `pip`: dense visuals (lists, flows, code, screenshots, clips). The graphic gets the space and the face stays in a small rounded square bottom-left with the captions beside it.
- `motion`: only for a few seconds of a very dense visual.
- Never more than about 6 s of plain face, or 2 `pip` beats in a row without changing layout.

## From the web

When a short names a real product, feature, page, post or number, show the real thing:
- An official page: capture it at phone width (400 px viewport, 3x) so the text is big, crop to the key paragraph, add `focus` on the sentence that matters, and label the source ("Claude Help Center").
- Check every claim against the source. Flag anything the script gets wrong before rendering.
- Official demo clips: 8 s or less, always credited on screen, with Ali talking over them.

## Posting (one master file, four platforms)

The export (`shorts/<batch>/exports/NN <title>.mp4`, 1080x1920, captions burned in, -14 LUFS, no watermark) goes everywhere. Never upload a copy carrying another platform's watermark.

| Platform | How | Specific to it |
|---|---|---|
| **YouTube Shorts** | Upload natively | Searchable title ("How to cut your Claude usage with Python scripts"), link the related long video, CTA = "full tutorial on my channel". This is where shorts feed the long videos. |
| **Instagram Reels** | Upload natively, share to Facebook on | CTA "Comment GUIDE and I'll send it": an auto-DM (ManyChat) sends the matching free resource on aliamin.co/resources, which captures the email. Use Trial Reels to test 2 hooks on non-followers. |
| **TikTok** | Upload natively | Caption written for search (the tool name + what it does), 3 to 5 hashtags. Same file. |
| **Facebook Reels** | Automatic from Instagram (Accounts Center cross-post) | Nothing extra. |

Cadence: a 2 to 3 hour recording day gives 10 to 15 shorts. That's 1 or 2 a day per platform for a week. Post the strongest hook first in the week.

## Measuring

Each week, for shorts at least 7 days old: views, % viewed / average view duration, 3 s hold, shares and saves per platform (vidIQ channel analytics for YouTube). Write the winners and losers here, with the pillar and hook they used, and do more of what wins.
