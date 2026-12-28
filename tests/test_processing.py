import json
import tempfile
import unittest
from pathlib import Path
from astrovault.catalog import Catalog
from astrovault import processing, selection
from astrovault.archive import session_ref
from test_catalog import fits

class ProcessingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.cat=Catalog(self.root/'db');self.cat.add_root(self.root)
        for name,date in [('light1','2026-10-30T23:00:00'),('light2','2026-10-31T23:00:00')]:fits(self.root/(name+'.fits'),**{'DATE-OBS':date})
        fits(self.root/'output.fits',AVSTAGE='PROCESSED')
        fits(self.root/'stack.fits',AVSTAGE='MASTER',**{'DATE-OBS':'2026-12-01T23:00:00'}) # Another night, so it suggests nothing.
        fits(self.root/'masterDark.fits',IMAGETYP='MASTER DARK')
        fits(self.root/'flat.fits',IMAGETYP='FLAT')
        self.cat.scan();self.frames={Path(f['path']).name:f for f in self.cat.frames()}
        self.refs=[session_ref(s) for s in self.cat.snapshot()['sessions']]
    def tearDown(self):self.temp.cleanup()
    def stack_tasks(self):return [t for t in self.cat.todos()['tasks'] if t['type']=='stack' and t['status']=='open']
    def test_existing_outputs_require_exact_session_confirmation(self):
        self.assertEqual(len(self.stack_tasks()),2)
        self.assertTrue(all(t['existing_outputs'] for t in self.stack_tasks()))
        self.assertTrue(all(t['title']=='Stack this session' for t in self.stack_tasks()))
        processing.assign(self.cat,{'sessions':[self.refs[0]],'outputs':[self.frames['output.fits']['id']]})
        self.assertEqual(len(self.stack_tasks()),1)
        self.assertNotEqual(self.stack_tasks()[0]['session'],self.refs[0])
    def test_stacked_light_is_processing_but_calibration_alone_is_not(self):
        processing.assign(self.cat,{'sessions':self.refs,'masters':[self.frames['masterDark.fits']['id']]})
        self.assertEqual(len(self.stack_tasks()),2)
        processing.assign(self.cat,{'sessions':self.refs,'outputs':[self.frames['stack.fits']['id']]})
        self.assertEqual(self.stack_tasks(),[])
        self.assertEqual(len(self.cat.asset_library()['masters'][0]['sessions']),2)
    def test_missing_provenance_and_unassigned_target_are_restored_by_links(self):
        with self.cat.connect() as c:c.execute("UPDATE frames SET target='Unassigned' WHERE id=?",(self.frames['output.fits']['id'],))
        processing.assign(self.cat,{'sessions':self.refs,'outputs':[self.frames['output.fits']['id']]})
        self.assertEqual(self.stack_tasks(),[])
        snapshot=self.cat.snapshot();output=next(f for f in snapshot['frames'] if f['id']==self.frames['output.fits']['id'])
        self.assertEqual(output['display_target'],'M 31')
        self.assertEqual(output['target_association'],'Confirmed source relationships')
    def test_saved_stacking_inputs_do_not_claim_rejected_lights_as_inputs(self):
        fits(self.root/'excluded.fits');self.cat.scan()
        snapshot=self.cat.snapshot();session=next(s for s in snapshot['sessions'] if self.frames['light1.fits']['id'] in s['frame_ids'])
        manifest=selection.create_set(self.cat,{'scope':{'type':'session','id':session_ref(session)},'name':'Accepted','frame_ids':[self.frames['light1.fits']['id']]})
        processing.assign(self.cat,{'sessions':[session_ref(session)],'outputs':[self.frames['output.fits']['id']],'stacking_set':manifest['id'],'masters':[self.frames['masterDark.fits']['id']]})
        parents={l['parent_id'] for l in self.cat.links() if l['child_id']==self.frames['output.fits']['id'] and l['relation']=='derived_from'}
        self.assertEqual(parents,{self.frames['light1.fits']['id']})
        self.assertEqual(len(self.stack_tasks()),1)
        record=self.cat.processing_records()[0];self.assertEqual(len(record['reviewed_ids']),2);self.assertEqual(len(record['input_ids']),1)
        self.assertEqual(len(Catalog(self.cat.db).processing_records()),1)
    def test_classification_persists_and_is_reversible(self):
        raw=self.frames['light1.fits'];processing.classify(self.cat,{'id':raw['id'],'kind':'LIGHT','stage':'MASTER'})
        self.cat.scan();restored=next(f for f in Catalog(self.cat.db).frames() if f['id']==raw['id'])
        self.assertEqual(restored['stage'],'MASTER');self.assertTrue(restored['classification_override'])
        processing.classify(self.cat,{'id':raw['id'],'stage':None})
        self.assertEqual(next(f for f in self.cat.frames() if f['id']==raw['id'])['stage'],'RAW')
    def test_invalid_and_cyclic_assignment_is_atomic(self):
        with self.assertRaises(ValueError):processing.assign(self.cat,{'sessions':self.refs,'outputs':[self.frames['output.fits']['id']],'masters':[self.frames['flat.fits']['id']]})
        self.assertEqual(self.cat.links(),[])
        self.cat.link(self.frames['light1.fits']['id'],self.frames['output.fits']['id'],'derived_from')
        before=self.cat.links()
        with self.assertRaises(ValueError):processing.assign(self.cat,{'sessions':self.refs,'outputs':[self.frames['output.fits']['id']]})
        self.assertEqual(self.cat.links(),before);self.assertEqual(self.cat.processing_records(),[])
    def test_missing_output_reopens_processing_review(self):
        processing.assign(self.cat,{'sessions':self.refs,'outputs':[self.frames['output.fits']['id']]})
        (self.root/'output.fits').unlink();self.cat.scan();self.assertEqual(len(self.stack_tasks()),2)
    def test_filter_confirmation_and_new_lights_require_separate_review(self):
        fits(self.root/'red.fits',FILTER='R');self.cat.scan()
        session=next(s for s in self.cat.snapshot()['sessions'] if self.frames['light1.fits']['id'] in s['frame_ids']);ref=session_ref(session)
        processing.assign(self.cat,{'sessions':[ref],'filter':'Ha','outputs':[self.frames['output.fits']['id']]})
        self.assertIn(ref,{t['session'] for t in self.stack_tasks()})
        processing.assign(self.cat,{'sessions':[ref],'filter':'R','outputs':[self.frames['output.fits']['id']]})
        self.assertNotIn(ref,{t['session'] for t in self.stack_tasks()})
        fits(self.root/'new.fits');self.cat.scan() # Another light of a stacked filter is not a new task, a new filter is.
        self.assertNotIn(ref,{t['session'] for t in self.stack_tasks()})
        fits(self.root/'green.fits',FILTER='G');self.cat.scan()
        self.assertEqual([t['title'] for t in self.stack_tasks() if t['session']==ref],['Stack the missing filters'])
        self.assertIn(ref,{t['session'] for t in self.stack_tasks()})

    def test_http_assignment_and_classification(self):
        import threading
        from http.server import ThreadingHTTPServer
        from http.client import HTTPConnection
        from astrovault.__main__ import make_handler
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.cat));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            for path,data in [('/api/image-classification',{'id':self.frames['stack.fits']['id'],'kind':'LIGHT','stage':'MASTER'}),('/api/processing-assignment',{'sessions':self.refs,'outputs':[self.frames['stack.fits']['id']]})]:
                c=HTTPConnection('127.0.0.1',server.server_port);c.request('POST',path,json.dumps(data),{'Content-Type':'application/json'});r=c.getresponse();body=json.loads(r.read());c.close();self.assertEqual(r.status,200,body)
            self.assertEqual(self.stack_tasks(),[])
        finally:server.shutdown();server.server_close();thread.join()
