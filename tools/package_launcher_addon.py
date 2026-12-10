"""Package the HWAoI Launcher as an add-on ZIP for an extracted HWAoI compiler folder; never includes game data.

The ZIP's files go straight into the compiler folder (next to HWAoI-Compiler.exe):
  HWAoI-Launcher.exe, source/launcher/*, HWAoI-Launcher-README.txt, licenses/HWAoI-Launcher-LICENSE.txt
The launcher then uses that folder's bundled Python/Tk and compiler, so it adds no other files.

  python tools/package_launcher_addon.py --out work/launcher-addon --zip work/HWAoI-Launcher-addon.zip

The .exe is built with --cc: on Windows the bundle's llvm-mingw clang, on Linux x86_64-w64-mingw32-gcc (the default).
Packaging only; publishing a release is a separate, explicit step.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_content  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
FORMAT = 'hwaoi-launcher-addon-v1'

README = """HWAoI Launcher (add-on for the HWAoI Recomp compiler) - experimental Windows x64

1. Extract the HWAoI Recomp compiler ZIP first (from the upstream Releases page), if you have not yet.
2. Extract THIS ZIP into that same folder, the one that holds HWAoI-Compiler.exe and the python folder.
   HWAoI-Launcher.exe must end up next to HWAoI-Compiler.exe.
3. Open HWAoI-Launcher.exe.
4. Game tab: choose your own game NUP (only the build the compiler supports), a game folder, then Build / update.
   An existing game folder made by HWAoI-Compiler.exe works too: choose it and press Play.
5. Graphics tab: Auto picks settings for this PC; or choose Low/Medium/High/Ultra or set things yourself.
6. Mods tab: put each RomFS mod in its own folder under <game folder>\\mods; they are merged when you press Play.

No game files, keys or firmware are included. Your game files and the compiled game stay on this PC; do not upload
or share the compiled output. Source: source\\launcher (GPL-3.0-or-later, see licenses\\HWAoI-Launcher-LICENSE.txt).
"""


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def launcher_sources():
    raw = subprocess.check_output(['git', 'ls-files', '-z', 'launcher'], cwd=ROOT)
    for name in sorted(set(raw.decode('utf-8').split('\0')) - {''}):
        path = Path(name)
        problems = check_content.problems_for(ROOT / path)
        if problems:
            raise ValueError(f'Source content check failed: {name}: {problems}')
        yield path


def build_exe(cc, out):
    command = [cc, '-O2', '-mwindows', '-municode', '-Wall', '-Wextra', '-Werror', str(ROOT / 'launcher/launcher.c'),
               '-o', str(out)]
    if Path(cc).name.startswith('x86_64-w64-mingw32-'):
        command.append('-s')   # strip: no build paths in the binary
    subprocess.run(command, check=True)


def package(args):
    out = args.out.resolve()
    if out.exists():
        raise ValueError('Package output already exists; choose a fresh folder')
    if out.is_relative_to(ROOT) and not out.is_relative_to(ROOT / 'work'):
        raise ValueError('Within the checkout, package output must be under ignored work/')
    dirty = subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=all', 'launcher'], cwd=ROOT)
    if dirty.strip() and not args.allow_dirty:
        raise ValueError('Commit the launcher changes first, so the recorded revision identifies the shipped source')
    revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    out.mkdir(parents=True)
    for rel in launcher_sources():
        dest = out / 'source' / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dest)
    build_exe(args.cc, out / 'HWAoI-Launcher.exe')
    (out / 'licenses').mkdir()
    shutil.copy2(ROOT / 'LICENSE', out / 'licenses/HWAoI-Launcher-LICENSE.txt')
    (out / 'HWAoI-Launcher-README.txt').write_text(README.replace('\n', '\r\n'), encoding='utf-8', newline='')
    problems = [f'{p.relative_to(out)}: {x}' for p in out.rglob('*') if p.is_file()
                for x in check_content.problems_for(p, allow_large=True)]
    if problems:
        raise ValueError('Release content check failed:\n' + '\n'.join(problems))
    files = {p.relative_to(out).as_posix(): digest(p) for p in sorted(out.rglob('*')) if p.is_file()}
    manifest = {'format': FORMAT, 'version': args.version, 'source_revision': revision, 'files': files,
                'game_content_included': False}
    (out / 'hwaoi-launcher-addon.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'output': str(out), 'files': len(files) + 1}))
    if args.zip:
        z = args.zip.resolve()
        if z.exists():
            raise ValueError('ZIP already exists')
        z.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(z, 'x', zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for path in sorted(out.rglob('*')):
                if path.is_file():
                    archive.write(path, path.relative_to(out).as_posix())
        z.with_name(z.name + '.sha256').write_text(f'{digest(z)}  {z.name}\n', encoding='ascii')
        print(f'ZIP: {z} ({z.stat().st_size} bytes)')


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--zip', type=Path)
    parser.add_argument('--version', default=(ROOT / 'launcher/VERSION').read_text().strip()
                        if (ROOT / 'launcher/VERSION').is_file() else '0.1.0')
    parser.add_argument('--cc', default='x86_64-w64-mingw32-gcc')
    parser.add_argument('--allow-dirty', action='store_true', help='for local testing only')
    args = parser.parse_args()
    try:
        package(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
