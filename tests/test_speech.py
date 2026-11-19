from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from services.speech import PieceCache, SpeechError, SpeechService, plan_clear, plan_natural
from services.text_analysis import Analyzer
from tests.fakes import ROOT, FakeVoice, fake_duration


class SpeechTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.analyzer = Analyzer(
            segmenter_words=Path(cls.tmp.name) / "none.txt",
            overrides_path=ROOT / "data" / "overrides.tsv",
            cache_dir=Path(cls.tmp.name) / "cache",
        )

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.voice = FakeVoice()
        self.service = SpeechService(
            self.voice, PieceCache(Path(tempfile.mkdtemp(dir=self.tmp.name))), duration=fake_duration, max_workers=2,
        )

    def test_clear_voices_mark_each_character_and_each_latin_word_once(self):
        analysis = self.analyzer.analyze("帶iPad，B12。")
        pieces = plan_clear(analysis)
        self.assertEqual(len(pieces), 1)
        self.assertEqual(pieces[0].ssml.count("<mark"), 3)  # 帶, iPad, B12
        self.assertIn("iPad", pieces[0].ssml)

    def test_natural_voices_speak_one_sentence_per_request_and_skip_silent_ones(self):
        analysis = self.analyzer.analyze("飲茶OK？\n👍🏻\n好呀！")
        pieces = plan_natural(analysis)
        self.assertEqual([p.text for p in pieces], ["飲茶OK？", "好呀！"])
        self.assertEqual([p.sentence for p in pieces], [0, 2])

    def test_long_sentences_split_at_commas(self):
        analysis = self.analyzer.analyze("，".join(["今日天氣好好"] * 30) + "。")
        pieces = plan_natural(analysis)
        self.assertGreater(len(pieces), 1)
        self.assertTrue(all(len(p.text.encode()) <= 330 for p in pieces))
        self.assertEqual({p.sentence for p in pieces}, {0})

    def test_natural_timing_comes_from_measured_audio(self):
        analysis = self.analyzer.analyze("你好。飲茶啦！")
        result = self.service.speak(analysis, "yue-HK-Chirp3-HD-Achernar", "natural", 1.0)
        self.assertEqual(result.sync, "sentence")
        self.assertEqual(result.token_times, [])
        # "你好。" is 3 chars -> 12 bytes -> 0.75 s; "飲茶啦！" 4 chars -> 1.0 s
        self.assertEqual(result.sentence_times, [(0.0, 0.75), (0.75, 1.75)])
        self.assertAlmostEqual(result.duration, 1.75)

    def test_clear_timing_offsets_each_piece_by_the_length_before_it(self):
        analysis = self.analyzer.analyze("你好。飲茶啦！")
        result = self.service.speak(analysis, "yue-HK-Standard-A", "clear", 1.0)
        self.assertEqual(result.sync, "character")
        times = dict(result.token_times)
        first_of_second = next(i for i, t in enumerate(analysis.tokens) if t.text == "飲")
        # piece one: 2 marks -> 8 bytes -> 0.5 s, so the second piece starts at 0.5
        self.assertAlmostEqual(times[first_of_second], 0.5 + 0.1)
        self.assertEqual(result.sentence_times[1][0], 0.6)

    def test_a_silent_line_gets_a_zero_length_range_with_clear_voices(self):
        analysis = self.analyzer.analyze("好呀！\n👍\n聽日見！")
        result = self.service.speak(analysis, "yue-HK-Standard-A", "clear", 1.0)
        start, end = result.sentence_times[1]
        self.assertEqual(start, end)

    def test_pieces_are_cached(self):
        analysis = self.analyzer.analyze("你好。")
        self.service.speak(analysis, "yue-HK-Standard-A", "clear", 1.0)
        calls = len(self.voice.calls)
        self.service.speak(analysis, "yue-HK-Standard-A", "clear", 1.0)
        self.assertEqual(len(self.voice.calls), calls)
        self.service.speak(analysis, "yue-HK-Standard-A", "clear", 1.2)
        self.assertEqual(len(self.voice.calls), calls + 1)

    def test_an_edit_only_resynthesises_changed_sentences(self):
        self.service.speak(self.analyzer.analyze("你好。飲茶啦！"), "yue-HK-Chirp3-HD-Achernar", "natural", 1.0)
        calls = len(self.voice.calls)
        self.service.speak(self.analyzer.analyze("你好。食飯啦！"), "yue-HK-Chirp3-HD-Achernar", "natural", 1.0)
        self.assertEqual(len(self.voice.calls), calls + 1)

    def test_nothing_to_say(self):
        with self.assertRaises(SpeechError):
            self.service.speak(self.analyzer.analyze("👍🏻"), "yue-HK-Standard-A", "clear", 1.0)

    def test_aligner_gives_natural_voices_character_timing(self):
        service = SpeechService(
            self.voice, PieceCache(Path(tempfile.mkdtemp(dir=self.tmp.name))), duration=fake_duration,
            aligner=lambda audio, chars: [0.05 * i for i in range(len(chars))],
        )
        result = service.speak(self.analyzer.analyze("你好。"), "yue-HK-Chirp3-HD-Achernar", "natural", 1.0)
        self.assertEqual(result.sync, "character")
        self.assertEqual(len(result.token_times), 3)


if __name__ == "__main__":
    unittest.main()
