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
    def test_removing_a_train_unassigns_its_images_and_drops_its_defaults(self):
        self.image('a.fits');self.image('b.fits',CAMERA='X',INSTRUME='Camera B');self.cat.scan()
        groups={g['components']['camera']:g for g in self.cat.equipment()['suggestions']};ids={}
        for camera,g in groups.items():
            ids[camera]=self.cat.add_train({'name':camera,**g['components']});self.cat.set_train_default({'signature':g['signature'],'train_id':ids[camera]})
        for bad in ({},{'train_id':'1'},{'train_id':999}):
            with self.assertRaises(ValueError):self.cat.remove_train(bad)
        self.cat.unregister_roots(all_roots=True);self.assertEqual([t['hidden_images'] for t in self.cat.trains()],[1,1])
        self.cat.add_root(self.root);self.assertEqual([t['hidden_images'] for t in self.cat.trains()],[0,0])
        self.assertEqual(self.cat.remove_train({'train_id':ids['Camera A']}),{'name':'Camera A','unassigned':1,'defaults':1})
        self.assertEqual([t['name'] for t in self.cat.trains()],['Camera B'])
        self.assertEqual({f['camera']:f['train_id'] for f in self.cat.frames()},{'Camera A':None,'Camera B':ids['Camera B']})
        self.assertEqual([d['train_id'] for d in self.cat.train_defaults()],[ids['Camera B']])
        self.cat.scan();self.assertIsNone(next(f['train_id'] for f in self.cat.frames() if f['camera']=='Camera A'))
        self.cat.snapshot()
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
            self.assertEqual(request('/api/train-sensor',{'train_id':created['result'],'sensor':'color'}),(200,{'result':{'train_id':created['result'],'sensor':'color'}}))
            self.assertEqual(request('/api/train-remove',{'train_id':999})[0],400)
            self.assertEqual(request('/api/train-remove',{'train_id':created['result']})[1]['result']['unassigned'],1)
            self.assertEqual(request('/api/train-sensor',{'train_id':created['result'],'sensor':'rgb'})[0],400)
        finally:server.shutdown();server.server_close();thread.join()
    def test_filters_are_not_part_of_an_optical_train(self):
        self.image('a.fits',FILTER='Ha');self.image('b.fits',FILTER='OIII');self.cat.scan()
        e=self.cat.equipment();self.assertNotIn('filters',e['choices'])
        self.assertEqual(len(e['suggestions']),1);self.assertEqual(e['suggestions'][0]['filters'],['Ha','OIII'])
        train=self.cat.add_train({'name':'Mono','filters':'Ha, OIII','sensor':'mono',**e['suggestions'][0]['components']})
        components=next(t['components'] for t in self.cat.trains() if t['id']==train)
        self.assertNotIn('filters',components);self.assertEqual(components['sensor'],'mono')
        with self.assertRaisesRegex(ValueError,'Sensor'):self.cat.add_train({'name':'Bad','sensor':'rgb'})
    def test_bayer_pattern_marks_color_sensor_and_rejects_mono_train(self):
        self.image('mono.fits');self.image('osc.fits',INSTRUME='Color cam',BAYERPAT='RGGB',FILTER='L-eXtreme');self.cat.scan()
        groups={g['components']['camera']:g for g in self.cat.equipment()['suggestions']}
        osc,mono=groups['Color cam'],groups['Camera A']
        self.assertEqual((osc['sensor'],osc['sensor_evidence'],osc['bayer']),('color','header',['RGGB']))
        self.assertEqual((mono['sensor'],mono['sensor_evidence']),('mono','presumed'))
        wrong=self.cat.add_train({'name':'Wrong','sensor':'mono',**osc['components']})
        with self.assertRaisesRegex(ValueError,'sensor'):self.cat.set_train_default({'signature':osc['signature'],'train_id':wrong})
        unknown=self.cat.add_train({'name':'Unknown',**osc['components']})
        self.assertEqual(self.cat.set_train_default({'signature':osc['signature'],'train_id':unknown})['assigned'],1)
        # A missing Bayer pattern is not proof of mono, so a color train is still accepted.
        color=self.cat.add_train({'name':'Color',**mono['components'],'sensor':'color'})
        self.assertEqual(self.cat.set_train_default({'signature':mono['signature'],'train_id':color})['assigned'],1)
        self.assertEqual(self.cat.set_train_sensor({'train_id':color,'sensor':'mono'})['sensor'],'mono')
        self.assertEqual(next(t['components']['sensor'] for t in self.cat.trains() if t['id']==color),'mono')
        with self.assertRaises(ValueError):self.cat.set_train_sensor({'train_id':color,'sensor':'rgb'})
        with self.assertRaises(ValueError):self.cat.set_train_sensor({'train_id':9999,'sensor':'mono'})
    def test_migration_moves_train_filters_to_notes_and_infers_sensor(self):
        import sqlite3
        self.image('osc.fits',INSTRUME='Color cam',BAYERPAT='RGGB');self.image('mono.fits');self.cat.scan()
        old={'telescope':'Newton','camera':'Color cam','filters':'L-eXtreme','notes':'Pier 2'}
        with sqlite3.connect(self.root/'db.sqlite') as c:
            c.execute('INSERT INTO trains(id,name,components) VALUES(10,?,?)',('Old color',json.dumps(old)))
            c.execute('INSERT INTO trains(id,name,components) VALUES(11,?,?)',('Old mono',json.dumps({'camera':'Camera A','filters':''})))
            c.execute('INSERT INTO trains(id,name,components) VALUES(12,?,?)',('Old unused',json.dumps({'camera':'Nothing','filters':''})))
        trains={t['id']:t['components'] for t in Catalog(self.root/'db.sqlite').trains()}
        self.assertNotIn('filters',trains[10]);self.assertEqual(trains[10]['notes'],'Pier 2; Filters previously listed: L-eXtreme')
        self.assertEqual([trains[i]['sensor'] for i in (10,11,12)],['color','mono',''])
        self.assertNotIn('notes',trains[11])
    def test_bad_configuration_and_unavailable_frames(self):
        with self.assertRaises(ValueError):self.cat.set_train_default({'signature':'bad','train_id':None})
        self.image('a.fits');self.cat.scan();(self.root/'a.fits').unlink();self.cat.scan();self.assertEqual(self.cat.equipment()['suggestions'],[])
        train=self.cat.add_train({'name':'Manual equipment','mount':'Manual mount'});self.assertEqual(self.cat.equipment()['choices']['mount'],['Manual mount'])
