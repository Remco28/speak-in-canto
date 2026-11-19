from __future__ import annotations

import json
import unittest
from types import SimpleNamespace

import anthropic
import httpx2

from services.translation_anthropic import (
    DEFAULT_EFFORT,
    DEFAULT_MODEL,
    AnthropicTranslationService,
    TranslationServiceError,
    TranslationTimeoutError,
)


def _response(text="Hello.", stop_reason="end_turn", model=DEFAULT_MODEL, blocks=None):
    if blocks is None:
        blocks = [
            SimpleNamespace(type="thinking", thinking=""),
            SimpleNamespace(type="text", text=text),
        ]
    return SimpleNamespace(content=blocks, stop_reason=stop_reason, model=model)


class FakeClient:
    def __init__(self, result=None, error=None):
        self.calls: list[dict] = []
        self._result = result
        self._error = error
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        if self._error is not None:
            raise self._error
        return self._result


def _status_error(cls, status):
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx2.Response(status, request=request)
    return cls("boom", response=response, body=None)


def _service(client, **kwargs):
    return AnthropicTranslationService(api_key="", client=client, **kwargs)


class AnthropicTranslationServiceTests(unittest.TestCase):
    def translation_json(self, *pairs):
        return json.dumps({"sentences": [{"n": n, "english": e} for n, e in pairs]})

    def test_missing_key_raises(self):
        with self.assertRaises(TranslationServiceError) as ctx:
            AnthropicTranslationService(api_key="  ").translate_sentences(["你好"])
        self.assertIn("ANTHROPIC_API_KEY", str(ctx.exception))

    def test_sentences_come_back_in_order_by_number(self):
        client = FakeClient(_response(self.translation_json((2, "Sure!"), (1, "Dim sum tonight?"))))
        result = _service(client).translate_sentences(["今晚飲茶？", "好呀！"])
        self.assertEqual(result.sentences, ["Dim sum tonight?", "Sure!"])
        self.assertEqual(result.model, DEFAULT_MODEL)

    def test_request_numbers_sentences_and_asks_for_json(self):
        client = FakeClient(_response(self.translation_json((1, "Hi"))))
        _service(client).translate_sentences(["你好"])
        call = client.calls[0]
        self.assertEqual(json.loads(call["messages"][0]["content"]), {"sentences": [{"n": 1, "text": "你好"}]})
        self.assertEqual(call["output_config"]["format"]["type"], "json_schema")
        self.assertEqual(call["output_config"]["effort"], DEFAULT_EFFORT)
        self.assertEqual(call["fallbacks"], "default")

    def test_missing_numbers_become_blank(self):
        client = FakeClient(_response(self.translation_json((1, "Hi"))))
        result = _service(client).translate_sentences(["你好", "👍"])
        self.assertEqual(result.sentences, ["Hi", ""])
        self.assertEqual(len(client.calls), 1)  # nothing to translate in an emoji

    def test_a_missing_sentence_with_words_is_asked_for_again(self):
        responses = [
            _response(self.translation_json((1, "Hi"))),
            _response(self.translation_json((2, "Let's eat."))),
        ]
        client = FakeClient()
        client._create = lambda **kw: (client.calls.append(kw), responses.pop(0))[1]
        client.beta.messages.create = client._create
        result = _service(client).translate_sentences(["你好", "食飯啦"])
        self.assertEqual(result.sentences, ["Hi", "Let's eat."])
        self.assertEqual(json.loads(client.calls[1]["messages"][0]["content"])["translate_only"], [2])

    def test_bad_json_raises(self):
        with self.assertRaises(TranslationServiceError):
            _service(FakeClient(_response("not json"))).translate_sentences(["你好"])

    def test_refusal_raises(self):
        with self.assertRaises(TranslationServiceError):
            _service(FakeClient(_response("", stop_reason="refusal"))).translate_sentences(["你好"])

    def test_truncated_output_raises(self):
        with self.assertRaises(TranslationServiceError) as ctx:
            _service(FakeClient(_response("{", stop_reason="max_tokens"))).translate_sentences(["你好"])
        self.assertIn("smaller parts", str(ctx.exception))

    def test_meaning_in_context(self):
        client = FakeClient(_response(json.dumps({"meaning": "softens the question", "sense": 2, "sure": True, "spoken": ""})))
        result = _service(client).meaning_in_context("你要唔要嚟呀？", "呀", "aa3", ["surprise", "softens a question"])
        self.assertEqual((result.meaning, result.sense, result.sure), ("softens the question", 2, True))
        content = client.calls[0]["messages"][0]["content"]
        self.assertIn("呀 (said aa3)", content)
        self.assertIn("2. softens a question", content)

    def test_meaning_sense_out_of_range_becomes_none(self):
        client = FakeClient(_response(json.dumps({"meaning": "x", "sense": 9, "sure": False, "spoken": "講 gong2"})))
        result = _service(client).meaning_in_context("句", "句", "", ["one"])
        self.assertEqual(result.sense, 0)
        self.assertFalse(result.sure)
        self.assertEqual(result.spoken, "講 gong2")

    def test_meaning_is_capped_in_length(self):
        long = " ".join(["word"] * 40)
        client = FakeClient(_response(json.dumps({"meaning": long, "sense": 0, "sure": True, "spoken": ""})))
        self.assertEqual(len(_service(client).meaning_in_context("句", "句").meaning.split()), 20)

    def test_timeout(self):
        request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        client = FakeClient(error=anthropic.APITimeoutError(request=request))
        with self.assertRaises(TranslationTimeoutError):
            _service(client).translate_sentences(["你好"])

    def test_unknown_model_message_names_the_setting(self):
        client = FakeClient(error=_status_error(anthropic.NotFoundError, 404))
        with self.assertRaises(TranslationServiceError) as ctx:
            _service(client, model="claude-nope").translate_sentences(["你好"])
        self.assertIn("ANTHROPIC_MODEL", str(ctx.exception))

    def test_rate_limit_and_server_errors_have_readable_messages(self):
        for cls, status, words in ((anthropic.RateLimitError, 429, "rate limit"), (anthropic.InternalServerError, 500, "trouble")):
            client = FakeClient(error=_status_error(cls, status))
            with self.assertRaises(TranslationServiceError) as ctx:
                _service(client).translate_sentences(["你好"])
            self.assertIn(words, str(ctx.exception))

    def test_models_without_fallbacks_send_none(self):
        client = FakeClient(_response(self.translation_json((1, "Hi")), model="claude-haiku-5-5"))
        _service(client, model="claude-haiku-5-5").translate_sentences(["你好"])
        self.assertNotIn("fallbacks", client.calls[0])


if __name__ == "__main__":
    unittest.main()
