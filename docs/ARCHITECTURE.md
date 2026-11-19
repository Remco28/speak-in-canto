# Architecture: Canto Reader

## 1. What it is

A personal Cantonese reader for someone who speaks the language but reads few
characters. Paste a passage; the app shows Jyutping over every character, reads
it aloud while highlighting along, explains any word you click, and gives the
English sentence by sentence. It runs as a desktop app (pywebview) on a laptop
and as a LAN web app on a home server. No accounts, no database.

## 2. Stack, and why each piece

| Job | Tool | Why (checked 2026-11-18) |
|---|---|---|
| Web server | Flask + waitress | Single user, pure Python, already in use |
| Desktop window | pywebview (GTK/WebKit2GTK) | Same page as the browser, no second UI |
| Interface | Plain ES modules, no build step | Small enough; keeps install to `pip` only |
| Jyutping | ToJyutping 3.2 | 20/20 on polyphone tests in context (pycantonese per character scored 9/20) |
| Word splitting | jieba 0.42 (HMM off) + a merged Cantonese word list | Best boundaries tested, and correctable with `data/overrides.tsv` |
| Simplified input | OpenCC 1.4 `s2hk` | Phrase-aware and keeps one character per character |
| Dictionary | words.hk + CC-Canto + CC-CEDICT (+ its Jyutping readings) | words.hk covers 33/35 common Cantonese words; the three together 34/35 |
| Speech | Google Cloud Text-to-Speech, yue-HK | No other provider offers a better Cantonese voice with timings |
| English | Anthropic API, `claude-sonnet-5-5` at low effort | Natural, idiomatic; structured JSON keeps sentences aligned |

## 3. One passage, end to end

1. **Analyse** (`POST /api/passage`, `services/text_analysis.py`). The text is
   tokenised: each Chinese character is a token; a Latin word, number or emoji
   is one token; punctuation, spaces and line breaks are their own. Simplified
   characters get a Hong Kong traditional form for analysis only (the reader
   always sees what was pasted). ToJyutping reads the whole converted passage
   at once, so every character gets its reading in context. jieba splits each
   run of Chinese characters into words. Sentences end at 。！？!?…； or a line
   break. Results are cached by text.
2. **Speak** (`POST /api/speech`, `services/speech.py`).
   - *Clear voices* (Standard): one request per sentence, with an SSML
     `<mark>` before each character or Latin word, so every character gets a
     time.
   - *Natural voices* (Chirp 3 HD, which ignores marks): one request per
     sentence, sent in parallel. Each sentence's start and end are exact,
     and the passage highlights sentence by sentence.
   - Offsets come from the measured length of each MP3 piece (mutagen), so
     timing never drifts. Every piece is cached on disk; an edit only
     re-synthesises the sentences that changed.
3. **Look up** (`POST /api/word`, `services/lexicon.py`, `services/word_lookup.py`).
   The clicked word comes from the analysis, with its Jyutping in context.
   Entries from all dictionaries are grouped by reading; the reading that
   matches the context leads. The response also lists the other dictionary
   words that contain the clicked character, so the reader can switch.
4. **Meaning here** (`POST /api/word/meaning`): Claude glosses the word in its
   sentence in at most a dozen words. Cached in memory.
5. **Say the word** (`POST /api/word/speak`): clear voices are given the
   context Jyutping (`<phoneme alphabet="jyutping">`), so 會 is said wui2 or
   wui5 as the sentence needs. With a natural voice, a character with several
   readings is spoken by a clear voice of the same gender instead.
6. **English** (`POST /api/english`): the sentences go to Claude numbered, and
   come back as JSON keyed by number, so English line *n* belongs to sentence
   *n*. Cached per passage.

## 4. The interface (`templates/app.html`, `static/js/`)

| Module | Job |
|---|---|
| `app.js` | States (composing / reading), Read, notices, keyboard shortcuts |
| `passage.js` | Draws words as Jyutping-over-characters, the spoken highlight, follow-along scrolling, selection |
| `player.js` | One audio element, the timing index, play/pause, sentence back/next/replay, speed, seek, download |
| `word-panel.js` | The selected word: readings, senses, examples, meaning here, audio, other words |
| `english.js` | English by sentence, highlighted as it is spoken; click to play that sentence |
| `voices.js` | Voice menu grouped Natural / Clear, samples, pins |
| `util.js` | Storage, requests, icons, element helper |

Design values live at the top of `static/css/app.css`; the decisions behind
them are in `docs/DESIGN.md`.

## 5. Storage

- No database. The browser keeps the draft passage, voice, pins, speed, text
  size and the Jyutping on/off choice in `localStorage`.
- `static/temp_audio/`: finished passage, word and sample audio, cleaned by TTL
  and size caps.
- `instance/cache/`: synthesised sentences (`speech/`), the parsed dictionary
  (`lexicon/`) and jieba's index (`segmenter/`). All rebuildable.
- `data/dictionaries/`: downloaded dictionary files (`docs/DICTIONARY_SETUP.md`).

## 6. Not done, on purpose

- Saved-word lists and study features: out of scope (Frank, 2026-11-18).
- Phones: not supported; the smallest window is 960 × 640.
- Character-level highlighting for natural voices: possible with a local
  forced aligner (Qwen3-ForcedAligner-0.6B ran at about 0.15× real time on
  this machine's CPU) but it needs 4–6 GB of RAM and 3.6 GB of disk. The
  speech service accepts an aligner (`SpeechService(aligner=...)`) if that
  trade becomes worth it.
