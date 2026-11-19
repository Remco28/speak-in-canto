# Canto Reader design decisions

The design values themselves live in one place: the `:root` variables at the top
of `static/css/app.css`. This file records the choices behind them that are
taste rather than rule, so nobody has to ask again. Frank handed these choices
to the agent on 2026-11-18; each line says who decided.

## Who it is for

One reader who speaks and understands Cantonese but reads few characters. The
Jyutping is what he actually reads, so it is never small or faint, and the
characters are large enough to learn from. (Review round 1, 2026-11-18.)

## Layout

- Reading first. When there is no passage, the page is a large text box with a
  Read button. After Read, the text box folds away and the passage fills the
  left column. A side panel on the right shows the selected word and the
  English. One player bar along the bottom holds everything about listening.
  (Agent, from the round-1 design reader; Frank accepted 2026-11-18.)
- Smallest supported window: 960 x 640 (the desktop window can't be made
  smaller). The laptop app opens at 1100 x 800. Phones are not supported.
- One click on a word always selects it and shows it in the side panel. There
  is no separate dictionary mode. Playing from the word lives in the word
  panel's header. (Frank accepted 2026-11-18.)
- The side panel gives the word all its height until the English is shown;
  then the word gets three fifths and the English two.
- "English inline" (top bar, key I) puts each sentence on its own line with
  its English directly beneath, in the interface font one size above the
  Jyutping and in its colour, so the Chinese stays the main text. The side
  panel is then the word alone, full height, and the English loads on Read.
  The choice is remembered. (Asked for by the design reader three rounds
  running; Frank approved 2026-11-18.)
- The voice menu lists pinned voices, then clear voices (they follow each
  character), then natural voices. The default voice is Natural · Achernar,
  the one Frank used before the overhaul.

## Words used in the interface

| Thing | Word | Not |
|---|---|---|
| The pasted text | passage | text, input, document |
| Reading it aloud | Read (button), play / pause | synthesize, speak |
| The romanisation | Jyutping | romanization, pinyin, ruby |
| The English | English | translation (except in "Translating…") |
| A tapped unit | word | term, phrase, token |
| Natural-sounding voices (Chirp 3 HD) | Natural voices | High Quality, HD, Chirp |
| Voices that follow each character (Standard) | Clear voices | Standard, Synced |
| The voice button | "Clear · A", "Natural · Achernar" | the bare voice name |
| Playing from the selected word | "Play from this word" (clear), "Play this sentence" (natural) | "Play from here" |

## Look and feel

- Motion: instant. Highlights jump; panels appear without animation. A reading
  aid should never lag behind the voice. (Agent, 2026-11-18.)
- Light and dark themes follow the system setting.
- Interface font: Inter, bundled. Chinese: the system's Noto Sans CJK HK (the
  page sets `lang="zh-HK"` on Chinese text so Linux picks the Hong Kong forms,
  not the Japanese ones).
- One accent colour, the teal the app already used.
- Icons: Lucide outline icons at 1.75 stroke, inline SVG, 16 and 20 px.

## The reading view

- Each character is a cell with its own syllable directly above it, so a
  syllable never sits over the wrong character. (Round 2 review: centring a
  word's Jyutping as one block put syllables over the wrong characters.)
- Cells are as wide as their character or syllable, whichever is wider; the
  tone digit is set smaller so long syllables spread a word less. Words are
  separated by a fixed gap of about a quarter of a character on each side.
  Long syllables still open a word up a little; equal-width cells (round 3)
  made every short word as wide as its longest syllable, which was worse.
- Simplified passages are drawn in the simplified-Chinese font, traditional
  ones in the Hong Kong font, in the passage and in the word panel.
- Closing punctuation stays with the word before it and opening punctuation
  with the word after it, so no line starts with 。 or ends with 「.
- Hiding Jyutping collapses its row: the passage becomes normal type.
- The reading column is about 26 characters wide at every text size.
- Follow-along keeps the spoken line in view until the reader scrolls away;
  then it stays put and shows "Back to the spoken line". Any play or
  navigation resumes following.
- Hong Kong fonts centre full-width punctuation (，。) in the character box;
  the gap that leaves is correct, not a spacing bug.

## Highlights (one at a time)

- The character being spoken (clear voices): accent-soft fill with an accent
  underline, and its syllable in bold accent.
- The sentence being spoken: with natural voices (the only highlight) a tint
  plus a 2 px accent underline, which passes 3:1; with clear voices a faint
  hint only.
- The selected word: an accent outline, distinct from the spoken character.
