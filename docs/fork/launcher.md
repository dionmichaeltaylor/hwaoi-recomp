# HWAoI Launcher

A single window that takes the place of the compiler GUI. It builds the game from your own NUP, picks graphics
settings for your PC (Auto), edits `hwaoi.ini`, manages RomFS mods, and starts the game.

**Windows:** extract the upstream compiler ZIP, then extract `HWAoI-Launcher-addon.zip` into the same folder
(next to `HWAoI-Compiler.exe`) and open **HWAoI-Launcher.exe**. It starts the bundle's own Python with
`source\launcher\gui.py`, so nothing else needs installing.

From source: `python -m launcher --bundle <compiler bundle folder>`

Packaging:

```text
python tools/package_launcher_addon.py --out work/launcher-addon --zip work/HWAoI-Launcher-addon.zip   # add-on ZIP
python tools/package_hwaoi_compiler.py ...    # the full compiler bundle now also ships HWAoI-Launcher.exe
```

| Tab | What it does |
|---|---|
| Game | Game/update/DLC NUP, game folder, **Build / update** (runs `compiler/backend.py build`), build log |
| Graphics | Preset **Auto** / Low / Medium / High / Ultra, with the reasons Auto chose; resolution, FSR, SMAA, HDR |
| Display, Performance, Audio & input | Every other player setting the HWAoI runtime acts on (`launcher/settings.py`) |
| Mods | Folders in `<game folder>\mods`, enable/disable and load order; merged into `work\mods-merged` on **Play** |

## How it fits upstream

- Building and launching go through `compiler/backend.py`, so the NUP checks, the executable hash check and build
  resume all stay as upstream wrote them. A rebuild passes the resolution already in `hwaoi.ini`, so the
  compiler does not reset it.
- Settings are written to `work/build/hwaoi196608/hwaoi.ini` with the same rules `runtime/cfg.c` reads them by.
  Other lines and comments are kept. Only keys the HWAoI runtime acts on are offered; FOV is left out because this
  game has no field-of-view patch.
- Launcher state (preset, mod order) is in `<game folder>\hwaoi-launcher.json`.

## Auto

`launcher/presets.py` chooses from video memory (under 4 GB or integrated: Low, under 8: Medium, under 12: High,
otherwise Ultra). It then drops one step when RAM is under 24 GB (Ultra or High only), turns on the
demand-commit heap under 24 GB, keeps the resolution at or below the display, and keeps 1440p/4K off unless
experimental resolutions are allowed. It never raises the frame-rate limit above 60, because 90/120 still speed up
the game upstream. A CPU without AVX2 is reported as unable to run the game.

Example: Core i7-4770, GTX 1660 Super 6 GB, 16 GB RAM, 1080p60 display → **Medium**: 1080p, FSR Quality,
demand-commit heap on, 60 FPS.

## Tests

```text
python tests/launcher_test.py                    # logic: ini, presets, hardware parsing, mods, commands
xvfb-run python tests/launcher_gui_test.py       # the window against a fake compiler bundle (skipped without Tk)
```

## Not done yet

- Signed-checksum self-updates (needs a release location first)
- A first run of HWAoI-Launcher.exe on real Windows (Wine does not run in the build container)
- Settings for features that don't exist upstream yet (DLSS, frame generation, Reflex/Anti-Lag, ultrawide)
