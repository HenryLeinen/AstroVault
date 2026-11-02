import json
import shutil
import tempfile
import unittest
from pathlib import Path
from astrovault.assets import is_master, is_processed_asset
from astrovault.catalog import Catalog
from test_catalog import fits

class AssetViewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.cat=Catalog(self.root/'db');self.cat.add_root(self.root)
    def tearDown(self):self.temp.cleanup()
    def test_strict_category_and_format_boundaries(self):
        for kind in ['DARK','FLAT','BIAS','DARKFLAT']:
            self.assertTrue(is_master({'kind':kind,'stage':'MASTER'}))
            self.assertFalse(is_master({'kind':kind,'stage':'RAW'}))
            self.assertFalse(is_master({'kind':kind,'stage':'PROCESSED'}))
        self.assertFalse(is_master({'kind':'LIGHT','stage':'MASTER'}))
        for suffix in ['.xisf','.XISF','.png','.jpg','.jpeg','.tif','.tiff']:
            for stage in ['MASTER','PROCESSED']:
                self.assertTrue(is_processed_asset({'path':'image'+suffix,'stage':stage}))
            self.assertFalse(is_processed_asset({'path':'image'+suffix,'stage':'RAW'}))
        self.assertFalse(is_processed_asset({'path':'processed.fits','stage':'PROCESSED'}))
    def test_api_model_never_includes_raw_or_final_images_in_masters(self):
        fits(self.root/'raw.fits');fits(self.root/'rawflat.fits',IMAGETYP='FLAT')
        fits(self.root/'masterFlat.fits',IMAGETYP='MASTER FLAT');fits(self.root/'final.fits',AVSTAGE='PROCESSED')
        p=self.root/'final.PNG';p.write_bytes(b'fixture');Path(str(p)+'.json').write_text(json.dumps({'OBJECT':'M 31'}))
        self.cat.scan();data=self.cat.asset_library()
        self.assertEqual([f['kind'] for f in data['masters']],['FLAT'])
        self.assertEqual([Path(f['path']).name for f in data['processed']],['final.PNG'])
    def test_confirmed_cross_night_session_ancestry_without_shared_master_leak(self):
        fits(self.root/'light1.fits');fits(self.root/'light2.fits',**{'DATE-OBS':'2026-10-31T23:00:00Z'})
        fits(self.root/'other.fits',OBJECT='M 42')
        fits(self.root/'masterDark.fits',IMAGETYP='MASTER DARK');fits(self.root/'inputMaster.fits',IMAGETYP='MASTER BIAS')
        self.cat.scan();frames={Path(f['path']).name:f for f in self.cat.frames()}
        for name in ['light1.fits','light2.fits']:self.cat.link(frames[name]['id'],frames['masterDark.fits']['id'],'calibration')
        self.cat.link(frames['masterDark.fits']['id'],frames['inputMaster.fits']['id'],'derived_from')
        data=self.cat.asset_library()
        for frame in data['masters']:
            self.assertEqual(frame['session_count'],2);self.assertEqual({s['target'] for s in frame['sessions']},{'M 31'})
        self.assertEqual(data['summary']['linked_masters'],2)
    def test_equipment_assignment_alone_does_not_claim_session_use(self):
        fits(self.root/'light.fits');fits(self.root/'masterDark.fits',IMAGETYP='MASTER DARK');self.cat.scan()
        train=self.cat.add_train({'name':'Same setup'});self.cat.assign([f['id'] for f in self.cat.frames()],train)
        self.assertEqual(self.cat.asset_library()['masters'][0]['session_count'],0)
    def test_duplicate_suspicion_confirmation_and_invalidation(self):
        a=fits(self.root/'masterDark.fits',IMAGETYP='MASTER DARK');b=self.root/'masterCopy.fits';shutil.copyfile(a,b);self.cat.scan()
        data=self.cat.asset_library();self.assertEqual({f['duplicate_status'] for f in data['masters']},{'suspected'})
        group=data['masters'][0]['duplicate_groups'][0]
        self.cat.update_todo({'action':'verify','key':group['key']})
        self.assertEqual({f['duplicate_status'] for f in self.cat.asset_library()['masters']},{'confirmed'})
        b.write_bytes(b.read_bytes()[:-1]+b'1');self.cat.scan()
        self.assertEqual({f['duplicate_status'] for f in self.cat.asset_library()['masters']},{'suspected'})
        self.cat.update_todo({'action':'verify','key':group['key']})
        self.assertEqual({f['duplicate_status'] for f in self.cat.asset_library()['masters']},{'different'})
    def test_assets_http_route(self):
        import threading
        from http.server import ThreadingHTTPServer
        from http.client import HTTPConnection
        from astrovault.__main__ import make_handler
        fits(self.root/'raw.fits');fits(self.root/'masterDark.fits',IMAGETYP='MASTER DARK');self.cat.scan()
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.cat));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            c=HTTPConnection('127.0.0.1',server.server_port);c.request('GET','/api/assets');r=c.getresponse();data=json.loads(r.read());c.close()
            self.assertEqual(r.status,200);self.assertEqual(len(data['masters']),1);self.assertEqual(data['processed'],[])
        finally:server.shutdown();server.server_close();thread.join()
