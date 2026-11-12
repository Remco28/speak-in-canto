# Environment Variables

This is the runtime environment variable reference for Canto Reader.

## Core Runtime
- `FLASK_ENV`
  - `development` or `production`.
- `PORT`
  - Listen port for the desktop app and home server (default `8734`).
- `SECRET_KEY`
  - No longer security-critical (no sessions/flash). A default is used when unset.

## Google TTS Credentials
Use one method:

1. File-based credentials:
- `GOOGLE_APPLICATION_CREDENTIALS`
  - Path to a service-account key file, e.g. `secrets/gcp-sa.json`.

2. Inline JSON credentials:
- `GCP_SERVICE_ACCOUNT_JSON`
  - Single-line JSON string.
  - `private_key` must contain escaped newlines (`\\n`).

## TTS Guardrails
- `MAX_INPUT_CHARS` (default `12000`)
- `TEMP_AUDIO_DIR` (default `static/temp_audio`)
  - Must resolve inside the app `static/` folder so the returned
    `/static/...` audio URL stays servable. Any other value is rejected with a
    clear `500` (`Server audio storage is misconfigured.`). Subdirectories of
    `static/` are allowed and get a matching `/static/...` URL.
- `TTS_TIMEOUT_SECONDS` (default `20`)
- `TEMP_AUDIO_TTL_HOURS` (default `4`)
- `MAX_TEMP_AUDIO_FILES` (default `120`)
- `MAX_TEMP_AUDIO_BYTES` (default `314572800`)

### High Quality TTS Safety Controls
- `HQ_TEXT_TARGET_MAX_BYTES` (default `350`)
- `HQ_TEXT_HARD_MAX_BYTES` (default `700`)
- `HQ_MAX_SPLIT_DEPTH` (default `8`)
- `HQ_MAX_TTS_CALLS` (default `128`)
- `HQ_MAX_SYNTHESIS_SECONDS` (default `90`)
  - Total per-request wall-clock budget for High Quality synthesis (chunking +
    retries + backoff). Exceeding it returns a controlled `502` instead of
    occupying a Waitress thread for many minutes. Standard synthesis is
    unaffected.
- `HQ_MAX_TRANSIENT_RETRIES` (default `2`)
  - Bounded same-chunk retries for transient Google errors (429/5xx,
    timeouts, connection failures). Every attempt counts against
    `HQ_MAX_TTS_CALLS` and `HQ_MAX_SYNTHESIS_SECONDS`, so total work stays
    bounded. Length errors split instead of retrying here.
- `HQ_TRANSIENT_BACKOFF_SECONDS` (default `1`)
  - Base backoff between transient retries (doubles per attempt, capped by the
    remaining time budget). Set to `0` in tests for instant retries.

These prevent provider sentence-length failures from causing unbounded retry fan-out.

## Translation (Anthropic API)
- `ANTHROPIC_API_KEY`
- `ANTHROPIC_MODEL` (default `claude-sonnet-5-5`; any current Claude model ID,
  e.g. `claude-haiku-5-5` for lower cost or `claude-opus-5-5` for the most careful translations)
- `TRANSLATION_EFFORT` (default `low`; `low`/`medium`/`high`/`xhigh`/`max`.
  Higher levels think longer and cost more; `low` is already accurate for
  everyday Cantonese)
- `TRANSLATION_TIMEOUT_SECONDS` (default `120`; a full 12,000-character text
  can take over a minute)
- `TRANSLATION_MAX_RETRIES` (default `1`)
  - The SDK retries transient failures only (timeouts, connection errors,
    `408`/`409`/`429`/`5xx`) with backoff. Auth/validation errors never retry.
- `MAX_TRANSLATION_INPUT_CHARS` (default `12000`)

## Dictionary Mode (Local, No-AI)
- `DICTIONARY_ENABLED` (default `true`)
- `DICTIONARY_CC_CEDICT_PATH` (default `data/dictionaries/cc-cedict.u8`)
- `DICTIONARY_CC_CANTO_PATH` (default `data/dictionaries/cc-canto.u8`)
- `MAX_DICTIONARY_INPUT_CHARS` (default `12000`)
- `MAX_DICTIONARY_ALTERNATIVES` (default `3`)
- `MAX_DICTIONARY_TERM_CHARS` (default `64`)

## Laptop Baseline
```env
FLASK_ENV=development
PORT=8734
GOOGLE_APPLICATION_CREDENTIALS=secrets/gcp-sa.json
ANTHROPIC_API_KEY=
ANTHROPIC_MODEL=claude-sonnet-5-5
```

## Home Server Baseline
```env
FLASK_ENV=production
PORT=8734
GOOGLE_APPLICATION_CREDENTIALS=/opt/canto-reader/secrets/gcp-sa.json
ANTHROPIC_API_KEY=
ANTHROPIC_MODEL=claude-sonnet-5-5
DICTIONARY_ENABLED=true
DICTIONARY_CC_CEDICT_PATH=data/dictionaries/cc-cedict.u8
DICTIONARY_CC_CANTO_PATH=data/dictionaries/cc-canto.u8
```
