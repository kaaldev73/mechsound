# mechsound

Mechanical keyboard **and mouse click** sounds for Linux, with a widget for the
Omarchy top bar. Reads [Mechvibes](https://mechvibes.com/)-format soundpacks.

- `mechsound daemon` reads `/dev/input` (no root, just the `input` group) and mixes
  clips through PipeWire with low latency.
- `mechsound` CLI edits `~/.config/mechsound/config.json`; the daemon picks changes up live.
- Bar widget: left-click toggles, right-click next keyboard pack, middle-click next
  mouse pack, scroll changes volume.

## Install

```bash
omarchy pkg add python-evdev python-numpy python-sounddevice python-soundfile
./install.sh
omarchy bar move local.mechsound --section right
```

## Usage

```bash
mechsound toggle | on | off
mechsound list [--mouse]
mechsound pack cherrymx-brown-abs      # or: next / prev
mechsound pack wooden --mouse          # or: none, or any keyboard pack for
                                       # mechanical clicks (left=Enter, right=Backspace, middle=Space)
mechsound volume 70                    # or: +5 / -5   (add --mouse for clicks)
mechsound status --json
```

Soundpacks are looked up in `~/.local/share/mechsound/soundpacks/{keyboard,mouse}/`,
`~/.local/share/mechvibes/soundpacks/`, then `/usr/share/mechvibes/soundpacks/`.
Only single-file packs (`definition_method: "single"`) are supported.

## License

MIT
