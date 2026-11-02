import json
import tempfile
import unittest
from pathlib import Path
from astrovault.catalog import Catalog
from astrovault.targets import processed_target
from test_catalog import fits

class TargetTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.images=self.root/'images';self.images.mkdir()
        self.cat=Catalog(self.root/'catalog.sqlite3');self.cat.add_root(self.images)
    def tearDown(self):self.temp.cleanup()
    def raster(self,path,target=None,**keys):
        path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'catalog fixture')
        if target is not None:keys['OBJECT']=target
        if keys:Path(str(path)+'.json').write_text(json.dumps(keys))
        return path
    def test_processed_cover_preferred_without_inflating_exposure(self):
        fits(self.images/'raw.fits',OBJECT='M 31')
        fits(self.images/'processed.fits',OBJECT='M 31',AVSTAGE='PROCESSED',EXPTIME=9000)
        self.raster(self.images/'result.PNG','M 31',EXPTIME=12000)
        self.cat.scan();snapshot=self.cat.snapshot();target=snapshot['targets'][0]
        self.assertEqual(target['processed_count'],2)
        self.assertTrue(next(r for r in snapshot['frames'] if r['id']==target['cover_id'])['path'].endswith('.PNG'))
        self.assertEqual(target['exposure'],300);self.assertEqual(snapshot['stats']['exposure'],300)
    def test_raw_and_calibration_assets_never_become_target_covers(self):
        fits(self.images/'raw.fits',OBJECT='M 31');fits(self.images/'master.fits',OBJECT='M 31',IMAGETYP='MASTER FLAT')
        self.raster(self.images/'raw.png','M 31',AVSTAGE='RAW',IMAGETYP='LIGHT')
        self.raster(self.images/'flat.tif','M 31',IMAGETYP='FLAT')
        self.cat.scan();target=self.cat.snapshot()['targets'][0]
        self.assertIsNone(target['cover_id']);self.assertEqual(target['processed_ids'],[])
    def test_filename_and_nearest_folder_suggestions(self):
        fits(self.images/'a.fits',OBJECT='M 31');fits(self.images/'b.fits',OBJECT='M 101')
        self.raster(self.images/'M31_final.jpg')
        self.raster(self.images/'M 101'/'processed'/'final.tif')
        self.cat.scan();snapshot=self.cat.snapshot();targets={t['name']:t for t in snapshot['targets']}
        self.assertEqual(targets['M 31']['processed_count'],1);self.assertEqual(targets['M 101']['processed_count'],1)
        folder=next(f for f in snapshot['frames'] if f['path'].endswith('final.tif'))
        self.assertEqual(folder['target'],'Unassigned');self.assertEqual(folder['display_target'],'M 101')
        self.assertEqual(folder['target_association'],'folder suggestion')
    def test_catalog_number_boundaries_and_ambiguity(self):
        base={'path':str(self.images/'M101_final.png'),'stage':'PROCESSED','kind':'UNKNOWN','target':'Unassigned'}
        self.assertIsNone(processed_target(base,['M 1'],[str(self.images)]))
        self.assertEqual(processed_target(base,['M 1','M 101'],[str(self.images)])[0],'M 101')
        ambiguous=base|{'path':str(self.images/'M31_M42_final.png')}
        self.assertIsNone(processed_target(ambiguous,['M 31','M 42'],[str(self.images)]))
        self.assertIsNone(processed_target(base,['M 101','M101'],[str(self.images)]))
    def test_explicit_metadata_overrides_filename(self):
        self.raster(self.images/'M31_final.jpg','M 42');self.cat.scan();snapshot=self.cat.snapshot()
        self.assertEqual([t['name'] for t in snapshot['targets']],['M 42'])
        self.assertEqual(snapshot['targets'][0]['processed_count'],1)
        self.assertEqual(snapshot['targets'][0]['sessions'],0)
        self.assertEqual(snapshot['stats']['raw_lights'],0)
    def test_missing_processed_file_has_no_cover(self):
        fits(self.images/'raw.fits',OBJECT='M 31');p=self.raster(self.images/'M31.png');self.cat.scan();p.unlink();self.cat.scan()
        self.assertIsNone(self.cat.snapshot()['targets'][0]['cover_id'])
    def test_association_does_not_look_outside_registered_root(self):
        frame={'path':str(self.root/'M31'/'archive'/'result.png'),'target':'Unassigned','stage':'PROCESSED','kind':'UNKNOWN'}
        self.assertIsNone(processed_target(frame,['M 31'],[str(self.root/'M31'/'archive')]))
    def test_campaign_graph_membership_conserves_acquisition_frames(self):
        for i,day in enumerate([20,20,21]):fits(self.images/f'{i}.fits',OBJECT='M 31',**{'DATE-OBS':f'2026-10-{day}T22:00:00Z','HFR':i+1})
        self.raster(self.images/'M31_result.png')
        self.cat.scan();snapshot=self.cat.snapshot();campaign=snapshot['campaigns'][0]
        self.assertEqual(len(campaign['frame_ids']),3);self.assertEqual(len(set(campaign['frame_ids'])),3)
        self.assertEqual(campaign['exposure'],900)
        self.assertNotIn(snapshot['targets'][0]['cover_id'],campaign['frame_ids'])

if __name__=='__main__':unittest.main()
