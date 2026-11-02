import json
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import ThreadingHTTPServer
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from astrovault.catalog import Catalog
from astrovault.__main__ import make_handler
from test_catalog import fits

class CoverTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.images=self.root/'images';self.images.mkdir()
        self.db=self.root/'catalog.db';self.cat=Catalog(self.db);self.cat.add_root(self.images)
        fits(self.images/'a.fits',OBJECT='M 31')
        for name,target in [('first.png','M 31'),('second.jpg','M 31'),('other.png','M 42')]:
            p=self.images/name;p.write_bytes(b'catalog fixture');Path(str(p)+'.json').write_text(json.dumps({'OBJECT':target}))
        self.cat.scan()
    def tearDown(self):self.temp.cleanup()
    def frame(self,name):return next(f for f in self.cat.frames() if Path(f['path']).name==name)
    def target(self,name='M 31'):return next(t for t in self.cat.snapshot()['targets'] if t['name']==name)
    def test_selected_cover_persists_across_restart_rescan_and_new_files(self):
        chosen=self.frame('first.png')['id'];self.cat.set_target_cover('M 31',chosen)
        self.cat=Catalog(self.db);self.cat.scan()
        self.assertEqual(self.target()['cover_id'],chosen);self.assertTrue(self.target()['cover_is_preferred'])
        p=self.images/'M31_newer.png';p.write_bytes(b'newer');self.cat.scan()
        self.assertEqual(self.target()['cover_id'],chosen)
        self.assertEqual(self.target()['preferred_cover_id'],chosen)
    def test_automatic_reset(self):
        self.cat.set_target_cover('M 31',self.frame('first.png')['id']);self.cat.set_target_cover('M 31',None)
        target=self.target();self.assertIsNone(target['preferred_cover_id']);self.assertFalse(target['cover_is_preferred'])
        self.assertEqual(target['cover_id'],target['processed_ids'][0])
    def test_missing_cover_falls_back_and_restores_preference(self):
        chosen=self.frame('first.png')['id'];p=self.images/'first.png'
        self.cat.set_target_cover('M 31',chosen);p.unlink();self.cat.scan()
        self.assertNotEqual(self.target()['cover_id'],chosen);self.assertFalse(self.target()['cover_is_preferred'])
        self.assertEqual(self.target()['preferred_cover_id'],chosen)
        p.write_bytes(b'restored');self.cat.scan();self.assertEqual(self.target()['cover_id'],chosen)
    def test_rejects_raw_other_target_missing_and_invalid_ids(self):
        for frame_id in [self.frame('a.fits')['id'],self.frame('other.png')['id'],99999,True,'1']:
            with self.subTest(id=frame_id):
                with self.assertRaises(ValueError):self.cat.set_target_cover('M 31',frame_id)
        p=self.images/'first.png';id=self.frame('first.png')['id'];p.unlink();self.cat.scan()
        with self.assertRaises(ValueError):self.cat.set_target_cover('M 31',id)
        with self.assertRaisesRegex(ValueError,'Unknown target'):self.cat.set_target_cover('M 99',None)
    def test_api_save_and_reset_and_new_assets(self):
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.cat));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();base=f'http://127.0.0.1:{server.server_port}'
        try:
            for asset in ['session-model.js','explorer.js','charts.js','monthly.js','dashboard.js']:
                with urlopen(base+'/'+asset) as response:self.assertEqual(response.status,200)
            for value in [self.frame('second.jpg')['id'],None]:
                request=Request(base+'/api/target-cover',data=json.dumps({'target':'M 31','frame_id':value}).encode(),headers={'Content-Type':'application/json'})
                with urlopen(request) as response:self.assertEqual(json.load(response)['result']['preferred_cover_id'],value)
                self.assertEqual(self.target()['preferred_cover_id'],value)
            request=Request(base+'/api/target-cover',data=json.dumps({'target':'M 31','frame_id':999999}).encode(),headers={'Content-Type':'application/json'})
            with self.assertRaises(HTTPError) as error:urlopen(request)
            self.assertEqual(error.exception.code,400)
        finally:server.shutdown();server.server_close();thread.join()

if __name__=='__main__':unittest.main()
