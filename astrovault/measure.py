"""Image quality measured from the pixels: sky background, gradient, noise and stars.

Recorded metrics (N.I.N.A., SubframeSelector) stay untouched. These measurements use one method for raw
lights and stacks alike, so that they can be compared. Levels are given on a 16-bit scale (0–65535).

* Background and gradient come from clipped tile means; the gradient is the spread between darkest and brightest tiles.
* Noise is the pixel scatter around the local sky, in the green channel of color images.
* Star shape and flux come from an elliptical Gaussian fitted by adaptive moments; hot pixels are left out.
* Transparency compares the flux of the same stars between frames, so it needs star lists rather than averages.
"""
import json
import math
from pathlib import Path

REVISION = 1
SCALE = 65535.0
TILE = 64
RADIUS = 12               # half size of the star cutouts
DETECTION = 6.0           # sigma, after smoothing
ALONE = 0.12              # mean neighbor of a detection relative to its peak, below which it is a hot pixel
TILE_STEP = 3             # every third pixel is plenty for a tile's level; odd, to meet all Bayer colors
MAX_STARS = 800           # brightest stars whose shape is measured
WIDE = 8.0                # stars wider than this are measured at half size, so that they fit the cutouts
KEPT_STARS = 300          # stars stored for matching between frames
CLEAR = 15                # signal of the stars that are good enough for widths
MIN_STARS = 8             # fewer stars give no reliable FWHM or eccentricity
METRICS = ('background', 'gradient', 'noise', 'stars', 'fwhm', 'eccentricity', 'flux')


def load(path, index=0):
    """One channel (green in a color image) on a 0–65535 scale, and the header's Bayer pattern."""
    import numpy as np
    path = Path(path)
    if path.suffix.lower() == '.xisf':
        from xisf import XISF
        image = XISF(str(path))
        info = image.get_images_metadata()
        if index >= len(info):
            raise ValueError('This image no longer exists in the XISF file. Rescan the archive.')
        data = image.read_image(index)
        header = {k: v[0].get('value') for k, v in info[index].get('FITSKeywords', {}).items() if v}
    elif path.suffix.lower() in {'.fits', '.fit', '.fts'}:
        from astropy.io import fits
        with fits.open(path, memmap=False) as hdus:
            hdu = next((h for h in hdus if h.header.get('NAXIS', 0) in {2, 3} and h.data is not None), None)
            if hdu is None:
                raise ValueError('No image found in this FITS file')
            data, header = hdu.data, dict(hdu.header)
        if data.ndim == 3:
            data = np.moveaxis(data, 0, -1)
    else:
        raise ValueError('Only XISF and FITS images can be measured')
    if np.iscomplexobj(data) or data.ndim not in {2, 3}:
        raise ValueError('Only gray and RGB images can be measured')
    if data.ndim == 3 and data.shape[2] not in {1, 3, 4}:
        raise ValueError('Only gray and RGB images can be measured')
    if data.ndim == 3:
        data = data[:, :, 1 if data.shape[2] >= 3 else 0]  # green stands for a color image
    if np.issubdtype(data.dtype, np.integer):
        factor = SCALE/np.iinfo(data.dtype).max if data.dtype.kind == 'u' else 1.0
    else:
        # PixInsight writes 0–1; other programs write camera units.
        top = float(np.nanmax(data))
        factor = SCALE if top <= 1.5 else 1.0
    data = np.asarray(data, dtype=np.float32)
    if factor != 1.0:
        data = data*np.float32(factor)
    pattern = str(header.get('BAYERPAT') or header.get('BAYER_PATTERN') or '').strip().strip("'").upper()
    return data, pattern


def _greens(plane, pattern):
    """The offsets of both green pixels in the 2×2 pattern. The data decides if the header is off by one line."""
    import numpy as np
    options = {True: ((0, 1), (1, 0)), False: ((0, 0), (1, 1))}
    preferred = pattern[:1] in {'R', 'B'}

    def difference(pair):
        a, b = (float(np.median(plane[y::2, x::2])) for y, x in pair)
        return abs(a-b)/max(abs(a+b)/2, 1e-6)
    stated, other = difference(options[preferred]), difference(options[not preferred])
    return options[not preferred] if stated > 0.05 and other < stated/4 else options[preferred]


def colored(pattern):
    return len(pattern) == 4 and set(pattern) == set('RGB')


def channel(data, pattern='', greens=None):
    """One plane for the stars, and the pixels to measure the noise in (interpolated pixels would look too smooth)."""
    import numpy as np
    if not colored(pattern):
        return data, data
    height, width = data.shape[0]//2*2, data.shape[1]//2*2
    data = data[:height, :width]
    greens = greens or _greens(data, pattern)
    plane = data.copy()
    padded = np.pad(data, 1, mode='reflect')
    average = (padded[:-2, 1:-1]+padded[2:, 1:-1]+padded[1:-1, :-2]+padded[1:-1, 2:])/4
    mask = np.ones((2, 2), dtype=bool)
    for y, x in greens:
        mask[y, x] = False
    for y in (0, 1):
        for x in (0, 1):
            if mask[y, x]:
                plane[y::2, x::2] = average[y::2, x::2]
    y, x = greens[0]
    return plane, data[y::2, x::2]


def _tiles(plane, size, step=1):
    """Clipped mean and scatter of every tile. Tiles without enough valid pixels are NaN."""
    import numpy as np
    rows, columns = plane.shape[0]//size, plane.shape[1]//size
    if rows < 3 or columns < 3:
        raise ValueError('The image is too small to measure')
    top, left = (plane.shape[0]-rows*size)//2, (plane.shape[1]-columns*size)//2
    means = np.full((rows, columns), np.nan)
    scatter = np.full((rows, columns), np.nan)
    for row in range(rows):
        block = plane[top+row*size:top+(row+1)*size, left:left+columns*size]
        block = block.reshape(size, columns, size)[::step, :, ::step].transpose(1, 0, 2).reshape(columns, -1)
        good = np.isfinite(block) & (block != 0)  # stacks have empty borders
        enough = good.mean(axis=1) > 0.9
        if not enough.any():
            continue
        block, good = block[enough].astype(np.float64), good[enough]
        if good.all():
            median = np.median
            values = block
        else:
            median = np.nanmedian
            values = np.where(good, block, np.nan)
        center = median(values, axis=1)
        # Start from the median deviation; continue with real scatter, as camera levels can be coarse steps.
        spread = np.maximum(1.4826*median(np.abs(values-center[:, None]), axis=1), 1e-9)
        low = np.nanstd(values, axis=1)
        spread = np.where(spread <= 1e-9, low, spread)
        for _ in range(6):
            inside = np.abs(values-center[:, None]) <= 3*spread[:, None]
            count = np.maximum(inside.sum(axis=1), 1)
            center = np.where(inside, values, 0).sum(axis=1)/count
            deviation = np.where(inside, values-center[:, None], 0)
            # 1.0135 undoes what clipping at three sigma removes from a normal distribution.
            spread = np.maximum(np.sqrt((deviation**2).sum(axis=1)/count)*1.0135, 1e-9)
        means[row, enough], scatter[row, enough] = center, spread
    return means, scatter, top, left


def _smooth_grid(grid):
    """3×3 median, which removes tiles brightened by a star or galaxy core; gaps take the overall median."""
    import numpy as np
    filled = np.where(np.isfinite(grid), grid, np.nanmedian(grid))
    padded = np.pad(filled, 1, mode='edge')
    windows = np.lib.stride_tricks.sliding_window_view(padded, (3, 3))
    return np.median(windows.reshape(*grid.shape, 9), axis=2)


def _expand(grid, size, top, left, shape, rows=slice(None), columns=slice(None)):
    """Bilinear interpolation of the tile grid to all pixels, or to a part of them."""
    import numpy as np
    def axis(length, start, count):
        position = np.clip((np.arange(length)-start+0.5)/size-0.5, 0, count-1)
        low = np.minimum(position.astype(int), count-2)
        return low, (position-low).astype(np.float32)
    grid = grid.astype(np.float32)
    y, fy = (v[rows] for v in axis(shape[0], top, grid.shape[0]))
    x, fx = (v[columns] for v in axis(shape[1], left, grid.shape[1]))
    across = grid[:, x]*(1-fx)+grid[:, x+1]*fx
    return across[y]*(1-fy)[:, None]+across[y+1]*fy[:, None]


def _convolve(plane, kernel):
    import numpy as np
    half = len(kernel)//2
    for axis in (0, 1):
        width = [(half, half) if a == axis else (0, 0) for a in (0, 1)]
        padded = np.pad(plane, width, mode='edge')
        total = np.zeros_like(plane)
        for i, weight in enumerate(kernel):
            part = padded[i:i+plane.shape[0]] if axis == 0 else padded[:, i:i+plane.shape[1]]
            total += np.float32(weight)*part
        plane = total
    return plane


def _detect(plane, noise, limit):
    """Local maxima above the detection limit, brightest first, as (y, x)."""
    import numpy as np
    kernel = np.exp(-0.5*(np.arange(-3, 4)/1.4)**2)
    kernel /= kernel.sum()
    smooth = _convolve(plane, kernel)
    level = DETECTION*noise*float((kernel**2).sum())
    edge = RADIUS+2
    inner = smooth[edge:-edge, edge:-edge]
    peak = inner > level
    y, x = np.nonzero(peak)
    y, x = y+edge, x+edge
    center = smooth[y, x]
    keep = np.ones(len(y), dtype=bool)
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy or dx:
                neighbor = smooth[y+dy, x+dx]
                keep &= center >= neighbor if (dy, dx) > (0, 0) else center > neighbor
    order = np.argsort(-center[keep])[:limit*2]
    y, x = y[keep], x[keep]
    # The count takes every detection; a hot pixel stands alone, its neighbors carry almost nothing of its light.
    around = np.stack([plane[y+dy, x+dx] for dy in (-1, 0, 1) for dx in (-1, 0, 1)])
    middle = around.max(axis=0)
    count = int((((around.sum(axis=0)-middle)/8 > ALONE*middle) & (middle > 0)).sum())
    return y[order], x[order], count


def _shapes(plane, y, x, noise, ceiling):
    """Adaptive moments of all stars at once: position, flux, FWHM and eccentricity."""
    import numpy as np
    offsets = np.arange(-RADIUS, RADIUS+1)
    cut = plane[y[:, None, None]+offsets[None, :, None], x[:, None, None]+offsets[None, None, :]].astype(np.float64)
    count = len(y)
    core = cut[:, RADIUS-1:RADIUS+2, RADIUS-1:RADIUS+2]
    middle = core.max(axis=(1, 2))
    usable = (core.sum(axis=(1, 2))-middle)/8 > ALONE*middle
    usable &= np.isfinite(cut).all(axis=(1, 2))
    near = cut[:, RADIUS-3:RADIUS+4, RADIUS-3:RADIUS+4].max(axis=(1, 2))
    usable &= near < ceiling
    cut = np.where(np.isfinite(cut), cut, 0)
    yy, xx = np.meshgrid(offsets, offsets, indexing='ij')
    cy, cx = np.zeros(count), np.zeros(count)
    a, b, c = np.full(count, 4.0), np.full(count, 4.0), np.zeros(count)  # variance in x, y and covariance
    total = np.zeros(count)
    change = np.ones(count)
    for _ in range(25):
        determinant = np.maximum(a*b-c*c, 1e-3)
        dx, dy = xx[None]-cx[:, None, None], yy[None]-cy[:, None, None]
        exponent = (b[:, None, None]*dx**2+a[:, None, None]*dy**2-2*c[:, None, None]*dx*dy)/determinant[:, None, None]
        weight = np.exp(-0.5*np.minimum(exponent, 60))*cut
        total = weight.sum(axis=(1, 2))
        safe = np.where(total > 0, total, 1)
        mx, my = (weight*dx).sum(axis=(1, 2))/safe, (weight*dy).sum(axis=(1, 2))/safe
        rx, ry = dx-mx[:, None, None], dy-my[:, None, None]
        # The weighted moments of a matching Gaussian are half of the true ones.
        na = 2*(weight*rx**2).sum(axis=(1, 2))/safe
        nb = 2*(weight*ry**2).sum(axis=(1, 2))/safe
        nc = 2*(weight*rx*ry).sum(axis=(1, 2))/safe
        usable &= (total > 0) & (na > 0.15) & (nb > 0.15) & (na < 60) & (nb < 60) & (na*nb-nc*nc > 0.02)
        change = np.abs(na-a)+np.abs(nb-b)
        a, b, c = (np.where(usable, new, 4.0 if i < 2 else 0.0) for i, new in enumerate((na, nb, nc)))
        cx, cy = cx+np.where(usable, 2*mx, 0), cy+np.where(usable, 2*my, 0)
        usable &= (np.abs(cx) < 3) & (np.abs(cy) < 3)
        cx, cy = np.clip(cx, -3, 3), np.clip(cy, -3, 3)
        if not usable.any() or change[usable].max() < 1e-3:
            break
    half, root = (a+b)/2, np.sqrt(((a-b)/2)**2+c*c)
    major, minor = half+root, np.maximum(half-root, 1e-6)
    flux = 2*total
    area = 4*math.pi*np.sqrt(major*minor)  # noise-equivalent pixels of a Gaussian star
    signal = flux/(noise*np.sqrt(area))
    usable &= (change < 0.05) & (signal > DETECTION) & (minor > 0.2)
    return {'x': (x+cx)[usable], 'y': (y+cy)[usable], 'flux': flux[usable], 'signal': signal[usable],
            'fwhm': 2.354820045*(major*minor)[usable]**0.25, 'eccentricity': np.sqrt(1-minor/major)[usable]}


def measure(data, pattern=''):
    """Measure an image that ``load`` returned. Returns (metrics, stars)."""
    result, stars = _measure(data, pattern)
    kept = [[round(float(stars['x'][i]), 2), round(float(stars['y'][i]), 2), round(float(stars['flux'][i]), 1)] for i in range(min(KEPT_STARS, len(stars['x'])))]
    return result, kept


def measure_stack(data):
    """What ``compare`` needs of a stack: the metrics, its noise and the shapes of its clear stars."""
    import numpy as np
    result, stars = _measure(data, '')
    # Registration smooths neighboring pixels, by a different amount for every frame. In blocks of 2×2 that hardly matters.
    height, width = data.shape[0]//2*2, data.shape[1]//2*2
    blocks = data[:height, :width]
    blocks = np.where(blocks == 0, np.nan, blocks).reshape(height//2, 2, width//2, 2).mean(axis=(1, 3))
    result['block_noise'] = float(np.nanpercentile(_tiles(blocks, TILE//2)[1], 40))
    clear = np.flatnonzero(stars['signal'] > CLEAR)
    return {**result, 'shapes': [[round(float(stars[k][i]), 4) for k in ('x', 'y', 'flux', 'fwhm', 'eccentricity')] for i in clear]}


def compare(stack, base):
    """A stack relative to another one made from the same registered frames, judged by the stars that both show.

    Fewer lights show fewer faint stars, so averages over all stars would compare different stars.
    """
    import numpy as np
    if len(stack['shapes']) < MIN_STARS or len(base['shapes']) < MIN_STARS:
        return None
    ours, theirs = np.array(stack['shapes']), np.array(base['shapes'])
    distance = np.hypot(ours[:, None, 0]-theirs[None, :, 0], ours[:, None, 1]-theirs[None, :, 1])
    nearest, back, own = distance.argmin(axis=1), distance.argmin(axis=0), np.arange(len(ours))
    same = (distance[own, nearest] < 2) & (back[nearest] == own)
    if same.sum() < MIN_STARS:
        return None
    ours, theirs = ours[same], theirs[nearest[same]]

    def size(s):
        ratio = np.sqrt(np.maximum(1-s[:, 4]**2, 1e-4))
        return s[:, 3]**2*(1/ratio+ratio)/2  # mean squared width: elongation counts, whatever its direction
    flux = float(np.median(ours[:, 2]/theirs[:, 2]))
    return {'snr': flux*base['block_noise']/stack['block_noise'], 'size': float(np.median(size(ours)/size(theirs))),
            'fwhm': base['fwhm']*float(np.median(ours[:, 3]/theirs[:, 3])), 'eccentricity': stack['eccentricity'], 'stars': int(same.sum())}


def _measure(data, pattern):
    import numpy as np
    plane, samples = channel(data, pattern)
    means, scatter, top, left = _tiles(plane, TILE, TILE_STEP)
    if not np.isfinite(means).any():
        raise ValueError('The image contains no usable pixels')
    grid = _smooth_grid(means)
    plane_scatter = scatter
    if samples is not plane:
        scatter = _tiles(samples, TILE//2)[1]
    noise = float(np.nanpercentile(scatter, 40))  # the quieter tiles, without nebulae and crowded star fields
    if not noise > 1e-6:
        raise ValueError('The image contains no measurable noise')
    valid = grid[np.isfinite(means)]
    low, high = np.percentile(valid, [2, 98])
    result = {'background': float(np.median(valid)), 'gradient': float(high-low), 'noise': noise,
              'width': int(plane.shape[1]), 'height': int(plane.shape[0]), 'stars': 0, 'fwhm': None, 'eccentricity': None, 'flux': None}
    flat = plane-_expand(grid, TILE, top, left, plane.shape)
    empty = ~np.isfinite(plane) | (plane == 0)
    if empty.any():
        flat[empty] = 0
    finite = plane[~empty] if empty.any() else plane
    # Saturated stars have a flat top: neither their flux nor their width is right.
    # The level where that happens differs by camera, but then several pixels share the highest value.
    top = float(finite.max())
    ceiling = 0.9*top-result['background'] if np.count_nonzero(finite >= 0.98*top) >= 4 else math.inf
    # Bayer interpolation smooths the plane, so the detection limit uses the scatter of the plane itself.
    local = float(np.nanpercentile(plane_scatter, 40)) if samples is not plane else noise
    count, stars = _stars(flat, local, ceiling)
    if len(stars['x']) >= MIN_STARS and np.median(stars['fwhm']) > WIDE:
        # Drizzled stacks and badly trailed frames.
        height, width = flat.shape[0]//2*2, flat.shape[1]//2*2
        half = flat[:height, :width].reshape(height//2, 2, width//2, 2).mean(axis=(1, 3))
        spread = float(np.nanpercentile(_tiles(np.where(half == 0, 1e-6, half), TILE//2)[1], 40))
        count, stars = _stars(half, spread, ceiling)
        stars.update(x=stars['x']*2+0.5, y=stars['y']*2+0.5, flux=stars['flux']*4, fwhm=stars['fwhm']*2)
    result['stars'] = count
    good = stars['signal'] > CLEAR
    if good.sum() < MIN_STARS:
        good = np.ones(len(good), dtype=bool)
    if good.sum() >= MIN_STARS:
        result.update({k: float(np.median(stars[k][good])) for k in ('fwhm', 'eccentricity', 'flux')})
    return result, stars


def _stars(flat, noise, ceiling):
    """The number of detected stars, and the shapes of the brightest ones, brightest first."""
    import numpy as np
    y, x, count = _detect(flat, noise, MAX_STARS)
    parts = [_shapes(flat, y[i:i+200], x[i:i+200], noise, ceiling) for i in range(0, max(len(y), 1), 200)]
    stars = {k: np.concatenate([p[k] for p in parts]) for k in parts[0]}
    # Galaxy cores and close pairs are much wider than the stars; leftover pixel defects are much narrower.
    if len(stars['fwhm']) >= MIN_STARS:
        typical = np.median(stars['fwhm'][np.argsort(-stars['signal'])[:200]])
        keep = (stars['fwhm'] > 0.5*typical) & (stars['fwhm'] < 1.8*typical)
        stars = {k: v[keep] for k, v in stars.items()}
    order = np.argsort(-stars['flux'])[:MAX_STARS]
    return count, {k: v[order] for k, v in stars.items()}


def match(stars, reference, tolerance=3.0):
    """Pair the stars of two images of the same scale. Returns (pairs, rotation in degrees) or None.

    A coarse search over rotations near 0° and 180° (after a meridian flip) finds the shift most star
    pairs agree on; the paired stars then refine rotation, scale and shift.
    """
    import numpy as np
    if len(stars) < MIN_STARS or len(reference) < MIN_STARS:
        return None
    ours, theirs = np.asarray(stars, dtype=float), np.asarray(reference, dtype=float)
    p, q = ours[:, 0]+1j*ours[:, 1], theirs[:, 0]+1j*theirs[:, 1]
    middle = q.mean()
    bright_p, bright_q = p[:70]-middle, q[:70]-middle
    best = (0, 0, 0)
    size = 12.0
    for base in (0, 180):
        for step in np.arange(-3, 3.01, 0.25):
            shift = (bright_q[:, None]-bright_p[None]*np.exp(1j*math.radians(base+step))).ravel()
            for half in (0, 0.5):  # two offset grids, so that a cluster is not split between cells
                column, row = np.floor(shift.real/size+half).astype(np.int64), np.floor(shift.imag/size+half).astype(np.int64)
                row -= row.min()
                cells = (column-column.min())*(row.max()+1)+row
                counts = np.bincount(cells)
                top = counts.argmax()
                if counts[top] > best[0]:
                    inside = shift[cells == top]
                    best = (int(counts[top]), base+step, np.median(inside.real)+1j*np.median(inside.imag))
    if best[0] < 5:
        return None
    factor, offset = np.exp(1j*math.radians(best[1])), best[2]
    pairs = None
    for limit in (15.0, 8.0, tolerance, tolerance):
        moved = (p-middle)*factor+offset+middle
        distance = np.abs(moved[:, None]-q[None])
        nearest, back = distance.argmin(axis=1), distance.argmin(axis=0)
        mine = np.arange(len(p))
        keep = (distance[mine, nearest] < limit) & (back[nearest] == mine)
        if keep.sum() < 5:
            return None
        u, v = p[mine[keep]]-middle, q[nearest[keep]]-middle
        spread = (np.abs(u-u.mean())**2).sum()
        if spread <= 0:
            return None
        factor = ((v-v.mean())*np.conj(u-u.mean())).sum()/spread
        offset = v.mean()-factor*u.mean()
        if not 0.97 < abs(factor) < 1.03:
            return None
        pairs = list(zip(mine[keep].tolist(), nearest[keep].tolist()))
    # Random star fields also produce a few pairs.
    if len(pairs) < max(MIN_STARS, 0.15*min(len(p), len(q))):
        return None
    return pairs, math.degrees(math.atan2(factor.imag, factor.real))


def transparency(measurements):
    """Relative star flux of comparable frames (same filter, exposure, gain, binning), the clearest ones near 1.

    ``measurements``: {id: stars}. Returns {id: {'value', 'pairs'}}; frames that cannot be matched are left out.
    """
    import numpy as np
    usable = {i: s for i, s in measurements.items() if len(s) >= MIN_STARS}
    if not usable:
        return {}
    result = {}
    # A reference that shows another field would leave out everything else, so a few more get a try.
    for reference in sorted(usable, key=lambda i: (-len(usable[i]), -sum(s[2] for s in usable[i][:50])))[:5]:
        found = {}
        for i, stars in usable.items():
            paired = match(stars, usable[reference]) if i != reference else ([(n, n) for n in range(len(stars))], 0.0)
            if paired:
                ratios = np.array([stars[a][2]/usable[reference][b][2] for a, b in paired[0]])
                found[i] = {'value': float(np.median(ratios)), 'pairs': len(ratios)}
        if len(found) > len(result):
            result = found
        if len(result) > len(usable)/2:
            break
    # A single matched frame is compared with nothing but itself.
    if len(result) < 2:
        return {}
    top = float(np.percentile([r['value'] for r in result.values()], 90))
    for r in result.values():
        r['value'] /= top
    return result
