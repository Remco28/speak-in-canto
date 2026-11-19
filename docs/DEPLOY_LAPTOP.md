# Deploying the Laptop Desktop App

Canto Reader runs as a native window on Ubuntu/Debian via pywebview
(GTK + WebKit2GTK). No Docker, no browser tab, no tray icon.

## Prerequisites
- Ubuntu/Debian laptop.
- Python 3.12+ (Ubuntu 24.04 ships 3.12; Ubuntu 22.04 needs deadsnakes PPA or pyenv).
- `sudo` access for `apt` package installs.

## One-time install

```bash
./scripts/install_laptop.sh
```

The script:
1. Ensures Python 3.12+ is available (installs via apt if missing).
2. Installs GTK/WebKit2GTK system dependencies. It auto-selects
   `gir1.2-webkit2-4.1` on Ubuntu 24.04+ and `gir1.2-webkit2-4.0` on 22.04.
3. Creates `.venv` and installs `requirements-desktop.txt`.
4. Creates `.env` from `.env.example` if missing.
5. Downloads the dictionary data (`scripts/setup_dictionaries.py`).
6. Writes a `.desktop` entry to `~/.local/share/applications/canto-reader.desktop`
   with the app icon.

Each change is recorded in `instance/install/ledger` so the uninstaller can undo
exactly that. Running the installer again is safe.

## Configure secrets

Edit `.env`:
- `ANTHROPIC_API_KEY` — your Anthropic API key (console.anthropic.com).
- Google TTS credentials, one of:
  - `GOOGLE_APPLICATION_CREDENTIALS=secrets/gcp-sa.json` (copy the service-account
    JSON into `secrets/gcp-sa.json`), or
  - `GCP_SERVICE_ACCOUNT_JSON=<single-line JSON>`.

Without Google credentials, reading aloud is off; the dictionary, Jyutping and
English still work. Without the Anthropic key, the English and the "In this
sentence" meanings are off.

## Dictionary data

The installer downloads it. To refresh it later:

```bash
.venv/bin/python scripts/setup_dictionaries.py
```

See `docs/DICTIONARY_SETUP.md`.

## Uninstall

```bash
./scripts/uninstall_laptop.sh          # keeps .env and saved settings
./scripts/uninstall_laptop.sh --purge  # deletes those too
```

It removes only what the installer recorded in `instance/install/ledger`; see
"What the installer changes" in the README.

## Launch

- App menu: **Canto Reader**, or
- Terminal: `./scripts/canto-reader.sh`.

The process starts waitress on `http://127.0.0.1:8734`, opens a native window,
and exits cleanly when you close the window (or press Ctrl+C in the terminal).

## Update

Re-run the installer to pull in dependency changes; your `.env` is preserved.

```bash
./scripts/install_laptop.sh
```

## Troubleshooting
- **Window does not open:** confirm the WebKit package for your Ubuntu version is
  installed (`gir1.2-webkit2-4.1` on 24.04+, `gir1.2-webkit2-4.0` on 22.04).
- **TTS fails:** verify Google credentials in `.env` and that the service account
  has Text-to-Speech enabled.
- **Translation fails:** the app shows the reason. Usually `ANTHROPIC_API_KEY` is
  missing or wrong, or the account has run out of credit.
- **Port conflict:** change `PORT` in `.env` to another uncommon port.
