#!/usr/bin/env bash
# Install or remove voice-keyboard for the current user. Safe to re-run.
#   ./install.sh               install / update
#   ./install.sh --uninstall   remove everything this script added (packages and models stay)
set -euo pipefail

PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HYPR_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/hypr"
# Where the binds go: $HYPR_BINDS, else a split config/binds.lua, else hyprland.lua.
if [ -n "${HYPR_BINDS:-}" ]; then BINDS="$HYPR_BINDS"
elif [ -f "$HYPR_DIR/config/binds.lua" ]; then BINDS="$HYPR_DIR/config/binds.lua"
else BINDS="$HYPR_DIR/hyprland.lua"
fi
BACKUP="$BINDS.bak-voicekbd"
UNIT_DIR="$HOME/.config/systemd/user"
UNIT="$UNIT_DIR/voice-keyboard.service"
BIN="$HOME/.local/bin/vk"
START='-- >>> voice-keyboard'
END='-- <<< voice-keyboard'
UV="$(command -v uv || echo "$HOME/.local/bin/uv")"

say() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!!\033[0m %s\n' "$*"; }

remove_block() {
    [ -f "$BINDS" ] || return 0
    if grep -qF -e "$START" "$BINDS"; then
        awk -v s="$START" -v e="$END" 'index($0,s)==1{skip=1} !skip{print} index($0,e)==1{skip=0}' "$BINDS" >"$BINDS.vk-tmp"
        # drop the blank line we added before the block
        sed -i -e :a -e '/^\n*$/{$d;N;ba' -e '}' "$BINDS.vk-tmp"
        mv "$BINDS.vk-tmp" "$BINDS"
    fi
}

reload_hypr() {
    if command -v hyprctl >/dev/null && [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ]; then
        hyprctl reload >/dev/null
        sleep 0.5
        local errs
        errs="$(hyprctl configerrors 2>/dev/null | grep -v '^$' || true)"
        if [ -n "$errs" ]; then
            warn "Hyprland reports config errors:"; echo "$errs"
            return 1
        fi
    fi
}

if [ "${1:-}" = "--uninstall" ]; then
    say "Stopping and removing the service"
    systemctl --user disable --now voice-keyboard.service 2>/dev/null || true
    rm -f "$UNIT"; systemctl --user daemon-reload
    say "Removing $BIN"
    [ -L "$BIN" ] && rm -f "$BIN"
    say "Removing the Hyprland bind block"
    remove_block; reload_hypr || true
    say "Done. Left in place: $BACKUP, ~/.config/voice-keyboard, ~/.local/state/voice-keyboard, downloaded models, packages."
    exit 0
fi

say "Checking dependencies"
[ -f "$BINDS" ] || { warn "$BINDS not found. A Lua Hyprland config is required (hyprland.conf is not supported). Set HYPR_BINDS=/path/to/file.lua if yours is elsewhere."; exit 1; }
# Keep the talk key from an earlier install unless a new one is given.
PTT="${PTT_KEYCODE:-$(sed -n 's/^ *local PTT = \([0-9]*\).*/\1/p' "$BINDS" | head -n1)}"
PTT="${PTT:-108}"
[[ "$PTT" =~ ^[0-9]+$ ]] || { warn "PTT_KEYCODE must be a number"; exit 1; }
missing=()
for c in wl-copy wl-paste hyprctl notify-send pw-play; do command -v "$c" >/dev/null || missing+=("$c"); done
[ -x "$UV" ] || { warn "uv not found. Install: sudo pacman -S uv  (or: curl -LsSf https://astral.sh/uv/install.sh | sh)"; exit 1; }
libs="$(PATH="$PATH:/sbin:/usr/sbin" ldconfig -p 2>/dev/null || true)"
[[ "$libs" == *libportaudio* ]] || missing+=("PortAudio")
[ ${#missing[@]} -eq 0 ] || { warn "Missing: ${missing[*]} (see Requirements in README.md)"; exit 1; }
command -v wtype >/dev/null || warn "wtype not installed (optional typing method)"
command -v ollama >/dev/null || warn "ollama not installed (AI polish disabled until it is)"

say "Creating the Python 3.12 environment"
extra=()
if command -v nvidia-smi >/dev/null && nvidia-smi -L >/dev/null 2>&1; then
    say "NVIDIA GPU found: including the CUDA libraries"
    extra=(--extra cuda)
else
    say "No NVIDIA GPU found: speech recognition will run on the CPU"
fi
(cd "$PROJECT" && "$UV" sync --quiet --no-dev "${extra[@]}")

say "Linking $BIN"
mkdir -p "$(dirname "$BIN")"
ln -sfn "$PROJECT/.venv/bin/vk" "$BIN"

say "Writing the default config (if none exists)"
"$PROJECT/.venv/bin/vk" config

say "Installing the systemd user service"
mkdir -p "$UNIT_DIR"
sed "s|@PROJECT@|$PROJECT|g" "$PROJECT/packaging/voice-keyboard.service" >"$UNIT"
systemctl --user daemon-reload
systemctl --user enable voice-keyboard.service >/dev/null
systemctl --user restart voice-keyboard.service

say "Adding the binds to $BINDS (talk key: keycode $PTT)"
[ -f "$BACKUP" ] || cp -p "$BINDS" "$BACKUP"
remove_block
{ echo; sed "s/@PTT@/$PTT/" "$PROJECT/packaging/hypr-binds.lua"; } >>"$BINDS"
if ! reload_hypr; then
    warn "Removing the voice-keyboard block again"
    remove_block; reload_hypr || true
    exit 1
fi

say "Installed. The speech model downloads on first start (up to 1.6 GB):"
echo "    journalctl --user -u voice-keyboard -f"
echo "    vk status"
