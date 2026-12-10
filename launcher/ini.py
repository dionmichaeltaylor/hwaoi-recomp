"""Read and change hwaoi.ini as runtime/cfg.c reads it, keeping every other line, comment and the line order.

cfg.c rules: "key = value" lines; '#' or ';' at the start of a line is a comment; [sections] only group lines; a key is
case-insensitive and may carry a TOTK_ prefix (only in the environment does HWAOI_ work); the value is the rest of
the line, trimmed, optionally in double quotes. "key =" leaves the setting as it was (an earlier line's value stays).
When a key appears twice the later non-empty line wins, so set_value rewrites the last active line and drops the
others.
"""
import os
import re
from pathlib import Path

LINE = re.compile(r'^(\s*)((?:totk_)?)([A-Za-z0-9_]+)(\s*=\s*)(.*?)\s*$', re.IGNORECASE)
COMMENTED = re.compile(r'^\s*[#;]\s*(?:totk_)?([A-Za-z0-9_]+)\s*=', re.IGNORECASE)
SECTION = re.compile(r'^\s*\[(.*)\]\s*$')


def _unquote(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        value = value[1:-1]
    return value


def _active(line):
    """(key upper-case, value) for an active key line, else None."""
    if line.lstrip().startswith(('#', ';', '[')):
        return None
    m = LINE.match(line)
    return (m.group(3).upper(), _unquote(m.group(5))) if m else None


def parse(text):
    """Active settings as {KEY: value} (cfg_load's reading: empty values are skipped, later lines win)."""
    values = {}
    for line in text.splitlines():
        kv = _active(line)
        if kv and kv[1]:
            values[kv[0]] = kv[1]
    return values


def _format(key, value):
    value = str(value)
    if value != value.strip() or value.startswith('"'):
        value = f'"{value}"'
    return f'{key.lower()} = {value}'


def set_value(text, key, value, section):
    """text with key set to value (None removes it), see the module docstring."""
    key = key.upper()
    lines = text.splitlines()
    hits = [i for i, line in enumerate(lines) if (_active(line) or ('',))[0] == key]
    if value is None or str(value) == '':
        for i in reversed(hits):
            del lines[i]
        return '\n'.join(lines) + ('\n' if lines else '')
    new = _format(key, value)
    if hits:
        last = hits[-1]
        m = LINE.match(lines[last])
        lines[last] = m.group(1) + new
        for i in reversed(hits[:-1]):
            del lines[i]
        return '\n'.join(lines) + '\n'
    for i, line in enumerate(lines):          # the example file's commented default line, activated in place
        m = COMMENTED.match(line)
        if m and m.group(1).upper() == key:
            lines[i] = new
            return '\n'.join(lines) + '\n'
    for i, line in enumerate(lines):
        m = SECTION.match(line)
        if m and m.group(1).strip().lower() == section.lower():
            j = i + 1                          # after the section's last non-blank line
            end = j
            while j < len(lines) and not SECTION.match(lines[j]):
                if lines[j].strip():
                    end = j + 1
                j += 1
            lines.insert(end, new)
            return '\n'.join(lines) + '\n'
    if lines and lines[-1].strip():
        lines.append('')
    lines += [f'[{section}]', new]
    return '\n'.join(lines) + '\n'


def read(path):
    path = Path(path)
    return path.read_text(encoding='utf-8-sig') if path.is_file() else ''


def write(path, text):
    """Replace path atomically; nothing is written when the content is unchanged."""
    path = Path(path)
    if path.is_file() and read(path) == text:
        return False
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(text, encoding='utf-8', newline='\n')
    os.replace(tmp, path)
    return True
