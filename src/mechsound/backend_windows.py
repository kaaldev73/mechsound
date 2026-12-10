"""Windows backend: pynput global hooks plus a pystray tray icon, all in one process.

A real Windows Service runs in session 0 and can neither see your keystrokes nor reach your
speakers, so "background service" here means a hidden per-user app started at logon by Task Scheduler.
"""
import ctypes
import os
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from xml.sax.saxutils import escape

from . import core

TASK_NAME = "mechsound"
MUTEX_NAME = "Local\\mechsound"

# Windows virtual-key code -> Mechvibes (web KeyboardEvent.code style) name.
# Letters, digits, numpad digits and F-keys are handled arithmetically in vk_name().
VK_NAMES = {
    0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x13: "Pause", 0x14: "CapsLock", 0x1B: "Escape",
    0x20: "Space", 0x21: "PageUp", 0x22: "PageDown", 0x23: "End", 0x24: "Home",
    0x25: "ArrowLeft", 0x26: "ArrowUp", 0x27: "ArrowRight", 0x28: "ArrowDown",
    0x2C: "PrintScreen", 0x2D: "Insert", 0x2E: "Delete",
    0x5B: "MetaLeft", 0x5C: "MetaRight", 0x5D: "ContextMenu",
    0x6A: "NumpadMultiply", 0x6B: "NumpadAdd", 0x6D: "NumpadSubtract",
    0x6E: "NumpadDecimal", 0x6F: "NumpadDivide",
    0x90: "NumLock", 0x91: "ScrollLock",
    0xA0: "ShiftLeft", 0xA1: "ShiftRight", 0xA2: "ControlLeft", 0xA3: "ControlRight",
    0xA4: "AltLeft", 0xA5: "AltRight",
    0xBA: "Semicolon", 0xBB: "Equal", 0xBC: "Comma", 0xBD: "Minus", 0xBE: "Period",
    0xBF: "Slash", 0xC0: "Backquote", 0xDB: "BracketLeft", 0xDC: "Backslash",
    0xDD: "BracketRight", 0xDE: "Quote",
}


def vk_name(vk):
    if vk is None:
        return None
    if 0x41 <= vk <= 0x5A:
        return "Key" + chr(vk)
    if 0x30 <= vk <= 0x39:
        return "Digit" + chr(vk)
    if 0x60 <= vk <= 0x69:
        return "Numpad" + str(vk - 0x60)
    if 0x70 <= vk <= 0x7B:
        return "F" + str(vk - 0x6F)
    return VK_NAMES.get(vk)


def _key_vk(key):
    vk = getattr(key, "vk", None)
    if vk is None:  # pynput.keyboard.Key members wrap a KeyCode in .value
        vk = getattr(getattr(key, "value", None), "vk", None)
    return vk


# ---------------------------------------------------------------- process state

def _kernel32():
    return ctypes.WinDLL("kernel32", use_last_error=True)


_mutex = None


def _acquire_single_instance():
    global _mutex
    k = _kernel32()
    k.CreateMutexW.restype = ctypes.c_void_p
    _mutex = k.CreateMutexW(None, False, MUTEX_NAME)
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def service_active():
    k = _kernel32()
    k.OpenMutexW.restype = ctypes.c_void_p
    handle = k.OpenMutexW(0x00100000, False, MUTEX_NAME)  # SYNCHRONIZE
    if handle:
        k.CloseHandle(ctypes.c_void_p(handle))
        return True
    return False


# ---------------------------------------------------------------- autostart (Task Scheduler)

def _daemon_command():
    exe = Path(sys.executable)
    if getattr(sys, "frozen", False):
        windowless = exe.with_name("mechsoundw.exe")
        return str(windowless if windowless.exists() else exe), "daemon"
    pythonw = exe.with_name("pythonw.exe")
    return str(pythonw if pythonw.exists() else exe), "-m mechsound daemon"


def _task_xml(command, arguments):
    user = escape(os.environ.get("USERDOMAIN", "") + "\\" + os.environ.get("USERNAME", ""))
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <Triggers><LogonTrigger><Enabled>true</Enabled><UserId>{user}</UserId></LogonTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>{user}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <RestartOnFailure><Interval>PT1M</Interval><Count>3</Count></RestartOnFailure>
    <Enabled>true</Enabled>
  </Settings>
  <Actions Context="Author"><Exec><Command>{escape(command)}</Command><Arguments>{escape(arguments)}</Arguments></Exec></Actions>
</Task>
"""


def install_service():
    command, arguments = _daemon_command()
    with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False, encoding="utf-16") as f:
        f.write(_task_xml(command, arguments))
    try:
        subprocess.run(["schtasks", "/Create", "/TN", TASK_NAME, "/XML", f.name, "/F"], check=True)
    finally:
        os.unlink(f.name)
    subprocess.run(["schtasks", "/Run", "/TN", TASK_NAME])
    print(f"mechsound will now start at every logon ({command} {arguments})")


def uninstall_service():
    subprocess.run(["schtasks", "/End", "/TN", TASK_NAME], capture_output=True)
    subprocess.run(["schtasks", "/Delete", "/TN", TASK_NAME, "/F"])


# ---------------------------------------------------------------- tray

def _tray_image(enabled):
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    body = (54, 60, 72, 255) if enabled else (90, 90, 90, 255)
    cap = (235, 235, 235, 255) if enabled else (150, 150, 150, 255)
    d.rounded_rectangle((3, 14, 61, 52), radius=8, fill=body)
    for row, (x0, count) in enumerate(((9, 6), (13, 6), (9, 6))):
        for i in range(count):
            x = x0 + i * 8
            y = 19 + row * 9
            d.rounded_rectangle((x, y, x + 6, y + 6), radius=1, fill=cap)
    d.rounded_rectangle((16, 46, 48, 50), radius=1, fill=cap)
    if not enabled:
        d.line((6, 8, 58, 58), fill=(220, 60, 60, 255), width=6)
    return img


def _tray_menu(pystray, refresh_icon):
    Item, Menu = pystray.MenuItem, pystray.Menu

    def update(**changes):
        cfg = core.load_config()
        cfg.update(changes)
        core.save_config(cfg)
        refresh_icon()

    def pack_menu(kind):
        key = kind + "_pack"

        def items():
            for name in core.packs_for(kind):
                yield Item(name, lambda _i, _m, n=name: update(**{key: n}),
                           checked=lambda _m, n=name: core.load_config()[key] == n, radio=True)
        return Menu(items)

    def volume_menu(key):
        def items():
            for v in (0, 25, 50, 75, 100):
                yield Item("Mute" if v == 0 else f"{v}%", lambda _i, _m, v=v: update(**{key: v}),
                           checked=lambda _m, v=v: core.load_config()[key] == v, radio=True)
        return Menu(items)

    return Menu(
        Item("Enabled", lambda _i, _m: update(enabled=not core.load_config()["enabled"]),
             checked=lambda _m: core.load_config()["enabled"], default=True),
        Item("Keyboard sound", pack_menu("keyboard")),
        Item("Keyboard volume", volume_menu("volume")),
        Item("Mouse click sound", pack_menu("mouse")),
        Item("Mouse volume", volume_menu("mouse_volume")),
        Menu.SEPARATOR,
        Item("Quit", lambda icon, _m: icon.stop()),
    )


# ---------------------------------------------------------------- daemon

def run_daemon(die_with_parent=False):
    if not _acquire_single_instance():
        return
    # Built with --noconsole there is no stderr; keep a log instead of crashing on print().
    if sys.stderr is None or not getattr(sys.stderr, "isatty", lambda: False)():
        core.DATA_DIR.mkdir(parents=True, exist_ok=True)
        sys.stderr = open(core.DATA_DIR / "mechsound.log", "a", buffering=1, encoding="utf-8")

    import pystray
    from pynput import keyboard, mouse

    engine = core.Engine()
    down = set()

    def on_press(key):
        vk = _key_vk(key)
        if vk in down:  # Windows repeats key-down while held
            return
        down.add(vk)
        engine.event("keyboard", vk_name(vk), False)

    def on_release(key):
        vk = _key_vk(key)
        down.discard(vk)
        engine.event("keyboard", vk_name(vk), True)

    buttons = {mouse.Button.left: "MouseLeft", mouse.Button.right: "MouseRight", mouse.Button.middle: "MouseMiddle"}

    def on_click(_x, _y, button, pressed):
        name = buttons.get(button)
        if name:
            engine.event("mouse", name, not pressed)

    listeners = [keyboard.Listener(on_press=on_press, on_release=on_release), mouse.Listener(on_click=on_click)]
    for listener in listeners:
        listener.start()

    icon = pystray.Icon("mechsound", _tray_image(engine.cfg["enabled"]), "Mechsound")
    state = {"enabled": engine.cfg["enabled"]}

    def refresh_icon():
        engine.reload()
        if engine.cfg["enabled"] != state["enabled"]:
            state["enabled"] = engine.cfg["enabled"]
            icon.icon = _tray_image(state["enabled"])

    icon.menu = _tray_menu(pystray, refresh_icon)

    stop = threading.Event()

    def watch():  # picks up changes made by the CLI too
        while not stop.wait(0.5):
            refresh_icon()

    threading.Thread(target=watch, daemon=True).start()
    try:
        icon.run()
    finally:
        stop.set()
        for listener in listeners:
            listener.stop()
        engine.close()
