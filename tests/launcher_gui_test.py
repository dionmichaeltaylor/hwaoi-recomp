"""Launcher window against a fake compiler bundle: preset, save, build and play flows. No game data.

Needs Tk and a display (on Linux: xvfb-run python tests/launcher_gui_test.py); skipped otherwise.
"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
try:
    import tkinter as tk
    root_ok = bool(os.environ.get('DISPLAY')) or os.name == 'nt'
except ImportError:
    tk, root_ok = None, False

from launcher import core, ini  # noqa: E402
from launcher.hardware import HardwareInfo  # noqa: E402

OWNER_PC = HardwareInfo('NVIDIA GeForce GTX 1660 SUPER', 'nvidia', 6.0, 8, 16.0, (1920, 1080), 60, True)

# Stands in for compiler/backend.py: records its arguments, "builds" by writing the compiler's state and hwaoi.ini.
FAKE_BACKEND = r'''
import json, sys
from pathlib import Path
args = sys.argv[1:]
out = Path(args[args.index("--output") + 1])
out.mkdir(parents=True, exist_ok=True)
(out / "calls.txt").open("a").write(json.dumps(args) + "\n")
if args[0] == "build":
    print("[1/6] Checking the game file", flush=True)
    game = out / "work/build/hwaoi196608"
    game.mkdir(parents=True, exist_ok=True)
    res = args[args.index("--resolution") + 1]
    if not (game / "hwaoi.ini").exists():
        (game / "hwaoi.ini").write_text("[settings]\noutput_res=" + res + "\nrender_scale=100\nfps_limit=60\n")
    (out / "hwaoi-compiler.json").write_text(json.dumps({"status": "complete", "nup": args[args.index("--nup") + 1]}))
    print("[6/6] Done", flush=True)
else:
    print("launched", flush=True)
'''


@unittest.skipUnless(root_ok, 'needs Tk and a display')
class WindowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        os.environ['APPDATA'] = str(base / 'appdata')   # keep the user config out of the real profile
        self.bundle = base / 'bundle'
        (self.bundle / 'source/compiler').mkdir(parents=True)
        (self.bundle / 'source/compiler/backend.py').write_text(FAKE_BACKEND)
        self.nup = base / 'game.nup'
        self.nup.write_bytes(b'synthetic')
        self.out = base / 'HWAoI-Game'
        from launcher import gui
        self.gui = gui
        self.root = tk.Tk()
        self.app = gui.Launcher(self.root, self.bundle, hw=OWNER_PC)
        self.addCleanup(self.root.destroy)

    def pump(self, until, timeout=20):
        end = time.time() + timeout
        while time.time() < end:
            self.root.update()
            if until():
                return
            time.sleep(0.02)
        self.fail('timed out')

    def test_build_then_auto_then_custom_then_play(self):
        app = self.app
        self.assertEqual(str(app.play_button['state']), 'disabled')
        app.nup.set(str(self.nup))
        app.out_var.set(str(self.out))
        app.build()
        self.pump(lambda: app.process is None and 'complete' in app.build_status.get())
        calls = [json.loads(l) for l in (self.out / 'calls.txt').read_text().splitlines()]
        self.assertEqual(calls[0][0], 'build')
        self.assertIn('--unlock', calls[0])
        # The first build wrote Auto for the owner's PC.
        values = ini.parse((self.out / 'work/build/hwaoi196608/hwaoi.ini').read_text())
        self.assertEqual((values['OUTPUT_RES'], values['TEMPORAL'], values['FSR_QUALITY'], values['LAZY_HEAP']),
                         ('1920x1080', 'fsr', 'quality', '1'))
        self.assertEqual(app.preset.get(), 'Auto')
        self.assertIn('Medium', app.notes.get())
        self.assertEqual(str(app.play_button['state']), 'normal')

        # Changing one setting makes the preset Custom, and saving writes it.
        app.rows['VOLUME'].var.set('80')
        app.setting_changed()
        self.assertEqual(app.preset.get(), 'Custom')
        self.assertTrue(app.save_settings())
        self.assertEqual(ini.parse(core.Output(self.out).ini_path.read_text())['VOLUME'], '80')
        self.assertEqual(core.LauncherState.load(self.out).preset, 'custom')

        # A fixed preset.
        app.preset.set('Low')
        app.preset_chosen()
        app.save_settings()
        self.assertEqual(ini.parse(core.Output(self.out).ini_path.read_text())['FSR_QUALITY'], 'performance')

        # Play merges an enabled mod and launches.
        mod = self.out / 'mods/Test/romfs'
        mod.mkdir(parents=True)
        (mod / 'f.txt').write_text('x')
        app.refresh_mods()
        app.play()
        self.pump(lambda: app.process is None and 'closed' in app.status.get())
        self.assertEqual(json.loads((self.out / 'calls.txt').read_text().splitlines()[-1])[0], 'launch')
        self.assertTrue((self.out / 'work/mods-merged/f.txt').is_file())
        self.assertIn('ROMFS_MODS', ini.parse(core.Output(self.out).ini_path.read_text()))

        # Reopening the folder restores the state.
        again = self.gui.Launcher(tk.Toplevel(self.root), self.bundle, hw=OWNER_PC)
        self.assertEqual(again.out_var.get(), str(self.out))
        self.assertEqual(again.preset.get(), 'Low')

    def test_invalid_setting_is_refused(self):
        app = self.app
        app.nup.set(str(self.nup))
        app.out_var.set(str(self.out))
        app.build()
        self.pump(lambda: app.process is None and 'complete' in app.build_status.get())
        app.rows['VOLUME'].var.set('900')
        shown = []
        self.gui.messagebox.showerror = lambda *a: shown.append(a)
        self.assertFalse(app.save_settings())
        self.assertTrue(shown)


if __name__ == '__main__':
    unittest.main()
