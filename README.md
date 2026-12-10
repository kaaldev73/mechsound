# mechsound

Mechanical keyboard **and mouse click** sounds, as an [Omarchy](https://omarchy.org/) shell plugin.
Reads [Mechvibes](https://mechvibes.com/)-format soundpacks and ships Mechvibes' own sounds (see [Credits](#credits)). A Windows version (tray app) is in progress
and has not been tested on Windows yet.

The plugin has two parts:
- a **service** that keeps a small Python daemon running while the shell runs (it reads `/dev/input`
  through evdev and mixes clips with low latency);
- a **bar widget**: left-click toggles, right-click next keyboard pack, middle-click next mouse
  pack, scroll changes the volume.

## Install (Omarchy)

```bash
omarchy pkg add python-evdev python-numpy python-sounddevice python-soundfile
sudo usermod -aG input $USER        # once; then log out and back in
omarchy plugin add https://github.com/kaaldev73/mechsound.git --enable
```

### Dependencies

| What | Why |
|---|---|
| `python-evdev` | read key and mouse button events from `/dev/input` |
| `python-numpy`, `python-soundfile` | decode and mix the soundpack audio |
| `python-sounddevice` (needs PortAudio) | play audio through PipeWire/PulseAudio/ALSA |
| membership of the `input` group | permission to read `/dev/input` (key presses only trigger a sound; nothing is stored or sent anywhere) |

Nothing is installed or changed for you: the plugin installer only clones files. The plugin only writes its
own settings file, `~/.config/mechsound/config.json`.

If something is missing the service shows a notification saying what to run.
The plugin is a plain git checkout in `~/.config/omarchy/plugins/`, so `omarchy plugin update` upgrades it.

### Soundpacks

15 packs (11 keyboard, 4 mouse; 18 MB) are bundled in `soundpacks/`. Keyboard sounds from
[Mechvibes](https://mechvibes.com), by Hai Nguyen, licensed
[CC BY 4.0](soundpacks/LICENSE). The code in this repo is MIT; the sounds keep their own licence.

To add more, put Mechvibes-format packs in
`~/.local/share/mechsound/soundpacks/{keyboard,mouse}/<pack>/` (a `config.json` plus one audio file).
Also searched: `~/.local/share/mechvibes/soundpacks` and `/usr/share/mechvibes/soundpacks`.
Only single-file packs (`definition_method: "single"`) work.

## Remove

```bash
omarchy plugin remove io.github.kaaldev73.mechsound
rm -rf ~/.config/mechsound ~/.local/share/mechsound   # optional: settings and any extra packs you added
```

## Command line

```bash
python3 ~/.config/omarchy/plugins/io.github.kaaldev73.mechsound/bin/mechsound <command>

toggle | on | off
list [--mouse]
pack cherrymx-brown-abs            # or: next / prev
pack wooden --mouse                # or: none, or any keyboard pack for mechanical mouse clicks
                                   # (left=Enter, right=Backspace, middle=Space)
volume 70                          # or: +5 / -5   (add --mouse for clicks)
status --json
```

Settings live in `~/.config/mechsound/config.json`; the daemon applies changes immediately.

## Troubleshooting

- **Fn-row keys are silent (F1–F12):** on many laptop and wireless keyboards the F-row sends media functions
  (volume, brightness...) by default, and some of those never reach Linux at all. Press **Fn+Esc** to toggle
  Fn-lock so the row sends real F1–F12, which all have sounds. The Fn key by itself is handled inside the
  keyboard and cannot be heard by any software.
- `mechsound debug on` logs every key you press to `~/.local/share/mechsound/debug.log` for diagnosing missing
  sounds. Turn it off with `mechsound debug off` and delete the file afterwards.
- No sound: `python3 .../bin/mechsound status` should say `running: True`. If not, run
  `python3 .../bin/mechsound daemon` in a terminal to see the error.
- Daemon exit code 3 means missing Python packages, 4 means no access to `/dev/input`.

## Credits

Keyboard sounds from Mechvibes (https://mechvibes.com), by Hai Nguyen, CC BY 4.0. mechsound reads the
Mechvibes soundpack format and is not affiliated with Mechvibes. Full credits in [CREDITS.md](CREDITS.md).

## License

Code: MIT. Bundled soundpacks: CC BY 4.0 (see `soundpacks/LICENSE`).
