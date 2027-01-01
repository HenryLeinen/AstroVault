import io
import json
import unittest
from unittest import mock
from urllib.error import HTTPError

from astrovault import smallbodies


def answer(kind, code, name, elements, physical=(), **more):
    return {'object': {'kind': kind, 'fullname': name, 'orbit_class': {'code': code}, 'pha': more.pop('pha', False)},
            'phys_par': [{'name': k, 'value': v} for k, v in physical], 'orbit': {'elements': [{'name': k, 'value': v} for k, v in elements]}, **more}


CERES = answer('an', 'MBA', '1 Ceres (A801 AA)', [('e', '0.0797'), ('a', '2.77'), ('q', '2.55'), ('per', '1680')], [('H', '3.34'), ('diameter', '939.4')],
               discovery={'date': '1801-Jan-01', 'who': 'Piazzi, G.', 'location': 'Palermo'})
AMOR = answer('an', 'AMO', '285263 (1998 QE2)', [('e', '0.573'), ('a', '2.42'), ('q', '1.03'), ('per', '1380')], [('H', '17.28')], pha=True)
COMET = answer('cu', 'HYP', 'C/2023 A3 (Tsuchinshan-ATLAS)', [('e', '1'), ('a', '-4.1e+03'), ('q', '0.391'), ('per', None)], [('M1', '8.9')], discovery={})


class SmallBodyTests(unittest.TestCase):
    def test_measured_size_orbit_and_discovery(self):
        r = smallbodies.read(CERES, '(1) Ceres', 'MB>Middle')
        self.assertEqual((r['type'], r['full_name'], r['diameter'], r['hazardous']), ('Dwarf planet', '1 Ceres (A801 AA)', 939.4, False))
        self.assertNotIn('diameter_range', r)
        self.assertAlmostEqual(r['orbit']['years'], 4.6, 1)
        self.assertAlmostEqual(r['orbit']['farthest'], 2.99, 2)
        self.assertEqual(r['discovery'], {'date': '1801-Jan-01', 'by': 'Piazzi, G.', 'place': 'Palermo'})

    def test_size_is_estimated_from_brightness(self):
        r = smallbodies.read(AMOR, '(285263) 1998 QE2')
        small, large = r['diameter_range']
        self.assertAlmostEqual(small, 0.93, 2)
        self.assertAlmostEqual(large, 2.08, 2)
        self.assertEqual((r['type'], r['hazardous']), ('Near-Earth asteroid (Amor)', True))

    def test_comet_that_does_not_return(self):
        r = smallbodies.read(COMET, 'C/2023 A3', 'Comet')
        self.assertEqual((r['type'], r['orbit']), ('Comet on an open orbit', {'nearest': 0.391, 'farthest': None, 'years': None}))
        for missing in ('diameter', 'diameter_range', 'discovery'):
            self.assertNotIn(missing, r)

    def test_type_and_links_without_the_database(self):
        for name, skybot, kind in (('(7) Iris', 'MB>Inner', 'Main-belt asteroid'), ('(433) Eros', 'NEA>Amor', 'Near-Earth asteroid (Amor)'), ('40P', 'Comet', 'Comet'),
                                   ('(134340) Pluto', 'KBO>Resonant>3:2', 'Dwarf planet'), ('2015 UY96', None, 'Asteroid'), ('X', 'something new', 'Asteroid')):
            self.assertEqual(smallbodies.about(name, skybot)['type'], kind, name)
        self.assertEqual([l['url'].split('=')[-1] for l in smallbodies.about('(7) Iris')['links']], ['7', '7'])
        self.assertTrue(all(l['url'].endswith('=C%2F2023%20A3') for l in smallbodies.about('C/2023 A3')['links']))
        self.assertEqual(smallbodies.about('"><script>')['links'][0]['url'].count('<'), 0)

    def test_unexpected_answers(self):
        for odd in ([], None, {}, {'object': None}, {'message': 'more than one', 'list': []}):
            self.assertIsNone(smallbodies.read(odd, '2P'))
        bare = smallbodies.read({'object': {}, 'orbit': None, 'phys_par': [{'name': 'H', 'value': 'nan'}], 'discovery': None}, '(5) Astraea')
        self.assertEqual(bare['type'], 'Asteroid')
        self.assertNotIn('diameter_range', bare)

    def test_asks_with_the_name_only(self):
        asked = []

        def service(request, timeout):
            asked.append(request)
            reply = mock.MagicMock()
            reply.__enter__.return_value.read.return_value = json.dumps(CERES).encode()
            return reply
        with mock.patch.object(smallbodies.urllib.request, 'urlopen', service):
            self.assertEqual(smallbodies.ask('(1) Ceres')['diameter'], 939.4)
        self.assertEqual(asked[0].full_url, smallbodies.SBDB+'?des=1&phys-par=1&discovery=1')
        self.assertEqual(asked[0].headers, {'User-agent': 'asteroid-lookup'})

    def test_unknown_object_and_failing_service(self):
        for code, known in ((400, True), (404, True), (503, False)):
            with mock.patch.object(smallbodies.urllib.request, 'urlopen', side_effect=HTTPError('u', code, 'm', {}, io.BytesIO())):
                if known:
                    self.assertIsNone(smallbodies.ask('X'))
                else:
                    self.assertRaises(OSError, smallbodies.ask, 'X')


if __name__ == '__main__':
    unittest.main()
