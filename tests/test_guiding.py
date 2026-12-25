import json
import tempfile
import threading
import unittest
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from astrovault import guiding
from astrovault.__main__ import make_handler
from astrovault.catalog import Catalog
from test_catalog import fits


def block(begin, end, profile, camera='G3M2210M', focal='120', last=600):
    return '\n'.join([f'Guiding Begins at {begin}', f'Equipment Profile = {profile}', 'Dither = both axes, Dither scale = 1.000',
                      f'Pixel scale = 6.88 arc-sec/px, Binning = 1, Focal length = {focal} mm',
                      f'Camera = {camera}, gain = 0, full size = 1920 x 1080, pixel size = 4.0 µm', 'Frame,Time,mount,dx,dy',
                      '1,1.500,"Mount",0.1,0.1', f'2,{last},"Mount",0.1,0.1'] + ([f'Guiding Ends at {end}'] if end else []) + ['', ''])


def write(folder, *blocks, name='PHD2_GuideLog_2026-10-30_200000.txt'):
    folder.mkdir(exist_ok=True)
    path = folder / name
    path.write_text('PHD2 version 2.6.13 [Windows], Log version 2.5. Log enabled at 2026-10-30 20:00:00\n\n' + ''.join(blocks), encoding='utf-8')
    return path


class ParseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_sessions_with_and_without_an_end_line(self):
        path = write(self.root, 'Calibration Begins at 2026-10-30 20:01:00\nEquipment Profile = Ignored\n',
                     block('2026-10-30 21:00:00', None, 'Mini', last=600), block('2026-10-30 22:00:00', '2026-10-30 23:00:00', 'Mini', 'ZWO, x', '0'))
        self.assertEqual(guiding.parse(path), [
            {'begin': '2026-10-30 21:00:00', 'end': '2026-10-30 21:10:00', 'profile': 'Mini', 'camera': 'G3M2210M', 'focal': 120.0},
            {'begin': '2026-10-30 22:00:00', 'end': '2026-10-30 23:00:00', 'profile': 'Mini', 'camera': 'ZWO', 'focal': None}])

    def test_only_guide_logs_count(self):
        self.assertTrue(guiding.is_log('/x/PHD2_GuideLog_2026-10-30_200000.txt'))
        self.assertFalse(guiding.is_log('/x/PHD2_DebugLog_2026-10-30_200000.txt'))

    def test_off_axis_by_name_or_focal_length(self):
        self.assertTrue(guiding.off_axis('NewtonianOAG', None, None))
        self.assertTrue(guiding.off_axis('QHY on Newton', 1000, 1011.5))
        self.assertFalse(guiding.off_axis('Mini', 120, 1000))
        self.assertFalse(guiding.off_axis('Mini', 120, None))

    def timeline(self, *sessions):
        return guiding.Timeline([[{'begin': b, 'end': e, 'profile': p, 'camera': 'C', 'focal': f} for b, e, p, f in sessions]])

    def test_longest_overlap_wins_but_simultaneous_setups_stay_unknown(self):
        at = lambda t, start, end, focal=None: (t.at(datetime.fromisoformat(start), datetime.fromisoformat(end), focal) or [None])[0]
        after = self.timeline(('2026-10-30 20:00:00', '2026-10-30 21:00:00', 'A', 120.0), ('2026-10-30 21:01:00', '2026-10-30 22:00:00', 'B', 250.0))
        self.assertEqual(at(after, '2026-10-30 20:58:00', '2026-10-30 21:08:00'), 'B')
        self.assertIsNone(at(after, '2026-10-30 22:00:00', '2026-10-30 22:05:00'))
        both = self.timeline(('2026-10-30 20:00:00', '2026-10-30 22:00:00', 'A', 120.0), ('2026-10-30 20:30:00', '2026-10-30 22:00:00', 'X OAG', 480.0))
        self.assertIsNone(at(both, '2026-10-30 21:00:00', '2026-10-30 21:05:00', 480))
        self.assertEqual(at(both, '2026-10-30 21:00:00', '2026-10-30 21:05:00', 1000), 'A')


class CatalogTests(unittest.TestCase):
    # DATE-OBS is UTC; Europe/Berlin was UTC+1 on these nights, so 23:00 UTC is 00:00 local time.
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.images, self.logs = self.root / 'images', self.root / 'logs'
        self.images.mkdir()
        self.cat = Catalog(self.root / 'db.sqlite')
        self.cat.add_root(self.images)

    def tearDown(self):
        self.temp.cleanup()

    def light(self, name, observed, **values):
        return fits(self.images / name, **({'DATE-OBS': observed, 'FOCALLEN': 1000} | values))

    def guides(self):
        return {Path(f['path']).name: (f['guide_profile'], f['guide_match']) for f in self.cat.frames()}

    def configurations(self):
        return {g['components']['guide_scope']: g for g in self.cat.equipment()['suggestions']}

    def two_scopes(self):
        self.light('a.fits', '2026-10-30T23:00:00')
        self.light('b.fits', '2026-10-31T23:00:00')
        self.light('c.fits', '2026-11-01T23:00:00')
        write(self.logs, block('2026-10-30 23:50:00', '2026-10-31 01:00:00', 'ASI Guidescope', 'ASI120'),
              block('2026-10-31 23:50:00', '2026-11-01 01:00:00', 'Touptek Miniscope'), block('2026-11-01 23:50:00', '2026-11-02 01:00:00', 'Newton OAG', focal='1000'))

    def test_folder_outside_the_archive_is_read_at_once_and_can_be_removed(self):
        self.two_scopes()
        self.light('later.fits', '2026-10-31T02:00:00')
        self.light('other.fits', '2026-10-31T02:00:00', INSTRUME='Camera B')
        self.light('dark.fits', '2026-10-30T23:00:00', IMAGETYP='DARK')
        self.cat.scan()
        with self.assertRaises(ValueError):
            self.cat.add_guide_log_folder(self.images)
        with self.assertRaisesRegex(ValueError, 'whole filesystem'):
            self.cat.add_guide_log_folder('/')
        result = self.cat.add_guide_log_folder(self.logs)
        self.assertEqual((result['logs'], result['matched'], result['same_night'], result['errors']), (1, 3, 1, []))
        self.assertEqual(self.guides(), {'a.fits': ('ASI Guidescope', 'time'), 'b.fits': ('Touptek Miniscope', 'time'), 'c.fits': ('Newton OAG', 'time'),
                                         'later.fits': ('ASI Guidescope', 'night'), 'other.fits': (None, None), 'dark.fits': (None, None)})
        self.cat.remove_guide_log_folder(str(self.logs))
        self.assertEqual({v for v in self.guides().values()}, {(None, None)})
        self.assertEqual(self.cat.guide_logs(), {'folders': [], 'logs': 0})

    def test_scan_finds_logs_in_archive_folders_and_follows_changes(self):
        self.light('a.fits', '2026-10-30T23:00:00')
        path = write(self.images, block('2026-10-30 23:50:00', '2026-10-31 01:00:00', 'Mini'))
        self.assertEqual(self.cat.scan()['guiding']['matched'], 1)
        write(self.images, block('2026-10-30 23:50:00', '2026-10-31 01:00:00', 'Other scope'))
        self.cat.scan()
        self.assertEqual(self.guides()['a.fits'][0], 'Other scope')
        path.unlink()
        self.cat.scan()
        self.assertIsNone(self.guides()['a.fits'][0])

    def test_offline_log_folder_keeps_its_matches(self):
        self.two_scopes()
        self.cat.scan()
        self.cat.add_guide_log_folder(self.logs)
        self.logs.rename(self.root / 'unplugged')
        self.assertEqual(self.cat.scan()['guiding']['matched'], 3)

    def test_header_wins_over_the_log(self):
        self.light('a.fits', '2026-10-30T23:00:00', GUIDECAM='Header camera')
        write(self.images, block('2026-10-30 23:50:00', '2026-10-31 01:00:00', 'Mini'))
        self.cat.scan()
        self.assertEqual(self.configurations()['Mini']['components']['guide_camera'], 'Header camera')

    def test_review_merges_profiles_of_one_scope(self):
        self.two_scopes()
        self.cat.scan()
        self.cat.add_guide_log_folder(self.logs)
        review = self.cat.equipment_review()
        reported = {r['name']: r for r in review['reported'] if r['kind'] == 'guide_scope'}
        self.assertEqual({n: r['evidence'] for n, r in reported.items()}, {'ASI Guidescope': {'focal': 120, 'oag': False}, 'Touptek Miniscope': {'focal': 120, 'oag': False},
                                                                           'Newton OAG': {'focal': 1000, 'oag': True}})
        self.assertEqual(reported['ASI Guidescope']['keys'], {guiding.KEY: 1})
        suggestion, = [g for g in review['suggestions'] if g['kind'] == 'guide_scope']
        self.assertEqual((suggestion['names'], suggestion['strength'], suggestion['label']), (['ASI Guidescope', 'Touptek Miniscope'], 'likely', None))
        self.cat.review_equipment({'action': 'confirm', 'kind': 'guide_scope', 'names': suggestion['names'], 'label': 'Mini 30'})
        self.cat.review_equipment({'action': 'confirm', 'kind': 'guide_scope', 'names': ['Newton OAG'], 'label': 'My OAG'})
        items = {i['name']: i for i in self.cat.equipment_review()['items']}
        self.assertEqual(items['Mini 30']['specs']['focal_length_mm']['source'], 'log')
        self.assertNotIn('focal_length_mm', items['My OAG']['specs'])
        self.assertEqual(sorted(g['components']['guide_scope'] for g in self.cat.equipment()['suggestions']), ['Mini 30', 'Mini 30', 'My OAG'])
        self.assertEqual({s['night']: s['guiding'] for s in self.cat.snapshot()['sessions']},
                         {'2026-10-30': ['Mini 30 / ASI120'], '2026-10-31': ['Mini 30 / G3M2210M'], '2026-11-01': ['My OAG / G3M2210M']})

    def test_off_axis_profiles_are_suggested_together(self):
        self.light('a.fits', '2026-10-30T23:00:00')
        self.light('b.fits', '2026-10-31T23:00:00', FOCALLEN=480)
        write(self.images, block('2026-10-30 23:50:00', '2026-10-31 01:00:00', 'QHY on Newton', focal='1000'),
              block('2026-10-31 23:50:00', '2026-11-01 01:00:00', 'QHY OAG', focal='480'))
        self.cat.scan()
        suggestion, = [g for g in self.cat.equipment_review()['suggestions'] if g['kind'] == 'guide_scope']
        self.assertEqual((suggestion['strength'], suggestion['label']), ('possible', guiding.OAG_NAME))

    def test_default_trains_carry_over_unless_they_name_other_guide_equipment(self):
        for guide, carried in (('', {'ASI Guidescope', 'Touptek Miniscope', 'Newton OAG'}), ('ASI Guidescope', {'ASI Guidescope'})):
            with self.subTest(guide=guide):
                self.tearDown()
                self.setUp()
                self.two_scopes()
                self.cat.scan()
                before, = self.cat.equipment()['suggestions']
                train = self.cat.add_train({'name': 'T', 'telescope': 'Newton', 'camera': 'Camera A', 'guide_scope': guide})
                self.cat.set_train_default({'signature': before['signature'], 'train_id': train})
                self.cat.add_guide_log_folder(self.logs)
                self.assertEqual({k for k, g in self.configurations().items() if g['default_train_id'] == train}, carried)

    def test_removed_default_does_not_come_back(self):
        self.two_scopes()
        self.cat.scan()
        train = self.cat.add_train({'name': 'T', 'telescope': 'Newton', 'camera': 'Camera A'})
        self.cat.set_train_default({'signature': self.cat.equipment()['suggestions'][0]['signature'], 'train_id': train})
        self.cat.add_guide_log_folder(self.logs)
        self.cat.set_train_default({'signature': self.configurations()['Newton OAG']['signature'], 'train_id': None})
        self.light('d.fits', '2026-11-01T23:10:00')
        self.cat.scan()
        self.assertIsNone(self.configurations()['Newton OAG']['default_train_id'])
        self.assertEqual(len(self.configurations()['Newton OAG']['frame_ids']), 2)

    def test_train_without_guide_equipment_fits_and_another_scope_conflicts(self):
        self.two_scopes()
        self.cat.scan()
        self.cat.add_guide_log_folder(self.logs)
        key = self.configurations()['Newton OAG']['signature']
        base = {'telescope': 'Newton', 'camera': 'Camera A'}
        self.cat.set_train_default({'signature': key, 'train_id': self.cat.add_train({'name': 'open'} | base)})
        with self.assertRaisesRegex(ValueError, 'guide_scope'):
            self.cat.set_train_default({'signature': key, 'train_id': self.cat.add_train({'name': 'other', 'guide_scope': 'ASI Guidescope'} | base)})

    def test_http(self):
        self.two_scopes()
        self.cat.scan()
        server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.cat))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{server.server_port}'
        post = lambda path, data: json.load(urlopen(Request(base + path, json.dumps(data).encode(), {'Content-Type': 'application/json', 'Origin': base})))['result']
        try:
            self.assertEqual(post('/api/guide-log-folders', {'path': str(self.logs)})['matched'], 3)
            self.assertEqual(json.load(urlopen(base + '/api/catalog'))['guide_logs'], {'folders': [str(self.logs)], 'logs': 1})
            self.assertEqual(post('/api/guide-log-folder-remove', {'path': str(self.logs)})['matched'], 0)
            with self.assertRaises(HTTPError) as error:
                post('/api/guide-log-folders', {'path': str(self.root / 'missing')})
            self.assertEqual(error.exception.code, 400)
            error.exception.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    unittest.main()
