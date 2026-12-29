# Shared by setup-android.sh and start-android.sh.

home="${MIRAGECAM_HOME:-$HOME/.miragecam}"      # in the Ubuntu home folder
py="$home/venv/bin/python"
export CACTUS_TELEMETRY=0 PYTHONDONTWRITEBYTECODE=1

in_ubuntu() { [ -f "${MIRAGECAM_ROOTFS:-}/etc/debian_version" ]; }

# The AI engine needs Linux libraries, so Termux continues the same script inside Ubuntu.
# Ubuntu does not know the phone's time zone, which the schedule and event times need.
continue_in_ubuntu() {
  local script="$1" zone
  shift
  zone="$(getprop persist.sys.timezone 2>/dev/null || true)"
  proot-distro login ubuntu --bind "$here:/mnt" -- \
    env TZ="${zone:-UTC}" MIRAGECAM_BRIDGE="${bridge:+/mnt/.bridge}" bash "/mnt/$script" "$@"
}
