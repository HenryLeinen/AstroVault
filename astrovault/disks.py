"""Archive disks that come back under another name.

The desktop mounts a disk at /run/media/<user>/<label>, and adds a number when that name is taken. The same disk can so be at
.../Photos today and at .../Photos1 tomorrow. When registered folders are gone and a mounted disk holds the same files, the
paths in the catalog follow. Image IDs stay, and with them everything that was measured, assigned or found. No file on the disk is touched.
"""
import json
import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

from . import desktop

REMOVABLE, FIXED = 2, 3   # what Windows calls local drives
SAMPLES = 8     # files compared per folder
ALIKE = 0.9     # share of them that must have the same place, size and time; some may have been changed or deleted
PATHS = 'roots', 'frames', 'stack_logs', 'quality_exports', 'guide_log_folders', 'guide_logs', 'stack_folder'
RECORDS = ('stacking_sets', 'manifest'), ('stack_sets', 'data'), ('stack_results', 'data')


def table():
    """The mount table as text; changes whenever a disk is mounted or removed."""
    if sys.platform == 'win32':
        return '\n'.join(desktop.drives())
    if sys.platform == 'darwin':
        try:
            return '\n'.join(sorted(e.path for e in os.scandir('/Volumes') if not e.is_symlink()))
        except OSError:
            return ''
    try:
        return Path('/proc/self/mountinfo').read_text(errors='surrogateescape')
    except OSError:
        return ''


def mounted(text):
    """Where local disks are mounted, each disk once. Network folders are left out: they can block for minutes."""
    if sys.platform == 'win32':
        return [Path(p) for p in text.splitlines() if _drive_type(p) in (REMOVABLE, FIXED)]
    if sys.platform == 'darwin':
        return _mac(text, _mac_mounts())
    return _linux(text)


def _drive_type(drive):
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(drive)


def _mac_mounts():
    try:
        return subprocess.run(['/sbin/mount'], capture_output=True, encoding='utf-8', errors='surrogateescape', timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ''


def _mac(volumes, mounts):
    """/dev/disk4s1 on /Volumes/Photos (exfat, local, noowners)"""
    local = {found[1] for found in re.finditer(r'^/dev/\S+ on (.+) \([^()]*\blocal\b[^()]*\)$', mounts, re.M)}
    return [Path(v) for v in volumes.splitlines() if v in local]


def _linux(text):
    places = {}
    for line in text.splitlines():
        first, _, second = line.partition(' - ')
        fields, source = first.split(), second.split()
        if len(fields) > 4 and len(source) > 1 and source[1].startswith('/dev/'):
            place = re.sub(r'\\([0-7]{3})', lambda m: chr(int(m[1], 8)), fields[4])
            places.setdefault((fields[2], fields[3]), Path(place))
    return list(places.values())


def _inside(folder):
    """How every path below a folder begins. The root of a Windows drive ends with its separator already."""
    return folder if folder.endswith(os.sep) else folder+os.sep


def _samples(catalog, roots):
    """{root: [(path, mtime, size)]}, spread over the known files of each folder."""
    result = {}
    with catalog.connect() as c:
        for root in roots:
            rows = c.execute('''SELECT DISTINCT path,mtime,size FROM frames WHERE present=1 AND unregistered=0 AND scan_error IS NULL
                AND substr(path,1,?)=? ORDER BY path''', (len(_inside(root)), _inside(root))).fetchall()
            result[root] = [tuple(rows[n*len(rows)//SAMPLES]) for n in range(SAMPLES)] if len(rows) > SAMPLES else [tuple(r) for r in rows]
    return result


def _same(path, mtime, size):
    try:
        stat = os.stat(path)
        if stat.st_size != size:
            return False
        if mtime < 0 or stat.st_mtime_ns == mtime:  # negative: to be read again after a changed setting
            return True
        return max(stat.st_mtime_ns, os.stat(path+'.json').st_mtime_ns) == mtime
    except OSError:
        return False


def _vacant(path):
    """Nothing is there but, at most, an empty folder. A folder that may not be read could hold something."""
    try:
        return not os.listdir(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False


def find(catalog, places):
    """Which folders have moved: ([(old, new)], [what could not be decided])."""
    registered = catalog.roots()
    gone = [r for r in registered if not os.path.isdir(r)]
    if not gone or not places:
        return [], []
    samples, moves, problems = _samples(catalog, gone), [], []
    while gone:
        options = []
        for old in {p for r in gone for p in (Path(r), *Path(r).parents) if p != p.parent or sys.platform == 'win32'}:  # a drive is a disk, / is not
            group = [r for r in gone if Path(r).is_relative_to(old)]
            total = sum(len(samples[r]) for r in group)
            for new in places:
                if not total or new == old:
                    continue
                targets = {r: new/Path(r).relative_to(old) for r in group}
                hits = sum(_same(str(targets[r]/Path(p).relative_to(r)), mtime, size)
                           for r in group if os.path.isdir(targets[r]) for p, mtime, size in samples[r])
                if hits:
                    options.append((hits/total >= ALIKE, hits, str(old), str(new), group))
        good = sorted((o for o in options if o[0]), key=lambda o: o[1], reverse=True)
        if not good:
            if options:
                _, hits, old, new, group = max(options, key=lambda o: o[1])
                problems.append(f'{new} looks like {old}, but only {hits} of {sum(len(samples[r]) for r in group)} compared files are the same. The archive folders were left as they are.')
            break
        _, hits, old, new, group = good[0]
        rivals = [o[3] for o in good[1:] if o[1] == hits and o[3] != new and set(o[4]) & set(group)]
        if rivals:
            problems.append(f'{new} and {rivals[0]} hold the same files as {old}. Disconnect the disk that is not your archive.')
        elif _vacant(old):
            moves.append((old, new))  # the whole disk, with folders of guide logs and unregistered images
        else:
            outer = [r for r in group if not any(r != o and Path(r).is_relative_to(o) for o in group)]
            moves += [(r, str(Path(new)/Path(r).relative_to(old))) for r in outer]
        gone = [r for r in gone if r not in group]
    return moves, problems


def _replaced(value, old, new):
    if isinstance(value, dict):
        return {k: _replaced(v, old, new) for k, v in value.items()}
    if isinstance(value, list):
        return [_replaced(v, old, new) for v in value]
    if isinstance(value, str) and (value == old or value.startswith(_inside(old))):
        return new if value == old else _inside(new)+value[len(_inside(old)):]
    return value


def move(catalog, moves):
    """Changes the paths in the catalog, all of them or none, and keeps the stored previews."""
    if not moves:
        return
    frames = []
    try:
        with catalog.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for old, new in moves:
                below, there = _inside(old), _inside(new)
                size = len(below)
                frames += [(r['path'], there+r['path'][size:], r['image_index'], r['mtime'], r['size']) for r in c.execute(
                    'SELECT path,image_index,mtime,size FROM frames WHERE substr(path,1,?)=?', (size, below))]
                for name in PATHS:
                    if name in tables:
                        c.execute(f'UPDATE {name} SET path=CASE WHEN path=? THEN ? ELSE ?||substr(path,?) END WHERE path=? OR substr(path,1,?)=?',
                                  (old, new, there, size+1, old, size, below))
                for name, column in RECORDS:
                    for r in c.execute(f'SELECT id,{column} AS value FROM {name}').fetchall() if name in tables else ():
                        before = json.loads(r['value'])
                        after = _replaced(before, old, new)
                        if after != before:
                            c.execute(f'UPDATE {name} SET {column}=? WHERE id=?', (json.dumps(after), r['id']))
    except sqlite3.IntegrityError:
        raise ValueError(f'{moves[0][0]} is now at {moves[0][1]}, but the catalog has entries for both places. The archive folders were left as they are.') from None
    from .thumbnails import moved
    moved(Path(catalog.db).parent/'thumbnails', frames)
