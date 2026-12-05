"""Conservative display associations; never imply acquisition or processing lineage."""
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from .paths import within

RASTER = {'.png','.jpg','.jpeg','.gif','.tif','.tiff'}

def words(value):
    value = unicodedata.normalize('NFKC', str(value)).casefold()
    # Treat catalog forms M31 / M 31, NGC7000 / NGC 7000 alike, without substring matches.
    value = re.sub(r'(?<![^\W_])(m|ngc|ic|sh2|ldn|lbn|barnard)[\s_-]*0*(\d+)(?![^\W_])', lambda m:m[1]+str(int(m[2])),value)
    return re.findall(r'[^\W_]+',value)

@lru_cache(maxsize=4096)
def _name_words(name):
    return tuple(words(name))

def processed_target(frame, names, roots):
    if frame['stage']!='PROCESSED' or frame['kind'] in {'DARK','FLAT','BIAS','DARKFLAT'}:
        return None
    if frame['target'] and frame['target']!='Unassigned':
        return frame['target'], 'OBJECT metadata'
    tokens = {name:list(_name_words(name)) for name in names if name!='Unassigned'}
    def matches(value):
        hay = words(value)
        return [name for name,needle in tokens.items() if needle and any(hay[i:i+len(needle)]==needle for i in range(len(hay)-len(needle)+1))]
    path = Path(frame['path'])
    candidates = matches(path.stem)
    if candidates:
        return (candidates[0],'filename suggestion') if len(candidates)==1 else None
    boundary = next((Path(r) for r in sorted(roots,key=len,reverse=True) if within(path,r)),None)
    if boundary is not None:
        for directory in path.parents:
            if not within(directory,boundary):
                break
            candidates = matches(directory.name)
            if candidates:
                return (candidates[0],'folder suggestion') if len(candidates)==1 else None
    return None

def processed_order(frame):
    extension=Path(frame['path']).suffix.lower()
    return (0 if extension in RASTER else 1,-(frame.get('mtime') or 0),frame['path'],frame['image_index'])
