# Credits

## Mechvibes

mechsound exists because of [Mechvibes](https://mechvibes.com) by Hai Nguyen
([hainguyents13/mechvibes](https://github.com/hainguyents13/mechvibes)).

- **Soundpacks.** Everything in [`soundpacks/`](soundpacks) (the 11 keyboard packs and 4 mouse packs: sounds,
  images and config files) was recorded and made by Hai Nguyen and is licensed under
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The licence text from Mechvibes is kept in
  [`soundpacks/LICENSE`](soundpacks/LICENSE). Credit line requested by the author:
  **"Keyboard sounds from Mechvibes (https://mechvibes.com)"**. The packs were copied unmodified from
  Mechvibes 3.5.11.
- **Soundpack format.** mechsound reads Mechvibes' single-file pack format (`config.json` with per-key
  `[start, end]` millisecond timings into one audio file), so packs made for Mechvibes work here.
- **Idea.** Mechvibes is MIT licensed; mechsound is an independent, unaffiliated reimplementation for
  Omarchy and does not contain Mechvibes application code.

## Libraries

[python-evdev](https://github.com/gvalkov/python-evdev), [NumPy](https://numpy.org),
[python-sounddevice](https://python-sounddevice.readthedocs.io), [python-soundfile](https://github.com/bastibe/python-soundfile),
and, for the Windows backend, [pynput](https://github.com/moses-palmer/pynput) and
[pystray](https://github.com/moses-palmer/pystray). Each is used under its own licence.
