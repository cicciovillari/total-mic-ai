#!/usr/bin/env bash
# mic-ai uninstaller (user level, safe to run again).
#
#   ./uninstall.sh           remove program, plugins, model, services, launcher, desktop file
#   ./uninstall.sh --purge   also remove your config, voiceprint and calibration recordings
#
# It never restarts pipewire or wireplumber. If a mic-ai source was your default
# microphone, WirePlumber falls back to another microphone when the chain stops.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=deps.env
. "$repo/deps.env"

purge=0
for arg in "$@"; do
    case "$arg" in
        --purge) purge=1 ;;
        -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
        *) echo "unknown option: $arg" >&2; exit 2 ;;
    esac
done

say() { printf '\033[1m==> %s\033[0m\n' "$*"; }

say "Stopping and disabling the services"
for u in "$MYVOICE_UNIT" "$CHAIN_UNIT"; do
    systemctl --user disable --now "$u" 2>/dev/null || true
    rm -f "$UNIT_DIR/$u"
    rm -rf "$UNIT_DIR/$u.wants"
done
systemctl --user daemon-reload || true

say "Removing files"
rm -f "$PW_CONF" "$BIN_DIR/mic-ai" "$APPS_DIR/$DESKTOP_ID.desktop"
rm -f "$LADSPA_DIR/libdeep_filter_ladspa.so" "$LADSPA_DIR/mic_ai_beam.so"
rmdir "$LADSPA_DIR" 2>/dev/null || true
rm -rf "$APP_DIR/src" "$APP_DIR/venv" "$APP_DIR/models" "$APP_DIR/impostors"

if [ "$purge" = 1 ]; then
    say "Removing your config, voiceprint and calibration recordings"
    rm -rf "$CFG_DIR" "$APP_DIR"
else
    echo "Kept: $CFG_DIR (config, voiceprint) and $APP_DIR/calibration (use --purge to remove)"
    rmdir "$APP_DIR" 2>/dev/null || true
fi
echo "mic-ai removed."
