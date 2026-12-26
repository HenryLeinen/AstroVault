import json
import tempfile
import unittest
from pathlib import Path
from astrovault.catalog import Catalog
from astrovault import selection
from test_catalog import fits

class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.cat=Catalog(self.root/'db');self.cat.add_root(self.root)
        for name,hfr in [('a',1),('b',3),('c',5)]:fits(self.root/(name+'.fits'),HFR=hfr)
        fits(self.root/'other.fits',FILTER='R',OBJECT='M 42',HFR=1)
        self.cat.scan();self.rows=sorted([f for f in self.cat.frames() if f['filter']=='Ha'],key=lambda f:f['path'])
        self.scope={'type':'session','id':'session-'+str(min(f['id'] for f in self.rows))}
    def tearDown(self):self.temp.cleanup()
    def rule(self,**kw):return {'scope':self.scope,'metric':'hfr','filter':'Ha','unit':'as recorded','direction':'min','value':2}|kw
    def test_scope_filter_and_unit_persistence(self):
        selection.update(self.cat,self.rule())
        self.assertEqual(len(selection.state(Catalog(self.cat.db),self.scope)['rules']),1)
        campaign=next(c for c in self.cat.snapshot()['campaigns'] if c['target']=='M 31')
        self.assertEqual(selection.state(self.cat,{'type':'campaign','id':'campaign-'+str(min(campaign['frame_ids']))})['rules'],[])
        other=next(s for s in self.cat.snapshot()['sessions'] if s['target']=='M 42')
        self.assertEqual(selection.state(self.cat,{'type':'session','id':'session-'+str(min(other['frame_ids']))})['rules'],[])
        selection.update(self.cat,self.rule(value=None));self.assertEqual(selection.state(self.cat,self.scope)['rules'],[])
    def test_directions_equality_or_and_missing_measurements(self):
        rules=[self.rule()|{'metric':'hfr'},self.rule(metric='stars',unit='count',direction='max',value=500)]
        a={'filter':'Ha','hfr':2,'stars':500,'metric_meta':{}}
        self.assertEqual(selection.classify(a,rules)['status'],'accepted')
        self.assertEqual(selection.classify(a|{'hfr':1},rules)['reasons'],['hfr'])
        self.assertEqual(selection.classify(a|{'stars':501},rules)['status'],'rejected')
        self.assertEqual(selection.classify(a|{'stars':None},rules)['status'],'unmeasured')
        self.assertEqual(selection.classify(a|{'hfr':1,'stars':None},rules)['status'],'rejected')
        self.assertEqual(selection.classify(a|{'metric_meta':{'hfr':{'unit':'px'}}},rules)['status'],'unmeasured')
        self.assertFalse(selection.classify(a|{'filter':'R'},rules)['reviewed'])
    def test_stacking_set_uses_server_rules_and_persists_snapshot(self):
        selection.update(self.cat,self.rule())
        data={'scope':self.scope,'name':'Accepted Ha','frame_ids':[f['id'] for f in self.rows]}
        manifest=selection.create_set(self.cat,data)
        self.assertEqual(len(manifest['frames']),2);self.assertEqual(manifest['rejected'],1)
        selection.update(self.cat,self.rule(value=10))
        exported=selection.export_set(Catalog(self.cat.db),manifest['id'])
        self.assertEqual(len(exported['frames']),2);self.assertEqual(exported['rules'][0]['value'],2)
        self.assertEqual(selection.export_set(self.cat,manifest['id'],'paths')['count'],2)
        Path(exported['frames'][0]['path']).write_bytes(b'changed')
        with self.assertRaises(ValueError):selection.export_set(self.cat,manifest['id'])
    def test_saved_sets_are_found_again_after_the_archive_moved(self):
        ids=[f['id'] for f in self.rows];manifest=selection.create_set(self.cat,{'scope':self.scope,'name':'Mine','frame_ids':ids[:2]})
        self.assertEqual([(s['name'],s['frame_ids']) for s in selection.saved_for(self.cat,ids)],[('Mine',sorted(ids[:2]))])
        self.assertEqual(selection.saved_for(self.cat,ids[2:]),[])
        for f in manifest['frames']:f['id']+=1000;f['path']='/old/disk/'+Path(f['path']).name
        with self.cat.connect() as c:c.execute('UPDATE stacking_sets SET manifest=?',(json.dumps(manifest),))
        self.assertEqual(selection.saved_for(self.cat,ids)[0]['frame_ids'],sorted(ids[:2]))
        with self.assertRaises(ValueError):selection.saved_for(self.cat,['1'])
    def test_missing_measurement_policy_and_scope_validation(self):
        selection.update(self.cat,self.rule(metric='fwhm',value=2))
        data={'scope':self.scope,'name':'Unknown quality','frame_ids':[f['id'] for f in self.rows]}
        with self.assertRaises(ValueError):selection.create_set(self.cat,data)
        self.assertEqual(len(selection.create_set(self.cat,data|{'include_unmeasured':True})['frames']),3)
        with self.assertRaises(ValueError):selection.create_set(self.cat,data|{'frame_ids':[next(f['id'] for f in self.cat.frames() if f['filter']=='R')]})
        for value in [True,float('nan'),-1,'3']:
            with self.assertRaises(ValueError):selection.update(self.cat,self.rule(value=value))
        with self.assertRaises(ValueError):selection.update(self.cat,self.rule(unit='wrong'))
    def test_set_membership_identity_and_unregister(self):
        ids=[f['id'] for f in self.rows];scope={'type':'set','ids':ids}
        a=selection.state(self.cat,scope)['scope_key'];b=selection.state(self.cat,scope|{'ids':ids[::-1]})['scope_key']
        self.assertEqual(a,b);self.assertNotEqual(a,selection.state(self.cat,scope|{'ids':ids[:2]})['scope_key'])
        manifest=selection.create_set(self.cat,{'scope':scope,'name':'Lights','frame_ids':ids})
        self.cat.unregister_roots(all_roots=True)
        with self.assertRaises(ValueError):selection.export_set(self.cat,manifest['id'])
    def test_sidecar_versions_and_multi_member_path_exports(self):
        path=self.root/'a.fits';side=Path(str(path)+'.json');side.write_text(json.dumps({'HFR':2}))
        self.cat.scan()
        ids=[f['id'] for f in self.rows]
        saved=selection.create_set(self.cat,{'scope':self.scope,'name':'Sidecar lights','frame_ids':ids})
        self.assertEqual(len(selection.export_set(self.cat,saved['id'])['frames']),3)
        with self.cat.connect() as c:
            columns=[r[1] for r in c.execute('PRAGMA table_info(frames)') if r[1]!='id']
            values=['1' if name=='image_index' else name for name in columns]
            c.execute('INSERT INTO frames('+','.join(columns)+') SELECT '+','.join(values)+' FROM frames WHERE id=?',(ids[0],))
        with self.assertRaises(ValueError):selection.export_set(self.cat,saved['id'],'paths')
        self.assertEqual(len(selection.export_set(self.cat,saved['id'])['frames']),3)
        side.write_text(json.dumps({'HFR':20}))
        with self.assertRaises(ValueError):selection.export_set(self.cat,saved['id'])

    def test_stale_rule_revision_cannot_save_a_different_selection(self):
        state=selection.state(self.cat,self.scope)
        selection.update(self.cat,self.rule())
        data={'scope':self.scope,'name':'Reviewed','frame_ids':[f['id'] for f in self.rows],'expected_revision':state['revision']}
        with self.assertRaises(ValueError):selection.create_set(self.cat,data)
        current=selection.state(self.cat,self.scope)
        saved=selection.create_set(self.cat,data|{'expected_revision':current['revision']})
        self.assertEqual(len(saved['frames']),2)
        self.assertIn('hfr',saved['frames'][0]['metrics'])

    def test_http_quality_routes_and_manifest(self):
        import threading
        from http.server import ThreadingHTTPServer
        from http.client import HTTPConnection
        from urllib.parse import urlencode
        from astrovault.__main__ import make_handler
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.cat));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def request(path,data=None):
            c=HTTPConnection('127.0.0.1',server.server_port);c.request('POST' if data else 'GET',path,json.dumps(data) if data else None,{'Content-Type':'application/json'});r=c.getresponse();body=json.loads(r.read());c.close();self.assertEqual(r.status,200,body);return body
        try:
            request('/api/quality-thresholds',self.rule())
            self.assertEqual(len(request('/api/quality-selection?'+urlencode({'scope':json.dumps(self.scope)}))['rules']),1)
            saved=request('/api/stacking-sets',{'scope':self.scope,'name':'HTTP lights','frame_ids':[f['id'] for f in self.rows]})['result']
            self.assertEqual(len(request('/api/stacking-set?id='+saved['id'])['frames']),2)
        finally:server.shutdown();server.server_close();thread.join()


class ProposalTests(unittest.TestCase):
    def frame(self, id, **values):
        return {'id': id, 'night': '2026-01-01', 'target': 'M 31', 'filter': 'L', 'exposure': 120, 'camera': 'cam',
                'metric_meta': {}, 'hfr': 2.0 + id % 3 * 0.05, 'stars': 400 + id % 4 * 5, 'guiding_rms': 0.6, 'eccentricity': 0.4} | values

    def test_outliers_are_compared_within_their_own_group(self):
        from astrovault.proposal import propose
        frames = [self.frame(i) for i in range(1, 9)]
        frames += [self.frame(20, stars=150), self.frame(21, hfr=3.4), self.frame(22, guiding_rms=2.5)]
        # Another night with uniformly worse seeing: no exclusions there.
        frames += [self.frame(30 + i, night='2026-01-02', hfr=3.4 + i * 0.05) for i in range(6)]
        result = propose(frames)
        self.assertEqual({k for k, v in result.items() if v['status'] == 'exclude'}, {20, 21, 22})
        self.assertIn('stars 150 vs median', result[20]['reasons'][0])
        self.assertEqual(result[1]['reasons'], [])

    def test_small_or_unmeasured_groups_are_not_judged(self):
        from astrovault.proposal import propose
        frames = [self.frame(i) for i in range(1, 4)] + [self.frame(3, stars=10)]
        self.assertTrue(all(v['status'] == 'include' and not v['compared'] for v in propose(frames).values()))
        self.assertEqual(propose([self.frame(i, hfr=None, stars=None, guiding_rms=None, eccentricity=None) for i in range(9)])[0]['compared'], [])

    def test_tiny_relative_differences_are_not_flagged_on_a_steady_night(self):
        from astrovault.proposal import propose
        frames = [self.frame(i, hfr=2.0, stars=400) for i in range(1, 9)] + [self.frame(9, hfr=2.2, stars=380)]
        self.assertEqual(propose(frames)[9]['status'], 'include')

    def test_decision_order_threshold_proposal_override(self):
        rules = [{'filter': 'L', 'metric': 'hfr', 'unit': 'as recorded', 'direction': 'max', 'value': 3}]
        suggestion = {1: {'status': 'exclude', 'reasons': ['stars 10 vs median 400 (3%)']}}
        frame = self.frame(1, hfr=2)
        self.assertEqual(selection.decide(frame, rules)['status'], 'accepted')
        proposed = selection.decide(frame, rules, suggestion)
        self.assertEqual((proposed['status'], proposed['reasons'], proposed['proposal']), ('rejected', [], ['stars 10 vs median 400 (3%)']))
        self.assertEqual(selection.decide(frame, rules, suggestion, {1: 'include'})['status'], 'accepted')
        self.assertEqual(selection.decide(frame | {'hfr': 5}, rules, None, {1: 'include'})['status'], 'accepted')
        self.assertEqual(selection.decide(frame, rules, None, {1: 'exclude'})['status'], 'rejected')


class ProposalSetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name); self.cat = Catalog(self.root / 'db'); self.cat.add_root(self.root)
        for i, stars in enumerate([400, 410, 405, 395, 402, 398, 120]):
            fits(self.root / f'l{i}.fits', HFR=2, STARS=stars)
        self.cat.scan(); self.rows = sorted(self.cat.frames(), key=lambda f: f['path'])
        self.scope = {'type': 'set', 'ids': [f['id'] for f in self.rows]}
        self.data = {'scope': self.scope, 'name': 'Proposed', 'frame_ids': self.scope['ids']}
    def tearDown(self): self.temp.cleanup()

    def test_state_returns_proposal_and_sets_apply_it_with_overrides(self):
        bad = self.rows[-1]['id']
        state = selection.state(self.cat, self.scope)
        self.assertEqual(state['proposal'][str(bad)]['status'], 'exclude')
        self.assertEqual(len(selection.create_set(self.cat, self.data)['frames']), 7)
        manifest = selection.create_set(self.cat, self.data | {'use_proposal': True})
        self.assertEqual((len(manifest['frames']), manifest['proposed_exclusions']), (6, 1))
        kept = selection.create_set(self.cat, self.data | {'use_proposal': True, 'overrides': {str(bad): 'include', str(self.rows[0]['id']): 'exclude'}})
        self.assertEqual(len(kept['frames']), 6); self.assertIn(bad, [f['id'] for f in kept['frames']])
        self.assertEqual(kept['overrides'][str(bad)], 'include')

    def test_invalid_overrides_are_refused(self):
        for overrides in [[], {'x': 'include'}, {str(self.rows[0]['id']): 'maybe'}, {'999999': 'include'}]:
            with self.assertRaises(ValueError): selection.create_set(self.cat, self.data | {'overrides': overrides})
        with self.assertRaises(ValueError): selection.create_set(self.cat, self.data | {'use_proposal': 'yes'})
