#!/usr/bin/env bash
# mic-ai installer (user level, no sudo, safe to run again).
#
#   ./install.sh                  install or update everything and start the chain
#   ./install.sh --no-start       install files only, do not start/restart services
#   ./install.sh --no-impostors   skip the download of the impostor voices
#
# What it does:
#   1. copies the program to ~/.local/share/mic-ai/src
#   2. creates a venv with --system-site-packages and installs onnxruntime + scipy
#   3. downloads the DeepFilterNet LADSPA plugin and the CAM++ model (pinned, sha256 checked)
#   4. builds the directional filter plugin with gcc (mic-ai build)
#   5. installs the launcher, systemd user units and the desktop file
#   6. downloads public impostor voices (MLS, CC BY 4.0) for the "only my voice" threshold
#   7. generates the PipeWire config and starts mic-ai-chain.service
# It never restarts pipewire or wireplumber and never changes your default microphone.
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=deps.env
. "$repo/deps.env"

start=1
impostors=1
for arg in "$@"; do
    case "$arg" in
        --no-start) start=0 ;;
        --no-impostors) impostors=0 ;;
        -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
        *) echo "unknown option: $arg" >&2; exit 2 ;;
    esac
done

say() { printf '\033[1m==> %s\033[0m\n' "$*"; }
die() { printf 'error: %s\n' "$*" >&2; exit 1; }

# ------------------------------------------------------------------ checks
missing=()
for c in python3 gcc curl sha256sum ffmpeg pipewire pw-record pw-play pw-link pw-dump wpctl systemctl; do
    command -v "$c" >/dev/null 2>&1 || missing+=("$c")
done
if [ ${#missing[@]} -gt 0 ]; then
    die "missing commands: ${missing[*]}
On Ubuntu/Debian: sudo apt install python3-venv python3-numpy python3-yaml python3-gi \\
    gir1.2-gtk-4.0 gir1.2-adw-1 gcc curl ffmpeg pipewire-bin wireplumber"
fi
python3 -c 'import numpy, yaml' 2>/dev/null || die "python3-numpy and python3-yaml are needed (sudo apt install python3-numpy python3-yaml)"
python3 -c 'import venv, ensurepip' 2>/dev/null || die "python3-venv is needed (sudo apt install python3-venv)"

arch="$(uname -m)"
dfn_file_var="DFN_FILE_${arch}"
dfn_sha_var="DFN_SHA256_${arch}"
[ -n "${!dfn_file_var:-}" ] || die "no prebuilt DeepFilterNet LADSPA plugin pinned for $arch (see deps.env)"

# download URL DEST SHA256 (skips if DEST already has the right hash)
fetch() {
    local url="$1" dest="$2" sha="$3"
    if [ -f "$dest" ] && echo "$sha  $dest" | sha256sum -c --status; then
        echo "   up to date: $dest"
        return
    fi
    echo "   downloading $url"
    mkdir -p "$(dirname "$dest")"
    curl -fL --retry "$CURL_RETRIES" -o "$dest.part" "$url"
    echo "$sha  $dest.part" | sha256sum -c --status || { rm -f "$dest.part"; die "sha256 mismatch for $url"; }
    mv -f "$dest.part" "$dest"
}

# ------------------------------------------------------------------ 1. program
say "Installing the program in $APP_DIR/src"
mkdir -p "$APP_DIR"
rm -rf "$APP_DIR/src.new"
cp -r "$repo/src" "$APP_DIR/src.new"
find "$APP_DIR/src.new" -name '__pycache__' -type d -prune -exec rm -rf {} +
rm -rf "$APP_DIR/src"
mv "$APP_DIR/src.new" "$APP_DIR/src"

# ------------------------------------------------------------------ 2. venv
say "Python environment"
if [ ! -x "$APP_DIR/venv/bin/python" ]; then
    python3 -m venv --system-site-packages "$APP_DIR/venv"
fi
"$APP_DIR/venv/bin/python" -m pip install --quiet --upgrade -r "$repo/requirements.txt"

# ------------------------------------------------------------------ 3. downloads
say "DeepFilterNet $DFN_VERSION LADSPA plugin"
fetch "$DFN_URL_BASE/${!dfn_file_var}" "$LADSPA_DIR/libdeep_filter_ladspa.so" "${!dfn_sha_var}"

say "CAM++ speaker model (WeSpeaker, VoxCeleb)"
fetch "$CAMPP_URL_BASE/$CAMPP_ONNX_FILE" "$APP_DIR/models/campplus.onnx" "$CAMPP_ONNX_SHA256"
fetch "$CAMPP_URL_BASE/$CAMPP_CONFIG_FILE" "$APP_DIR/models/campplus_config.yaml" "$CAMPP_CONFIG_SHA256"

# ------------------------------------------------------------------ 4. launcher + beam plugin
say "Launcher $BIN_DIR/mic-ai"
mkdir -p "$BIN_DIR"
cat > "$BIN_DIR/mic-ai.new" <<'EOS'
#!/bin/sh
exec "$HOME/.local/share/mic-ai/venv/bin/python" "$HOME/.local/share/mic-ai/src/mic_ai.py" "$@"
EOS
chmod +x "$BIN_DIR/mic-ai.new"
mv -f "$BIN_DIR/mic-ai.new" "$BIN_DIR/mic-ai"

say "Building the directional filter plugin"
"$BIN_DIR/mic-ai" build

# ------------------------------------------------------------------ 5. systemd + desktop
say "systemd user units"
mkdir -p "$UNIT_DIR"
install -m 644 "$repo/systemd/$CHAIN_UNIT" "$repo/systemd/$MYVOICE_UNIT" "$UNIT_DIR/"
systemctl --user daemon-reload

say "Desktop entry"
mkdir -p "$APPS_DIR"
sed "s|^Exec=mic-ai |Exec=$BIN_DIR/mic-ai |" "$repo/desktop/$DESKTOP_ID.desktop" > "$APPS_DIR/$DESKTOP_ID.desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q "$APPS_DIR" || true

# ------------------------------------------------------------------ 6. impostor voices
if [ "$impostors" = 1 ]; then
    say "Impostor voices (Multilingual LibriSpeech, CC BY 4.0)"
    MICAI_PYTHON="$APP_DIR/venv/bin/python" "$repo/scripts/fetch-impostors.sh" \
        || echo "   warning: some impostor clips failed; run scripts/fetch-impostors.sh again later"
fi

# ------------------------------------------------------------------ 7. start
if [ "$start" = 1 ]; then
    say "Generating the PipeWire config and starting the chain"
    "$BIN_DIR/mic-ai" setup
    systemctl --user enable "$CHAIN_UNIT"
fi

cat <<EOF

mic-ai is installed.
  mic-ai status              check that the three virtual microphones exist
  mic-ai calibrate           guided calibration (or "Microphone Calibration" in the app grid)
  mic-ai enroll --file F     voiceprint for "only my voice"
  mic-ai mode front          make a virtual microphone the default (optional)
If your microphone is not the Yoga Pro 7 array, set audio.mic_node first: see docs/hardware.md
EOF
case ":$PATH:" in *":$BIN_DIR:"*) ;; *) echo "note: $BIN_DIR is not in your PATH" ;; esac
