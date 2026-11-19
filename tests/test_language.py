from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from services.lexicon import clean_sense, load_lexicon, normalize_jyutping, parse_wordshk_entry
from services.text_analysis import Analyzer, lookup_forms, normalize, number_jyutping, tokenize
from services.word_lookup import readings_for
from tests.fakes import ROOT, write_dictionary

DATA = ROOT / "data" / "dictionaries"
SEGMENTER = DATA / "segmenter-words.txt"
HAS_DATA = (DATA / "cc-cedict.u8").exists() and (DATA / "cc-canto.u8").exists()


def analyzer(directory: Path) -> Analyzer:
    """The real dictionary when it is installed (the app always has it)."""
    provider = None
    if HAS_DATA:
        from services.lexicon import LexiconStore

        store = LexiconStore(
            DATA / "cc-cedict.u8", DATA / "cc-canto.u8", DATA / "cc-cedict-canto-readings.u8",
            DATA / "wordshk.csv", cache_dir=ROOT / "instance" / "cache" / "lexicon",
        )
        provider = store.ready
    return Analyzer(segmenter_words=SEGMENTER, overrides_path=ROOT / "data" / "overrides.tsv", cache_dir=directory / "cache", lexicon_provider=provider)


class TokenizeTests(unittest.TestCase):
    def test_kinds_and_runs(self):
        tokens = tokenize("飲茶OK？\n帶iPad 2.5mg 👍🏻")
        self.assertEqual(
            [(t.text, t.kind) for t in tokens],
            [
                ("飲", "han"), ("茶", "han"), ("OK", "latin"), ("？", "punct"), ("\n", "newline"),
                ("帶", "han"), ("iPad", "latin"), (" ", "space"), ("2.5mg", "latin"), (" ", "space"), ("👍🏻", "other"),
            ],
        )

    def test_quantities_times_and_clusters_stay_whole(self):
        texts = [t.text for t in tokenize("1,000克 3:30 180°C ３．５ café 🇭🇰 1️⃣ Wi-Fi 15-20") if t.kind != "space"]
        self.assertEqual(texts, ["1,000", "克", "3:30", "180°C", "３．５", "café", "🇭🇰", "1️⃣", "Wi-Fi", "15-20"])

    def test_recipe_and_chat_notation(self):
        texts = [t.text for t in tokenize("加1/2茶匙 減至-5°C HK$29.90 3，5 @May 15-20") if t.kind not in ("space", "han")]
        self.assertEqual(texts, ["1/2", "-5°C", "HK$29.90", "3", "，", "5", "@May", "15-20"])

    def test_numbers_are_read_in_cantonese(self):
        self.assertEqual(number_jyutping("25"), "ji6 sap6 ng5")
        self.assertEqual(number_jyutping("12"), "sap6 ji6")
        self.assertEqual(number_jyutping("2", before_measure=True), "loeng5")
        self.assertEqual(number_jyutping("105"), "jat1 baak3 ling4 ng5")
        self.assertEqual(number_jyutping("2.5"), "ji6 dim2 ng5")
        self.assertEqual(number_jyutping("1,000"), "jat1 cin1")
        self.assertEqual(number_jyutping("abc"), "")
        self.assertEqual(number_jyutping("10,000"), "jat1 maan6")
        self.assertEqual(number_jyutping("25000"), "ji6 maan6 ng5 cin1")
        self.assertEqual(number_jyutping("2026", year=True), "ji6 ling4 ji6 luk6")
        self.assertEqual(number_jyutping("1/2"), "ji6 fan6 zi1 jat1")
        self.assertEqual(number_jyutping("30%"), "baak3 fan6 zi1 saam1 sap6")
        self.assertEqual(number_jyutping("3:30"), "saam1 dim2 saam1 sap6 fan1")
        self.assertEqual(number_jyutping("180°C"), "jat1 baak3 baat3 sap6 dou6")
        self.assertEqual(number_jyutping("-5°C"), "fu6 ng5 dou6")


    def test_offsets_point_into_the_text(self):
        text = "我哋 OK，好呀"
        for token in tokenize(text):
            self.assertEqual(text[token.start:token.start + len(token.text)], token.text)

    def test_normalize_collapses_blank_lines_and_crlf(self):
        self.assertEqual(normalize("  一\r\n\r\n\r\n二  \n"), "一\n\n二")


class AnalyzerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.analyzer = analyzer(Path(cls.tmp.name))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def jyutping(self, text):
        analysis = self.analyzer.analyze(text)
        return " ".join(t.jyutping for t in analysis.tokens if t.kind == "han")

    def test_jyutping_follows_context(self):
        self.assertEqual(self.jyutping("長者"), "zoeng2 ze2")
        self.assertEqual(self.jyutping("長期"), "coeng4 kei4")
        self.assertEqual(self.jyutping("我哋"), "ngo5 dei6")
        self.assertEqual(self.jyutping("行路去銀行"), "haang4 lou6 heoi3 ngan4 hong4")
        self.assertEqual(self.jyutping("我會去開會"), "ngo5 wui5 heoi3 hoi1 wui2")

    def test_override_list_fixes_the_ginseng_label(self):
        self.assertIn("sam1", self.jyutping("枝參段"))

    def test_simplified_is_read_through_traditional_and_shown_as_pasted(self):
        analysis = self.analyzer.analyze("原丛圆粒短粒枝参段/剪口")
        self.assertEqual(analysis.script, "simplified")
        tokens = [t for t in analysis.tokens if t.kind == "han"]
        self.assertEqual(tokens[1].text, "丛")
        self.assertEqual(tokens[1].analysis, "叢")
        self.assertTrue(all(t.jyutping for t in tokens))

    def test_traditional_text_is_left_alone(self):
        analysis = self.analyzer.analyze("市區最低氣溫會降至大約十二度")
        self.assertEqual(analysis.script, "traditional")
        self.assertTrue(all(t.analysis == t.text for t in analysis.tokens if t.kind == "han"))

    def test_sentences_split_on_end_punctuation_and_lines(self):
        analysis = self.analyzer.analyze("阿媽：飲茶OK？\n細佬：好呀！👍🏻\n記得「早啲」。好。")
        sentences = ["".join(t.text for t in analysis.tokens[a:b]) for a, b in analysis.sentences]
        self.assertEqual(sentences, ["阿媽：飲茶OK？", "細佬：好呀！👍🏻", "記得「早啲」。", "好。"])

    def test_dates_and_years_in_context(self):
        analysis = self.analyzer.analyze("2026年2月2日")
        readings = [t.jyutping for t in analysis.tokens if t.kind == "num"]
        self.assertEqual(readings, ["ji6 ling4 ji6 luk6", "ji6", "ji6"])

    def test_yes_no_questions(self):
        for text, word in (("去唔去呀？", "去唔去"), ("行唔行呀？", "行唔行"), ("你想唔想食呀？", "想唔想"), ("食唔食飯呀？", "食唔食")):
            analysis = self.analyzer.analyze(text)
            words = ["".join(t.text for t in analysis.tokens[w.start:w.end]) for w in analysis.words]
            self.assertIn(word, words, text)

    def test_context_readings_across_words(self):
        self.assertIn("gaau3", self.jyutping("我瞓咗覺"))
        self.assertTrue(self.jyutping("最後一行").endswith("hong4"))

    def test_an_ellipsis_inside_a_sentence_does_not_end_it(self):
        analysis = self.analyzer.analyze("等我…就嚟到。")
        self.assertEqual(len(analysis.sentences), 1)

    def test_spoken_readings_beat_literary_ones(self):
        from services.text_analysis import _colloquial_pair
        self.assertTrue(_colloquial_pair("haang4 lou6", "hang4 lou6"))
        self.assertFalse(_colloquial_pair("haang4 lou6", "hong4 lou6"))

    def test_titles_do_not_end_sentences(self):
        analysis = self.analyzer.analyze("Dr. Lee 到咗。")
        self.assertEqual(len(analysis.sentences), 1)

    def test_a_plain_period_ends_a_chat_sentence_but_not_a_number(self):
        analysis = self.analyzer.analyze("我去啦.你呢？食2.5粒。")
        sentences = ["".join(t.text for t in analysis.tokens[a:b]) for a, b in analysis.sentences]
        self.assertEqual(sentences, ["我去啦.", "你呢？", "食2.5粒。"])

    def test_words_do_not_borrow_readings_across_a_boundary(self):
        self.assertEqual(self.jyutping("我會長高"), "ngo5 wui5 zoeng2 gou1")

    @unittest.skipUnless(HAS_DATA, "dictionary data not installed")
    def test_short_simplified_text_still_converts(self):
        for text, expected in (("这里", "這裏"), ("几点", "幾點")):
            analysis = self.analyzer.analyze(text)
            got = "".join(t.analysis for t in analysis.tokens)
            self.assertIn(got, (expected, expected.replace("裏", "裡")), text)

    def test_cantonese_characters_that_look_simplified_are_left_alone(self):
        for text, char in (("佢過嚟睇吓", "吓"), ("佢食晒喇", "晒"), ("郁手", "郁")):
            analysis = self.analyzer.analyze(text)
            self.assertEqual(analysis.script, "traditional", text)
            self.assertIn(char, [t.analysis for t in analysis.tokens])

    @unittest.skipUnless(HAS_DATA, "dictionary data not installed")
    def test_mixed_text_converts_by_word(self):
        analysis = self.analyzer.analyze("我個頭发未乾")
        self.assertEqual("".join(t.analysis for t in analysis.tokens), "我個頭髮未乾")

    @unittest.skipUnless(HAS_DATA, "dictionary data not installed")
    def test_words_split_on_standard_spellings(self):
        analysis = self.analyzer.analyze("我想买方便面")
        words = ["".join(t.text for t in analysis.tokens[w.start:w.end]) for w in analysis.words]
        self.assertIn("方便面", words)

    @unittest.skipUnless(HAS_DATA, "dictionary data not installed")
    def test_a_lone_simplified_character_in_traditional_text_is_converted(self):
        analysis = self.analyzer.analyze("呢個係頭发")
        self.assertEqual(analysis.tokens[-1].analysis, "髮")

    def test_numbers_merge_into_one_word(self):
        analysis = self.analyzer.analyze("大約十二度")
        words = ["".join(t.text for t in analysis.tokens[w.start:w.end]) for w in analysis.words]
        self.assertTrue(any(w.startswith("十二") for w in words), words)

    @unittest.skipUnless(SEGMENTER.exists(), "dictionary data not installed")
    def test_words_split_where_a_reader_expects(self):
        analysis = self.analyzer.analyze("我哋今晚去飲茶")
        words = ["".join(t.text for t in analysis.tokens[w.start:w.end]) for w in analysis.words]
        self.assertEqual(words, ["我哋", "今晚", "去", "飲茶"])

    def test_every_han_token_belongs_to_a_word(self):
        analysis = self.analyzer.analyze("我哋今晚去飲茶，你要唔要一齊嚟呀？")
        for token in analysis.tokens:
            if token.kind == "han":
                self.assertIsNotNone(token.word)

    def test_results_are_cached_by_text(self):
        first = self.analyzer.analyze("你好")
        self.assertIs(first, self.analyzer.analyze("你好"))

    def test_lookup_forms_include_standard_spellings(self):
        self.assertIn("麵粉", lookup_forms("麪粉"))


class LexiconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        files = write_dictionary(Path(cls.tmp.name))
        cls.lexicon = load_lexicon(files["cedict"], files["canto"], files["readings"], files["wordshk"])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_lines_with_trailing_comments_are_kept(self):
        senses = [s for e in self.lexicon.entries("去") for s in e.senses]
        self.assertIn("to go", senses)

    def test_cedict_entries_get_jyutping_from_the_readings_file(self):
        entry = self.lexicon.entries("蝦餃")[0]
        self.assertEqual(entry.jyutping, "haa1 gaau2")

    def test_mandarin_pinyin_is_removed_from_senses(self):
        senses = [s for e in self.lexicon.entries("蝦") for s in e.senses]
        self.assertIn("used in 蝦蟆", senses)
        self.assertFalse(any("[" in s for s in senses))
        bank = [s for e in self.lexicon.entries("銀行") for s in e.senses]
        self.assertIn("measure word: 家,個", bank)

    def test_wordshk_only_published_entries(self):
        self.assertTrue(any(e.source == "words.hk" for e in self.lexicon.entries("飲茶")))
        self.assertFalse(self.lexicon.has("秘密"))

    def test_wordshk_entry_parsing(self):
        pos, senses = parse_wordshk_entry(
            "(pos:動詞)\n<explanation>\nyue:去\neng:to go\n<eg>\nyue:去咗。 (heoi3 zo2.)\neng:Gone.\n----\n"
            "<explanation>\nyue:除\neng:to remove #something"
        )
        self.assertEqual(pos, "verb")
        self.assertEqual([s for s, _ in senses], ["to go", "to remove something"])
        self.assertEqual(senses[0][1].jyutping, "heoi3 zo2.")
        self.assertIsNone(senses[1][1])

    def test_simplified_index(self):
        self.assertIn("叢", self.lexicon.traditional_forms("丛"))

    def test_helpers(self):
        self.assertEqual(normalize_jyutping("Haa1  Gaau2"), "haa1 gaau2")
        self.assertEqual(normalize_jyutping("ha ma"), "")
        self.assertEqual(clean_sense("CL:個|个[ge4]"), "measure word: 個")
        self.assertEqual(clean_sense("Taiwan pr. [le4 se4]"), "")
        self.assertEqual(clean_sense("rubbish, Taiwan pr. [le4 se4]"), "rubbish")


class WordLookupTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        files = write_dictionary(Path(cls.tmp.name))
        cls.lexicon = load_lexicon(files["cedict"], files["canto"], files["readings"], files["wordshk"])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_reading_that_fits_the_sentence_comes_first(self):
        self.assertEqual(readings_for(self.lexicon, "會", "wui2")[0].senses[0].text, "meeting")
        self.assertEqual(readings_for(self.lexicon, "會", "wui5")[0].senses[0].text, "can")

    def test_general_senses_before_slang(self):
        senses = [s.text for s in readings_for(self.lexicon, "去", "heoi3")[0].senses]
        self.assertLess(senses.index("to go"), senses.index("(adjective) passed away"))

    def test_wordshk_senses_lead_and_carry_examples(self):
        first = readings_for(self.lexicon, "飲茶", "jam2 caa4")[0].senses[0]
        self.assertEqual(first.source, "words.hk")
        self.assertEqual(first.example.english, "Let's go for dim sum.")

    def test_surnames_sink(self):
        readings = readings_for(self.lexicon, "原")
        self.assertEqual(readings[0].senses[0].text, "former")

    def test_duplicate_senses_merge(self):
        senses = [s.text.lower() for r in readings_for(self.lexicon, "蝦", "haa1") for s in r.senses]
        self.assertEqual(sum("shrimp" in s for s in senses), 1)


if __name__ == "__main__":
    unittest.main()
