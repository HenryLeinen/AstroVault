import contextlib
import gc
import json
import math
import tempfile
import threading
import time
import unittest
import weakref
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from astrovault import platesolve, smallbodies
from astrovault.archive import session_ref
from astrovault.catalog import Catalog
from astrovault.measurements import Measurements
from astrovault.movers import Movers, _degrees, _motion

try:
    import numpy as np
    from astropy.io import fits
    from astrovault import moving, skyobjects
    READY = True
except ImportError:
    READY = False

WIDTH, HEIGHT, COUNT, STEP = 700, 560, 14, 2/3600
START = 1741900000.0  # 2025-03-13 21:06:40 UTC
# Position in the middle of the night, pixels per minute, and height above a noise of 10.
MOVERS = [((250, 200), (0.55, 0.30), 160), ((480, 380), (-0.40, 0.65), 90)]


def dot(image, x, y, light, spread=1.5):
    left, top = int(x), int(y)
    if 12 < left < image.shape[1]-12 and 12 < top < image.shape[0]-12:
        yy, xx = np.mgrid[top-10:top+11, left-10:left+11]
        image[top-10:top+11, left-10:left+11] += light*np.exp(-((xx-x)**2+(yy-y)**2)/(2*spread**2))


def night(movers=(), flip=False, defects=30, count=COUNT, seed=5, drift=1.0):
    """Lights of a drifting, dithered mount: stars, sensor defects, and objects that move past the stars."""
    random = np.random.default_rng(seed)
    stars = np.c_[random.uniform(-40, WIDTH+40, 260), random.uniform(-40, HEIGHT+40, 260), random.exponential(900, 260)+60]
    warm = np.c_[random.uniform(20, WIDTH-20, defects), random.uniform(20, HEIGHT-20, defects), random.uniform(100, 400, defects)]
    result = []
    for n in range(count):
        minutes = (n-(count-1)/2)*10
        shift = drift*np.array([0.9*n, -0.7*n])+random.uniform(-2, 2, 2)
        image = 1000+random.normal(0, 10, (HEIGHT, WIDTH))
        for x, y, light in stars:
            dot(image, x+shift[0], y+shift[1], light)
        for (x, y), (vx, vy), light in movers:
            dot(image, x+vx*minutes+shift[0], y+vy*minutes+shift[1], light)
        if flip and n >= count//2:
            image = image[::-1, ::-1].copy()
        for x, y, light in warm:  # a small group of pixels, which looks like a faint star
            dot(image, x, y, light, 1.1)
        result.append(({'id': n+1, 'time': START+600*n+60, 'exposure': 120.0}, image.astype(np.float32)))
    return result


def search(images, **options):
    pixels = {light['id']: image for light, image in images}

    @contextlib.contextmanager
    def read(light):
        if pixels[light['id']] is None:
            raise OSError('The file cannot be reached')
        yield pixels[light['id']], ''
    return moving.search([light for light, _ in images], read, **options)


@unittest.skipUnless(READY, 'numpy and astropy are needed')
class SearchTests(unittest.TestCase):
    def test_finds_the_moving_ones_only(self):
        for flip in (False, True):
            found = search(night(MOVERS, flip))
            self.assertEqual((found['lights'], len(found['objects'])), (COUNT, 2), flip)
            speeds = sorted(o['speed'] for o in found['objects'])
            for speed, (_, (vx, vy), _) in zip(speeds, sorted(MOVERS, key=lambda m: math.hypot(*m[1]))):
                self.assertAlmostEqual(speed, math.hypot(vx, vy), delta=0.02)

    def test_positions_belong_to_each_light(self):
        images = night(MOVERS[:1], True)
        found = search(images)['objects'][0]
        self.assertGreaterEqual(found['detections'], 8)
        pixels = {light['id']: image for light, image in images}
        for p in found['lights']:
            x, y = round(p['x']), round(p['y'])
            self.assertGreater(pixels[p['id']][y-1:y+2, x-1:x+2].mean(), 1050)

    def test_nothing_moves(self):
        for seed in range(3):
            self.assertEqual(search(night(seed=seed))['objects'], [])

    def test_stars_that_drift_out_of_the_frame_do_not_move(self):
        for seed in (2, 3):
            self.assertEqual(search(night(seed=seed, drift=6.0, count=20))['objects'], [])

    def test_warm_pixels_do_not_win_against_the_stars(self):
        # Hundreds of bright defects, most of them only in some lights, and a mount that drifts slowly.
        random = np.random.default_rng(4)
        warm = np.c_[random.uniform(20, WIDTH-20, 400), random.uniform(20, HEIGHT-20, 400), random.uniform(400, 3000, 400)]
        images = night(MOVERS[:1], defects=0)
        for _, image in images:
            for x, y, light in warm[random.random(400) < 0.7]:
                dot(image, x, y, light, 1.1)
        found = search(images)
        self.assertEqual(found['problems'], {})
        self.assertLessEqual(len(found['objects']), 1)
        for o in found['objects']:
            self.assertAlmostEqual(o['speed'], math.hypot(0.55, 0.30), delta=0.02)

    def test_perfect_guiding(self):
        self.assertEqual(len(search(night(MOVERS, drift=0))['objects']), 2)

    def test_alignment_follows_distortion(self):
        random = np.random.default_rng(3)
        stars = np.c_[random.uniform(0, 6000, 900), random.uniform(0, 4000, 900), np.sort(random.exponential(500, 900))[::-1]+20]

        def lens(points):
            u = (points-[3000, 2000])/3000
            return points+u*(u**2).sum(axis=1)[:, None]*12
        first, second = (np.c_[lens(stars[:, :2]+move), stars[:, 2]] for move in ([0, 0], [500, 300]))
        placed = moving.place(second, first)
        self.assertLess(np.percentile(np.hypot(*(placed.forward(second[:, :2])-first[:, :2]).T), 95), 0.5)
        np.testing.assert_allclose(placed.inverse(placed.forward(second[:50, :2])), second[:50, :2], atol=0.05)

    def test_lines_and_patches_are_no_dots(self):
        noise = np.random.default_rng(1).normal(0, 1, (4, 81, 81))
        yy, xx = np.mgrid[-40:41, -40:41]
        noise[0] += 40*np.exp(-yy**2/4)                    # a satellite across the way
        noise[1] += 40*np.exp(-(xx**2+yy**2)/(2*6**2))     # the core of a galaxy
        noise[2] += 40*np.exp(-(xx**2+yy**2)/(2*1.6**2))
        for n in np.linspace(-4, 4, 17):                   # drawn out along the way
            noise[3] += 8*np.exp(-((xx-n)**2+yy**2)/(2*1.6**2))
        width = moving.beside(noise[2], (1, 0), 4)
        self.assertEqual([moving.compact(p, (0, 1) if k == 0 else (1, 0), 8 if k == 3 else 0, width) for k, p in enumerate(noise)], [False, False, True, True])

    def test_coincidences_are_missing_in_the_other_lights(self):
        random = np.random.default_rng(2)
        path = np.c_[np.arange(30)*3.0, np.zeros(30)]
        detected = np.arange(30) % 3 == 0
        noise = random.normal(0, 1, (30, 30))+20           # a nebula lies everywhere
        chance, real = noise.copy(), noise.copy()
        chance[detected, detected] += 6
        real[np.arange(30), np.arange(30)] += 5
        usual, rest, error, number = moving.appears(chance, path, detected, np.ones(30))
        self.assertGreater(usual, 4)
        self.assertLess(rest, 1)
        self.assertEqual(number, 20)
        self.assertGreater(moving.appears(real, path, detected, np.ones(30))[1], 4)
        # An object that is missing only in cloudy lights is real.
        clear = np.where(detected, 1, 0.3)
        clouds = noise.copy()
        clouds[np.arange(30), np.arange(30)] += 5*clear
        self.assertGreater(moving.appears(clouds, path, detected, clear)[1], 3)

    def test_movies_leave_wandering_defects_out(self):
        from astrovault import movie
        random, views = np.random.default_rng(3), []
        for n in range(20):
            image = random.normal(0, 5, (120, 160)).astype(np.float32)
            dot(image, 100, 60, 300)
            image[30+n, 20+2*n:22+2*n] += 400  # wanders with the drift of the mount
            dot(image, 40+n, 90, 60)
            views.append((1000.0*n, image, (40.0+n, 90.0), 1.0))
        clean = movie.clean(views)
        for n in (0, 10, 19):
            self.assertLess(clean[n][1][28+n:33+n, 18+2*n:24+2*n].max(), 30)
            self.assertGreater(clean[n][1][60, 100], 250)
            self.assertGreater(clean[n][1][90, 40+n], 40)
        self.assertEqual((movie.together(100, 25, 50), movie.together(15, 68, 44)), (1, 8))

    def test_two_halves_of_a_path_are_joined(self):
        times = np.r_[np.arange(8), np.arange(20, 28), np.arange(8)]*10.0
        points = np.c_[times*0.5+100, times*0.3+50]
        points[16:] += [0, 40]
        tracks = [(None, np.arange(8)), (None, np.arange(8, 16)), (None, np.arange(16, 24))]
        self.assertEqual([len(m) for _, m in moving.join(tracks, points, times)], [16, 8])

    def test_a_streak_is_not_a_dot(self):
        still, moving_dot = np.random.default_rng(1).normal(0, 1, (2, 81, 81))
        for n in np.linspace(-6, 6, 14):
            dot(still, 40+n, 40+n/2, 4)
        dot(moving_dot, 40, 40, 56)
        self.assertGreater(moving.streak(still, (2, 1), 0), 0.5)
        self.assertLess(moving.streak(moving_dot, (2, 1), 0), 0.15)

    def test_a_track_over_a_star_is_no_proof(self):
        images = night(MOVERS[:1])
        found = search(images)['objects'][0]
        middle = (np.array(found['from'])+found['to'])/2
        self.assertTrue(np.isfinite(middle).all())
        # The same way without the object, but with a star in its middle, is not reported.
        with mock.patch.object(moving, 'link', lambda points, light, minutes, exposure, area: [(
                (minutes.mean(), np.array([middle, [0.55, 0.3]])), np.array([np.flatnonzero(light == n)[0] for n in np.unique(light)]))]):
            self.assertEqual(search(night())['objects'], [])

    def test_parts_equal_the_whole_image(self):
        image = night(count=1)[0][1]
        image[:40, :90], image[300:310, 200:260] = 0, np.nan
        for image, pattern in ((image, ''), (image, 'RGGB'), (image[:513, :-1], 'GRBG')):
            flat, smooth, sky = moving.prepare(image, pattern)
            parts = moving.Parts(image, pattern, sky)
            y, x = np.array([0, 20, 127, 128, 305, 511]), np.array([0, 95, 128, 127, 199, 697])
            np.testing.assert_array_equal(parts.smooth[y, x], smooth[y, x])
            self.assertLess(parts.known.sum(), parts.known.size/2)
            y, x = (v.ravel() for v in np.indices(flat.shape))
            np.testing.assert_array_equal(parts.flat[y, x], flat.ravel())
            np.testing.assert_array_equal(parts.smooth[y, x], smooth.ravel())

    def test_lights_do_not_stay_in_memory(self):
        alive, most = weakref.WeakSet(), []
        original = moving.Parts.__init__

        def begin(self, *args):
            original(self, *args)
            alive.add(self)
            most.append(len(alive))
        gc.collect()
        gc.disable()  # Python looks for circles too rarely to rely on it
        self.addCleanup(gc.enable)
        with mock.patch.object(moving.Parts, '__init__', begin):
            self.assertTrue(search(night(MOVERS[:1]), workers=1)['objects'])
        self.assertEqual(len(most), COUNT)
        self.assertLessEqual(max(most), 2)
        self.assertEqual(len(alive), 0)

    def test_too_few_or_unreadable_lights(self):
        self.assertEqual(search(night(MOVERS, count=5))['objects'], [])
        images = night(MOVERS)
        images[3] = images[3][0], None
        images[6] = images[6][0], np.random.default_rng(1).normal(1000, 10, (HEIGHT, WIDTH)).astype(np.float32)
        found = search(images)
        self.assertEqual((sorted(found['problems']), found['lights'], len(found['objects'])), ([4, 7], COUNT-2, 2))

    def test_can_be_stopped(self):
        self.assertEqual(search(night(MOVERS), stopped=lambda: True)['objects'], [])

    def test_times(self):
        self.assertEqual(moving.middle_time('2025-03-13T21:06:40', 120), START+60)
        self.assertEqual(moving.middle_time('2025-03-13T21:06:40Z', None), START)
        self.assertIsNone(moving.middle_time('unknown', 1))


class NumberTests(unittest.TestCase):
    def test_angles(self):
        self.assertAlmostEqual(_degrees('12 00 1.2', True), 180.005)
        self.assertAlmostEqual(_degrees('-00 30 00'), -0.5)
        speed, angle = _motion(359.999, 60, 0.001, 60, 10)
        self.assertAlmostEqual(speed, 0.36, 5)
        self.assertAlmostEqual(angle, 90)


@unittest.skipUnless(READY, 'numpy and astropy are needed')
class SessionTests(unittest.TestCase):
    solved = {'center': [160.0, 11.8], 'origin': [349.5, 279.5], 'matrix': [[-STEP, 0], [0, STEP]]}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)/'archive'
        root.mkdir()
        for light, image in night(MOVERS):
            when = time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(light['time']-60))
            header = fits.Header({'IMAGETYP': 'LIGHT', 'OBJECT': 'Field', 'DATE-OBS': when, 'EXPTIME': 120.0, 'FILTER': 'L', 'INSTRUME': 'Test', 'TELESCOP': 'Scope'})
            fits.writeto(root/f'light_{light["id"]:02d}.fits', image, header)
        self.catalog = Catalog(str(Path(folder.name)/'catalog.sqlite3'))
        self.catalog.add_root(str(root))
        self.catalog.scan()
        self.movers = Movers(self.catalog, Measurements(self.catalog))
        self.ref = session_ref(self.catalog.snapshot()['sessions'][0])

    def run_job(self, solution=None, error=None):
        with mock.patch.object(platesolve, 'solve', lambda images, stopped, solved, slot: solved(images[0]['id'], [[0, 0, 0, 0]] if solution else None, error)), \
                mock.patch.object(skyobjects, 'fit', lambda points: (solution, 0)):
            self.movers.start(self.ref)
            while self.movers.running():
                time.sleep(.05)
        self.assertIsNone(self.movers.status()['error'])
        return self.movers.session(self.ref)

    def test_stores_and_names(self):
        self.assertIsNone(self.movers.session(self.ref)['search'])
        found = self.run_job(self.solved)
        self.assertEqual((found['lights'], found['search']['used'], found['search']['current'], len(found['objects'])), (COUNT, COUNT, True, 2))
        first = found['objects'][0]
        self.assertAlmostEqual(first['arcsec_per_minute'], first['pixels_per_minute']*2, 2)
        for kind in ('picture', 'overview'):
            self.assertTrue(self.movers.picture(first['id'], kind).startswith(b'\x89PNG'))
        self.assertEqual(self.movers.overview()['searches'][self.ref]['objects'], 2)

        middle = (min(o['started'] for o in found['objects'])+max(o['ended'] for o in found['objects']))/2
        part = (middle-first['started'])/(first['ended']-first['started'])
        ra, dec = first['ra']+part*(first['ra_end']-first['ra']), first['dec']+part*(first['dec_end']-first['dec'])
        def entry(name, away, factor):
            h, d = ra/15, dec+away/3600
            east, north = (60*factor*first['arcsec_per_minute']*f(math.radians(first['angle'])) for f in (math.sin, math.cos))
            return {'Num': 7, 'Name': name, 'RA (hms)': f'{int(h)} {(h%1)*60:.6f}', 'DEC (dms)': f'+{int(d)} {(d%1)*60:.6f}', 'Class': 'MB', 'VMag (mag)': 17.2,
                    'Err (arcsec)': 0.1, 'dRA (arcsec/h)': east, 'dDEC (arcsec/h)': north}
        asked = []
        def service(request, timeout):
            asked.append(request)
            answer = mock.MagicMock()
            answer.__enter__.return_value.read.return_value = json.dumps([entry('Wrong way', 1, -1), entry('Iris', 5, 1), entry('Far', 300, 1), {'Name': 'Broken'}]).encode()
            return answer
        asked_about = []
        def about(name, skybot):
            asked_about.append((name, skybot))
            return smallbodies.about(name, skybot) | {'full_name': '7 Iris', 'diameter': 199.8}
        with mock.patch('astrovault.movers.urllib.request.urlopen', service), mock.patch.object(smallbodies, 'ask', about):
            named = self.movers.names(self.ref)
        self.assertEqual(asked_about, [('(7) Iris', 'MB')])
        self.assertIsNone(named['unanswered'])
        self.assertEqual((named['objects'][0]['details']['about']['type'], named['objects'][0]['details']['about']['diameter'], named['objects'][1]['details']), ('Main-belt asteroid', 199.8, None))
        self.assertEqual({o['name']: o['type'] for o in self.movers.overview()['objects']}, {'(7) Iris': 'Main-belt asteroid', None: None})
        # Without an answer the name still counts, and what was known stays.
        with mock.patch('astrovault.movers.urllib.request.urlopen', service), mock.patch.object(smallbodies, 'ask', side_effect=OSError('offline')):
            again = self.movers.names(self.ref)
        self.assertEqual((again['unanswered'], again['objects'][0]['name'], again['objects'][0]['details']['about']['diameter']), ('offline', '(7) Iris', 199.8))
        with self.catalog.connect() as c:  # named by an earlier version
            c.execute('''UPDATE moving_objects SET details='{"class":"Comet","magnitude":9,"away":1}',name='2P' WHERE name IS NOT NULL''')
        old = self.movers.session(self.ref)['objects'][0]['details']['about']
        self.assertEqual((old['type'], old['links'][0]['url'][-7:], 'full_name' in old), ('Comet', 'sstr=2P', False))
        with self.catalog.connect() as c:
            c.execute("UPDATE moving_objects SET name='(7) Iris' WHERE name IS NOT NULL")
        self.assertEqual([o['name'] for o in named['objects']], ['(7) Iris', None])
        self.assertAlmostEqual(named['objects'][0]['details']['away'], 5, delta=0.3)
        self.assertEqual(len(asked), 2)
        self.assertNotIn('Field', asked[0].full_url)
        self.assertEqual(asked[0].headers, {'User-agent': 'asteroid-lookup'})

        with self.catalog.connect() as c:  # a light that is gone changes the session
            c.execute('UPDATE frames SET present=0 WHERE id=(SELECT MAX(id) FROM frames)')
        self.assertFalse(self.movers.session(self.ref)['search']['current'])

    def make_movie(self, identifier):
        self.movers.make_movie(identifier)
        while self.movers.running():
            time.sleep(.05)
        return self.movers.status()

    def test_movie(self):
        import io
        from PIL import Image
        first = self.run_job(self.solved)['objects'][0]
        self.assertIsNone(first['movie'])
        self.assertIsNone(self.movers.picture(first['id'], 'movie'))
        self.assertIsNone(self.make_movie(first['id'])['error'])
        made = self.movers.session(self.ref)['objects'][0]['movie']
        film = Image.open(io.BytesIO(self.movers.picture(first['id'], 'movie')))
        self.assertEqual((film.format, film.n_frames), ('GIF', made['pictures']))
        self.assertGreaterEqual(film.n_frames, 10)
        centers = []
        for n in range(film.n_frames):
            film.seek(n)
            colors = np.asarray(film.convert('RGB')).astype(int)[40:-40]  # without the letters
            y, x = np.nonzero(colors[:, :, 0]-colors[:, :, 2] > 100)
            center = (x.min()+x.max())/2, (y.min()+y.max())/2
            centers.append(center)
            # The object is in the circle: brighter than most of the picture.
            inside = colors[int(center[1])-4:int(center[1])+5, int(center[0])-4:int(center[0])+5, 2]
            self.assertGreater(inside.max(), np.percentile(colors[:, :, 2], 90)+30)
        steps = np.diff(np.array(centers), axis=0)
        way = np.array(MOVERS[0][1])
        self.assertTrue((np.abs(np.median(steps, axis=0)/np.hypot(*np.median(steps, axis=0))-way/np.hypot(*way)) < 0.2).all())
        # A new search removes the movie together with its object.
        self.assertTrue(all(o['movie'] is None for o in self.run_job(self.solved)['objects']))
        with self.assertRaisesRegex(ValueError, 'no longer available'):
            self.movers.make_movie(10**6)

    def test_movie_that_fails_says_why(self):
        first = self.run_job(self.solved)['objects'][0]
        with self.catalog.connect() as c:
            paths = [Path(r[0]) for r in c.execute('SELECT path FROM frames')]
        for path in paths:
            path.unlink()
        status = self.make_movie(first['id'])
        self.assertIn('cannot be reached', status['error'])
        self.assertFalse(status['running'])

    def test_all_sessions_and_marks(self):
        self.assertEqual(self.movers.overview()['waiting'], 1)
        with mock.patch.object(platesolve, 'solve', lambda images, stopped, solved, slot: solved(images[0]['id'], None, 'too few stars')):
            self.movers.start(everything=True)
            while self.movers.running():
                time.sleep(.05)
        status, overview = self.movers.status(), self.movers.overview()
        self.assertEqual((status['finished'], status['found'], status['failed']), (1, 2, []))
        self.assertEqual((overview['waiting'], len(overview['objects'])), (0, 2))
        with self.assertRaisesRegex(ValueError, 'have been searched'):
            self.movers.start(everything=True)
        first = self.movers.session(self.ref)['objects'][0]
        place = first['positions'][0]
        found = self.movers.marks(place['id'])
        self.assertEqual((found['width'], found['height']), (WIDTH, HEIGHT))
        self.assertIn((1, place['x'], place['y']), [(m['number'], m['x'], m['y']) for m in found['marks']])

    def test_results_of_an_older_method_are_left_out(self):
        self.run_job(self.solved)
        place = self.movers.session(self.ref)['objects'][0]['positions'][0]
        with self.catalog.connect() as c:
            c.execute('UPDATE moving_searches SET revision=revision-1')
        overview = self.movers.overview()
        self.assertEqual((overview['objects'], overview['searches'], overview['outdated'], overview['waiting']), ([], {}, 1, 1))
        self.assertEqual(self.movers.marks(place['id'])['marks'], [])
        self.assertTrue(self.movers.session(self.ref)['search']['outdated'])

    def test_one_bad_session_does_not_stop_the_others(self):
        good = self.movers._waiting()[0]
        bad = {**good[0], 'target': 'Gone', 'frame_ids': [10**6]}, [{**l, 'path': '/nowhere/x.fits'} for l in good[1]]
        with mock.patch.object(self.movers, '_waiting', lambda: [bad, good]), mock.patch.object(self.movers, '_position', lambda *a: (None, 'x')):
            self.movers.start(everything=True)
            while self.movers.running():
                time.sleep(.05)
        status = self.movers.status()
        self.assertEqual((status['finished'], status['found'], len(status['failed']), status['error']), (2, 2, 1, None))
        self.assertIn('cannot be reached', status['failed'][0]['error'])

    def test_without_a_sky_position(self):
        found = self.run_job(error='too few stars')
        self.assertEqual((len(found['objects']), found['objects'][0]['ra'], found['search']['unsolved']), (2, None, 'too few stars'))
        with self.assertRaisesRegex(ValueError, 'sky position'):
            self.movers.names(self.ref)

    def test_http(self):
        from astrovault.__main__ import make_handler
        server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.catalog))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f'http://127.0.0.1:{server.server_port}/api/'

        def call(path, data=None):
            headers = {'Content-Type': 'application/json', 'Origin': base[:-5], 'X-AstroVault': '1'}
            with urlopen(Request(base+path, json.dumps(data).encode() if data is not None else None, headers)) as response:
                return json.load(response)
        self.assertEqual(call('moving'), {'waiting': 1, 'outdated': 0, 'objects': [], 'searches': {}})
        self.assertEqual(call('moving-marks?id=1')['marks'], [])
        self.assertFalse(call('moving-status')['running'])
        self.assertTrue(call('moving-session?session='+self.ref)['enough'])
        for path, data in (('moving-search', {'session': 'session-999'}), ('moving-search', {}), ('moving-names', {'session': self.ref}), ('moving-movie', {'id': 1}), ('moving-movie', {}), ('moving-picture?id=1', None), ('moving-picture?id=1&kind=movie', None)):
            with self.assertRaises(HTTPError):
                call(path, data)


if __name__ == '__main__':
    unittest.main()
