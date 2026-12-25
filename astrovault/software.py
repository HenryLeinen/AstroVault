"""Software evidence: the programs that recorded or processed an image, as far as its metadata names them.

Capture software names itself in FITS headers (``SWCREATE``). Processing software is found in
``PROGRAM``/``SOFTWARE`` headers, in PixInsight's processing history (which also records tools such as
BlurXTerminator) and in the software tags of TIFF, JPEG and PNG images. Many programs write none of
these, so missing evidence never proves that a program was not used.
"""
import re
import struct

CAPTURE, PROCESSING = 'capture_software', 'processing_software'
SOFTWARE_KINDS = (CAPTURE, PROCESSING)
# One name per product, whatever version or edition the metadata mentions.
KNOWN = [(name, kind, re.compile(pattern, re.I)) for name, kind, pattern in (
    ('N.I.N.A.', CAPTURE, r'n\.i\.n\.a\b|\bnina\b|nighttime imaging'),
    ('StellaVita', CAPTURE, r'stella ?vita'),
    ('ASIAIR', CAPTURE, r'\basi ?air'),
    ('ASIStudio', CAPTURE, r'asi ?(?:studio|cap\b|img\b)'),
    ('SharpCap', CAPTURE, r'sharpcap'),
    ('FireCapture', CAPTURE, r'firecapture'),
    ('ToupSky', CAPTURE, r'toupsky'),
    ('Sequence Generator Pro', CAPTURE, r'sequence ?generator'),
    ('MaxIm DL', CAPTURE, r'maxim ?dl'),
    ('KStars / Ekos', CAPTURE, r'\b(?:kstars|ekos)\b'),
    ('Astro Photography Tool', CAPTURE, r'astro ?photography ?tool'),
    ('CCDciel', CAPTURE, r'ccdciel'),
    ('AstroDMx Capture', CAPTURE, r'astrodmx'),
    ('BackyardEOS / BackyardNIKON', CAPTURE, r'backyard ?(?:eos|nikon)'),
    ('digiCamControl', CAPTURE, r'digicamcontrol'),
    ('BlurXTerminator', PROCESSING, r'blurx ?terminator'),
    ('NoiseXTerminator', PROCESSING, r'noisex ?terminator'),
    ('StarXTerminator', PROCESSING, r'starx ?terminator'),
    ('StarNet', PROCESSING, r'starnet'),
    ('GraXpert', PROCESSING, r'graxpert'),
    ('PixInsight', PROCESSING, r'pixinsight'),
    ('Siril', PROCESSING, r'\bsiril\b'),
    ('RegiStax', PROCESSING, r'registax'),
    ('AutoStakkert!', PROCESSING, r'(?:auto|astro) ?stakkert'),
    ('Astro Pixel Processor', PROCESSING, r'astro ?pixel ?processor'),
    ('DeepSkyStacker', PROCESSING, r'deep ?sky ?stacker'),
    ('Sequator', PROCESSING, r'\bsequator\b'),
    ('ASTAP', PROCESSING, r'\bastap\b'),
    ('Astrometrica', PROCESSING, r'astrometrica'),
    ('WinJUPOS', PROCESSING, r'winjupos'),
    ('PIPP', PROCESSING, r'\bpipp\b'),
    ('AstroSurface', PROCESSING, r'astrosurface'),
    ('Seti Astro Suite', PROCESSING, r'seti ?astro'),
    ('Adobe Lightroom', PROCESSING, r'lightroom'),
    ('Adobe Photoshop', PROCESSING, r'photoshop'),
    ('GIMP', PROCESSING, r'\bgimp\b'),
    ('Affinity Photo', PROCESSING, r'affinity'),
    ('Luminar', PROCESSING, r'\bluminar\b'),
    ('Topaz Labs', PROCESSING, r'\btopaz\b'),
    ('darktable', PROCESSING, r'darktable'),
    ('RawTherapee', PROCESSING, r'rawtherapee'))]
NAMES = {kind: [name for name, k, _ in KNOWN if k == kind] for kind in SOFTWARE_KINDS}
VERSION = re.compile(r'(?<![\w.])v?(\d+(?:\.\d+)+(?:-\d+)?)', re.I)
CREATOR_KEYS = ('PCL:ASTROMETRICSOLUTION:CREATORAPPLICATION', 'ASTROMETRICSOLUTION:CREATORAPPLICATION')
HISTORY_KEY = 'PIXINSIGHT:PROCESSINGHISTORY'
PROCESS = re.compile(r'<instance class="([^"]+)"')
IMAGE_KEY = 'AVSOFTWARE'  # software tags read from TIFF, JPEG and PNG files, one per line
RASTER = {'.tif', '.tiff', '.png', '.jpg', '.jpeg'}


def identify(text, fallback):
    """(product, kind, version) for a software text; unknown programs keep their name without the version."""
    text = ' '.join(str(text).split())
    found = VERSION.search(text)
    version = found[1] if found else None
    for name, kind, pattern in KNOWN:
        if pattern.search(text):
            return name, kind, version
    name = (text[:found.start()] if found else text).strip(' ,;:-_/(')
    # Camera firmware ("Ver.01.30") and bare numbers are not programs.
    if len(re.findall(r'[^\W\d_]', name)) < 3 or re.fullmatch(r'ver(sion)?\.?.*', name, re.I):
        return None
    return name[:200], fallback, version


def software(raw, stage):
    """Programs named by one image's metadata (upper-case keys): [(kind, product, version, key)], each product once."""
    found = {}

    def add(text, key, fallback):
        match = identify(text, fallback)
        if match:
            name, kind, version = match
            if (kind, name) not in found or (version and not found[kind, name][0]):
                found[kind, name] = (version, key)
    if raw.get('SWCREATE'):
        add(raw['SWCREATE'], 'SWCREATE', CAPTURE)
    for key in ('PROGRAM', 'SOFTWARE', 'CREATOR'):
        if isinstance(raw.get(key), str) and raw[key].strip():
            add(raw[key], key, CAPTURE if stage == 'RAW' else PROCESSING)
    for key in CREATOR_KEYS:
        if raw.get(key):
            add(raw[key], key, PROCESSING)
    history = raw.get(HISTORY_KEY)
    if isinstance(history, str) and history:
        add('PixInsight', HISTORY_KEY, PROCESSING)
        # Only the names of the processes count: parameters mention many other words.
        for process in set(PROCESS.findall(history)):
            if any(pattern.search(process) for _, _, pattern in KNOWN):
                add(process, HISTORY_KEY, PROCESSING)
    for line in str(raw.get(IMAGE_KEY) or '').splitlines():
        add(line, 'image software tag', PROCESSING)
    return [(kind, name, version, key) for (kind, name), (version, key) in found.items()]


# --- software tags in raster images -------------------------------------------------------------
_XMP = re.compile(r'(?:CreatorTool|softwareAgent)(?:\s*=\s*["\']|>)([^"\'<]*)')
_LIMIT = 4 * 1024 * 1024


def _xmp(data):
    text = data.decode('utf-8', errors='replace') if isinstance(data, bytes) else str(data or '')
    return _XMP.findall(text[:_LIMIT])


def _png(path):
    """Read text chunks by seeking over the pixel data; Pillow would decode the whole image to find them."""
    import zlib
    result = []
    with open(path, 'rb') as f:
        if f.read(8) != b'\x89PNG\r\n\x1a\n':
            return result
        for _ in range(100000):
            head = f.read(8)
            if len(head) < 8 or head[4:] == b'IEND':
                break
            size, kind = struct.unpack('>I4s', head)
            if kind not in (b'tEXt', b'iTXt', b'zTXt') or size > _LIMIT:
                f.seek(size + 4, 1)
                continue
            key, _, value = f.read(size).partition(b'\0')
            f.seek(4, 1)
            if kind == b'zTXt':
                value = zlib.decompressobj().decompress(value[1:], _LIMIT)
            elif kind == b'iTXt':
                packed, value = value[:1] == b'\1', value[2:].split(b'\0', 2)[-1]
                if packed:
                    value = zlib.decompressobj().decompress(value, _LIMIT)
            if key == b'Software':
                result.append(value.decode('utf-8', errors='replace'))
            elif key == b'XML:com.adobe.xmp':
                result += _xmp(value)
    return result


def _tiff(path):
    import tifffile
    with tifffile.TiffFile(path) as tif:
        tags = tif.pages[0].tags
        return [str(tags[305].value) if 305 in tags else '', *(_xmp(tags[700].value) if 700 in tags else [])]


def _jpeg(path):
    import warnings
    from PIL import Image
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', Image.DecompressionBombWarning)  # large mosaics are normal; only the header is read
        image = Image.open(path)
    with image:
        return [str(image.getexif().get(305) or ''), *_xmp(image.info.get('xmp'))]


def image_software(path):
    """Header record with the software tags of a TIFF, JPEG or PNG image. Pixel data is not decoded."""
    reader = {'.png': _png, '.jpg': _jpeg, '.jpeg': _jpeg}.get(path.suffix.lower(), _tiff)
    try:
        values = reader(path)
    except Exception:  # an unreadable tag must not keep an image out of the catalog
        return {}
    lines = list(dict.fromkeys(v for v in (' '.join(v.replace('\0', ' ').split())[:200] for v in values) if v))
    return {IMAGE_KEY: '\n'.join(lines[:50])} if lines else {}
