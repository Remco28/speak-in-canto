"""Canto Reader's JSON API. Every error message is written for the reader."""

from __future__ import annotations

import hashlib
import re
from html import escape

from flask import Blueprint, current_app, jsonify, request

from services.audio_policy import audio_url_prefix, cleanup_audio_store, resolve_temp_audio_dir
from services.audio_store import AudioStore
from services.lexicon import LexiconUnavailable
from services.speech import SpeechError
from services.text_analysis import Analysis, lookup_forms
from services.translation_anthropic import TranslationServiceError, TranslationTimeoutError
from services.word_lookup import follow_variants, readings_for

api = Blueprint("api", __name__, url_prefix="/api")

SAMPLE_SENTENCE = "你好，我係呢個聲音。今日天氣幾好，不如一齊去飲茶啦！"
SPEEDS = (0.5, 2.0)


def services():
    return current_app.extensions["canto"]


class ApiError(Exception):
    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


@api.errorhandler(ApiError)
def _api_error(exc: ApiError):
    return jsonify({"error": str(exc)}), exc.status


def error(message: str, status: int):
    return jsonify({"error": message}), status


def _passage_from(payload: dict) -> Analysis:
    text = str(payload.get("text") or "")
    if not text.strip():
        raise ApiError("Paste a passage first.", 400)
    limit = int(current_app.config["MAX_INPUT_CHARS"])
    if len(text) > limit:
        raise ApiError(f"The passage is longer than {limit:,} characters. Read it in parts.", 413)
    return services().analyzer.analyze(text)


def _span(payload: dict, analysis: Analysis) -> tuple[int, int]:
    try:
        start = int(payload.get("start"))
        end = int(payload.get("end"))
    except (TypeError, ValueError):
        raise ApiError("start and end must be token numbers.", 400) from None
    if not (0 <= start < end <= len(analysis.tokens)):
        raise ApiError("That word is outside the passage.", 400)
    return start, end


def _store() -> AudioStore:
    return AudioStore(resolve_temp_audio_dir(current_app), url_prefix=audio_url_prefix(current_app))


# -- status and voices -------------------------------------------------------

@api.get("/status")
def status():
    s = services()
    return jsonify({
        "dictionary": s.lexicon.status(extra=(s.analyzer.segmenter_words,)),
        "speech": {"configured": s.voice.configured()},
        "english": {"configured": s.translator().configured},
    })


@api.get("/voices")
def voices():
    s = services()
    all_voices = s.voice.voices()
    natural = [v for v in all_voices if v.family == "natural"]
    clear = [v for v in all_voices if v.family == "clear"]
    natural_note = "Follow each character" if s.speech.aligner else "Highlight each sentence · the most natural sound"

    def entry(v, kind):
        return {"id": v.id, "name": v.name.replace("Clear ", ""), "detail": v.gender, "family": v.family, "kind": kind}

    groups = []
    if clear:
        groups.append({"id": "clear", "title": "Clear voices", "kind": "Clear", "note": "Follow each character · a plainer sound",
                       "voices": [entry(v, "Clear") for v in clear]})
    if natural:
        groups.append({"id": "natural", "title": "Natural voices", "kind": "Natural", "note": natural_note,
                       "voices": [entry(v, "Natural") for v in natural]})
    default = next((v.id for v in natural if v.name == "Achernar"), natural[0].id if natural else (clear[0].id if clear else None))
    return jsonify({"groups": groups, "default": default})


@api.post("/voices/sample")
def voice_sample():
    s = services()
    voice = s.voice.find(str((request.get_json(silent=True) or {}).get("voice") or ""))
    if voice is None:
        return error("That voice isn't available.", 400)
    store = _store()
    key = hashlib.sha256(f"sample|{voice.id}|{SAMPLE_SENTENCE}".encode()).hexdigest()[:32]
    cached = store.get_audio_by_key(key, prefix="sample")
    if cached:
        return jsonify({"audio_url": cached.url})
    try:
        if voice.family == "clear":
            audio, _ = s.voice.synthesize_ssml(f"<speak>{escape(SAMPLE_SENTENCE)}</speak>", voice.id, 1.0)
        else:
            audio = s.voice.synthesize_text(SAMPLE_SENTENCE, voice.id, 1.0)
    except SpeechError as exc:
        return error(str(exc), 502)
    stored = store.save_audio_with_key(audio, cache_key=key, prefix="sample")
    return jsonify({"audio_url": stored.url})


# -- passage and speech ------------------------------------------------------

@api.post("/passage")
def passage():
    analysis = _passage_from(request.get_json(silent=True) or {})
    return jsonify(analysis.to_json())


@api.post("/speech")
def speech():
    payload = request.get_json(silent=True) or {}
    analysis = _passage_from(payload)
    s = services()
    voice = s.voice.find(str(payload.get("voice") or ""))
    if voice is None:
        return error("That voice isn't available. Pick another one.", 400)
    try:
        speed = min(SPEEDS[1], max(SPEEDS[0], float(payload.get("speed", 1.0))))
    except (TypeError, ValueError):
        speed = 1.0

    store = _store()
    key = hashlib.sha256(f"passage|{analysis.id}|{voice.id}|{speed:.2f}|{bool(s.speech.aligner)}".encode()).hexdigest()[:32]
    cached = s.speech_results.get(key)
    if cached and store.get_audio_by_key(key, prefix="passage"):
        return jsonify(cached)

    try:
        result = s.speech.speak(analysis, voice.id, voice.family, speed)
    except SpeechError as exc:
        current_app.logger.warning("Speech failed: %s", exc)
        return error(str(exc), 502)

    cleanup_audio_store(current_app, store)
    stored = store.save_audio_with_key(result.audio, cache_key=key, prefix="passage")
    body = {
        "audio_url": stored.url,
        "duration": round(result.duration, 3),
        "speed": result.speed,
        "sync": result.sync,
        "token_times": [[t, round(sec, 3)] for t, sec in result.token_times],
        "sentence_times": [[a, b] for a, b in result.sentence_times],
        "download_name": _download_name(analysis, voice.name, speed),
    }
    s.speech_results[key] = body
    if len(s.speech_results) > 64:
        s.speech_results.pop(next(iter(s.speech_results)))
    return jsonify(body)


def _download_name(analysis: Analysis, voice_name: str, speed: float) -> str:
    head = "".join(t.text for t in analysis.tokens if t.kind == "han")[:8] or "passage"
    voice_part = re.sub(r"[^A-Za-z0-9]+", "-", voice_name).strip("-").lower()
    return f"{head}-{voice_part}-{speed:.1f}x.mp3"


# -- words -------------------------------------------------------------------

@api.post("/word")
def word():
    payload = request.get_json(silent=True) or {}
    analysis = _passage_from(payload)
    start, end = _span(payload, analysis)
    s = services()
    try:
        lexicon = s.lexicon.get()
    except LexiconUnavailable as exc:
        return error(str(exc), 503)

    traditional = analysis.word_text(start, end, analysis_form=True)
    jyutping = analysis.word_jyutping(start, end)
    readings = []
    for form in lookup_forms(traditional):
        readings = readings_for(lexicon, form, jyutping)
        if readings:
            break
    readings = follow_variants(lexicon, readings)

    # A simplified spelling can stand for more than one traditional word
    # (钟: 鐘 clock / 鍾 cup; 干: 乾 dry / 幹 do). Show the others too.
    written = analysis.word_text(start, end, analysis_form=False)
    other_forms = []
    if written != traditional:
        candidates = set(lexicon.traditional_forms(written))
        if len(written) == 1 or not candidates:
            candidates |= _per_character_forms(lexicon, written)
        for form in sorted(candidates - {traditional}):
            form_readings = readings_for(lexicon, form)
            useful = [r for r in form_readings if r.senses]
            if useful:
                other_forms.append({
                    "form": form,
                    "jyutping": useful[0].jyutping,
                    "senses": [x.text for x in useful[0].senses[:3]],
                })

    # A word the dictionaries don't list as one unit: explain its characters.
    parts = []
    if not readings and end - start > 1:
        for i in range(start, end):
            token = analysis.tokens[i]
            if token.kind != "han":
                continue
            form_readings = []
            for form in lookup_forms(token.analysis or token.text):
                form_readings = readings_for(lexicon, form, token.jyutping)
                if form_readings:
                    break
            parts.append({
                "written": token.text,
                "jyutping": token.jyutping,
                "senses": [x.text for x in form_readings[0].senses[:3]] if form_readings else [],
            })

    try:
        anchor = int(payload.get("anchor", start))
    except (TypeError, ValueError):
        anchor = start
    if not start <= anchor < end:
        anchor = start

    others = []
    for a, b in s.analyzer.other_words(analysis, lexicon, anchor, (start, end)):
        others.append({
            "start": a, "end": b,
            "written": analysis.word_text(a, b, analysis_form=False),
            "jyutping": analysis.word_jyutping(a, b),
        })

    return jsonify({
        "start": start,
        "end": end,
        "anchor": anchor,
        "written": analysis.word_text(start, end, analysis_form=False),
        "traditional": traditional,
        "jyutping": jyutping,
        "readings": [
            {
                "jyutping": r.jyutping,
                "matches_context": r.matches_context,
                "sources": r.sources,
                "senses": [
                    {
                        "text": sense.text,
                        "pos": sense.part_of_speech,
                        "source": sense.source,
                        "example": (
                            {"cantonese": sense.example.cantonese, "jyutping": sense.example.jyutping, "english": sense.example.english}
                            if sense.example else None
                        ),
                    }
                    for sense in r.senses
                ],
            }
            for r in readings
        ],
        "parts": parts,
        "other_forms": other_forms[:4],
        "others": others if len(others) > 1 else [],
    })


@api.post("/word/meaning")
def word_meaning():
    payload = request.get_json(silent=True) or {}
    analysis = _passage_from(payload)
    start, end = _span(payload, analysis)
    s_start, s_end = analysis.sentences[analysis.tokens[start].sentence]
    sentence = analysis.word_text(s_start, s_end, analysis_form=False)
    word_text = analysis.word_text(start, end, analysis_form=False)
    jyutping = analysis.word_jyutping(start, end)
    s = services()
    senses: list[str] = []
    lexicon = s.lexicon.peek()
    if lexicon is not None:
        traditional = analysis.word_text(start, end, analysis_form=True)
        for form in lookup_forms(traditional):
            readings = follow_variants(lexicon, readings_for(lexicon, form, jyutping))
            if readings:
                senses = [x.text for x in readings[0].senses[:12]]
                break
    key = f"{sentence}|{word_text}|{start - s_start}|{len(senses)}"
    if key in s.meanings:
        return jsonify(s.meanings[key])
    try:
        result = s.translator().meaning_in_context(sentence, word_text, jyutping, senses)
    except TranslationTimeoutError:
        return error("Claude took too long to explain this word.", 504)
    except TranslationServiceError as exc:
        return error(str(exc), 502)
    body = {
        "meaning": result.meaning,
        "sense": result.sense,
        "sense_text": senses[result.sense - 1] if result.sense else "",
        "sure": result.sure,
        "spoken": result.spoken,
    }
    s.meanings[key] = body
    if len(s.meanings) > 500:
        s.meanings.pop(next(iter(s.meanings)))
    return jsonify(body)


@api.post("/word/speak")
def word_speak():
    payload = request.get_json(silent=True) or {}
    analysis = _passage_from(payload)
    start, end = _span(payload, analysis)
    s = services()
    voice = s.voice.find(str(payload.get("voice") or ""))
    if voice is None:
        return error("That voice isn't available. Pick another one.", 400)

    written = analysis.word_text(start, end, analysis_form=False)
    traditional = analysis.word_text(start, end, analysis_form=True)
    jyutping = analysis.word_jyutping(start, end)
    store = _store()
    key = hashlib.sha256(f"word2|{voice.id}|{traditional}|{jyutping}".encode()).hexdigest()[:32]
    cached = store.get_audio_by_key(key, prefix="word")
    if cached:
        return jsonify({"audio_url": cached.url})
    all_han = bool(jyutping) and all(t.kind == "han" for t in analysis.tokens[start:end])
    speaker = voice
    if voice.family == "natural" and all_han and end - start == 1 and _has_several_readings(traditional):
        # Natural voices can't be told how to say a character, and alone a
        # character like 會 or 行 may come out with the wrong reading. A clear
        # voice of the same kind says it exactly as this sentence does.
        speaker = _clear_voice_like(voice) or voice
    try:
        if speaker.family == "clear" and all_han:
            ssml = f'<speak><phoneme alphabet="jyutping" ph="{escape(jyutping)}">{escape(traditional)}</phoneme></speak>'
            try:
                audio, _ = s.voice.synthesize_ssml(ssml, speaker.id, 0.9)
            except SpeechError:
                audio, _ = s.voice.synthesize_ssml(f"<speak>{escape(traditional)}</speak>", speaker.id, 0.9)
        elif speaker.family == "clear":
            audio, _ = s.voice.synthesize_ssml(f"<speak>{escape(written)}</speak>", speaker.id, 0.9)
        else:
            audio = s.voice.synthesize_text(traditional, speaker.id, 0.9)
    except SpeechError as exc:
        return error(str(exc), 502)
    cleanup_audio_store(current_app, store)
    stored = store.save_audio_with_key(audio, cache_key=key, prefix="word")
    return jsonify({"audio_url": stored.url})


def _per_character_forms(lexicon, written: str) -> set[str]:
    """Every traditional spelling of a short simplified word, character by
    character, kept only if the dictionary lists it."""
    if len(written) > 3:
        return set()
    options = [sorted(lexicon.traditional_forms(c) | {c}) for c in written]
    combos = [""]
    for choices in options:
        combos = [prefix + c for prefix in combos for c in choices][:64]
    return {c for c in combos if lexicon.has(c)}


def _has_several_readings(word: str) -> bool:
    try:
        lexicon = services().lexicon.get()
    except LexiconUnavailable:
        return True
    readings = {e.jyutping for form in lookup_forms(word) for e in lexicon.entries(form) if e.jyutping}
    return len(readings) > 1


def _clear_voice_like(voice):
    clear = [v for v in services().voice.voices() if v.family == "clear"]
    return next((v for v in clear if v.gender == voice.gender), clear[0] if clear else None)


@api.post("/say")
def say():
    """Speak a short piece of Cantonese, such as a dictionary example."""
    payload = request.get_json(silent=True) or {}
    text = " ".join(str(payload.get("text") or "").split())
    if not text:
        raise ApiError("Nothing to say.", 400)
    if len(text) > 120:
        raise ApiError("That is too long to say here.", 413)
    s = services()
    voice = s.voice.find(str(payload.get("voice") or ""))
    if voice is None:
        raise ApiError("That voice isn't available. Pick another one.", 400)
    store = _store()
    key = hashlib.sha256(f"say|{voice.id}|{text}".encode()).hexdigest()[:32]
    cached = store.get_audio_by_key(key, prefix="say")
    if cached:
        return jsonify({"audio_url": cached.url})
    try:
        if voice.family == "clear":
            audio, _ = s.voice.synthesize_ssml(f"<speak>{escape(text)}</speak>", voice.id, 0.9)
        else:
            audio = s.voice.synthesize_text(text, voice.id, 0.9)
    except SpeechError as exc:
        return error(str(exc), 502)
    cleanup_audio_store(current_app, store)
    stored = store.save_audio_with_key(audio, cache_key=key, prefix="say")
    return jsonify({"audio_url": stored.url})


# -- English -----------------------------------------------------------------

@api.post("/english")
def english():
    payload = request.get_json(silent=True) or {}
    analysis = _passage_from(payload)
    limit = int(current_app.config["MAX_TRANSLATION_INPUT_CHARS"])
    if len(analysis.text) > limit:
        return error(f"The passage is longer than {limit:,} characters, too long to translate in one go.", 413)
    s = services()
    key = analysis.id
    if key in s.translations:
        return jsonify(s.translations[key])
    sentences = [analysis.word_text(a, b, analysis_form=False).strip() for a, b in analysis.sentences]
    try:
        result = s.translator().translate_sentences(sentences)
    except TranslationTimeoutError:
        return error("Claude took too long to translate. Try a shorter passage.", 504)
    except TranslationServiceError as exc:
        return error(str(exc), 502)
    body = {"sentences": result.sentences, "model": result.model}
    s.translations[key] = body
    if len(s.translations) > 32:
        s.translations.pop(next(iter(s.translations)))
    return jsonify(body)
