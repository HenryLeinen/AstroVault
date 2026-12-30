"""A small movie of one moving object: the lights aligned by their stars, with a circle around the object."""
import io
import math
from datetime import datetime, timezone

from . import measure, moving

FRAMES = 60               # at most so many pictures
CLEAR = 10.0              # sigma that the object should have in every picture; faint ones need several lights for that
BLUR = 5.0                # pixels that it may move within one picture
AROUND, LEAST = 70, 130   # pixels of the lights around its way, and half of the smallest view
SIDE, LARGE = 560, 3      # pixels of the longer side of the movie, and the strongest enlargement
OWN = 7                   # pixels around the object
GRAYS, SHADES = 40, 8
PAUSE, LAST = 110, 900    # milliseconds
CIRCLE = (255, 176, 46)


def together(signal, covered, moved):
    """How many neighboring lights are added up for one picture."""
    single = signal/math.sqrt(max(covered, 1))
    needed = math.ceil((CLEAR/max(single, 1e-6))**2)
    return max(1, min(needed, int(BLUR/max(moved/max(covered-1, 1), 1e-6))+1, max(covered//4, 1)))


def follow(lights, read, reference, positions, workers=4, report=None, stopped=lambda: False):
    """The surroundings of the way of an object in every light, as seen from the reference light, and where it is there.

    positions are its known places {light: (x, y)} in the pixels of these lights; in between they are interpolated.
    Returns [(time, picture, (x, y), weight)] in order of time, or None when it was stopped. The weight says how clearly a light shows the stars.
    """
    import numpy as np
    report, problems = report or (lambda step, done, total: None), {}
    lights = sorted(lights, key=lambda l: l['time'])
    if reference not in positions and reference not in {l['id'] for l in lights}:
        raise ValueError('The light that the others are aligned to is no longer available. Search the session again.')

    def detect(light):
        with read(light) as (data, pattern):
            flat, smooth, sky = moving.prepare(data, pattern)
        return moving.sources(flat, smooth), sky, flat.shape
    seen = moving.each('Aligning the lights', detect, lights, workers, report, stopped, problems)
    if stopped():
        return None
    if reference not in seen:
        raise ValueError(problems.get(reference, 'The light that the others are aligned to cannot be read'))
    places, _ = moving.align({i: s[0] for i, s in seen.items()}, {l['id']: l['time'] for l in lights}, reference)
    times = {l['id']: l['time'] for l in lights}
    known = [i for i in positions if places.get(i) is not None]
    if len(known) < 4:
        raise ValueError('Too few lights with this object could be aligned')
    start = min(times[i] for i in known)
    minutes = np.array([(times[i]-start)/60 for i in known])
    spots = np.concatenate([places[i].forward(positions[i]) for i in known])
    track = moving._curve(minutes, spots, len(known) >= 8 and np.ptp(minutes) > 90)
    good = np.hypot(*(moving.at(track, minutes)-spots).T) < 2*moving.TOLERANCE
    if good.sum() < 4:
        raise ValueError('The lights no longer fit the places of this object. Search the session again.')
    # Only the time in which the object was seen; the reference light may lie outside of it.
    used = [l for l in lights if places.get(l['id']) is not None and minutes.min()-0.01 <= (l['time']-start)/60 <= minutes.max()+0.01]
    path = moving.at(track, np.array([(l['time']-start)/60 for l in used]))
    low, high = path.min(axis=0), path.max(axis=0)
    middle, half = (low+high)/2, np.maximum(np.ceil((high-low)/2)+AROUND, LEAST).astype(int)

    stars = seen[reference][0][:1500]

    def weight(light):
        mine = seen[light['id']][0][:1500]
        index, distance = moving._nearest(places[light['id']].forward(mine[:, :2]), stars[:, :2], moving.TOLERANCE)
        same = distance < moving.TOLERANCE
        return float(np.clip(np.median(mine[same, 2]/stars[index[same], 2]), 0.05, 20)) if same.any() else 0.05

    def cut(light):
        with read(light) as (data, pattern):
            parts = moving.Parts(data, pattern, seen[light['id']][1])
        return moving.cutout(parts.flat, places[light['id']], middle, tuple(half))
    pictures = moving.each('Making the movie', cut, used, workers, report, stopped, problems)
    if stopped():
        return None
    return [(l['time'], pictures[l['id']], tuple((p-middle+half).tolist()), weight(l)) for l, p in zip(used, path)
            if l['id'] in pictures and np.isfinite(pictures[l['id']]).mean() > 0.3]


def clean(views):
    """The views without what is in single lights only: warm pixels, which wander past the stars as the mount drifts, and trails.

    The object wanders as well, so its own surroundings stay as they are.
    """
    import numpy as np
    import warnings
    some = [views[n] for n in np.unique(np.linspace(0, len(views)-1, 15).round().astype(int))]
    with warnings.catch_warnings():
        warnings.simplefilter('ignore', RuntimeWarning)  # places outside of all these lights
        usual = np.nan_to_num(np.nanmedian(np.stack([v[1]/v[3] for v in some]), axis=0))
    yy, xx = np.indices(usual.shape)
    result = []
    for when, picture, (x, y), weight in views:
        expected = usual*weight
        # The noise of single pixels is about 5. Stars differ a little with the seeing.
        odd = np.nan_to_num(picture) > expected+20+np.abs(expected)
        wide = np.pad(odd, 1)
        odd = np.any([wide[1+dy:1+dy+odd.shape[0], 1+dx:1+dx+odd.shape[1]] for dy in (-1, 0, 1) for dx in (-1, 0, 1)], axis=0)
        odd &= np.isfinite(picture) & (np.hypot(xx-x, yy-y) > OWN)
        result.append((when, np.where(odd, expected, picture).astype(np.float32), (x, y), weight))
    return result


def combine(views):
    """Neighboring lights added up and smoothed a little, in units of the noise. Lights that show the stars better count more."""
    import numpy as np
    values, weights = np.stack([v[1] for v in views]), np.array([v[3] for v in views], np.float32)[:, None, None]
    good = np.isfinite(values)
    total = np.sqrt((weights**2*good).sum(axis=0))
    summed = np.where(total > 0, (np.where(good, values, 0)*weights).sum(axis=0)/np.maximum(total, 1e-6), 0)
    return measure._convolve(summed.astype(np.float32), moving._kernel())


def render(views, number, title=''):
    """The movie as an animated GIF; number neighboring lights are added up for each picture. Returns it and the count of pictures."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont
    if len(views) < 4:
        raise ValueError('Too few lights show the surroundings of this object')
    views = clean(views)
    number = min(number, len(views))
    first = np.unique(np.linspace(0, len(views)-number, min(FRAMES, len(views)-number+1)).round().astype(int))
    added = [(np.mean([v[0] for v in views[n:n+number]]), combine(views[n:n+number]), np.average([v[2] for v in views[n:n+number]], axis=0, weights=[v[3] for v in views[n:n+number]]))
             for n in first]
    tall, wide = added[0][1].shape
    # One brightness scale for all pictures, so that nothing flickers, in which the object is easy to see.
    peaks = [p[max(int(y)-2, 0):int(y)+4, max(int(x)-2, 0):int(x)+4].max() for _, p, (x, y) in added]
    soft = float(np.clip(np.median(peaks)/3, 1.5, 20))
    scale = min(SIDE/max(tall, wide), LARGE)
    size = max(1, round(wide*scale)), max(1, round(tall*scale))
    colors = [v for n in range(GRAYS) for v in (round(n*255/(GRAYS-1)),)*3]+[round(v*(n+1)/SHADES) for n in range(SHADES) for v in CIRCLE]
    font = ImageFont.load_default(15)
    radius, fine, frames = 16, 4, []
    for when, values, (x, y) in added:
        levels = np.clip(np.arcsinh((values-0.5)/soft)/math.asinh(25), 0, 1)
        image = np.asarray(Image.fromarray((levels*255).astype(np.uint8)).resize(size, Image.Resampling.BICUBIC), dtype=np.float32)
        # Circle and letters with smooth edges, in shades of their own.
        ring = Image.new('L', (size[0]*fine, size[1]*fine))
        cx, cy = (x+0.5)*scale*fine, (y+0.5)*scale*fine
        ImageDraw.Draw(ring).ellipse((cx-radius*fine, cy-radius*fine, cx+radius*fine, cy+radius*fine), outline=255, width=7)
        marks = ring.resize(size, Image.Resampling.BOX)
        draw = ImageDraw.Draw(marks)
        clock = datetime.fromtimestamp(float(when), timezone.utc).strftime('%Y-%m-%d %H:%M UTC')
        draw.text((9, size[1]-26), clock, fill=255, font=font)
        draw.text((9, 7), title, fill=255, font=font)
        marks = np.asarray(marks, dtype=np.float32)/255
        frame = np.where(marks > 0.5/SHADES, GRAYS-1+np.ceil(marks*SHADES), image/255*(GRAYS-1)+0.5).astype(np.uint8)
        frame = Image.fromarray(frame)
        frame.putpalette(colors)
        frames.append(frame)
    data = io.BytesIO()
    frames[0].save(data, 'GIF', save_all=True, append_images=frames[1:], duration=[PAUSE]*(len(frames)-1)+[LAST], loop=0, optimize=False, disposal=1)
    return data.getvalue(), len(frames)
