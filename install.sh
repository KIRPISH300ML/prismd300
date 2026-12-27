#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "==> Installing rgbd from: $PROJECT_DIR"

if ! command -v openrgb >/dev/null 2>&1; then
    echo "Warning: 'openrgb' is not installed yet. Install it with: sudo pacman -S openrgb"
fi

echo "==> Creating local .venv and installing openrgb-python..."
python3 -m venv "$PROJECT_DIR/.venv"
"$PROJECT_DIR/.venv/bin/pip" install -q -e "$PROJECT_DIR"

echo "==> Installing rgbd-ctl symlink to ~/.local/bin/rgbd-ctl..."
mkdir -p "$HOME/.local/bin"
chmod +x "$PROJECT_DIR/rgbd/cli.py"
ln -sf "$PROJECT_DIR/rgbd/cli.py" "$HOME/.local/bin/rgbd-ctl"

echo "==> Creating default config ~/.config/rgbd/config.toml (if missing)..."
mkdir -p "$HOME/.config/rgbd"
if [ ! -f "$HOME/.config/rgbd/config.toml" ]; then
    cp "$PROJECT_DIR/config.example.toml" "$HOME/.config/rgbd/config.toml"
fi

echo "==> Installing systemd --user units..."
mkdir -p "$HOME/.config/systemd/user"
sed "s|%h/Projects/rgbd|$PROJECT_DIR|g" "$PROJECT_DIR/systemd/rgbd.service" > "$HOME/.config/systemd/user/rgbd.service"
cp "$PROJECT_DIR/systemd/openrgb.service" "$HOME/.config/systemd/user/openrgb.service"
systemctl --user daemon-reload
if command -v openrgb >/dev/null 2>&1; then
    systemctl --user enable --now openrgb.service || true
else
    systemctl --user enable openrgb.service || true
fi
systemctl --user enable --now rgbd.service

if command -v noctalia >/dev/null 2>&1; then
    echo "==> Installing Noctalia v5 plugin (local/rgbd)..."
    mkdir -p "$HOME/.local/share/noctalia/plugins/local"
    ln -sfn "$PROJECT_DIR/noctalia-plugin" "$HOME/.local/share/noctalia/plugins/local/rgbd"
    noctalia msg plugins enable local/rgbd || true
fi

echo ""
echo "Done! Next steps:"
echo "  1. Open OpenRGB GUI once to verify your devices and ARGB zone LED counts."
echo "  2. (Optional) Add matugen/config.snippet.toml to ~/.config/matugen/config.toml."
echo "  3. Add the 'local/rgbd:bar' widget to your Noctalia bar."
