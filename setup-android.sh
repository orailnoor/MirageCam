#!/usr/bin/env bash
# One-time setup for Android. Run it in Termux or inside its Ubuntu (proot-distro).
# Safe to run again, for example after "git pull".
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$here/scripts/android-env.sh"

if ! in_ubuntu; then
  command -v pkg >/dev/null || { echo "Run this in Termux or in its Ubuntu."; exit 1; }
  command -v proot-distro >/dev/null || { echo "Installing proot-distro..."; pkg install -y proot-distro; }
  if ! proot-distro login ubuntu -- true >/dev/null 2>&1; then
    echo "Installing Ubuntu..."
    proot-distro install ubuntu
  fi
  command -v termux-notification >/dev/null || pkg install -y termux-api \
    || echo "Could not install termux-api. Notifications and the battery saver will be off."
  continue_in_ubuntu setup-android.sh "$@"
  echo "For notifications and the battery saver, also install the Termux:API app from F-Droid:"
  echo "https://f-droid.org/packages/com.termux.api/"
  exit
fi

case "$(uname -m)" in
  aarch64|arm64|x86_64) ;;
  *) echo "This phone runs 32-bit Linux ($(uname -m)). MirageCam needs a 64-bit phone."; exit 1 ;;
esac

mkdir -p "$home"
if ! [ -x "$py" ] || ! "$py" -m pip --version >/dev/null 2>&1 || ! [ -e "${MIRAGECAM_ROOTFS:-}/usr/share/zoneinfo/UTC" ]; then
  echo "Installing Python..."
  apt-get update -qq
  DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 python3-venv ca-certificates tzdata >/dev/null
  python3 -m venv "$home/venv"
fi

cd "$here"
echo "Installing packages..."
"$py" -m pip install -q --disable-pip-version-check --only-binary=:all: -r requirements.txt
echo "Downloading the AI models..."
"$py" -W ignore -m app.setup_models
cp requirements.txt "$home/installed.txt"
echo
echo "Setup is finished. Start MirageCam with: bash start-android.sh"
