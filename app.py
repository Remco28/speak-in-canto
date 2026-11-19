from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from flask import Flask, render_template

from routes_api import api
from services.audio_policy import cleanup_audio_store_at_startup
from services.google_voice import GoogleVoice
from services.lexicon import LexiconStore
from services.runtime_config import apply_runtime_config
from services.speech import PieceCache, SpeechService
from services.text_analysis import Analyzer
from services.translation_anthropic import AnthropicTranslationService

ROOT = Path(__file__).resolve().parent


@dataclass
class Services:
    analyzer: Analyzer
    lexicon: LexiconStore
    voice: GoogleVoice
    speech: SpeechService
    config: dict
    speech_results: dict = field(default_factory=dict)
    translations: dict = field(default_factory=dict)
    meanings: dict = field(default_factory=dict)

    def translator(self) -> AnthropicTranslationService:
        return AnthropicTranslationService(
            api_key=str(self.config.get("ANTHROPIC_API_KEY", "")),
            model=str(self.config.get("ANTHROPIC_MODEL", "")),
            effort=str(self.config.get("TRANSLATION_EFFORT", "")),
            timeout_seconds=float(self.config.get("TRANSLATION_TIMEOUT_SECONDS", 120.0)),
            max_retries=int(self.config.get("TRANSLATION_MAX_RETRIES", 1)),
        )


def _path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def create_app(services: Services | None = None) -> Flask:
    app = Flask(__name__, instance_path=str(ROOT / "instance"))
    app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-secret-key")
    apply_runtime_config(app.config)

    if services is None:
        data = _path(app.config["DICTIONARY_DIR"])
        cache = _path(app.config["CACHE_DIR"])
        voice = GoogleVoice(timeout_seconds=float(app.config["TTS_TIMEOUT_SECONDS"]))
        lexicon = LexiconStore(
            data / "cc-cedict.u8",
            data / "cc-canto.u8",
            data / "cc-cedict-canto-readings.u8",
            data / "wordshk.csv",
            cache_dir=cache / "lexicon",
        )
        services = Services(
            analyzer=Analyzer(
                segmenter_words=data / "segmenter-words.txt",
                overrides_path=ROOT / "data" / "overrides.tsv",
                cache_dir=cache / "segmenter",
                lexicon_provider=lexicon.ready,
            ),
            lexicon=lexicon,
            voice=voice,
            speech=SpeechService(voice, PieceCache(cache / "speech", max_bytes=int(app.config["SPEECH_CACHE_BYTES"]))),
            config=app.config,
        )
        if not os.getenv("CANTO_NO_WARM"):
            services.lexicon.warm()
    app.extensions["canto"] = services

    app.register_blueprint(api)

    @app.get("/")
    def index():
        return render_template("app.html", max_input_chars=app.config["MAX_INPUT_CHARS"])

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}, 200

    cleanup_audio_store_at_startup(app)
    return app


app = create_app()
