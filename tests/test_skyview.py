import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from astrovault import skyobjects, skyview
from astrovault.catalog import Catalog
from astrovault.thumbnails import Thumbnailer


class SkyViewTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.catalog = Catalog(Path(folder.name)/'catalog.sqlite3')

    def add(self, number, stage='MASTER', solution=None, analysed=True, size=100):
        with self.catalog.connect() as c:
            c.execute("INSERT INTO frames(id,path,image_index,image_name,kind,stage,target,mtime,size,present,unregistered,raw,metric_meta) VALUES(?,?,0,'','LIGHT',?,'M 31',5,?,1,0,'{}','{}')",
                      (number, f'/x/{number}.xisf', stage, size))
            if analysed:
                c.execute('INSERT INTO sky_analyses(frame_id,mtime,size,revision,analysed,width,height,solution) VALUES(?,5,100,?,?,1000,500,?)',
                          (number, skyobjects.REVISION, 'now', json.dumps(solution) if solution else None))

    def solution(self, step):
        return {'center': [10.7, 41.3], 'origin': [499.5, 249.5], 'matrix': [[-step, 0], [0, -step]]}

    def test_lists_solved_stacks(self):
        self.add(1, solution=self.solution(1/3600))
        self.add(2, stage='RAW', solution=self.solution(1/3600))
        self.add(3)                                       # no position found
        self.add(4, analysed=False)
        self.add(5, solution=self.solution(1/3600), size=7)  # the file has changed since
        self.add(6, solution=self.solution(0.2))          # 200 degrees wide
        found = skyview.overview(self.catalog)
        self.assertEqual(([i['id'] for i in found['images']], found['unsolved'], found['waiting']), ([1], 2, 2))
        corners = found['images'][0]['corners']
        self.assertGreater(corners[0][0], corners[1][0])  # east is left
        self.assertAlmostEqual(corners[0][1]-corners[3][1], 500/3600, 3)

    def test_hides_images(self):
        for n in (1, 2):
            self.add(n, solution=self.solution(1/3600))
        hidden = lambda: {i['id']: i['hidden'] for i in skyview.overview(self.catalog)['images']}
        self.assertEqual(hidden(), {1: False, 2: False})
        skyview.hide(self.catalog, 2, True)
        skyview.hide(self.catalog, 2, True)
        self.assertEqual(hidden(), {1: False, 2: True})
        skyview.hide(Catalog(self.catalog.db), 2, False)
        self.assertEqual(hidden(), {1: False, 2: False})
        for wrong in ((9, True), ('1', True), (True, True), (1, None)):
            with self.assertRaises(ValueError):
                skyview.hide(self.catalog, *wrong)

    def test_prepares_previews(self):
        with tempfile.TemporaryDirectory() as folder:
            thumbnailer, made = Thumbnailer(folder), []

            def render(record, size, stretch, quiet):
                if record['path'].endswith('2.xisf'):
                    raise ValueError('damaged')
                made.append((record['path'], size, stretch, quiet))
            for n in (1, 2, 3):
                self.add(n, solution=self.solution(1/3600))
            previews = skyview.Previews(self.catalog, thumbnailer)
            with mock.patch.object(thumbnailer, 'render', render):
                previews.start([3, 2, 3, 1])
                while previews.status()['running']:
                    time.sleep(.01)
            self.assertEqual(made, [('/x/3.xisf', 384, 'sky', True), ('/x/1.xisf', 384, 'sky', True)])
            self.assertEqual(previews.status(), {'running': False, 'done': 3, 'total': 3, 'failed': 1})
            with self.assertRaises(ValueError):
                previews.start([])
            self.assertFalse(skyview.overview(self.catalog, thumbnailer)['images'][0]['ready'])
            thumbnailer._place(Path('/x/1.xisf'), 0, 5, 100, 384, 'sky').touch()
            self.assertTrue(skyview.overview(self.catalog, thumbnailer)['images'][0]['ready'])

    def test_bundled_sky(self):
        sky = json.loads((Path(skyview.__file__).parent/'data/sky-map.json').read_text(encoding='utf-8'))
        self.assertEqual(sky['stars'][0], [101.287, -16.716, -1.5, 0.0])  # Sirius
        self.assertGreater(len(sky['stars']), 9000)
        self.assertGreater(len(sky['names']), 87)


if __name__ == '__main__':
    unittest.main()
