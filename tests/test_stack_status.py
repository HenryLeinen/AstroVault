import json
import tempfile
import unittest
from pathlib import Path
from astrovault.archive import session_ref
from astrovault.catalog import Catalog
from test_catalog import fits


class StackStatusTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        self.cat = Catalog(self.root / 'db'); self.cat.add_root(self.root)
        for night in (1, 2):
            for name in ('L', 'R'):
                fits(self.root / f'{name}{night}.fits', FILTER=name, **{'DATE-OBS': f'2026-10-0{night}T23:00:00'})
        self.cat.scan()

    def tearDown(self): self.temp.cleanup()

    def sessions(self): return {s['night'][-2:]: s for s in self.cat.snapshot()['sessions']}
    def state(self, night): return self.sessions()[night]['stacking']['state']
    def tasks(self, status='open'): return [t for t in self.cat.todos()['tasks'] if t['type'] == 'stack' and t['status'] == status]
    def stack(self, name, **headers):
        fits(self.root / f'{name}.fits', AVSTAGE='MASTER', **{'DATE-OBS': '2026-10-01T23:00:00'} | headers); self.cat.scan()

    def test_evidence_is_judged_per_filter(self):
        self.assertEqual((self.state('01'), self.state('02')), ('none', 'none'))
        self.stack('masterL', FILTER='L')
        first = self.sessions()['01']['stacking']
        self.assertEqual((first['state'], first['filters'], first['open_seconds']), ('partial', {'L': 'possible', 'R': 'none'}, 300))
        self.assertEqual(self.state('02'), 'none')
        self.assertIn('no stack found for R.', next(t['detail'] for t in self.tasks() if '2026-10-01' in t['detail']))
        self.stack('masterR', FILTER='R')
        self.assertEqual(self.state('01'), 'possible')
        self.assertEqual([t['session'] for t in self.tasks()], [session_ref(self.sessions()['02'])])

    def test_confirmed_sources_prove_a_stack(self):
        self.stack('masterL', FILTER='L')
        ids = {Path(f['path']).name: f['id'] for f in self.cat.frames()}
        self.cat.link(ids['masterL.fits'], ids['L1.fits'], 'derived_from'); self.cat.link(ids['masterL.fits'], ids['L2.fits'], 'derived_from')
        self.assertEqual({n: s['stacking']['filters'] for n, s in self.sessions().items()},
                         {'01': {'L': 'stacked', 'R': 'none'}, '02': {'L': 'stacked', 'R': 'none'}})
        self.cat.link(ids['masterL.fits'], ids['R1.fits'], 'derived_from')
        self.assertEqual(self.state('01'), 'stacked')

    def test_decisions_are_shared_with_todo_and_can_be_taken_back(self):
        refs = {n: session_ref(s) for n, s in self.sessions().items()}
        result = self.cat.decide_stacking({'sessions': list(refs.values()), 'decision': 'skip'})
        self.assertEqual(result['states'], {ref: 'skipped' for ref in refs.values()})
        self.assertEqual((self.state('01'), self.tasks(), len(self.tasks('dismissed'))), ('skipped', [], 2))
        self.cat.decide_stacking({'sessions': [refs['01']], 'decision': 'stacked'})
        self.assertEqual((self.state('01'), self.state('02')), ('marked', 'skipped'))
        self.assertEqual(self.cat.decide_stacking({'sessions': list(refs.values()), 'decision': None})['states'][refs['01']], 'none')
        self.assertEqual((self.state('01'), len(self.tasks())), ('none', 2))
        self.cat.update_todo({'key': self.tasks()[0]['key'], 'status': 'done', 'notes': 'Stacked elsewhere'})  # From the Todo page.
        self.assertEqual(sorted((self.state('01'), self.state('02'))), ['marked', 'none'])
        self.cat.decide_stacking({'sessions': list(refs.values()), 'decision': None})
        self.assertEqual(sorted(t['notes'] for t in self.tasks()), ['', 'Stacked elsewhere'])  # Notes survive.

    def test_a_suggested_stack_can_be_confirmed_and_proof_wins(self):
        self.stack('masterAll', FILTER=None)
        ref = session_ref(self.sessions()['01']); self.assertEqual(self.state('01'), 'possible')
        self.cat.decide_stacking({'sessions': [ref], 'decision': 'stacked'})
        self.assertEqual((self.state('01'), len(self.tasks('done'))), ('marked', 1))
        self.cat.decide_stacking({'sessions': [ref], 'decision': 'skip'})
        ids = {Path(f['path']).name: f['id'] for f in self.cat.frames()}
        for name in ('L1.fits', 'R1.fits'): self.cat.link(ids['masterAll.fits'], ids[name], 'derived_from')
        self.assertEqual(self.state('01'), 'stacked')

    def test_invalid_decisions_change_nothing(self):
        ref = session_ref(self.sessions()['01'])
        for data in ({}, {'sessions': []}, {'sessions': [1], 'decision': 'skip'}, {'sessions': [ref], 'decision': 'done'},
                     {'sessions': [ref], 'decision': ['skip']}, {'sessions': [ref, 'session-999'], 'decision': 'skip'}):
            with self.assertRaises(ValueError): self.cat.decide_stacking(data)
        self.assertEqual(self.state('01'), 'none')

    def test_http_decision(self):
        import threading
        from http.client import HTTPConnection
        from http.server import ThreadingHTTPServer
        from astrovault.__main__ import make_handler
        server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.cat))
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        try:
            for decision, status in (('skip', 200), ('nonsense', 400)):
                c = HTTPConnection('127.0.0.1', server.server_port)
                c.request('POST', '/api/session-stacking', json.dumps({'sessions': [session_ref(self.sessions()['01'])], 'decision': decision}), {'Content-Type': 'application/json'})
                r = c.getresponse(); r.read(); c.close(); self.assertEqual(r.status, status)
            self.assertEqual(self.state('01'), 'skipped')
        finally: server.shutdown(); server.server_close(); thread.join()


if __name__ == '__main__': unittest.main()
