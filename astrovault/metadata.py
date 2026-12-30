"""Bounded, header-only readers. Pixel data and source files are never modified."""
import json
import math
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from .quality import extract
from .calibration import classify, classify_light
from .coordinates import position
from .software import RASTER, image_software

SUPPORTED = {'.fits', '.fit', '.fts', '.xisf', '.tif', '.tiff', '.png', '.jpg', '.jpeg', '.gif'}

def fits_header(path):
    h = {}
    with open(path, 'rb') as f:
        for _ in range(512):
            block = f.read(2880)
            if len(block) != 2880:
                raise ValueError('Truncated FITS header')
            for i in range(0, 2880, 80):
                card = block[i:i+80].decode('ascii', errors='replace')
                key = card[:8].strip()
                if key == 'END':
                    return h
                if key=='HIERARCH' and '=' in card[8:]:
                    long_key,value=card[8:].split('=',1)
                    key=long_key.strip();value=value.strip()
                else:
                    if card[8:10] != '= ':continue
                    value = card[10:].strip()
                if value.startswith("'"):
                    m = re.match(r"'((?:[^']|'')*)'", value)
                    if not m:
                        raise ValueError('Invalid FITS string')
                    h[key] = m[1].replace("''", "'").strip()
                else:
                    value = value.split('/')[0].strip()
                    try:
                        h[key] = float(value.replace('D', 'E'))
                    except ValueError:
                        h[key] = value
    raise ValueError('FITS header exceeds 1.4 MB limit')

def local_name(element):
    return element.tag.split('}')[-1].lower()

def xisf_images(path):
    """Return top-level image elements, excluding nested previews/thumbnails."""
    with open(path, 'rb') as f:
        prefix = f.read(16)
        if len(prefix) != 16 or prefix[:8] != b'XISF0100':
            raise ValueError('Invalid or truncated XISF signature')
        size = struct.unpack('<I', prefix[8:12])[0]
        if size > 8 * 1024 * 1024:
            raise ValueError('XISF XML header exceeds 8 MB limit')
        raw = f.read(size)
        if len(raw) != size:
            raise ValueError('Truncated XISF XML header')
    if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
        raise ValueError('XML entities are unsupported')
    root = ET.fromstring(raw)
    images = [x for x in root if local_name(x) == 'image']
    if not images:
        raise ValueError('XISF contains no top-level Image elements; root: '+local_name(root))
    return images

def xisf_headers(path):
    headers = []
    for index, img in enumerate(xisf_images(path)):
        h = {}
        for x in img:
            if local_name(x) == 'fitskeyword':
                value = x.attrib.get('value', '').strip()
                if value.startswith("'") and value.endswith("'"):
                    value = value[1:-1].replace("''", "'").strip()
                h[x.attrib['name']] = value
        for prop in img:
            if local_name(prop)=='property' and prop.attrib.get('id') and 'location' not in prop.attrib:
                value=prop.attrib.get('value',prop.text)
                if value is not None and not list(prop):h.setdefault(prop.attrib['id'],value)
        geometry = img.attrib.get('geometry', '').split(':')
        if len(geometry) >= 2:
            h['NAXIS1'], h['NAXIS2'] = geometry[:2]
        h['AVIMAGEINDEX'] = index
        h['AVIMAGENAME'] = img.attrib.get('id') or 'Image '+str(index+1)
        headers.append(h)
    return headers

def xisf_header(path, image_index=0):
    return xisf_headers(path)[image_index]

def metadata_records(path, settings):
    path = Path(path)
    if path.suffix.lower() == '.xisf':
        return [metadata(path, settings, header=h, image_index=i) for i, h in enumerate(xisf_headers(path))]
    return [metadata(path, settings)]

def number(value):
    try:
        v = float(value)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None

def metadata(path, settings, header=None, image_index=0):
    path = Path(path)
    suffix = path.suffix.lower()
    h = header if header is not None else fits_header(path) if suffix in {'.fits', '.fit', '.fts'} else xisf_header(path) if suffix == '.xisf' else image_software(path) if suffix in RASTER else {}
    # Explicit AstroVault metadata sidecar; overrides are retained in the raw record.
    sidecar = Path(str(path) + '.json')
    if sidecar.exists():
        if sidecar.stat().st_size > 1024 * 1024:
            raise ValueError('Sidecar exceeds 1 MB limit')
        extra = json.loads(sidecar.read_text(encoding='utf-8-sig'))
        if not isinstance(extra, dict):
            raise ValueError('Sidecar must be a JSON object of FITS-style keys')
        h.update(extra)
    def get(*keys):
        return next((h[k] for k in keys if h.get(k) not in (None, '')), None)
    kind = str(get('IMAGETYP', 'FRAME') or 'UNKNOWN').upper()
    kind = 'DARKFLAT' if ('DARK' in kind and 'FLAT' in kind) else next((x for x in ('BIAS','DARK','FLAT','LIGHT') if x in kind), 'UNKNOWN')
    stage = str(get('AVSTAGE') or ('MASTER' if 'MASTER' in str(get('IMAGETYP','FRAME') or '').upper() else 'RAW' if suffix in {'.fits','.fit','.fts','.xisf'} else 'PROCESSED')).upper()
    if stage not in {'RAW', 'INTERMEDIATE', 'MASTER', 'PROCESSED'}:
        raise ValueError('AVSTAGE must be RAW, INTERMEDIATE, MASTER, or PROCESSED')
    kind,stage,calibration_meta = classify(path,h,kind,stage)
    stage,stage_meta = classify_light(path,h,kind,stage)
    calibration_meta = calibration_meta or stage_meta
    observed = get('DATE-OBS')
    dt = None
    if observed:
        try:
            dt = datetime.fromisoformat(str(observed).replace('Z', '+00:00'))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            dt = dt.astimezone(timezone.utc)
        except ValueError:
            pass
    night = None
    if dt:
        local = dt.astimezone(ZoneInfo(settings['timezone']))
        night = (local - timedelta(hours=settings['night_boundary_hour'])).date().isoformat()
    quality,metric_meta=extract(h)
    pointing=position(h) or {}
    return dict(path=str(path.resolve()), image_index=image_index, image_name=str(h.get('AVIMAGENAME') or path.stem), kind=kind, stage=stage,
        target=str(get('OBJECT') or 'Unassigned'), observed=dt.isoformat() if dt else None, night=night,
        exposure=number(get('EXPTIME','EXPOSURE')), camera=get('INSTRUME'), telescope=get('TELESCOP'),
        filter=get('FILTER'), gain=number(get('GAIN')), offset=number(get('OFFSET')),
        binx=number(get('XBINNING')), biny=number(get('YBINNING')),
        width=number(get('NAXIS1')), height=number(get('NAXIS2')),
        temperature=quality['temperature'], readmode=get('READMODE'),
        hfr=quality['hfr'], fwhm=quality['fwhm'], eccentricity=quality['eccentricity'],
        stars=quality['stars'], guiding_rms=quality['guiding_rms'],metric_meta=json.dumps(metric_meta),
        ra=pointing.get('ra'), dec=pointing.get('dec'), coordinate_source=pointing.get('source'),
        train_id=None, calibration_meta=json.dumps(calibration_meta), raw=json.dumps(h, default=str))
