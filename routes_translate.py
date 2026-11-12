from __future__ import annotations

import time

from flask import Blueprint, current_app, jsonify, request

from services.translation_anthropic import (
    DEFAULT_EFFORT,
    DEFAULT_MODEL,
    AnthropicTranslationService,
    TranslationServiceError,
    TranslationTimeoutError,
)


translate_bp = Blueprint("translate", __name__, url_prefix="/api")


@translate_bp.route("/translate", methods=["POST"])
def translate():
    payload = request.get_json(silent=True) or {}
    text = str(payload.get("text") or "")
    normalized = text.strip()
    if not normalized:
        return jsonify({"error": "text is required"}), 400

    max_chars = int(current_app.config.get("MAX_TRANSLATION_INPUT_CHARS", 12000))
    if len(normalized) > max_chars:
        return jsonify({"error": f"Input exceeds max length ({max_chars})."}), 413

    service = AnthropicTranslationService(
        api_key=str(current_app.config.get("ANTHROPIC_API_KEY", "")),
        model=str(current_app.config.get("ANTHROPIC_MODEL", DEFAULT_MODEL)),
        effort=str(current_app.config.get("TRANSLATION_EFFORT", DEFAULT_EFFORT)),
        timeout_seconds=float(current_app.config.get("TRANSLATION_TIMEOUT_SECONDS", 120.0)),
        max_retries=int(current_app.config.get("TRANSLATION_MAX_RETRIES", 1)),
    )

    started = time.monotonic()
    try:
        result = service.translate_to_english(normalized)
    except TranslationTimeoutError:
        latency = int((time.monotonic() - started) * 1000)
        current_app.logger.warning("Translation timeout after %sms for %s chars", latency, len(normalized))
        return jsonify({"error": "Translation request timed out."}), 504
    except TranslationServiceError as exc:
        latency = int((time.monotonic() - started) * 1000)
        current_app.logger.warning(
            "Translation failed after %sms for %s chars: %s (cause: %r)",
            latency,
            len(normalized),
            exc,
            exc.__cause__,
        )
        # Service messages are written for the person using the app, so the
        # reason is shown instead of a bare "failed".
        return jsonify({"error": f"Translation failed: {exc}"}), 502

    latency = int((time.monotonic() - started) * 1000)
    current_app.logger.info(
        "Translation success in %sms for %s chars via %s", latency, len(normalized), result.model
    )

    return (
        jsonify(
            {
                "translation": result.translation,
                "provider": result.provider,
                "model": result.model,
            }
        ),
        200,
    )
