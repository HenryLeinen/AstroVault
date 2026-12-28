import json
import math
import os
import sqlite3
import stat
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from astrovault import platesolve, stacking
from astrovault.catalog import Catalog
from astrovault.measurements import Measurements
from astrovault.objects import Objects, key

try:
    import numpy as np
    from astropy.io import fits
    from astropy.wcs import WCS
    from astrovault import skyobjects
    READY = True
except ImportError:
    READY = False

STEP = 2/3600
WIDTH, HEIGHT = 900, 700
NAMES = {n: o for o in skyobjects.catalog()[0] for n in [o['name'], *o['aliases']]} if READY else {}


def header(ra, dec, angle=20.0, mirror=1):
    a = math.radians(angle)
    return {'CTYPE1': 'RA---TAN', 'CTYPE2': 'DEC--TAN', 'CRVAL1': ra, 'CRVAL2': dec, 'CRPIX1': 440.0, 'CRPIX2': 360.0,
            'CD1_1': -STEP*math.cos(a)*mirror, 'CD1_2': STEP*math.sin(a), 'CD2_1': STEP*math.sin(a)*mirror, 'CD2_2': STEP*math.cos(a)}


def picture(solution, shown, gradient=300, seed=3):
    """Noise, stars and a gradient, with the named objects drawn as blobs."""
    random = np.random.default_rng(seed)
    yy, xx = np.mgrid[:HEIGHT, :WIDTH]
    image = 1000+gradient*xx/WIDTH+random.normal(0, 10, (HEIGHT, WIDTH))
    for x, y, light in zip(random.uniform(0, WIDTH, 150), random.uniform(0, HEIGHT, 150), random.exponential(1500, 150)):
        part = np.s_[max(0, int(y)-9):int(y)+10, max(0, int(x)-9):int(x)+10]
        image[part] += light*np.exp(-((xx[part]-x)**2+(yy[part]-y)**2)/5)
    for o in skyobjects.field(solution, WIDTH, HEIGHT):
        if o['name'] in shown:
            radius = max(o['major']*30/skyobjects.scale(solution)/2, 2)
            image += 200*np.exp(-((xx-o['x'])**2+(yy-o['y'])**2)/(2*radius**2))
    return image.astype(np.float32)


@unittest.skipUnless(READY, 'numpy and astropy are needed')
class SkyTests(unittest.TestCase):
    def test_positions_agree_with_astropy(self):
        for values in (header(210.8, 54.35), header(10.68, 41.27, -75, -1), header(0.02, -88.5)):
            found, wcs = skyobjects.from_keywords(values), WCS(fits.Header(values))
            for x, y in ((0, 0), (899, 699), (12.5, 400)):
                ra, dec = skyobjects.to_sky(found, x, y)
                expected = wcs.all_pix2world(x, y, 0)
                self.assertAlmostEqual(dec, float(expected[1]), 7)
                self.assertAlmostEqual((ra-float(expected[0])+180) % 360-180, 0, 6)
                px, py, front = skyobjects.to_pixels(found, skyobjects.vectors([ra], [dec]))
                self.assertTrue(front[0])
                self.assertAlmostEqual(px[0], x, 5)
                self.assertAlmostEqual(py[0], y, 5)
            self.assertAlmostEqual(skyobjects.scale(found), 2, 6)

    def test_other_keyword_styles(self):
        base = {k: v for k, v in header(210.8, 54.35).items() if not k.startswith('CD')}
        rotated = skyobjects.from_keywords({**base, 'CDELT1': -STEP, 'CDELT2': STEP, 'CROTA2': 20.0})
        wcs = WCS(fits.Header({**base, 'CDELT1': -STEP, 'CDELT2': STEP, 'CROTA2': 20.0}))
        np.testing.assert_allclose(rotated['matrix'], wcs.pixel_scale_matrix, atol=1e-12)
        self.assertIsNone(skyobjects.from_keywords(base))
        self.assertIsNone(skyobjects.from_keywords({**header(1, 1), 'CTYPE1': 'GLON-TAN'}))
        self.assertIsNone(skyobjects.from_keywords({**header(1, 1), 'CD1_1': 0.0, 'CD1_2': 0.0}))
        self.assertIsNone(skyobjects.from_keywords({}))

    def test_xisf_rows_run_from_the_top(self):
        # The same image, stored upside down: every object moves to the mirrored row.
        values = {k: str(v) for k, v in header(210.8, 54.35).items()}
        up, down = skyobjects.from_keywords(values), skyobjects.from_keywords(values, HEIGHT)
        a, b = ({o['name']: o for o in skyobjects.field(s, WIDTH, HEIGHT)} for s in (up, down))
        self.assertEqual(set(a), set(b))
        self.assertIn('M 101', a)
        for name in a:
            self.assertAlmostEqual(a[name]['x'], b[name]['x'], 5)
            self.assertAlmostEqual(a[name]['y'], HEIGHT-1-b[name]['y'], 5)

    def test_pixinsight_properties_and_fit(self):
        expected = skyobjects.from_keywords(header(150, 69), HEIGHT)
        value = lambda v: {'value': np.array(v)}
        properties = {'PCL:AstrometricSolution:ReferenceCelestialCoordinates': value(expected['center']),
                      'PCL:AstrometricSolution:ReferenceImageCoordinates': value([v+0.5 for v in expected['origin']]),
                      'PCL:AstrometricSolution:LinearTransformationMatrix': value(expected['matrix']),
                      'PCL:AstrometricSolution:ProjectionSystem': {'value': 'Gnomonic'}}
        self.assertEqual(skyobjects.from_properties(properties), expected)
        self.assertIsNone(skyobjects.from_properties({**properties, 'PCL:AstrometricSolution:ProjectionSystem': {'value': 'Mercator'}}))
        self.assertIsNone(skyobjects.from_properties({}))
        points = [[x+0.5, y+0.5, *skyobjects.to_sky(expected, x, y)] for x in (0, 450, 899) for y in (0, 350, 699)]
        found, error = skyobjects.fit(points)
        self.assertLess(error, 0.01)
        for a, b in zip(skyobjects.to_sky(found, 100, 600), skyobjects.to_sky(expected, 100, 600)):
            self.assertAlmostEqual(a, b, 6)

    def test_catalog_merges_names(self):
        self.assertIs(NAMES['M 101'], NAMES['NGC 5457'])
        self.assertIs(NAMES['M 101'], NAMES['PGC 50063'])
        self.assertIs(NAMES['Sh2-155'], NAMES['C 9'])
        self.assertNotIn('M 102', NAMES)
        for n in range(1, 111):
            self.assertTrue(n == 102 or f'M {n}' in NAMES, n)

    def test_axes_follow_the_position_angle(self):
        solution = skyobjects.from_keywords(header(187.70, 12.39))
        step = skyobjects.scale(solution)
        o = {'ra': 187.70, 'dec': 12.39, 'major': 10, 'minor': 4, 'angle': 30}
        x, y, _ = skyobjects.to_pixels(solution, skyobjects.vectors([o['ra']], [o['dec']]))
        a, b = skyobjects.axes(solution, o, x[0], y[0])
        self.assertAlmostEqual(math.hypot(*a)*step/60, 5, 1)
        self.assertAlmostEqual(math.hypot(*b)*step/60, 2, 1)
        ra, dec = skyobjects.to_sky(solution, x[0]+a[0], y[0]+a[1])
        east, north = (ra-o['ra'])*math.cos(math.radians(o['dec'])), dec-o['dec']
        self.assertAlmostEqual(math.degrees(math.atan2(east, north)), 30, 0)  # from north through east
        a, b = skyobjects.axes(solution, {**o, 'angle': None}, x[0], y[0])
        self.assertAlmostEqual(math.hypot(*a), math.hypot(*b), 0)
        self.assertIsNone(skyobjects.axes(solution, {**o, 'major': None}, x[0], y[0]))

    def test_only_what_stands_out_is_visible(self):
        solution = skyobjects.from_keywords(header(187.70, 12.39))
        inside = [o['name'] for o in skyobjects.field(solution, WIDTH, HEIGHT) if o['inside'] and o['major']]
        self.assertGreater(len(inside), 8)
        states = lambda image: {o['name']: o['state'] for o in skyobjects.analyse(image, solution)}
        shown = {'M 87', 'NGC 4478', 'NGC 4476'}
        found = states(picture(solution, shown))
        for name in shown:
            self.assertEqual(found[name], 'visible', name)
        empty = [s for seed in range(3) for s in states(picture(solution, (), 2000, seed)).values()]
        self.assertLessEqual(empty.count('visible'), 2)
        self.assertGreater(empty.count('not detected'), 15)

    def test_partly_covered_and_large_objects_are_not_judged(self):
        solution = skyobjects.from_keywords(header(10.68, 42.0))  # north of the center of M 31
        found = {o['name']: o for o in skyobjects.analyse(picture(solution, ()), solution)}
        self.assertFalse(found['M 31']['inside'])
        self.assertEqual((found['M 31']['state'], found['M 31']['contrast']), ('not measured', None))
        blank = skyobjects.analyse(np.zeros((HEIGHT, WIDTH), np.float32), solution)
        self.assertEqual({o['state'] for o in blank}, {'not measured'})


class NameTests(unittest.TestCase):
    def test_spellings(self):
        for a, b in (('Messier 031', 'M31'), ('m 31', 'M 31'), ('ngc0224', 'NGC 224'), ('Sh 2-155', 'Sh2-155'), ('Sharpless 155', 'Sh2-155'),
                     ('SH2 155', 'Sh2-155'), ('Barnard 33', 'B 33'), ('Caldwell 9', 'C 9')):
            self.assertEqual(key(a), key(b), a)
        self.assertNotEqual(key('M 1'), key('M 10'))
        self.assertNotEqual(key('NGC 4486A'), key('NGC 4486'))


@unittest.skipUnless(READY, 'numpy and astropy are needed')
class IndexTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        root = Path(self.folder.name).resolve()/'archive'
        root.mkdir()
        self.root = root
        self.solution = skyobjects.from_keywords(header(187.70, 12.39))
        common = {'IMAGETYP': 'Master Light', 'EXPTIME': 300, 'FILTER': 'L', 'INSTRUME': 'Cam', 'TELESCOP': 'Scope', 'DATE-OBS': '2025-03-04T22:00:00', 'OBJECT': 'M 87'}
        self.image = picture(self.solution, {'M 87', 'NGC 4478'})
        fits.writeto(root/'solved.fits', self.image, fits.Header({**common, **header(187.70, 12.39)}))
        fits.writeto(root/'unsolved.fits', self.image, fits.Header(common))
        fits.writeto(root/'dark.fits', self.image, fits.Header({**common, 'IMAGETYP': 'Master Dark'}))
        self.catalog = Catalog(Path(self.folder.name)/'catalog.sqlite3')
        self.catalog.add_root(str(root))
        self.catalog.scan()
        self.ids = {Path(f['path']).stem: f['id'] for f in self.catalog.snapshot()['frames']}
        self.objects = Objects(self.catalog, Measurements(self.catalog))
        for name, value in (('executable', None),):
            patch = mock.patch.object(stacking, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)

    def run_job(self, *args, **options):
        self.objects.start(*args, **options)
        end = time.time()+60
        while self.objects.running():
            self.assertLess(time.time(), end)
            time.sleep(.02)
        self.assertIsNone(self.objects.job['error'])
        return self.objects.job

    def points(self):
        return [[x+0.5, y+0.5, *skyobjects.to_sky(self.solution, x, y)] for x in (0, 450, 899) for y in (0, 350, 699)]

    def test_search_store_and_query(self):
        self.assertEqual(self.objects.status()['waiting'], 2)
        job = self.run_job()
        self.assertEqual((job['total'], job['done'], job['found'], job['failed']), (2, 1, 1, 0))
        self.assertIn('PixInsight was not found', job['solver'])
        # An image that only lacks the solver keeps waiting.
        status = self.objects.status()
        self.assertEqual((status['images'], status['searched'], status['waiting'], status['unsolved']), (2, 1, 1, 0))

        for name in ('M 87', 'messier 87', 'NGC4486', 'Virgo Galaxy', 'virgo'):
            self.assertEqual([o['object'] for o in self.objects.query(name)['objects']], ['M 87'], name)
        found = self.objects.query('M 87')['objects'][0]
        self.assertEqual((found['images'], found['visible'], found['best']), (1, 1, self.ids['solved']))
        self.assertEqual(self.objects.query('M 8')['total'], 0)
        self.assertEqual([i['frame_id'] for i in self.objects.images('NGC 4478')['images']], [self.ids['solved']])
        everything = self.objects.query()
        self.assertGreater(everything['total'], 5)
        visible = {o['object'] for o in self.objects.query(state='visible', target='m87')['objects']}
        self.assertTrue({'M 87', 'NGC 4478'} <= visible)
        self.assertLess(len(visible), everything['total'])
        self.assertEqual(self.objects.query(target='M 1')['total'], 0)
        self.assertEqual({o['type'] for o in self.objects.query(kind='galaxy')['objects']}, {'galaxy'})
        image = self.objects.image(self.ids['solved'])
        self.assertAlmostEqual(image['ra'], 187.70, 1)
        self.assertEqual(len(image['objects']), everything['total'])
        self.assertEqual(self.objects.image(self.ids['unsolved']), {'searched': False, 'objects': []})
        self.assertNotIn('a', image['objects'][0])
        self.assertTrue(all('a' in o and 'b' in o for o in self.objects.image(self.ids['solved'], outlines=True)['objects']))
        # The tables are meant to be read with other programs, too.
        with sqlite3.connect(self.catalog.db) as c:
            rows = c.execute("SELECT object,target,state FROM object_sightings WHERE type='galaxy' AND object='M 87'").fetchall()
        self.assertEqual(rows, [('M 87', 'M 87', 'visible')])

    def test_repeats_only_what_changed(self):
        self.run_job()
        self.assertEqual(self.run_job([self.ids['solved']])['total'], 0)
        self.assertEqual(self.run_job([self.ids['solved']], again=True)['found'], 1)
        count = self.objects.query()['total']
        with self.catalog.connect() as c:
            c.execute('UPDATE frames SET size=size+1 WHERE id=?', (self.ids['solved'],))
        self.assertEqual(self.objects.query()['total'], 0)  # results of an older file are not shown
        self.assertFalse(self.objects.image(self.ids['solved'])['searched'])
        self.run_job()
        self.assertEqual(self.objects.query()['total'], count)

    def test_solves_positions_with_pixinsight(self):
        def solve(images, stopped, solved):
            self.assertEqual([i['id'] for i in images], [self.ids['unsolved']])
            solved(images[0]['id'], self.points(), None)
        with mock.patch.object(platesolve, 'solve', solve):
            job = self.run_job()
        self.assertEqual((job['done'], job['found'], job['solver']), (2, 2, None))
        self.assertEqual(self.objects.image(self.ids['unsolved'])['solved_by'], 'PixInsight')
        self.assertEqual(self.objects.query('M 87')['objects'][0]['visible'], 2)

    def test_unsolvable_images_are_remembered(self):
        with mock.patch.object(platesolve, 'solve', lambda images, stopped, solved: solved(images[0]['id'], None, 'no stars')):
            self.assertEqual(self.run_job()['failed'], 1)
        self.assertEqual((self.objects.status()['waiting'], self.objects.status()['unsolved']), (0, 1))
        self.assertIn('no stars', self.objects.image(self.ids['unsolved'])['error'])

    def test_offline_files_wait(self):
        (self.root/'solved.fits').unlink()
        self.assertEqual(self.run_job([self.ids['solved']])['failed'], 1)
        self.assertEqual(self.objects.status()['waiting'], 2)

    def test_rejects_other_images(self):
        with self.assertRaisesRegex(ValueError, 'Only lights'):
            self.objects.start([self.ids['dark']])
        for ids in ([], ['1'], 'all'):
            with self.assertRaises(ValueError):
                self.objects.start(ids)

    def test_ask_ai_lookup(self):
        from astrovault.assistant import Assistant
        ai = Assistant(self.catalog, None)
        ai.objects = self.objects
        self.run_job()
        found, _ = ai.run_tool('find_objects', {'object': 'NGC 4478'})
        self.assertEqual(found['images'][0]['frame_id'], self.ids['solved'])
        self.assertEqual(found['images_not_searched'], 1)
        self.assertGreater(ai.run_tool('find_objects', {'frame_id': self.ids['solved']})[0]['objects_in_image'], 5)
        self.assertFalse(ai.run_tool('find_objects', {'frame_id': self.ids['unsolved']})[0]['searched'])

    def test_http(self):
        from astrovault.__main__ import make_handler
        server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.catalog))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def call(path, data=None):
            request = Request(f'http://127.0.0.1:{server.server_port}/api/{path}', None if data is None else json.dumps(data).encode(), {'Content-Type': 'application/json'})
            with urlopen(request) as r:
                return json.load(r)
        call('objects-search', {'all': True})
        end = time.time()+60
        while call('objects-status')['running']:
            self.assertLess(time.time(), end)
            time.sleep(.05)
        self.assertEqual(call('objects?q=M87')['total'], 1)
        self.assertEqual(len(call('object-images?object=M+87')['images']), 1)
        self.assertTrue(call(f"image-objects?id={self.ids['solved']}")['searched'])
        for path, data in (('objects-search', {'again': True}), ('objects?state=odd', None)):
            with self.assertRaises(HTTPError) as caught:
                call(path, data)
            self.assertEqual(caught.exception.code, 400)
            caught.exception.close()


@unittest.skipUnless(os.name == 'posix', 'uses a shell script in place of PixInsight')
class SolverTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.star = self.folder/'gdr3sp-1.0.0-01.xpsd'
        self.star.touch()

    def program(self, body):
        path = self.folder/'pixinsight'
        path.write_text('#!/usr/bin/env python3\nimport json,sys\njob=json.load(open([a for a in sys.argv if a.startswith("-r=")][0].split(",",1)[1]))\n'
                        'def put(**s): open(job["status"],"w").write(json.dumps({"done":len(s.get("results",[])),"finished":False,"error":None,"results":[],**s}))\n'+body)
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        found = []
        with mock.patch.dict(os.environ, {'ASTROVAULT_PIXINSIGHT': str(path), 'ASTROVAULT_GAIA': str(self.folder)}):
            platesolve.solve([{'id': i, 'path': f'{i}.xisf', 'index': 0} for i in (1, 2, 3)], threading.Event(), lambda *r: found.append(r))
        return found

    def test_results_arrive_in_order(self):
        found = self.program('put(results=[{"id":i["id"],"points":[[1]]} if i["id"]!=2 else {"id":2,"error":"no stars"} for i in job["images"]],finished=True)')
        self.assertEqual(found, [(1, [[1]], None), (2, None, 'no stars'), (3, [[1]], None)])

    def test_a_crash_costs_one_image(self):
        # Ends at image 2 in the first run, and is started again for the rest.
        found = self.program('ids=[i["id"] for i in job["images"]]\nput(results=[{"id":i,"points":[[1]]} for i in ids if i!=2][:1 if 2 in ids else 9],finished=2 not in ids)')
        self.assertEqual([(i, bool(p)) for i, p, _ in found], [(1, True), (2, False), (3, True)])

    def test_problems_with_the_computer_are_not_blamed_on_images(self):
        with self.assertRaisesRegex(platesolve.Unavailable, 'cannot use'):
            self.program('put(error="PixInsight cannot use the Gaia files")')
        with self.assertRaisesRegex(platesolve.Unavailable, 'does not respond'):
            self.program('')

    def test_starts_once_more_when_pixinsight_ends_early(self):
        found = self.program('import pathlib\nfirst = pathlib.Path(__file__).with_name("first")\nif not first.exists():\n    first.touch()\n    raise SystemExit(1)\n'
                             'put(results=[{"id": i["id"], "points": [[1]]} for i in job["images"]], finished=True)')
        self.assertEqual([i for i, _, _ in found], [1, 2, 3])

    def test_finds_the_gaia_files_chosen_in_pixinsight(self):
        entry = lambda k, v: f'<v k="{k}" t="s">{v}</v>'
        settings = self.folder/'core-001-pxi.settings'
        with mock.patch.dict(os.environ):
            os.environ.pop('ASTROVAULT_GAIA', None)
            settings.write_text(entry('AstrometricIndexFilePath', self.folder/'missing.xpsd')+entry('DR3SPDatabaseFilePath00', self.star))
            self.assertEqual(platesolve.gaia(self.folder), {'files': [str(self.star)], 'release': 'DataRelease_3_SP', 'catalog': 'Gaia DR3/SP (XPSD)', 'index': ''})
            settings.write_text(entry('DR3SPDatabaseFilePath00', self.folder/'missing.xpsd'))
            self.assertIsNone(platesolve.gaia(self.folder))


if __name__ == '__main__':
    unittest.main()
