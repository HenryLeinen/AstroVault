import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from astrovault import inventory
from astrovault.catalog import Catalog
from test_catalog import fits


class NameTests(unittest.TestCase):
    def test_normalize_ignores_case_punctuation_ascom_and_connection(self):
        self.assertEqual(inventory.normalize('ASCOM ToupTek FilterWheel'), inventory.normalize('ASCOM.ToupTek.FilterWheel'))
        self.assertEqual(inventory.normalize('ATR2600M(USB2.0)'), inventory.normalize('ATR2600M'))
        self.assertNotEqual(inventory.normalize('ATR2600M'), inventory.normalize('ATR2600C'))
        self.assertEqual(inventory.tokens('PegasusAstro FocusCube PA5Q6VPYA'), {'focuscube', 'pa5q6vpya'})


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.cat = Catalog(self.root / 'db.sqlite')
        self.cat.add_root(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def image(self, name, night='2026-10-30', **values):
        return fits(self.root / name, **({'DATE-OBS': night + 'T23:00:00'} | values))

    def scan_usb_variants(self):
        self.image('a.fits', INSTRUME='ATR2600M', XPIXSZ=3.76, FWHEEL='ASCOM ToupTek FilterWheel')
        self.image('b.fits', night='2026-10-31', INSTRUME='ATR2600M(USB2.0)', XPIXSZ=3.76, FWHEEL='ASCOM.ToupTek.FilterWheel')
        self.image('c.fits', INSTRUME='ATR2600C', XPIXSZ=3.76, BAYERPAT='RGGB')
        self.cat.scan()

    def suggestion(self, kind):
        return next(g for g in self.cat.equipment_review()['suggestions'] if g['kind'] == kind)

    def test_review_lists_names_with_evidence_and_suggests_duplicates(self):
        self.scan_usb_variants()
        review = self.cat.equipment_review()
        self.assertEqual(review['summary'], {'names': 6, 'confirmed': 0, 'unreviewed': 6, 'items': 0})
        camera = self.suggestion('camera')
        self.assertEqual((camera['names'], camera['strength']), (['ATR2600M', 'ATR2600M(USB2.0)'], 'strong'))
        self.assertIn('Headers agree on pixel size', ' '.join(camera['pairs'][0]['reasons']))
        self.assertEqual(self.suggestion('filter_wheel')['names'], ['ASCOM ToupTek FilterWheel', 'ASCOM.ToupTek.FilterWheel'])
        reported = {r['name']: r for r in review['reported']}
        self.assertEqual(reported['ATR2600C']['evidence']['bayer'], 'RGGB')
        self.assertEqual(reported['ATR2600M']['keys'], {'INSTRUME': 1})
        self.assertFalse(any('ATR2600C' in g['names'] for g in review['suggestions']))

    def test_merging_names_joins_optical_train_configurations(self):
        self.scan_usb_variants()
        before = self.cat.equipment()['suggestions']
        mono = [g for g in before if g['components']['camera'].startswith('ATR2600M')]
        self.assertEqual(len(mono), 2)
        train = self.cat.add_train({'name': 'Mono', **mono[0]['components']})
        self.cat.set_train_default({'signature': mono[0]['signature'], 'train_id': train})
        unchanged = next(g for g in before if g['components']['camera'] == 'ATR2600C')['signature']
        self.cat.review_equipment({'action': 'confirm', 'kind': 'camera', 'names': ['ATR2600M', 'ATR2600M(USB2.0)'], 'label': 'Altair ATR2600M'})
        self.cat.review_equipment({'action': 'confirm', 'kind': 'filter_wheel', 'names': ['ASCOM ToupTek FilterWheel', 'ASCOM.ToupTek.FilterWheel'], 'label': 'ToupTek wheel'})
        after = self.cat.equipment()
        merged = [g for g in after['suggestions'] if g['components']['camera'] == 'Altair ATR2600M']
        self.assertEqual(len(merged), 1)
        self.assertEqual((len(merged[0]['frame_ids']), merged[0]['sessions'], merged[0]['unreviewed']), (2, 2, ['telescope:Newton']))
        self.assertEqual(merged[0]['components']['filter_wheel'], 'ToupTek wheel')
        self.assertIn('Altair ATR2600M', after['choices']['camera'])
        self.assertNotIn('ATR2600M(USB2.0)', after['choices']['camera'])
        # Unmerged names keep their signature; the merged configuration inherits the default of one of its variants.
        self.assertIn(unchanged, [g['signature'] for g in after['suggestions']])
        self.assertEqual(merged[0]['default_train_id'], train)
        # Applying defaults now also assigns the frames reported under the other name.
        self.assertEqual(self.cat.apply_train_defaults(), 1)
        frames = {Path(f['path']).name: f for f in self.cat.frames()}
        self.assertEqual((frames['a.fits']['train_id'], frames['b.fits']['train_id']), (train, train))
        # The saved train still names a raw camera and wheel, which now count as the confirmed items.
        self.assertEqual(self.cat.set_train_default({'signature': merged[0]['signature'], 'train_id': train})['assigned'], 0)

    def test_separate_unconfirm_rename_and_delete(self):
        self.scan_usb_variants()
        self.cat.review_equipment({'action': 'separate', 'kind': 'camera', 'names': ['ATR2600M', 'ATR2600M(USB2.0)']})
        self.assertFalse(any(g['kind'] == 'camera' for g in self.cat.equipment_review()['suggestions']))
        item = self.cat.review_equipment({'action': 'confirm', 'kind': 'camera', 'names': ['ATR2600M']})['item_id']
        other = self.cat.review_equipment({'action': 'confirm', 'kind': 'camera', 'names': ['ATR2600C'], 'label': 'Color'})['item_id']
        with self.assertRaisesRegex(ValueError, 'Another item'):
            self.cat.review_equipment({'action': 'rename', 'item_id': item, 'label': 'Color'})
        self.cat.review_equipment({'action': 'rename', 'item_id': item, 'label': 'Mono'})
        review = self.cat.equipment_review()
        self.assertEqual({i['name'] for i in review['items']}, {'Mono', 'Color'})
        self.assertEqual(review['summary']['confirmed'], 2)
        # Confirming a separated pair as one device clears the earlier decision.
        self.cat.review_equipment({'action': 'confirm', 'kind': 'camera', 'names': ['ATR2600M(USB2.0)', 'ATR2600M'], 'label': 'Mono'})
        self.assertEqual(next(i for i in self.cat.equipment_review()['items'] if i['name'] == 'Mono')['frames'], 2)
        self.cat.review_equipment({'action': 'unconfirm', 'kind': 'camera', 'name': 'ATR2600M(USB2.0)'})
        self.assertEqual([a['name'] for a in next(i for i in self.cat.equipment_review()['items'] if i['name'] == 'Mono')['aliases']], ['ATR2600M'])
        self.cat.review_equipment({'action': 'unconfirm', 'kind': 'camera', 'name': 'ATR2600C'})
        self.assertNotIn(other, [i['id'] for i in self.cat.equipment_review()['items']])
        self.cat.review_equipment({'action': 'delete', 'item_id': item})
        self.assertEqual(self.cat.equipment_review()['items'], [])
        for bad in ({'action': 'confirm', 'kind': 'lens', 'names': ['x']}, {'action': 'confirm', 'kind': 'camera', 'names': []},
                    {'action': 'separate', 'kind': 'camera', 'names': ['one']}, {'action': 'rename', 'item_id': 999, 'label': 'x'},
                    {'action': 'explode'}):
            with self.assertRaises(ValueError):
                self.cat.review_equipment(bad)

    def test_specs_precedence_and_confirmed_sensor(self):
        self.image('a.fits', INSTRUME='ATR2600M', XPIXSZ=3.76, FOCALLEN=1000.0, APTDIA=200)
        self.cat.scan()
        camera = self.cat.review_equipment({'action': 'confirm', 'kind': 'camera', 'names': ['ATR2600M']})['item_id']
        scope = self.cat.review_equipment({'action': 'confirm', 'kind': 'telescope', 'names': ['Newton']})['item_id']
        items = {i['id']: i for i in self.cat.equipment_review()['items']}
        self.assertEqual(items[camera]['specs']['pixel_size_um'], {'value': 3.76, 'source': 'header', 'agree': 1, 'frames': 1})
        self.assertEqual(items[camera]['specs']['sensor']['value'], 'mono')
        self.assertTrue(items[camera]['specs']['sensor']['presumed'])
        self.assertEqual(items[scope]['specs']['focal_ratio'], {'value': 'f/5', 'source': 'derived'})
        self.cat.review_equipment({'action': 'specs', 'item_id': camera, 'specs': {'pixel_size_um': '3.8', 'sensor': 'color'}})
        specs = next(i for i in self.cat.equipment_review()['items'] if i['id'] == camera)['specs']
        self.assertEqual((specs['pixel_size_um']['value'], specs['pixel_size_um']['source']), ('3.8', 'manual'))
        # A sensor entered in the review is firm evidence for train detection.
        group = self.cat.equipment()['suggestions'][0]
        self.assertEqual((group['sensor'], group['sensor_evidence']), ('color', 'confirmed'))
        mono = self.cat.add_train({'name': 'Mono', 'sensor': 'mono', **group['components']})
        with self.assertRaisesRegex(ValueError, 'sensor'):
            self.cat.set_train_default({'signature': group['signature'], 'train_id': mono})
        self.cat.review_equipment({'action': 'specs', 'item_id': camera, 'specs': {'pixel_size_um': '', 'sensor': ''}})
        self.assertEqual(next(i for i in self.cat.equipment_review()['items'] if i['id'] == camera)['specs']['pixel_size_um']['source'], 'header')
        with self.assertRaisesRegex(ValueError, 'Sensor'):
            self.cat.review_equipment({'action': 'specs', 'item_id': camera, 'specs': {'sensor': 'rgb'}})
        with self.assertRaisesRegex(ValueError, 'Unknown specification'):
            self.cat.review_equipment({'action': 'specs', 'item_id': camera, 'specs': {'focal_length_mm': '1'}})

    def test_research_suggests_only_unknown_fields_and_keeps_entered_values(self):
        self.image('a.fits', INSTRUME='ATR2600M', XPIXSZ=3.76)
        self.cat.scan()
        camera = self.cat.review_equipment({'action': 'confirm', 'kind': 'camera', 'names': ['ATR2600M'], 'label': 'Altair ATR2600M'})['item_id']
        self.cat.review_equipment({'action': 'specs', 'item_id': camera, 'specs': {'manufacturer': 'Altair Astro'}})
        asked = {}

        def fake(url, body, timeout):
            asked.update(body)
            return {'message': {'content': json.dumps({'manufacturer': 'Altair Instruments', 'model': 'ATR2600M', 'sensor_model': 'ATR2600M',
                                                       'adc_bits': 16, 'cooled': True, 'width_px': None})}}
        with mock.patch.object(inventory, '_ask', fake):
            result = self.cat.research_equipment(camera, 'http://ollama', 'model')
        properties = asked['format']['properties']
        self.assertNotIn('pixel_size_um', properties)
        self.assertNotIn('sensor', properties)
        self.assertIn('Pixel size (µm): 3.76', asked['messages'][0]['content'].split('Already known from image headers:')[1])
        self.assertEqual(result['suggested'], ['adc_bits', 'cooled', 'manufacturer', 'model'])
        specs = next(i for i in self.cat.equipment_review()['items'] if i['id'] == camera)['specs']
        self.assertEqual(specs['manufacturer'], {'value': 'Altair Astro', 'source': 'manual'})
        self.assertEqual(specs['adc_bits'], {'value': 16, 'source': 'ai', 'verified': False})
        self.assertNotIn('sensor_model', specs)
        self.cat.review_equipment({'action': 'accept', 'item_id': camera, 'fields': ['adc_bits']})
        self.assertTrue(next(i for i in self.cat.equipment_review()['items'] if i['id'] == camera)['specs']['adc_bits']['verified'])
        with self.assertRaisesRegex(ValueError, 'No suggestion'):
            self.cat.review_equipment({'action': 'accept', 'item_id': camera, 'fields': ['manufacturer']})

        def looping(url, body, timeout):
            if body['options']['temperature'] == 0:
                raise ValueError('Ollama refused the request: {"error":"prediction aborted, token repeat limit reached"}')
            return {'message': {'content': json.dumps({'model': 'ATR2600M', 'sensor_model': 'IMX571 (APS-C size, back-illum'})}}
        with mock.patch.object(inventory, '_ask', looping):
            self.cat.research_equipment(camera, 'http://ollama', 'model')
        self.assertEqual(next(i for i in self.cat.equipment_review()['items'] if i['id'] == camera)['specs']['sensor_model']['value'], 'IMX571')
        with self.assertRaises(ValueError):
            self.cat.research_equipment(999, 'http://ollama', 'model')

    def item(self, name):
        return next(i for i in self.cat.equipment_review()['items'] if i['name'] == name)

    def test_mounts_reported_as_telescope_are_listed_and_detected_as_mounts(self):
        self.image('a.fits', TELESCOP='SkyWatcher HEQ5')
        self.image('b.fits', TELESCOP='Newton 200P HEQ5')
        self.image('c.fits', TELESCOP='Odd rig')
        self.cat.scan()
        reported = {r['name']: r for r in self.cat.equipment_review()['reported']}
        self.assertEqual((reported['SkyWatcher HEQ5']['kind'], reported['SkyWatcher HEQ5']['sources']), ('mount', ['telescope']))
        self.assertEqual(reported['Newton 200P HEQ5']['kind'], 'telescope')
        groups = self.cat.equipment()['suggestions']
        heq5 = next(g for g in groups if g['components']['mount'] == 'SkyWatcher HEQ5')
        self.assertEqual(heq5['components']['telescope'], '')
        # A train saved while the name still counted as a telescope stays compatible.
        train = self.cat.add_train({'name': 'Old', 'telescope': 'SkyWatcher HEQ5', 'camera': 'Camera A'})
        self.assertEqual(self.cat.set_train_default({'signature': heq5['signature'], 'train_id': train})['assigned'], 1)
        self.assertEqual(self.cat.equipment()['moves'], {'telescope': {'SkyWatcher HEQ5': 'mount'}})
        # The user can overrule the guess, and move names the program does not know; the default train carries over.
        self.cat.review_equipment({'action': 'move', 'kind': 'mount', 'names': ['SkyWatcher HEQ5'], 'to': 'telescope'})
        self.cat.review_equipment({'action': 'move', 'kind': 'telescope', 'names': ['Odd rig'], 'to': 'mount'})
        reported = {r['name']: r['kind'] for r in self.cat.equipment_review()['reported']}
        self.assertEqual((reported['SkyWatcher HEQ5'], reported['Odd rig']), ('telescope', 'mount'))
        heq5 = next(g for g in self.cat.equipment()['suggestions'] if g['components']['telescope'] == 'SkyWatcher HEQ5')
        self.assertEqual(heq5['default_train_id'], train)
        for bad in ({'kind': 'mount', 'names': ['Odd rig'], 'to': 'capture_software'}, {'kind': 'mount', 'names': ['nope'], 'to': 'camera'},
                    {'kind': 'mount', 'names': ['Odd rig'], 'to': 'mount'}, {'item_id': 99, 'to': 'mount'}, {'kind': 'mount', 'names': ['Odd rig'], 'to': 'lens'}):
            with self.assertRaises(ValueError):
                self.cat.review_equipment({'action': 'move'} | bad)

    def test_confirmed_device_moves_with_names_and_shared_specs(self):
        self.image('a.fits', TELESCOP='Odd rig')
        self.cat.scan()
        item = self.cat.review_equipment({'action': 'confirm', 'kind': 'telescope', 'names': ['Odd rig'], 'label': 'My mount'})['item_id']
        self.cat.review_equipment({'action': 'specs', 'item_id': item, 'specs': {'manufacturer': 'Acme', 'aperture_mm': '200'}})
        self.cat.review_equipment({'action': 'move', 'item_id': item, 'to': 'mount'})
        moved = self.item('My mount')
        self.assertEqual((moved['id'], moved['kind'], moved['frames'], list(moved['specs'])), (item, 'mount', 1, ['manufacturer']))
        self.assertEqual(self.cat.equipment()['suggestions'][0]['components']['mount'], 'My mount')

    def test_confirmed_mount_like_telescope_name_stays_a_telescope(self):
        self.image('a.fits', TELESCOP='Tube on HEQ5')
        self.cat.scan()
        self.cat.review_equipment({'action': 'move', 'kind': 'mount', 'names': ['Tube on HEQ5'], 'to': 'telescope'})
        self.cat.review_equipment({'action': 'confirm', 'kind': 'telescope', 'names': ['Tube on HEQ5']})
        self.assertEqual(self.item('Tube on HEQ5')['kind'], 'telescope')

    def test_merging_confirmed_devices_keeps_specs_trains_and_defaults(self):
        self.scan_usb_variants()
        keep = self.cat.review_equipment({'action': 'confirm', 'kind': 'camera', 'names': ['ATR2600M'], 'label': 'Keep'})['item_id']
        gone = self.cat.review_equipment({'action': 'confirm', 'kind': 'camera', 'names': ['ATR2600M(USB2.0)'], 'label': 'Gone'})['item_id']
        wheel = self.cat.review_equipment({'action': 'confirm', 'kind': 'filter_wheel', 'names': ['ASCOM ToupTek FilterWheel', 'ASCOM.ToupTek.FilterWheel'], 'label': 'Wheel'})['item_id']
        self.cat.review_equipment({'action': 'separate', 'kind': 'camera', 'names': ['ATR2600M', 'ATR2600M(USB2.0)']})
        self.cat.review_equipment({'action': 'specs', 'item_id': keep, 'specs': {'manufacturer': 'Altair'}})
        self.cat.review_equipment({'action': 'specs', 'item_id': gone, 'specs': {'manufacturer': 'Other', 'adc_bits': '16'}})
        group = next(g for g in self.cat.equipment()['suggestions'] if g['components']['camera'] == 'Gone')
        train = self.cat.add_train({'name': 'T', **group['components']})
        self.cat.set_train_default({'signature': group['signature'], 'train_id': train})
        for bad in ({'into': gone}, {'into': wheel}, {'into': 999}, {}):
            with self.assertRaises(ValueError):
                self.cat.review_equipment({'action': 'merge', 'item_id': gone} | bad)
        self.assertEqual(self.item('Gone')['frames'], 1)
        self.cat.review_equipment({'action': 'merge', 'item_id': gone, 'into': keep})
        merged = self.item('Keep')
        self.assertEqual((merged['id'], merged['frames']), (keep, 2))
        self.assertEqual((merged['specs']['manufacturer']['value'], merged['specs']['adc_bits']['value']), ('Altair', '16'))
        self.assertNotIn(gone, [i['id'] for i in self.cat.equipment_review()['items']])
        # The train saved with the old device name still fits, and its default now covers the merged configuration.
        group = next(g for g in self.cat.equipment()['suggestions'] if g['components']['camera'] == 'Keep')
        self.assertEqual((len(group['frame_ids']), group['default_train_id']), (2, train))
        self.cat.set_train_default({'signature': group['signature'], 'train_id': train})

    def test_software_categories_and_manual_items(self):
        history = '<ProcessingHistory><instance class="BlurXTerminator"/><instance class="StarAlignment"><parameter value="StarXTerminator"/></instance></ProcessingHistory>'
        self.image('a.fits', SWCREATE='N.I.N.A. 3.1.2.9001 (x64)')
        self.image('b.fits', SWCREATE='N.I.N.A. 2.0.0.3001')
        image = self.image('c.fits', AVSTAGE='PROCESSED', PROGRAM='Siril 1.2.0')
        Path(str(image) + '.json').write_text(json.dumps({'PixInsight:ProcessingHistory': history}))
        self.cat.scan()
        review = self.cat.equipment_review()
        found = {(r['kind'], r['name']): r['frames'] for r in review['reported'] if r['kind'].endswith('software')}
        self.assertEqual(found, {('capture_software', 'N.I.N.A.'): 2, ('processing_software', 'PixInsight'): 1,
                                 ('processing_software', 'BlurXTerminator'): 1, ('processing_software', 'Siril'): 1})
        self.cat.review_equipment({'action': 'confirm', 'kind': 'capture_software', 'names': ['N.I.N.A.']})
        self.assertEqual(self.item('N.I.N.A.')['specs']['versions']['value'], '2.0.0.3001, 3.1.2.9001')
        manual = self.cat.review_equipment({'action': 'add', 'kind': 'processing_software', 'label': 'AutoStakkert!'})['item_id']
        self.cat.review_equipment({'action': 'add', 'kind': 'mount', 'label': 'NYX-101'})
        self.assertEqual(self.item('AutoStakkert!')['frames'], 0)
        self.assertIn('NYX-101', self.cat.equipment()['choices']['mount'])
        with self.assertRaisesRegex(ValueError, 'already'):
            self.cat.review_equipment({'action': 'add', 'kind': 'mount', 'label': 'NYX-101'})
        self.cat.review_equipment({'action': 'delete', 'item_id': manual})
        self.assertNotIn('AutoStakkert!', [i['name'] for i in self.cat.equipment_review()['items']])
        # Software never becomes part of an optical train.
        self.assertFalse(any(k.endswith('software') for g in self.cat.equipment()['suggestions'] for k in g['components']))

    def test_image_software_tags_and_one_time_reread(self):
        from PIL import Image, PngImagePlugin
        info = PngImagePlugin.PngInfo()
        info.add_text('Software', 'RegiStax File Version: 6.1.0.8')
        info.add_itxt('XML:com.adobe.xmp', '<x xmp:CreatorTool="Adobe Lightroom 7.1 (Windows)"/>', zip=True)
        picture = Image.new('RGB', (4, 4))
        picture.save(self.root / 'a.png', pnginfo=info)
        exif = Image.Exif()
        exif[305] = 'GIMP 2.10.36'
        picture.save(self.root / 'b.jpg', exif=exif)
        picture.save(self.root / 'c.tif', software='DeepSkyStacker 5.1.5')
        exif[305] = 'Ver.01.30'
        picture.save(self.root / 'camera.jpg', exif=exif)
        (self.root / 'broken.png').write_bytes(b'not an image')
        self.image('a.fits')
        self.assertEqual(self.cat.scan()['errors'], [])
        self.assertEqual({r['name'] for r in self.cat.equipment_review()['reported'] if r['kind'] == 'processing_software'},
                         {'RegiStax', 'Adobe Lightroom', 'GIMP', 'DeepSkyStacker'})
        # An older catalog reads its raster images once more; FITS files stay unchanged.
        with self.cat.connect() as c:
            c.execute("DELETE FROM catalog_meta WHERE key='image_software'")
        cat = Catalog(self.cat.db)
        result = cat.scan()
        self.assertEqual((result['indexed'], result['unchanged']), (5, 1))
        self.assertEqual(Catalog(self.cat.db).scan()['indexed'], 0)

    def test_split_shared_name_by_camera(self):
        dotted, spaced = 'ASCOM.ToupTek.FilterWheel', 'ASCOM ToupTek FilterWheel'
        self.image('a.fits', INSTRUME='ATR585M', XPIXSZ=2.9, FWHEEL=dotted)
        self.image('b.fits', INSTRUME='ATR2600M', XPIXSZ=3.76, FWHEEL=dotted)
        self.image('c.fits', INSTRUME='ATR2600M(USB2.0)', XPIXSZ=3.76, FWHEEL=spaced)
        self.cat.scan()
        self.cat.review_equipment({'action': 'confirm', 'kind': 'camera', 'names': ['ATR2600M', 'ATR2600M(USB2.0)'], 'label': 'Big'})
        wheel = next(r for r in self.cat.equipment_review()['reported'] if r['name'] == dotted)
        self.assertEqual({c['name'] for c in wheel['cameras']}, {'ATR585M', 'Big'})
        # A default train saved before the split must survive it.
        group = next(g for g in self.cat.equipment()['suggestions'] if g['components']['camera'] == 'ATR585M')
        train = self.cat.add_train({'name': 'Small', **group['components']})
        self.cat.set_train_default({'signature': group['signature'], 'train_id': train})
        for bad in ({'kind': 'telescope', 'devices': {'Big': 'x'}}, {'devices': {}}, {'devices': {'Big': ' '}}, {'devices': None}):
            with self.assertRaises(ValueError):
                self.cat.review_equipment({'action': 'split', 'kind': 'filter_wheel', 'names': [dotted]} | bad)
        self.cat.review_equipment({'action': 'split', 'kind': 'filter_wheel', 'names': [dotted, spaced], 'devices': {'ATR585M': 'Small wheel', 'Big': 'Medium wheel'}})
        groups = {g['components']['camera']: g for g in self.cat.equipment()['suggestions']}
        self.assertEqual({c: g['components']['filter_wheel'] for c, g in groups.items()}, {'ATR585M': 'Small wheel', 'Big': 'Medium wheel'})
        self.assertFalse(any(u.startswith('filter_wheel') for g in groups.values() for u in g['unreviewed']))
        self.assertEqual(groups['ATR585M']['default_train_id'], train)
        self.cat.set_train_default({'signature': groups['ATR585M']['signature'], 'train_id': train})
        with self.assertRaisesRegex(ValueError, 'filter_wheel'):
            wrong = self.cat.add_train({'name': 'Wrong', 'telescope': 'Newton', 'camera': 'ATR585M', 'filter_wheel': 'Medium wheel'})
            self.cat.set_train_default({'signature': groups['ATR585M']['signature'], 'train_id': wrong})
        self.assertEqual((self.item('Small wheel')['frames'], self.item('Medium wheel')['frames']), (1, 2))
        self.assertFalse(any(g['kind'] == 'filter_wheel' for g in self.cat.equipment_review()['suggestions']))
        with self.assertRaisesRegex(ValueError, 'Undo the split'):
            self.cat.review_equipment({'action': 'confirm', 'kind': 'filter_wheel', 'names': [dotted]})
        # Renaming the camera keeps the rule; a camera without a rule is asked about.
        self.cat.review_equipment({'action': 'rename', 'item_id': self.item('Big')['id'], 'label': 'Bigger'})
        self.assertEqual(self.item('Medium wheel')['frames'], 2)
        self.image('d.fits', INSTRUME='New camera', FWHEEL=dotted)
        self.cat.scan()
        wheel = {r['name']: r['reviewed'] for r in self.cat.equipment_review()['reported'] if r['kind'] == 'filter_wheel'}
        self.assertEqual(wheel, {dotted: False, spaced: True})
        # Merging the two devices keeps their frames; undoing the split removes the devices it created.
        self.cat.review_equipment({'action': 'merge', 'item_id': self.item('Small wheel')['id'], 'into': self.item('Medium wheel')['id']})
        self.assertEqual(self.item('Medium wheel')['frames'], 3)
        self.cat.review_equipment({'action': 'unsplit', 'kind': 'filter_wheel', 'names': [dotted, spaced]})
        self.assertFalse(any(r['reviewed'] for r in self.cat.equipment_review()['reported'] if r['kind'] == 'filter_wheel'))
        # A device confirmed first can be split too; undoing that leaves nothing behind.
        self.cat.review_equipment({'action': 'delete', 'item_id': self.item('Medium wheel')['id']}) if any(i['name'] == 'Medium wheel' for i in self.cat.equipment_review()['items']) else None
        self.cat.review_equipment({'action': 'confirm', 'kind': 'filter_wheel', 'names': [dotted, spaced], 'label': 'One wheel'})
        self.cat.review_equipment({'action': 'split', 'kind': 'filter_wheel', 'names': [dotted, spaced], 'devices': {'ATR585M': 'S', 'Bigger': 'M'}})
        self.cat.review_equipment({'action': 'unsplit', 'kind': 'filter_wheel', 'names': [dotted, spaced]})
        self.assertFalse([i['name'] for i in self.cat.equipment_review()['items'] if i['kind'] == 'filter_wheel'])

    def test_http_review_routes(self):
        import threading
        from http.client import HTTPConnection
        from http.server import ThreadingHTTPServer
        from astrovault.__main__ import make_handler
        self.scan_usb_variants()
        server = ThreadingHTTPServer(('127.0.0.1', 0), make_handler(self.cat))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def request(path, data=None):
            connection = HTTPConnection('127.0.0.1', server.server_port)
            connection.request('POST' if data else 'GET', path, json.dumps(data) if data else None, {'Content-Type': 'application/json'} if data else {})
            response = connection.getresponse()
            payload = json.loads(response.read())
            connection.close()
            return response.status, payload
        try:
            status, review = request('/api/equipment-review')
            self.assertEqual((status, review['summary']['unreviewed']), (200, 6))
            status, result = request('/api/equipment-review', {'action': 'confirm', 'kind': 'camera', 'names': ['ATR2600M', 'ATR2600M(USB2.0)']})
            self.assertEqual(status, 200)
            self.assertEqual(request('/api/equipment-review')[1]['summary']['confirmed'], 2)
            self.assertEqual(request('/api/equipment-review', {'action': 'explode'})[0], 400)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    unittest.main()
