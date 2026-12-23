#!/usr/bin/env bash
# Installer PR Social Tracker untuk Termux.
# Script ini hanya menyalin pr_social.py dan membuat perintah `prs`.
set -euo pipefail

REPO="${PR_SOCIAL_REPO:-joucymaster/pr-social}"
BRANCH="${PR_SOCIAL_BRANCH:-main}"
TARGET_DIR="${PR_SOCIAL_TARGET_DIR:-$HOME/cyber-lab/pr-social}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_FILE="$SCRIPT_DIR/pr_social.py"
TARGET_FILE="$TARGET_DIR/pr_social.py"

if ! command -v python >/dev/null 2>&1 && ! command -v python3 >/dev/null 2>&1; then
  if command -v pkg >/dev/null 2>&1; then
    echo "Python belum ada. Menginstall python lewat pkg..."
    pkg install -y python
  else
    echo "Python tidak ditemukan. Install Python terlebih dahulu." >&2
    exit 1
  fi
fi

PYTHON_BIN="$(command -v python || command -v python3)"

mkdir -p "$TARGET_DIR"

if [[ -f "$SOURCE_FILE" ]]; then
  cp "$SOURCE_FILE" "$TARGET_FILE"
else
  RAW_URL="https://raw.githubusercontent.com/${REPO}/${BRANCH}/pr_social.py"
  echo "Mengunduh pr_social.py dari $RAW_URL"
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL "$RAW_URL" -o "$TARGET_FILE"
  elif command -v wget >/dev/null 2>&1; then
    wget -qO "$TARGET_FILE" "$RAW_URL"
  else
    echo "curl/wget tidak ditemukan. Di Termux jalankan: pkg install -y curl" >&2
    exit 1
  fi
fi

chmod +x "$TARGET_FILE"

# Buat perintah `prs`. Di Termux, $PREFIX/bin biasanya sudah ada di PATH.
if [[ -n "${PREFIX:-}" && -d "$PREFIX/bin" && -w "$PREFIX/bin" ]]; then
  BIN_DIR="$PREFIX/bin"
else
  BIN_DIR="$HOME/bin"
  mkdir -p "$BIN_DIR"
fi

ln -sf "$TARGET_FILE" "$BIN_DIR/prs"

echo "[OK] PR Social Tracker terpasang:"
echo "     $TARGET_FILE"
echo "     Perintah: $BIN_DIR/prs"
"$PYTHON_BIN" "$TARGET_FILE" --version

case ":$PATH:" in
  *":$BIN_DIR:"*)
    echo "Jalankan: prs doctor"
    ;;
  *)
    echo "Folder $BIN_DIR belum ada di PATH sesi ini."
    echo "Buka sesi Termux baru, atau jalankan langsung:"
    echo "  python $TARGET_FILE doctor"
    ;;
esac
