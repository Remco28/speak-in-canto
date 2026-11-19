from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from app import create_app
from tests.fakes import fake_services

PASSAGE = "我哋今晚去飲茶，你要唔要一齊嚟呀？\n好呀！"


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="canto-api-"))
        os.environ["TEMP_AUDIO_DIR"] = "static/temp_audio_test"
        self.services = fake_services(self.tmp)
        self.app = create_app(self.services)
        self.app.config.update(TESTING=True, MAX_INPUT_CHARS=200, MAX_TRANSLATION_INPUT_CHARS=200)
        self.client = self.app.test_client()

    def tearDown(self):
        os.environ.pop("TEMP_AUDIO_DIR", None)
        shutil.rmtree(self.tmp, ignore_errors=True)
        shutil.rmtree(Path(self.app.root_path) / "static" / "temp_audio_test", ignore_errors=True)

    def post(self, url, body):
        return self.client.post(url, json=body)

    def word_span(self, text, word):
        data = self.post("/api/passage", {"text": text}).get_json()
        joined = [t["t"] for t in data["tokens"]]
        start = "".join(joined).index(word)
        # tokens here are single characters, so offsets match token indices
        return start, start + len(word)

    def test_index_page(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Paste a passage", response.data)

    def test_status(self):
        data = self.client.get("/api/status").get_json()
        self.assertTrue(data["dictionary"]["available"])
        self.assertTrue(data["speech"]["configured"])

    def test_voices_grouped(self):
        data = self.client.get("/api/voices").get_json()
        self.assertEqual([g["id"] for g in data["groups"]], ["clear", "natural"])
        self.assertEqual(data["groups"][0]["voices"][0]["name"], "A")
        self.assertEqual(data["default"], "yue-HK-Chirp3-HD-Achernar")

    def test_passage(self):
        data = self.post("/api/passage", {"text": PASSAGE}).get_json()
        self.assertEqual(data["text"], PASSAGE)
        self.assertEqual(len(data["sentences"]), 2)
        self.assertEqual(data["tokens"][0], {"t": "我", "k": "han", "jp": "ngo5", "s": 0, "w": 0})

    def test_passage_errors(self):
        self.assertEqual(self.post("/api/passage", {"text": "  "}).status_code, 400)
        response = self.post("/api/passage", {"text": "好" * 201})
        self.assertEqual(response.status_code, 413)
        self.assertIn("200", response.get_json()["error"])

    def test_speech(self):
        data = self.post("/api/speech", {"text": PASSAGE, "voice": "yue-HK-Standard-A", "speed": 1.0}).get_json()
        self.assertEqual(data["sync"], "character")
        self.assertTrue(data["audio_url"].startswith("/static/temp_audio_test/"))
        self.assertEqual(len(data["sentence_times"]), 2)
        self.assertTrue(data["download_name"].endswith("-clear-a-1.0x.mp3"))
        again = self.post("/api/speech", {"text": PASSAGE, "voice": "yue-HK-Standard-A", "speed": 1.0}).get_json()
        self.assertEqual(again, data)

    def test_speech_unknown_voice(self):
        response = self.post("/api/speech", {"text": PASSAGE, "voice": "nope"})
        self.assertEqual(response.status_code, 400)

    def test_word_lookup_in_context(self):
        start, end = self.word_span(PASSAGE, "飲茶")
        data = self.post("/api/word", {"text": PASSAGE, "start": start, "end": end}).get_json()
        self.assertEqual(data["written"], "飲茶")
        self.assertEqual(data["jyutping"], "jam2 caa4")
        self.assertEqual(data["readings"][0]["senses"][0]["source"], "words.hk")
        others = [o["written"] for o in data["others"]]
        self.assertIn("去飲", others)
        self.assertIn("飲", others)

    def test_word_lookup_simplified(self):
        text = "原丛圆粒"
        data = self.post("/api/word", {"text": text, "start": 1, "end": 2}).get_json()
        self.assertEqual(data["written"], "丛")
        self.assertEqual(data["traditional"], "叢")
        self.assertEqual(data["readings"][0]["senses"][0]["text"], "cluster")

    def test_word_not_in_dictionary_lists_its_characters(self):
        data = self.post("/api/word", {"text": "原丛", "start": 0, "end": 2}).get_json()
        self.assertEqual(data["readings"], [])
        self.assertEqual([p["written"] for p in data["parts"]], ["原", "丛"])
        self.assertEqual(data["parts"][1]["senses"][0], "cluster")

    def test_word_span_errors(self):
        self.assertEqual(self.post("/api/word", {"text": PASSAGE, "start": 5, "end": 5}).status_code, 400)
        self.assertEqual(self.post("/api/word", {"text": PASSAGE, "start": "x", "end": 2}).status_code, 400)

    def test_word_meaning_is_cached(self):
        start, end = self.word_span(PASSAGE, "飲茶")
        self.services.lexicon.get()
        first = self.post("/api/word/meaning", {"text": PASSAGE, "start": start, "end": end}).get_json()
        self.assertEqual(first["meaning"], "meaning of 飲茶")
        self.assertEqual(first["sense"], 2)
        self.assertTrue(first["sense_text"])
        self.post("/api/word/meaning", {"text": PASSAGE, "start": start, "end": end})
        calls = [c for c in self.services.fake_translator.calls if c[0] == "meaning"]
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], "我哋今晚去飲茶，你要唔要一齊嚟呀？")

    def test_word_speak_uses_the_reading_in_context_for_clear_voices(self):
        start, end = self.word_span("我會去開會", "會")
        self.post("/api/word/speak", {"text": "我會去開會", "start": start, "end": end, "voice": "yue-HK-Standard-A"})
        ssml = self.services.voice.calls[-1][1]
        self.assertIn('ph="wui5"', ssml)

    def test_word_speak_falls_back_to_a_clear_voice_for_ambiguous_characters(self):
        start, end = self.word_span("我會去開會", "會")
        self.post("/api/word/speak", {"text": "我會去開會", "start": start, "end": end, "voice": "yue-HK-Chirp3-HD-Achernar"})
        kind, body, _ = self.services.voice.calls[-1]
        self.assertEqual(kind, "ssml")
        self.assertIn('ph="wui5"', body)

    def test_word_speak_keeps_the_natural_voice_for_unambiguous_words(self):
        start, end = self.word_span(PASSAGE, "飲茶")
        self.post("/api/word/speak", {"text": PASSAGE, "start": start, "end": end, "voice": "yue-HK-Chirp3-HD-Achernar"})
        self.assertEqual(self.services.voice.calls[-1][:2], ("text", "飲茶"))

    def test_english_by_sentence(self):
        data = self.post("/api/english", {"text": PASSAGE}).get_json()
        self.assertEqual(data["sentences"], ["EN:我哋今晚去飲茶，你要唔要一齊嚟呀？", "EN:好呀！"])
        self.post("/api/english", {"text": PASSAGE})
        calls = [c for c in self.services.fake_translator.calls if c[0] == "translate"]
        self.assertEqual(len(calls), 1)

    def test_say_an_example(self):
        data = self.post("/api/say", {"text": "我哋去飲茶。", "voice": "yue-HK-Standard-A"}).get_json()
        self.assertIn("audio_url", data)
        self.assertEqual(self.post("/api/say", {"text": "好" * 121, "voice": "yue-HK-Standard-A"}).status_code, 413)

    def test_status_reports_missing_word_list(self):
        data = self.client.get("/api/status").get_json()["dictionary"]
        self.assertTrue(data["available"])
        self.assertFalse(data["complete"])
        self.assertIn("missing-segmenter.txt", data["message"])

    def test_voice_sample_is_cached(self):
        first = self.post("/api/voices/sample", {"voice": "yue-HK-Chirp3-HD-Achernar"}).get_json()
        calls = len(self.services.voice.calls)
        second = self.post("/api/voices/sample", {"voice": "yue-HK-Chirp3-HD-Achernar"}).get_json()
        self.assertEqual(first, second)
        self.assertEqual(len(self.services.voice.calls), calls)


if __name__ == "__main__":
    unittest.main()
