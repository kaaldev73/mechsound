import json
import math
import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import numpy as np  # noqa: E402

from mechsound import backend_windows, core  # noqa: E402


def make_pack(root, kind, name, keys):
    """Write a 2 s, 44.1 kHz mono sine wave plus a Mechvibes-format config.json."""
    d = Path(root) / kind / name
    d.mkdir(parents=True)
    rate = 44100
    samples = (0.5 * np.sin(2 * math.pi * 440 * np.arange(2 * rate) / rate) * 32767).astype("<i2")
    with wave.open(str(d / "sound.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.tobytes())
    defs = {k: {"timing": [[start, start + 80], [start + 80, start + 160]]} for k, start in keys.items()}
    (d / "config.json").write_text(json.dumps({
        "audio_file": "sound.wav", "definition_method": "single", "name": name, "definitions": defs}))
    return d


class PackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = make_pack(self.tmp.name, "keyboard", "test", {"KeyA": 100, "Enter": 500, "Space": 900})
        self.pack = core.Pack(self.path, np)

    def test_audio_is_resampled_to_48k_stereo(self):
        self.assertEqual(self.pack.audio.shape[1], 2)
        self.assertAlmostEqual(len(self.pack.audio), 2 * core.RATE, delta=5)

    def test_slice_length_and_fade(self):
        clip = self.pack.slice("KeyA", release=False)
        self.assertAlmostEqual(len(clip), 80 * core.RATE // 1000, delta=2)
        self.assertGreater(float(np.abs(clip[: len(clip) // 2]).max()), 0.1)
        self.assertLess(abs(float(clip[-1, 0])), 0.01)  # faded out, no click at the end

    def test_release_uses_second_span(self):
        down, up = self.pack.slice("KeyA", False), self.pack.slice("KeyA", True)
        self.assertFalse(np.array_equal(down, up))

    def test_unknown_key_gets_stable_stand_in(self):
        a, b = self.pack.slice("VolumeUp", False), self.pack.slice("VolumeUp", False)
        self.assertGreater(len(a), 0)
        self.assertTrue(np.array_equal(a, b))

    def test_mouse_buttons_borrow_key_sounds(self):
        self.assertTrue(np.array_equal(self.pack.slice("MouseLeft", False), self.pack.slice("Enter", False)))
        self.assertTrue(np.array_equal(self.pack.slice("MouseMiddle", False), self.pack.slice("Space", False)))

    def test_multi_file_packs_are_rejected(self):
        cfg = json.loads((self.path / "config.json").read_text())
        cfg["definition_method"] = "multi"
        (self.path / "config.json").write_text(json.dumps(cfg))
        with self.assertRaises(ValueError):
            core.Pack(self.path, np)


class ConfigAndCliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        make_pack(root / "packs", "keyboard", "alpha", {"KeyA": 100})
        make_pack(root / "packs", "keyboard", "beta", {"KeyA": 100})
        make_pack(root / "packs", "mouse", "click", {"MouseLeft": 100})
        patches = [mock.patch.object(core, "CONFIG", root / "cfg" / "config.json"),
                   mock.patch.object(core, "PACK_ROOTS", [root / "packs"])]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def test_defaults_when_missing(self):
        self.assertEqual(core.load_config(), core.DEFAULTS)

    def test_roundtrip_and_no_temp_file_left(self):
        core.save_config({**core.DEFAULTS, "volume": 33})
        self.assertEqual(core.load_config()["volume"], 33)
        self.assertEqual([p.name for p in core.CONFIG.parent.iterdir()], ["config.json"])

    def test_volume_commands_clamp(self):
        core.main(["volume", "90"])
        core.main(["volume", "+50"])
        self.assertEqual(core.load_config()["volume"], 100)
        core.main(["volume", "-500"])
        self.assertEqual(core.load_config()["volume"], 0)
        core.main(["volume", "40", "--mouse"])
        self.assertEqual(core.load_config()["mouse_volume"], 40)

    def test_toggle(self):
        core.main(["off"])
        self.assertFalse(core.load_config()["enabled"])
        core.main(["toggle"])
        self.assertTrue(core.load_config()["enabled"])

    def test_pack_cycling_and_unknown(self):
        core.main(["pack", "alpha"])
        core.main(["pack", "next"])
        self.assertEqual(core.load_config()["keyboard_pack"], "beta")
        core.main(["pack", "next"])
        self.assertEqual(core.load_config()["keyboard_pack"], "alpha")
        with self.assertRaises(SystemExit):
            core.main(["pack", "nope"])

    def test_mouse_can_use_keyboard_packs_or_none(self):
        self.assertEqual(set(core.mouse_packs()), {"alpha", "beta", "click"})
        core.main(["pack", "alpha", "--mouse"])
        self.assertEqual(core.load_config()["mouse_pack"], "alpha")
        core.main(["pack", "none", "--mouse"])
        self.assertEqual(core.load_config()["mouse_pack"], "")

    def test_save_config_retries_when_file_is_busy(self):
        real = Path.replace
        calls = {"n": 0}

        def flaky(self_, target):
            calls["n"] += 1
            if calls["n"] < 3:
                raise PermissionError("in use")
            return real(self_, target)

        with mock.patch.object(Path, "replace", flaky):
            core.save_config({**core.DEFAULTS, "volume": 12})
        self.assertEqual(core.load_config()["volume"], 12)


class KeyNameTests(unittest.TestCase):
    def test_windows_virtual_keys(self):
        cases = {0x41: "KeyA", 0x5A: "KeyZ", 0x35: "Digit5", 0x63: "Numpad3", 0x74: "F5", 0x7B: "F12",
                 0xA0: "ShiftLeft", 0xA3: "ControlRight", 0xBA: "Semicolon", 0xDE: "Quote",
                 0x08: "Backspace", 0x0D: "Enter", 0x20: "Space", 0x26: "ArrowUp", 0x5B: "MetaLeft",
                 0x6B: "NumpadAdd"}
        for vk, name in cases.items():
            self.assertEqual(backend_windows.vk_name(vk), name, hex(vk))
        self.assertIsNone(backend_windows.vk_name(0xFF))
        self.assertIsNone(backend_windows.vk_name(None))

    def test_windows_names_exist_in_bundled_packs(self):
        packs = Path(__file__).resolve().parents[1] / "soundpacks" / "keyboard"
        defs = json.loads((packs / "cherrymx-blue-abs" / "config.json").read_text())["definitions"]
        names = [backend_windows.vk_name(v) for v in range(0x100)]
        missing = sorted({n for n in names if n and n not in defs})
        self.assertEqual(missing, [])

    @unittest.skipIf(sys.platform == "win32", "evdev is Linux-only")
    def test_linux_key_names(self):
        from mechsound import backend_linux as b
        cases = {"KEY_A": "KeyA", "KEY_5": "Digit5", "KEY_KP3": "Numpad3", "KEY_F5": "F5",
                 "KEY_LEFTSHIFT": "ShiftLeft", "KEY_DOT": "Period", "KEY_GRAVE": "Backquote"}
        for evdev_name, name in cases.items():
            self.assertEqual(b.key_name(evdev_name), name, evdev_name)
        self.assertIsNone(b.key_name("KEY_VOLUMEUP"))


class BundledPackTests(unittest.TestCase):
    def test_every_bundled_pack_loads_and_has_audible_keys(self):
        root = Path(__file__).resolve().parents[1] / "soundpacks"
        with mock.patch.object(core, "PACK_ROOTS", [root]):
            keyboard, mouse = core.list_packs("keyboard"), core.list_packs("mouse")
            self.assertEqual((len(keyboard), len(mouse)), (11, 4))
            for name, path in {**keyboard, **mouse}.items():
                pack = core.Pack(path, np)
                key = next(iter(pack.defs))
                self.assertGreater(float(np.abs(pack.slice(key, False)).max()), 0.01, name)


if __name__ == "__main__":
    unittest.main()
