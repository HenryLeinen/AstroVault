import json
import struct
import tempfile
import unittest
from pathlib import Path
from astrovault.catalog import Catalog
from astrovault.calibration import classify_light, raw_stem
from astrovault.coordinates import position, separation, suggest, centre
from astrovault.wbpp import PathIndex, is_log, parse
from test_catalog import fits


def xisf(path, extra_images=(), **headers):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {'IMAGETYP': 'LIGHT', 'OBJECT': 'M 31', 'DATE-OBS': '2026-10-30T23:00:00', 'EXPTIME': 300,
            'INSTRUME': 'Camera A', 'TELESCOP': 'Newton', 'FILTER': 'Ha', 'GAIN': 100, 'OFFSET': 20,
            'XBINNING': 1, 'YBINNING': 1, 'CCD-TEMP': -10, 'READMODE': 'Mode 1'} | headers
    keywords = ''.join(f'<FITSKeyword name="{k}" value="{v}" comment=""/>' for k, v in data.items() if v is not None)
    xml = ('<?xml version="1.0"?><xisf version="1.0" xmlns="http://www.pixinsight.com/xisf">'
           f'<Image id="integration" geometry="2:2:1" sampleFormat="Float32" location="attachment:4096:16">{keywords}</Image>'
           + ''.join(f'<Image id="{name}" geometry="2:2:1" sampleFormat="UInt8" location="attachment:4096:4"/>' for name in extra_images)
           + '</xisf>').encode()
    path.write_bytes(b'XISF0100' + struct.pack('<I', len(xml)) + b'\0' * 4 + xml)
    return path


def light(root, rel, minute, **headers):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    return fits(path, **{'DATE-OBS': f'2026-10-30T21:{minute:02}:00'} | headers)


class CoordinateTests(unittest.TestCase):
    def test_header_positions(self):
        self.assertAlmostEqual(position({'RA': 10.68, 'DEC': 41.27})['ra'], 10.68)
        p = position({'OBJCTRA': '00 42 44', 'OBJCTDEC': '-41 16 08'})
        self.assertAlmostEqual(p['ra'], 10.6833, places=3)
        self.assertAlmostEqual(p['dec'], -41.2689, places=3)
        self.assertEqual(position({'CTYPE1': 'RA---TAN', 'CTYPE2': 'DEC--TAN', 'CRVAL1': '83.8', 'CRVAL2': '-5.4'})['source'], 'WCS reference')
        self.assertEqual(position({'Observation:Center:RA': '83.8', 'Observation:Center:Dec': '-5.4', 'RA': 1, 'DEC': 1})['ra'], 83.8)
        for bad in ({'RA': 'x', 'DEC': 1}, {'RA': 10, 'DEC': 95}, {'OBJCTRA': '00 99 00', 'OBJCTDEC': '1'}, {}):
            self.assertIsNone(position(bad))

    def test_separation_wraps_and_suggestions_need_a_clear_winner(self):
        self.assertAlmostEqual(separation({'ra': 359.9, 'dec': 0}, {'ra': 0.1, 'dec': 0}), 0.2, places=6)
        self.assertAlmostEqual(centre([{'ra': 359.9, 'dec': 0}, {'ra': 0.1, 'dec': 0}, {'ra': 0.0, 'dec': 0}])['ra'] % 360, 0, places=6)
        refs = {'M 31': {'ra': 10.68, 'dec': 41.27}, 'M 110': {'ra': 10.09, 'dec': 41.69}, 'M 42': {'ra': 83.8, 'dec': -5.4}}
        self.assertEqual(suggest({'ra': 83.9, 'dec': -5.3}, refs, 1.0)[0], 'M 42')
        name, _, near = suggest({'ra': 10.4, 'dec': 41.5}, refs, 1.0)
        self.assertIsNone(name)
        self.assertEqual({n['target'] for n in near}, {'M 31', 'M 110'})
        self.assertEqual(suggest({'ra': 10.66, 'dec': 41.27}, refs, 1.0)[0], 'M 31')
        self.assertEqual(suggest({'ra': 200, 'dec': 10}, refs, 1.0), (None, None, []))


class ClassificationTests(unittest.TestCase):
    def test_intermediate_and_processed_stages(self):
        def stage(name, kind='LIGHT', initial='RAW', **h):
            return classify_light(Path('/a') / name, h, kind, initial)[0]
        self.assertEqual(stage('WBPP/registered/L/M31_0001_c_cc_r.xisf'), 'INTERMEDIATE')
        self.assertEqual(stage('WBPP/calibrated/M31_0001_c.fits'), 'INTERMEDIATE')
        self.assertEqual(stage('Night/M31_0001_c_r.xisf'), 'INTERMEDIATE')
        self.assertEqual(stage('Night/LIGHT/M31_0001.xisf'), 'RAW')
        self.assertEqual(stage('Night/LIGHT/M31_0001_r.xisf', AVSTAGE='RAW'), 'RAW')
        self.assertEqual(stage('processed/final.xisf', kind='UNKNOWN'), 'PROCESSED')
        self.assertEqual(stage('processed/final.fits', kind='UNKNOWN'), 'RAW')
        self.assertEqual(stage('processed/M31_stretched.xisf', initial='MASTER'), 'PROCESSED')
        self.assertEqual(stage('processing/WBPP/master/masterLight_FILTER-L.xisf', initial='MASTER'), 'MASTER')
        self.assertEqual(raw_stem('M31_2026_0001_c_cc_d_r'), 'M31_2026_0001')


class LogTests(unittest.TestCase):
    def test_parse_and_resolve_paths_from_another_machine(self):
        with tempfile.TemporaryDirectory() as temp:
            log = Path(temp) / '20261101.log'
            log.write_text('[2026-11-01 10:00:00] Weighted Batch Preprocessing Script v2.8.4\n'
                           '[2026-11-01 10:00:01]   D:\\Astro Data\\M31\\N1\\LIGHT\\a.fits\n'
                           '[2026-11-01 10:00:02] Image rejected: D:\\Astro Data\\M31\\N1\\LIGHT\\b.fits\n'
                           '[2026-11-01 10:00:03] /home/x/WBPP/registered/c_c_cc_r.xisf and D:\\Astro Data\\M31\\N1\\LIGHT\\a.fits\n')
            other = Path(temp) / 'nina.log'
            other.write_text('N.I.N.A. sequence log')
            self.assertTrue(is_log(log))
            self.assertFalse(is_log(other))
            data = parse(log)
            self.assertEqual(data['version'], '2.8.4')
            self.assertEqual([(Path(r['path'].replace('\\', '/')).name, r['excluded'], r['mentions']) for r in data['references']],
                             [('a.fits', False, 2), ('b.fits', True, 1), ('c_c_cc_r.xisf', False, 1)])
        frames = [{'id': 1, 'path': '/archive/M31/N1/LIGHT/a.fits', 'stage': 'RAW'},
                  {'id': 2, 'path': '/archive/M42/N1/LIGHT/a.fits', 'stage': 'RAW'},
                  {'id': 3, 'path': '/archive/M31/N2/c.fits', 'stage': 'RAW'},
                  {'id': 4, 'path': '/archive/x/dup.fits', 'stage': 'RAW'}, {'id': 5, 'path': '/archive/y/dup.fits', 'stage': 'RAW'}]
        index = PathIndex(frames)
        self.assertEqual([f['id'] for f in index.resolve('D:\\Astro Data\\M31\\N1\\LIGHT\\a.fits')[0]], [1])
        self.assertEqual(index.resolve('D:\\elsewhere\\dup.fits'), ([], 'ambiguous'))
        self.assertEqual([f['id'] for f in index.resolve('/home/x/WBPP/registered/c_c_cc_r.xisf')[0]], [3])
        self.assertEqual(index.resolve('/nothing.fits'), ([], 'missing'))


class SessionContentsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / 'archive'
        self.root.mkdir()
        self.cat = Catalog(Path(self.temp.name) / 'catalog.sqlite3')
        self.cat.add_root(self.root)
        r = self.root
        for i in range(3):
            light(r, f'M31/2026-10-30/LIGHT/m31_{i:04}.fits', 10 + i, OBJECT='M 31', FILTER='L', RA=10.68, DEC=41.27)
        for i in range(2):
            light(r, f'M31/2026-10-30/FLAT/flat_{i:04}.fits', 50 + i, IMAGETYP='FLAT', OBJECT=None, FILTER='L', EXPTIME=2)
            light(r, f'Unsorted/lights/u_{i:04}.fits', 30 + i, OBJECT=None, FILTER='L', **{'DATE-OBS': f'2026-11-02T21:3{i}:00'},
                  OBJCTRA='00 43 30', OBJCTDEC='+41 16 00')
            light(r, f'Darks/A/dark_{i:04}.fits', i, IMAGETYP='DARK', OBJECT=None, FILTER=None, **{'DATE-OBS': '2026-10-15T12:00:00'})
            light(r, f'Darks/B/dark_{i:04}.fits', i, IMAGETYP='DARK', OBJECT=None, FILTER=None, **{'DATE-OBS': '2026-10-15T13:00:00'})
        # M 42: no log, raw darks in two equally good libraries -> ambiguous; no flats -> missing.
        light(r, 'M42/2026-10-30/LIGHT/m42_0000.fits', 5, OBJECT='M 42', FILTER='Ha', RA=83.8, DEC=-5.4)
        for i in range(3):
            xisf(r / f'M31/WBPP/registered/L/m31_{i:04}_c_cc_r.xisf', OBJECT='M 31', FILTER='L', **{'DATE-OBS': f'2026-10-30T21:{10 + i}:00'})
        xisf(r / 'M31/WBPP/master/masterLight_BIN-1_EXPOSURE-300.00s_FILTER-L_mono.xisf', IMAGETYP='Master Light', FILTER='L', NCOMBINE=4)
        xisf(r / 'M31/WBPP/master/masterLight_BIN-1_EXPOSURE-300.00s_FILTER-L_mono_autocrop.xisf', IMAGETYP='Master Light', FILTER='L', NCOMBINE=4)
        # WBPP masters carry rejection maps as further images without filter or exposure.
        xisf(r / 'M31/WBPP/master/masterFlat_BIN-1_FILTER-L_mono.xisf', ('rejection_low', 'rejection_high'), IMAGETYP='Master Flat', OBJECT=None, FILTER='L', EXPTIME=2, NCOMBINE=2)
        xisf(r / 'M31/WBPP/master/masterFlat_BIN-1_FILTER-R_mono.xisf', ('rejection_low',), IMAGETYP='Master Flat', OBJECT=None, FILTER='R', EXPTIME=2, NCOMBINE=2)
        xisf(r / 'M42/stack/masterLight_FILTER-Ha.xisf', IMAGETYP='Master Light', OBJECT='M 42', FILTER='Ha', NCOMBINE=10, EXPTIME=120)
        windows = 'E:\\My Archive\\'
        lines = ['[2026-11-01 10:00:00] Weighted Batch Preprocessing Script v2.8.4']
        lines += [f'[2026-11-01 10:00:01]   {windows}M31\\2026-10-30\\LIGHT\\m31_{i:04}.fits' for i in range(3)]
        lines += [f'[2026-11-01 10:00:02]   {windows}Unsorted\\lights\\u_0000.fits',
                  f'[2026-11-01 10:00:03] Frame excluded (weight): {windows}Unsorted\\lights\\u_0001.fits',
                  f'[2026-11-01 10:00:04] Master flat: {windows}M31\\WBPP\\master\\masterFlat_BIN-1_FILTER-L_mono.xisf',
                  f'[2026-11-01 10:00:04] Master flat: {windows}M31\\WBPP\\master\\masterFlat_BIN-1_FILTER-R_mono.xisf',
                  f'[2026-11-01 10:00:05] Master light: {windows}M31\\WBPP\\master\\masterLight_BIN-1_EXPOSURE-300.00s_FILTER-L_mono.xisf']
        (r / 'M31/WBPP/logs').mkdir(parents=True)
        (r / 'M31/WBPP/logs/20261101.log').write_text('\n'.join(lines))
        (r / 'NINA').mkdir()
        (r / 'NINA/session.log').write_text('N.I.N.A. log')
        (r / 'M31/processed').mkdir()
        from PIL import Image
        Image.new('RGB', (4, 4)).save(r / 'M31/processed/M31 final.gif')
        xisf(r / 'M31/processed/M31 final.xisf', IMAGETYP=None, OBJECT=None)
        self.result = self.cat.scan()
        self.snapshot = self.cat.snapshot()
        self.by_name = {Path(f['path']).name: f for f in self.snapshot['frames']}

    def tearDown(self):
        self.temp.cleanup()

    def session(self, target, night):
        return next(s for s in self.snapshot['sessions'] if s['target'] == target and s['night'] == night)

    def test_intermediates_are_not_acquisitions_and_logs_are_cached(self):
        self.assertEqual(self.result['errors'], [])
        self.assertEqual(self.by_name['m31_0000_c_cc_r.xisf']['stage'], 'INTERMEDIATE')
        self.assertEqual(self.snapshot['stats']['raw_lights'], 6)
        self.assertEqual(self.result['stack_logs'], {'logs': 1, 'parsed': 1})
        self.assertEqual([Path(l['path']).name for l in self.snapshot['stack_logs']], ['20261101.log'])
        self.assertEqual(self.cat.scan()['stack_logs'], {'logs': 1, 'parsed': 0})
        self.assertEqual(self.by_name['M31 final.gif']['stage'], 'PROCESSED')
        self.assertEqual(self.by_name['M31 final.xisf']['stage'], 'PROCESSED')

    def test_log_documents_stack_inputs_and_real_integration(self):
        stack = self.by_name['masterLight_BIN-1_EXPOSURE-300.00s_FILTER-L_mono.xisf']['stack']
        names = sorted(Path(self.snapshot_frame(i)['path']).name for i in stack['input_ids'])
        self.assertEqual(names, ['m31_0000.fits', 'm31_0001.fits', 'm31_0002.fits', 'u_0000.fits'])
        self.assertEqual([Path(self.snapshot_frame(i)['path']).name for i in stack['excluded_ids']], ['u_0001.fits'])
        self.assertEqual((stack['evidence'], stack['integration_status'], stack['integration_seconds']), ('WBPP log', 'measured', 1200))
        self.assertEqual(stack['nights'], ['2026-10-30', '2026-11-02'])
        self.assertEqual([Path(self.snapshot_frame(i)['path']).name for i in stack['calibration_ids']], ['masterFlat_BIN-1_FILTER-L_mono.xisf'])
        crop = self.by_name['masterLight_BIN-1_EXPOSURE-300.00s_FILTER-L_mono_autocrop.xisf']['stack']
        self.assertEqual((crop['evidence'], crop['input_count'], crop['integration_status'], crop['integration_seconds']),
                         ('WBPP intermediate files', 3, 'estimated', 1200))
        self.assertIn('NCOMBINE=4', crop['warnings'][0])
        m42 = self.by_name['masterLight_FILTER-Ha.xisf']['stack']
        self.assertEqual((m42['evidence'], m42['integration_seconds'], m42['integration_method']), (None, 1200, 'NCOMBINE 10 × 120 s'))

    def snapshot_frame(self, frame_id):
        return next(f for f in self.snapshot['frames'] if f['id'] == frame_id)

    def test_coordinates_assign_unnamed_lights(self):
        unnamed = self.by_name['u_0000.fits']
        self.assertEqual(unnamed['target'], 'M 31')
        self.assertEqual(unnamed['target_source']['source'], 'coordinates')
        a = self.session('M 31', '2026-11-02')['association']
        self.assertEqual(a['target_source'], 'coordinates')
        self.assertTrue(any('coordinates' in w for w in a['warnings']))
        self.assertFalse(any(s['target'] == 'Unassigned' for s in self.snapshot['sessions']))

    def test_session_contents_show_evidence_ambiguity_and_multiple_stacks(self):
        m31 = self.session('M 31', '2026-10-30')['association']
        flat = next(c for c in m31['calibration'] if c['kind'] == 'FLAT')
        # Only the L flat's integration image: no rejection maps and no flats of other filters from the same log.
        self.assertEqual((flat['status'], [c['name'] for c in flat['chosen']]), ('documented', ['masterFlat_BIN-1_FILTER-L_mono.xisf']))
        flat_images = [f for f in self.snapshot['frames'] if f['path'].endswith('masterFlat_BIN-1_FILTER-L_mono.xisf')]
        self.assertEqual(sorted(f['image_name'] for f in flat_images), ['integration', 'rejection_high', 'rejection_low'])
        dark = next(c for c in m31['calibration'] if c['kind'] == 'DARK')
        self.assertEqual(dark['status'], 'ambiguous')
        self.assertEqual((len(dark['alternatives']), dark['equal_count'], dark['candidate_count']), (2, 2, 2))
        self.assertEqual(m31['multiple_stacks'], {'L': 2})
        self.assertEqual(m31['calibration_status'], 'ambiguous')
        self.assertEqual((m31['stacked_frames'], m31['stacked_integration_seconds']), (3, 900))
        self.assertEqual({p['format'] for p in m31['target_processed']}, {'GIF', 'XISF'})
        self.assertEqual(len(m31['logs']), 1)
        m42 = self.session('M 42', '2026-10-30')['association']
        self.assertEqual(next(c for c in m42['calibration'] if c['kind'] == 'FLAT')['status'], 'missing')
        self.assertEqual(m42['calibration_status'], 'missing')
        self.assertEqual([s['level'] for s in m42['stacks']], ['suggested'])
        campaign = next(c for c in self.snapshot['campaigns'] if c['target'] == 'M 31' and c['first'] == '2026-10-30')
        self.assertEqual(campaign['association']['multiple_stacks'], {'L': 2})

    def test_crop_variant_inherits_inputs_of_its_documented_master(self):
        import shutil
        shutil.rmtree(self.root / 'M31/WBPP/registered')
        self.cat.scan()
        snapshot = self.cat.snapshot()
        crop = next(f for f in snapshot['frames'] if f['path'].endswith('_mono_autocrop.xisf'))['stack']
        self.assertEqual(crop['evidence'], 'WBPP log of masterLight_BIN-1_EXPOSURE-300.00s_FILTER-L_mono.xisf')
        self.assertEqual((crop['input_count'], crop['integration_status'], crop['integration_seconds']), (4, 'measured', 1200))
        session = next(s for s in snapshot['sessions'] if s['target'] == 'M 31' and s['night'] == '2026-10-30')['association']
        self.assertEqual(session['multiple_stacks'], {'L': 2})
        self.assertEqual({s['level'] for s in session['stacks']}, {'documented'})

    def test_raw_flats_in_session_folder_are_preferred_over_unrelated_masters(self):
        (self.root / 'M31/WBPP/logs/20261101.log').unlink()
        self.cat.scan()
        a = next(s for s in self.cat.snapshot()['sessions'] if s['target'] == 'M 31' and s['night'] == '2026-10-30')['association']
        flat = next(c for c in a['calibration'] if c['kind'] == 'FLAT')
        self.assertEqual(flat['status'], 'matched')
        self.assertEqual((flat['chosen'][0]['stage'], flat['chosen'][0]['count']), ('RAW', 2))

    def test_confirmed_links_take_precedence(self):
        dark = self.by_name['dark_0000.fits']
        target = self.session('M 31', '2026-10-30')
        for i in target['frame_ids']:
            self.cat.link(i, next(f['id'] for f in self.snapshot['frames'] if Path(f['path']).as_posix().endswith('Darks/A/dark_0000.fits')), 'calibration')
        a = next(s for s in self.cat.snapshot()['sessions'] if s['target'] == 'M 31' and s['night'] == '2026-10-30')['association']
        self.assertEqual(next(c for c in a['calibration'] if c['kind'] == 'DARK')['status'], 'confirmed')
        self.assertIsNotNone(dark)

    def test_coordinate_radius_setting(self):
        self.assertEqual(self.cat.settings()['coordinate_match_degrees'], 1.0)
        with self.assertRaises(ValueError):
            self.cat.configure({'coordinate_match_degrees': 0})
        self.cat.configure({'coordinate_match_degrees': 0.05})
        self.assertEqual(next(f for f in self.cat.snapshot()['frames'] if f['path'].endswith('u_0000.fits'))['target'], 'Unassigned')


if __name__ == '__main__':
    unittest.main()


class ResponseAndProgressTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / 'archive'
        self.root.mkdir()
        self.cat = Catalog(Path(self.temp.name) / 'catalog.sqlite3')
        self.cat.add_root(self.root)
        light(self.root, 'N1/a.fits', 1)
        (self.root / 'wbpp.log').write_text('Weighted Batch Preprocessing\n/x/N1/a.fits\n')

    def tearDown(self):
        self.temp.cleanup()

    def test_progress_reports_counts_for_late_phases(self):
        updates = []
        self.cat.scan(progress=updates.append)
        phases = [u['phase'] for u in updates]
        for phase in ('discovering', 'indexing', 'checking', 'logs', 'quality', 'finishing', 'complete'):
            self.assertIn(phase, phases)
        checking = [u for u in updates if u['phase'] == 'checking'][0]
        self.assertEqual((checking['processed'], checking['total']), (0, 1))
        logs = [u for u in updates if u['phase'] == 'logs']
        self.assertEqual(logs[0]['total'], 1)
        self.assertEqual(logs[-1]['processed'], 1)

    def test_catalog_omits_raw_headers_and_serves_them_per_image(self):
        import threading
        from http.client import HTTPConnection
        from http.server import ThreadingHTTPServer
        from astrovault.__main__ import make_handler
        self.cat.scan()
        server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.cat))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        def get(path):
            connection = HTTPConnection('127.0.0.1', server.server_port)
            connection.request('GET', path, headers={'Host': f'127.0.0.1:{server.server_port}'})
            response = connection.getresponse()
            body = json.loads(response.read())
            connection.close()
            return response.status, body
        try:
            status, catalog = get('/api/catalog')
            self.assertEqual(status, 200)
            frame = catalog['frames'][0]
            self.assertNotIn('raw', frame)
            status, header = get(f'/api/frame-header?id={frame["id"]}')
            self.assertEqual((status, header['raw']['IMAGETYP']), (200, 'LIGHT'))
            self.assertEqual(get('/api/frame-header?id=999999')[0], 400)
        finally:
            server.shutdown()
            server.server_close()

    def test_closed_client_connection_is_not_answered_twice(self):
        import io
        from unittest.mock import MagicMock
        from astrovault.__main__ import make_handler
        Handler = make_handler(self.cat)
        handler = Handler.__new__(Handler)
        class Closed(io.RawIOBase):
            def write(self, data):
                raise BrokenPipeError(32, 'Broken pipe')
        handler.wfile = Closed()
        handler.request_version = 'HTTP/1.1'
        handler.requestline = 'GET /api/catalog HTTP/1.1'
        handler.command, handler.path = 'GET', '/api/catalog'
        handler.client_address = ('127.0.0.1', 1)
        handler.log_message = MagicMock()
        handler.respond(200, {'large': 'x' * 1000})
        self.assertTrue(handler.close_connection)
        self.assertIn('client closed the connection', handler.log_message.call_args[0][0])

    def test_broken_file_inside_a_batch_affects_only_itself(self):
        for i in range(5):
            light(self.root, f'N2/b_{i}.fits', 10 + i)
        (self.root / 'N2/b_2.fits').write_bytes(b'SIMPLE  =                    T' + b' ' * 50)  # truncated header
        result = self.cat.scan()
        self.assertEqual([Path(e['path']).name for e in result['errors']], ['b_2.fits'])
        frames = {Path(f['path']).name: f for f in self.cat.frames()}
        self.assertEqual(sorted(n for n, f in frames.items() if n.startswith('b_') and not f['scan_error']),
                         ['b_0.fits', 'b_1.fits', 'b_3.fits', 'b_4.fits'])
