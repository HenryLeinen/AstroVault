import contextlib
import json
import math
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from astrovault import platesolve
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
        with mock.patch('astrovault.movers.urllib.request.urlopen', service):
            named = self.movers.names(self.ref)
        self.assertEqual([o['name'] for o in named['objects']], ['(7) Iris', None])
        self.assertAlmostEqual(named['objects'][0]['details']['away'], 5, delta=0.3)
        self.assertEqual(len(asked), 1)
        self.assertNotIn('Field', asked[0].full_url)
        self.assertEqual(asked[0].headers, {'User-agent': 'asteroid-lookup'})

        with self.catalog.connect() as c:  # a light that is gone changes the session
            c.execute('UPDATE frames SET present=0 WHERE id=(SELECT MAX(id) FROM frames)')
        self.assertFalse(self.movers.session(self.ref)['search']['current'])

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
        self.assertEqual(call('moving'), {'waiting': 1, 'objects': [], 'searches': {}})
        self.assertEqual(call('moving-marks?id=1')['marks'], [])
        self.assertFalse(call('moving-status')['running'])
        self.assertTrue(call('moving-session?session='+self.ref)['enough'])
        for path, data in (('moving-search', {'session': 'session-999'}), ('moving-search', {}), ('moving-names', {'session': self.ref}), ('moving-picture?id=1', None)):
            with self.assertRaises(HTTPError):
                call(path, data)


if __name__ == '__main__':
    unittest.main()
