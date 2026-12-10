"""Launcher logic: hwaoi.ini editing, presets and Auto, hardware parsing, mod merging, build commands. No game data.

Run: python tests/launcher_test.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from launcher import core, hardware, ini, mods, presets, settings  # noqa: E402
from launcher.hardware import HardwareInfo  # noqa: E402


class IniTest(unittest.TestCase):
    def test_parse_follows_cfg_load(self):
        text = ('# comment = 1\n; other = 2\n[display]\nOUTPUT_RES = 1920x1080\ntotk_fps_limit = 30\n'
                'fps_limit = "60"\nvolume =\n')
        self.assertEqual(ini.parse(text), {'OUTPUT_RES': '1920x1080', 'FPS_LIMIT': '60'})

    def test_empty_line_does_not_unset(self):
        self.assertEqual(ini.parse('volume = 50\nvolume =\n'), {'VOLUME': '50'})

    def test_set_rewrites_last_and_drops_duplicates(self):
        text = 'fps_limit = 30\n[display]\n  FPS_LIMIT = 90\n'
        new = ini.set_value(text, 'FPS_LIMIT', '60', 'frame rate')
        self.assertEqual(new, '[display]\n  fps_limit = 60\n')

    def test_set_activates_commented_default(self):
        new = ini.set_value('[audio]\n# volume = 100\n', 'VOLUME', 80, 'audio')
        self.assertEqual(new, '[audio]\nvolume = 80\n')

    def test_set_appends_into_existing_section(self):
        text = '[display]\nfullscreen = 1\n\n[audio]\nvolume = 100\n'
        new = ini.set_value(text, 'HDR', '1', 'display')
        self.assertEqual(new, '[display]\nfullscreen = 1\nhdr = 1\n\n[audio]\nvolume = 100\n')

    def test_set_creates_section(self):
        self.assertEqual(ini.set_value('a = 1\n', 'ROMFS_MODS', 'C:\\m', 'files'), 'a = 1\n\n[files]\nromfs_mods = C:\\m\n')

    def test_remove(self):
        self.assertEqual(ini.set_value('x = 1\nromfs_mods = C:\\m\n', 'ROMFS_MODS', None, 'files'), 'x = 1\n')

    def test_compiler_written_file(self):
        # compiler/backend.py writes this for a new build
        text = '[settings]\noutput_res=2560x1440\nrender_scale=100\nfps_limit=60\n'
        self.assertEqual(ini.parse(text)['OUTPUT_RES'], '2560x1440')
        new = ini.set_value(text, 'OUTPUT_RES', '1920x1080', 'display')
        self.assertEqual(ini.parse(new)['OUTPUT_RES'], '1920x1080')
        self.assertIn('render_scale=100', new)

    def test_round_trip_keeps_example_file(self):
        example = (ROOT / 'totk.ini.example').read_text(encoding='utf-8')
        new = ini.set_value(example, 'VOLUME', '90', 'audio')
        self.assertEqual(ini.parse(new), {'VOLUME': '90'})
        self.assertEqual(len(new.splitlines()), len(example.splitlines()))


class SettingsTest(unittest.TestCase):
    def test_keys_are_known_to_the_runtime(self):
        cfg = (ROOT / 'runtime/cfg.c').read_text(encoding='utf-8')
        for s in settings.SETTINGS:
            self.assertIn(f'"{s.key}"', cfg, s.key)

    def test_validate(self):
        res = settings.BY_KEY['OUTPUT_RES']
        self.assertEqual(res.validate(' 1920x1080 '), '1920x1080')
        with self.assertRaises(ValueError):
            res.validate('1600x900')
        vol = settings.BY_KEY['VOLUME']
        self.assertEqual(vol.validate('200'), '200')
        for bad in ('201', 'loud'):
            with self.assertRaises(ValueError):
                vol.validate(bad)

    def test_no_fov(self):
        self.assertNotIn('FOV', settings.BY_KEY)   # no field-of-view patch exists for HWAoI


# The owner's PC (Core i7-4770, GTX 1660 Super 6 GB, 16 GB DDR3) and two reference machines.
OWNER_PC = HardwareInfo('NVIDIA GeForce GTX 1660 SUPER', 'nvidia', 6.0, 8, 16.0, (1920, 1080), 60, True)
UPSTREAM_PC = HardwareInfo('NVIDIA GeForce RTX 4060', 'nvidia', 8.0, 20, 32.0, (2560, 1440), 165, True)
BIG_PC = HardwareInfo('AMD Radeon RX 9070 XT', 'amd', 16.0, 16, 64.0, (3840, 2160), 144, True)


class PresetTest(unittest.TestCase):
    def test_owner_pc(self):
        r = presets.auto(OWNER_PC)
        self.assertIsNone(r.blocking)
        self.assertEqual(r.preset, 'medium')
        self.assertEqual(r.values['OUTPUT_RES'], '1920x1080')
        self.assertEqual((r.values['TEMPORAL'], r.values['FSR_QUALITY']), ('fsr', 'quality'))
        self.assertEqual(r.values['LAZY_HEAP'], '1')        # 16 GB of RAM
        self.assertEqual(r.values['FPS_LIMIT'], '60')
        self.assertFalse(any('one step lower' in n for n in r.notes))   # 6 GB already means Medium

    def test_ram_lowers_a_strong_gpu(self):
        hw = HardwareInfo('NVIDIA GeForce RTX 4080', 'nvidia', 16.0, 16, 16.0, (3840, 2160), 120, True)
        r = presets.auto(hw)
        self.assertEqual(r.preset, 'high')
        self.assertTrue(any('one step lower' in n for n in r.notes))

    def test_upstream_pc_capped_without_experimental(self):
        r = presets.auto(UPSTREAM_PC)
        self.assertEqual(r.preset, 'high')
        self.assertEqual(r.values['OUTPUT_RES'], '1920x1080')
        self.assertEqual(presets.auto(UPSTREAM_PC, allow_experimental=True).values['OUTPUT_RES'], '2560x1440')

    def test_big_pc(self):
        r = presets.auto(BIG_PC, allow_experimental=True)
        self.assertEqual(r.preset, 'ultra')
        self.assertEqual(r.values['OUTPUT_RES'], '3840x2160')
        self.assertEqual(r.values['FSR_QUALITY'], 'native')
        self.assertNotIn('LAZY_HEAP', r.values)

    def test_resolution_fits_display(self):
        self.assertEqual(presets.pick_resolution('3840x2160', (2560, 1080), True), '1920x1080')
        self.assertEqual(presets.pick_resolution('3840x2160', (1366, 768), True), '1280x720')

    def test_no_avx2_blocks(self):
        r = presets.auto(HardwareInfo(avx2=False))
        self.assertIn('AVX2', r.blocking)
        self.assertEqual(r.preset, 'medium')   # unknown VRAM

    def test_integrated(self):
        self.assertEqual(presets.auto(HardwareInfo('Intel(R) UHD Graphics 770', 'intel', 2.0)).preset, 'low')

    def test_fixed_presets_are_valid_settings(self):
        for name in presets.TIERS:
            for hw in (OWNER_PC, UPSTREAM_PC, BIG_PC):
                for exp in (False, True):
                    for key, value in presets.recommend(name, hw, exp).values.items():
                        settings.BY_KEY[key].validate(value)
        for hw in (OWNER_PC, UPSTREAM_PC, BIG_PC):
            for key, value in presets.auto(hw).values.items():
                settings.BY_KEY[key].validate(value)

    def test_low_at_720p_does_not_upscale_from_below(self):
        v = presets.preset_values('low', (1280, 720))
        self.assertEqual((v['OUTPUT_RES'], v['FSR_QUALITY']), ('1280x720', 'quality'))


class HardwareTest(unittest.TestCase):
    def test_vendor(self):
        self.assertEqual(hardware.vendor_of('NVIDIA GeForce GTX 1660 SUPER'), 'nvidia')
        self.assertEqual(hardware.vendor_of('AMD Radeon RX 6600'), 'amd')
        self.assertEqual(hardware.vendor_of('Intel(R) Arc(TM) A770'), 'intel')
        self.assertEqual(hardware.vendor_of('x', 0x1002), 'amd')
        self.assertIsNone(hardware.vendor_of('Microsoft Basic Display Adapter'))

    def test_nvidia_smi(self):
        self.assertEqual(hardware.parse_nvidia_smi('NVIDIA GeForce GTX 1660 SUPER, 6144\nbad line\n'),
                         [('NVIDIA GeForce GTX 1660 SUPER', 6.0)])

    def test_cpu_flags(self):
        self.assertTrue(hardware.parse_cpu_flags('processor : 0\nflags : fpu sse avx avx2 bmi2\n'))
        self.assertFalse(hardware.parse_cpu_flags('flags : fpu sse avx\n'))
        self.assertIsNone(hardware.parse_cpu_flags('processor : 0\n'))

    def test_pick_discrete(self):
        self.assertEqual(hardware.pick_gpu([('Intel UHD 630', 1.0), ('NVIDIA GTX 1660 SUPER', 6.0), (None, 9.0)]),
                         ('NVIDIA GTX 1660 SUPER', 6.0))
        self.assertEqual(hardware.pick_gpu([]), (None, None))

    def test_detect_never_raises(self):
        info = hardware.detect()
        self.assertIsInstance(info.summary(), str)


class ModsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.mods = self.root / 'mods'
        self.write('A/romfs/UI/a.txt', 'a')
        self.write('A/romfs/Shared/x.txt', 'from A')
        self.write('B/Shared/x.txt', 'from B')     # a mod without a romfs folder
        self.target = self.root / 'work/mods-merged'

    def write(self, rel, text):
        path = self.mods / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def test_discover_keeps_order_and_adds_new(self):
        found = mods.discover(self.mods, [mods.Mod('B', False), mods.Mod('Gone')])
        self.assertEqual([(m.name, m.enabled) for m in found], [('B', False), ('A', True)])

    def test_merge_later_wins(self):
        count, conflicts = mods.merge(self.mods, [mods.Mod('A'), mods.Mod('B')], self.target)
        self.assertEqual(count, 2)
        self.assertEqual((self.target / 'Shared/x.txt').read_text(), 'from B')
        self.assertEqual((self.target / 'UI/a.txt').read_text(), 'a')
        self.assertEqual(conflicts, {'Shared/x.txt': ['A', 'B']})
        mods.merge(self.mods, [mods.Mod('B'), mods.Mod('A')], self.target)
        self.assertEqual((self.target / 'Shared/x.txt').read_text(), 'from A')

    def test_disabled_leaves_nothing(self):
        mods.merge(self.mods, [mods.Mod('A')], self.target)
        self.assertEqual(mods.merge(self.mods, [mods.Mod('A', False)], self.target), (0, {}))
        self.assertFalse(self.target.exists())

    def test_refuses_foreign_folder(self):
        self.target.mkdir(parents=True)
        (self.target / 'precious.txt').write_text('keep')
        with self.assertRaises(RuntimeError):
            mods.merge(self.mods, [mods.Mod('A')], self.target)
        self.assertTrue((self.target / 'precious.txt').is_file())

    def test_refuses_escape(self):
        with self.assertRaises(RuntimeError):
            mods.merge(self.mods, [mods.Mod('../mods/A/..')], self.target)

    @unittest.skipIf(os.name == 'nt', 'symlinks need privileges on Windows')
    def test_symlinks_are_skipped(self):
        secret = self.root / 'secret.txt'
        secret.write_text('no')
        (self.mods / 'A/romfs/link.txt').symlink_to(secret)
        mods.merge(self.mods, [mods.Mod('A')], self.target)
        self.assertFalse((self.target / 'link.txt').exists())


class CoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / 'HWAoI-Game'
        self.output = core.Output(self.out)
        self.output.game.mkdir(parents=True)
        self.output.ini_path.write_text('[settings]\noutput_res=2560x1440\nrender_scale=100\nfps_limit=60\n')

    def test_status(self):
        self.assertEqual(self.output.status()[0], 'none')
        (self.out / core.COMPILER_STATE).write_text(json.dumps({'status': 'complete'}))
        self.assertEqual(self.output.status()[0], 'ready')

    def test_preset_written_and_detected(self):
        r = presets.auto(OWNER_PC)
        core.apply_recommendation(self.out, r)
        values = self.output.settings()
        self.assertTrue(core.matches_preset(values, r))
        self.assertEqual(values['OUTPUT_RES'], '1920x1080')
        self.assertIn('render_scale=100', self.output.ini_path.read_text())

    def test_invalid_setting_rejected_and_file_unchanged(self):
        before = self.output.ini_path.read_text()
        with self.assertRaises(ValueError):
            self.output.save_settings({'VOLUME': '50', 'FPS_LIMIT': '75'})
        self.assertEqual(self.output.ini_path.read_text(), before)

    def test_build_keeps_player_resolution(self):
        cmd = core.build_command(self.tmp.name, self.out, 'game.nup', dlc_nup='dlc.nup')
        self.assertEqual(cmd[cmd.index('--resolution') + 1], '2560x1440')
        self.assertIn('--unlock', cmd)
        self.assertEqual(cmd[cmd.index('--dlc-nup') + 1], 'dlc.nup')
        self.assertNotIn('--update-nup', cmd)
        state = core.LauncherState(allow_high_fps=False)
        self.assertNotIn('--unlock', core.build_command(self.tmp.name, self.out, 'g.nup', state=state))

    def test_state_round_trip(self):
        state = core.LauncherState(preset='high', allow_experimental=True, mods=[{'name': 'A', 'enabled': False}])
        state.save(self.out)
        again = core.LauncherState.load(self.out)
        self.assertEqual((again.preset, again.allow_experimental, again.mods), ('high', True, [{'name': 'A', 'enabled': False}]))
        (self.out / core.LAUNCHER_STATE).write_text('{broken')
        self.assertEqual(core.LauncherState.load(self.out).preset, 'auto')

    def test_apply_mods_sets_and_clears_ini(self):
        (self.output.mods_dir / 'A/romfs').mkdir(parents=True)
        (self.output.mods_dir / 'A/romfs/f.bin').write_bytes(b'1')
        state = core.LauncherState()
        self.assertEqual(self.output.apply_mods(state), (1, {}))
        self.assertEqual(ini.parse(self.output.ini_path.read_text())['ROMFS_MODS'],
                         str(self.output.merged_mods.resolve()))
        state.mods[0]['enabled'] = False
        self.output.apply_mods(state)
        self.assertNotIn('ROMFS_MODS', ini.parse(self.output.ini_path.read_text()))


class ExeTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('x86_64-w64-mingw32-gcc') or shutil.which('clang'), 'no Windows C compiler')
    def test_launcher_exe_compiles(self):
        cc = shutil.which('x86_64-w64-mingw32-gcc')
        flags = [] if cc else ['--target=x86_64-w64-mingw32']
        cc = cc or shutil.which('clang')
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'HWAoI-Launcher.exe'
            done = subprocess.run([cc, *flags, '-O2', '-mwindows', '-municode', '-Wall', '-Wextra', '-Werror',
                                   str(ROOT / 'launcher/launcher.c'), '-o', str(out)], capture_output=True, text=True)
            if done.returncode and not cc.endswith('mingw32-gcc'):
                self.skipTest('clang has no Windows sysroot here')
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(out.read_bytes()[:2], b'MZ')


if __name__ == '__main__':
    unittest.main()
