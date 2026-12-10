"""RomFS mods: each folder under <output>/mods is one mod; the launcher merges the enabled ones into one folder.

The runtime reads a single mod folder (romfs_mods in hwaoi.ini, runtime/fs_host.c serves its files in place of the
game's). A mod is either <mod>/romfs/... or its files directly in <mod>/. Mods are merged in load order, later mods
winning a file both contain; the merge uses hard links where the file system allows, else copies, and is rebuilt
from scratch each time so a disabled mod leaves nothing behind.
"""
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

MARKER = '.hwaoi-launcher-merge'   # only a folder holding this is ever deleted by merge()


@dataclass
class Mod:
    name: str
    enabled: bool = True


def mod_root(folder):
    """The folder whose contents mirror the game's RomFS."""
    folder = Path(folder)
    return folder / 'romfs' if (folder / 'romfs').is_dir() else folder


def discover(mods_dir, known):
    """The mod list in load order: known entries whose folder still exists, then new folders (enabled) by name."""
    mods_dir = Path(mods_dir)
    present = sorted(p.name for p in mods_dir.iterdir() if p.is_dir() and not p.name.startswith('.')) \
        if mods_dir.is_dir() else []
    ordered = [m for m in known if m.name in present]
    names = {m.name for m in ordered}
    return ordered + [Mod(n) for n in present if n not in names]


def _files(root):
    """Relative paths of the regular files under root; symlinks are skipped, so nothing outside the mod is read."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not (Path(dirpath) / d).is_symlink()]
        for f in filenames:
            path = Path(dirpath) / f
            if path.is_file() and not path.is_symlink():
                yield path.relative_to(root)


def merge(mods_dir, mods, target):
    """Merge the enabled mods into target. Returns (file count, {relative path: [mods that had it]} for conflicts).

    With no enabled mod, target is removed and (0, {}) returned: the caller then clears romfs_mods.
    """
    mods_dir, target = Path(mods_dir).resolve(), Path(target)
    if target.exists():
        if not (target / MARKER).is_file():
            raise RuntimeError(f'{target} exists and was not made by the launcher; not touching it')
        shutil.rmtree(target)
    enabled = [m for m in mods if m.enabled]
    if not enabled:
        return 0, {}
    owners = {}
    for mod in enabled:
        folder = (mods_dir / mod.name).resolve()
        if folder.parent != mods_dir or not folder.is_dir():
            raise RuntimeError(f'Mod folder {mod.name!r} is missing or outside the mods folder')
        root = mod_root(folder)
        for rel in _files(root):
            owners.setdefault(rel, []).append((mod.name, root / rel))
    target.mkdir(parents=True)
    (target / MARKER).write_text('Made by the HWAoI launcher from the mods folder; rebuilt on every launch.\n')
    for rel, sources in owners.items():
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        src = sources[-1][1]   # the last mod in load order wins
        try:
            os.link(src, dest)
        except OSError:
            shutil.copy2(src, dest)
    conflicts = {str(rel).replace('\\', '/'): [name for name, _ in s] for rel, s in owners.items() if len(s) > 1}
    return len(owners), conflicts
