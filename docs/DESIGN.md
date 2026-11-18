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
- Smallest supported window: 960 x 640. The laptop app opens at 1100 x 800.
  Below 960 wide, the side panel moves under the passage. Phones are not
  supported.
- One click on a word always selects it and shows it in the side panel. There
  is no separate dictionary mode. "Play from here" lives in the word panel.
  (Frank accepted 2026-11-18.)

## Words used in the interface

| Thing | Word | Not |
|---|---|---|
| The pasted text | passage | text, input, document |
| Reading it aloud | Read (button), play / pause | synthesize, speak |
| The romanisation | Jyutping | romanization, pinyin, ruby |
| The English | English | translation (except in "Translating…") |
| A tapped unit | word | term, phrase, token |
| Natural voices without character timing | Natural | High Quality, HD, Chirp |
| Voices with character timing | Follows each character | Standard, Synced |

## Look and feel

- Motion: instant. Highlights jump; panels appear without animation. A reading
  aid should never lag behind the voice. (Agent, 2026-11-18.)
- Light and dark themes follow the system setting.
- Interface font: Inter, bundled. Chinese: the system's Noto Sans CJK HK (the
  page sets `lang="zh-HK"` on Chinese text so Linux picks the Hong Kong forms,
  not the Japanese ones).
- One accent colour, the teal the app already used.
- Icons: Lucide outline icons at 1.75 stroke, inline SVG, 16 and 20 px.

## Highlights (one at a time)

- The character being spoken: accent-soft fill with an accent underline.
- The sentence being spoken: a faint tint behind the whole sentence.
- The selected word: an accent outline, distinct from the spoken character.
