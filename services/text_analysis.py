"""Read a passage once and describe it for the whole app.

For every character the reader sees, this decides: what kind of thing it is
(Chinese character, Latin word, number, punctuation, emoji, space, line
break), its Jyutping in context, which word it belongs to, and which sentence.

Simplified text is converted to Hong Kong traditional for the analysis only;
the reader always sees exactly what was pasted. OpenCC's s2hk conversion keeps
one character per character, so positions line up.
"""

from __future__ import annotations

import hashlib
import logging
import threading
import unicodedata
import warnings
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

with warnings.catch_warnings():
    warnings.simplefilter("ignore")  # jieba imports pkg_resources
    import jieba

import opencc
import ToJyutping

from services.lexicon import Lexicon

jieba.setLogLevel(logging.ERROR)

SENTENCE_END = set("。！？!?…；;")
CLOSERS = set("」』）)】》〉\"'”’］]")
SKIN_TONES = range(0x1F3FB, 0x1F400)
JOINERS = {"‍", "️", "︎"}


def is_han(char: str) -> bool:
    code = ord(char)
    return (
        0x3400 <= code <= 0x4DBF
        or 0x4E00 <= code <= 0x9FFF
        or 0xF900 <= code <= 0xFAFF
        or 0x20000 <= code <= 0x323AF
        or code == 0x3007  # 〇
    )


@dataclass(slots=True)
class Token:
    text: str          # as pasted
    kind: str          # han | latin | num | punct | space | newline | other
    start: int         # offset in the passage text
    analysis: str = ""  # Hong Kong traditional form (han tokens only)
    jyutping: str = ""
    sentence: int = 0
    word: int | None = None


@dataclass(slots=True)
class Word:
    start: int  # first token
    end: int    # one past the last token
    lookup: bool


@dataclass(slots=True)
class Analysis:
    id: str
    text: str
    tokens: list[Token]
    words: list[Word]
    sentences: list[tuple[int, int]]  # token ranges
    script: str  # traditional | simplified | mixed | none
    converted: bool

    def word_text(self, start: int, end: int, *, analysis_form: bool) -> str:
        return "".join(
            (t.analysis or t.text) if analysis_form else t.text for t in self.tokens[start:end]
        )

    def word_jyutping(self, start: int, end: int) -> str:
        return " ".join(t.jyutping for t in self.tokens[start:end] if t.jyutping)

    def han_run(self, index: int) -> tuple[int, int]:
        """The run of consecutive Chinese characters around token `index`."""
        start = index
        while start > 0 and self.tokens[start - 1].kind == "han":
            start -= 1
        end = index + 1
        while end < len(self.tokens) and self.tokens[end].kind == "han":
            end += 1
        return start, end

    def to_json(self) -> dict:
        return {
            "id": self.id,
            "text": self.text,
            "script": self.script,
            "tokens": [
                {"t": t.text, "k": t.kind, "jp": t.jyutping, "s": t.sentence, "w": t.word}
                for t in self.tokens
            ],
            "words": [{"start": w.start, "end": w.end, "lookup": w.lookup} for w in self.words],
            "sentences": [list(s) for s in self.sentences],
        }


@dataclass
class Analyzer:
    segmenter_words: Path
    overrides_path: Path | None
    cache_dir: Path
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _segmenter: jieba.Tokenizer | None = None
    _jyutping: object | None = None
    _s2hk: opencc.OpenCC | None = None
    _hk2s: opencc.OpenCC | None = None
    _cache: OrderedDict = field(default_factory=OrderedDict)

    # -- setup -------------------------------------------------------------

    def _load(self) -> None:
        if self._segmenter is not None:
            return
        overrides = self._read_overrides()
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        if self.segmenter_words.exists():
            segmenter = jieba.Tokenizer(dictionary=str(self.segmenter_words))
        else:
            segmenter = jieba.Tokenizer()
        segmenter.tmp_dir = str(self.cache_dir)
        segmenter.initialize()
        for word in overrides:
            segmenter.add_word(word, freq=10**7)
        self._jyutping = ToJyutping.customize(overrides) if overrides else ToJyutping
        self._s2hk = opencc.OpenCC("s2hk")
        self._hk2s = opencc.OpenCC("hk2s")
        self._segmenter = segmenter

    def _read_overrides(self) -> dict[str, str]:
        overrides: dict[str, str] = {}
        if self.overrides_path and self.overrides_path.exists():
            for line in self.overrides_path.read_text(encoding="utf-8").splitlines():
                line = line.split("#", 1)[0].strip()
                if "\t" in line:
                    word, jyutping = line.split("\t", 1)
                    overrides[word.strip()] = jyutping.strip()
        return overrides

    def warm(self) -> None:
        with self._lock:
            self._load()

    # -- analysis ----------------------------------------------------------

    def analyze(self, raw_text: str) -> Analysis:
        text = normalize(raw_text)
        key = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
            self._load()
            analysis = self._analyze(text, key)
            self._cache[key] = analysis
            while len(self._cache) > 24:
                self._cache.popitem(last=False)
            return analysis

    def _analyze(self, text: str, key: str) -> Analysis:
        tokens = tokenize(text)

        converted = self._s2hk.convert(text)
        if len(converted) != len(text):  # never expected; keep positions safe
            converted = text
        # s2hk also swaps some traditional characters for Hong Kong variants
        # (溫 -> 温). Take its answer only where the pasted character is a
        # simplified one, i.e. one that the reverse conversion leaves alone.
        simplified_view = self._hk2s.convert(text)
        chars = list(converted)
        changed = 0
        han_count = 0
        for token in tokens:
            if token.kind == "han":
                han_count += 1
                i = token.start
                if chars[i] != text[i] and simplified_view[i] != text[i]:
                    chars[i] = text[i]
                token.analysis = chars[i]
                changed += token.analysis != token.text
        converted = "".join(chars)
        script = "none" if not han_count else "traditional" if not changed else (
            "simplified" if changed * 5 >= han_count or changed >= 3 else "mixed"
        )

        # Jyutping in context: over the whole converted passage at once.
        readings = self._jyutping.get_jyutping_list(converted)
        if len(readings) == len(converted):
            for token in tokens:
                if token.kind == "han":
                    token.jyutping = readings[token.start][1] or ""
        else:
            for token in tokens:
                if token.kind == "han":
                    token.jyutping = self._jyutping.get_jyutping_list(token.analysis)[0][1] or ""

        words = self._segment(tokens)
        sentences = split_sentences(tokens)
        return Analysis(
            id=key, text=text, tokens=tokens, words=words, sentences=sentences,
            script=script, converted=bool(changed),
        )

    def _segment(self, tokens: list[Token]) -> list[Word]:
        words: list[Word] = []
        i = 0
        while i < len(tokens):
            token = tokens[i]
            if token.kind == "han":
                j = i
                while j < len(tokens) and tokens[j].kind == "han":
                    j += 1
                run = "".join(t.analysis for t in tokens[i:j])
                pos = i
                for piece in self._segmenter.cut(run, HMM=False):
                    words.append(Word(start=pos, end=pos + len(piece), lookup=True))
                    for t in tokens[pos:pos + len(piece)]:
                        t.word = len(words) - 1
                    pos += len(piece)
                i = j
                continue
            if token.kind in ("latin", "num", "other"):
                words.append(Word(start=i, end=i + 1, lookup=False))
                token.word = len(words) - 1
            i += 1
        return words

    # -- words -------------------------------------------------------------

    def other_words(self, analysis: Analysis, lexicon: Lexicon, start: int, end: int, limit: int = 8) -> list[tuple[int, int]]:
        """Dictionary words that contain the first selected character."""
        if analysis.tokens[start].kind != "han":
            return []
        run_start, run_end = analysis.han_run(start)
        spans: list[tuple[int, int]] = []
        longest = min(lexicon.max_word_length, 8)
        for a in range(max(run_start, start - longest + 1), start + 1):
            for b in range(start + 1, min(run_end, a + longest) + 1):
                if any(lexicon.has(form) for form in lookup_forms(analysis.word_text(a, b, analysis_form=True))):
                    spans.append((a, b))
        if (start, end) not in spans:
            spans.append((start, end))
        spans.sort(key=lambda s: (-(s[1] - s[0]), s[0]))
        return spans[:limit]


_t2tw = None
_hk2t = None


def lookup_forms(word: str) -> list[str]:
    """Spellings to try in the dictionaries: the HK form first, then the
    Taiwan/standard forms CC-CEDICT uses (麪→麵, 衞→衛)."""
    global _t2tw, _hk2t
    if _t2tw is None:
        _t2tw = opencc.OpenCC("t2tw")
        _hk2t = opencc.OpenCC("hk2t")
    forms = [word]
    for converter in (_hk2t, _t2tw):
        alt = converter.convert(word)
        if alt not in forms:
            forms.append(alt)
    return forms


def normalize(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    # Collapse runs of blank lines to one paragraph break.
    out: list[str] = []
    for line in lines:
        if not line and out and not out[-1]:
            continue
        out.append(line)
    return "\n".join(out).strip()


def _is_word_char(char: str) -> bool:
    if char.isascii():
        return char.isalnum()
    category = unicodedata.category(char)
    return category[0] in ("L", "N") and not is_han(char) and unicodedata.east_asian_width(char) in ("F", "Na", "N", "H")


def tokenize(text: str) -> list[Token]:
    tokens: list[Token] = []
    i = 0
    n = len(text)
    while i < n:
        char = text[i]
        if char == "\n":
            tokens.append(Token(char, "newline", i))
            i += 1
        elif char.isspace():
            j = i
            while j < n and text[j].isspace() and text[j] != "\n":
                j += 1
            tokens.append(Token(text[i:j], "space", i))
            i = j
        elif is_han(char):
            tokens.append(Token(char, "han", i))
            i += 1
        elif _is_word_char(char):
            j = i + 1
            while j < n:
                if _is_word_char(text[j]):
                    j += 1
                elif text[j] in ".'’-" and j + 1 < n and _is_word_char(text[j + 1]) and _is_word_char(text[j - 1]):
                    j += 1
                else:
                    break
            run = text[i:j]
            kind = "latin" if any(c.isalpha() for c in run) else "num"
            tokens.append(Token(run, kind, i))
            i = j
        else:
            category = unicodedata.category(char)
            if category.startswith("P") and char not in "@#&":
                tokens.append(Token(char, "punct", i))
                i += 1
                continue
            # Emoji and other symbols, with their modifiers and joiners.
            j = i + 1
            while j < n and (text[j] in JOINERS or ord(text[j]) in SKIN_TONES or (text[j - 1] == "‍")):
                j += 1
            tokens.append(Token(text[i:j], "other", i))
            i = j
    return tokens


def split_sentences(tokens: list[Token]) -> list[tuple[int, int]]:
    sentences: list[tuple[int, int]] = []
    start: int | None = None
    i = 0
    n = len(tokens)

    def close(end: int) -> None:
        nonlocal start
        if start is not None:
            for t in tokens[start:end]:
                t.sentence = len(sentences)
            sentences.append((start, end))
        start = None

    while i < n:
        token = tokens[i]
        if token.kind == "newline":
            close(i)
            token.sentence = max(0, len(sentences) - 1)
            i += 1
            continue
        if start is None:
            if token.kind == "space":
                token.sentence = len(sentences)
                i += 1
                continue
            start = i
        if token.kind == "punct" and token.text in SENTENCE_END:
            j = i + 1
            while j < n and tokens[j].kind == "punct" and (tokens[j].text in CLOSERS or tokens[j].text in SENTENCE_END):
                j += 1
            close(j)
            i = j
            continue
        i += 1
    close(n)
    # Trailing spaces belong to the last sentence.
    for token in tokens:
        token.sentence = min(token.sentence, max(0, len(sentences) - 1))
    return sentences
