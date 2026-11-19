"""The dictionary: CC-Canto, CC-CEDICT and Jyutping readings for CC-CEDICT.

Everything a reader sees comes out of here already cleaned: Jyutping on every
entry where a reading is known, no Mandarin pinyin in the glosses, and senses
ranked so the reading that fits the sentence comes first.
"""

from __future__ import annotations

import csv
import hashlib
import os
import pickle
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

# trad simp [pinyin] {jyutping}? /defs/ # comment?
_LINE_RE = re.compile(
    r"^(?P<trad>\S+)\s+(?P<simp>\S+)\s+\[(?P<pinyin>[^\]]*)\]"
    r"(?:\s+\{(?P<jyutping>[^}]*)\})?"
    r"\s*(?:/(?P<defs>.*)/)?\s*(?:#\s*(?P<comment>.*))?$"
)

# "要是[yao4 shi5]", "種|种[zhong3]", "蝦蟆|虾蟆[ha2 ma5]": a Chinese word with
# its Mandarin reading. Keep the traditional word, drop the rest.
_CJK = r"㐀-䶿一-鿿豈-﫿\U00020000-\U0002ceaf"
_CROSSREF_RE = re.compile(rf"([{_CJK}]+)(?:\|[{_CJK}]+)?\[[a-zA-Z0-9 :,·]+\]")
# CC-Canto's own measure-word style: "种zhǒng [种]"
_TONE_MARKED_REF_RE = re.compile(rf"([{_CJK}]+)[a-zA-Zāáǎàēéěèīíǐìōóǒòūúǔùǖǘǚǜü]+\s*\[[{_CJK}]+\]")
# "Taiwan pr. [le4 se4]", "also pr. [ni4]": a Mandarin pronunciation note.
_PR_NOTE_RE = re.compile(r"[,;]?\s*(?:(?:Taiwan|Tw|also|old|colloquial|Beijing)\s+)?pr\.\s*\[[^\]]*\]", re.I)
_BARE_PINYIN_RE = re.compile(r"\s*\[[a-zA-Z:]+[1-5](?:\s+[a-zA-Z:]+[1-5])*\]")
_MEASURE_PREFIX_RE = re.compile(r"(?:^|(?<=\s))(?:CL|M):\s*")
_JYUTPING_SYLLABLE_RE = re.compile(r"^[a-z]+[1-6]$")

_LOW_VALUE_PREFIXES = (
    "variant of",
    "old variant of",
    "archaic variant of",
    "japanese variant of",
    "used in ",
    "see ",
    "see also",
    "erhua variant",
    "surname ",
    "a surname",
    "(surname)",
    "(japanese surname)",
    "(old)",
    "(archaic)",
    "(literary)",
    "(tw)",
)


@dataclass(slots=True)
class Example:
    cantonese: str
    jyutping: str
    english: str


@dataclass(slots=True)
class Entry:
    headword: str  # traditional
    simplified: str
    jyutping: str  # space-separated syllables, "" when unknown
    senses: tuple[str, ...]
    source: str  # "words.hk" | "cc-canto" | "cc-cedict"
    cantonese_specific: bool  # written for a Cantonese dictionary, not adapted from CC-CEDICT
    proper_noun: bool
    part_of_speech: str = ""
    examples: tuple[Example | None, ...] = ()  # one per sense, when the source has one


@dataclass(slots=True)
class Lexicon:
    by_traditional: dict[str, list[Entry]] = field(default_factory=dict)
    simplified_to_traditional: dict[str, set[str]] = field(default_factory=dict)
    max_word_length: int = 1

    def entries(self, word: str) -> list[Entry]:
        return self.by_traditional.get(word, [])

    def has(self, word: str) -> bool:
        return word in self.by_traditional

    def traditional_forms(self, simplified: str) -> set[str]:
        return self.simplified_to_traditional.get(simplified, set())

    @property
    def size(self) -> int:
        return len(self.by_traditional)


class LexiconUnavailable(Exception):
    """The dictionary files are missing. The message says how to install them."""


def clean_sense(text: str) -> str:
    """Remove Mandarin pinyin and simplified duplicates from one gloss."""
    text = _TONE_MARKED_REF_RE.sub(r"\1", text)
    text = _CROSSREF_RE.sub(r"\1", text)
    text = _PR_NOTE_RE.sub("", text)
    text = _BARE_PINYIN_RE.sub("", text)
    text = _MEASURE_PREFIX_RE.sub("measure word: ", text)
    text = re.sub(r"\s+", " ", text).strip(" ;,/")
    return text


def fix_syllable(syllable: str) -> str:
    """Older data spells the j initial Yale-style (yat6 for jat6, yan4 for
    jan4). Jyutping has no y initial, so the fix is safe."""
    return "j" + syllable[1:] if syllable.startswith("y") else syllable


def normalize_jyutping(raw: str) -> str:
    syllables = [fix_syllable(s) for s in re.split(r"[\s,]+", (raw or "").strip().lower()) if s]
    if not syllables or not all(_JYUTPING_SYLLABLE_RE.match(s) for s in syllables):
        return ""
    return " ".join(syllables)


def _pinyin_key(pinyin: str) -> str:
    return re.sub(r"\s+", "", pinyin).lower()


def is_low_value_sense(sense: str) -> bool:
    lowered = sense.lower()
    return lowered.startswith(_LOW_VALUE_PREFIXES)


def _parse(path: Path):
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            match = _LINE_RE.match(line)
            if match:
                yield match


_POS = {
    "動詞": "verb", "名詞": "noun", "形容詞": "adjective", "副詞": "adverb", "量詞": "measure word",
    "詞綴": "affix", "助詞": "particle", "語氣詞": "sentence-final particle", "代詞": "pronoun",
    "介詞": "preposition", "連詞": "conjunction", "數詞": "number", "歎詞": "interjection",
    "擬聲詞": "sound word", "語素": "word part", "區別詞": "attributive", "短語": "phrase",
    "術語": "term", "俗語": "saying", "成語": "idiom", "方位詞": "locative", "介詞短語": "phrase",
}
_EXAMPLE_RE = re.compile(r"^yue:(?P<yue>.*?)\s*\((?P<jp>[^)]*)\)\s*$")


def parse_wordshk_entry(text: str) -> tuple[str, list[tuple[str, Example | None]]]:
    """Senses (English) with their first example, from one words.hk entry."""
    pos = ", ".join(_POS.get(p, "") for p in re.findall(r"\(pos:([^)]+)\)", text) if _POS.get(p))
    senses: list[tuple[str, Example | None]] = []
    for block in text.split("\n----\n"):
        head, _, rest = block.partition("<eg>")
        english = re.findall(r"^eng:(.*)$", head, re.M)
        if not english or not english[0].strip():
            continue
        example = None
        for eg in rest.split("<eg>") if rest else []:
            lines = [ln.strip() for ln in eg.strip().splitlines()]
            yue = next((ln for ln in lines if ln.startswith("yue:")), "")
            eng = next((ln[4:].strip() for ln in lines if ln.startswith("eng:")), "")
            match = _EXAMPLE_RE.match(yue)
            if match and eng:
                example = Example(
                    cantonese=match.group("yue").replace("#", "").strip(),
                    jyutping=match.group("jp").strip(),
                    english=eng,
                )
                break
        senses.append((english[0].replace("#", "").strip(), example))
    return pos, senses


def load_wordshk(path: Path) -> list[Entry]:
    entries: list[Entry] = []
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.reader(handle):
            # Reviewed and published entries only: the licence covers those.
            if len(row) != 6 or not row[0].isdigit() or row[4] != "OK" or row[5] != "已公開":
                continue
            pos, senses = parse_wordshk_entry(row[2])
            if not senses:
                continue
            for head in row[1].split(","):
                word, _, jyutping = head.partition(":")
                if not word or not re.search(f"[{_CJK}]", word):
                    continue
                entries.append(
                    Entry(
                        headword=word,
                        simplified=word,
                        jyutping=normalize_jyutping(jyutping),
                        senses=tuple(s for s, _ in senses),
                        source="words.hk",
                        cantonese_specific=True,
                        proper_noun=False,
                        part_of_speech=pos,
                        examples=tuple(e for _, e in senses),
                    )
                )
    return entries


def load_lexicon(
    cedict_path: Path,
    canto_path: Path,
    readings_path: Path | None = None,
    wordshk_path: Path | None = None,
) -> Lexicon:
    missing = [str(p) for p in (cedict_path, canto_path) if not p.exists()]
    if missing:
        raise LexiconUnavailable(
            "The dictionary is not installed. Run: .venv/bin/python scripts/setup_dictionaries.py"
        )

    # Jyutping for CC-CEDICT, keyed by traditional word and Mandarin reading so
    # one sense of 好 or 參 never gets another sense's pronunciation.
    readings: dict[tuple[str, str], str] = {}
    if readings_path is not None and readings_path.exists():
        for match in _parse(readings_path):
            jyutping = normalize_jyutping(match.group("jyutping") or "")
            # Single characters are left out: one Mandarin reading of a character
            # often covers senses with different Cantonese readings (行 háng is
            # hong4 "row" but the file says hang4), so a join would misfile
            # them. CC-Canto and words.hk give single characters properly.
            if jyutping and len(match.group("trad")) > 1:
                readings.setdefault((match.group("trad"), _pinyin_key(match.group("pinyin"))), jyutping)

    lexicon = Lexicon()

    def add(entry: Entry) -> None:
        lexicon.by_traditional.setdefault(entry.headword, []).append(entry)
        if entry.simplified != entry.headword:
            lexicon.simplified_to_traditional.setdefault(entry.simplified, set()).add(entry.headword)
        lexicon.max_word_length = max(lexicon.max_word_length, len(entry.headword))

    if wordshk_path is not None and wordshk_path.exists():
        for entry in load_wordshk(wordshk_path):
            add(entry)

    for match in _parse(canto_path):
        senses = tuple(s for s in (clean_sense(p) for p in (match.group("defs") or "").split("/")) if s)
        if not senses:
            continue
        comment = (match.group("comment") or "").lower()
        add(
            Entry(
                headword=match.group("trad"),
                simplified=match.group("simp"),
                jyutping=normalize_jyutping(match.group("jyutping") or ""),
                senses=senses,
                source="cc-canto",
                cantonese_specific="adapted from cc-cedict" not in comment,
                proper_noun=match.group("pinyin")[:1].isupper(),
            )
        )

    for match in _parse(cedict_path):
        senses = tuple(s for s in (clean_sense(p) for p in (match.group("defs") or "").split("/")) if s)
        if not senses:
            continue
        trad = match.group("trad")
        add(
            Entry(
                headword=trad,
                simplified=match.group("simp"),
                jyutping=readings.get((trad, _pinyin_key(match.group("pinyin"))), ""),
                senses=senses,
                source="cc-cedict",
                cantonese_specific=False,
                proper_noun=match.group("pinyin")[:1].isupper(),
            )
        )

    return lexicon


CACHE_FORMAT = 5  # bump when Entry or the parsing changes


def _cache_key(paths: tuple[Path | None, ...]) -> str:
    parts = [str(CACHE_FORMAT)]
    for path in paths:
        if path is not None and path.exists():
            stat = path.stat()
            parts.append(f"{path.name}:{stat.st_size}:{int(stat.st_mtime)}")
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]


def load_lexicon_cached(paths: tuple[Path | None, ...], cache_dir: Path | None) -> Lexicon:
    """load_lexicon, with a pickled copy that is rebuilt whenever a source file
    changes. Parsing the text files takes several seconds; the copy loads in one."""
    if cache_dir is None:
        return load_lexicon(*paths)
    cache_file = cache_dir / f"lexicon-{_cache_key(paths)}.pickle"
    if cache_file.exists():
        try:
            with cache_file.open("rb") as handle:
                return pickle.load(handle)
        except Exception:  # noqa: BLE001 - a bad cache is rebuilt below
            cache_file.unlink(missing_ok=True)
    lexicon = load_lexicon(*paths)
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        for old in cache_dir.glob("lexicon-*.pickle"):
            old.unlink(missing_ok=True)
        tmp = cache_file.with_suffix(".tmp")
        with tmp.open("wb") as handle:
            pickle.dump(lexicon, handle, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, cache_file)
    except OSError:
        pass
    return lexicon


class LexiconStore:
    """Loads the lexicon once, in the background, and hands it out."""

    def __init__(
        self,
        cedict_path: Path,
        canto_path: Path,
        readings_path: Path | None = None,
        wordshk_path: Path | None = None,
        cache_dir: Path | None = None,
    ) -> None:
        self._paths = (cedict_path, canto_path, readings_path, wordshk_path)
        self._cache_dir = cache_dir
        self._lock = threading.Lock()
        self._lexicon: Lexicon | None = None
        self._error: LexiconUnavailable | None = None

    def get(self) -> Lexicon:
        with self._lock:
            if self._lexicon is None and self._error is None:
                try:
                    self._lexicon = load_lexicon_cached(self._paths, self._cache_dir)
                except LexiconUnavailable as exc:
                    self._error = exc
            if self._error is not None:
                # Re-check on every call so installing the files needs no restart.
                if all(p.exists() for p in self._paths[:2]):
                    self._error = None
                    self._lexicon = load_lexicon_cached(self._paths, self._cache_dir)
                else:
                    raise self._error
            return self._lexicon

    def ready(self) -> Lexicon | None:
        """The dictionary, waiting for it to load if it is installed; None if
        it isn't. Analysis waits so its readings never depend on timing."""
        try:
            return self.get()
        except LexiconUnavailable:
            return None

    def peek(self) -> Lexicon | None:
        """The dictionary if it has finished loading, without waiting."""
        return self._lexicon

    def warm(self) -> None:
        threading.Thread(target=self._warm_quietly, name="lexicon-warm", daemon=True).start()

    def _warm_quietly(self) -> None:
        try:
            self.get()
        except LexiconUnavailable:
            pass

    def status(self, extra: tuple[Path, ...] = (), data_version: int = 0) -> dict:
        """Cheap: never waits for the dictionary to finish loading. `extra` are
        other data files the app uses (the word list for splitting). words.hk
        is optional (the setup script can skip it), so it isn't required here."""
        fix = "Run: .venv/bin/python scripts/setup_dictionaries.py"
        if not all(p is not None and p.exists() for p in self._paths[:2]):
            return {"available": False, "complete": False, "message": f"the dictionary is not installed. {fix}", "words": 0}
        required = (self._paths[2], *extra)
        missing = [p.name for p in required if p is not None and not p.exists()]
        version_file = self._paths[0].parent / "DATA_VERSION"
        try:
            installed = int(version_file.read_text().strip()) if version_file.exists() else 0
        except ValueError:
            installed = 0
        if not missing and data_version and installed < data_version:
            missing = ["an update to the word list"]
        loaded = self._lexicon
        return {
            "available": True,
            "complete": not missing,
            "message": f"some dictionary files are missing ({', '.join(missing)}). {fix}" if missing else "",
            "words": loaded.size if loaded else None,
        }
