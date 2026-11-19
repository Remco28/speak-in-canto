#!/usr/bin/env bash
# Install Canto Reader as a local desktop app on Ubuntu/Debian.
#
# - Checks for / installs Python 3.12+
# - Installs GTK + WebKit2GTK system dependencies for pywebview
# - Creates a venv and installs Python dependencies
# - Creates .env from .env.example if missing
# - Downloads the dictionary data into data/dictionaries/
# - Writes a .desktop launcher entry
#
# Every change is listed in README.md under "What the installer changes" and
# recorded in instance/install/ledger, which scripts/uninstall_laptop.sh reads.
# Safe to run again.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_ROOT"

APP_NAME="Canto Reader"
DESKTOP_FILE="${HOME}/.local/share/applications/canto-reader.desktop"
ICON_PATH="${PROJECT_ROOT}/assets/canto-reader.png"
LAUNCHER_PATH="${PROJECT_ROOT}/scripts/canto-reader.sh"
LEDGER_DIR="${PROJECT_ROOT}/instance/install"
LEDGER="${LEDGER_DIR}/ledger"

log() { printf '\033[1;36m==> \033[0m%s\n' "$*"; }
warn() { printf '\033[1;33mwarning: \033[0m%s\n' "$*"; }
fail() { printf '\033[1;31merror: \033[0m%s\n' "$*" >&2; exit 1; }

mkdir -p "$LEDGER_DIR"
touch "$LEDGER"
record() {
  # One line per change, never twice.
  grep -qxF "$1" "$LEDGER" || printf '%s\n' "$1" >> "$LEDGER"
}

run_sudo() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
  else
    command -v sudo >/dev/null 2>&1 || fail "sudo is required to install system packages, but it was not found."
    sudo "$@"
  fi
}

detect_python() {
  local candidate
  for candidate in python3.12 python3.13 python3.14 python3.15 python3; do
    if command -v "$candidate" >/dev/null 2>&1 &&
      "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null; then
      printf '%s' "$candidate"
      return 0
    fi
  done
  return 1
}

detect_webkit_pkg() {
  local version_id major
  version_id="$( ( . /etc/os-release && printf '%s' "${VERSION_ID:-0}" ) 2>/dev/null || printf '0' )"
  major="${version_id%%.*}"
  if [ "$major" -ge 24 ]; then printf '%s' "gir1.2-webkit2-4.1"; else printf '%s' "gir1.2-webkit2-4.0"; fi
}

is_installed() {
  dpkg-query -W -f='${Status}' "$1" 2>/dev/null | grep -q "install ok installed"
}

install_packages() {
  # Install only what is missing, and record exactly those packages.
  local missing=() pkg
  for pkg in "$@"; do is_installed "$pkg" || missing+=("$pkg"); done
  [ "${#missing[@]}" -eq 0 ] && return 0
  log "Installing system packages: ${missing[*]}"
  run_sudo apt-get update
  run_sudo apt-get install -y "${missing[@]}"
  for pkg in "${missing[@]}"; do record "apt-package $pkg"; done
}

# 1. Python 3.12+
PYTHON_BIN="$(detect_python || true)"
if [ -z "$PYTHON_BIN" ]; then
  install_packages python3 python3-venv python3-pip
  PYTHON_BIN="$(detect_python || true)"
  [ -n "$PYTHON_BIN" ] || fail "Python 3.12+ is still not available. On Ubuntu 22.04, install 3.12 from the deadsnakes PPA or pyenv, then run this again."
fi
log "Using Python: $PYTHON_BIN ($("$PYTHON_BIN" --version 2>&1))"

# 2. System GUI dependencies for the desktop window
install_packages python3-venv python3-dev build-essential pkg-config \
  libgtk-3-0 libgirepository1.0-dev libcairo2-dev \
  gir1.2-gtk-3.0 python3-gi python3-gi-cairo "$(detect_webkit_pkg)"

# 3. Virtualenv + Python dependencies
if [ ! -d ".venv" ]; then
  log "Creating virtualenv..."
  "$PYTHON_BIN" -m venv .venv
  record "venv .venv"
fi
log "Installing Python dependencies..."
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements-desktop.txt
# pycantonese was replaced by ToJyutping in 2026-11; drop it from older installs.
.venv/bin/pip uninstall -y pycantonese >/dev/null 2>&1 || true

# 4. .env
if [ ! -f ".env" ]; then
  log "Creating .env from .env.example..."
  cp .env.example .env
  record "env-file .env"
  warn "Edit .env and add ANTHROPIC_API_KEY and the Google Text-to-Speech credentials."
else
  log ".env already exists; leaving it unchanged."
fi

# 5. Dictionary data (CC-CEDICT, CC-Canto, words.hk)
log "Downloading the dictionary data..."
record "dictionary-data data/dictionaries"
.venv/bin/python scripts/setup_dictionaries.py ||
  warn "Some dictionary data could not be downloaded. Run .venv/bin/python scripts/setup_dictionaries.py later."

# 6. Launcher + .desktop entry
chmod +x "$LAUNCHER_PATH"
if [ -f "$DESKTOP_FILE" ] && ! grep -q '^X-Canto-Reader=1$' "$DESKTOP_FILE" &&
  ! grep -q "^Exec=${LAUNCHER_PATH}$" "$DESKTOP_FILE"; then
  fail "$DESKTOP_FILE exists and was not written by this installer; leaving it alone."
fi
APPS_DIR="$(dirname "$DESKTOP_FILE")"
if [ ! -d "$APPS_DIR" ]; then
  mkdir -p "$APPS_DIR"
  record "created-dir $APPS_DIR"
fi
log "Writing desktop entry: $DESKTOP_FILE"
{
  printf '[Desktop Entry]\n'
  printf 'Type=Application\n'
  printf 'Name=%s\n' "$APP_NAME"
  printf 'Comment=Read Cantonese aloud, with Jyutping, a dictionary and English\n'
  printf 'Exec=%s\n' "$LAUNCHER_PATH"
  printf 'Icon=%s\n' "$ICON_PATH"
  printf 'Terminal=false\n'
  printf 'Categories=Education;Utility;\n'
  printf 'X-Canto-Reader=1\n'
} > "$DESKTOP_FILE"
chmod +x "$DESKTOP_FILE"
record "desktop-entry $DESKTOP_FILE"

cat <<'DONE'

Done. Next steps:
  1. Edit .env and set:
     - ANTHROPIC_API_KEY
     - Google TTS credentials (GOOGLE_APPLICATION_CREDENTIALS or GCP_SERVICE_ACCOUNT_JSON)
  2. Launch "Canto Reader" from your app menu, or run scripts/canto-reader.sh.

To remove it later, run scripts/uninstall_laptop.sh. Add --purge to also delete
.env and the app's saved settings.
DONE
