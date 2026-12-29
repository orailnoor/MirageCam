#!/usr/bin/env bash
# Starts MirageCam on Android. Run it in Termux or inside its Ubuntu (proot-distro).
# Options: --model tiny  --port 8010  --local-only
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. "$here/scripts/android-env.sh"

if ! in_ubuntu; then
  command -v proot-distro >/dev/null || { echo "Run this first: bash setup-android.sh"; exit 1; }
  termux-wake-lock 2>/dev/null || true
  bridge="$here/.bridge"        # notes and battery readings, shared with scripts/termux-bridge.sh
  mkdir -p "$bridge"
  rm -f "$bridge"/*
  bash "$here/scripts/termux-bridge.sh" "$bridge" &
  helper=$!
  trap 'kill "$helper" 2>/dev/null; termux-wake-unlock 2>/dev/null || true' EXIT
  continue_in_ubuntu start-android.sh "$@"
  exit
fi

if [ -z "${MIRAGECAM_BRIDGE:-}" ]; then
  echo "Started inside Ubuntu: notifications and the battery saver need a start from Termux."
  zone="$(/system/bin/getprop persist.sys.timezone 2>/dev/null || true)"
  [ -z "$zone" ] || export TZ="$zone"
fi

cd "$here"
if ! [ -x "$py" ] || ! cmp -s requirements.txt "$home/installed.txt"; then
  echo "Run this first: bash setup-android.sh"
  exit 1
fi
export HF_HUB_OFFLINE=1
exec "$py" -W ignore -m app.server --model nano --data "$home/data" "$@"
