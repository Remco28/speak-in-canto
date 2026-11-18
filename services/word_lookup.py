"""Turn a selected word into what the word panel shows.

The passage analysis has already decided which word the reader tapped and how
it is pronounced in this sentence. This module gathers every dictionary entry
for that word, merges duplicates, and ranks the readings so the one that fits
the sentence comes first.
"""

from __future__ import annotations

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
        reading.senses.sort(key=lambda s: is_low_value_sense(s.text))  # stable: useful senses first
    readings.sort(key=_reading_rank)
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


def _fold(text: str) -> str:
    return "".join(ch for ch in text.lower() if ch.isalnum())
