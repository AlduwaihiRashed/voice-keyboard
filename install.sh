#!/usr/bin/env bash
# Install or remove voice-keyboard for the current user. Safe to re-run.
#   ./install.sh               install / update
#   ./install.sh --uninstall   remove everything this script added (packages and models stay)
set -euo pipefail

PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BINDS="${HYPR_BINDS:-$HOME/.config/hypr/config/binds.lua}"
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
missing=()
for c in wl-copy wl-paste hyprctl notify-send pw-play; do command -v "$c" >/dev/null || missing+=("$c"); done
[ -x "$UV" ] || { warn "uv not found. Install: sudo pacman -S uv  (or: curl -LsSf https://astral.sh/uv/install.sh | sh)"; exit 1; }
[ ${#missing[@]} -eq 0 ] || { warn "Missing: ${missing[*]}"; exit 1; }
command -v wtype >/dev/null || warn "wtype not installed (optional typing method): sudo pacman -S wtype"
command -v ollama >/dev/null || warn "ollama not installed (AI polish disabled until it is): sudo pacman -S ollama-cuda"

say "Creating the Python 3.12 environment"
(cd "$PROJECT" && "$UV" sync --quiet)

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

if [ -f "$BINDS" ]; then
    say "Adding Right Alt binds to $BINDS"
    [ -f "$BACKUP" ] || cp -p "$BINDS" "$BACKUP"
    remove_block
    { echo; cat "$PROJECT/packaging/hypr-binds.lua"; } >>"$BINDS"
    if ! reload_hypr; then
        warn "Restoring binds.lua without the voice-keyboard block"
        remove_block; reload_hypr || true
        exit 1
    fi
else
    warn "$BINDS not found; add packaging/hypr-binds.lua to your Hyprland config yourself"
fi

say "Installed. The speech model downloads on first start (about 1.6 GB):"
echo "    journalctl --user -u voice-keyboard -f"
echo "    vk status"
