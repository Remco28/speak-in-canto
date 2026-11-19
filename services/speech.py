"""Turn an analysed passage into one MP3 plus the times each sentence (and,
where possible, each character) is spoken.

Clear voices (Google's yue-HK Standard) take SSML <mark> tags, so every
character gets an exact time. Natural voices (Chirp 3 HD) ignore marks, so the
passage is spoken one sentence per request: each sentence's start and end are
then exact, and an optional aligner can add character times.

Offsets between pieces always come from the measured length of each piece of
audio, so timing never drifts over a long passage.
"""

from __future__ import annotations

import hashlib
import io
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from typing import Callable, Protocol

from mutagen.mp3 import MP3

from services.text_analysis import Analysis, Token

MARKED_KINDS = {"han", "latin", "num"}
SPEAKABLE_KINDS = {"han", "latin", "num"}
CLAUSE_BREAKS = set("，,、；;：:")
SSML_BUDGET_BYTES = 4200
NATURAL_BUDGET_BYTES = 330  # Chirp 3 HD rejects very long sentences


class SpeechError(Exception):
    """Speech failed. The message is safe to show."""


class Synthesizer(Protocol):
    def synthesize_ssml(self, ssml: str, voice: str, speed: float) -> tuple[bytes, list[tuple[str, float]]]: ...
    def synthesize_text(self, text: str, voice: str, speed: float) -> bytes: ...


Aligner = Callable[[bytes, list[str]], list[float | None]]


@dataclass(slots=True)
class Piece:
    tokens: list[int]           # token indices covered, in order
    sentence: int
    text: str = ""              # natural voices
    ssml: str = ""              # clear voices
    marks: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class SpeechResult:
    audio: bytes
    duration: float
    sync: str                                  # character | sentence
    token_times: list[tuple[int, float]]
    sentence_times: list[tuple[float, float]]
    speed: float


class PieceCache:
    """Synthesised pieces on disk, so an edited passage only re-synthesises
    the sentences that changed. Oldest files go first past the size cap."""

    def __init__(self, directory: Path, max_bytes: int = 200 * 1024 * 1024) -> None:
        self.directory = directory
        self.max_bytes = max_bytes
        directory.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str, suffix: str) -> Path:
        return self.directory / f"{key}{suffix}"

    def get(self, key: str) -> tuple[bytes, str] | None:
        audio_path = self._path(key, ".mp3")
        if not audio_path.exists():
            return None
        meta_path = self._path(key, ".marks")
        meta = meta_path.read_text(encoding="utf-8") if meta_path.exists() else ""
        os.utime(audio_path)
        return audio_path.read_bytes(), meta

    def put(self, key: str, audio: bytes, meta: str = "") -> None:
        tmp = self._path(key, ".tmp")
        tmp.write_bytes(audio)
        os.replace(tmp, self._path(key, ".mp3"))
        if meta:
            self._path(key, ".marks").write_text(meta, encoding="utf-8")

    def trim(self) -> None:
        files = sorted(self.directory.glob("*.mp3"), key=lambda p: p.stat().st_mtime)
        total = sum(p.stat().st_size for p in files)
        while files and total > self.max_bytes:
            oldest = files.pop(0)
            total -= oldest.stat().st_size
            oldest.unlink(missing_ok=True)
            self._path(oldest.stem, ".marks").unlink(missing_ok=True)


def mp3_duration(audio: bytes) -> float:
    if not audio:
        return 0.0
    return float(MP3(io.BytesIO(audio)).info.length)


class SpeechService:
    def __init__(
        self,
        synthesizer: Synthesizer,
        cache: PieceCache,
        aligner: Aligner | None = None,
        max_workers: int = 6,
        time_budget_seconds: float = 120.0,
        duration: Callable[[bytes], float] = mp3_duration,
    ) -> None:
        self.duration = duration
        self.synthesizer = synthesizer
        self.cache = cache
        self.aligner = aligner
        self.max_workers = max_workers
        self.time_budget_seconds = time_budget_seconds

    def speak(self, analysis: Analysis, voice: str, family: str, speed: float) -> SpeechResult:
        started = time.monotonic()
        if family == "clear":
            pieces = plan_clear(analysis)
        else:
            pieces = plan_natural(analysis)
        if not pieces:
            raise SpeechError("There is nothing to read aloud in this passage.")

        def run(piece: Piece) -> tuple[bytes, list[tuple[str, float]]]:
            if time.monotonic() - started > self.time_budget_seconds:
                raise SpeechError("Reading this passage aloud is taking too long. Try a shorter passage.")
            return self._synthesize_piece(piece, voice, family, speed)

        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            results = list(pool.map(run, pieces))
        self.cache.trim()

        audio_parts: list[bytes] = []
        token_times: list[tuple[int, float]] = []
        sentence_bounds: dict[int, list[float]] = {}
        offset = 0.0
        aligned_all = family != "clear" and self.aligner is not None
        for piece, (audio, marks) in zip(pieces, results):
            length = self.duration(audio)
            if family == "clear":
                for name, seconds in marks:
                    token = piece.marks.get(name)
                    if token is not None:
                        token_times.append((token, offset + seconds))
            elif self.aligner is not None:
                chars = [analysis.tokens[i].text for i in piece.tokens]
                try:
                    times = self.aligner(audio, chars)
                except Exception:  # noqa: BLE001 - alignment is a bonus; sentence sync still works
                    times = []
                    aligned_all = False
                if times and len(times) == len(chars):
                    for token, seconds in zip(piece.tokens, times):
                        if seconds is not None:
                            token_times.append((token, offset + seconds))
                else:
                    aligned_all = False
            bounds = sentence_bounds.setdefault(piece.sentence, [offset, offset + length])
            bounds[0] = min(bounds[0], offset)
            bounds[1] = max(bounds[1], offset + length)
            audio_parts.append(audio)
            offset += length

        token_times.sort(key=lambda item: item[1])
        sentence_times = sentence_ranges(len(analysis.sentences), sentence_bounds, offset)
        if family == "clear":
            sentence_times = refine_with_tokens(analysis, sentence_times, token_times, offset)
        sync = "character" if family == "clear" or aligned_all else "sentence"
        if sync == "sentence":
            token_times = []
        return SpeechResult(
            audio=b"".join(audio_parts),
            duration=offset,
            sync=sync,
            token_times=token_times,
            sentence_times=sentence_times,
            speed=speed,
        )

    def _synthesize_piece(self, piece: Piece, voice: str, family: str, speed: float) -> tuple[bytes, list[tuple[str, float]]]:
        body = piece.ssml if family == "clear" else piece.text
        key = hashlib.sha256(f"v2|{family}|{voice}|{speed:.2f}|{body}".encode("utf-8")).hexdigest()[:32]
        cached = self.cache.get(key)
        if cached is not None:
            audio, meta = cached
            marks = []
            for line in meta.splitlines():
                name, _, seconds = line.partition("\t")
                if name and seconds:
                    marks.append((name, float(seconds)))
            return audio, marks

        if family == "clear":
            audio, marks = self.synthesizer.synthesize_ssml(piece.ssml, voice, speed)
            meta = "\n".join(f"{name}\t{seconds:.4f}" for name, seconds in marks)
        else:
            audio = self.synthesizer.synthesize_text(piece.text, voice, speed)
            marks, meta = [], ""
        self.cache.put(key, audio, meta)
        return audio, marks


def _speakable(tokens: list[Token], indices: list[int]) -> bool:
    return any(tokens[i].kind in SPEAKABLE_KINDS for i in indices)


def _sentence_token_groups(analysis: Analysis) -> list[tuple[int, list[int]]]:
    groups = []
    for index, (start, end) in enumerate(analysis.sentences):
        indices = [i for i in range(start, end) if analysis.tokens[i].kind not in ("newline",)]
        if _speakable(analysis.tokens, indices):
            groups.append((index, indices))
    return groups


def _split_long(
    tokens: list[Token], indices: list[int], size: Callable[[list[int]], int], budget: int,
    word_starts: set[int] | None = None,
) -> list[list[int]]:
    """Split one sentence at clause punctuation, then between words, to fit."""
    if size(indices) <= budget:
        return [indices]
    parts: list[list[int]] = []
    current: list[int] = []
    for i in indices:
        current.append(i)
        if tokens[i].kind == "punct" and tokens[i].text in CLAUSE_BREAKS and size(current) > budget * 0.5:
            parts.append(current)
            current = []
    if current:
        parts.append(current)
    out: list[list[int]] = []
    for part in parts:
        if size(part) <= budget:
            out.append(part)
            continue
        chunk: list[int] = []
        for i in part:
            if chunk and size(chunk + [i]) > budget:
                # Cut at the last word start in the chunk, so no word is split.
                cut = len(chunk)
                if word_starts:
                    for k in range(len(chunk) - 1, 0, -1):
                        if chunk[k] in word_starts:
                            cut = k
                            break
                out.append(chunk[:cut])
                chunk = chunk[cut:]
            chunk.append(i)
        if chunk:
            out.append(chunk)
    return out


def _spoken(token: Token) -> str:
    # The analysed traditional form: Google reads Hong Kong text best, and it
    # carries the corrections made for simplified input.
    return token.analysis or token.text


def _word_starts(analysis: Analysis) -> set[int]:
    return {w.start for w in analysis.words}


def plan_natural(analysis: Analysis) -> list[Piece]:
    tokens = analysis.tokens

    def text_of(indices: list[int]) -> str:
        return "".join(_spoken(tokens[i]) for i in indices).strip()

    def size(indices: list[int]) -> int:
        return len(text_of(indices).encode("utf-8"))

    pieces = []
    starts = _word_starts(analysis)
    for sentence, indices in _sentence_token_groups(analysis):
        for part in _split_long(tokens, indices, size, NATURAL_BUDGET_BYTES, starts):
            if _speakable(tokens, part):
                pieces.append(Piece(tokens=part, sentence=sentence, text=text_of(part)))
    return pieces


def _ssml_body(tokens: list[Token], indices: list[int]) -> tuple[str, dict[str, int]]:
    parts: list[str] = []
    marks: dict[str, int] = {}
    for i in indices:
        token = tokens[i]
        if token.kind in MARKED_KINDS:
            name = f"t{i}"
            marks[name] = i
            parts.append(f'<mark name="{name}"/>')
        parts.append(escape(_spoken(token)))
    return "".join(parts), marks


def plan_clear(analysis: Analysis) -> list[Piece]:
    """One sentence per request (split only if it overflows the SSML budget),
    so an edit re-synthesises just the sentences that changed."""
    tokens = analysis.tokens

    def size(indices: list[int]) -> int:
        return len(_ssml_body(tokens, indices)[0].encode("utf-8")) + 16

    pieces: list[Piece] = []
    starts = _word_starts(analysis)
    for sentence, indices in _sentence_token_groups(analysis):
        for part in _split_long(tokens, indices, size, SSML_BUDGET_BYTES, starts):
            body, marks = _ssml_body(tokens, part)
            pieces.append(Piece(tokens=part, sentence=sentence, ssml=f"<speak>{body}</speak>", marks=marks))
    return pieces


def sentence_ranges(count: int, bounds: dict[int, list[float]], total: float) -> list[tuple[float, float]]:
    """Start and end for every sentence; silent ones get a zero-length range
    at the right place so indices still line up."""
    ranges: list[tuple[float, float]] = []
    last_end = 0.0
    for index in range(count):
        if index in bounds:
            start, end = bounds[index]
            ranges.append((round(start, 3), round(end, 3)))
            last_end = end
        else:
            ranges.append((round(last_end, 3), round(last_end, 3)))
    return ranges


def refine_with_tokens(
    analysis: Analysis,
    ranges: list[tuple[float, float]],
    token_times: list[tuple[int, float]],
    total: float,
) -> list[tuple[float, float]]:
    """Start each sentence at its first spoken character rather than at the
    lead-in silence of its piece of audio."""
    first: dict[int, float] = {}
    for token, seconds in token_times:
        sentence = analysis.tokens[token].sentence
        if sentence not in first or seconds < first[sentence]:
            first[sentence] = seconds
    starts = [first.get(i, ranges[i][0]) for i in range(len(ranges))]
    refined = []
    for i, start in enumerate(starts):
        if ranges[i][0] == ranges[i][1]:
            # Nothing was spoken in this sentence (an emoji on its own line):
            # it keeps a zero-length range so it is never highlighted or
            # landed on.
            refined.append((round(start, 3), round(start, 3)))
            continue
        nxt = next((starts[k] for k in range(i + 1, len(starts)) if ranges[k][0] != ranges[k][1]), total)
        end = max(nxt, start)
        refined.append((round(start, 3), round(end, 3)))
    return refined
