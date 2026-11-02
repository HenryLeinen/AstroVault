import json
import tempfile
import threading
import unittest
from pathlib import Path
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from astrovault.catalog import Catalog
from astrovault.folders import browse
from astrovault.__main__ import make_handler

class FolderTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()
    def test_folders_only_unicode_hidden_and_symlinks(self):
        for name in ['.hidden','Nebula & stars','Ästro']:(self.root/name).mkdir()
        (self.root/'raw.fits').write_bytes(b'image')
        (self.root/'alias').symlink_to(self.root/'Ästro',target_is_directory=True)
        (self.root/'broken').symlink_to(self.root/'missing')
        data=browse(str(self.root))
        self.assertEqual({f['name'] for f in data['folders']},{'.hidden','Nebula & stars','Ästro','alias'})
        self.assertEqual(data['parent'],str(self.root.parent))
        self.assertEqual(browse(str(self.root),query='ÄS')['folders'][0]['name'],'Ästro')
        self.assertEqual(browse(str(self.root/'alias'))['path'],str(self.root/'Ästro'))
    def test_pagination_and_empty_directory_selection(self):
        for i in range(205):(self.root/f'folder-{i:03d}').mkdir()
        data=browse(str(self.root),page=1)
        self.assertEqual((data['total'],data['pages'],len(data['folders'])),(205,3,100))
        self.assertEqual(data['folders'][0]['name'],'folder-100')
        self.assertEqual(len(browse(str(self.root),page=100)['folders']),5)
        self.assertEqual(browse(str(self.root/'folder-000'))['folders'],[])
    def test_invalid_and_root_navigation(self):
        with self.assertRaises(ValueError):browse(str(self.root/'missing'))
        with self.assertRaises(ValueError):browse(str(self.root),page=-1)
        self.assertIsNone(browse('/')['parent'])
    def test_http_route_and_error_response(self):
        (self.root/'Images').mkdir()
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(Catalog(self.root/'db')))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            from urllib.parse import urlencode
            for path,status in [(str(self.root),200),(str(self.root/'missing'),400)]:
                c=HTTPConnection('127.0.0.1',server.server_port);c.request('GET','/api/folders?'+urlencode({'path':path,'q':'Images'}))
                r=c.getresponse();data=json.loads(r.read());c.close();self.assertEqual(r.status,status,data)
                if status==200:self.assertEqual([f['name'] for f in data['folders']],['Images'])
        finally:server.shutdown();server.server_close();thread.join()
