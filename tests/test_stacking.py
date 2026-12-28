import base64
import hashlib
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

from astrovault import stacking, wbpp_icon
from astrovault.catalog import Catalog
from astrovault.measurements import Measurements
from astrovault.stacking import Stacking

try:
    import numpy as np
    from astropy.io import fits
    from test_measure import HEIGHT, WIDTH, sky, stars
    from test_trails import streak
    READY = True
except ImportError:
    READY = False

# Stands in for PixInsight: reads the job and writes the files and reports that the real script would write.
FAKE = '''#!%s
import json, os, pathlib, shutil, sys, time
script, job = next(a for a in sys.argv if a.startswith('-r='))[3:].split(',')
job = json.loads(pathlib.Path(job).read_text()); work = pathlib.Path(job['work']); mode = os.environ.get('FAKE_MODE')
state = {'step': 'Working', 'done': 0, 'total': 1, 'finished': False, 'error': None, 'result': {}}
def report(): pathlib.Path(job['status']).write_text(json.dumps(state))
report()
if mode == 'hang': time.sleep(60)
if mode == 'crash': sys.exit(1)
if mode == 'error':
    state['error'] = 'Stacking failed'; pathlib.Path(job['status']+'.log').write_text('[now] *** Error: Something specific')
    report(); sys.exit(0)
if 'prepare' in job:
    (work/'registered').mkdir(exist_ok=True); lights = job['prepare']['lights']
    for l in lights:
        assert os.path.getsize(l['file']) > 0
        if not (mode == 'unregistered' and l is lights[-1]): shutil.copyfile(l['file'], work/'registered'/('%%d.xisf' %% l['id']))
    state['result']['failed'] = [lights[-1]['id']] if mode == 'unregistered' else []
else:
    import numpy as np
    from astropy.io import fits
    from xisf import XISF
    if mode == 'starless': image = np.random.default_rng(1).normal(1000, 5, (600, 800))
    else:
        lights = job['stack']['lights']; total = sum(l['weight'] for l in lights)
        image = sum(fits.getdata(work/'registered'/('%%d.xisf' %% l['id'])).astype(float)*l['weight'] for l in lights)/total
    XISF.write(job['stack']['output'], (image/65535).astype('float32')[..., None]); state['result']['rejected'] = [0.01, 0.02]
state['finished'] = True; report()
''' % sys.executable


@unittest.skipUnless(READY and os.name == 'posix', 'Image dependencies not installed')
class StackingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        self.images = self.root/'images'
        self.images.mkdir()
        self.program = self.root/'pixinsight'
        self.program.write_text(FAKE)
        self.program.chmod(0o755)
        environment = patch.dict(os.environ, {'ASTROVAULT_PIXINSIGHT': str(self.program)})
        environment.start()
        self.addCleanup(environment.stop)
        self.addCleanup(self.temp.cleanup)
        self.catalog = Catalog(self.root/'db')
        self.catalog.add_root(self.images)
        positions, fluxes = stars()
        for n, factor in enumerate((1, .5, 1, 1)):
            image = sky(positions, fluxes*factor, seed=n)
            self.write('LIGHT', f'light{n}', streak(image, (0, 100, 699, 420), 90) if n == 3 else image, n, FILTER='L')
        flat = np.full((HEIGHT, WIDTH), 20000)
        for n in range(3):
            self.write('DARK', f'dark{n}', flat*0+8192, n)                          # headers fit, the level does not
            self.write('DARK', f'plain{n}', flat*0+300, n, EXPTIME=None)              # nothing to check it by
            self.write('BIAS', f'bias{n}', flat*0+300, n, EXPTIME=0)
            self.write('FLAT', f'flat{n}', flat, n, FILTER='L', EXPTIME=1)
            self.write('FLAT', f'red{n}', flat, n, FILTER='R', EXPTIME=1)
        self.catalog.scan()
        self.ids = {Path(f['path']).stem: f['id'] for f in self.catalog.frames()}
        self.lights = sorted(self.ids[f'light{n}'] for n in range(4))
        self.measurements = Measurements(self.catalog)
        self.measurements.start(self.lights)
        self.until(self.measurements)
        self.stacks = Stacking(self.catalog, self.measurements)
        self.addCleanup(self.stacks.close)

    def write(self, kind, name, image, minute, **header):
        folder = self.images/f'{kind}-{name[:-1]}'
        folder.mkdir(exist_ok=True)
        hdu = fits.PrimaryHDU(np.clip(image, 0, 65535).astype(np.uint16))
        for key, value in ({'IMAGETYP': kind, 'OBJECT': 'M 31', 'DATE-OBS': f'2025-01-02T22:{minute:02}:00', 'EXPTIME': 60, 'INSTRUME': 'Cam',
                            'TELESCOP': 'Scope', 'GAIN': 100, 'OFFSET': 10, 'CCD-TEMP': -10, 'XBINNING': 1, 'YBINNING': 1} | header).items():
            if value is not None:
                hdu.header[key] = value
        hdu.writeto(folder/f'{name}.fits')

    def until(self, job):
        for _ in range(400):
            if not job.running():
                return job.status()
            time.sleep(.05)
        self.fail('The job did not end')

    def prepared(self):
        cal = self.stacks.calibration(self.lights)
        self.stacks.prepare(self.lights, cal['dark']['choice'], cal['flat']['choice'])
        self.assertIsNone(self.until(self.stacks)['error'])
        return self.stacks.overview(self.lights)['set']

    def digest(self):
        return {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in self.images.rglob('*') if p.is_file()}

    def test_calibration_is_checked_by_pixel_level(self):
        cal = self.stacks.calibration(self.lights)
        darks = {o['name'][:-6]: o for o in cal['dark']['options']}
        self.assertIn('above the sky', darks['dark']['problem'])
        self.assertIn('do not record', darks['plain']['problem'])
        self.assertIsNone(darks['bias']['problem'])
        self.assertEqual(cal['dark']['choice'], darks['bias']['id'])
        self.assertEqual([o['name'][:-6] for o in cal['flat']['options']], ['flat'])
        for wrong in ({'dark': darks['dark']['id']}, {'dark': self.lights[0]}, {'flat': self.ids['red0']}):
            with self.assertRaises(ValueError):
                self.stacks.prepare(self.lights, **wrong)
        self.assertIsNone(self.stacks.overview(self.lights)['set'])

    def test_assigned_frames_come_first(self):
        for n in range(3):
            self.write('BIAS', f'mine{n}', np.full((HEIGHT, WIDTH), 250), n, EXPTIME=0, INSTRUME='Cam(USB2.0)', GAIN=None, OFFSET=None)
            self.write('BIAS', f'gain{n}', np.full((HEIGHT, WIDTH), 250), n, EXPTIME=0, GAIN=200)
        self.catalog.scan()
        self.ids = {Path(f['path']).stem: f['id'] for f in self.catalog.frames()}
        names = lambda cal: {o['name'][:-6]: o for o in cal['dark']['options']}
        self.assertNotIn('mine', names(self.stacks.calibration(self.lights)))
        for light in self.lights:
            for parent in ('mine0', 'gain0'):
                self.catalog.link(light, self.ids[parent], 'calibration')
        cal = self.stacks.calibration(self.lights)
        found = names(cal)
        self.assertEqual({k for k, o in found.items() if o['assigned']}, {'mine', 'gain'})
        self.assertEqual((found['mine']['count'], found['mine']['problem'], found['mine']['note']), (3, None, 'Different camera'))
        self.assertIn('different gain', found['gain']['problem'])
        self.assertEqual(cal['dark']['choice'], found['mine']['id'])
        self.stacks.prepare(self.lights, cal['dark']['choice'], cal['flat']['choice'])
        self.assertIsNone(self.until(self.stacks)['error'])
        job = json.loads((Path(self.stacks.overview(self.lights)['set']['work'])/'job.json').read_text())['prepare']
        self.assertEqual((len(job['dark']['files']), len(job['flatDark']['files'])), (3, 3))

    def test_confirmed_camera_names_match(self):
        for n in range(3):
            self.write('BIAS', f'other{n}', np.full((HEIGHT, WIDTH), 250), n, EXPTIME=0, INSTRUME='Cam(USB2.0)')
        self.catalog.scan()
        found = lambda: {o['name'][:-6]: o for o in self.stacks.calibration(self.lights)['dark']['options']}
        self.assertNotIn('other', found())
        with self.catalog.connect() as c:
            item = c.execute("INSERT INTO equipment_items(kind,name,specs) VALUES('camera','Cam','{}')").lastrowid
            c.executemany('INSERT INTO equipment_aliases VALUES(?,?,?)', [('camera', 'Cam', item), ('camera', 'Cam(USB2.0)', item)])
        self.assertIsNone(found()['other']['problem'])
        self.assertIsNone(found()['other']['note'])

    def test_prepare_once_and_stack_selections(self):
        before = self.digest()
        ready = self.prepared()
        self.assertTrue(ready['ready'])
        work = Path(ready['work'])
        job = json.loads((work/'job.json').read_text())['prepare']
        self.assertEqual(len(job['lights']), 4)
        self.assertEqual({len(job[k]['files']) for k in ('dark', 'flat', 'flatDark')}, {3})
        scale = {l['id']: l['scale'] for l in job['lights']}
        self.assertAlmostEqual(scale[self.ids['light1']]/scale[self.ids['light0']], 2, delta=.1)
        self.assertNotEqual(job['lights'][0]['id'], self.ids['light1'])
        self.assertEqual(sorted(p.name for p in work.iterdir() if p.is_dir()), ['registered'])
        self.stacks.stack(ready['id'], self.lights, 'All')
        stack = self.until(self.stacks)['stack']
        weights = {l['id']: l['weight'] for l in json.loads((work/'job.json').read_text())['stack']['lights']}
        self.assertAlmostEqual(weights[self.ids['light1']]/weights[self.ids['light0']], .25, delta=.03)
        # The same lights again, in another order: no second run.
        again = self.stacks.stack(ready['id'], self.lights[::-1], 'Again')
        self.assertEqual((again['stack'], again['running']), (stack, False))
        found = self.stacks.overview(self.lights)['set']['stacks']
        self.assertEqual([(s['label'], s['ids'], s['exists'], s['base']) for s in found], [('All lights', self.lights, True, True)])
        with self.assertRaises(ValueError):
            self.stacks.stack(ready['id'], self.lights[:2])
        self.assertEqual(before, self.digest())
        # Other calibration frames would make the stacks incomparable.
        with self.assertRaisesRegex(ValueError, 'Start over'):
            self.stacks.prepare(self.lights, None, None)

    def test_stacks_are_measured_against_all_lights(self):
        ready = self.prepared()
        good = [i for i in self.lights if i != self.ids['light1']]
        # The stack of all lights is made first, without asking for it.
        self.stacks.stack(ready['id'], good, 'You')
        job = self.until(self.stacks)
        self.assertIsNone(job['error'])
        mine, base = self.stacks.overview(self.lights)['set']['stacks']
        self.assertEqual((mine['id'], mine['label'], mine['base'], base['label'], base['base']), (job['stack'], 'You', False, 'All lights', True))
        self.assertEqual((base['quality']['snr'], base['quality']['size']), (1, 1))
        # Three equal lights without the hazy one: brighter stars, but fewer frames against the noise.
        self.assertAlmostEqual(mine['quality']['size'], 1, delta=.03)
        self.assertGreater(mine['quality']['stars'], 20)
        self.assertNotIn('shapes', json.dumps(mine))
        with self.assertRaisesRegex(ValueError, 'removed last'):
            self.stacks.remove(ready['id'], 'stack', base['id'])
        # Results of an older method are measured again, without the registered lights.
        self.stacks.remove(ready['id'], 'working')
        with patch.object(stacking.measure, 'REVISION', 99):
            self.assertEqual({(s['measured'], s['quality']) for s in self.stacks.overview(self.lights)['set']['stacks']}, {(False, None)})
            self.stacks.measure(ready['id'])
            self.assertIsNone(self.until(self.stacks)['error'])
            again = self.stacks.overview(self.lights)['set']['stacks'][0]
        self.assertEqual((again['id'], again['quality']), (mine['id'], mine['quality']))
        # The score stays when the file is gone; stacking again replaces it.
        Path(mine['path']).unlink()
        self.assertTrue(self.stacks.overview(self.lights)['set']['stacks'][0]['exists'] is False)
        self.stacks.prepare(self.lights, *(ready['calibration'][k]['id'] for k in ('dark', 'flat')))
        self.until(self.stacks)
        self.stacks.stack(ready['id'], good, 'You')
        self.until(self.stacks)
        self.assertEqual([(s['label'], s['exists']) for s in self.stacks.overview(self.lights)['set']['stacks']], [('You', True), ('All lights', True)])

    def test_stacks_from_before_the_leaderboard(self):
        ready = self.prepared()
        self.stacks.stack(ready['id'], self.lights[:3], 'You')
        self.until(self.stacks)
        with self.catalog.connect() as c:
            for r in c.execute('SELECT id,data FROM stack_results').fetchall():
                data = json.loads(r['data'])
                if data['ids'] == self.lights:
                    c.execute('DELETE FROM stack_results WHERE id=?', (r['id'],))
                else:
                    c.execute('UPDATE stack_results SET data=? WHERE id=?', (json.dumps({k: v for k, v in data.items() if k != 'measured'}), r['id']))
        old = self.stacks.overview(self.lights)['set']['stacks']
        self.assertEqual([(s['base'], s['measured'], s['quality']) for s in old], [(False, False, None)])
        self.stacks.stack(ready['id'], self.lights)
        self.until(self.stacks)
        now = self.stacks.overview(self.lights)['set']['stacks']
        self.assertEqual({s['label'] for s in now}, {'You', 'All lights'})
        self.assertTrue(all(s['quality'] for s in now))

    def test_trails_are_looked_for_in_the_stacks(self):
        values, marked = self.measurements.values(self.lights)['frames'], self.ids['light3']
        self.assertEqual([len(values[str(self.ids[f'light{n}'])]['trails']) for n in range(4)], [0, 0, 0, 1])
        self.assertGreater(values[str(marked)]['trail'], 3)
        ready = self.prepared()
        self.stacks.stack(ready['id'], [i for i in self.lights if i != marked], 'You')
        self.until(self.stacks)
        mine, base = self.stacks.overview(self.lights)['set']['stacks']
        self.assertEqual((mine['trails'], [t['light'] for t in base['trails']], base['current']), ([], [marked], True))
        # Values of an older version stay; only the search for trails is made up for.
        with patch.object(stacking.trails, 'REVISION', 99):
            old = self.measurements.values(self.lights)['frames'][str(marked)]
            self.assertNotIn('trail', old)
            self.assertIn('fwhm', old)
            now = self.stacks.overview(self.lights)['set']['stacks'][1]
            self.assertEqual((now['current'], now['quality']['snr']), (False, 1))
            self.assertEqual(self.measurements.start(self.lights)['total'], 4)
            self.until(self.measurements)
            self.assertEqual(self.measurements.start(self.lights)['total'], 0)
            self.stacks.measure(ready['id'])
            self.until(self.stacks)
            self.assertTrue(all(s['current'] for s in self.stacks.overview(self.lights)['set']['stacks']))

    def test_stacks_with_older_settings_are_made_again(self):
        ready, some = self.prepared(), self.lights[:3]
        self.stacks.stack(ready['id'], some, 'You')
        self.until(self.stacks)
        old = self.stacks.overview(self.lights)['set']['stacks']
        self.assertEqual({s['older'] for s in old}, {False})
        with self.assertRaisesRegex(ValueError, 'current settings'):
            self.stacks.renew(ready['id'])
        with patch.object(stacking, 'SETTINGS', 99):
            self.assertEqual({s['older'] for s in self.stacks.overview(self.lights)['set']['stacks']}, {True})
            self.stacks.renew(ready['id'])
            self.assertIsNone(self.until(self.stacks)['error'])
            new = self.stacks.overview(self.lights)['set']['stacks']
            self.assertEqual([(s['label'], s['ids'], s['older'], s['current']) for s in new], [('You', some, False, True), ('All lights', self.lights, False, True)])
            self.assertFalse(any(Path(s['path']).exists() for s in old))
            self.assertTrue(self.stacks.stack(ready['id'], some)['known'])

    def test_a_stack_without_stars(self):
        ready = self.prepared()
        with patch.dict(os.environ, {'FAKE_MODE': 'starless'}):
            self.stacks.stack(ready['id'], self.lights)
            self.assertIsNone(self.until(self.stacks)['error'])
        only = self.stacks.overview(self.lights)['set']['stacks'][0]
        self.assertEqual((only['measured'], only['quality'], only['problem']), (True, None, None))

    def test_removing_files(self):
        ready = self.prepared()
        work = Path(ready['work'])
        self.stacks.stack(ready['id'], self.lights)
        stack = Path(self.stacks.overview(self.lights)['set']['stacks'][0]['path']) if not self.until(self.stacks)['error'] else None
        self.stacks.remove(ready['id'], 'working')
        self.assertFalse((work/'registered').exists())
        self.assertTrue(stack.is_file())
        with self.assertRaisesRegex(ValueError, 'Prepare them again'):
            self.stacks.stack(ready['id'], self.lights[:3])
        self.stacks.prepare(self.lights, *(self.stacks.overview(self.lights)['set']['calibration'][k]['id'] for k in ('dark', 'flat')))
        self.assertIsNone(self.until(self.stacks)['error'])
        # A folder that lost its marker is not touched.
        marker = (work/stacking.MARKER).read_text()
        (work/stacking.MARKER).unlink()
        with self.assertRaisesRegex(ValueError, 'not made by AstroVault'):
            self.stacks.remove(ready['id'], 'all')
        self.assertTrue(stack.is_file())
        (work/stacking.MARKER).write_text(marker)
        self.stacks.remove(ready['id'], 'all')
        self.assertFalse(work.exists())
        self.assertIsNone(self.stacks.overview(self.lights)['set'])

    def exported(self, *args):
        """The export with the groups that WBPP would read from it."""
        out = self.stacks.export(*args)
        tree = ElementTree.fromstring(out['content'].encode())
        cells = [c.text for c in tree.iter('{http://www.pixinsight.com/xpsm}td')]
        groups = json.loads(base64.b64decode(dict(zip(cells[::2], cells[1::2]))['groups']))
        return out, {g['imageType']: sorted(Path(f['filePath']).stem for f in g['fileItems']) for g in groups}, tree

    def test_export_for_wbpp(self):
        BIAS, DARK, FLAT, LIGHT = 1, 2, 3, 4
        first = lambda name: min(self.ids[f'{name}{n}'] for n in range(3))  # names the whole set
        use = [self.ids['light2'], self.ids['light0']]
        with patch.dict(os.environ, {'ASTROVAULT_PIXINSIGHT': str(self.root/'nowhere')}):
            out, groups, tree = self.exported(self.lights, use)
        self.assertEqual(out['name'], 'M 31 2025-01-02 L 2 lights.xpsm')
        self.assertEqual((out['lights'], out['files']), (2, 8))
        # Only the selection, with the fitting bias frames (the darks do not fit). WBPP would subtract the flat darks from the lights.
        self.assertEqual(len(out['left_out']), 1)
        self.assertIn('bias frames for the flats', out['left_out'][0])
        self.assertEqual(groups, {LIGHT: ['light0', 'light2'], BIAS: ['bias0', 'bias1', 'bias2'], FLAT: ['flat0', 'flat1', 'flat2']})
        self.assertEqual((out['calibration']['dark']['kind'], out['calibration']['flat']['count']), ('BIAS', 3))
        self.assertEqual(tree[1].get('instance'), tree[0].get('id'))
        self.assertRegex(tree[1].get('id'), r'^[A-Za-z_][A-Za-z0-9_]*$')
        self.assertEqual(self.exported(self.lights, use, False)[1], {LIGHT: ['light0', 'light2']})
        # The calibration frames that the user picked on the page.
        out, groups, _ = self.exported(self.lights, use, True, {'dark': first('bias'), 'flat': None})
        self.assertEqual((set(groups), out['calibration']['flat']), ({LIGHT, BIAS}, None))
        out, groups, _ = self.exported(self.lights, use, True, {'dark': first('dark'), 'flat': None})
        self.assertEqual((set(groups), len(out['left_out'])), ({LIGHT}, 1))
        # With darks of the right exposure for the lights, the flat darks can come along.
        with patch.object(self.stacks, '_level', lambda f: 20000 if f['kind'] == 'FLAT' else 300):
            out, groups, _ = self.exported(self.lights, use, True, {'dark': first('dark'), 'flat': first('flat')})
        self.assertEqual((len(groups[DARK]), len(groups[FLAT]), out['left_out']), (6, 3, []))
        # Those of the test stacks win.
        self.stacks.prepare(self.lights, None, first('flat'))
        self.assertIsNone(self.until(self.stacks)['error'])
        self.assertIsNone(self.exported(self.lights, use, True, {'dark': first('bias'), 'flat': None})[0]['calibration']['dark'])
        for wrong in ([], None, [self.ids['dark0']], [10**9]):
            with self.assertRaises(ValueError):
                self.stacks.export(self.lights, wrong)
        (self.images/'LIGHT-light'/'light0.fits').unlink()
        with self.assertRaisesRegex(ValueError, 'cannot be reached'):
            self.stacks.export(self.lights, use)

    def test_icon_text(self):
        text = wbpp_icon.icon('47 Tuc & <Ü>', [('LIGHT', '/a/Ü & "x".fits'), ('DARKFLAT', '/b'), ('LIGHT', '/a/Ü & "x".fits')], 'a & b\x01 <c>')
        tree = ElementTree.fromstring(text.encode())
        self.assertEqual(tree[1].get('id'), '_47_Tuc')
        groups = json.loads(base64.b64decode([c.text for c in tree.iter('{http://www.pixinsight.com/xpsm}td')][3]))
        self.assertEqual([(g['imageType'], [f['filePath'] for f in g['fileItems']]) for g in groups], [(2, ['/b']), (4, ['/a/Ü & "x".fits'])])

    def test_failures(self):
        with patch.dict(os.environ, {'FAKE_MODE': 'unregistered'}):
            ready = self.prepared()
        self.assertEqual((len(ready['failed']), len(ready['lights'])), (1, 3))
        for mode, message in (('error', 'Stacking failed: Something specific'), ('crash', 'ended unexpectedly')):
            with patch.dict(os.environ, {'FAKE_MODE': mode}):
                self.stacks.stack(ready['id'], self.lights)
                self.assertIn(message, self.until(self.stacks)['error'])
        with patch.dict(os.environ, {'FAKE_MODE': 'hang'}):
            self.stacks.stack(ready['id'], self.lights)
            with self.assertRaisesRegex(ValueError, 'already working'):
                self.stacks.stack(ready['id'], self.lights)
            with self.assertRaises(ValueError):
                self.stacks.remove(ready['id'], 'all')
            while not self.stacks.process:
                time.sleep(.01)
            process = self.stacks.process
            self.stacks.cancel()
            job = self.until(self.stacks)
            self.assertEqual((job['cancelled'], job['error']), (True, None))
            self.assertIsNotNone(process.poll())
        self.assertEqual(self.stacks.overview(self.lights)['set']['stacks'], [])
        with patch.dict(os.environ, {'ASTROVAULT_PIXINSIGHT': str(self.root/'nowhere')}):
            self.assertFalse(self.stacks.overview(self.lights)['pixinsight'])
            with self.assertRaisesRegex(ValueError, 'not found'):
                self.stacks.stack(ready['id'], self.lights)

    def test_working_folder(self):
        for wrong in ('', None, str(self.root/'missing'), str(self.images), str(self.images/'LIGHT-light')):
            with self.assertRaises(ValueError):
                self.stacks.set_folder(wrong)
        other = self.root/'other'
        other.mkdir()
        self.stacks.set_folder(str(other))
        self.assertTrue(Path(self.prepared()['work']).is_relative_to(other))
        for wrong in ([], None, ['1'], [self.ids['dark0']], [10**9]):
            with self.assertRaises(ValueError):
                self.stacks.calibration(wrong)


if __name__ == '__main__':
    unittest.main()
