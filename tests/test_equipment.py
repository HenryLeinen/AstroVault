import json
import tempfile
import unittest
from pathlib import Path
from astrovault.catalog import Catalog
from test_catalog import fits

class EquipmentTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.cat=Catalog(self.root/'db.sqlite');self.cat.add_root(self.root)
    def tearDown(self):self.temp.cleanup()
    def image(self,name,**values):
        p=fits(self.root/name,**values);return p
    def test_detected_equipment_filters_and_multiple_nights(self):
        self.image('a.fits',MOUNT='EQ6',FILTER='Ha');self.image('b.fits',MOUNT='EQ6',FILTER='R',**{'DATE-OBS':'2026-10-31T23:00:00Z'})
        self.cat.scan();e=self.cat.equipment();g=e['suggestions'][0]
        self.assertEqual(e['choices']['mount'],['EQ6']);self.assertEqual(g['filters'],['Ha','R']);self.assertEqual(g['sessions'],2)
        self.assertEqual(g['components']['guide_camera'],'');self.assertEqual(len(e['suggestions']),1)
    def test_distinguishes_reported_mount_and_guide_equipment(self):
        a=self.image('a.fits');b=self.image('b.fits')
        Path(str(a)+'.json').write_text(json.dumps({'MOUNT':'EQ6','GUIDECAMERA':'Guide A','FILTERWHEEL':'Wheel A'}))
        Path(str(b)+'.json').write_text(json.dumps({'MOUNT':'HEQ5','GUIDECAMERA':'Guide B'}))
        self.cat.scan();e=self.cat.equipment();self.assertEqual(len(e['suggestions']),2);self.assertEqual(e['choices']['guide_camera'],['Guide A','Guide B'])
    def test_default_applies_to_existing_and_future_unassigned_lights_only(self):
        self.image('a.fits');self.image('rawdark.fits',IMAGETYP='DARK');self.image('processed.fits',AVSTAGE='PROCESSED')
        self.cat.scan();g=self.cat.equipment()['suggestions'][0];train=self.cat.add_train({'name':'Default',**g['components']})
        result=self.cat.set_train_default({'signature':g['signature'],'train_id':train});self.assertEqual(result['assigned'],1)
        self.image('future.fits');self.cat.scan();rows=self.cat.frames()
        self.assertEqual([r['train_id'] for r in rows if r['kind']=='LIGHT' and r['stage']=='RAW'],[train,train])
        self.assertTrue(all(r['train_id'] is None for r in rows if r['kind']=='DARK' or r['stage']=='PROCESSED'))
        other=self.cat.add_train({'name':'Manual'});self.cat.assign([next(r['id'] for r in rows if r['path'].endswith('a.fits'))],other)
        self.cat.scan();self.assertEqual(next(r['train_id'] for r in self.cat.frames() if r['path'].endswith('a.fits')),other)
        self.assertEqual(Catalog(self.cat.db).train_defaults()[0]['train_id'],train)
    def test_default_conflicts_rejected_and_rule_removal_retains_assignments(self):
        self.image('a.fits');self.cat.scan();g=self.cat.equipment()['suggestions'][0]
        bad=self.cat.add_train({'name':'Wrong','camera':'Different'})
        with self.assertRaisesRegex(ValueError,'conflicts'):self.cat.set_train_default({'signature':g['signature'],'train_id':bad})
        self.assertEqual(self.cat.train_defaults(),[])
        good=self.cat.add_train({'name':'Right',**g['components']});self.cat.set_train_default({'signature':g['signature'],'train_id':good})
        self.cat.set_train_default({'signature':g['signature'],'train_id':None});self.image('later.fits');self.cat.scan()
        self.assertEqual(next(r['train_id'] for r in self.cat.frames() if r['path'].endswith('a.fits')),good)
        self.assertIsNone(next(r['train_id'] for r in self.cat.frames() if r['path'].endswith('later.fits')))
    def test_filter_change_does_not_split_train_but_new_reported_equipment_does(self):
        self.image('a.fits');self.cat.scan();g=self.cat.equipment()['suggestions'][0]
        good=self.cat.add_train({'name':'Right',**g['components']});self.cat.set_train_default({'signature':g['signature'],'train_id':good})
        self.image('r.fits',FILTER='R');p=self.image('mount.fits');Path(str(p)+'.json').write_text(json.dumps({'MOUNT':'New mount'}));self.cat.scan()
        self.assertEqual(next(r['train_id'] for r in self.cat.frames() if r['path'].endswith('r.fits')),good)
        self.assertIsNone(next(r['train_id'] for r in self.cat.frames() if r['path'].endswith('mount.fits')))
    def test_http_equipment_defaults_and_coverage(self):
        import threading
        from http.server import ThreadingHTTPServer
        from http.client import HTTPConnection
        from astrovault.__main__ import make_handler
        self.image('m31.fits');self.cat.scan()
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.cat))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def request(path,data=None):
            connection=HTTPConnection('127.0.0.1',server.server_port)
            connection.request('POST' if data else 'GET',path,json.dumps(data) if data else None,{'Content-Type':'application/json'} if data else {})
            response=connection.getresponse();payload=response.read();status=response.status;connection.close()
            return status,json.loads(payload)
        try:
            status,snapshot=request('/api/catalog');self.assertEqual(status,200)
            g=snapshot['equipment']['suggestions'][0]
            status,created=request('/api/trains',{'name':'Detected train',**g['components']});self.assertEqual(status,200)
            status,assigned=request('/api/train-default',{'signature':g['signature'],'train_id':created['result']});self.assertEqual(status,200);self.assertEqual(assigned['result']['assigned'],1)
            status,coverage=request('/api/coverage?catalog=messier&status=imaged');self.assertEqual(status,200);self.assertEqual(coverage['covered'],1);self.assertEqual(coverage['objects'][0]['number'],31)
            self.assertEqual(request('/api/coverage?catalog=unknown')[0],400)
            self.assertEqual(request('/api/train-default',{'signature':'unknown','train_id':created['result']})[0],400)
        finally:server.shutdown();server.server_close();thread.join()
    def test_bad_configuration_and_unavailable_frames(self):
        with self.assertRaises(ValueError):self.cat.set_train_default({'signature':'bad','train_id':None})
        self.image('a.fits');self.cat.scan();(self.root/'a.fits').unlink();self.cat.scan();self.assertEqual(self.cat.equipment()['suggestions'],[])
        train=self.cat.add_train({'name':'Manual equipment','mount':'Manual mount'});self.assertEqual(self.cat.equipment()['choices']['mount'],['Manual mount'])
