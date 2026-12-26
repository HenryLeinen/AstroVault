import json
import math
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from astrovault import measure
from astrovault.catalog import Catalog
from astrovault.measurements import Measurements

try:
    import numpy as np
    from astropy.io import fits
    READY = True
except ImportError:
    READY = False

WIDTH, HEIGHT = 700, 500


def sky(positions, fluxes, sigma=(1.8, 1.8), angle=0.0, noise=15, level=900, gradient=0, seed=1, hot=0):
    random = np.random.default_rng(seed)
    image = np.zeros((HEIGHT, WIDTH))
    for (x, y), flux in zip(positions, fluxes):
        if not (16 < x < WIDTH-16 and 16 < y < HEIGHT-16):
            continue
        cx, cy = int(x), int(y)
        yy, xx = np.mgrid[cy-14:cy+15, cx-14:cx+15]
        dx, dy = xx-x, yy-y
        u, v = math.cos(angle)*dx+math.sin(angle)*dy, -math.sin(angle)*dx+math.cos(angle)*dy
        image[cy-14:cy+15, cx-14:cx+15] += flux*np.exp(-0.5*(u*u/sigma[0]**2+v*v/sigma[1]**2))/(2*math.pi*sigma[0]*sigma[1])
    image += level+gradient*np.linspace(0, 1, WIDTH)[None]+random.normal(0, noise, image.shape)
    if hot:
        image.ravel()[random.integers(0, image.size, hot)] += 15000
    return np.round(image).astype(np.float32)


def stars(seed=5, count=60):
    random = np.random.default_rng(seed)
    # A loose grid keeps the stars apart.
    cells = random.permutation(12*8)[:count]
    positions = np.c_[(cells % 12)*54+40+random.uniform(0, 25, count), (cells//12)*56+40+random.uniform(0, 25, count)]
    return positions, 10**random.uniform(3.6, 4.8, count)


@unittest.skipUnless(READY, 'Image dependencies not installed')
class MeasureTests(unittest.TestCase):
    def test_known_stars_sky_and_noise(self):
        positions, fluxes = stars()
        for sigma, eccentricity in (((1.8, 1.8), 0), ((2.5, 1.7), math.sqrt(1-(1.7/2.5)**2))):
            values, found = measure.measure(sky(positions, fluxes, sigma, 0.6, gradient=80))
            self.assertAlmostEqual(values['fwhm'], 2.3548*math.sqrt(sigma[0]*sigma[1]), delta=0.08)
            self.assertLess(abs(values['eccentricity']-eccentricity), 0.25 if not eccentricity else 0.03)
            self.assertAlmostEqual(values['noise'], 15, delta=0.6)
            self.assertAlmostEqual(values['background'], 940, delta=3)
            self.assertAlmostEqual(values['gradient'], 75, delta=12)
            self.assertAlmostEqual(values['stars'], 60, delta=3)
            brightest = max(fluxes)
            self.assertAlmostEqual(found[0][2]/brightest, 1, delta=0.03)

    def test_hot_pixels_are_no_stars(self):
        positions, fluxes = stars()
        clean, dirty = (measure.measure(sky(positions, fluxes, hot=n))[0] for n in (0, 100))
        self.assertAlmostEqual(clean['stars'], dirty['stars'], delta=4)
        self.assertAlmostEqual(clean['fwhm'], dirty['fwhm'], delta=0.1)
        only = measure.measure(sky([], [], hot=100))[0]
        self.assertLess(only['stars'], 4)
        self.assertIsNone(only['fwhm'])

    def test_wide_stars_are_measured_at_half_size(self):
        positions, fluxes = stars(count=25)
        values, found = measure.measure(sky(positions, fluxes*8, (4.6, 4.6)))
        self.assertAlmostEqual(values['fwhm'], 2.3548*4.6, delta=0.4)
        x, y, flux = found[0]
        nearest = np.hypot(positions[:, 0]-x, positions[:, 1]-y)
        self.assertLess(nearest.min(), 0.6)
        self.assertAlmostEqual(flux/(fluxes[nearest.argmin()]*8), 1, delta=0.05)

    def test_empty_border_of_a_stack_is_ignored(self):
        positions, fluxes = stars()
        image = sky(positions, fluxes)
        expected = measure.measure(image)[0]
        image[:70] = 0
        image[:, -90:] = np.nan
        values = measure.measure(image)[0]
        self.assertAlmostEqual(values['noise'], expected['noise'], delta=0.6)
        self.assertAlmostEqual(values['background'], expected['background'], delta=2)
        self.assertLess(values['gradient'], 15)
        with self.assertRaises(ValueError):
            measure.measure(np.zeros((HEIGHT, WIDTH), dtype=np.float32))

    def test_stacks_are_compared_by_the_same_stars(self):
        positions, fluxes = stars()
        base = measure.measure_stack(sky(positions, fluxes, noise=5))
        same = measure.compare(base, base)
        self.assertEqual((same['snr'], same['size']), (1, 1))
        # 20 % brighter, twice the noise, 25 % wider, and less empty border: SNR 0.6, star area 1.56.
        other = sky(positions, fluxes*1.2, sigma=(2.25, 2.25), noise=10, seed=2)
        other[:20] = 0
        found = measure.compare(measure.measure_stack(other), base)
        self.assertAlmostEqual(found['snr'], .6, delta=.02)
        self.assertAlmostEqual(found['size'], 1.5625, delta=.04)
        self.assertAlmostEqual(found['fwhm'], base['fwhm']*1.25, delta=.08)
        # Smoothing of single pixels, as registration does it, must not pass for a better stack.
        moved = sky(positions, fluxes, noise=5, seed=3)
        moved = (moved+np.roll(moved, 1, axis=1))/2
        self.assertLess(measure.compare(measure.measure_stack(moved), base)['snr'], 1.25)
        self.assertIsNone(measure.compare({**base, 'shapes': base['shapes'][:5]}, base))

    def test_bayer_images_use_the_green_pixels(self):
        positions, fluxes = stars()
        image = sky(positions, fluxes, (2.2, 2.2))
        for pattern, (red, blue) in {'RGGB': ((0, 0), (1, 1)), 'GBRG': ((1, 0), (0, 1))}.items():
            mosaic = image.copy()
            mosaic[red[0]::2, red[1]::2] *= 0.5
            mosaic[blue[0]::2, blue[1]::2] *= 0.7
            for stated in (pattern, 'GRBG' if pattern == 'RGGB' else 'BGGR'):  # the header may be off by a line
                values = measure.measure(mosaic, stated)[0]
                self.assertAlmostEqual(values['noise'], 15, delta=0.8)
                self.assertAlmostEqual(values['background'], 900, delta=3)
                self.assertAlmostEqual(values['fwhm'], 2.3548*2.2, delta=0.35)

    def test_transparency_follows_the_same_stars(self):
        positions, fluxes = stars()
        def turned(degrees, shift):
            z = (positions[:, 0]-350+1j*(positions[:, 1]-250))*np.exp(1j*math.radians(degrees))+complex(350, 250)+shift
            return np.c_[z.real, z.imag]
        frames = {1: sky(positions, fluxes), 2: sky(turned(0.4, 18-9j), fluxes*0.7, (2.4, 2.1), seed=2),
                  3: sky(turned(180.2, -12+7j), fluxes*0.4, level=1500, seed=3), 4: sky(positions, fluxes, seed=4)}
        lists = {i: measure.measure(image)[1] for i, image in frames.items()}
        other, light = stars(seed=77)
        lists[9] = measure.measure(sky(other, light))[1]
        found = measure.transparency(lists)
        self.assertEqual(set(found), {1, 2, 3, 4})
        for i, expected in {1: 1, 2: 0.7, 3: 0.4, 4: 1}.items():
            self.assertAlmostEqual(found[i]['value'], expected, delta=0.03)
        self.assertEqual(measure.transparency({1: []}), {})


@unittest.skipUnless(READY, 'Image dependencies not installed')
class MeasurementJobTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.images = self.root/'images'
        self.images.mkdir()
        self.catalog = Catalog(self.root/'db')
        self.catalog.add_root(self.images)
        positions, fluxes = stars()
        for n, factor in enumerate((1, 0.5, 1)):
            self.write(f'light{n}.fits', sky(positions, fluxes*factor, seed=n), minute=n)
        self.write('dark.fits', sky([], []), IMAGETYP='DARK')
        self.write('broken.fits', np.zeros((HEIGHT, WIDTH), dtype=np.float32), minute=9, FILTER='R')
        self.catalog.scan()
        self.ids = {Path(f['path']).stem: f['id'] for f in self.catalog.frames()}
        self.lights = [self.ids[f'light{n}'] for n in range(3)]
        self.job = Measurements(self.catalog)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, name, image, minute=0, **header):
        hdu = fits.PrimaryHDU(np.clip(image, 0, 65535).astype(np.uint16))
        for key, value in ({'IMAGETYP': 'LIGHT', 'OBJECT': 'M 31', 'DATE-OBS': f'2025-01-02T22:{minute:02}:00', 'EXPTIME': 60, 'FILTER': 'L', 'INSTRUME': 'Cam', 'TELESCOP': 'Scope'} | header).items():
            hdu.header[key] = value
        hdu.writeto(self.images/name, overwrite=True)

    def finish(self, job=None):
        deadline = time.monotonic()+20
        while (job or self.job).running():
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        return (job or self.job).status()

    def test_measures_stores_and_reuses(self):
        self.assertEqual(self.job.values(self.lights), {'frames': {}})
        self.assertEqual(self.job.start(self.lights)['total'], 3)
        status = self.finish()
        self.assertEqual((status['done'], status['failed'], status['error']), (3, 0, None))
        values = Measurements(Catalog(self.catalog.db)).values(self.lights)['frames']  # still there after a restart
        self.assertAlmostEqual(values[str(self.lights[1])]['transparency'], 0.5, delta=0.03)
        self.assertAlmostEqual(values[str(self.lights[0])]['noise'], 15, delta=0.6)
        self.assertEqual(self.job.start(self.lights)['total'], 0)
        self.assertEqual(self.job.start(self.lights, again=True)['total'], 3)
        self.finish()
        # Recorded metrics stay as they were.
        self.assertTrue(all(f['fwhm'] is None and f['stars'] is None for f in self.catalog.frames()))

    def test_trails_are_part_of_the_catalog(self):
        from astrovault import selection
        self.job.start(self.lights)
        self.finish()
        snapshot = self.catalog.snapshot()
        lights = [f for f in snapshot['frames'] if f['id'] in self.lights]
        self.assertEqual(len(lights), 3)
        self.assertTrue(all(f['trail'] == 0 and f['metric_meta']['trail']['unit'] == '0–10' for f in lights))
        self.assertEqual(snapshot['stats']['metrics']['trail']['count'], len(lights))
        # Thresholds on trails, and values of an older search, which do not count.
        rule = {'metric': 'trail', 'unit': '0–10', 'filter': 'L', 'value': 5, 'direction': 'max'}
        self.assertEqual(selection.classify({**lights[0], 'filter': 'L', 'trail': 6}, [rule])['reasons'], ['trail'])
        self.assertEqual(selection.classify({**lights[0], 'filter': 'L'}, [rule])['status'], 'accepted')
        with self.catalog.connect() as c:
            c.execute("UPDATE measurements SET data=json_remove(data,'$.trail_revision')")
        self.assertFalse(any('trail' in f for f in self.catalog.snapshot()['frames']))

    def test_changed_files_are_measured_again(self):
        self.job.start(self.lights)
        self.finish()
        self.write('light0.fits', sky(*stars(seed=6), seed=8), CHANGED='yes')
        path = self.images/'light0.fits'
        path.write_bytes(path.read_bytes()+b'\0'*2880)
        self.catalog.scan()
        self.assertNotIn(str(self.lights[0]), self.job.values(self.lights)['frames'])
        self.assertEqual(self.job.start(self.lights)['total'], 1)
        self.finish()

    def test_failures_and_wrong_images(self):
        with self.assertRaises(ValueError):
            self.job.start([self.ids['dark']])
        for wrong in ([], None, ['1'], [True]):
            with self.assertRaises(ValueError):
                self.job.start(wrong)
        broken, gone = self.ids['broken'], self.lights[0]
        (self.images/'light0.fits').unlink()
        self.job.start([broken, gone, self.lights[1]])
        status = self.finish()
        self.assertEqual((status['done'], status['failed']), (3, 2))
        values = self.job.values([broken, gone, self.lights[1]])['frames']
        self.assertIn('error', values[str(broken)])        # the image itself is unusable: remembered
        self.assertNotIn(str(gone), values)                # the disk may come back: tried again
        self.assertEqual(self.job.start([broken, self.lights[1]])['total'], 0)

    def test_stop_and_one_job_at_a_time(self):
        entered, go = threading.Event(), threading.Event()
        original = self.job._measure
        def slow(row, roots):
            if self.job.stop.is_set():
                return None
            entered.set()
            go.wait(10)
            return original(row, roots)
        self.job._measure = slow
        self.job.start(self.lights)
        self.assertTrue(entered.wait(5))
        with self.assertRaises(ValueError):
            self.job.start(self.lights)
        self.job.cancel()
        go.set()
        self.assertTrue(self.finish()['cancelled'])

    def wait_background(self):
        deadline = time.monotonic()+20
        while self.job.status()['background']['running']:
            self.assertLess(time.monotonic(), deadline)
            time.sleep(0.02)
        return self.job.status()['background']

    def test_background_measures_what_is_missing(self):
        self.job.start(self.lights[:1])
        self.finish()
        waiting = self.job.waiting()
        self.assertEqual(list(waiting), [self.ids['broken'], self.lights[2], self.lights[1]])  # newest first, no darks
        self.assertEqual(self.job.measure_waiting(known=waiting), {'added': 0, 'offline': 0})
        self.assertFalse(self.job.status()['background']['running'])
        self.assertEqual(self.job.measure_waiting(known={self.ids['broken'], self.lights[2]})['added'], 1)
        self.assertEqual(self.wait_background()['done'], 1)
        self.assertEqual(self.job.measure_waiting()['added'], 2)
        status = self.wait_background()
        self.assertEqual((status['done'], status['total'], status['failed'], status['error']), (2, 2, 1, None))
        self.assertEqual(self.job.waiting(), {})  # the unreadable image is remembered
        self.assertEqual(len(self.job.values(self.lights)['frames']), 3)
        with self.catalog.connect() as c:
            c.execute("UPDATE measurements SET data=json_remove(data,'$.trail_revision') WHERE frame_id=?", (self.lights[0],))
        self.assertEqual(list(self.job.waiting()), [self.lights[0]])

    def test_background_leaves_out_disconnected_disks(self):
        self.images.rename(self.root/'gone')
        self.assertEqual(self.job.measure_waiting(), {'added': 0, 'offline': 4})
        self.assertFalse(self.job.status()['background']['running'])

    def test_background_gives_way_and_stops(self):
        self.job.busy = lambda: True  # a scan is running
        self.assertEqual(self.job.measure_waiting()['added'], 4)
        self.assertEqual(self.job.measure_waiting()['added'], 0)
        time.sleep(0.2)
        status = self.job.status()['background']
        self.assertTrue(status['running'] and status['waiting'])
        self.assertEqual((status['done'], status['total']), (0, 4))
        self.job.start(self.lights[:1])  # a measurement by the user does not wait for it
        self.assertEqual(self.finish()['done'], 1)
        self.job.cancel_background()
        self.assertTrue(self.wait_background()['cancelled'])
        self.assertEqual(len(self.job.waiting()), 3)
        self.job.busy = lambda: False
        self.job.measure_waiting()
        self.assertEqual(self.wait_background()['done'], 3)

    def test_new_lights_are_measured_after_a_scan(self):
        from astrovault.__main__ import make_handler
        server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.catalog))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{server.server_port}/api/'
        def call(path, data=None):
            with urlopen(Request(base+path, data=json.dumps(data).encode() if data is not None else None, headers={'Content-Type': 'application/json'})) as response:
                return json.load(response)
        def scan():
            call('scan', {})
            deadline = time.monotonic()+20
            while call('scan')['running'] or call('measure')['background']['running']:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.05)
            return call('scan')['result'].get('measuring')
        try:
            self.write('new1.fits', sky(*stars(), seed=5), minute=20)
            self.assertIsNone(scan())  # off by default
            self.assertEqual(call('measure-waiting')['waiting'], 5)
            with self.assertRaises(HTTPError):
                call('settings', {'measure_new_lights': 'yes'})
            call('settings', {'measure_new_lights': True})
            self.write('new2.fits', sky(*stars(), seed=6), minute=21)
            self.assertEqual(scan(), 1)
            self.assertEqual(call('measure-waiting')['waiting'], 5)  # older lights wait for the button
            self.assertEqual(call('measure-all', {'all': True})['result']['added'], 5)
        finally:
            call('measure-all-cancel', {'cancel': True})
            deadline = time.monotonic()+20
            while call('measure')['background']['running']:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.05)
            server.shutdown()
            server.server_close()

    def test_http(self):
        from astrovault.__main__ import make_handler
        server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.catalog))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{server.server_port}/api/'
        def post(path, data):
            with urlopen(Request(base+path, data=json.dumps(data).encode(), headers={'Content-Type': 'application/json'})) as response:
                return json.load(response)['result']
        def status():
            with urlopen(base+'measure') as response:
                return json.load(response)
        try:
            self.assertFalse(status()['running'])
            post('measure', {'ids': self.lights})
            deadline = time.monotonic()+20
            while status()['running']:
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.05)
            self.assertEqual(len(post('measurements', {'ids': self.lights})['frames']), 3)
            with self.assertRaises(HTTPError) as error:
                post('measure', {'ids': [self.ids['dark']]})
            self.assertEqual(error.exception.code, 400)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    unittest.main()
