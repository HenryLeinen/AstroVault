import json
import shutil
import tempfile
import unittest
from pathlib import Path
from astrovault.catalog import Catalog
from astrovault.archive import session_ref
from test_catalog import fits

class TodoTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.cat=Catalog(self.root/'db');self.cat.add_root(self.root)
    def tearDown(self):self.temp.cleanup()
    def tasks(self,kind):return [t for t in self.cat.todos()['tasks'] if t['type']==kind and t['status']=='open']
    def test_stack_and_cover_tasks_resolve_from_confirmed_data(self):
        fits(self.root/'light.fits');self.cat.scan();stack=self.tasks('stack')[0];self.assertEqual(stack['session'],session_ref(self.cat.snapshot()['sessions'][0]));self.assertEqual(len(self.tasks('cover')),1)
        fits(self.root/'output.fits',AVSTAGE='PROCESSED');self.cat.scan();self.assertEqual(len(self.tasks('cover')),0);self.assertEqual(len(self.tasks('stack')),1)
        frames=self.cat.frames();light=next(f for f in frames if f['stage']=='RAW');output=next(f for f in frames if f['stage']=='PROCESSED')
        self.cat.link(output['id'],light['id'],'derived_from');self.assertEqual(self.tasks('stack'),[])
    def test_quality_uses_measured_fraction_and_explicit_fwhm_units(self):
        for i in range(4):fits(self.root/f'{i}.fits',ECCENTR=0.9,STARS=10,FWHM=99)
        self.cat.scan()
        # Supply canonical metrics directly to isolate threshold behavior from metadata aliases.
        with self.cat.connect() as c:c.execute('UPDATE frames SET eccentricity=.9,stars=10,fwhm=99')
        quality=self.tasks('quality');self.assertEqual(len(quality),1);self.assertEqual(len(quality[0]['bad_frame_ids']),4)
        self.cat.configure_todos({'eccentricity_max':0,'stars_min':0});self.assertEqual(self.tasks('quality'),[]) # Unknown FWHM unit is not pixels.
        with self.cat.connect() as c:c.execute('UPDATE frames SET metric_meta=?',(json.dumps({'fwhm':{'unit':'px'}}),))
        self.assertEqual(len(self.tasks('quality')),1)
        self.cat.configure_todos({'fwhm_unit':'arcsec'});self.assertEqual(self.tasks('quality'),[])
    def test_persistent_status_notes_manual_tasks_and_reopening(self):
        fits(self.root/'light.fits');self.cat.scan();task=self.tasks('stack')[0]
        self.cat.update_todo({'key':task['key'],'status':'done','notes':'Stacked in PixInsight'})
        self.assertEqual(self.tasks('stack'),[]);self.cat=Catalog(self.cat.db)
        saved=next(t for t in self.cat.todos()['tasks'] if t['key']==task['key']);self.assertEqual(saved['notes'],'Stacked in PixInsight');self.assertEqual(saved['status'],'done')
        self.cat.update_todo({'key':task['key'],'status':'open'});self.assertEqual(len(self.tasks('stack')),1)
        manual=self.cat.update_todo({'action':'create','type':'other','title':'Reprocess Ha','target':'M 31','notes':'Review stars'})
        self.assertTrue(manual['manual']);self.assertEqual(len(self.tasks('other')),1)
    def test_confirm_byte_identical_calibrations_without_deleting_sources(self):
        a=fits(self.root/'masterDark.fits',IMAGETYP='MASTER DARK');b=self.root/'masterDarkCopy.fits';shutil.copyfile(a,b)
        Path(str(b)+'.json').write_text(json.dumps({'OBJECT':'Calibration library'}));self.cat.scan()
        task=self.tasks('duplicates')[0];before=[a.read_bytes(),b.read_bytes()]
        checked=self.cat.update_todo({'action':'verify','key':task['key']});self.assertEqual(len(checked['verification']['groups']),1)
        self.assertEqual(before,[a.read_bytes(),b.read_bytes()]);self.assertEqual(len(self.tasks('duplicates')[0]['verification']['groups']),1)
        b.write_bytes(b.read_bytes()[:-1]+b'1');self.cat.scan();task=self.tasks('duplicates')[0];self.assertNotIn('verification',task)
        checked=self.cat.update_todo({'action':'verify','key':task['key']});self.assertEqual(checked['verification']['groups'],[])
    def test_candidate_change_requires_rescan_and_resolved_history(self):
        a=fits(self.root/'masterDark.fits',IMAGETYP='MASTER DARK');b=self.root/'masterCopy.fits';shutil.copyfile(a,b);self.cat.scan();task=self.tasks('duplicates')[0]
        b.write_bytes(b.read_bytes()+b'changed')
        with self.assertRaisesRegex(ValueError,'changed'):self.cat.update_todo({'action':'verify','key':task['key']})
        self.cat.update_todo({'key':task['key'],'notes':'Check later'});b.unlink();self.cat.scan()
        saved=next(t for t in self.cat.todos()['tasks'] if t['key']==task['key']);self.assertEqual(saved['status'],'resolved')
        self.cat.update_todo({'key':task['key'],'status':'resolved','notes':'No longer a duplicate group'})
        saved=next(t for t in self.cat.todos()['tasks'] if t['key']==task['key']);self.assertEqual(saved['status'],'resolved');self.assertEqual(saved['notes'],'No longer a duplicate group')
    def test_http_files_tasks_and_preferences(self):
        import threading
        from http.server import ThreadingHTTPServer
        from http.client import HTTPConnection
        from astrovault.__main__ import make_handler
        fits(self.root/'light.fits');self.cat.scan()
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.cat));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def request(path,data=None):
            connection=HTTPConnection('127.0.0.1',server.server_port);connection.request('POST' if data else 'GET',path,json.dumps(data) if data else None,{'Content-Type':'application/json'} if data else {})
            r=connection.getresponse();status=r.status;body=json.loads(r.read());connection.close();return status,body
        try:
            status,files=request('/api/files?target=M%2031');self.assertEqual(status,200);self.assertEqual(files['physical_files'],1)
            self.assertEqual(request('/api/files?target=M%2031&folder=/etc')[0],400)
            status,tasks=request('/api/todos');self.assertEqual(status,200);self.assertGreater(tasks['counts']['open'],0)
            status,task=request('/api/todos',{'action':'create','type':'stack','title':'Restack'});self.assertEqual(status,200)
            self.assertEqual(request('/api/todos',{'key':task['result']['key'],'status':'done'})[0],200)
            self.assertEqual(request('/api/todo-settings',{'bad_fraction':0})[0],400)
        finally:server.shutdown();server.server_close();thread.join()
    def test_invalid_preferences_states_and_manual_references(self):
        for data in [{'minimum_bad_frames':1.5},{'bad_fraction':0},{'fwhm_unit':'unknown'},{'unexpected':1}]:
            with self.assertRaises(ValueError):self.cat.configure_todos(data)
        with self.assertRaises(ValueError):self.cat.update_todo({'key':'unknown'})
        with self.assertRaises(ValueError):self.cat.update_todo({'action':'create','type':'other','title':'Test','target':'unknown'})
        with self.assertRaises(ValueError):self.cat.update_todo({'action':'create','type':'other','title':'Test','status':'delete'})
