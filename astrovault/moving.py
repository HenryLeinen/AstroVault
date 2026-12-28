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

REVISION = 2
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
STREAK = 0.35
PRESENT = 0.5, 12          # its place must lie in this part of the lights, so many pixels from the edge: only then a star would be known
CROWD = 40                # pixels around a source in which others are counted
PASSING = ((1, 5.0), (8, 9.0), (50, 18.0))  # stars at least so many times as bright as the object hide it within so many pixels
CUT = 40                  # half size of the pictures


def middle_time(observed, exposure):
    """Middle of the exposure as Unix time. Times without a zone are UTC."""
    text = str(observed or '').replace('Z', '+00:00')
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).timestamp()+(exposure or 0)/2


def prepare(data, pattern=''):
    """The image without sky, in units of the noise of the smoothed image."""
    import numpy as np
    plane, _ = measure.channel(data, pattern)
    means, _, top, left = measure._tiles(plane, 32, 3)
    if not np.isfinite(means).any():
        raise ValueError('The image contains no usable pixels')
    flat = plane-measure._expand(measure._smooth_grid(means), 32, top, left, plane.shape)
    empty = ~np.isfinite(plane) | (plane == 0)
    holes = empty.any()
    if holes:
        flat[empty] = 0
    kernel = np.exp(-0.5*(np.arange(-3, 4)/1.4)**2)
    smooth = measure._convolve(flat.astype(np.float32), (kernel/kernel.sum()).astype(np.float32))
    noise = float(np.nanpercentile(measure._tiles(np.where(empty, np.nan, smooth) if holes else smooth, 32, 3)[1], 40))
    if not noise > 0:
        raise ValueError('The image contains no measurable noise')
    return flat/noise, smooth/noise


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


def place(found, reference):
    """Six numbers that move the positions of one light onto the reference light, or None."""
    import numpy as np
    # Saturated stars have no good center; the ones after them do.
    ours, theirs = found[:300], reference[:300]
    paired = measure.match(ours, theirs)
    if paired is None:
        return None
    pairs = np.array(paired[0])
    source, target = ours[pairs[:, 0], :2], theirs[pairs[:, 1], :2]
    terms = np.linalg.lstsq(np.c_[source, np.ones(len(source))], target, rcond=None)[0]
    for reach in (3.0, 1.5, 1.5):
        # More stars all over the image than the matching uses.
        moved = found[:2000, :2]@terms[:2]+terms[2]
        index, distance = _nearest(moved, reference[:3000, :2], reach)
        good = distance < reach
        if good.sum() < measure.MIN_STARS:
            return None
        terms = np.linalg.lstsq(np.c_[found[:2000, :2][good], np.ones(good.sum())], reference[index[good], :2], rcond=None)[0]
    return terms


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


def leftovers(sky, sensor, light, minutes, strength):
    """Which sources are neither stars nor sensor defects, and which are stars."""
    import numpy as np
    block = np.minimum((minutes-minutes.min())/max(minutes.max()-minutes.min(), 1e-6)*BLOCKS, BLOCKS-1).astype(np.int64)[light]
    stars = _returning(sky, block, SAME_PLACE) >= 2
    # Without any drift stars stay on the same pixel too, which changes nothing: they are gone already.
    result = ~stars & (_returning(sensor, block, SAME_PIXEL) < 3)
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


def cutout(flat, terms, position, half=(CUT, CUT), step=1):
    """The surroundings of a place in the reference light, taken from another light; empty where it has no pixels."""
    import numpy as np
    inverse = np.linalg.inv(terms[:2])
    xx, yy = np.meshgrid(position[0]+step*np.arange(-half[0], half[0]+1), position[1]+step*np.arange(-half[1], half[1]+1))
    x, y = ((np.stack([xx.ravel(), yy.ravel()], axis=1)-terms[2])@inverse).T
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x-x0, y-y0
    inside = (x0 >= 0) & (y0 >= 0) & (x0 < flat.shape[1]-1) & (y0 < flat.shape[0]-1)
    x0, y0 = np.where(inside, x0, 0), np.where(inside, y0, 0)
    value = (flat[y0, x0]*(1-fx)+flat[y0, x0+1]*fx)*(1-fy)+(flat[y0+1, x0]*(1-fx)+flat[y0+1, x0+1]*fx)*fy
    return np.where(inside, value, np.nan).reshape(xx.shape).astype(np.float32)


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


def confirm(pictures):
    """Judges the pictures along a track, in order of time: the added picture, its signal and that of three parts of the night."""
    import numpy as np

    def added(part):
        # Stars pass through the picture, so the extreme values are left out. Places outside of a light are sorted to the end.
        ordered, count = np.sort(part, axis=0), np.isfinite(part).sum(axis=0)
        rank = np.arange(len(part))[:, None, None]
        kept = (rank >= np.floor(0.1*count)) & (rank < np.maximum(np.ceil(0.85*count), 1)) & (rank < count)
        return (np.where(kept, ordered, 0).sum(axis=0)/np.maximum(kept.sum(axis=0), 1)).astype(np.float32)
    stack = np.stack(pictures)
    whole = added(stack)
    parts = [signal(added(p))[0] for p in np.array_split(stack, 3) if len(p)]
    return whole, signal(whole)[0], parts


def search(lights, read, workers=4, report=None, stopped=lambda: False):
    """Moving objects in lights [{'id', 'time', 'exposure'}] of one camera; `with read(light)` gives its pixels and Bayer pattern.

    Returns the reference light, the lights that could not be used, and the objects. Positions are pixels of the reference.
    """
    import numpy as np
    from concurrent.futures import ThreadPoolExecutor
    lights = sorted(lights, key=lambda l: l['time'])
    report = report or (lambda step, done, total: None)
    problems, shape = {}, {}

    def everywhere(step, work, chosen):
        done, results = 0, {}
        report(step, 0, len(chosen))

        def one(light):
            if stopped():
                return None
            try:
                return work(light)
            except (OSError, ValueError) as error:
                problems[light['id']] = str(error) or type(error).__name__
                return None
        with ThreadPoolExecutor(workers) as pool:
            for light, result in zip(chosen, pool.map(one, chosen)):
                done += 1
                report(step, done, len(chosen))
                if result is not None:
                    results[light['id']] = result
        return results

    def detect(light):
        with read(light) as (data, pattern):
            flat, smooth = prepare(data, pattern)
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
    for i in found:
        terms = place(found[i], found[reference])
        if terms is None:
            problems[i] = 'The stars do not match those of the other lights'
        else:
            places[i] = terms
    used = [l for l in lights if l['id'] in places]
    result.update(reference=reference, lights=len(used))
    if len(used) < MIN_LIGHTS:
        return result
    report('Following moving sources', 0, 0)
    start = used[0]['time']
    minutes = np.array([(l['time']-start)/60 for l in used])
    sensor = np.concatenate([found[l['id']][:, :2] for l in used])
    sky = np.concatenate([found[l['id']][:, :2]@places[l['id']][:2]+places[l['id']][2] for l in used])
    light = np.concatenate([np.full(len(found[l['id']]), n) for n, l in enumerate(used)])
    strength = np.concatenate([found[l['id']][:, 2] for l in used])
    rest, stars = leftovers(sky, sensor, light, minutes, strength)
    stars, brightness = sky[stars], strength[stars]
    sky, light, signals = sky[rest], light[rest], strength[rest]
    height, width = shape[reference]
    tracks = link(sky, light, minutes, float(np.median([l['exposure'] or 60 for l in used])), width*height)
    if not tracks or stopped():
        return result

    def present(track, members):
        t = minutes[light[members]]
        spot, inside = at(track, (t.min()+t.max())/2), 0
        for l in used:
            x, y = (spot-places[l['id']][2])@np.linalg.inv(places[l['id']][:2])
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
                      'middle': (low+high)/2, 'half': tuple(int(v) for v in np.ceil((high-low)/2/step)+30), 'step': step})

    def look(item):
        n = next(k for k, l in enumerate(used) if l['id'] == item['id'])
        with read(item) as (data, pattern):
            flat, smooth = prepare(data, pattern)
            del data
        terms, pictures = places[item['id']], []
        for v in views:
            inside = v['first'] <= minutes[n] <= v['last']
            pictures.append((cutout(flat, terms, at(v['track'], minutes[n])) if inside else None,
                             cutout(smooth, terms, v['middle'], v['half'], v['step']) if inside else None))
        return pictures
    looks = everywhere('Checking the tracks', look, used)
    for k, v in enumerate(views):
        seen = [(n, *looks[l['id']][k]) for n, l in enumerate(used) if l['id'] in looks and looks[l['id']][k][0] is not None]
        seen = [s for s in seen if np.isfinite(s[1][CUT-3:CUT+4, CUT-3:CUT+4]).all()]
        # Where the track passes a star, the light of the star proves nothing.
        free = np.ones(len(seen), dtype=bool)
        if seen:
            places_then = at(v['track'], minutes[[s[0] for s in seen]])
            own = float(np.median(signals[v['members']]))
            close = (np.abs(stars-v['middle']) < (v['path'].max(axis=0)-v['path'].min(axis=0))/2+PASSING[-1][1]).all(axis=1) & (brightness > own)
            near, shine = stars[close], brightness[close]
            for times, radius in PASSING:
                shining = near[shine > times*own]
                if len(shining):
                    free[_pairs(places_then, shining, radius)[0]] = False
        clean = [s[1] for s, f in zip(seen, free) if f]
        if len(clean) < MIN_LIGHTS or sum(bool(np.isin(s[0], light[v['members']])) for s, f in zip(seen, free) if f) < MIN_LIGHTS-1:
            continue
        picture, strength, parts = confirm(clean)
        if strength < CERTAIN or min(parts) < 0.25*strength/math.sqrt(3) or min(parts) < 2.5:
            continue
        way = at(v['track'], v['last'])-at(v['track'], v['first'])
        blur = float(np.hypot(*way))/max(float(v['last']-v['first']), 1e-6)*float(np.median([l['exposure'] or 60 for l in used]))/60
        if streak(picture, way, blur) > STREAK or strength < BRIEF[1] and len(seen) < BRIEF[0]*len(used):
            continue
        overview = np.nanmax(np.stack([np.nan_to_num(s[2]) for s in seen]), axis=0)
        chosen = sorted(int(n) for n in light[v['members']])
        corner = v['middle']-np.array(v['half'])*v['step']
        a, b = at(v['track'], v['first']), at(v['track'], v['last'])
        result['objects'].append({
            'signal': round(strength, 1), 'parts': [round(p, 1) for p in parts], 'detections': len(chosen), 'covered': len(seen),
            'start': start+float(v['first'])*60, 'end': start+float(v['last'])*60, 'from': a.tolist(), 'to': b.tolist(),
            'speed': float(np.hypot(*(b-a)))/max(float(v['last']-v['first']), 1e-6), 'path': v['path'].tolist(),
            'lights': [{'id': used[n]['id'], 'time': used[n]['time'], 'x': round(float(x), 1), 'y': round(float(y), 1)}
                       for n in chosen for x, y in [((at(v['track'], minutes[n])-places[used[n]['id']][2])@np.linalg.inv(places[used[n]['id']][:2])).tolist()]],
            'picture': picture, 'overview': overview, 'overview_path': ((v['path']-corner)/v['step']).tolist()})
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
