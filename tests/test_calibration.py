import json
import os
import socket
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from http.client import HTTPConnection
from astrovault.catalog import Catalog
from astrovault.metadata import metadata
from astrovault.__main__ import make_handler, main
from test_catalog import fits


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.cat = Catalog(self.root/'catalog.sqlite3')
        self.cat.add_root(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def record(self, name, **headers):
        path = self.root/name
        path.parent.mkdir(parents=True, exist_ok=True)
        return metadata(fits(path, **headers), self.cat.settings())

    def test_named_stacks_and_generic_master_folder(self):
        for name, kind in [('masterFlat_BIN-1_Ha.fits','FLAT'),
                           ('dark_master_300s.fits','DARK'),
                           ('stacked_bias.fits','BIAS'),
                           ('masterDarkFlat.fits','DARKFLAT'),
                           ('night1/masters/flat_Ha.fits','FLAT')]:
            with self.subTest(name=name):
                row = self.record(name, IMAGETYP=kind)
                self.assertEqual(row['stage'], 'MASTER')
                self.assertTrue(json.loads(row['calibration_meta'])['inferred'])

    def test_raw_calibration_folders_are_not_stacks(self):
        for name in ['Darks/dark_001.fits','Flats/flat_001.fits','master_session/flat.fits']:
            self.assertEqual(self.record(name, IMAGETYP='FLAT')['stage'], 'RAW')

    def test_metadata_precedence_and_conflicting_filename(self):
        self.assertEqual(self.record('masterDark.fits', IMAGETYP='DARK', AVSTAGE='RAW')['stage'], 'RAW')
        self.assertEqual(self.record('masterFlat.fits', IMAGETYP='FLAT', AVSTAGE='PROCESSED')['stage'], 'PROCESSED')
        self.assertEqual(self.record('masterBias.fits', IMAGETYP='LIGHT')['stage'], 'RAW')
        self.assertEqual(self.record('masterDark.fits', IMAGETYP='FLAT')['stage'], 'RAW')
        row = self.record('masterBias.fits', IMAGETYP='UNKNOWN')
        self.assertEqual((row['kind'],row['stage']), ('BIAS','MASTER'))
        row = self.record('plain.fits', IMAGETYP='MASTER DARK')
        self.assertFalse(json.loads(row['calibration_meta'])['inferred'])

    def test_stack_count_and_invalid_count(self):
        for value,stage in [(32,'MASTER'),(1,'RAW'),('bad','RAW'),(2.5,'RAW')]:
            self.assertEqual(self.record('flat.fits',IMAGETYP='FLAT',NCOMBINE=value)['stage'],stage)

    def test_one_master_reused_on_consecutive_nights_without_automatic_links(self):
        self.record('night1/masters/masterDark.fits',IMAGETYP='DARK')
        self.record('night1/lights/light.fits')
        self.record('night2/lights/light.fits',**{'DATE-OBS':'2026-10-31T23:00:00'})
        self.cat.scan()
        master = next(f for f in self.cat.frames() if f['stage']=='MASTER')
        lights = [f for f in self.cat.frames() if f['kind']=='LIGHT']
        for light in lights:
            self.assertEqual(self.cat.candidates(light['id'])[0]['id'], master['id'])
        self.assertEqual(self.cat.snapshot()['links'], [])
        self.assertEqual(self.cat.snapshot()['stats']['exposure'],600)
        self.assertEqual(len(self.cat.snapshot()['campaigns']),1)

    def test_revision_reindexes_cached_files_and_preserves_links(self):
        self.record('masterDark.fits',IMAGETYP='DARK')
        self.record('light.fits'); self.cat.scan()
        master=next(f for f in self.cat.frames() if f['kind']=='DARK')
        light=next(f for f in self.cat.frames() if f['kind']=='LIGHT')
        self.cat.link(light['id'],master['id'],'calibration')
        with self.cat.connect() as c:
            c.execute("UPDATE frames SET stage='RAW',calibration_meta='{}' WHERE id=?",(master['id'],))
            c.execute("UPDATE catalog_meta SET value='quality-1' WHERE key='metadata_revision'")
        upgraded=Catalog(self.cat.db);upgraded.scan()
        self.assertEqual(next(f for f in upgraded.frames() if f['id']==master['id'])['stage'],'MASTER')
        self.assertEqual(len(upgraded.snapshot()['links']),1)


class BindTests(unittest.TestCase):
    def test_all_interface_bind_custom_hostname_and_origin_guard(self):
        with tempfile.TemporaryDirectory() as folder:
            server=ThreadingHTTPServer(('0.0.0.0',0),make_handler(Catalog(Path(folder)/'db'),['astro.example']))
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            def request(host, method='GET', origin=None):
                connection=HTTPConnection('127.0.0.1',server.server_port)
                headers={'Host':host}
                if method=='POST':
                    headers.update({'Content-Type':'application/json','Origin':origin})
                connection.request(method,'/api/settings' if method=='POST' else '/api/catalog',body='{}' if method=='POST' else None,headers=headers)
                response=connection.getresponse();status=response.status;response.read();connection.close()
                return status
            try:
                port=server.server_port
                self.assertEqual(request(f'127.0.0.1:{port}'),200)
                self.assertEqual(request(f'astro.example:{port}'),200)
                self.assertEqual(request(f'attacker.example:{port}'),403)
                self.assertEqual(request('astro.example:1'),403)
                self.assertEqual(request(f'astro.example:{port}','POST',f'http://astro.example:{port}'),200)
                self.assertEqual(request(f'astro.example:{port}','POST','https://attacker.example'),403)
            finally:
                server.shutdown();server.server_close();thread.join()

    def test_cli_and_environment_bind_address(self):
        with tempfile.TemporaryDirectory() as folder:
            for cli, env, expected in [([],{},'0.0.0.0'),([],{'ASTROVAULT_HOST':'127.0.0.1'},'127.0.0.1'),
                                        (['--host','192.168.1.20'],{'ASTROVAULT_HOST':'0.0.0.0'},'192.168.1.20')]:
                with self.subTest(expected=expected),patch.dict(os.environ,env),patch('sys.argv',['astrovault','--db',folder+'/db']+cli),patch('astrovault.__main__.ThreadingHTTPServer') as factory,patch('astrovault.__main__.watch_disks'),patch('builtins.print'):
                    factory.return_value.serve_forever.side_effect=KeyboardInterrupt
                    main()
                    self.assertEqual(factory.call_args.args[0],(expected,8787))
