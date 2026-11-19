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
import re
import threading
import unicodedata
import warnings
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

with warnings.catch_warnings():
    warnings.simplefilter("ignore")  # jieba imports pkg_resources
    import jieba

import opencc
import ToJyutping

from services.lexicon import Lexicon, fix_syllable

jieba.setLogLevel(logging.ERROR)

SENTENCE_END = set("。！？!?；;")
ELLIPSIS = set("…⋯")
CLOSERS = set("」』）)】》〉\"'”’］]")
SKIN_TONES = range(0x1F3FB, 0x1F400)
JOINERS = {"‍", "️", "︎"}


_DIGIT_JP = ["ling4", "jat1", "ji6", "saam1", "sei3", "ng5", "luk6", "cat1", "baat3", "gau2"]


def number_jyutping(text: str, before_measure: bool = False, year: bool = False) -> str:
    """Cantonese reading of a written number: 25 -> ji6 sap6 ng5,
    10,000 -> jat1 maan6, 2.5 -> ji6 dim2 ng5. A lone 2 counting things
    (2個) is loeng5; a year (2026年) is read digit by digit."""
    digits = text.translate(str.maketrans("０１２３４５６７８９．：－％", "0123456789.:-%"))
    digits = digits.replace(",", "")
    # Notation: 1/2 -> ji6 fan6 zi1 jat1, 30% -> baak3 fan6 zi1 saam1 sap6,
    # 3:30 -> saam1 dim2 saam1 sap6 fan1, 15-20 -> ... dou3 ..., 180°C -> ... dou6,
    # HK$29.90 -> ... man1 (dollars, read as written), -5 -> fu6 ng5.
    m = re.fullmatch(r"(\d+)/(\d+)", digits)
    if m:
        return f"{number_jyutping(m.group(2))} fan6 zi1 {number_jyutping(m.group(1))}"
    m = re.fullmatch(r"(\d+(?:\.\d+)?)%", digits)
    if m:
        return f"baak3 fan6 zi1 {number_jyutping(m.group(1))}"
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", digits)
    if m:
        minutes = int(m.group(2))
        return f"{number_jyutping(str(int(m.group(1))))} dim2" + (f" {number_jyutping(str(minutes))} fan1" if minutes else "")
    m = re.fullmatch(r"(\d+(?:\.\d+)?)[-–](\d+(?:\.\d+)?)", digits)
    if m:
        return f"{number_jyutping(m.group(1))} dou3 {number_jyutping(m.group(2), before_measure)}"
    m = re.fullmatch(r"([-−+]?)(\d+(?:\.\d+)?)\s*(?:°C|°F|℃|℉|°)", digits)
    if m:
        return ("fu6 " if m.group(1) in "-−" and m.group(1) else "") + f"{number_jyutping(m.group(2))} dou6"
    m = re.fullmatch(r"(?:HK|US|NT)?\$(\d+(?:\.\d+)?)", digits)
    if m:
        return number_jyutping(m.group(1))
    m = re.fullmatch(r"[-−](\d+(?:\.\d+)?)", digits)
    if m:
        return f"fu6 {number_jyutping(m.group(1))}"
    if not re.fullmatch(r"\d+(?:\.\d+)?", digits):
        return ""
    whole, _, frac = digits.partition(".")
    if year or len(whole) > 8 or (len(whole) > 1 and whole.startswith("0")):
        out = [_DIGIT_JP[int(d)] for d in whole]   # years, phone numbers, codes
    else:
        out = _integer_jyutping(int(whole), before_measure and not frac)
    if frac:
        out += ["dim2"] + [_DIGIT_JP[int(d)] for d in frac]
    return " ".join(out)


def _integer_jyutping(n: int, before_measure: bool) -> list[str]:
    if n == 0:
        return ["ling4"]
    if n == 2 and before_measure:
        return ["loeng5"]
    if n >= 10000:
        high, low = divmod(n, 10000)
        out = _below_10000(high, leading=True) + ["maan6"]
        if low:
            if low < 1000:
                out.append("ling4")
            out += _below_10000(low, leading=False)
        return out
    return _below_10000(n, leading=True)


def _below_10000(n: int, leading: bool) -> list[str]:
    units = [(1000, "cin1"), (100, "baak3"), (10, "sap6")]
    out: list[str] = []
    rest = n
    zero = False
    for value, name in units:
        d, rest = divmod(rest, value)
        if d:
            if zero:
                out.append("ling4")
                zero = False
            if not (value == 10 and d == 1 and not out and leading):
                out.append("loeng5" if d == 2 and value >= 100 else _DIGIT_JP[d])
            out.append(name)
        elif out:
            zero = True
    if rest:
        if zero:
            out.append("ling4")
        out.append(_DIGIT_JP[rest])
    return out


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


# Characters that OpenCC treats as simplified but that traditional Hong Kong
# Cantonese writing uses as they are (食晒, 睇吓, 郁手, 公里). Found by running
# every Cantonese example sentence in words.hk (2026-11-18) through OpenCC and
# keeping the characters seen three or more times. They are converted only in
# clearly simplified text.
CANTONESE_AS_IS = set("晒群吓郁里干游准斗仆后厘峰伙凶占岩杰扑涌征咸恒采霉丑佣辟岳撑划响糍云虱床棱尸几熏祢么踪腌")


@dataclass
class Analyzer:
    segmenter_words: Path
    overrides_path: Path | None
    cache_dir: Path
    # Returns the dictionary if it has loaded, else None. Used to check
    # word readings; analysis still works without it.
    lexicon_provider: Callable[[], Lexicon | None] | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)
    _segmenter: jieba.Tokenizer | None = None
    _jyutping: object | None = None
    _s2hk: opencc.OpenCC | None = None
    _hk2s: opencc.OpenCC | None = None
    _override_words: set = field(default_factory=set)
    _overrides_first_chars: set = field(default_factory=set)
    _cache: OrderedDict = field(default_factory=OrderedDict)

    # -- setup -------------------------------------------------------------

    def _load(self) -> None:
        if self._segmenter is not None:
            return
        overrides = self._read_overrides()
        self._override_words = set(overrides)
        self._overrides_first_chars = {w[0] for w in overrides if w}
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
        lexicon = self.lexicon_provider() if self.lexicon_provider else None
        cache_key = (key, lexicon is not None)
        with self._lock:
            if cache_key in self._cache:
                self._cache.move_to_end(cache_key)
                return self._cache[cache_key]
            self._load()
            analysis = self._analyze(text, key, lexicon)
            key = cache_key
            self._cache[key] = analysis
            while len(self._cache) > 24:
                self._cache.popitem(last=False)
            return analysis

    def _analyze(self, text: str, key: str, lexicon: Lexicon | None = None) -> Analysis:
        tokens = tokenize(text)

        simplified_view = self._hk2s.convert(text)
        direct = self._s2hk.convert(text)
        # Converting the all-simplified view back lets OpenCC's phrase table
        # see whole phrases in mixed text (頭发 -> 头发 -> 頭髮, not 頭發).
        traditional_view = self._s2hk.convert(simplified_view)
        if len(simplified_view) != len(text) or len(direct) != len(text) or len(traditional_view) != len(text):
            simplified_view = direct = traditional_view = text  # never expected; keep positions safe
        converted = direct
        # Decide from the whole passage. A character is simplified-looking if
        # s2hk changes it and hk2s leaves it alone; traditional-looking if
        # hk2s changes it. s2hk also swaps some traditional characters for
        # Hong Kong variants (溫 -> 温); those are never taken.
        han = [t for t in tokens if t.kind == "han"]
        looks_simplified = [t for t in han if direct[t.start] != t.text and simplified_view[t.start] == t.text]
        looks_traditional = sum(1 for t in han if simplified_view[t.start] != t.text)
        strong = [t for t in looks_simplified if t.text not in CANTONESE_AS_IS]
        guarded = [t for t in looks_simplified if t.text in CANTONESE_AS_IS]
        # Decide from the whole passage. Characters on the guard list (晒, 吓,
        # 里…) are ordinary in Hong Kong writing, so alone they are no
        # evidence either way.
        if not han or not looks_simplified:
            script = "none" if not han else "traditional"
        elif strong and len(strong) >= looks_traditional:
            script = "simplified"
        elif strong:
            script = "mixed"
        elif looks_traditional:
            script = "traditional"   # only guard characters, in traditional text
        else:
            script = "unclear"      # only guard characters and nothing else to go on

        chars = list(text)
        for token in strong:
            chars[token.start] = direct[token.start]
        # Choose each converted (or guard) character by the dictionary word it
        # makes with its neighbours: 頭发 -> 頭髮 (not 頭發), 食晒 stays, 这里
        # -> 這裏. Ties keep OpenCC's answer for simplified text and the
        # pasted character otherwise.
        if lexicon is not None:
            for token in strong + guarded:
                i = token.start
                options = [direct[i], traditional_view[i], text[i]]
                for start in (i - 1, i):
                    if start >= 0:
                        window = self._s2hk.convert(simplified_view[start:start + 4])
                        if len(window) == min(4, len(text) - start):
                            options.append(window[i - start])
                options = list(dict.fromkeys(o for o in options if o))
                # Guard characters keep the pasted form unless another makes a
                # longer dictionary word (这里 -> 這裏, 吓死 -> 嚇死, but 食晒
                # stays 晒 even in simplified text).
                prefer = text[i] if token in guarded else direct[i]
                chars[i] = max(options, key=lambda c: (_word_cover(lexicon, chars, i, c), c == prefer))
        elif script == "simplified":
            for token in guarded:
                chars[token.start] = direct[token.start]
        if script == "unclear":
            script = "simplified" if any(chars[t.start] != t.text for t in guarded) else "traditional"
        changed = 0
        for token in han:
            token.analysis = chars[token.start]
            changed += token.analysis != token.text
        converted = "".join(chars)

        words = self._segment(tokens)
        self._read_words(tokens, words)
        for k, token in enumerate(tokens):
            if token.kind == "num" or (token.kind == "latin" and re.match(r"^(?:(?:HK|US|NT)?\$|[-−+])?\d", token.text)):
                following = tokens[k + 1].analysis if k + 1 < len(tokens) and tokens[k + 1].kind == "han" else ""
                is_year = following == "年" and len(token.text) == 4
                counting = bool(following) and following in CLASSIFIERS | set("分秒年週周歲岁位隻蚊元粒")
                token.jyutping = number_jyutping(token.text, before_measure=counting and not is_year, year=is_year)
        if lexicon is not None:
            self._check_word_readings(tokens, words, lexicon)
        _apply_context_readings(tokens)
        sentences = split_sentences(tokens)
        return Analysis(
            id=key, text=text, tokens=tokens, words=words, sentences=sentences,
            script=script, converted=bool(changed),
        )

    def _read_words(self, tokens: list[Token], words: list[Word]) -> None:
        """Jyutping word by word. The words are joined with spaces so that
        ToJyutping, which matches greedily, can't read across a word boundary
        (我｜會｜長高 must not become 會長 wui6 zoeng2)."""
        han_words = [w for w in words if w.lookup]
        if not han_words:
            return
        joined = " ".join("".join(t.analysis for t in tokens[w.start:w.end]) for w in han_words)
        readings = self._jyutping.get_jyutping_list(joined)
        if len(readings) != len(joined):
            readings = [(c, None) for c in joined]
        pos = 0
        for word in han_words:
            for token in tokens[word.start:word.end]:
                token.jyutping = fix_syllable(readings[pos][1] or "")
                pos += 1
            pos += 1  # the space

    def _check_word_readings(self, tokens: list[Token], words: list[Word], lexicon: Lexicon) -> None:
        """ToJyutping matches greedily and its word list has gaps (行長, 長高,
        表面). For each word of two or more characters, if the dictionaries
        list readings and ToJyutping's isn't one of them, use the dictionary's
        (words.hk first, then CC-Canto, then CC-CEDICT)."""
        for word in words:
            if not word.lookup or word.end - word.start < 2:
                continue
            span = tokens[word.start:word.end]
            if span[0].text in self._overrides_first_chars and "".join(t.analysis for t in span) in self._override_words:
                continue
            current = " ".join(t.jyutping for t in span)
            form = "".join(t.analysis or t.text for t in span)
            votes: dict[str, set[str]] = {}
            for candidate in lookup_forms(form):
                for entry in lexicon.entries(candidate):
                    if entry.jyutping:
                        votes.setdefault(entry.jyutping, set()).add(entry.source)
                if votes:
                    break
            if not votes or current in votes or any(_colloquial_pair(current, r) for r in votes):
                continue
            # Trust a dictionary reading over ToJyutping's when words.hk or the
            # CC-CEDICT readings give it, or two dictionaries agree. CC-Canto
            # alone often carries literary readings (行路 hang4 for haang4).
            trusted = [r for r, src in votes.items() if "words.hk" in src or "cc-cedict" in src or len(src) >= 2]
            if not trusted:
                continue
            syllables = sorted(trusted, key=lambda r: ("words.hk" not in votes[r], -len(votes[r])))[0].split()
            if len(syllables) == len(span):
                for token, syllable in zip(span, syllables):
                    token.jyutping = syllable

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
                after_number = i > 0 and tokens[i - 1].kind == "num"
                for piece in _merge_numerals(self._segmenter.lcut(run, HMM=False), after_number):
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

    def other_words(
        self, analysis: Analysis, lexicon: Lexicon, anchor: int, selected: tuple[int, int], limit: int = 8,
    ) -> list[tuple[int, int]]:
        """Dictionary words that contain the clicked character. Words that fit
        the sentence's word boundaries come first; words that straddle a
        boundary (去飲 in 去｜飲茶) come last."""
        if analysis.tokens[anchor].kind != "han":
            return []
        run_start, run_end = analysis.han_run(anchor)
        boundaries = {w.start for w in analysis.words} | {w.end for w in analysis.words}
        longest = min(lexicon.max_word_length, 8)
        spans: list[tuple[int, int]] = []
        for a in range(max(run_start, anchor - longest + 1), anchor + 1):
            for b in range(anchor + 1, min(run_end, a + longest) + 1):
                if any(lexicon.has(form) for form in lookup_forms(analysis.word_text(a, b, analysis_form=True))):
                    spans.append((a, b))
        if selected not in spans:
            spans.append(selected)

        def rank(span: tuple[int, int]) -> tuple:
            a, b = span
            fits = a in boundaries and b in boundaries
            inside = selected[0] <= a and b <= selected[1]
            # The selected word, then words that fit the sentence or sit inside
            # the selected word (飲 in 飲茶), then words that straddle a word
            # boundary (去飲 in 去｜飲茶) last.
            return (span != selected, not (fits or inside), -(b - a), a)

        spans.sort(key=rank)
        return spans[:limit]


# Readings that depend on a word a little way off, which word-by-word reading
# can't see. Pattern over the analysed text -> (character, reading) to set.
CONTEXT_READINGS = [
    (re.compile(r"[瞓睡](?:[咗緊過完晏飽番返]|唔)?覺"), "覺", "gaau3"),
    (re.compile(r"(?:最後|第[一二三四五六七八九十\d]+|每|呢|嗰|上|下|一|兩|幾)行(?:字|文字|嘢|code|代碼)?(?=[，。！？\s]|$|字)"), "行", "hong4"),
]


def _apply_context_readings(tokens: list[Token]) -> None:
    han = [t for t in tokens if t.kind == "han"]
    text = "".join(t.analysis or t.text for t in han)
    for pattern, char, reading in CONTEXT_READINGS:
        for match in pattern.finditer(text):
            for k in range(match.start(), match.end()):
                if (han[k].analysis or han[k].text) == char:
                    han[k].jyutping = reading


NUMERALS = set("零〇一二三四五六七八九十百千萬万億亿兩两廿卅幾几")
CLASSIFIERS = set("個个隻只條条張张本件位次度個粒枝支杯碗包盒樽支對对雙双架部間间層层套份")


def _merge_numerals(pieces: list[str], after_number: bool = False) -> list[str]:
    """Fix splits around numbers and a common question form:
    十｜二｜度 -> 十二｜度, 兩｜三日 -> 兩三｜日, 要｜唔要 -> 要唔要, and after
    a written number (3個人) a classifier stands alone: 個｜人."""
    out: list[str] = []
    for piece in pieces:
        is_num = all(c in NUMERALS for c in piece)
        if out and is_num and all(c in NUMERALS for c in out[-1]):
            out[-1] += piece
            continue
        # A numeral run swallowed by the next word: 兩｜三日 -> 兩三｜日
        if out and all(c in NUMERALS for c in out[-1]) and piece[0] in NUMERALS and len(piece) > 1:
            k = 0
            while k < len(piece) and piece[k] in NUMERALS:
                k += 1
            out[-1] += piece[:k]
            if piece[k:]:
                out.append(piece[k:])
            continue
        # V唔V: 要｜唔要 or 要｜唔｜要 -> 要唔要
        if out and len(out[-1]) == 1 and piece == "唔" + out[-1]:
            out[-1] += piece
            continue
        # 食｜唔｜食飯 -> 食唔食｜飯 (the second verb swallowed by the next word)
        if len(out) >= 2 and len(out[-2]) == 1 and out[-1] == "唔" and len(piece) > 1 and piece[0] == out[-2]:
            verb = out[-2]
            del out[-2:]
            out.append(verb + "唔" + verb)
            out.append(piece[1:])
            continue
        if len(out) >= 2 and len(out[-2]) == 1 and out[-1] == "唔" and piece == out[-2]:
            verb = out[-2]
            del out[-2:]
            out.append(verb + "唔" + piece)
            continue
        # 想｜唔想 or 想唔｜想 forms from a longer split
        if out and len(out[-1]) == 2 and out[-1][1] == "唔" and piece[:1] == out[-1][0]:
            verb = out.pop()[0]
            out.append(verb + "唔" + verb)
            if piece[1:]:
                out.append(piece[1:])
            continue
        out.append(piece)
    if after_number and out and len(out[0]) > 1 and out[0][0] in CLASSIFIERS:
        out[:1] = [out[0][0], out[0][1:]]
    return out


_LITERARY = (("aang", "ang"), ("aak", "ak"), ("eng", "ing"), ("ek", "ik"), ("e", "i"))


def _colloquial_pair(spoken: str, written: str) -> bool:
    """True if two readings differ only by Cantonese's colloquial/literary
    alternation (行 haang4/hang4, 聽 teng1/ting1). ToJyutping gives the
    spoken one; older dictionaries often the literary one. Keep the spoken."""
    a, b = spoken.split(), written.split()
    if len(a) != len(b) or a == b:
        return False
    for x, y in zip(a, b):
        if x == y:
            continue
        xs, ys = x.rstrip("0123456789"), y.rstrip("0123456789")
        if x[len(xs):] != y[len(ys):]:
            return False
        if not any(xs.endswith(col) and ys == xs[: -len(col)] + lit for col, lit in _LITERARY):
            return False
    return True


def _word_cover(lexicon: Lexicon, chars: list[str], i: int, candidate: str) -> int:
    """Length of the longest dictionary word (2-4 characters) that covers
    position i when it holds `candidate`."""
    best = 0
    for length in range(2, 5):
        for start in range(max(0, i - length + 1), i + 1):
            end = start + length
            if end > len(chars):
                continue
            word = "".join(chars[start:i]) + candidate + "".join(chars[i + 1:end])
            if any(lexicon.has(form) for form in lookup_forms(word)):
                best = max(best, length)
    return best


def _standard_form(text: str) -> str:
    global _t2tw
    if _t2tw is None:
        lookup_forms("")
    return _t2tw.convert(text)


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
    """Letters and digits of Latin-like scripts, including accented letters
    and full-width digits and letters (ａ, ３)."""
    if char.isascii():
        return char.isalnum()
    if is_han(char):
        return False
    category = unicodedata.category(char)
    if category[0] == "N":
        return True
    if category[0] == "L":
        name = unicodedata.name(char, "")
        return "LATIN" in name or "FULLWIDTH" in name or "GREEK" in name or "CYRILLIC" in name
    return False


def _is_digit(char: str) -> bool:
    return unicodedata.category(char) == "Nd"


# Inside a run of letters and digits: decimal points, thousands separators,
# times and ranges between digits (2.5, 1,000, 3:30, ３．５, 15-20), and
# apostrophes, hyphens and dots between letters (don't, Wi-Fi, U.S.).
_INNER_DIGIT = set(".,:．：-–/")
_INNER_LETTER = set(".'’-")
# Currency written before a number: HK$29.90, US$5, $3.
_CURRENCY_PREFIX = ("HK$", "US$", "NT$", "RMB", "$", "￥", "¥", "£", "€")
TITLES = {"Mr.", "Mrs.", "Ms.", "Dr.", "Prof.", "St.", "Mt.", "No.", "vs.", "e.g.", "i.e.", "etc.", "U.S.", "U.K.", "Jr.", "Sr."}
# Units that belong to the number before them.
_UNIT_SUFFIX = ("°C", "°F", "℃", "℉", "°", "%", "％")
REGIONAL = range(0x1F1E6, 0x1F200)


def _cluster_end(text: str, i: int) -> int:
    """End of the user-perceived character starting at i: combining marks,
    variation selectors, skin tones, zero-width joins, keycaps and flag pairs."""
    n = len(text)
    j = i + 1
    if ord(text[i]) in REGIONAL and j < n and ord(text[j]) in REGIONAL:
        return j + 1
    while j < n:
        c = text[j]
        if unicodedata.category(c) in ("Mn", "Me", "Mc") or c in JOINERS or ord(c) in SKIN_TONES or c == "\u20e3":
            j += 1
        elif text[j - 1] == "\u200d":
            j += 1
        else:
            break
    return j


def _number_prefix(text: str, i: int) -> int:
    """Length of a currency sign or minus sign at i that is followed by a digit."""
    for prefix in _CURRENCY_PREFIX + ("-", "−", "+"):
        if text.startswith(prefix, i) and i + len(prefix) < len(text) and _is_digit(text[i + len(prefix)]):
            if prefix in ("-", "−", "+") and i > 0 and _is_word_char(text[i - 1]):
                return 0  # a range or a hyphen: 15-20
            return len(prefix)
    return 0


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
        elif _is_word_char(char) or char == "@" or _number_prefix(text, i):
            if _is_word_char(char) and i + 1 < n and text[i + 1] in ("\ufe0f", "\u20e3"):
                j = _cluster_end(text, i)
                tokens.append(Token(text[i:j], "other", i))
                i = j
                continue
            # A sign or currency in front of a number, or @ in front of a name,
            # belongs to it.
            j = i + max(1, _number_prefix(text, i))
            while j < n:
                c = text[j]
                if _is_word_char(c):
                    j = _cluster_end(text, j)
                elif j + 1 < n and _is_digit(text[j - 1]) and _is_digit(text[j + 1]) and c in _INNER_DIGIT:
                    j += 1
                elif j + 1 < n and text[j - 1].isalpha() and text[j + 1].isalpha() and c in _INNER_LETTER:
                    j += 1
                else:
                    break
            if _is_digit(text[j - 1]):
                for unit in _UNIT_SUFFIX:
                    if text.startswith(unit, j):
                        j += len(unit)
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
            j = _cluster_end(text, i)
            tokens.append(Token(text[i:j], "other", i))
            i = j
    return tokens


def _ends_sentence(tokens: list[Token], i: int) -> bool:
    token = tokens[i]
    if token.kind != "punct":
        return False
    if token.text in SENTENCE_END:
        return True
    if token.text in ELLIPSIS:
        # 等我…就嚟到 is one sentence; an ellipsis at the end of a line ends it.
        nxt = next((t for t in tokens[i + 1:] if t.text not in ELLIPSIS), None)
        return nxt is None or nxt.kind in ("newline", "space")
    # A plain "." ends a sentence in chat text (我去啦.你呢) unless it sits
    # between Latin letters or digits, which the tokenizer has already kept
    # inside the word.
    if token.text not in (".", "．"):
        return False
    if i > 0 and tokens[i - 1].kind == "latin" and tokens[i - 1].text + "." in TITLES:
        return False  # Dr. Lee
    return i + 1 == len(tokens) or tokens[i + 1].kind in ("han", "space", "newline", "other")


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
        if _ends_sentence(tokens, i):
            j = i + 1
            while j < n and tokens[j].kind == "punct" and (tokens[j].text in CLOSERS or tokens[j].text in SENTENCE_END or tokens[j].text in ".．"):
                j += 1
            # A reaction emoji right after the sentence belongs to it (好呀！👍).
            k = j
            while k < n and tokens[k].kind == "space":
                k += 1
            while k < n and tokens[k].kind == "other":
                j = k + 1
                k = j
                while k < n and tokens[k].kind == "space":
                    k += 1
            close(j)
            i = j
            continue
        i += 1
    close(n)
    # Trailing spaces belong to the last sentence.
    for token in tokens:
        token.sentence = min(token.sentence, max(0, len(sentences) - 1))
    return sentences
