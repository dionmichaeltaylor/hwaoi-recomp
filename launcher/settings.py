"""The settings the launcher shows, as runtime/cfg.c defines them for HWAoI (RT_TARGET_HWAOI rows of its metas table).

Only keys the HWAoI runtime actually acts on are listed. FOV is left out on purpose: resolution.c has no
field-of-view patch for this game, so the key would do nothing. Values are the strings written to hwaoi.ini.
"""
from dataclasses import dataclass, field

RESOLUTIONS = ('1280x720', '1920x1080', '2560x1440', '3840x2160')   # resolution.c accepts only these for HWAoI
EXPERIMENTAL_RESOLUTIONS = ('2560x1440', '3840x2160')               # README: 1440p and 4K are experimental


@dataclass(frozen=True)
class Setting:
    key: str              # cfg.c name without the TOTK_ prefix
    label: str
    tab: str              # launcher tab
    section: str          # hwaoi.ini section a new line goes to (cfg.c sections table)
    default: str
    choices: tuple = ()   # allowed values; empty means a range or free text
    low: float = None     # numeric range, inclusive
    high: float = None
    restart: bool = True  # the game reads it at start only
    help: str = ''
    labels: dict = field(default_factory=dict)   # display text for choices

    def validate(self, value):
        value = str(value).strip()
        if self.choices:
            if value not in self.choices:
                raise ValueError(f'{self.label}: {value!r} is not one of {", ".join(self.choices)}')
        elif self.low is not None:
            try:
                number = float(value)
            except ValueError:
                raise ValueError(f'{self.label}: {value!r} is not a number') from None
            if not self.low <= number <= self.high:
                raise ValueError(f'{self.label}: {value} is outside {self.low:g} to {self.high:g}')
        return value


ON_OFF = {'0': 'Off', '1': 'On'}

SETTINGS = (
    # Graphics
    Setting('OUTPUT_RES', 'Game resolution', 'Graphics', 'display', '1920x1080', RESOLUTIONS,
            help='The size the game draws its picture and interface in. 1440p and 4K are experimental upstream.'),
    Setting('TEMPORAL', 'Temporal AA / upscaling', 'Graphics', 'display', 'off', ('off', 'fsr'),
            labels={'off': 'Off', 'fsr': 'AMD FSR'},
            help='FSR temporal anti-aliasing on the lit scene, with camera-only motion vectors.'),
    Setting('FSR_QUALITY', 'FSR mode', 'Graphics', 'display', 'native', ('native', 'quality', 'balanced', 'performance'),
            labels={'native': 'Native AA', 'quality': 'Quality', 'balanced': 'Balanced', 'performance': 'Performance'},
            help='Native renders at the game resolution; the others render lower and let FSR scale up '
                 '(needs the FSR library, downloaded automatically on Windows).'),
    Setting('SHARPNESS', 'Sharpness', 'Graphics', 'display', '80', low=0, high=100, restart=False),
    Setting('ANTIALIASING', 'SMAA', 'Graphics', 'display', 'off', ('off', 'smaa'),
            labels={'off': 'Off', 'smaa': 'On'}, restart=False, help='Post-process AA; redundant with FSR.'),
    Setting('UPSCALER', 'Window scaling', 'Graphics', 'display', 'fsr', ('fsr', 'bilinear'),
            labels={'fsr': 'FSR 1', 'bilinear': 'Bilinear'}, restart=False,
            help='How the picture is scaled when the window is larger than the game resolution.'),
    Setting('HDR', 'HDR10 output', 'Graphics', 'display', '0', ('0', '1'), labels=ON_OFF,
            help='The SDR picture on an HDR10 swapchain. Needs an HDR display with Windows HDR on.'),
    Setting('HDR_PEAK_NITS', 'HDR peak brightness (nits)', 'Graphics', 'display', '1000', low=400, high=10000,
            restart=False),
    Setting('HDR_GAME_NITS', 'HDR paper white (nits)', 'Graphics', 'display', '203', low=80, high=500, restart=False),
    # Display
    Setting('FULLSCREEN', 'Fullscreen', 'Display', 'display', '0', ('0', '1'), labels=ON_OFF, restart=False),
    Setting('WINDOW_SIZE', 'Window size', 'Display', 'display', '1280x720', restart=False,
            help='Width x height in screen pixels, e.g. 1920x1080.'),
    Setting('VK_PRESENT', 'Presentation', 'Display', 'display', 'mailbox', ('mailbox', 'fifo', 'immediate'),
            labels={'mailbox': 'Mailbox (low latency)', 'fifo': 'V-Sync', 'immediate': 'Immediate (tearing)'},
            restart=False),
    Setting('ASPECT', 'Aspect', 'Display', 'display', 'fit', ('fit', 'stretch'),
            labels={'fit': 'Keep shape', 'stretch': 'Stretch'}, restart=False),
    Setting('PERF_OVERLAY', 'Performance overlay', 'Display', 'display', 'off', ('off', 'fps', 'full'),
            labels={'off': 'Off', 'fps': 'FPS', 'full': 'Full'}, restart=False),
    Setting('COLOR_PRESET', 'Colour profile', 'Display', 'display', 'default', ('default', 'vivid', 'clarity', 'custom'),
            restart=False),
    # Frame rate and performance
    Setting('FPS_LIMIT', 'Frame-rate limit', 'Performance', 'frame rate', '60', ('30', '60', '90', '120'),
            restart=False,
            help='Above 60 the whole game runs faster upstream (gameplay timing is not fixed yet). '
                 'Needs a build with "Allow 90 / 120 FPS".'),
    Setting('REPLAY_ASYNC', 'GPU frame prep on its own thread', 'Performance', 'performance', '0', ('0', '1'),
            labels=ON_OFF, help='Same as the in-game Advanced tab. Experimental: more FPS, up to one frame more latency.'),
    Setting('SPLIT_DRAWS', 'Early GPU submission (draws)', 'Performance', 'performance', '64', low=0, high=1000,
            help='Submits GPU work every N draws so the GPU starts earlier; 0 turns it off. Worth testing 0 and 256 '
                 'in crowded battles.'),
    Setting('LAZY_HEAP', 'Demand-commit heap', 'Performance', 'performance', 'auto', ('auto', '0', '1'),
            labels={'auto': 'Auto', '0': 'Off', '1': 'On'},
            help='Windows only. Commits game memory as it is used; helps PCs with 16 GB of RAM.'),
    Setting('ASTC', 'ASTC textures', 'Performance', 'performance', 'auto', ('auto', 'gpu', 'native', 'cpu')),
    # Audio and input
    Setting('VOLUME', 'Volume (%)', 'Audio & input', 'audio', '100', low=0, high=200, restart=False),
    Setting('MOTION', 'Motion controls', 'Audio & input', 'input', '1', ('0', '1'), labels=ON_OFF, restart=False),
    Setting('RUMBLE_STRENGTH', 'Rumble strength (%)', 'Audio & input', 'input', '130', low=0, high=300, restart=False),
    Setting('PAD_LAYOUT', 'Button layout', 'Audio & input', 'input', 'auto', ('auto', 'nintendo', 'xbox', 'xbox_prompts'),
            restart=False),
    Setting('STICK_DEADZONE', 'Stick dead zone (%)', 'Audio & input', 'input', '8', low=0, high=50, restart=False),
    Setting('MOUSE_SENS', 'Mouse sensitivity', 'Audio & input', 'input', '1', low=0, high=10, restart=False),
)

BY_KEY = {s.key: s for s in SETTINGS}
TABS = tuple(dict.fromkeys(s.tab for s in SETTINGS))


def effective(values):
    """{KEY: value} for every listed setting: the file's value, else the runtime default."""
    return {s.key: values.get(s.key, s.default) for s in SETTINGS}
