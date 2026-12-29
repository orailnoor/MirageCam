#!/usr/bin/env bash
# Runs in Termux next to MirageCam: shows its notifications and passes on the battery reading.
# Needs the Termux:API app and the termux-api package. Usage: termux-bridge.sh <shared folder>
folder="$1"
turn=0
while kill -0 "$PPID" 2>/dev/null; do      # ends together with start-android.sh
  for note in "$folder"/*.note; do
    [ -e "$note" ] || continue
    { read -r id; IFS= read -r title; IFS= read -r text; read -r image; read -r port; } < "$note"
    rm -f "$note"
    [[ "$id" =~ ^[0-9]+$ && "$port" =~ ^[0-9]+$ ]] || continue
    options=(--id "miragecam-$id" --group miragecam --priority high --alert-once
             --title "$title" --content "$text" --action "termux-open-url http://localhost:$port")
    [[ "$image" =~ ^[0-9]+\.jpg$ && -e "$folder/$image" ]] && options+=(--image-path "$folder/$image")
    timeout 10 termux-notification "${options[@]}" </dev/null >/dev/null 2>&1
  done
  if [ $((turn % 30)) -eq 0 ]; then       # about once a minute
    timeout 10 termux-battery-status > "$folder/battery.tmp" 2>/dev/null </dev/null \
      && [ -s "$folder/battery.tmp" ] && mv -f "$folder/battery.tmp" "$folder/battery.json"
  fi
  turn=$((turn + 1))
  sleep 2
done
