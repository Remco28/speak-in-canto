"""Turn a selected word into what the word panel shows.

The passage analysis has already decided which word the reader tapped and how
it is pronounced in this sentence. This module gathers every dictionary entry
for that word, merges duplicates, and ranks the readings so the one that fits
the sentence comes first.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from services.lexicon import Entry, Example, Lexicon, is_low_value_sense


@dataclass(slots=True)
class Sense:
    text: str
    source: str
    part_of_speech: str = ""
    example: Example | None = None


@dataclass(slots=True)
class Reading:
    jyutping: str
    senses: list[Sense]
    sources: list[str]
    matches_context: bool
    cantonese_specific: bool
    proper_noun: bool


def readings_for(lexicon: Lexicon, word: str, context_jyutping: str = "") -> list[Reading]:
    """All readings of `word`, best first, each with its senses in order."""
    groups: dict[str, Reading] = {}
    order: list[str] = []
    context = _normalize(context_jyutping)

    for entry in _ordered_entries(lexicon.entries(word)):
        key = entry.jyutping or "?"
        reading = groups.get(key)
        if reading is None:
            reading = Reading(
                jyutping=entry.jyutping,
                senses=[],
                sources=[],
                matches_context=bool(context) and _normalize(entry.jyutping) == context,
                cantonese_specific=False,
                proper_noun=True,
            )
            groups[key] = reading
            order.append(key)
        seen = {_fold(s.text) for s in reading.senses}
        for index, text in enumerate(entry.senses):
            if _fold(text) in seen:
                continue
            seen.add(_fold(text))
            example = entry.examples[index] if index < len(entry.examples) else None
            reading.senses.append(Sense(text=text, source=entry.source, part_of_speech=entry.part_of_speech, example=example))
        if entry.source not in reading.sources:
            reading.sources.append(entry.source)
        reading.cantonese_specific = reading.cantonese_specific or entry.cantonese_specific
        reading.proper_noun = reading.proper_noun and entry.proper_noun

    # An entry without Jyutping that repeats senses already shown under a
    # reading adds nothing; fold it away.
    if "?" in groups and len(groups) > 1:
        unknown = groups["?"]
        known_senses = {_fold(s.text) for k, r in groups.items() if k != "?" for s in r.senses}
        unknown.senses = [s for s in unknown.senses if _fold(s.text) not in known_senses]
        if not unknown.senses:
            del groups["?"]
            order.remove("?")

    readings = [groups[k] for k in order]
    for reading in readings:
        reading.senses = _drop_subsumed(reading.senses)
    for reading in readings:
        reading.senses.sort(key=lambda s: is_low_value_sense(s.text))  # stable: useful senses first
    readings.sort(key=_reading_rank)
    return readings


_VARIANT_RE = re.compile(r"^(?:old |archaic |japanese )?variant of ([\u3400-\u9fff\uf900-\ufaff]+)")


def follow_variants(lexicon: Lexicon, readings: list[Reading]) -> list[Reading]:
    """A reading whose only senses are "variant of 著" gains 著's senses, so
    the panel never stops at a cross-reference."""
    for reading in readings:
        if any(not is_low_value_sense(s.text) for s in reading.senses):
            continue
        for sense in list(reading.senses):
            match = _VARIANT_RE.match(sense.text.lower())
            if not match:
                continue
            target = readings_for(lexicon, match.group(1), reading.jyutping)
            if target:
                best = target[0]
                reading.senses.extend(
                    Sense(text=f"{t.text} (as {match.group(1)})", source=t.source, part_of_speech=t.part_of_speech, example=t.example)
                    for t in best.senses[:4]
                )
                if not reading.jyutping:
                    reading.jyutping = best.jyutping
            break
    return readings


def _ordered_entries(entries: list[Entry]) -> list[Entry]:
    # General senses first (CC-Canto's adapted entries carry Jyutping, then
    # CC-CEDICT), then CC-Canto's own additions, which are mostly slang and
    # narrower uses. The reading that fits the sentence is chosen separately.
    def rank(entry: Entry) -> int:
        if entry.source == "words.hk":
            return 0
        if entry.source == "cc-canto" and not entry.cantonese_specific:
            return 1
        if entry.source == "cc-cedict":
            return 2
        return 3

    return sorted(entries, key=rank)


def _reading_rank(reading: Reading) -> tuple:
    useful = [s for s in reading.senses if not is_low_value_sense(s.text)]
    return (
        not reading.matches_context,
        reading.proper_noun,
        not useful,
        not reading.jyutping,
        -len(useful),
    )


def _normalize(jyutping: str) -> str:
    return " ".join((jyutping or "").lower().split())


_LABEL_RE = re.compile(r"^\((?:verb|noun|adjective|adverb|classifier|particle|interjection|pronoun|cantonese|slang|colloquial)\)\s*", re.I)


def _drop_subsumed(senses: list[Sense]) -> list[Sense]:
    """'handleless cup' adds nothing next to 'handleless cup; goblet'."""
    parts = [{_fold(p) for p in re.split(r"[;；]", s.text)} for s in senses]
    keep = []
    for i, sense in enumerate(senses):
        mine = _fold(sense.text)
        # Drop a sense only if it is a whole item of a longer sense's list.
        if mine and any(j != i and len(parts[j]) > 1 and mine in parts[j] for j in range(len(senses))):
            continue
        keep.append(sense)
    return keep


def _fold(text: str) -> str:
    """A key for spotting the same sense said twice: '(verb) drink tea' and
    'to drink tea' fold to the same thing."""
    text = _LABEL_RE.sub("", text.lower()).strip()
    if text.startswith("to "):
        text = text[3:]
    return "".join(ch for ch in text if ch.isalnum())
