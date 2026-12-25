"""Header sky positions and conservative coordinate-to-target suggestions.

Positions are read from recorded headers only. A match means the pointing lies
within the configured radius of the median position of frames that name the
target; it does not prove the intended object or field.
"""
import json
import math
import re

def _number(value):
    try:
        v = float(str(value).strip())
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None

def _sexagesimal(value, hours):
    text = str(value).strip()
    parts = re.findall(r'[-+]?\d+(?:\.\d+)?', text)
    if not parts or len(parts) > 3:
        return None
    if len(parts) == 1 and not re.search(r'[\s:hdm°\'"]', text):
        v = _number(parts[0])
        return None if v is None else v * (15 if hours else 1)
    negative = text.lstrip().startswith('-')
    values = [abs(float(p)) for p in parts] + [0.0] * (3 - len(parts))
    if values[1] >= 60 or values[2] >= 60:
        return None
    v = values[0] + values[1] / 60 + values[2] / 3600
    v = -v if negative else v
    return v * 15 if hours else v

def position(header):
    """Return {'ra','dec','source'} in degrees, or None when no valid position is recorded."""
    h = header if isinstance(header, dict) else json.loads(header or '{}')
    def valid(ra, dec, source):
        if ra is None or dec is None or not -90 <= dec <= 90:
            return None
        return {'ra': ra % 360, 'dec': dec, 'source': source}
    # XISF observation centre (written by acquisition software or a plate solver).
    found = valid(_number(h.get('Observation:Center:RA')), _number(h.get('Observation:Center:Dec')), 'XISF Observation:Center')
    if found:
        return found
    if 'RA' in str(h.get('CTYPE1', '')).upper() and 'DEC' in str(h.get('CTYPE2', '')).upper():
        found = valid(_number(h.get('CRVAL1')), _number(h.get('CRVAL2')), 'WCS reference')
        if found:
            return found
    found = valid(_number(h.get('RA')), _number(h.get('DEC')), 'RA/DEC header')
    if found:
        return found
    if h.get('OBJCTRA') not in (None, '') and h.get('OBJCTDEC') not in (None, ''):
        return valid(_sexagesimal(h['OBJCTRA'], True), _sexagesimal(h['OBJCTDEC'], False), 'OBJCTRA/OBJCTDEC header')
    return None

def site(header):
    """Recorded observing site as (latitude, longitude) in degrees, east positive, or None."""
    for lat, lon in (('SITELAT', 'SITELONG'), ('LAT-OBS', 'LONG-OBS'), ('Observation:Location:Latitude', 'Observation:Location:Longitude')):
        if header.get(lat) in (None, '') or header.get(lon) in (None, ''):
            continue
        latitude, longitude = (_sexagesimal(header[k], False) for k in (lat, lon))
        if latitude is None or longitude is None or abs(latitude) > 90 or not -180 <= longitude <= 360 or (latitude == 0 and longitude == 0):
            continue
        return latitude, longitude - 360 if longitude > 180 else longitude
    return None

def sites(frames):
    """Observing sites named by raw images, most nights first. Positions within about 0.1° count as one site."""
    groups = {}
    for f in frames:
        found = site(json.loads(f['raw'] or '{}')) if f['present'] and not f['scan_error'] and f['stage'] == 'RAW' else None
        if found:
            group = groups.setdefault((round(found[0], 1), round(found[1], 1)), {'positions': [], 'nights': set()})
            group['positions'].append(found)
            group['nights'].add(f['night'])
    result = []
    for group in groups.values():
        middle = [sorted(p[i] for p in group['positions'])[len(group['positions']) // 2] for i in (0, 1)]
        result.append({'latitude': round(middle[0], 4), 'longitude': round(middle[1], 4), 'images': len(group['positions']),
                       'nights': len(group['nights'] - {None})})
    return sorted(result, key=lambda s: (-s['nights'], -s['images']))

def _vector(p):
    ra, dec = math.radians(p['ra']), math.radians(p['dec'])
    return (math.cos(dec) * math.cos(ra), math.cos(dec) * math.sin(ra), math.sin(dec))

def separation(a, b):
    va, vb = _vector(a), _vector(b)
    dot = max(-1.0, min(1.0, sum(x * y for x, y in zip(va, vb))))
    return math.degrees(math.acos(dot))

def centre(positions):
    """Median of unit-vector components: robust against a minority of mislabelled frames."""
    if not positions:
        return None
    vectors = [_vector(p) for p in positions]
    median = []
    for axis in range(3):
        values = sorted(v[axis] for v in vectors)
        n = len(values)
        median.append(values[n // 2] if n % 2 else (values[n // 2 - 1] + values[n // 2]) / 2)
    norm = math.sqrt(sum(x * x for x in median))
    if norm < 1e-9:
        return None
    x, y, z = (v / norm for v in median)
    return {'ra': math.degrees(math.atan2(y, x)) % 360, 'dec': math.degrees(math.asin(max(-1, min(1, z))))}

def reference_positions(frames):
    """Target name -> median pointing of named, valid light frames (raw or stacked)."""
    groups = {}
    for f in frames:
        if f['kind'] != 'LIGHT' or f['stage'] not in {'RAW', 'MASTER'} or f['target'] in (None, '', 'Unassigned'):
            continue
        p = f.get('position')
        if p:
            groups.setdefault(f['target'], []).append(p)
    return {name: centre(items) | {'frames': len(items)} for name, items in groups.items() if centre(items)}

def suggest(p, references, radius):
    """Return (target, separation, candidates). target is None when no unique match exists."""
    if not p:
        return None, None, []
    near = sorted(({'target': name, 'separation': round(separation(p, ref), 4)} for name, ref in references.items()
                   if separation(p, ref) <= radius), key=lambda c: (c['separation'], c['target']))
    # A unique match, or a nearest target at most half as far as the next one.
    if len(near) == 1 or (len(near) > 1 and near[0]['separation'] * 2 <= near[1]['separation']):
        return near[0]['target'], near[0]['separation'], near
    return None, None, near
