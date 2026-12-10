#!/usr/bin/env bash
# Install mechsound for the current user. Needs: python-evdev python-numpy
# python-sounddevice python-soundfile, and membership of the `input` group.
set -euo pipefail

src="$(cd "$(dirname "$0")" && pwd)"

install -Dm755 "$src/bin/mechsound" "$HOME/.local/bin/mechsound"
install -Dm644 "$src/systemd/mechsound.service" "$HOME/.config/systemd/user/mechsound.service"

plugin="$HOME/.config/omarchy/plugins/local.mechsound"
mkdir -p "$plugin"
install -m644 "$src"/plugin/local.mechsound/* "$plugin/"

systemctl --user daemon-reload
systemctl --user enable --now mechsound.service

echo "Installed. Add the widget with: omarchy bar move local.mechsound --section right"
