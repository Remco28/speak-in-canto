"""Google Cloud Text-to-Speech for Hong Kong Cantonese.

Two kinds of voice exist for yue-HK (checked 2026-11-18): four Standard voices,
which report a time for every SSML <mark> (we call them "clear"), and about
thirty Chirp 3 HD voices, which sound natural but report no timings.
"""

from __future__ import annotations

import json
import os
import threading
import time
from dataclasses import dataclass

from google.api_core import exceptions as gexc
from google.cloud import texttospeech_v1beta1 as tts
from google.oauth2 import service_account

from services.speech import SpeechError

LANGUAGE = "yue-HK"
CLEAR_PREFIX = "yue-HK-Standard-"
NATURAL_PREFIX = "yue-HK-Chirp3-HD-"
_TRANSIENT = (
    gexc.ServiceUnavailable, gexc.DeadlineExceeded, gexc.InternalServerError,
    gexc.ResourceExhausted, gexc.TooManyRequests, gexc.BadGateway,
)
# Known voices, used when Google can't be asked (offline start-up).
_FALLBACK_CLEAR = [("A", "female"), ("B", "male"), ("C", "female"), ("D", "male")]


@dataclass(slots=True)
class Voice:
    id: str
    name: str
    gender: str
    family: str  # clear | natural


class GoogleVoice:
    def __init__(self, timeout_seconds: float = 20.0, retries: int = 2) -> None:
        self.timeout_seconds = timeout_seconds
        self.retries = retries
        self._client: tts.TextToSpeechClient | None = None
        self._client_lock = threading.Lock()
        self._catalog: list[Voice] | None = None
        self._catalog_at = 0.0

    # -- credentials ----------------------------------------------------------

    @staticmethod
    def configured() -> bool:
        return bool(os.getenv("GCP_SERVICE_ACCOUNT_JSON", "").strip() or os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip())

    def _get_client(self) -> tts.TextToSpeechClient:
        with self._client_lock:
            if self._client is None:
                raw = os.getenv("GCP_SERVICE_ACCOUNT_JSON", "").strip()
                if raw:
                    credentials = service_account.Credentials.from_service_account_info(json.loads(raw))
                    self._client = tts.TextToSpeechClient(credentials=credentials)
                else:
                    self._client = tts.TextToSpeechClient()
            return self._client

    # -- voices ---------------------------------------------------------------

    def voices(self) -> list[Voice]:
        if self._catalog is not None and time.time() - self._catalog_at < 3600:
            return self._catalog
        found: list[Voice] = []
        try:
            response = self._get_client().list_voices(language_code=LANGUAGE, timeout=self.timeout_seconds)
            for voice in response.voices:
                gender = tts.SsmlVoiceGender(voice.ssml_gender).name.lower()
                gender = gender if gender in ("male", "female") else ""
                if voice.name.startswith(CLEAR_PREFIX):
                    found.append(Voice(voice.name, f"Clear {voice.name[len(CLEAR_PREFIX):]}", gender, "clear"))
                elif voice.name.startswith(NATURAL_PREFIX):
                    found.append(Voice(voice.name, voice.name[len(NATURAL_PREFIX):], gender, "natural"))
        except Exception:  # noqa: BLE001 - fall back to the known clear voices
            found = []
        if not found:
            found = [Voice(f"{CLEAR_PREFIX}{letter}", f"Clear {letter}", gender, "clear") for letter, gender in _FALLBACK_CLEAR]
            self._catalog_at = time.time() - 3300  # try Google again in five minutes
        else:
            self._catalog_at = time.time()
        found.sort(key=lambda v: (v.family != "natural", v.name))
        self._catalog = found
        return found

    def find(self, voice_id: str) -> Voice | None:
        return next((v for v in self.voices() if v.id == voice_id), None)

    # -- synthesis ------------------------------------------------------------

    def _call(self, request: dict):
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                return self._get_client().synthesize_speech(request=request, timeout=self.timeout_seconds)
            except _TRANSIENT as exc:
                last = exc
                time.sleep(0.6 * (2**attempt))
            except gexc.PermissionDenied as exc:
                raise SpeechError("Google refused the request. Check the Text-to-Speech credentials in .env.") from exc
            except gexc.InvalidArgument as exc:
                raise SpeechError(f"Google couldn't read this text aloud: {exc.message}") from exc
            except Exception as exc:  # noqa: BLE001
                raise SpeechError(f"Google Text-to-Speech failed: {exc}") from exc
        raise SpeechError("Google Text-to-Speech is busy or unreachable. Try again in a moment.") from last

    def synthesize_ssml(self, ssml: str, voice: str, speed: float) -> tuple[bytes, list[tuple[str, float]]]:
        response = self._call({
            "input": tts.SynthesisInput(ssml=ssml),
            "voice": tts.VoiceSelectionParams(language_code=LANGUAGE, name=voice),
            "audio_config": tts.AudioConfig(audio_encoding=tts.AudioEncoding.MP3, speaking_rate=speed),
            "enable_time_pointing": [tts.SynthesizeSpeechRequest.TimepointType.SSML_MARK],
        })
        return response.audio_content, [(p.mark_name, float(p.time_seconds)) for p in response.timepoints]

    def synthesize_text(self, text: str, voice: str, speed: float) -> bytes:
        response = self._call({
            "input": tts.SynthesisInput(text=text),
            "voice": tts.VoiceSelectionParams(language_code=LANGUAGE, name=voice),
            "audio_config": tts.AudioConfig(audio_encoding=tts.AudioEncoding.MP3, speaking_rate=speed),
        })
        return response.audio_content
