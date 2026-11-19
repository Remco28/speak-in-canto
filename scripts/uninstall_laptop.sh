#!/usr/bin/env bash
# Undo scripts/install_laptop.sh. Reads instance/install/ledger and removes
# only what the install added. Safe to run twice, or after a partial install.
#
#   scripts/uninstall_laptop.sh           remove the app's files, keep your data
#   scripts/uninstall_laptop.sh --purge   also delete .env and saved settings
#
# Kept unless --purge: .env (your API keys) and instance/webview_profile (the
# desktop window's saved voice, speed and text). Never removed: system packages
# (other software may use them; the list of ones this install added is printed)
# and the project folder itself (delete it yourself to remove the program).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
cd "$PROJECT_ROOT"

PURGE=0
[ "${1:-}" = "--purge" ] && PURGE=1

LEDGER="instance/install/ledger"
log() { printf '\033[1;36m==> \033[0m%s\n' "$*"; }

DESKTOP_FILE="${HOME}/.local/share/applications/canto-reader.desktop"
CREATED_DIRS=()
APT_PKGS=()
MADE_VENV=0
FETCHED_DATA=0
if [ -f "$LEDGER" ]; then
  while IFS=' ' read -r kind value; do
    case "$kind" in
      desktop-entry) DESKTOP_FILE="$value" ;;
      created-dir) CREATED_DIRS+=("$value") ;;
      apt-package) APT_PKGS+=("$value") ;;
      venv) MADE_VENV=1 ;;
      dictionary-data) FETCHED_DATA=1 ;;
    esac
  done < "$LEDGER"
fi

# The menu entry, only if it is ours.
if [ -f "$DESKTOP_FILE" ] && grep -q '^X-Canto-Reader=1$' "$DESKTOP_FILE"; then
  log "Removing the menu entry $DESKTOP_FILE"
  rm -f "$DESKTOP_FILE"
fi
for dir in "${CREATED_DIRS[@]}"; do
  rmdir "$dir" 2>/dev/null || true  # only if empty
done

# Every cache the app can rebuild.
log "Removing caches"
rm -rf instance/cache static/temp_audio

# Downloaded dictionaries and the Python environment, if the install made them.
if [ "$FETCHED_DATA" -eq 1 ]; then
  log "Removing the downloaded dictionaries"
  find data/dictionaries -maxdepth 1 -type f ! -name README.md -delete 2>/dev/null || true
fi
if [ "$MADE_VENV" -eq 1 ] && [ -d .venv ]; then
  log "Removing the Python environment (.venv)"
  rm -rf .venv
elif [ -d .venv ]; then
  log "Kept .venv: the installer did not create it."
fi

if [ "$PURGE" -eq 1 ]; then
  log "Deleting .env and the desktop window's saved settings"
  rm -f .env
  rm -rf instance/webview_profile
else
  [ -f .env ] && log "Kept .env (your API keys). Run with --purge to delete it."
  [ -d instance/webview_profile ] && log "Kept instance/webview_profile (saved settings). Run with --purge to delete it."
fi

rm -rf instance/install
rmdir instance 2>/dev/null || true

if [ "${#APT_PKGS[@]}" -gt 0 ]; then
  printf '\nThe install added these system packages. They were left in place because\n'
  printf 'other software may use them. To remove them:\n  sudo apt-get remove %s\n' "${APT_PKGS[*]}"
fi
printf '\nCanto Reader is uninstalled. Delete %s to remove the program itself.\n' "$PROJECT_ROOT"
