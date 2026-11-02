import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from astrovault.catalog import Catalog
from astrovault.__main__ import make_handler
from test_catalog import fits


class RootRemovalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.a = self.root/'archive'; self.a.mkdir()
        self.b = self.root/'archive-other'; self.b.mkdir()
        self.cat = Catalog(self.root/'catalog.sqlite3')
        for folder in (self.a, self.b):
            self.cat.add_root(str(folder))
            fits(folder/'light.fits')
        fits(self.a/'masterDark.fits', IMAGETYP='MASTER DARK')
        self.cat.scan()

    def tearDown(self):
        self.temp.cleanup()

    def test_unregister_restores_ids_assignments_links_and_files(self):
        frames = {Path(f['path']).name:f for f in self.cat.frames() if Path(f['path']).parent==self.a}
        light, master = frames['light.fits']['id'], frames['masterDark.fits']['id']
        train = self.cat.add_train({'name':'Saved train'})
        self.cat.assign([light], train)
        self.cat.link(light, master, 'calibration')
        self.cat.unregister_roots(str(self.a))
        self.assertEqual(len(self.cat.frames()), 1)
        self.assertEqual(self.cat.links(), [])
        self.assertEqual(self.cat.snapshot()['stats']['raw_lights'], 1)
        self.assertTrue((self.a/'light.fits').exists())
        self.cat = Catalog(self.cat.db)
        self.assertEqual(len(self.cat.frames()), 1)
        self.cat.add_root(str(self.a))
        restored = next(f for f in self.cat.frames() if f['id']==light)
        self.assertEqual(restored['train_id'], train)
        self.assertEqual(len(self.cat.links()), 1)
        self.cat.scan()
        self.assertEqual({f['id'] for f in self.cat.frames()}, {light, master, next(f['id'] for f in self.cat.frames() if Path(f['path']).parent==self.b)})

    def test_nested_root_and_path_prefix_safety(self):
        nested = self.a/'nested'; nested.mkdir(); fits(nested/'light.fits')
        self.cat.add_root(str(nested)); self.cat.scan()
        self.cat.unregister_roots(str(self.a))
        self.assertEqual({Path(f['path']).parent for f in self.cat.frames()}, {self.b,nested})
        self.cat.unregister_roots(str(nested))
        self.assertEqual({Path(f['path']).parent for f in self.cat.frames()}, {self.b})

    def test_all_folders_is_reversible_and_idempotent(self):
        before = {f['id'] for f in self.cat.frames()}
        result = self.cat.unregister_roots(all_roots=True)
        self.assertEqual(result, {'unregistered_folders':2,'hidden_images':3})
        self.assertEqual(self.cat.roots(), [])
        self.assertEqual(self.cat.snapshot()['frames'], [])
        self.assertEqual(self.cat.asset_library()['masters'], [])
        self.assertEqual(self.cat.unregister_roots(all_roots=True)['hidden_images'], 0)
        for folder in (self.a,self.b): self.cat.add_root(str(folder))
        self.assertEqual({f['id'] for f in self.cat.frames()}, before)

    def test_invalid_request_preserves_registration(self):
        for kwargs in ({}, {'all_roots':'true'}, {'path':str(self.a),'all_roots':True}, {'path':str(self.root/'unknown')}):
            with self.assertRaises(ValueError): self.cat.unregister_roots(**kwargs)
        self.assertEqual(len(self.cat.roots()), 2)

    def test_bulk_registration_is_atomic_and_restores_metadata(self):
        original = {f['id'] for f in self.cat.frames()}
        self.cat.unregister_roots(all_roots=True)
        for paths in [[], [str(self.a),str(self.root/'missing')], [str(self.a),None], 'invalid']:
            with self.assertRaises(ValueError): self.cat.add_roots(paths)
            self.assertEqual(self.cat.roots(), [])
            self.assertEqual(self.cat.frames(), [])
        result = self.cat.add_roots([str(self.a),str(self.a/'.'),str(self.b)])
        self.assertEqual(result, [str(self.a),str(self.b)])
        self.assertEqual({f['id'] for f in self.cat.frames()}, original)

    def test_http_bulk_registration(self):
        self.cat.unregister_roots(all_roots=True)
        server = ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.cat))
        thread = threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        try:
            for body,status in [({'paths':[str(self.a),str(self.root/'missing')]},400),
                                ({'paths':[str(self.a)],'path':str(self.b)},400),
                                ({'paths':[str(self.a),str(self.b)]},200)]:
                c=HTTPConnection('127.0.0.1',server.server_port)
                c.request('POST','/api/roots',json.dumps(body),{'Content-Type':'application/json'})
                r=c.getresponse(); data=json.loads(r.read()); c.close();self.assertEqual(r.status,status,data)
                self.assertEqual(len(self.cat.roots()),2 if status==200 else 0)
        finally:server.shutdown();server.server_close();thread.join()

    def test_http_unregister_single_and_all(self):
        server = ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.cat))
        thread = threading.Thread(target=server.serve_forever,daemon=True); thread.start()
        try:
            for body, remaining in [({'path':str(self.a)},1), ({'all':True},0)]:
                c = HTTPConnection('127.0.0.1',server.server_port)
                c.request('POST','/api/unregister-roots',json.dumps(body),{'Content-Type':'application/json'})
                r=c.getresponse(); data=json.loads(r.read()); c.close()
                self.assertEqual(r.status,200,data)
                self.assertEqual(len(self.cat.roots()),remaining)
        finally:
            server.shutdown(); server.server_close(); thread.join()
