"""Linux backend: reads key and button events straight from /dev/input via evdev."""
import ctypes
import fcntl
import os
import selectors
import signal
import sys
import threading
import time
from pathlib import Path

from . import core

# evdev KEY_* suffix -> Mechvibes (web KeyboardEvent.code style) name
KEY_NAMES = {
    "ESC": "Escape", "MINUS": "Minus", "EQUAL": "Equal", "BACKSPACE": "Backspace", "TAB": "Tab",
    "LEFTBRACE": "BracketLeft", "RIGHTBRACE": "BracketRight", "ENTER": "Enter",
    "LEFTCTRL": "ControlLeft", "RIGHTCTRL": "ControlRight", "SEMICOLON": "Semicolon",
    "APOSTROPHE": "Quote", "GRAVE": "Backquote", "LEFTSHIFT": "ShiftLeft", "RIGHTSHIFT": "ShiftRight",
    "BACKSLASH": "Backslash", "COMMA": "Comma", "DOT": "Period", "SLASH": "Slash",
    "LEFTALT": "AltLeft", "RIGHTALT": "AltRight", "SPACE": "Space", "CAPSLOCK": "CapsLock",
    "NUMLOCK": "NumLock", "SCROLLLOCK": "ScrollLock", "SYSRQ": "PrintScreen", "PAUSE": "Pause",
    "HOME": "Home", "END": "End", "UP": "ArrowUp", "DOWN": "ArrowDown", "LEFT": "ArrowLeft",
    "RIGHT": "ArrowRight", "PAGEUP": "PageUp", "PAGEDOWN": "PageDown", "INSERT": "Insert",
    "DELETE": "Delete", "LEFTMETA": "MetaLeft", "RIGHTMETA": "MetaRight", "COMPOSE": "ContextMenu",
    "KPASTERISK": "NumpadMultiply", "KPMINUS": "NumpadSubtract", "KPPLUS": "NumpadAdd",
    "KPDOT": "NumpadDecimal", "KPENTER": "NumpadEnter", "KPSLASH": "NumpadDivide",
}
MOUSE_NAMES = {"BTN_LEFT": "MouseLeft", "BTN_RIGHT": "MouseRight", "BTN_MIDDLE": "MouseMiddle"}


def key_name(evdev_name):
    suffix = evdev_name[4:]
    if suffix in KEY_NAMES:
        return KEY_NAMES[suffix]
    if len(suffix) == 1 and suffix.isalpha():
        return "Key" + suffix
    if suffix.isdigit():
        return "Digit" + suffix
    if suffix.startswith("KP") and suffix[2:].isdigit():
        return "Numpad" + suffix[2:]
    if suffix.startswith("F") and suffix[1:].isdigit():
        return suffix
    return None


# Exit codes the Omarchy plugin's Service.qml reacts to.
EXIT_MISSING_PACKAGES = 3
EXIT_NO_INPUT_ACCESS = 4

LOCK_PATH = Path(os.environ.get("XDG_RUNTIME_DIR", "/tmp")) / "mechsound.lock"


def _lock():
    """Take the single-instance lock, or return None if a daemon already holds it."""
    f = open(LOCK_PATH, "a+")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        return None
    return f


MEDIA_KEYS = ("KEY_VOLUMEUP", "KEY_VOLUMEDOWN", "KEY_MUTE", "KEY_BRIGHTNESSUP", "KEY_BRIGHTNESSDOWN",
              "KEY_PLAYPAUSE", "KEY_MICMUTE", "KEY_KBDILLUMUP", "KEY_KBDILLUMDOWN")


def classify_caps(caps, ecodes):
    """'keyboard', 'mouse' or None for a device's EV_KEY capability list."""
    if ecodes.KEY_A in caps and ecodes.KEY_SPACE in caps:
        return "keyboard"
    if ecodes.BTN_LEFT in caps:
        return "mouse"
    # Fn-row / media keys often arrive on a separate "Consumer Control" or hotkey device.
    if any(getattr(ecodes, k, None) in caps for k in MEDIA_KEYS):
        return "keyboard"
    return None


def service_active():
    f = _lock()
    if f is None:
        return True
    f.close()  # releases the lock we just probed with
    return False


def install_service():
    sys.exit("mechsound: on Linux this is an Omarchy plugin; enable it with `omarchy plugin enable`")


uninstall_service = install_service


def run_daemon(die_with_parent=False):
    try:
        import evdev
        from evdev import ecodes
        import numpy, sounddevice, soundfile  # noqa: F401  (only checking they are installed)
    except ImportError as exc:
        print("mechsound: missing package (%s). Install with: "
              "omarchy pkg add python-evdev python-numpy python-sounddevice python-soundfile" % exc, file=sys.stderr)
        sys.exit(EXIT_MISSING_PACKAGES)

    lock = _lock()
    if lock is None:
        print("mechsound: another daemon is already running", file=sys.stderr)
        sys.exit(0)
    if die_with_parent:  # PR_SET_PDEATHSIG: SIGTERM us if omarchy-shell goes away
        ctypes.CDLL(None).prctl(1, signal.SIGTERM)

    code_name = {}
    for name in dir(ecodes):
        if name.startswith("KEY_"):
            code = getattr(ecodes, name)
            if code == 0 or not isinstance(code, int):  # KEY_RESERVED
                continue
            # Unmapped keys (volume, brightness...) keep their evdev name; Pack.slice
            # then borrows a stable stand-in sound for them.
            code_name.setdefault(code, key_name(name) or name[4:].title())
    for name, kn in MOUSE_NAMES.items():
        code_name[getattr(ecodes, name)] = kn

    engine = core.Engine()

    def classify(dev):
        return classify_caps(dev.capabilities().get(ecodes.EV_KEY, []), ecodes)

    sel = selectors.DefaultSelector()
    open_paths = {}

    denied = []

    def scan():
        denied.clear()
        for path in evdev.list_devices():
            if path in open_paths:
                continue
            try:
                dev = evdev.InputDevice(path)
                kind = classify(dev)
            except PermissionError:
                denied.append(path)
                continue
            except OSError:
                continue
            if kind:
                open_paths[path] = kind
                sel.register(dev, selectors.EVENT_READ, (kind, path))
            else:
                dev.close()

    recent = {}

    def handle(kind, path, ev):
        if ev.type != ecodes.EV_KEY or ev.value == 2:  # ignore auto-repeat
            return
        core.debug_log(engine.cfg, f"{path} {kind} code={ev.code} name={code_name.get(ev.code)!r} value={ev.value}")
        # The same hotkey can be reported by several devices (WMI, HID, keyboard): play it once.
        now = time.monotonic()
        if now - recent.get((ev.code, ev.value), 0.0) < 0.02:
            core.debug_log(engine.cfg, "  dropped: duplicate within 20 ms")
            return
        recent[(ev.code, ev.value)] = now
        name = code_name.get(ev.code)
        if kind == "mouse" and not (name or "").startswith("Mouse"):
            return
        engine.event(kind, name, ev.value == 0)

    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())

    last_scan = 0.0
    while not stop.is_set():
        engine.reload()
        if time.monotonic() - last_scan > 3:
            scan()
            last_scan = time.monotonic()
            if denied and not open_paths:
                print("mechsound: cannot read /dev/input; add yourself to the input group: "
                      "sudo usermod -aG input $USER, then log out and back in", file=sys.stderr)
                sys.exit(EXIT_NO_INPUT_ACCESS)
        for key, _ in sel.select(timeout=0.5):
            kind, path = key.data
            try:
                for ev in key.fileobj.read():
                    handle(kind, path, ev)
            except (OSError, BlockingIOError):
                sel.unregister(key.fileobj)  # unplugged
                key.fileobj.close()
                open_paths.pop(path, None)
    engine.close()
