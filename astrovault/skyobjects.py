"""Which catalog objects lie in an image, and which of them the pixels show.

The sky position comes from the image's astrometric solution: the one PixInsight stores in XISF files, or the usual FITS
keywords. Pixel positions count from 0 at the center of the first pixel of the first stored row.

Whether an object shows is decided by comparing it with its own surroundings: the same measurement is taken at many
places around the object. Only when the object stands out from nearly all of them does it count as visible. Stars, noise
and gradients raise the surroundings just as they raise the object, so they do not make an object visible by themselves.
"""
import gzip
import json
import math
from functools import lru_cache
from pathlib import Path

REVISION = 1
CONTROLS = 32             # places around an object it is compared with
MIN_CONTROLS = 14         # with fewer places inside the image nothing is decided
VISIBLE, UNCERTAIN = 4.0, 2.5   # scatter of the surroundings by which an object has to stand out
SMALLEST = 3.0            # radius in pixels of the smallest measured area
SAMPLES = 12              # larger objects are measured in a reduced image, at about this radius
STATES = ('visible', 'uncertain', 'not detected', 'not measured')
ASTROMETRY = 'AstrometricSolution:'


@lru_cache(maxsize=1)
def catalog():
    """The bundled objects as dictionaries, and their positions as unit vectors."""
    import numpy as np
    with gzip.open(Path(__file__).parent/'data/sky-objects.json.gz') as f:
        data = json.loads(f.read())
    objects = [dict(zip(data['columns'], o)) for o in data['objects']]
    ra, dec = (np.radians([o[k] for o in objects]) for k in ('ra', 'dec'))
    return objects, np.stack([np.cos(dec)*np.cos(ra), np.cos(dec)*np.sin(ra), np.sin(dec)], axis=1)


def _usable(solution):
    values = [*solution['center'], *solution['origin'], *solution['matrix'][0], *solution['matrix'][1]]
    if not all(math.isfinite(v) for v in values) or abs(solution['center'][1]) > 90:
        return None
    (a, b), (c, d) = solution['matrix']
    # Between 0.01 arcseconds and 0.1 degrees per pixel; anything else is no solution.
    return solution if 2.8e-6 < math.sqrt(abs(a*d-b*c)) < 0.1 else None


def from_properties(properties):
    """The solution PixInsight stores with an XISF image, without its small distortion terms."""
    def value(name):
        for prefix in ('', 'PCL:'):
            found = properties.get(prefix+ASTROMETRY+name)
            if found is not None:
                return found.get('value')
        return None
    center, origin, matrix = (value(n) for n in ('ReferenceCelestialCoordinates', 'ReferenceImageCoordinates', 'LinearTransformationMatrix'))
    if center is None or origin is None or matrix is None or str(value('ProjectionSystem') or 'Gnomonic') != 'Gnomonic':
        return None
    # PixInsight counts from the corner of the first pixel.
    return _usable({'center': [float(v) for v in center[:2]], 'origin': [float(v)-0.5 for v in origin[:2]],
                    'matrix': [[float(v) for v in row[:2]] for row in matrix[:2]]})


def from_keywords(header, height=None):
    """The solution in FITS keywords. They count rows from the bottom; with a height, the rows are stored from the top."""
    def number(name, default=None):
        try:
            return float(str(header.get(name)).strip().strip("'"))
        except ValueError:
            return default
    kinds = [str(header.get(k) or '').strip().strip("'").upper() for k in ('CTYPE1', 'CTYPE2')]
    if not (kinds[0].startswith('RA') and kinds[1].startswith('DEC') and all('TAN' in k for k in kinds)):
        return None
    center, pixel = [number('CRVAL1'), number('CRVAL2')], [number('CRPIX1'), number('CRPIX2')]
    if None in center or None in pixel:
        return None
    if number('CD1_1') is not None or number('CD1_2') is not None:
        matrix = [[number(f'CD{i}_{j}', 0.0) for j in (1, 2)] for i in (1, 2)]
    else:
        step = [number('CDELT1'), number('CDELT2')]
        if None in step:
            return None
        if any(number(f'PC{i}_{j}') is not None for i in (1, 2) for j in (1, 2)):
            matrix = [[step[i-1]*number(f'PC{i}_{j}', float(i == j)) for j in (1, 2)] for i in (1, 2)]
        else:
            angle = math.radians(number('CROTA2', 0.0))
            matrix = [[step[0]*math.cos(angle), -step[1]*math.sin(angle)], [step[0]*math.sin(angle), step[1]*math.cos(angle)]]
    origin = [pixel[0]-1, pixel[1]-1]
    if height is not None:
        origin[1] = height-pixel[1]
        matrix = [[a, -b] for a, b in matrix]
    return _usable({'center': center, 'origin': origin, 'matrix': matrix})


def read(path, index=0):
    """The astrometric solution stored in an image file, or None."""
    path = Path(path)
    if path.suffix.lower() == '.xisf':
        from xisf import XISF
        info = XISF(str(path)).get_images_metadata()
        if index >= len(info):
            raise ValueError('This image no longer exists in the XISF file. Rescan the archive.')
        found = from_properties(info[index].get('XISFProperties') or {})
        if found:
            return found
        header = {k: v[0].get('value') for k, v in (info[index].get('FITSKeywords') or {}).items() if v}
        return from_keywords(header, info[index]['geometry'][1])
    if path.suffix.lower() in {'.fits', '.fit', '.fts'}:
        from astropy.io import fits
        with fits.open(path) as hdus:
            hdu = next((h for h in hdus if h.header.get('NAXIS', 0) in {2, 3}), None)
            return from_keywords(dict(hdu.header)) if hdu is not None else None
    raise ValueError('Only XISF and FITS images can be searched for objects')


def _plane(solution, vectors):
    """Gnomonic projection in degrees, and which directions lie on this side of the sky."""
    import numpy as np
    ra, dec = (math.radians(v) for v in solution['center'])
    east = np.array([-math.sin(ra), math.cos(ra), 0])
    north = np.array([-math.sin(dec)*math.cos(ra), -math.sin(dec)*math.sin(ra), math.cos(dec)])
    toward = np.array([math.cos(dec)*math.cos(ra), math.cos(dec)*math.sin(ra), math.sin(dec)])
    depth = vectors@toward
    front = depth > 0.1
    safe = np.where(front, depth, 1)
    return np.degrees(np.stack([vectors@east/safe, vectors@north/safe])), front


def vectors(ra, dec):
    import numpy as np
    ra, dec = np.radians(np.asarray(ra, float)), np.radians(np.asarray(dec, float))
    return np.stack([np.cos(dec)*np.cos(ra), np.cos(dec)*np.sin(ra), np.sin(dec)], axis=-1)


def to_pixels(solution, directions):
    import numpy as np
    plane, front = _plane(solution, directions)
    x, y = np.linalg.solve(np.array(solution['matrix']), plane)
    return x+solution['origin'][0], y+solution['origin'][1], front


def to_sky(solution, x, y):
    xi, eta = (math.radians(m[0]*(x-solution['origin'][0])+m[1]*(y-solution['origin'][1])) for m in solution['matrix'])
    ra, dec = (math.radians(v) for v in solution['center'])
    down = math.cos(dec)-eta*math.sin(dec)
    return math.degrees(ra+math.atan2(xi, down)) % 360, math.degrees(math.atan2(math.sin(dec)+eta*math.cos(dec), math.hypot(xi, down)))


def fit(points):
    """A solution from places [x, y, ra, dec] in PixInsight's image coordinates, and the largest error in pixels."""
    import numpy as np
    points = np.array(points, float)
    middle = vectors(points[:, 2], points[:, 3]).mean(axis=0)
    center = [math.degrees(math.atan2(middle[1], middle[0])) % 360, math.degrees(math.atan2(middle[2], math.hypot(middle[0], middle[1])))]
    plane, _ = _plane({'center': center}, vectors(points[:, 2], points[:, 3]))
    x, y = points[:, 0]-0.5, points[:, 1]-0.5
    terms, *_ = np.linalg.lstsq(np.stack([x, y, np.ones(len(x))], axis=1), plane.T, rcond=None)
    matrix = terms[:2].T
    origin = np.linalg.solve(matrix, -terms[2])
    found = _usable({'center': center, 'origin': origin.tolist(), 'matrix': matrix.tolist()})
    if not found:
        raise ValueError('The astrometric solution is not usable')
    px, py, _ = to_pixels(found, vectors(points[:, 2], points[:, 3]))
    return found, float(np.hypot(px-x, py-y).max())


def scale(solution):
    """Arcseconds per pixel."""
    (a, b), (c, d) = solution['matrix']
    return math.sqrt(abs(a*d-b*c))*3600


def axes(solution, o, x, y):
    """The half axes of an object as steps in pixels from its place, or None if the catalogs give no size."""
    import numpy as np
    if not o['major']:
        return None
    major, minor = o['major'], o['minor'] or o['major']
    if o['angle'] is None:
        major = minor = math.sqrt(major*minor)  # the tilt is unknown
    ra, dec, tilt = (math.radians(v) for v in (o['ra'], o['dec'], o['angle'] or 0))
    toward = np.array([math.cos(dec)*math.cos(ra), math.cos(dec)*math.sin(ra), math.sin(dec)])
    east = np.array([-math.sin(ra), math.cos(ra), 0])
    north = np.array([-math.sin(dec)*math.cos(ra), -math.sin(dec)*math.sin(ra), math.cos(dec)])
    along, across = north*math.cos(tilt)+east*math.sin(tilt), east*math.cos(tilt)-north*math.sin(tilt)
    ends = np.array([toward*math.cos(r)+d*math.sin(r) for d, r in ((along, math.radians(major/120)), (across, math.radians(minor/120)))])
    px, py, front = to_pixels(solution, ends)
    return [[round(float(u-x), 1), round(float(v-y), 1)] for u, v in zip(px, py)] if front.all() else None


def field(solution, width, height):
    """All catalog objects that reach into the image, with their pixel position. Large objects may have their center outside."""
    import numpy as np
    objects, directions = catalog()
    ra, dec = to_sky(solution, (width-1)/2, (height-1)/2)
    step = scale(solution)
    radius = math.hypot(width, height)/2*step/3600
    sizes = _sizes()
    apart = np.degrees(np.arccos(np.clip(directions@vectors(ra, dec), -1, 1)))
    near = np.flatnonzero(apart < np.minimum(radius*1.05+sizes/120, 80))
    if not len(near):
        return []
    x, y, front = to_pixels(solution, directions[near])
    found = []
    for i, px, py, ok in zip(near, x, y, front):
        o = objects[i]
        reach = (o['minor'] or 0)*30/step  # the short half axis: certainly covered in every direction
        dx, dy = max(-px-0.5, 0, px-width+0.5), max(-py-0.5, 0, py-height+0.5)
        if ok and math.hypot(dx, dy) <= (reach if dx or dy else 0):
            found.append({**o, 'x': float(px), 'y': float(py), 'inside': not (dx or dy)})
    return found


@lru_cache(maxsize=1)
def _sizes():
    import numpy as np
    return np.array([o['major'] or 0 for o in catalog()[0]], float)


class _Levels:
    """The image at full size, half size, … so that large objects are measured with few pixels."""
    def __init__(self, pixels):
        self.levels = [pixels]

    def get(self, n):
        import numpy as np
        while len(self.levels) <= n:
            last = self.levels[-1]
            h, w = last.shape[0]//2*2, last.shape[1]//2*2
            if min(h, w) < 16:
                break
            last = last[:h, :w]
            # Empty borders (0 or NaN) stay empty.
            parts = [last[0::2, 0::2], last[1::2, 0::2], last[0::2, 1::2], last[1::2, 1::2]]
            half = (parts[0]+parts[1]+parts[2]+parts[3])/4
            for p in parts:
                half[~(p != 0)] = np.nan
            self.levels.append(half)
        n = min(n, len(self.levels)-1)
        return self.levels[n], 2**n


def _area(image, x, y, radius, average):
    import numpy as np
    x0, x1, y0, y1 = math.ceil(x-radius), math.floor(x+radius)+1, math.ceil(y-radius), math.floor(y+radius)+1
    if x0 < 0 or y0 < 0 or x1 > image.shape[1] or y1 > image.shape[0]:
        return None
    yy, xx = np.ogrid[y0:y1, x0:x1]
    values = image[y0:y1, x0:x1][(xx-x)**2+(yy-y)**2 <= radius*radius]
    good = values[np.isfinite(values) & (values != 0)]
    if len(good) < max(5, 0.9*len(values)):
        return None
    # A cluster consists of stars, so all light counts. Otherwise the median keeps single stars out.
    return float(good.mean() if average else np.median(good))


def _robust(places, values):
    """A plane through the values that ignores the places where a bright star or another object lies."""
    import numpy as np
    weights = np.ones(len(values))
    for _ in range(8):
        plane, *_ = np.linalg.lstsq(places*weights[:, None], values*weights, rcond=None)
        off = np.abs(values-places@plane)
        spread = 1.4826*np.median(off)
        if not spread > 0:
            break
        weights = 1/np.sqrt(1+(off/(2*spread))**2)
    return plane


def _measure(levels, o, step):
    """How far an object stands out from its surroundings, in units of their scatter, and the resulting state."""
    import numpy as np
    if not o['inside'] or o['type'] == 'star' or not o['major']:
        return None, 'not measured'
    half = math.sqrt(o['major']*o['minor'])*30/step
    # Galaxies are brightest in the middle, and often narrow.
    radius = max(SMALLEST, (0.3 if o['type'] == 'galaxy' else 0.6)*half)
    image, factor = levels.get(max(0, int(math.log2(radius/SAMPLES))) if radius > SAMPLES else 0)
    x, y = (o['x']+0.5)/factor-0.5, (o['y']+0.5)/factor-0.5
    r, outer = radius/factor, max(o['major']*30/step, SMALLEST)/factor
    average = 'cluster' in o['type']
    own = _area(image, x, y, r, average)
    if own is None:
        return None, 'not measured'
    around = []
    for i in range(CONTROLS):
        angle = i*2.399963  # golden angle: evenly spread, never in line with rows or diffraction spikes
        distance = outer*1.3+r+(i % 4)*max(r, 4/factor)
        dx, dy = distance*math.cos(angle), distance*math.sin(angle)
        value = _area(image, x+dx, y+dy, r, average)
        if value is not None:
            around.append((dx/outer, dy/outer, value))
    if len(around) < MIN_CONTROLS:
        return None, 'not measured'
    places, values = np.array([(1, dx, dy) for dx, dy, _ in around]), np.array([v for *_, v in around])
    # The sky is rarely flat: a plane through the surroundings gives the level expected at the object.
    plane = _robust(places, values)
    rest = values-places@plane
    own -= plane[0]
    scatter = 1.4826*float(np.median(np.abs(rest)))*math.sqrt(len(rest)/(len(rest)-3))
    if not scatter > 0:
        return None, 'not measured'
    sign = -1 if o['type'] == 'dark nebula' else 1
    contrast = float(sign*own/scatter)
    beaten = float((sign*(own-rest) > 0).mean())
    state = 'visible' if contrast >= VISIBLE and beaten >= 0.95 else 'uncertain' if contrast >= UNCERTAIN and beaten >= 0.85 else 'not detected'
    return round(contrast, 2), state


def analyse(pixels, solution):
    """All objects in the image, largest first, with position, contrast and state."""
    height, width = pixels.shape
    levels, step, found = _Levels(pixels), scale(solution), []
    for o in field(solution, width, height):
        contrast, state = _measure(levels, o, step)
        found.append({**o, 'contrast': contrast, 'state': state})
    return sorted(found, key=lambda o: -(o['major'] or 0))
