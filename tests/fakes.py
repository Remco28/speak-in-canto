"""Test doubles: a tiny dictionary, a fake Google voice, a fake Claude."""

from __future__ import annotations

import tempfile
from pathlib import Path

from app import Services
from services.google_voice import Voice
from services.lexicon import LexiconStore
from services.speech import PieceCache, SpeechService
from services.text_analysis import Analyzer
from services.translation_anthropic import SentenceTranslation, WordMeaning

ROOT = Path(__file__).resolve().parents[1]

CANTO = """\
# CC-Canto test sample
去 去 [qu4] {heoi3} /(adjective) passed away/
去 去 [qu4] {heoi3} /to go/to go to (a place)/ # adapted from cc-cedict
飲茶 饮茶 [yin3 cha2] {jam2 caa4} /(verb) drink tea/
蝦 虾 [xia1] {haa1} /(slang) 1. bully; 2. intimidate/
蝦 虾 [xia1] {haa1} /shrimp/prawn/to bully/ # adapted from cc-cedict
會 会 [hui4] {wui5} /can/to be possible/will/ # adapted from cc-cedict
會 会 [hui4] {wui2} /meeting/club/ # adapted from cc-cedict
"""

CEDICT = """\
# CC-CEDICT test sample
去飲 去饮 [qu4 yin3] /attending a wedding banquet (slang)/
飲 饮 [yin3] /to drink/
蝦 虾 [ha2] /used in 蝦蟆|虾蟆[ha2 ma5]/
蝦 虾 [xia1] /shrimp/prawn/
原 原 [Yuan2] /surname Yuan/
原 原 [yuan2] /former/original/
蝦餃 虾饺 [xia1 jiao3] /prawn dumplings/
我哋 我哋 [wo3 di4] /we/us/
銀行 银行 [yin2 hang2] /bank/CL:家[jia1],個|个[ge4]/
叢 丛 [cong2] /cluster/thicket/
"""

READINGS = """\
蝦餃 虾饺 [xia1 jiao3] {haa1 gaau2}
銀行 银行 [yin2 hang2] {ngan4 hong4}
"""

WORDSHK = (
    ',,"--- Generated for tests - ALL RIGHTS RESERVED"\n'
    'id,headword,entry,variants,review,published\n'
    '1,飲茶:jam2 caa4,"(pos:動詞)\n<explanation>\nyue:去茶樓食點心\neng:to go yumcha; to have dim sum\n<eg>\n'
    'yue:我哋去飲茶。 (ngo5 dei6 heoi3 jam2 caa4.)\neng:Let\'s go for dim sum.",,OK,已公開\n'
    '2,蝦:haa1,"(pos:名詞)\nyue:海鮮\neng:shrimp; prawn",,OK,已公開\n'
    '3,秘密:bei3 mat6,"(pos:名詞)\nyue:秘密\neng:secret",,OK,未公開\n'
)


def write_dictionary(directory: Path) -> dict[str, Path]:
    files = {
        "canto": directory / "cc-canto.u8",
        "cedict": directory / "cc-cedict.u8",
        "readings": directory / "cc-cedict-canto-readings.u8",
        "wordshk": directory / "wordshk.csv",
    }
    files["canto"].write_text(CANTO, encoding="utf-8")
    files["cedict"].write_text(CEDICT, encoding="utf-8")
    files["readings"].write_text(READINGS, encoding="utf-8")
    files["wordshk"].write_text(WORDSHK, encoding="utf-8")
    return files


class FakeVoice:
    """Each synthesised character costs 0.25 s of 'audio' (4 bytes per char)."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, float]] = []

    @staticmethod
    def configured() -> bool:
        return True

    def voices(self) -> list[Voice]:
        return [
            Voice("yue-HK-Chirp3-HD-Achernar", "Achernar", "female", "natural"),
            Voice("yue-HK-Standard-A", "Clear A", "female", "clear"),
        ]

    def find(self, voice_id: str) -> Voice | None:
        return next((v for v in self.voices() if v.id == voice_id), None)

    def synthesize_ssml(self, ssml: str, voice: str, speed: float):
        import re

        self.calls.append(("ssml", ssml, speed))
        marks = re.findall(r'<mark name="([^"]+)"/>', ssml)
        return b"x" * 4 * max(1, len(marks)), [(name, 0.1 + 0.25 * i) for i, name in enumerate(marks)]

    def synthesize_text(self, text: str, voice: str, speed: float) -> bytes:
        self.calls.append(("text", text, speed))
        return b"x" * 4 * max(1, len(text))


def fake_duration(audio: bytes) -> float:
    return len(audio) / 16.0


class FakeTranslator:
    configured = True

    def __init__(self) -> None:
        self.calls = []

    def translate_sentences(self, sentences):
        self.calls.append(("translate", sentences))
        return SentenceTranslation(sentences=[f"EN:{s}" for s in sentences], model="claude-sonnet-5-5")

    def meaning_in_context(self, sentence, word, jyutping="", senses=None, occurrence=0, total=0):
        self.calls.append(("meaning", sentence, word, jyutping, senses))
        return WordMeaning(meaning=f"meaning of {word}", sense=2 if senses and len(senses) > 1 else 0, sure=True, spoken="")


def fake_services(directory: Path | None = None) -> Services:
    directory = directory or Path(tempfile.mkdtemp(prefix="canto-test-"))
    files = write_dictionary(directory)
    voice = FakeVoice()
    translator = FakeTranslator()
    lexicon = LexiconStore(files["cedict"], files["canto"], files["readings"], files["wordshk"])
    services = Services(
        analyzer=Analyzer(
            segmenter_words=directory / "missing-segmenter.txt",  # jieba's own list
            overrides_path=ROOT / "data" / "overrides.tsv",
            cache_dir=directory / "cache",
            lexicon_provider=lexicon.ready,
        ),
        lexicon=lexicon,
        voice=voice,
        speech=SpeechService(voice, PieceCache(directory / "speech"), duration=fake_duration, max_workers=2),
        config={},
    )
    services.translator = lambda: translator  # type: ignore[method-assign]
    services.fake_translator = translator  # type: ignore[attr-defined]
    return services
