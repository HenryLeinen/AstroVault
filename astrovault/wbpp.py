"""PixInsight WeightedBatchPreprocessing (WBPP) log evidence.

The parser is deliberately format-tolerant: WBPP versions word their log lines
differently, so it extracts every referenced image path and whether the line
reports the frame as rejected/excluded. Which references form a given stack is
decided later from the stacked master's own metadata (filter, binning, exposure)
and its NCOMBINE count, never from line wording alone.
"""
import re
from pathlib import Path, PurePath
from .calibration import raw_stem

MAX_LOG_BYTES = 64 * 1024 * 1024
SIGNATURES = ('weighted batch preprocessing', 'weightedbatchpreprocessing', 'wbpp')
IMAGE_EXTENSIONS = 'fits|fit|fts|xisf|xdrz|cr2|cr3|nef|arw|dng|raf|orf|tiff|tif'
PATH = re.compile(r'((?:[A-Za-z]:[\\/]|\\\\|/)[^"<>|*?\r\n\t]*?\.(?:' + IMAGE_EXTENSIONS + r'))(?![A-Za-z0-9_])', re.IGNORECASE)
EXCLUDED = re.compile(r'\b(?:reject(?:ed)?|exclud(?:ed|ing)|discard(?:ed)?|fail(?:ed|ure)|skipp(?:ed|ing)|invalid)\b', re.IGNORECASE)
VERSION = re.compile(r'(?:WBPP|Weighted\s*Batch\s*Preprocessing(?:\s*Script)?)\s*v?(\d+\.\d+(?:\.\d+)*)', re.IGNORECASE)

def is_log(path):
    path = Path(path)
    if path.suffix.lower() != '.log':
        return False
    try:
        with open(path, 'rb') as f:
            head = f.read(256 * 1024).decode('utf-8', errors='replace').casefold()
    except OSError:
        return False
    return any(s in head for s in SIGNATURES)

def parse(path):
    path = Path(path)
    size = path.stat().st_size
    with open(path, 'rb') as f:
        text = f.read(MAX_LOG_BYTES).decode('utf-8', errors='replace')
    references, order, version = {}, [], None
    for line in text.splitlines():
        if version is None:
            found = VERSION.search(line)
            if found:
                version = found[1]
        excluded = bool(EXCLUDED.search(line))
        for match in PATH.finditer(line):
            ref = match[1].strip()
            key = normalise(ref)
            if key not in references:
                references[key] = {'path': ref, 'excluded': False, 'mentions': 0}
                order.append(key)
            references[key]['mentions'] += 1
            references[key]['excluded'] |= excluded
    return {'version': version, 'references': [references[k] for k in order], 'truncated': size > MAX_LOG_BYTES}

def normalise(value):
    return '/'.join(p for p in re.split(r'[\\/]+', str(value).casefold()) if p)

def components(value):
    return [p for p in re.split(r'[\\/]+', str(value).casefold()) if p and not re.fullmatch(r'[a-z]:', p)]

def output_directory(master_path):
    """WBPP writes masters to <output>/master; the run's other folders share <output>."""
    parent = Path(master_path).parent
    return parent.parent if parent.name.casefold() == 'master' else parent

class PathIndex:
    """Resolve log paths written on any machine to registered frame records."""
    def __init__(self, frames):
        self.by_name, self.by_stem = {}, {}
        for f in frames:
            p = PurePath(f['path'])
            self.by_name.setdefault(p.name.casefold(), []).append(f)
            if f['stage'] == 'RAW':
                self.by_stem.setdefault(p.stem.casefold(), []).append(f)

    @staticmethod
    def _best(candidates, parts, suffix_only):
        def score(frame):
            mine = components(frame['path'])
            if suffix_only:
                n = 0
                while n < min(len(mine), len(parts)) and mine[-1 - n] == parts[-1 - n]:
                    n += 1
                return n
            return len(set(mine[:-1]) & set(parts[:-1]))
        paths = {}
        for frame in candidates:
            paths.setdefault(frame['path'], []).append(frame)
        if len(paths) == 1:
            return next(iter(paths.values())), 'exact'
        ranked = sorted(((score(group[0]), path) for path, group in paths.items()), reverse=True)
        if ranked[0][0] > ranked[1][0]:
            return paths[ranked[0][1]], 'exact'
        return [], 'ambiguous'

    def resolve(self, ref):
        """Return (frames, how) where how is exact, original, ambiguous or missing."""
        parts = components(ref)
        if not parts:
            return [], 'missing'
        name = parts[-1]
        direct = self.by_name.get(name)
        if direct:
            return self._best(direct, parts, True)
        stem = PurePath(name).stem
        original = raw_stem(stem)
        if original != stem and original in self.by_stem:
            frames, how = self._best(self.by_stem[original], parts, False)
            return frames, ('original' if frames else how)
        return [], 'missing'
