import tempfile
import unittest
from pathlib import Path
from astrovault.catalog import Catalog
from astrovault.monthly import aggregate
from test_catalog import fits

class MonthlyTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.images=self.root/'images';self.images.mkdir();self.cat=Catalog(self.root/'catalog.db');self.cat.add_root(self.images)
    def tearDown(self):self.temp.cleanup()
    def test_month_totals_and_target_cells_conserve_integration(self):
        values=[('M 31','2026-01-02T22:00:00Z',300),('M 31','2026-01-03T22:00:00Z',600),('M 42','2026-01-04T22:00:00Z',1800),('M 31','2026-02-10T22:00:00Z',1200)]
        for i,(target,observed,exposure) in enumerate(values):fits(self.images/f'{i}.fits',OBJECT=target,EXPTIME=exposure,**{'DATE-OBS':observed})
        self.cat.scan();snapshot=self.cat.snapshot();year=snapshot['stats']['monthly']['years']['2026']
        self.assertEqual(len(year['months']),12);self.assertEqual(year['months'][0]['exposure'],2700);self.assertEqual(year['months'][1]['exposure'],1200)
        self.assertEqual(year['months'][0]['targets'],2);self.assertEqual(year['active_months'],2)
        self.assertEqual(sum(m['exposure'] for m in year['months']),snapshot['stats']['years']['2026'])
        self.assertEqual(sum(t['exposure'] for t in year['targets']),3900)
        target=next(t for t in year['targets'] if t['name']=='M 31');self.assertEqual(target['months'][0]['frames'],2);self.assertEqual(target['months'][1]['exposure'],1200)
        self.assertEqual(target['months'][2]['frames'],0)
    def test_utc_start_month_is_independent_of_observing_night(self):
        fits(self.images/'night.fits',**{'DATE-OBS':'2026-02-01T00:30:00Z'})
        fits(self.images/'offset.fits',**{'DATE-OBS':'2026-12-31T23:30:00-02:00'})
        self.cat.scan();snapshot=self.cat.snapshot();monthly=snapshot['stats']['monthly']
        self.assertEqual(monthly['years']['2026']['months'][1]['frames'],1)
        self.assertEqual(monthly['years']['2027']['months'][0]['frames'],1)
        self.assertTrue(any(s['night']=='2026-01-31' for s in snapshot['sessions']))
    def test_undated_and_unknown_exposure_are_explicit(self):
        fits(self.images/'undated.fits',**{'DATE-OBS':None})
        fits(self.images/'unknown.fits',EXPTIME=None,**{'DATE-OBS':'2026-03-01T22:00:00Z'})
        self.cat.scan();monthly=self.cat.snapshot()['stats']['monthly'];year=monthly['years']['2026'];bucket=year['months'][2]
        self.assertEqual(monthly['undated_frames'],1);self.assertEqual(bucket['frames'],1)
        self.assertEqual(bucket['exposure'],0);self.assertEqual(bucket['unknown_exposure'],1)
        self.assertEqual(year['active_months'],1);self.assertEqual(year['targets'][0]['months'][2]['unknown_exposure'],1)
    def test_calibration_processed_missing_and_errors_excluded(self):
        fits(self.images/'light.fits');fits(self.images/'dark.fits',IMAGETYP='DARK');fits(self.images/'processed.fits',AVSTAGE='PROCESSED',EXPTIME=9000)
        fits(self.images/'master.fits',AVSTAGE='MASTER',EXPTIME=9000)
        gone=fits(self.images/'gone.fits');self.cat.scan();gone.unlink();self.cat.scan()
        year=self.cat.snapshot()['stats']['monthly']['years']['2026']
        self.assertEqual(year['frames'],1);self.assertEqual(year['exposure'],300)
    def test_leap_day_and_zero_exposure_are_retained(self):
        fits(self.images/'leap.fits',EXPTIME=0,**{'DATE-OBS':'2024-02-29T22:00:00Z'});self.cat.scan()
        year=self.cat.snapshot()['stats']['monthly']['years']['2024']
        self.assertEqual(year['months'][1]['frames'],1);self.assertEqual(year['months'][1]['unknown_exposure'],0)
        self.assertEqual(year['active_months'],1)
    def test_empty_archive_has_no_invented_year(self):
        self.assertEqual(self.cat.snapshot()['stats']['monthly'],{'years':{},'undated_frames':0,'time_basis':'UTC acquisition start'})
    def test_direct_aggregator_excludes_invalid_records(self):
        base={'kind':'LIGHT','stage':'RAW','present':1,'scan_error':None,'observed':'2026-01-01T00:00:00Z','target':'M 31','exposure':60}
        result=aggregate([base,base|{'present':0},base|{'scan_error':'bad'},base|{'stage':'PROCESSED'},base|{'exposure':float('nan')}])
        year=result['years']['2026'];self.assertEqual(year['frames'],2);self.assertEqual(year['exposure'],60);self.assertEqual(year['unknown_exposure'],1)

if __name__=='__main__':unittest.main()
