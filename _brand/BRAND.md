# AgenticAli brand system

How every AgenticAli video and short looks and moves. The same values live as data in [`tokens.json`](tokens.json): the shorts engine reads that file, so **to re-brand the tool, edit `tokens.json`** (colours, fonts, handle, avatar) and every short renders in the new brand. This page explains what each value is for.

The visual sheet is [`color scheme and typo.svg`](color%20scheme%20and%20typo.svg).

---

## 1. Colour

| Token | Hex | Role |
|---|---|---|
| `cream` | `#F5F1E8` | Background of every light frame. Text on dark panels. |
| `ink` | `#1A1A1A` | Main text on cream. Caption pills. |
| `surface` | `#252525` | Contained dark panels: chat, code, terminal, "AI context". |
| `charcoal` | `#1F1F1F` | Background of the dark theme. |
| `copper` | `#E38C35` | **Primary accent.** Highlights, tags, progress, the selected thing, the key words in captions (numbers, tool names, the short's emphasis list), wipe edges. |
| `lavender` | `#6E77CB` | **Secondary accent.** The italic meaning-word in a headline, AI replies, hover outlines. |
| `warmGrey` | `#8A8478` | Labels, secondary text, numbering. |
| `sand` | `#E6DECF` | Grid lines, borders, dividers on cream. |
| `good` / `bad` | `#3E9B6B` / `#D0543C` | Only for ✓ / ✕ in comparisons. Never as a fill colour for a whole card. |

**Proportions.** Roughly 70% cream (or charcoal), 20% ink, 10% accent. Copper and lavender each appear once or twice per frame, never as large flat areas.

**Themes.** `light` (cream frame) is the default. `dark` (charcoal frame, cream text) is for shorts that need to stand out in a dark feed. Both share the accents. Pick per batch.

**Never:** gradients, glows, glassmorphism, blobs, neon, stock imagery, drop shadows heavier than a 1-2 px line.

## 2. Type

| Family | File | Use |
|---|---|---|
| **Georgia** (serif) | `Serif.ttf`, `Serif-Italic.ttf` | Headlines. The one word that carries the meaning goes *italic lavender*: "your AI website is *leaking* keys". |
| **Plus Jakarta Sans** | `PJS.ttf` (variable 200-800) | UI, names, bold titles, numbers, captions (800 weight). |
| **Space Mono** | `Mono.ttf`, `Mono-Bold.ttf` | Small UPPERCASE letter-spaced labels (`// SECURITY`, `STEP 02`), code, values. |

Fonts are in `_tools/motion-engine/fonts/`.

**Signature headline:** a short serif sentence, 4-8 words, with one italic lavender word. In a spec you write it as `"Your AI website is *leaking* keys"`. `[[word]]` gives a copper highlight instead.

## 3. Motion

- **Always moving.** A slow camera drift (about 1% scale, a few px), a drifting grid, blinking carets. No frame is ever fully static, including the last one.
- **Synced to the word.** A visual lands within 0.15 s of the word it shows. Headline words rise on the moment they are spoken.
- **Words hold.** A word that lands on screen stays readable for at least **1.2 s** after it is spoken. It never exits just because the next line started.
- **Show, don't tell.** A number counts up, a list builds, a logo pops in when its name is said, a prompt types itself.
- **Entrances** 0.35-0.5 s ease-out (masked rise). **Exits** 0.25-0.35 s.
- **Little text.** One short headline or one label per beat. The captions carry the full sentence.
- **Logos** are always the real logo from `_logos/`, never redrawn.
- **Sound.** Soft, sparse, synthesized SFX (whoosh on a scene change, a light pop per item, a tick for counters). Music is light and sits about 10 dB under the voice, ducked when the voice speaks.

## 4. Shorts (9:16)

Canvas is **1080 × 1920 at 30 fps**.

**Safe zones.** The Shorts / Reels / TikTok interface covers the edges. Nothing important goes into:

| Edge | Keep clear | Covered by |
|---|---|---|
| Top | 230 px | Search, camera, "Shorts" label |
| Bottom | 440 px | Title, channel name, music, progress bar |
| Right | 150 px | Like / comment / share buttons |
| Left | 70 px | Margin |

**Layouts** (chosen per beat):

| Layout | What you see | When |
|---|---|---|
| `motion` | Full-screen motion graphic, voice continues | Voice-only shorts; numbers, lists, logos, diagrams |
| `split` | Motion graphic on top, your face below (from y = 1040) | Explaining something while staying on camera |
| `face` | Your face full screen, an optional small headline card on top | The hook, opinions, the call to action |

Changing layout animates the face window in 0.5 s, so cuts never jump.

**Captions.** On by default. Up to 3 words at a time in Plus Jakarta Sans 800, cream text on an ink pill, with the word being spoken in copper. They sit just above the bottom safe zone (or on the seam in `split`).

## 5. Sound mix

| Layer | Level |
|---|---|
| Voice | on top, normalised |
| Music | ≈ 10 dB under the voice, side-chain ducked |
| SFX | ≈ 7 dB under the voice |
| Master | −14 LUFS integrated, −1.5 dBTP |

## 6. Re-branding checklist (for anyone using this tool)

1. In `tokens.json`, set `name`, `handle` and `avatar` (a square image path).
2. Replace the hex values under `colors`. Keep the roles: one background, one text colour, one primary and one secondary accent.
3. To change fonts, drop `.ttf` files into `_tools/motion-engine/fonts/` and point `fonts.*.files` at them.
4. Render one short (`Make shorts.bat` → open a short → *Render*) and check it against sections 1-4.
