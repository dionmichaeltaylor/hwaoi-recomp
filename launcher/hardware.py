"""What the PC has, for the Auto preset. Every probe is best effort: a field it cannot read stays None.

Windows: GPU name and video memory from the display adapter class in the registry (the WMI AdapterRAM value stops at
4 GB, the registry's qwMemorySize does not), RAM from GlobalMemoryStatusEx, the desktop size and refresh rate from
GetDeviceCaps, AVX2 from IsProcessorFeaturePresent. Linux: /proc, /sys/class/drm and nvidia-smi when present.
"""
import os
import re
import subprocess
from dataclasses import dataclass, asdict
from pathlib import Path

VENDORS = {0x10DE: 'nvidia', 0x1002: 'amd', 0x1022: 'amd', 0x8086: 'intel'}


@dataclass
class HardwareInfo:
    gpu_name: str = None
    gpu_vendor: str = None   # nvidia, amd, intel
    vram_gb: float = None
    cpu_threads: int = None
    ram_gb: float = None
    display: tuple = None    # (width, height) of the main display, in pixels
    refresh_hz: int = None
    avx2: bool = None

    def summary(self):
        parts = [self.gpu_name or 'Unknown GPU']
        if self.vram_gb:
            parts[0] += f' ({self.vram_gb:.0f} GB)'
        if self.cpu_threads:
            parts.append(f'{self.cpu_threads} CPU threads')
        if self.ram_gb:
            parts.append(f'{self.ram_gb:.0f} GB RAM')
        if self.display:
            parts.append(f'{self.display[0]}x{self.display[1]}' + (f' @ {self.refresh_hz} Hz' if self.refresh_hz else ''))
        return ', '.join(parts)

    def to_dict(self):
        return asdict(self)


def vendor_of(name='', pci_id=None):
    """nvidia / amd / intel from a PCI vendor id or, failing that, the adapter name."""
    if pci_id in VENDORS:
        return VENDORS[pci_id]
    lowered = (name or '').lower()
    for word, vendor in (('nvidia', 'nvidia'), ('geforce', 'nvidia'), ('rtx', 'nvidia'), ('quadro', 'nvidia'),
                         ('radeon', 'amd'), ('amd', 'amd'), ('intel', 'intel'), ('arc', 'intel')):
        if re.search(rf'\b{word}\b', lowered):
            return vendor
    return None


def parse_nvidia_smi(text):
    """[(name, vram_gb)] from `nvidia-smi --query-gpu=name,memory.total --format=csv,noheader,nounits`."""
    gpus = []
    for line in text.splitlines():
        name, _, mib = line.rpartition(',')
        try:
            gpus.append((name.strip(), int(mib.strip()) / 1024))
        except ValueError:
            continue
    return gpus


def parse_cpu_flags(cpuinfo):
    """Whether /proc/cpuinfo's first flags line lists avx2 (None when there is no flags line)."""
    for line in cpuinfo.splitlines():
        if line.startswith('flags'):
            return 'avx2' in line.split(':', 1)[1].split()
    return None


def pick_gpu(adapters):
    """The adapter the game will most likely use: the one with the most video memory (a discrete GPU)."""
    adapters = [a for a in adapters if a[0]]
    return max(adapters, key=lambda a: a[1] or 0) if adapters else (None, None)


# ---- Windows probes

def _windows_gpus():
    import winreg
    base = r'SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}'
    adapters = []
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as root:
        for i in range(64):
            try:
                sub = winreg.EnumKey(root, i)
            except OSError:
                break
            if not sub.isdigit():
                continue
            try:
                with winreg.OpenKey(root, sub) as key:
                    name = winreg.QueryValueEx(key, 'DriverDesc')[0]
                    vram = None
                    for value in ('HardwareInformation.qwMemorySize', 'HardwareInformation.MemorySize'):
                        try:
                            raw = winreg.QueryValueEx(key, value)[0]
                        except OSError:
                            continue
                        vram = int.from_bytes(raw, 'little') if isinstance(raw, bytes) else int(raw)
                        break
                    adapters.append((name, vram / 2**30 if vram else None))
            except OSError:
                continue
    return adapters


def _windows(info):
    import ctypes
    from ctypes import wintypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [('dwLength', wintypes.DWORD), ('dwMemoryLoad', wintypes.DWORD),
                    ('ullTotalPhys', ctypes.c_ulonglong), ('ullAvailPhys', ctypes.c_ulonglong),
                    ('ullTotalPageFile', ctypes.c_ulonglong), ('ullAvailPageFile', ctypes.c_ulonglong),
                    ('ullTotalVirtual', ctypes.c_ulonglong), ('ullAvailVirtual', ctypes.c_ulonglong),
                    ('ullAvailExtendedVirtual', ctypes.c_ulonglong)]

    status = MemoryStatus(dwLength=ctypes.sizeof(MemoryStatus))
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        info.ram_gb = status.ullTotalPhys / 2**30
    info.avx2 = bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(40))   # PF_AVX2_INSTRUCTIONS_AVAILABLE
    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    dc = user32.GetDC(0)
    if dc:
        try:   # DESKTOPHORZRES / DESKTOPVERTRES are physical pixels whatever the DPI scaling; VREFRESH is in Hz
            w, h, hz = gdi32.GetDeviceCaps(dc, 118), gdi32.GetDeviceCaps(dc, 117), gdi32.GetDeviceCaps(dc, 116)
            info.display = (w, h) if w > 0 and h > 0 else None
            info.refresh_hz = hz if hz > 1 else None
        finally:
            user32.ReleaseDC(0, dc)
    name, vram = pick_gpu(_windows_gpus())
    info.gpu_name, info.vram_gb = name, vram


# ---- Linux probes

def _linux(info):
    meminfo = Path('/proc/meminfo')
    if meminfo.is_file():
        m = re.search(r'^MemTotal:\s+(\d+)\s+kB', meminfo.read_text(), re.MULTILINE)
        if m:
            info.ram_gb = int(m.group(1)) / 2**20
    cpuinfo = Path('/proc/cpuinfo')
    if cpuinfo.is_file():
        info.avx2 = parse_cpu_flags(cpuinfo.read_text())
    adapters = []
    try:
        out = subprocess.run(['nvidia-smi', '--query-gpu=name,memory.total', '--format=csv,noheader,nounits'],
                             capture_output=True, text=True, timeout=5)
        if out.returncode == 0:
            adapters += parse_nvidia_smi(out.stdout)
    except (OSError, subprocess.SubprocessError):
        pass
    for card in sorted(Path('/sys/class/drm').glob('card[0-9]')):
        device = card / 'device'
        try:
            pci = int((device / 'vendor').read_text().strip(), 16)
        except (OSError, ValueError):
            continue
        if VENDORS.get(pci) == 'nvidia':
            continue   # nvidia-smi above names it properly
        vram_file = device / 'mem_info_vram_total'
        vram = int(vram_file.read_text()) / 2**30 if vram_file.is_file() else None
        adapters.append((f'{VENDORS.get(pci, "Unknown").upper()} GPU ({card.name})', vram))
    info.gpu_name, info.vram_gb = pick_gpu(adapters)


def detect():
    info = HardwareInfo(cpu_threads=os.cpu_count())
    try:
        _windows(info) if os.name == 'nt' else _linux(info)
    except Exception:   # a probe failing must never stop the launcher; Auto falls back to safe values
        pass
    info.gpu_vendor = vendor_of(info.gpu_name)
    return info
