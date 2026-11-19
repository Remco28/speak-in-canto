# Settings (.env)

Copy `.env.example` to `.env`. Only the two keys are required; everything else
has a default.

## Keys

| Setting | What it is |
|---|---|
| `GOOGLE_APPLICATION_CREDENTIALS` | Path to a Google service-account JSON file with Text-to-Speech enabled |
| `GCP_SERVICE_ACCOUNT_JSON` | Or the JSON itself, on one line (wins over the file) |
| `ANTHROPIC_API_KEY` | Anthropic API key, for the English and word meanings |

Without Google credentials, reading aloud is off. Without the Anthropic key,
the English and "In this sentence" meanings are off. Everything else works.

## Claude

| Setting | Default | |
|---|---|---|
| `ANTHROPIC_MODEL` | `claude-sonnet-5-5` | Used for the English and word meanings |
| `TRANSLATION_EFFORT` | `low` | `low`, `medium`, `high`, `xhigh` or `max` |
| `TRANSLATION_TIMEOUT_SECONDS` | `120` | |
| `TRANSLATION_MAX_RETRIES` | `1` | The SDK retries timeouts, 429 and 5xx |
| `MAX_TRANSLATION_INPUT_CHARS` | `12000` | |

## Server and limits

| Setting | Default | |
|---|---|---|
| `PORT` | `8734` | The desktop app and `flask run` use it; the systemd unit sets its own |
| `SECRET_KEY` | `dev-secret-key` | Not security-critical (no sessions) |
| `MAX_INPUT_CHARS` | `12000` | Longest passage |
| `TTS_TIMEOUT_SECONDS` | `20` | Per Google request |

## Storage

| Setting | Default | |
|---|---|---|
| `TEMP_AUDIO_DIR` | `static/temp_audio` | Must be inside `static/` so the browser can fetch it |
| `TEMP_AUDIO_TTL_HOURS` | `24` | |
| `MAX_TEMP_AUDIO_FILES` | `400` | |
| `MAX_TEMP_AUDIO_BYTES` | `314572800` | 300 MB |
| `DICTIONARY_DIR` | `data/dictionaries` | Where `scripts/setup_dictionaries.py` writes |
| `CACHE_DIR` | `instance/cache` | Synthesised sentences, parsed dictionary, word index |
| `SPEECH_CACHE_BYTES` | `209715200` | 200 MB of cached sentences, oldest dropped first |

Settings from before the 2026-11 overhaul (`HQ_*`, `DICTIONARY_ENABLED`,
`DICTIONARY_CC_*_PATH`, `MAX_DICTIONARY_*`, `OPENROUTER_*`) are no longer read
and can be deleted.
