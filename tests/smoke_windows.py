"""Windows-only smoke test run in CI: imports, tray menu, tray icon drawing, single-instance mutex."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pystray  # noqa: E402
from pynput import keyboard, mouse  # noqa: E402

from mechsound import backend_windows as b  # noqa: E402

for enabled in (True, False):
    img = b._tray_image(enabled)
    assert img.size == (64, 64), img.size

menu = b._tray_menu(pystray, lambda: None)
labels = [item.text for item in menu.items if not item.text == "- - - -"]
print("tray menu:", labels)
assert "Quit" in labels and "Enabled" in labels

assert not b.service_active()
assert b._acquire_single_instance()
assert b.service_active()

command = b._daemon_command()
assert command[-1] == "daemon" and Path(command[0]).name.lower().startswith("python"), command

b.uninstall_service()  # nothing registered: must report that, not crash

# Informational only: a hosted runner may not allow global hooks.
try:
    listeners = [keyboard.Listener(on_press=lambda k: None), mouse.Listener(on_click=lambda *a: None)]
    for listener in listeners:
        listener.start()
    for listener in listeners:
        listener.stop()
    print("pynput hooks: started and stopped")
except Exception as exc:  # noqa: BLE001
    print("pynput hooks unavailable on this runner:", exc)

print("windows smoke test ok")
