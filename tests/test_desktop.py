import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from astrovault import __version__, desktop
from astrovault.__main__ import make_handler
from astrovault.catalog import Catalog


class DesktopTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.db = Path(temp.name).resolve()/'catalog.sqlite3'
        patch = mock.patch.object(desktop, 'show'); self.shown = patch.start(); self.addCleanup(patch.stop)

    def serve(self, handler, quit=False):
        server = ThreadingHTTPServer(('127.0.0.1', 0), handler)
        thread = threading.Thread(target=server.serve_forever); thread.start()

        def stop():
            server.shutdown(); server.server_close()
        if quit:
            handler.quit = staticmethod(stop)
        self.addCleanup(thread.join); self.addCleanup(stop)
        return server.server_port

    def handler(self):
        handler = make_handler(Catalog(self.db))
        handler.log_message = lambda *args: None
        return handler

    def place(self, port, version=__version__, database=None):
        with mock.patch.object(desktop, 'PORTS', 1):
            return desktop.place(port, version, database or self.db)

    def test_a_running_one_is_shown_instead_of_started_again(self):
        port = self.serve(self.handler())
        self.assertIsNone(self.place(port))
        self.shown.assert_called_once_with(port)

    def test_an_older_one_is_replaced(self):
        port = self.serve(self.handler(), quit=True)
        self.assertEqual(self.place(port, 'newer'), port)
        self.shown.assert_not_called()
        self.assertIsNone(desktop.running(port))

    def test_another_catalog_or_program_is_left_alone(self):
        port = self.serve(self.handler(), quit=True)
        with self.assertRaises(SystemExit):
            self.place(port, 'newer', self.db.with_name('other.sqlite3'))

        class Other(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200); self.end_headers(); self.wfile.write(b'hello')
            log_message = lambda *args: None
        self.assertEqual(desktop.running(self.serve(Other)), {})
        self.assertIsNotNone(desktop.running(port))

    def test_only_this_installation_is_ended(self):
        port = self.serve(self.handler(), quit=True)
        with mock.patch.object(desktop, 'PORTS', 1):
            with mock.patch.object(desktop.sys, 'prefix', '/another'):
                found = desktop.running(port) | {'program': '/this'}
                with mock.patch.object(desktop, 'running', return_value=found):
                    self.assertTrue(desktop.end(port))
            self.assertIsNotNone(desktop.running(port))
            self.assertTrue(desktop.end(port))
        self.assertIsNone(desktop.running(port))

    def test_ending_needs_the_menu_entry_and_the_same_page(self):
        port = self.serve(self.handler())

        def post(**headers):
            with self.assertRaises(HTTPError) as error:
                urlopen(Request(f'http://127.0.0.1:{port}/api/quit', b'{}', {'Content-Type': 'application/json', **headers}))
            error.exception.close()
            return error.exception.code
        self.assertEqual(post(), 403)
        self.assertEqual(post(Origin='https://attacker.example'), 403)
        self.assertFalse(json.load(urlopen(f'http://127.0.0.1:{port}/api/app'))['quit'])

    def test_output_that_goes_nowhere_is_no_terminal(self):
        with open(desktop.os.devnull, 'w') as nowhere:
            for output in (nowhere, None):
                with mock.patch.object(desktop.sys, 'stdout', output):
                    self.assertFalse(desktop.terminal())

    def test_folders_of_each_system(self):
        with mock.patch.dict(desktop.os.environ, {'LOCALAPPDATA': '/local'}):
            desktop.os.environ.pop('XDG_DATA_HOME', None)
            for system, end in (('linux', '.local/share/astrovault'), ('darwin', 'Library/Application Support/AstroVault'), ('win32', 'local/AstroVault')):
                with mock.patch.object(desktop.sys, 'platform', system):
                    self.assertTrue(desktop.data_folder().as_posix().endswith(end), system)
            desktop.os.environ['XDG_DATA_HOME'] = '/data'
            self.assertEqual(desktop.data_folder(), Path('/data/astrovault'))


if __name__ == '__main__':
    unittest.main()
