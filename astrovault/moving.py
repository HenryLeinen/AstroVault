"""Asteroids and comets in the lights of a session: point sources that move steadily against the stars.

1. All point sources of every light are found, down to a low limit, and placed on the sky of one reference light by its stars.
2. Sources that are seen at the same place at quite different times are stars. Sources that stay at the same place of the
   sensor are hot pixels; with a drifting or dithered mount these would otherwise look like moving objects.
3. The remaining ones are linked: a moving object lies on a line, at a place that fits its time, in many lights.
4. Every track is checked in the pixels: lights added up along the track have to show the object, in each part of the night.
"""
import math
from datetime import datetime, timezone

from . import measure

REVISION = 3
FAINTEST = 4.5            # sigma in the smoothed image, for single detections
MOST = 150000             # sources per light; lights of the Milky Way have many
REMAINING = 250           # sources per light that are followed, the brightest that are no stars
ATTEMPTS = 250_000        # pairs of sources that are tried as the beginning of a track
SAME_PLACE = 2            # pixels to each side
SAME_PIXEL = 1
BLOCKS, APART = 8, 3      # the session in parts; after this many a moving object has certainly left its place
FASTEST = 12.0            # pixels during one exposure; faster objects leave trails
SLOWEST = 8.0             # pixels during the whole session
MIN_LIGHTS = 6
TOLERANCE = 2.0           # pixels between a detection and its track
CERTAIN = 8.0             # sigma of the lights added up along a track
BRIEF = 0.3, 12.0         # a track through a smaller part of the lights needs this signal
SHORT = 20.0              # pixels; a shorter track has to be seen in at least half of its lights
STREAK = 0.35
PRESENT = 0.5, 12          # its place must lie in this part of the lights, so many pixels from the edge: only then a star would be known
CROWD = 40                # pixels around a source in which others are counted
PASSING = ((1, 5.0), (8, 9.0), (50, 18.0))  # stars at least so many times as bright as the object hide it within so many pixels
CUT = 40                  # half size of the pictures
ENOUGH = 100              # stars from which the distortion of the optics is fitted as well
AWAY = 7.0                # pixels; so far from the object its light no longer matters
STEADY = 0.3              # part of its usual brightness that an object keeps in the lights in which it was not detected
CONTROLS = 24             # stars that show how wide a dot is in these lights


def middle_time(observed, exposure):
    """Middle of the exposure as Unix time. Times without a zone are UTC."""
    text = str(observed or '').replace('Z', '+00:00')
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp()+(exposure or 0)/2


def _kernel():
    import numpy as np
    kernel = np.exp(-0.5*(np.arange(-3, 4)/1.4)**2)
    return (kernel/kernel.sum()).astype(np.float32)


def prepare(data, pattern=''):
    """The image without sky, in units of the noise of the smoothed image; plain, smoothed, and what Parts needs to repeat this."""
    import numpy as np
    greens = measure._greens(data[:data.shape[0]//2*2, :data.shape[1]//2*2], pattern) if measure.colored(pattern) else None
    plane, _ = measure.channel(data, pattern, greens)
    means, _, top, left = measure._tiles(plane, 32, 3)
    if not np.isfinite(means).any():
        raise ValueError('The image contains no usable pixels')
    grid = measure._smooth_grid(means)
    flat = plane-measure._expand(grid, 32, top, left, plane.shape)
    empty = ~np.isfinite(plane) | (plane == 0)
    holes = empty.any()
    if holes:
        flat[empty] = 0
    smooth = measure._convolve(flat.astype(np.float32), _kernel())
    noise = float(np.nanpercentile(measure._tiles(np.where(empty, np.nan, smooth) if holes else smooth, 32, 3)[1], 40))
    if not noise > 0:
        raise ValueError('The image contains no measurable noise')
    return flat/noise, smooth/noise, (greens, grid, top, left, noise)


class Parts:
    """The same two images as from prepare, when its sky and noise are known: only the parts that are asked for are calculated.

    It holds hundreds of megabytes and must be freed as soon as its light is done. So it keeps no reference to its Part objects:
    a circle would stay in memory until Python looks for such circles, which it does far too rarely here.
    """
    SIZE = 128

    def __init__(self, data, pattern, sky):
        import numpy as np
        self.shape = tuple(n//2*2 for n in data.shape) if measure.colored(pattern) else data.shape
        self.data, self.pattern, self.sky = data[:self.shape[0], :self.shape[1]], pattern, sky
        self.images = [np.empty(self.shape, np.float32) for _ in range(2)]
        self.known = np.zeros([n//self.SIZE+1 for n in self.shape], dtype=bool)

    @property
    def flat(self):
        return Part(self, 0)

    @property
    def smooth(self):
        return Part(self, 1)

    def need(self, y, x):
        import numpy as np
        wanted = np.zeros_like(self.known)
        wanted[y//self.SIZE, x//self.SIZE] = True
        for row, column in np.argwhere(wanted & ~self.known):
            self._calculate(int(row)*self.SIZE, int(column)*self.SIZE)
            self.known[row, column] = True

    def _calculate(self, y, x):
        import numpy as np
        greens, grid, top, left, noise = self.sky
        # The smoothing reaches three pixels beyond the part, the colors one more. An even number keeps the color pattern.
        above, before = min(y, 4), min(x, 4)
        rows, columns = slice(y-above, y+self.SIZE+4), slice(x-before, x+self.SIZE+4)
        plane, _ = measure.channel(self.data[rows, columns], self.pattern, greens)
        flat = plane-measure._expand(grid, 32, top, left, self.shape, rows, columns)
        flat[~np.isfinite(plane) | (plane == 0)] = 0
        smooth = measure._convolve(flat.astype(np.float32), _kernel())
        for image, values in zip(self.images, (flat, smooth)):
            image[y:y+self.SIZE, x:x+self.SIZE] = values[above:above+self.SIZE, before:before+self.SIZE]/noise


class Part:
    """One image of Parts; gives the values at rows and columns like an array."""
    def __init__(self, parts, number):
        self.parts, self.number, self.shape = parts, number, parts.shape

    def __getitem__(self, place):
        self.parts.need(*place)
        return self.parts.images[self.number][place]


def sources(flat, smooth, limit=FAINTEST):
    """Point sources as rows of x, y, signal; brightest first. Lone hot pixels are left out."""
    import numpy as np
    edge = 6
    y, x = np.nonzero(smooth[edge:-edge, edge:-edge] > limit)
    y, x = y+edge, x+edge
    center = smooth[y, x]
    keep = np.ones(len(y), dtype=bool)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy or dx:
                neighbor = smooth[y+dy, x+dx]
                keep &= center >= neighbor if (dy, dx) > (0, 0) else center > neighbor
    y, x, center = y[keep], x[keep], center[keep]
    around = np.stack([flat[y+dy, x+dx] for dy in (-1, 0, 1) for dx in (-1, 0, 1)])
    peak = around.max(axis=0)
    star = (around.sum(axis=0)-peak)/8 > measure.ALONE*peak
    order = np.flatnonzero(star)[np.argsort(-center[star])][:MOST]
    y, x, center = y[order], x[order], center[order]
    # A parabola through the smoothed peak gives fractions of a pixel.
    def part(low, high):
        bend = 2*center-low-high
        return np.where(bend > 0, np.clip((high-low)/np.where(bend > 0, 2*bend, 1), -0.5, 0.5), 0)
    return np.stack([x+part(smooth[y, x-1], smooth[y, x+1]), y+part(smooth[y-1, x], smooth[y+1, x]), center], axis=1)


class Place:
    """Where the pixels of one light lie in the reference light: shifted, turned and scaled, and bent a little by the optics."""
    def __init__(self, terms, bend=None, middle=(0, 0), size=1.0):
        import numpy as np
        self.terms, self.bend, self.middle, self.size = terms, bend, np.asarray(middle, float), size
        self.back = np.linalg.inv(terms[:2])

    @staticmethod
    def _powers(points, middle, size):
        import numpy as np
        # Outside of the stars used for the fit a cubic would run away.
        x, y = np.clip((points-middle)/size, -1.05, 1.05).T
        return np.stack([np.ones(len(x)), x, y, x*x, x*y, y*y, x**3, x*x*y, x*y*y, y**3], axis=1)

    def _bent(self, points):
        return self._powers(points, self.middle, self.size)@self.bend if self.bend is not None else 0

    def forward(self, points):
        import numpy as np
        flat = np.atleast_2d(points)@self.terms[:2]+self.terms[2]
        return flat+self._bent(flat)

    def inverse(self, points):
        import numpy as np
        points = np.atleast_2d(points)
        flat = points
        for _ in range(4 if self.bend is not None else 0):
            flat = points-self._bent(flat)
        return (flat-self.terms[2])@self.back


def defects(found, times):
    """For every light, which of its sources lie at a place of the sensor that shows one all through the night.

    Some cameras have thousands of warm pixels. In an alignment by the brightest sources they would win against the stars.
    """
    import numpy as np
    width, height = (int(max((f[:, k].max() for f in found.values() if len(f)), default=0))+4 for k in (0, 1))
    first, span = min(times[i] for i in found), max(max(times[i] for i in found)-min(times[i] for i in found), 1e-6)
    seen, parts, cells = np.zeros(width*height, np.uint16), np.zeros(width*height, np.uint8), {}
    blocks = {i: min(int((times[i]-first)/span*BLOCKS), BLOCKS-1) for i in found}
    for i, f in found.items():
        cells[i] = (np.round(f[:, 1]).astype(np.int64)+1)*width+np.round(f[:, 0]).astype(np.int64)+1
        around = np.unique(np.concatenate([cells[i]+dy*width+dx for dy in (-1, 0, 1) for dx in (-1, 0, 1)]))
        seen[around] += 1
        parts[around] |= 1 << blocks[i]
    # Stars can keep their pixels for a while too, but not in most parts of the night.
    several = np.array([bin(n).count('1') for n in range(256)])[parts]
    return {i: (seen[c] > max(4, len(found)/5)) & (several[c] > len(set(blocks.values()))/2) for i, c in cells.items()}


def align(found, times, reference):
    """Places of all lights, None for those whose stars do not match the reference, and which sources are defects."""
    import numpy as np
    fixed = defects(found, times)
    clean = {i: f[~fixed[i]] for i, f in found.items()}
    places = {i: place(f, clean[reference]) for i, f in clean.items()}
    # With perfect guiding the stars stay on their pixels as well. Then nothing but noise is left without them.
    if sum(p is not None for p in places.values()) < max(3, 0.3*len(found)):
        places = {i: place(f, found[reference]) for i, f in found.items()}
        fixed = {i: np.zeros(len(f), dtype=bool) for i, f in found.items()}
    return places, fixed


def place(found, reference):
    """The Place of one light in the reference light, or None."""
    import numpy as np
    # Saturated stars have no good center; the ones after them do.
    ours, theirs = found[:300], reference[:300]
    paired = measure.match(ours, theirs)
    if paired is None:
        return None
    pairs = np.array(paired[0])
    source, target = ours[pairs[:, 0], :2], theirs[pairs[:, 1], :2]
    terms = np.linalg.lstsq(np.c_[source, np.ones(len(source))], target, rcond=None)[0]

    def affine(many, others, reach):
        # More stars all over the image than the matching uses.
        index, distance = _nearest(Place(terms).forward(found[:many, :2]), reference[:others, :2], reach)
        good = distance < reach
        return good, np.linalg.lstsq(np.c_[found[:many, :2][good], np.ones(good.sum())], reference[index[good], :2], rcond=None)[0] if good.sum() >= measure.MIN_STARS else None
    for reach in (3.0, 1.5, 1.5):
        good, better = affine(2000, 3000, reach)
        if better is None:
            return None
        terms = better
    # A wide field shifted by hundreds of pixels is distorted differently: its corners are off by several pixels.
    best = Place(terms)
    if good.sum() < ENOUGH:
        return best
    flat = best.forward(found[:2000, :2])
    middle = (flat.min(axis=0)+flat.max(axis=0))/2
    size = float((flat.max(axis=0)-flat.min(axis=0)).max()/2)
    bent = best
    for many, others, reach in ((500, 750, 8.0), (1000, 1500, 4.0), (2000, 3000, 2.0), (2000, 3000, 1.5)):
        index, distance = _nearest(bent.forward(found[:many, :2]), reference[:others, :2], reach)
        close = distance < reach
        if close.sum() < ENOUGH:
            return best
        bend = np.linalg.lstsq(Place._powers(flat[:many][close], middle, size), reference[index[close], :2]-flat[:many][close], rcond=None)[0]
        bent = Place(terms, bend, middle, size)
    return bent if close.sum() > good.sum() else best


def _cells(points, size):
    import numpy as np
    cell = np.floor(points/size).astype(np.int64)
    return cell[:, 0]*2_000_003+cell[:, 1]


def _pairs(a, b, reach):
    """All pairs of points closer than reach, as two index arrays."""
    import numpy as np
    keys = _cells(b, reach)
    order = np.argsort(keys, kind='stable')
    ordered = keys[order]
    base = np.floor(a/reach).astype(np.int64)
    first, second = [], []
    for dx in (-1, 0, 1):
        for dy in (-1, 0, 1):
            wanted = (base[:, 0]+dx)*2_000_003+base[:, 1]+dy
            low, high = np.searchsorted(ordered, wanted, 'left'), np.searchsorted(ordered, wanted, 'right')
            count = high-low
            i = np.repeat(np.arange(len(a)), count)
            j = order[np.repeat(low-np.r_[0, np.cumsum(count)[:-1]], count)+np.arange(count.sum())] if len(i) else np.empty(0, np.int64)
            near = ((a[i]-b[j])**2).sum(axis=1) < reach*reach
            first.append(i[near])
            second.append(j[near])
    return np.concatenate(first), np.concatenate(second)


def _nearest(a, b, reach):
    import numpy as np
    index, distance = np.zeros(len(a), np.int64), np.full(len(a), np.inf)
    i, j = _pairs(a, b, reach)
    d = np.hypot(*(a[i]-b[j]).T)
    order = np.argsort(-d)  # the closest is written last
    index[i[order]], distance[i[order]] = j[order], d[order]
    return index, distance


def _nearest_other(points, others):
    """Distance to the closest other point, up to 20 pixels. The points are among the others."""
    import numpy as np
    i, j = _pairs(points, others, 20.0)
    d = np.hypot(*(points[i]-others[j]).T)
    result = np.full(len(points), 20.0)
    np.minimum.at(result, i[d > 0.01], d[d > 0.01])
    return result


def _returning(points, block, reach):
    """How many sources from quite different times lie at the place of each source."""
    import numpy as np
    cell = np.floor(points).astype(np.int64)
    cell -= cell.min(axis=0)-reach
    width, height = (int(v)+reach+1 for v in cell.max(axis=0))
    place = cell[:, 1]*width+cell[:, 0]
    maps = []
    for b in range(BLOCKS):
        around = [place[block == b]+dy*width+dx for dy in range(-reach, reach+1) for dx in range(-reach, reach+1)]
        maps.append(np.minimum(np.bincount(np.concatenate(around), minlength=width*height), 9).astype(np.uint8))
    count = np.zeros(len(points), np.int64)
    for b in range(BLOCKS):
        mine = np.flatnonzero(block == b)
        for other in range(BLOCKS):
            if abs(b-other) >= APART:
                count[mine] += maps[other][place[mine]]
    return count


def leftovers(sky, sensor, light, minutes, strength, fixed):
    """Which sources are neither stars nor sensor defects, and which are stars."""
    import numpy as np
    block = np.minimum((minutes-minutes.min())/max(minutes.max()-minutes.min(), 1e-6)*BLOCKS, BLOCKS-1).astype(np.int64)[light]
    stars = _returning(sky, block, SAME_PLACE) >= 2
    # Without any drift stars stay on the same pixel too, which changes nothing: they are gone already.
    result = ~stars & ~fixed & (_returning(sensor, block, SAME_PIXEL) < 3)
    # In the Milky Way countless stars near the limit show in one light or another. The brighter leftovers are worth more.
    for n in range(len(minutes)):
        mine = np.flatnonzero(result & (light == n))
        if len(mine) > REMAINING:
            result[mine[np.argsort(-strength[mine])[REMAINING:]]] = False
    return result, stars


def _crowd(points):
    """How many leftover sources lie around each of them."""
    import numpy as np
    return np.bincount(_pairs(points, points, CROWD)[0], minlength=len(points))-1


def _curve(minutes, points, bent):
    import numpy as np
    middle = minutes.mean()
    terms = np.stack([np.ones(len(minutes)), minutes-middle]+([(minutes-middle)**2] if bent else []), axis=1)
    return middle, np.linalg.lstsq(terms, points, rcond=None)[0]


def at(track, minutes):
    """Positions on a track in the reference light."""
    import numpy as np
    middle, terms = track
    t = np.asarray(minutes, float)-middle
    return sum(np.multiply.outer(t**n, terms[n]) for n in range(len(terms)))


def _beginnings(points, light, times, minutes, window, fastest, slowest):
    """Pairs of sources, less than window minutes apart, that one moving object could have left."""
    import numpy as np
    starts, partners = [np.empty(0, np.int64)], [np.empty(0, np.int64)]
    for n in range(len(minutes)):
        here = np.flatnonzero(light == n)
        low, high = np.searchsorted(times, minutes[n], 'right'), np.searchsorted(times, minutes[n]+window, 'right')
        if not len(here) or low == high:
            continue
        gap = times[low:high]-minutes[n]
        distance = np.hypot(points[here, None, 0]-points[None, low:high, 0], points[here, None, 1]-points[None, low:high, 1])
        a, b = np.nonzero((distance <= fastest*gap+1) & (distance >= 0.5*slowest*gap))
        starts.append(here[a])
        partners.append(low+b)
    return np.concatenate(starts), np.concatenate(partners)


def link(points, light, minutes, exposure, area):
    """Tracks through the leftover sources: [(track, indices of its sources)], the best first."""
    import numpy as np
    count = len(minutes)
    span = minutes.max()-minutes.min()
    if count < MIN_LIGHTS or len(points) < MIN_LIGHTS or span <= 0:
        return []
    fastest, slowest = FASTEST/max(exposure/60, 0.5), SLOWEST/span
    times = minutes[light]
    order = np.argsort(times, kind='stable')
    points, light, times, back = points[order], light[order], times[order], order
    # Two sources within a short time suggest a motion …
    window = max(12.0, 6*span/count)
    while True:
        starts, partners = _beginnings(points, light, times, minutes, window, fastest, slowest)
        if len(starts) <= ATTEMPTS or window <= 2*span/count:
            break
        window *= 0.7
    if not len(starts):
        return []
    speed = (points[partners]-points[starts])/(times[partners]-times[starts])[:, None]
    # … which more sources have to confirm soon.
    promising = []
    for n in range(0, len(starts), 400):  # in order of time, so each part needs only a slice of the sources
        s, v = starts[n:n+400], speed[n:n+400]
        low, high = np.searchsorted(times, times[s].min()-2.5*window), np.searchsorted(times, times[s].max()+2.5*window, 'right')
        dt = (times[None, low:high]-times[s][:, None]).astype(np.float32)
        reach = TOLERANCE*(1+np.minimum(np.abs(dt)/np.maximum(times[partners[n:n+400]]-times[s], 1)[:, None], 1.5)*0.5)
        near = np.abs(points[None, low:high, 0]-points[s, None, 0]-v[:, None, 0]*dt) < reach
        near &= np.abs(points[None, low:high, 1]-points[s, None, 1]-v[:, None, 1]*dt) < reach
        near &= np.abs(dt) <= 2.5*window
        total = near.sum(axis=1)
        promising += [(int(total[k]), low+np.flatnonzero(near[k])) for k in np.flatnonzero(total >= 4)]
    promising.sort(key=lambda p: -p[0])
    crowd = _crowd(points)/count
    used, tracks, tried = np.zeros(len(points), dtype=bool), [], set()
    for _, members in promising[:20000]:
        if used[members].mean() > 0.3:
            continue
        key = tuple(members[:6])
        if key in tried:
            continue
        tried.add(key)
        reach = 3*window
        for _ in range(12):
            t = times[members]
            bent = len(members) >= 8 and t.max()-t.min() > 90  # the turning Earth bends the path of near objects
            track = _curve(t, points[members], bent)
            off = np.abs(at(track, times)-points).max(axis=1)
            close = (off < TOLERANCE) & (times >= t.min()-reach) & (times <= t.max()+reach) & ~used
            best = {}
            for k in np.flatnonzero(close):  # one source per light
                if light[k] not in best or off[k] < off[best[light[k]]]:
                    best[light[k]] = k
            chosen = np.array(sorted(best.values()), dtype=np.int64)
            if len(chosen) < 4:
                members = chosen
                break
            if np.array_equal(chosen, members):
                break
            members = chosen
        if len(members) < MIN_LIGHTS:
            continue
        t = times[members]
        lights = int(((minutes >= t.min()) & (minutes <= t.max())).sum())
        moved = float(np.hypot(*(at(track, t.max())-at(track, t.min()))))
        # Around galaxies and bright stars many sources are left over, and some of them always lie on a line.
        own = len(members)*min(1, 2*CROWD/max(moved, 1))
        density = max(float(np.median(crowd[members]))-own/count, 0)/(math.pi*CROWD**2)+0.2*len(points)/count/area
        expected = density*(2*TOLERANCE)**2*lights
        # Chance of as many sources on one line, times the number of lines that were tried.
        chance = sum(math.exp(k*math.log(max(expected, 1e-12))-expected-math.lgamma(k+1)) for k in range(len(members)-2, len(members)+30))*len(starts)
        if chance > 1e-2 or moved < SLOWEST or len(members) < 0.2*lights:
            continue
        used[members] = True
        tracks.append((track, back[members]))
    return sorted(tracks, key=lambda t: -len(t[1]))


def join(tracks, points, minutes_of):
    """Joins tracks that are parts of one path: gaps of clouds or a passed star can divide it."""
    import numpy as np
    result = []
    for track, members in tracks:
        for n, (_, others) in enumerate(result):
            both = np.union1d(members, others)
            t = minutes_of[both]
            line = _curve(t, points[both], t.max()-t.min() > 90)
            off = np.abs(at(line, t)-points[both]).max(axis=1)
            if off.max() < 1.5*TOLERANCE and np.percentile(off, 80) < TOLERANCE:
                result[n] = line, both
                break
        else:
            result.append((track, members))
    return result


def cutout(flat, place, position, half=(CUT, CUT), step=1):
    """The surroundings of a place in the reference light, taken from another light; empty where it has no pixels."""
    import numpy as np
    xx, yy = np.meshgrid(position[0]+step*np.arange(-half[0], half[0]+1), position[1]+step*np.arange(-half[1], half[1]+1))
    return sample(flat, place, np.stack([xx.ravel(), yy.ravel()], axis=1)).reshape(xx.shape)


def sample(flat, place, points):
    """Values of another light at places of the reference light; empty outside of it."""
    import numpy as np
    x, y = place.inverse(points).T
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x-x0, y-y0
    inside = (x0 >= 0) & (y0 >= 0) & (x0 < flat.shape[1]-1) & (y0 < flat.shape[0]-1)
    x0, y0 = np.where(inside, x0, 0), np.where(inside, y0, 0)
    value = (flat[y0, x0]*(1-fx)+flat[y0, x0+1]*fx)*(1-fy)+(flat[y0+1, x0]*(1-fx)+flat[y0+1, x0+1]*fx)*fy
    return np.where(inside, value, np.nan).astype(np.float32)


def signal(picture):
    """How far the middle of a picture stands out, in sigma of its surroundings, and the smoothed picture."""
    import numpy as np
    filled = np.nan_to_num(picture)
    kernel = np.exp(-0.5*(np.arange(-3, 4)/1.4)**2)
    smooth = measure._convolve(filled, (kernel/kernel.sum()).astype(np.float32))
    half = len(picture)//2
    yy, xx = np.mgrid[-half:half+1, -half:half+1]
    ring = smooth[(np.hypot(xx, yy) > 9) & (np.hypot(xx, yy) < half-3)]
    level = np.median(ring)
    noise = 1.4826*np.median(np.abs(ring-level))
    if not noise > 0:
        return 0.0, smooth
    return float((smooth[half-2:half+3, half-2:half+3].max()-level)/noise), smooth


def streak(picture, direction, blur):
    """How much longer than wide the light in the middle is: near 0 for a dot, near 1 for a line along the direction.

    Something that stands still becomes a line when the lights are added up along a track. That happens to stars at the
    edge of the image, which a drifting mount shows in a part of the night only. blur is the motion during one exposure.
    """
    import numpy as np
    _, smooth = signal(picture)
    half = len(picture)//2
    yy, xx = np.mgrid[-half:half+1, -half:half+1]
    level = np.median(smooth[(np.hypot(xx, yy) > 9) & (np.hypot(xx, yy) < half-3)])
    dx, dy = np.asarray(direction)/max(np.hypot(*direction), 1e-9)
    reach = 4+blur/2

    def beside(x, y):
        return np.mean([smooth[half+round(s*y*reach), half+round(s*x*reach)]-level for s in (-1, 1)])
    middle = smooth[half-1:half+2, half-1:half+2].max()-level
    return float((beside(dx, dy)-beside(-dy, dx))/middle) if middle > 0 else 1.0


def added(pictures):
    """The mean of pictures without the extreme values, because stars pass through. Places outside of a light are sorted to the end."""
    import numpy as np
    ordered, count = np.sort(pictures, axis=0), np.isfinite(pictures).sum(axis=0)
    rank = np.arange(len(pictures))[:, None, None]
    kept = (rank >= np.floor(0.1*count)) & (rank < np.maximum(np.ceil(0.85*count), 1)) & (rank < count)
    return (np.where(kept, ordered, 0).sum(axis=0)/np.maximum(kept.sum(axis=0), 1)).astype(np.float32)


def confirm(pictures):
    """Judges the pictures along a track, in order of time: the added picture, its signal and that of three parts of the night."""
    import numpy as np
    stack = np.stack(pictures)
    whole = added(stack)
    parts = [signal(added(p))[0] for p in np.array_split(stack, 3) if len(p)]
    return whole, signal(whole)[0], parts


def beside(picture, direction, reach):
    """Light left and right of the middle in one direction, as a part of that in the middle."""
    import numpy as np
    _, smooth = signal(picture)
    half = len(picture)//2
    yy, xx = np.mgrid[-half:half+1, -half:half+1]
    level = np.median(smooth[(np.hypot(xx, yy) > 9) & (np.hypot(xx, yy) < half-3)])
    middle = smooth[half-1:half+2, half-1:half+2].max()-level
    dx, dy = np.asarray(direction)/max(np.hypot(*direction), 1e-9)
    return float(np.mean([smooth[half+round(s*dy*reach), half+round(s*dx*reach)]-level for s in (-1, 1)])/middle) if middle > 0 else 1.0


def compact(picture, direction, blur, width):
    """Whether the middle of a picture is a dot and no line or patch. width: what stars show beside their middle in these lights."""
    dx, dy = direction
    limit = max(width, 0.1)+0.25
    # Along its way an object may be drawn out by its motion during the exposure, across it never.
    across = [(-dy, dx), (dx-dy, dx+dy), (dx+dy, dy-dx)] if blur < 2 else [(-dy, dx)]
    return all(beside(picture, d, 4) < limit for d in across) and beside(picture, direction, 4+blur/2) < limit+(0.1 if blur >= 2 else 0)


def clearness(controls):
    """How well each light shows the comparison stars, as a part of a good light: clouds, dawn and a low altitude hide faint objects."""
    import numpy as np
    heights = np.array([[signal(np.nan_to_num(c))[1][CUT-1:CUT+2, CUT-1:CUT+2].max() if np.isfinite(c).all() else np.nan for c in light] for light in controls])
    if not heights.size:
        return np.ones(len(controls))
    known = np.isfinite(heights).sum(axis=0) >= 0.5*len(heights)
    if known.sum() < 3:
        return np.ones(len(controls))
    heights = heights[:, known]/np.nanpercentile(heights[:, known], 75, axis=0)
    good = np.isfinite(heights).sum(axis=1) >= 3
    result = np.ones(len(controls))
    result[good] = np.clip(np.nanmedian(heights[good], axis=1), 0, 1.5)
    return result


def appears(values, path, detected, clear):
    """Checks a track in single lights, each compared with the same place while the object is elsewhere.

    values: brightness in light n (row) at the place of the object in light k (column), in sigma. Stars, nebulae and galaxies are the
    same in both and cancel. clear: how sensitive each light is. Returns the brightness in the lights with a detection, that in the
    others, both for a good light, the error of the latter, and the number of the others.
    """
    import numpy as np
    differences = np.full(len(values), np.nan)
    for n in range(len(values)):
        elsewhere = (np.hypot(*(path-path[n]).T) > AWAY) & np.isfinite(values[:, n])
        if elsewhere.sum() >= 3 and np.isfinite(values[n, n]):
            differences[n] = values[n, n]-np.median(values[elsewhere, n])
    known = np.isfinite(differences) & (clear > 0.1)
    seen, others = known & detected, known & ~detected
    if not seen.any():
        return 0.0, 0.0, 0.0, 0
    usual = float(np.median(differences[seen]/clear[seen]))
    weight = float((clear[others]**2).sum())
    if not weight:
        return usual, 0.0, 0.0, 0
    # One satellite must not speak for the others.
    rest = np.clip(differences[others], -5, 2*max(usual, 1))
    return usual, float((rest*clear[others]).sum()/weight), 1/math.sqrt(weight), int(others.sum())


def drift(spot, first, last, used, places, found, bright, minutes):
    """How far the stars around a place seem to move between the beginning and the end of a track, in pixels.

    They stand still, unless the lights are not aligned well there. Then a track is likely to be one of them.
    """
    import numpy as np
    around = bright[np.abs(bright-spot).max(axis=1) < 500]
    if len(around) < 5:
        return 0.0
    ends = [[], []]
    third = (last-first)/3
    for n, l in enumerate(used):
        end = 0 if first <= minutes[n] <= first+third else 1 if last-third <= minutes[n] <= last else None
        if end is None:
            continue
        ours = places[l['id']].forward(found[l['id']][:3000, :2])
        index, distance = _nearest(around, ours, 12.0)
        near = distance < 12
        if near.sum() >= 5:
            ends[end].append(np.median(ours[index[near]]-around[near], axis=0))
    return float(np.hypot(*(np.median(ends[1], axis=0)-np.median(ends[0], axis=0)))) if ends[0] and ends[1] else 0.0


def judge(views, looks, used, places, found, minutes, light, signals, stars, brightness, bright, why=None):
    """Which of the tracks are moving objects, by what the lights show along them. why collects the reasons against the others."""
    import numpy as np
    objects, start = [], used[0]['time']
    why = [] if why is None else why
    usual = float(np.median([l['exposure'] or 60 for l in used]))
    dots = [added(np.stack(c)) for c in zip(*(looks[l['id']][1] for l in used if l['id'] in looks))]
    width = float(np.median([beside(d, w, 4) for d in dots for w in ((1, 0), (0, 1))])) if dots else 0.3
    rows = np.array([n for n, l in enumerate(used) if l['id'] in looks])
    clear = clearness([looks[used[n]['id']][1] for n in rows])
    for k, v in enumerate(views):
        first, last, members = v['first'], v['last'], v['members']
        way = at(v['track'], last)-at(v['track'], first)
        moved = float(np.hypot(*way))
        seen = [(int(n), *looks[used[n]['id']][0][k][:2]) for n in rows if looks[used[n]['id']][0][k][0] is not None]
        seen = [s for s in seen if np.isfinite(s[1][CUT-3:CUT+4, CUT-3:CUT+4]).all()]
        # Where the track passes a star, the light of the star proves nothing.
        free = np.ones(len(seen), dtype=bool)
        if seen:
            places_then = at(v['track'], minutes[[s[0] for s in seen]])
            own = float(np.median(signals[members]))
            close = (np.abs(stars-v['middle']) < (v['path'].max(axis=0)-v['path'].min(axis=0))/2+PASSING[-1][1]).all(axis=1) & (brightness > own)
            near, shine = stars[close], brightness[close]
            for times, radius in PASSING:
                shining = near[shine > times*own]
                if len(shining):
                    free[_pairs(places_then, shining, radius)[0]] = False
        clean = [s[1] for s, f in zip(seen, free) if f]
        if len(clean) < MIN_LIGHTS or sum(bool(np.isin(s[0], light[members])) for s, f in zip(seen, free) if f) < MIN_LIGHTS-1:
            why.append((k, 'too few clean lights'))
            continue
        picture, strength, parts = confirm(clean)
        if strength < CERTAIN or min(parts) < 0.25*strength/math.sqrt(3) or min(parts) < 2.5:
            why.append((k, f'weak {strength:.1f} {min(parts):.1f}'))
            continue
        blur = moved/max(float(last-first), 1e-6)*usual/60
        if streak(picture, way, blur) > STREAK or not compact(picture, way, blur, width):
            why.append((k, 'no dot'))
            continue
        if strength < BRIEF[1] and len(seen) < BRIEF[0]*len(used) or moved < SHORT and len(np.unique(light[members])) < 0.5*len(seen):
            why.append((k, 'brief'))
            continue
        # A defect of the sensor moves past the stars because the mount drifts, but stays on its pixels.
        chosen = sorted(int(n) for n in light[members])
        pixels = np.concatenate([places[used[n]['id']].inverse(at(v['track'], [minutes[n]])) for n in chosen])
        if np.percentile(np.hypot(*(pixels-np.median(pixels, axis=0)).T), 90) < 3:
            why.append((k, 'sensor'))
            continue
        # Outside of the reference light the alignment is not certain to the last pixels.
        if not v['inside'] and moved < SHORT:
            why.append((k, 'outside'))
            continue
        shift = drift(v['middle'], first, last, used, places, found, bright, minutes)
        if shift > max(1.5, 0.3*moved):
            why.append((k, f'stars move too {shift:.1f} of {moved:.1f}'))
            continue
        # The object is there in the other lights too, also before and after its detections; coincidences are not.
        # Farther out the path is not known well enough.
        margin = (last-first)/2
        within = (minutes[rows] >= first-margin) & (minutes[rows] <= last+margin)
        values = np.stack([looks[used[n]['id']][0][k][2] for n in rows[within]])[:, rows[within]]
        amount, rest, error, number = appears(values, at(v['track'], minutes[rows[within]]), np.isin(rows[within], chosen), clear[within])
        if amount < 2 or number >= 3 and rest < max(STEADY*amount, 2.5*error):
            why.append((k, f'not steady {amount:.1f} {rest:.1f} {error:.2f} {number}'))
            continue
        overview = np.nanmax(np.stack([np.nan_to_num(s[2]) for s in seen]), axis=0)
        corner = v['middle']-np.array(v['half'])*v['step']
        a, b = at(v['track'], first), at(v['track'], last)
        objects.append({
            'signal': round(strength, 1), 'parts': [round(p, 1) for p in parts], 'detections': len(chosen), 'covered': len(seen),
            'start': start+float(first)*60, 'end': start+float(last)*60, 'from': a.tolist(), 'to': b.tolist(),
            'speed': moved/max(float(last-first), 1e-6), 'path': v['path'].tolist(),
            'lights': [{'id': used[n]['id'], 'time': used[n]['time'], 'x': round(float(x), 1), 'y': round(float(y), 1)} for n, (x, y) in zip(chosen, pixels)],
            'picture': picture, 'overview': overview, 'overview_path': ((v['path']-corner)/v['step']).tolist()})
    return objects


def each(step, work, lights, workers, report, stopped, problems):
    """The results of the work for every light, by its id. Lights that fail are left out, and problems says why."""
    from concurrent.futures import ThreadPoolExecutor
    results = {}
    report(step, 0, len(lights))

    def one(light):
        if stopped():
            return None
        try:
            return work(light)
        except (OSError, ValueError) as error:
            problems[light['id']] = str(error) or type(error).__name__
            return None
    with ThreadPoolExecutor(workers) as pool:
        for done, (light, result) in enumerate(zip(lights, pool.map(one, lights)), 1):
            report(step, done, len(lights))
            if result is not None:
                results[light['id']] = result
    return results


def search(lights, read, workers=4, report=None, stopped=lambda: False):
    """Moving objects in lights [{'id', 'time', 'exposure'}] of one camera; `with read(light)` gives its pixels and Bayer pattern.

    Returns the reference light, the lights that could not be used, and the objects. Positions are pixels of the reference.
    """
    import numpy as np
    lights = sorted(lights, key=lambda l: l['time'])
    report = report or (lambda step, done, total: None)
    problems, shape, skies = {}, {}, {}

    def everywhere(step, work, chosen):
        return each(step, work, chosen, workers, report, stopped, problems)

    def detect(light):
        with read(light) as (data, pattern):
            flat, smooth, skies[light['id']] = prepare(data, pattern)
            del data
        shape[light['id']] = flat.shape
        return sources(flat, smooth)
    found = everywhere('Finding stars', detect, lights)
    result = {'reference': None, 'lights': 0, 'problems': problems, 'objects': []}
    if stopped() or not found:
        return result
    order = sorted(found, key=lambda i: -len(found[i]))
    reference = order[len(order)//4]  # a good light, but none with an odd excess of sources
    places = {}
    aligned, fixed = align(found, {l['id']: l['time'] for l in lights}, reference)
    for i, found_place in aligned.items():
        if found_place is None:
            problems[i] = 'The stars do not match those of the other lights'
        else:
            places[i] = found_place
    used = [l for l in lights if l['id'] in places]
    result.update(reference=reference, lights=len(used))
    if len(used) < MIN_LIGHTS:
        return result
    report('Following moving sources', 0, 0)
    start = used[0]['time']
    minutes = np.array([(l['time']-start)/60 for l in used])
    sensor = np.concatenate([found[l['id']][:, :2] for l in used])
    sky = np.concatenate([places[l['id']].forward(found[l['id']][:, :2]) for l in used])
    light = np.concatenate([np.full(len(found[l['id']]), n) for n, l in enumerate(used)])
    strength = np.concatenate([found[l['id']][:, 2] for l in used])
    rest, stars = leftovers(sky, sensor, light, minutes, strength, np.concatenate([fixed[l['id']] for l in used]))
    stars, brightness = sky[stars], strength[stars]
    sky, light, signals = sky[rest], light[rest], strength[rest]
    height, width = shape[reference]
    tracks = link(sky, light, minutes, float(np.median([l['exposure'] or 60 for l in used])), width*height)
    tracks = join(tracks, sky, minutes[light])
    if not tracks or stopped():
        return result

    def present(track, members):
        t = minutes[light[members]]
        spot, inside = at(track, (t.min()+t.max())/2), 0
        for l in used:
            x, y = places[l['id']].inverse(spot)[0]
            high, wide = shape[l['id']]
            inside += PRESENT[1] <= x < wide-PRESENT[1] and PRESENT[1] <= y < high-PRESENT[1]
        return inside >= PRESENT[0]*len(used)
    tracks = [t for t in tracks if present(*t)]
    if not tracks:
        return result

    # The second look at the pixels: along every track, and at the strip of sky it crosses.
    views = []
    for track, members in tracks:
        t = minutes[light[members]]
        path = at(track, np.linspace(t.min(), t.max(), 9))
        low, high = path.min(axis=0), path.max(axis=0)
        step = max(1, math.ceil((high-low).max()/360))
        views.append({'track': track, 'members': members, 'first': t.min(), 'last': t.max(), 'path': path,
                      'middle': (low+high)/2, 'inside': bool((low >= 0).all() and (high < [width, height]).all()), 'half': tuple(int(v) for v in np.ceil((high-low)/2/step)+30), 'step': step})

    # Clear stars of the reference light, away from others, for comparison; and all of its bright ones.
    bright = found[reference][~fixed[reference]][:3000, :2]
    middling = bright[len(bright)//10:len(bright)//2]
    alone = middling[_nearest_other(middling, found[reference][:, :2]) > 12] if len(middling) else middling
    inner = (alone > CUT).all(axis=1) & (alone < np.array([width, height])-CUT).all(axis=1)
    controls = alone[inner][:CONTROLS]

    def look(item):
        n = next(k for k, l in enumerate(used) if l['id'] == item['id'])
        with read(item) as (data, pattern):
            parts = Parts(data, pattern, skies[item['id']])
            del data
        flat, smooth = parts.flat, parts.smooth
        where, pictures = places[item['id']], []
        for v in views:
            inside = v['first'] <= minutes[n] <= v['last']
            pictures.append((cutout(flat, where, at(v['track'], minutes[n])) if inside else None,
                             cutout(smooth, where, v['middle'], v['half'], v['step']) if inside else None,
                             sample(smooth, where, at(v['track'], minutes))))
        return pictures, [cutout(flat, where, c) for c in controls]
    looks = everywhere('Checking the tracks', look, used)
    result['objects'] = judge(views, looks, used, places, found, minutes, light, signals, stars, brightness, bright)
    # Two tracks through the same object: the clearer one stays.
    result['objects'].sort(key=lambda o: -o['signal'])
    kept = []
    for o in result['objects']:
        def where(other, moment):
            part = (moment-other['start'])/max(other['end']-other['start'], 1e-6)
            return np.array(other['from'])+part*(np.array(other['to'])-other['from'])
        middle = (o['start']+o['end'])/2
        if not any(k['start'] <= middle <= k['end'] and all(np.hypot(*(where(k, t)-where(o, t))) < 8 for t in (o['start'], middle, o['end'])) for k in kept):
            kept.append(o)
    result['objects'] = kept
    return result
