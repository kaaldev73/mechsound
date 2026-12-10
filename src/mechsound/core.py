"""Platform-independent part of mechsound: config, soundpacks, mixer, CLI."""
import argparse
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

__doc__ += "\n\n`mechsound daemon` listens for key and mouse events and plays slices of a Mechvibes-format\nsoundpack. Every other subcommand just edits config.json, which the daemon watches."

if sys.platform == "win32":
    CONFIG_DIR = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) / "mechsound"
    DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "mechsound"
    PACK_ROOTS = [DATA_DIR / "soundpacks", Path(sys.executable).parent / "soundpacks"]
else:
    CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "mechsound"
    _data = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
    DATA_DIR = _data / "mechsound"
    PACK_ROOTS = [DATA_DIR / "soundpacks", _data / "mechvibes" / "soundpacks", Path("/usr/share/mechvibes/soundpacks")]
PACK_ROOTS = [Path(p) for p in os.environ.get("MECHSOUND_PACKS", "").split(os.pathsep) if p] + PACK_ROOTS
PACK_ROOTS.append(Path(__file__).resolve().parents[2] / "soundpacks")  # packs shipped beside a checkout/plugin
CONFIG = CONFIG_DIR / "config.json"

DEFAULTS = {
    "enabled": True,
    "keyboard_pack": "cherrymx-blue-abs",
    "mouse_pack": "cherrymx-blue-abs",
    "volume": 60,
    "mouse_volume": 60,
}
RATE = 48000
MAX_VOICES = 32
# A keyboard pack used for the mouse has no Mouse* entries; borrow these key sounds instead.
MOUSE_AS_KEY = {"MouseLeft": "Enter", "MouseRight": "Backspace", "MouseMiddle": "Space"}


# ---------------------------------------------------------------- config

def load_config():
    cfg = dict(DEFAULTS)
    try:
        cfg.update(json.loads(CONFIG.read_text()))
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg):
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n")
    for attempt in range(5):
        try:
            tmp.replace(CONFIG)  # atomic, so the daemon never reads a half-written file
            return
        except PermissionError:  # Windows: the daemon may have the file open for a moment
            if attempt == 4:
                raise
            time.sleep(0.05)


def list_packs(kind):
    seen = {}
    for root in PACK_ROOTS:
        d = root / kind
        if d.is_dir():
            for p in sorted(d.iterdir()):
                if (p / "config.json").is_file():
                    seen.setdefault(p.name, p)
    return seen


def mouse_packs():
    """Mouse packs, plus every keyboard pack (mechanical switch clicks for the mouse)."""
    return {**list_packs("mouse"), **list_packs("keyboard")}


def packs_for(kind):
    return mouse_packs() if kind == "mouse" else list_packs(kind)


# ---------------------------------------------------------------- audio

def decode(path, np):
    """Decode any audio file to float32 stereo at RATE."""
    try:
        import soundfile as sf
        data, sr = sf.read(str(path), dtype="float32", always_2d=True)
        if sr != RATE:
            n = int(len(data) * RATE / sr)
            x = np.linspace(0, len(data) - 1, n)
            data = np.stack([np.interp(x, np.arange(len(data)), data[:, c]) for c in range(data.shape[1])], axis=1)
        if data.shape[1] == 1:
            data = np.repeat(data, 2, axis=1)
        return np.ascontiguousarray(data[:, :2], dtype="float32")
    except Exception:
        out = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "2", "-ar", str(RATE), "-"],
                             capture_output=True, check=True).stdout
        return np.frombuffer(out, dtype="float32").reshape(-1, 2).copy()


class Pack:
    def __init__(self, path, np):
        meta = json.loads((path / "config.json").read_text())
        self.name = meta.get("name", path.name)
        self.defs = {k: v["timing"] for k, v in meta["definitions"].items() if v.get("timing")}
        if meta.get("definition_method", "single") != "single" or not self.defs:
            raise ValueError("only single-file packs are supported")
        self.audio = decode(path / meta["audio_file"], np)
        self.np = np
        self.cache = {}

    def slice(self, key, release):
        timing = self.defs.get(key) or self.defs.get(MOUSE_AS_KEY.get(key))
        if timing is None:  # key missing from this pack: borrow a stable stand-in
            timing = self.defs[sorted(self.defs)[sum(map(ord, key)) % len(self.defs)]]
        span = timing[1 if release and len(timing) > 1 else 0]
        ck = tuple(span)
        if ck not in self.cache:
            s, e = int(span[0] * RATE / 1000), int(span[1] * RATE / 1000)
            clip = self.audio[s:e].copy()
            fade = min(len(clip), int(RATE * 0.003))
            if fade:
                clip[-fade:] *= self.np.linspace(1, 0, fade, dtype="float32")[:, None]
            self.cache[ck] = clip
        return self.cache[ck]


class Mixer:
    def __init__(self, np, sd):
        self.np = np
        self.voices = []
        self.lock = threading.Lock()
        self.stream = sd.OutputStream(samplerate=RATE, channels=2, dtype="float32", latency="low",
                                      blocksize=256, callback=self.callback)

    def play(self, clip, gain):
        with self.lock:
            if len(self.voices) >= MAX_VOICES:
                self.voices.pop(0)
            self.voices.append([clip, 0, gain])

    def callback(self, out, frames, _time, _status):
        out.fill(0)
        with self.lock:
            alive = []
            for v in self.voices:
                clip, pos, gain = v
                n = min(frames, len(clip) - pos)
                out[:n] += clip[pos:pos + n] * gain
                v[1] += n
                if v[1] < len(clip):
                    alive.append(v)
            self.voices = alive
        self.np.clip(out, -1, 1, out=out)


def debug_log(cfg, message):
    """Append to debug.log when `mechsound debug on` is set (config key "debug")."""
    if not cfg.get("debug"):
        return
    import time
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with open(DATA_DIR / "debug.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')} {message}\n")
    except OSError:
        pass


class Engine:
    """Owns the audio stream, loaded packs and live config. Backends feed it events."""

    def __init__(self):
        import numpy as np
        import sounddevice as sd
        self.np = np
        self.mixer = Mixer(np, sd)
        self.mixer.stream.start()
        self.packs = {}
        self.cfg = load_config()
        self.kb = self.mouse = False
        self.mtime = None
        self.reload()

    def get_pack(self, kind, name):
        if not name:
            return False
        if (kind, name) not in self.packs:
            path = packs_for(kind).get(name)
            try:
                self.packs[(kind, name)] = Pack(path, self.np) if path else False
            except Exception as exc:
                print(f"mechsound: cannot load {kind} pack {name!r}: {exc}", file=sys.stderr)
                self.packs[(kind, name)] = False
        return self.packs[(kind, name)]

    def reload(self):
        """Re-read config.json if it changed. Cheap enough to call every loop."""
        try:
            mtime = CONFIG.stat().st_mtime
        except OSError:
            mtime = 0.0
        if mtime == self.mtime:
            return
        self.mtime = mtime
        self.cfg = load_config()
        self.kb = self.get_pack("keyboard", self.cfg["keyboard_pack"])
        self.mouse = self.get_pack("mouse", self.cfg["mouse_pack"])

    def event(self, kind, name, release):
        cfg = self.cfg
        pack = self.kb if kind == "keyboard" else self.mouse
        if not cfg["enabled"] or not pack or not name:
            debug_log(cfg, f"  not played: enabled={cfg['enabled']} pack={bool(pack)} name={name!r}")
            return
        vol = cfg["volume"] if kind == "keyboard" else cfg["mouse_volume"]
        clip = pack.slice(name, release)
        debug_log(cfg, f"  played {name} {'up' if release else 'down'} clip={len(clip)} samples vol={vol} "
                       f"voices={len(self.mixer.voices)}")
        self.mixer.play(clip, max(0.0, min(vol, 100)) / 100)

    def close(self):
        self.mixer.stream.stop()


# ---------------------------------------------------------------- cli

def backend():
    if sys.platform == "win32":
        from . import backend_windows as b
    else:
        from . import backend_linux as b
    return b


def cycle(names, current, step):
    if not names:
        return None
    i = names.index(current) if current in names else -1
    return names[(i + step) % len(names)]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="mechsound", description="Mechanical keyboard and mouse click sounds.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    dm = sub.add_parser("daemon", help="run the sound daemon in the foreground")
    dm.add_argument("--die-with-parent", action="store_true", help="exit when the launching process exits (Linux)")
    sub.add_parser("install-service", help="start automatically at login (Windows)")
    sub.add_parser("uninstall-service", help="remove the login autostart (Windows)")
    for c in ("toggle", "on", "off"):
        sub.add_parser(c)
    dbg = sub.add_parser("debug", help="log every key event the daemon handles to debug.log")
    dbg.add_argument("state", choices=("on", "off"))
    st = sub.add_parser("status")
    st.add_argument("--json", action="store_true")
    ls = sub.add_parser("list")
    ls.add_argument("--mouse", action="store_true")
    pk = sub.add_parser("pack", help="NAME, or next / prev")
    pk.add_argument("name")
    pk.add_argument("--mouse", action="store_true", help="change the mouse pack (default: keyboard)")
    vo = sub.add_parser("volume", help="0-100, or +N / -N")
    vo.add_argument("value")
    vo.add_argument("--mouse", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "daemon":
        return backend().run_daemon(die_with_parent=a.die_with_parent)
    if a.cmd == "install-service":
        return backend().install_service()
    if a.cmd == "uninstall-service":
        return backend().uninstall_service()

    cfg = load_config()
    kind = "mouse" if getattr(a, "mouse", False) else "keyboard"
    if a.cmd == "toggle":
        cfg["enabled"] = not cfg["enabled"]
    elif a.cmd in ("on", "off"):
        cfg["enabled"] = a.cmd == "on"
    elif a.cmd == "debug":
        cfg["debug"] = a.state == "on"
        if cfg["debug"]:
            print(f"WARNING: this records every key you press (including typed text) to {DATA_DIR / 'debug.log'}.\n"
                  "Turn it off with `mechsound debug off` and delete that file when done.")
    elif a.cmd == "list":
        for name in packs_for(kind):
            print(("* " if name == cfg[kind + "_pack"] else "  ") + name)
        return
    elif a.cmd == "status":
        out = dict(cfg, running=backend().service_active())
        print(json.dumps(out) if a.json else "\n".join(f"{k}: {v}" for k, v in out.items()))
        return
    elif a.cmd == "pack":
        names = list(packs_for(kind))
        key = kind + "_pack"
        if a.name in ("next", "prev"):
            cfg[key] = cycle(names, cfg[key], 1 if a.name == "next" else -1)
        elif a.name in names or (kind == "mouse" and a.name in ("", "none")):
            cfg[key] = "" if a.name == "none" else a.name
        else:
            sys.exit(f"mechsound: unknown {kind} pack {a.name!r} (try `mechsound list`)")
    elif a.cmd == "volume":
        key = "mouse_volume" if kind == "mouse" else "volume"
        v = a.value
        cfg[key] = max(0, min(100, cfg[key] + int(v) if v[0] in "+-" else int(v)))
    save_config(cfg)


if __name__ == "__main__":
    main()
