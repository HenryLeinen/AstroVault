"""Satellite and airplane trails in lights and stacks.

A trail is a straight line. Even one that is too faint for single pixels stands out once the pixels along it are added
up, so the image is summed along the lines of all directions and positions (a fast discrete Radon transform). Stars
are capped, large bright areas such as galaxies are left out.
"""
import math
import warnings

from . import measure

REVISION = 1
SIDE = 1024               # the image is reduced to at most this many pixels per side
CERTAIN = 15.0            # signal of a line in sigma; sky, stars and galaxies of real lights stay below 12.5
EXPECTED = 7.0            # the same for a line whose position is known from a light
MOST = 6                  # trails searched for in one image
SPAN = 14                 # half width of the measured cross-section, in reduced pixels
CAP = 3.0


def _reduced(data, pattern):
    """Sky-subtracted image in units of its noise, reduced in size, and the reduction."""
    import numpy as np
    block = max(1, math.ceil(max(data.shape)/SIDE))
    if pattern and block % 2:
        block += 1  # every block then holds the same colors
    height, width = data.shape[0]//block, data.shape[1]//block
    small = data[:height*block, :width*block]
    empty = ~np.isfinite(small) | (small == 0)
    holes = empty.any()
    small = np.where(empty, np.nan, small) if holes else small
    small = small.reshape(height, block, width, block).mean(axis=(1, 3))
    means, scatter, top, left = measure._tiles(small, 32)
    if not np.isfinite(means).any():
        raise ValueError('The image contains no usable pixels')
    flat = (small-measure._expand(measure._smooth_grid(means), 32, top, left, small.shape))/max(float(np.nanpercentile(scatter, 40)), 1e-9)
    # Sensors add faint patterns along rows and columns.
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')  # empty borders
        flat = flat-np.nan_to_num(np.nanmedian(np.clip(flat, -CAP, CAP), axis=1))[:, None]
        flat = flat-np.nan_to_num(np.nanmedian(np.clip(flat, -CAP, CAP), axis=0))[None]
    return flat.astype(np.float32), block


def _box(plane, half):
    """Mean of the square around every pixel."""
    import numpy as np
    size = 2*half+1
    total = np.cumsum(np.cumsum(np.pad(plane, ((half+1, half), (half+1, half))), axis=0, dtype=np.float64), axis=1)
    return (total[size:, size:]-total[:-size, size:]-total[size:, :-size]+total[:-size, :-size])/size**2


def _sums(plane, side):
    """Sums along all lines that climb 0 to side−1 rows over the full width: [climb, first row + side]."""
    import numpy as np
    strips = np.zeros((side, 1, 2*side), np.float32)
    strips[:, 0, side:] = plane.T
    width = 1
    while width < side:
        left, right = strips[0::2], strips[1::2]
        joined = np.zeros((left.shape[0], 2*width, 2*side), np.float32)
        for climb in range(2*width):
            half, shift = climb//2, (climb+1)//2
            joined[:, climb, :2*side-shift] = right[:, half, shift:]
            joined[:, climb] += left[:, half]
        strips, width = joined, 2*width
    return strips[0]


def _strongest(plane, valid):
    """The line with the highest signal: (signal, two points on it)."""
    import numpy as np
    side = 1 << math.ceil(math.log2(max(plane.shape)))
    values, weights = np.zeros((side, side), np.float32), np.zeros((side, side), np.float32)
    values[:plane.shape[0], :plane.shape[1]] = plane
    weights[:plane.shape[0], :plane.shape[1]] = valid
    best = (0.0, None)
    for turn, view in enumerate((lambda a: a, lambda a: a[::-1], lambda a: a.T, lambda a: a.T[::-1])):
        total, count = _sums(view(values), side), _sums(view(weights), side)
        signal = np.where(count > max(60, .18*min(plane.shape)), total/np.sqrt(np.maximum(count, 1)), 0)
        climb, start = np.unravel_index(int(signal.argmax()), signal.shape)
        if signal[climb, start] > best[0]:
            rows, columns = np.array([start-side, start-side+climb], float), np.array([0, side-1], float)
            if turn % 2:
                rows = side-1-rows
            best = (float(signal[climb, start]), (rows, columns) if turn > 1 else (columns, rows))
    return best


def _clip(xs, ys, shape):
    """The part of the line inside the image."""
    (x, x2), (y, y2) = xs, ys
    dx, dy = x2-x, y2-y
    low, high = -math.inf, math.inf
    for position, step, limit in ((x, dx, shape[1]-1), (y, dy, shape[0]-1)):
        if abs(step) < 1e-9:
            if not 0 <= position <= limit:
                return None
            continue
        a, b = sorted((-position/step, (limit-position)/step))
        low, high = max(low, a), min(high, b)
    return None if high <= low else (x+low*dx, y+low*dy, x+high*dx, y+high*dy)


def _profile(flat, line):
    """Pixels along the line (rows) at every distance from it (columns)."""
    import numpy as np
    x1, y1, x2, y2 = line
    length = math.hypot(x2-x1, y2-y1)
    ux, uy = (x2-x1)/length, (y2-y1)/length
    along, across = np.arange(int(length)+1)[:, None], np.arange(-SPAN, SPAN+1)[None]
    x, y = np.rint(x1+along*ux-across*uy).astype(int), np.rint(y1+along*uy+across*ux).astype(int)
    inside = (x >= 0) & (y >= 0) & (x < flat.shape[1]) & (y < flat.shape[0])
    values = np.full(x.shape, np.nan)
    values[inside] = flat[y[inside], x[inside]]
    return values, length


def _describe(flat, line):
    """Where the trail starts and ends, its brightness, width and strength. None if it is no evenly filled line."""
    import numpy as np
    values, length = _profile(flat, line)
    pieces = [p for p in np.array_split(values, 24) if len(p)]
    with warnings.catch_warnings():
        warnings.simplefilter('ignore')  # pieces outside the image
        # Medians, because stars on the line are brighter than the trail.
        cross = np.array([np.nanmedian(p, axis=0) for p in pieces])
        cross = np.nan_to_num(cross-np.nanmedian(np.where(np.abs(np.arange(-SPAN, SPAN+1)) >= 9, cross, np.nan), axis=1)[:, None])
    middle = np.median(cross, axis=0)
    middle = middle if middle.max() > 0 else cross.mean(axis=0)
    center = int(np.argmax(np.where(np.abs(np.arange(-SPAN, SPAN+1)) <= 4, middle, -np.inf)))
    height = cross[:, center-1:center+2].mean(axis=1)
    typical = float(np.median(np.sort(height)[-12:]))
    if typical <= 0:
        return None
    on = height > .35*typical
    # Few gaps: airplanes and tumbling satellites blink, but chance alignments of stars are mostly empty.
    first, last = int(np.argmax(on)), len(on)-1-int(np.argmax(on[::-1]))
    if last-first < 4 or on[first:last+1].mean() < .7:
        return None
    shape = np.clip(np.median(cross[first:last+1][on[first:last+1]], axis=0), 0, None)
    peak = float(shape[center])
    if peak <= 0:
        return None
    low, high = center, center
    while low > 0 and shape[low-1] > .3*peak:
        low -= 1
    while high < 2*SPAN and shape[high+1] > .3*peak:
        high += 1
    x1, y1, x2, y2 = line
    ux, uy, shift = (x2-x1)/length, (y2-y1)/length, center-SPAN
    ends = [(x1+ux*length*p-uy*shift, y1+uy*length*p+ux*shift) for p in (first/len(on), (last+1)/len(on))]
    part = (last+1-first)/len(on)*float(on[first:last+1].mean())
    light = float(shape[low:high+1].sum())
    return {'line': (*ends[0], *ends[1]), 'brightness': peak, 'width': high-low+1,
            'strength': light*part*length/math.hypot(*flat.shape)}


def _public(found, block, signal):
    line = [round((v+.5)*block, 1) for v in found['line']]
    return {'line': line, 'signal': round(signal, 1), 'brightness': round(found['brightness'], 2), 'width': found['width']*block,
            'strength': round(found['strength'], 3)}


def _same(line, other, reach):
    """Whether two lines lie on each other within ``reach`` pixels."""
    (x1, y1, x2, y2), (a1, b1, a2, b2) = line, other
    dx, dy, ex, ey = x2-x1, y2-y1, a2-a1, b2-b1
    length, extent = math.hypot(dx, dy), math.hypot(ex, ey)
    if abs(dx*ey-dy*ex) > math.sin(math.radians(2.5))*length*extent:
        return False
    middle = (a1+a2)/2, (b1+b2)/2
    return abs((middle[0]-x1)*dy-(middle[1]-y1)*dx)/length < reach


def detect(data, pattern=''):
    """All trails of an image that ``measure.load`` returned, the strongest first. Positions are pixels of the image."""
    import numpy as np
    flat, block = _reduced(data, pattern)
    valid = np.isfinite(flat)
    plane = np.where(valid, np.clip(flat, -CAP, CAP), 0)
    valid &= _box(plane, 7) < 1.5
    trails = []
    for _ in range(MOST):
        signal, points = _strongest(np.where(valid, plane, 0), valid)
        line = signal >= CERTAIN and _clip(*points, flat.shape)
        if not line:
            break
        found = _describe(flat, line)
        # A wide airplane trail has a halo, which looks like more trails beside it.
        if found and not any(_same(found['line'], [v/block-.5 for v in t['line']], 20) for t in trails):
            trails.append(_public(found, block, signal))
        # Leave it out and look for the next one.
        x1, y1, x2, y2 = found['line'] if found else line
        reach, length = (found['width']/2+3 if found else 3), math.hypot(x2-x1, y2-y1)
        rows, columns = np.ogrid[:flat.shape[0], :flat.shape[1]]
        valid &= np.abs((columns-x1)*(y2-y1)-(rows-y1)*(x2-x1))/length > reach
    return sorted(trails, key=lambda t: -t['strength'])


def level(trails):
    """All trails of a light as one number: 0 is none, 1–3 barely visible, 10 a bright airplane.

    The strength is brightness in units of the noise times width and share of the diagonal. It spans a factor of
    a thousand, hence the logarithm.
    """
    return round(min(10.0, 3*math.log10(1+10*sum(t['strength'] for t in trails))), 1)


def _moved(trail, stars, target, height):
    """Where a trail of a light lies in a stack, or None. Both are star lists as ``measure`` returns them."""
    import numpy as np
    for mirrored in (False, True):  # FITS files may be read from the bottom up
        ours = [[s[0], height-1-s[1], s[2]] for s in stars] if mirrored else stars
        paired = measure.match(ours, target)
        if paired:
            p = np.array([ours[a][0]+1j*ours[a][1] for a, _ in paired[0]])
            q = np.array([target[b][0]+1j*target[b][1] for _, b in paired[0]])
            factor = ((q-q.mean())*np.conj(p-p.mean())).sum()/(np.abs(p-p.mean())**2).sum()
            x1, y1, x2, y2 = trail['line']
            ends = [(x+1j*(height-1-y if mirrored else y)-p.mean())*factor+q.mean() for x, y in ((x1, y1), (x2, y2))]
            return ends[0].real, ends[0].imag, ends[1].real, ends[1].imag
    return None


def _along(plane, line):
    """The signal of a trail expected on this line, allowing for a small error of its position."""
    import numpy as np
    x1, y1, x2, y2 = line
    length = math.hypot(x2-x1, y2-y1)
    nx, ny = -(y2-y1)/length, (x2-x1)/length
    best = 0.0
    for tilt in (-2, -1, 0, 1, 2):
        values = _profile(plane, (x1+nx*tilt, y1+ny*tilt, x2-nx*tilt, y2-ny*tilt))[0]
        count = np.isfinite(values).sum(axis=0)
        mean = np.nansum(values, axis=0)/np.maximum(count, 1)
        around = np.abs(np.arange(-SPAN, SPAN+1)) >= 8
        signal = (mean-np.median(mean[around]))*np.sqrt(count)
        near = slice(SPAN-3, SPAN+4)
        if count[near].min() > 60:
            best = max(best, float(signal[near].max()))
    return best


def left_over(data, shapes, lights):
    """Trails that are still visible in a stack: [{'line', 'signal', 'light'}], ``light`` being None if unknown.

    ``shapes`` are the stars of the stack, ``lights`` its members: [{'id', 'stars', 'trails', 'height'}].
    """
    import numpy as np
    found = [{'line': t['line'], 'signal': t['signal'], 'light': None} for t in detect(data)]
    flat, block = _reduced(data, '')
    plane = np.clip(flat, -CAP, CAP)
    plane[_box(np.nan_to_num(plane), 7) >= 1.5] = np.nan
    for light in lights:
        for trail in light['trails']:
            line = _moved(trail, light['stars'], shapes, light['height'])
            if not line:
                continue
            here = next((f for f in found if _same(f['line'], line, 10*block)), None)
            if here:
                here['light'] = here['light'] or light['id']
                continue
            inside = _clip(line[::2], line[1::2], [n*block for n in flat.shape])
            if not inside or math.hypot(inside[2]-inside[0], inside[3]-inside[1]) < 60*block:
                continue
            signal = _along(plane, [(v+.5)/block-.5 for v in inside])
            if signal >= EXPECTED:
                found.append({'line': [round(v, 1) for v in inside], 'signal': round(signal, 1), 'light': light['id']})
    return sorted(found, key=lambda f: -f['signal'])
