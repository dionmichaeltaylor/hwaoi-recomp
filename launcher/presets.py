"""Graphics presets and the Auto preset, in HWAoI's own settings (launcher/settings.py).

What the runtime offers today decides what a preset can do: four game resolutions, FSR temporal AA or upscaling
(native / quality / balanced / performance), SMAA, and a 60 FPS limit. 90 and 120 FPS make the whole game run faster
upstream, so no preset raises the limit. 1440p and 4K are experimental upstream, so presets use them only when the
player allows experimental resolutions.
"""
from dataclasses import dataclass, field

from launcher.settings import RESOLUTIONS, EXPERIMENTAL_RESOLUTIONS

NAMES = ('auto', 'low', 'medium', 'high', 'ultra')
LABELS = {'auto': 'Auto', 'low': 'Low', 'medium': 'Medium', 'high': 'High', 'ultra': 'Ultra'}

# Largest game resolution each tier aims for, and how FSR runs. Ultra uses FSR at native resolution as anti-aliasing.
TIERS = {
    'low':    {'max_res': '1920x1080', 'TEMPORAL': 'fsr', 'FSR_QUALITY': 'performance'},
    'medium': {'max_res': '1920x1080', 'TEMPORAL': 'fsr', 'FSR_QUALITY': 'quality'},
    'high':   {'max_res': '2560x1440', 'TEMPORAL': 'fsr', 'FSR_QUALITY': 'quality'},
    'ultra':  {'max_res': '3840x2160', 'TEMPORAL': 'fsr', 'FSR_QUALITY': 'native'},
}


@dataclass
class Recommendation:
    preset: str                                   # the tier the values come from
    values: dict                                  # hwaoi.ini keys -> values
    notes: list = field(default_factory=list)     # why, in plain words, for the launcher to show
    blocking: str = None                          # a reason the game cannot run on this PC at all


def _area(res):
    w, h = map(int, res.split('x'))
    return w * h


def pick_resolution(max_res, display, allow_experimental):
    """The largest supported game resolution that is at most max_res and fits the display."""
    best = '1280x720'
    for res in RESOLUTIONS:
        if _area(res) > _area(max_res):
            continue
        if res in EXPERIMENTAL_RESOLUTIONS and not allow_experimental:
            continue
        if display:
            w, h = map(int, res.split('x'))
            if w > display[0] or h > display[1]:
                continue
        best = res if _area(res) > _area(best) else best
    return best


def preset_values(name, display=None, allow_experimental=False):
    """The hwaoi.ini values of one fixed preset."""
    tier = TIERS[name]
    res = pick_resolution(tier['max_res'], display, allow_experimental)
    values = {'OUTPUT_RES': res, 'TEMPORAL': tier['TEMPORAL'], 'FSR_QUALITY': tier['FSR_QUALITY'],
              'ANTIALIASING': 'off', 'FPS_LIMIT': '60'}
    # At the lowest resolution an upscale from below 720p looks poor: use FSR as AA there instead.
    if res == '1280x720' and values['FSR_QUALITY'] in ('balanced', 'performance'):
        values['FSR_QUALITY'] = 'quality'
    return values


def tier_for(hw):
    """The preset a GPU can carry, from its video memory and vendor. Unknown hardware gets Medium."""
    vram = hw.vram_gb
    if vram is None:
        return 'medium', 'Could not read the video memory; using Medium.'
    integrated = hw.gpu_vendor == 'intel' and vram < 6
    if integrated or vram < 4:
        return 'low', f'{vram:.0f} GB of video memory: Low.'
    if vram < 8:
        return 'medium', f'{vram:.0f} GB of video memory: Medium.'
    if vram < 12:
        return 'high', f'{vram:.0f} GB of video memory: High.'
    return 'ultra', f'{vram:.0f} GB of video memory: Ultra.'


def auto(hw, allow_experimental=False):
    """Recommendation for this PC (hw: launcher.hardware.HardwareInfo)."""
    notes = []
    blocking = None
    if hw.avx2 is False:
        blocking = 'This CPU has no AVX2. The compiled game needs it, so it cannot run on this PC.'
    tier, why = tier_for(hw)
    notes.append(why)
    if hw.ram_gb is not None and hw.ram_gb < 24:
        lower = {'ultra': 'high', 'high': 'medium'}.get(tier, tier)
        if lower != tier:
            notes.append(f'{hw.ram_gb:.0f} GB of RAM: one step lower, {LABELS[lower]} (32 GB is recommended).')
        else:
            notes.append(f'{hw.ram_gb:.0f} GB of RAM: below the 32 GB recommended; long battles on 16 GB are '
                         'not tested upstream yet.')
        tier = lower
    values = preset_values(tier, hw.display, allow_experimental)
    if hw.ram_gb is not None and hw.ram_gb < 24:
        values['LAZY_HEAP'] = '1'
        notes.append('Demand-commit heap on, to lower memory use.')
    if not allow_experimental and TIERS[tier]['max_res'] in EXPERIMENTAL_RESOLUTIONS:
        notes.append(f'Game resolution kept at {values["OUTPUT_RES"]}: 1440p and 4K are still experimental. '
                     'Allow experimental resolutions to use them.')
    if values['FSR_QUALITY'] != 'native':
        notes.append('FSR renders below the game resolution and scales up. If the FSR library is missing, the game '
                     'runs at the full game resolution instead.')
    notes.append('Frame rate stays at 60: 90 and 120 FPS still speed up the whole game.')
    if hw.refresh_hz and hw.refresh_hz % 60 and hw.refresh_hz < 120:
        values['VK_PRESENT'] = 'mailbox'
        notes.append(f'{hw.refresh_hz} Hz display: mailbox presentation avoids V-Sync judder at 60 FPS.')
    return Recommendation(tier, values, notes, blocking)


def recommend(name, hw, allow_experimental=False):
    """Recommendation for a preset name (auto or a fixed tier)."""
    if name == 'auto':
        return auto(hw, allow_experimental)
    return Recommendation(name, preset_values(name, hw.display, allow_experimental))
