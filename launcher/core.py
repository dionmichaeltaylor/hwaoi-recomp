"""The launcher's model: where things are in an output folder, its own state, settings, and the build/launch commands.

The compiler (compiler/backend.py) owns building and launching; the launcher calls it the same way the compiler window
does, so verification of the NUP, the executable hash and the build state stay in one place.
"""
import json
import os
import sys
from dataclasses import dataclass, field, asdict
from pathlib import Path

from launcher import ini, mods as modlib, presets
from launcher.settings import BY_KEY, SETTINGS, effective

COMPILER_STATE = 'hwaoi-compiler.json'        # compiler/backend.py STATE
GAME_DIR = Path('work/build/hwaoi196608')     # compiler/backend.py: where the executable and hwaoi.ini live
LAUNCHER_STATE = 'hwaoi-launcher.json'


@dataclass
class LauncherState:
    preset: str = 'auto'
    allow_experimental: bool = False
    allow_high_fps: bool = True     # build with the frame-rate profile (compiler's "Allow 90 / 120 FPS"), as upstream
    mods: list = field(default_factory=list)   # [{"name": ..., "enabled": ...}] in load order

    @classmethod
    def load(cls, output):
        path = Path(output) / LAUNCHER_STATE
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return cls()
        state = cls()
        if data.get('preset') in presets.NAMES or data.get('preset') == 'custom':
            state.preset = data['preset']
        state.allow_experimental = bool(data.get('allow_experimental', False))
        state.allow_high_fps = bool(data.get('allow_high_fps', True))
        state.mods = [{'name': str(m['name']), 'enabled': bool(m.get('enabled', True))}
                      for m in data.get('mods', []) if isinstance(m, dict) and m.get('name')]
        return state

    def save(self, output):
        path = Path(output) / LAUNCHER_STATE
        tmp = path.with_name(path.name + '.tmp')
        tmp.write_text(json.dumps(asdict(self), indent=2) + '\n', encoding='utf-8')
        os.replace(tmp, path)

    def mod_list(self):
        return [modlib.Mod(m['name'], m['enabled']) for m in self.mods]

    def set_mod_list(self, mods):
        self.mods = [{'name': m.name, 'enabled': m.enabled} for m in mods]


class Output:
    """One compiler output folder."""

    def __init__(self, folder):
        self.folder = Path(folder)
        self.game = self.folder / GAME_DIR
        self.ini_path = self.game / 'hwaoi.ini'
        self.mods_dir = self.folder / 'mods'
        self.merged_mods = self.folder / 'work/mods-merged'

    def build_state(self):
        """The compiler's record, or None when there is no build here yet."""
        try:
            return json.loads((self.folder / COMPILER_STATE).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None

    def status(self):
        state = self.build_state()
        if state is None:
            return 'none', 'No build in this folder yet.'
        if state.get('status') != 'complete':
            return 'incomplete', 'The last build did not finish. Build again to resume it.'
        return 'ready', 'Built and ready to play.'

    def settings(self):
        return effective(ini.parse(ini.read(self.ini_path)))

    def save_settings(self, changes):
        """Validate and write {KEY: value}; a value equal to the runtime default is written too (explicit)."""
        text = ini.read(self.ini_path)
        for key, value in changes.items():
            setting = BY_KEY[key]
            text = ini.set_value(text, key, setting.validate(value), setting.section)
        self.game.mkdir(parents=True, exist_ok=True)
        return ini.write(self.ini_path, text)

    def apply_mods(self, state):
        """Merge the enabled mods and point romfs_mods at them (or clear it). Returns (files, conflicts)."""
        mods = modlib.discover(self.mods_dir, state.mod_list())
        state.set_mod_list(mods)
        count, conflicts = modlib.merge(self.mods_dir, mods, self.merged_mods)
        text = ini.read(self.ini_path)
        text = ini.set_value(text, 'ROMFS_MODS', str(self.merged_mods.resolve()) if count else None, 'files')
        if self.ini_path.parent.is_dir():
            ini.write(self.ini_path, text)
        return count, conflicts


def python_for(bundle):
    """The bundle's Python on Windows; this interpreter in a source checkout."""
    bundled = Path(bundle) / 'python/python.exe'
    return str(bundled) if bundled.is_file() else sys.executable


def backend_script(bundle):
    for candidate in (Path(bundle) / 'source/compiler/backend.py', Path(bundle) / 'compiler/backend.py'):
        if candidate.is_file():
            return candidate
    return Path(bundle) / 'source/compiler/backend.py'


def build_command(bundle, output, nup, update_nup=None, dlc_nup=None, jobs=0, state=None):
    """compiler/backend.py build. The resolution passed is the one in hwaoi.ini, so a rebuild keeps the player's."""
    state = state or LauncherState()
    resolution = Output(output).settings()['OUTPUT_RES']
    command = [python_for(bundle), '-E', '-s', str(backend_script(bundle)), 'build', '--bundle', str(bundle),
               '--output', str(output), '--nup', str(nup), '--jobs', str(jobs), '--resolution', resolution]
    if update_nup:
        command += ['--update-nup', str(update_nup)]
    if dlc_nup:
        command += ['--dlc-nup', str(dlc_nup)]
    if state.allow_high_fps:
        command.append('--unlock')
    return command


def launch_command(bundle, output):
    return [python_for(bundle), '-E', '-s', str(backend_script(bundle)), 'launch', '--bundle', str(bundle),
            '--output', str(output)]


def apply_recommendation(output, recommendation):
    """Write a preset's values. Settings the preset does not name are left as the player set them."""
    return Output(output).save_settings(recommendation.values)


def matches_preset(values, recommendation):
    return all(values.get(k) == v for k, v in recommendation.values.items())


__all__ = ['LauncherState', 'Output', 'build_command', 'launch_command', 'apply_recommendation', 'SETTINGS']
