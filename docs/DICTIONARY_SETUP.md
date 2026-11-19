# Dictionary setup

Word lookup, the word list used to split sentences into words, and the
Jyutping shown for dictionary entries all come from files in
`data/dictionaries/`. They are not in git. Download them with:

```bash
.venv/bin/python scripts/setup_dictionaries.py
```

The laptop installer runs this for you. On the home server, run it once after
cloning, and again whenever you want fresh data; then restart the app.

## What it downloads

| File | Source | What it gives the app |
|---|---|---|
| `cc-cedict.u8` | CC-CEDICT, mdbg.net (updated daily) | The broadest English glosses |
| `cc-canto.u8` | CC-Canto 2017-02-02, cantonese.org | Cantonese words and Jyutping |
| `cc-cedict-canto-readings.u8` | cantonese.org | Jyutping for about 80% of CC-CEDICT |
| `wordshk.csv` | words.hk (粵典), via its data request form | The best Cantonese–English entries, with examples |
| `wordshk-frequency.csv` | words.hk word counts (public domain) | How common each word is, for word splitting |

It then builds `segmenter-words.txt`: every headword from the three
dictionaries plus jieba's own list, weighted by the words.hk counts. The app
splits sentences into words with jieba and this list.

If a download fails, the script says which one and exits non-zero; run it
again later. CC-CEDICT and CC-Canto are required; the rest improve results.
`--skip-wordshk` leaves out words.hk.

## How the app uses them

- At start-up the dictionaries load in a background thread. The parsed result
  is cached in `instance/cache/lexicon/` and rebuilt automatically when any
  file changes, so later starts take about half a second.
- Lookup tries the word as written in Hong Kong traditional characters, then
  the standard spellings CC-CEDICT uses (麪 → 麵, 衞 → 衛).
- Senses are grouped by reading. The reading that matches the Jyutping shown in
  the passage comes first, words.hk senses lead, and surnames, variants and
  cross-references sink to the end.

## Fixing a wrong reading or word split

Add a line to `data/overrides.tsv` (a word, a tab, its Jyutping), then restart
the app. The override is used both for Jyutping and for word splitting. For
example, `枝參	zi1 sam1` makes a ginseng label read 參 as sam1.

Licences: `docs/DICTIONARY_DATA_LICENSES.md`.
