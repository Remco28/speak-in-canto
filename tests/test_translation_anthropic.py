from __future__ import annotations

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
    def test_missing_key_raises(self):
        with self.assertRaises(TranslationServiceError) as ctx:
            AnthropicTranslationService(api_key="  ").translate_to_english("你好")
        self.assertIn("ANTHROPIC_API_KEY", str(ctx.exception))

    def test_success_joins_text_blocks_and_skips_thinking(self):
        client = FakeClient(
            _response(
                blocks=[
                    SimpleNamespace(type="thinking", thinking=""),
                    SimpleNamespace(type="text", text=" Hel"),
                    SimpleNamespace(type="text", text="lo. "),
                ]
            )
        )
        result = _service(client).translate_to_english("你好")
        self.assertEqual(result.translation, "Hello.")
        self.assertEqual(result.provider, "anthropic")
        self.assertEqual(result.model, DEFAULT_MODEL)

    def test_request_shape(self):
        client = FakeClient(_response())
        _service(client).translate_to_english("你好")
        call = client.calls[0]
        self.assertEqual(call["model"], DEFAULT_MODEL)
        self.assertEqual(call["messages"], [{"role": "user", "content": "你好"}])
        self.assertEqual(call["output_config"], {"effort": DEFAULT_EFFORT})
        self.assertEqual(call["fallbacks"], "default")
        self.assertTrue(call["betas"])
        # Current models reject sampling parameters and thinking budgets.
        self.assertNotIn("temperature", call)
        self.assertNotIn("thinking", call)

    def test_no_fallbacks_for_models_without_them(self):
        client = FakeClient(_response(model="claude-haiku-5-5"))
        _service(client, model="claude-haiku-5-5").translate_to_english("你好")
        self.assertNotIn("fallbacks", client.calls[0])
        self.assertNotIn("betas", client.calls[0])

    def test_invalid_effort_falls_back_to_default(self):
        self.assertEqual(_service(FakeClient(), effort="turbo").effort, DEFAULT_EFFORT)
        self.assertEqual(_service(FakeClient(), effort=" High ").effort, "high")

    def test_reports_model_that_actually_answered(self):
        client = FakeClient(_response(model="claude-opus-4-8"))
        self.assertEqual(_service(client).translate_to_english("你好").model, "claude-opus-4-8")

    def test_refusal_raises(self):
        client = FakeClient(_response(text="", stop_reason="refusal"))
        with self.assertRaises(TranslationServiceError) as ctx:
            _service(client).translate_to_english("你好")
        self.assertIn("declined", str(ctx.exception))

    def test_truncated_output_raises(self):
        client = FakeClient(_response(text="Partial", stop_reason="max_tokens"))
        with self.assertRaises(TranslationServiceError) as ctx:
            _service(client).translate_to_english("你好")
        self.assertIn("too long", str(ctx.exception))

    def test_empty_response_raises(self):
        client = FakeClient(_response(text="   "))
        with self.assertRaises(TranslationServiceError):
            _service(client).translate_to_english("你好")

    def test_timeout_maps_to_timeout_error(self):
        request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        client = FakeClient(error=anthropic.APITimeoutError(request=request))
        with self.assertRaises(TranslationTimeoutError):
            _service(client).translate_to_english("你好")

    def test_connection_error_is_not_a_timeout(self):
        request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
        client = FakeClient(error=anthropic.APIConnectionError(request=request))
        with self.assertRaises(TranslationServiceError) as ctx:
            _service(client).translate_to_english("你好")
        self.assertNotIsInstance(ctx.exception, TranslationTimeoutError)

    def test_bad_key_message_names_the_setting(self):
        client = FakeClient(error=_status_error(anthropic.AuthenticationError, 401))
        with self.assertRaises(TranslationServiceError) as ctx:
            _service(client).translate_to_english("你好")
        self.assertIn("ANTHROPIC_API_KEY", str(ctx.exception))

    def test_unknown_model_message_names_the_setting(self):
        client = FakeClient(error=_status_error(anthropic.NotFoundError, 404))
        with self.assertRaises(TranslationServiceError) as ctx:
            _service(client, model="claude-nope").translate_to_english("你好")
        self.assertIn("ANTHROPIC_MODEL", str(ctx.exception))
        self.assertIn("claude-nope", str(ctx.exception))

    def test_rate_limit_and_server_errors(self):
        for cls, status, needle in (
            (anthropic.RateLimitError, 429, "rate limit"),
            (anthropic.InternalServerError, 529, "529"),
            (anthropic.BadRequestError, 400, "400"),
        ):
            client = FakeClient(error=_status_error(cls, status))
            with self.assertRaises(TranslationServiceError) as ctx:
                _service(client).translate_to_english("你好")
            self.assertIn(needle, str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
