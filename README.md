# Canto Reader

A personal Cantonese reader for someone who speaks the language but reads few
characters. Paste a chat message, a news story, a recipe or a label, in
traditional or simplified characters, and:

- **See how it's said.** Jyutping sits over every word, read in context
  (長者 zoeng2 ze2, 長期 coeng4 kei4).
- **Hear it.** A Hong Kong Cantonese voice reads the passage. Clear voices
  highlight each character as it's spoken; natural voices highlight each
  sentence. The view follows along.
- **Click any word.** The word panel gives its reading here, what it means in
  this sentence, dictionary senses with examples, and audio. You can switch to
  another word containing the same character.
- **Read the English** sentence by sentence, matched to the Chinese: in the
  side panel, or directly under each sentence ("English inline"). Click a
  line to hear its sentence.
- **Control playback.** Previous, next or replay a sentence; change the speed;
  download the MP3.

It runs as a desktop app on an Ubuntu/Debian laptop, and from source on a home
server for use over the LAN. There is no account, database or cloud hosting.

## Using it

| Key | Does |
|---|---|
| Ctrl+Enter | Read the passage in the box |
| Space | Play / pause |
| ← / → | Previous / next sentence |
| R | Replay this sentence |
| [ / ] | Slower / faster |
| W | Say the selected word again |
| P | Play from the selected word (clear voices), or its sentence (natural voices) |
| J | Show / hide Jyutping |
| T | Show or hide the English |
| I | English under each sentence, or in the side panel |
| E / N | Edit the passage / start a new one |
| Esc | Close the menu, or clear the selected word |

## Install on a laptop (desktop app)

```bash
./scripts/install_laptop.sh
```

Then put your Anthropic key and Google Text-to-Speech credentials in `.env` and
launch **Canto Reader** from the app menu. Full runbook: `docs/DEPLOY_LAPTOP.md`.

### What the installer changes

| Change | Kind | Undone by `scripts/uninstall_laptop.sh` |
|---|---|---|
| System packages for the window (GTK, WebKit2GTK, build tools), only those missing | Shared with other software | Kept; the uninstaller prints the ones this install added and the `apt-get remove` command |
| `.venv/` in the project folder | The app's | Removed, if the installer created it |
| `data/dictionaries/*` (downloaded) | The app's | Removed |
| `instance/cache/`, `static/temp_audio/` (made while running) | Cache | Removed |
| `.env` (copied from `.env.example`, then holds your keys) | Your data | Kept; deleted with `--purge` |
| `instance/webview_profile/` (the window's saved voice, speed, text) | Your data | Kept; deleted with `--purge` |
| `~/.local/share/applications/canto-reader.desktop` (menu entry) | The app's | Removed, if it carries the installer's marker |
| `instance/install/ledger` (what the installer did) | The app's | Removed |

Nothing else outside the project folder is touched. To remove the program
itself, delete the project folder after running the uninstaller. If the folder
is deleted first, the only thing left is the menu entry; delete
`~/.local/share/applications/canto-reader.desktop` by hand.

## Run on a home server (LAN only)

Runs from source behind waitress and systemd at `http://<server-lan-ip>:8734`.
Runbook: `docs/DEPLOY_HOME_SERVER.md`. The app has no authentication, so keep
it on the LAN; never forward the port.

## Development

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python scripts/setup_dictionaries.py
cp .env.example .env    # then fill in the keys
set -a; . ./.env; set +a; .venv/bin/python -m waitress --host=127.0.0.1 --port=8734 app:app
```

Tests (no network, no keys needed):

```bash
.venv/bin/python -m unittest discover -s tests -t .
```

## Documentation

| | |
|---|---|
| `docs/ARCHITECTURE.md` | How a passage flows through the app, and why each tool was chosen |
| `docs/DESIGN.md` | Interface decisions: layout, words, highlights |
| `docs/DICTIONARY_SETUP.md` | The dictionary data, and fixing a wrong reading |
| `docs/DICTIONARY_DATA_LICENSES.md` | Licences of the data |
| `docs/ENVIRONMENT.md` | Every `.env` setting |
| `docs/COST_CONSTRAINTS.md` | What costs money and how it's kept low |
| `docs/DEPLOY_LAPTOP.md`, `docs/DEPLOY_HOME_SERVER.md` | Runbooks |
