import csv
import json
import struct
import tempfile
import unittest
from pathlib import Path
from astrovault.catalog import Catalog
from astrovault.metadata import metadata
from astrovault.quality import extract
from test_catalog import fits
from test_gallery import multi_xisf

class QualityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.images=self.root/'images';self.images.mkdir();self.db=self.root/'catalog.db';self.cat=Catalog(self.db);self.cat.add_root(self.images)
    def tearDown(self):self.temp.cleanup()
    def csv(self,path,rows):
        with path.open('w',newline='') as handle:
            writer=csv.DictWriter(handle,fieldnames=list(rows[0]));writer.writeheader();writer.writerows(rows)
        return path
    def test_aliases_validation_and_weather_fwhm_is_not_frame_fwhm(self):
        values,meta=extract({'NINA:DetectedStars':'123','ECCENTR':'.42','FWHMPixels':'3.2','STARFWHM':8,'HFRPixels':1.5})
        self.assertEqual(values['stars'],123);self.assertEqual(values['eccentricity'],.42);self.assertEqual(values['fwhm'],3.2);self.assertEqual(meta['fwhm']['unit'],'px')
        self.assertIsNone(extract({'STARFWHM':8})[0]['fwhm'])
        values,_=extract({'FWHM':'NaN','STAR_CNT':-1,'ECCENTRI':-1,'HFR':0})
        self.assertTrue(all(values[k] is None for k in ['fwhm','stars','eccentricity','hfr']))
        self.assertEqual(extract({'Stars':0,'Eccentricity':0})[0]['stars'],0)
    def test_hierarch_fits_keywords(self):
        p=fits(self.images/'a.fits')
        raw=p.read_bytes();end=raw.index(b'END'.ljust(80))
        cards=b''.join(s.ljust(80).encode() for s in ['HIERARCH ECCENTRICITY = 0.37','HIERARCH DETECTEDSTARS = 902','HIERARCH FWHMPIXELS = 2.8'])
        p.write_bytes(raw[:end]+cards+raw[end:])
        self.cat.scan();row=self.cat.frames()[0]
        self.assertEqual(row['stars'],902);self.assertEqual(row['eccentricity'],.37);self.assertEqual(row['fwhm'],2.8)
    def test_xisf_native_scalar_properties(self):
        xml=b'<xisf xmlns="http://www.pixinsight.com/xisf"><Image geometry="2:2:1"><FITSKeyword name="IMAGETYP" value="LIGHT"/><Property id="NINA:FWHM" type="Float64" value="3.1"/><Property id="NINA:DetectedStars" type="Int32" value="730"/><Property id="PCL:SubframeSelector:Eccentricity" type="Float64" value="0.39"/></Image></xisf>'
        p=self.images/'native.xisf';p.write_bytes(b'XISF0100'+struct.pack('<I',len(xml))+b'\0'*4+xml)
        self.cat.scan();row=self.cat.frames()[0]
        self.assertEqual((row['fwhm'],row['stars'],row['eccentricity']),(3.1,730,.39))
    def test_auto_history_csv_windows_paths_and_overview_metrics(self):
        fits(self.images/'a.fits');self.csv(self.images/'history.csv',[{'Filename':r'C:\NINA\a.fits','FWHM':3.4,'Stars':723,'Eccentricity':.4,'FWHM Unit':'Arcseconds'}])
        result=self.cat.scan();row=self.cat.frames()[0]
        self.assertEqual((row['fwhm'],row['stars'],row['eccentricity']),(3.4,723,.4))
        self.assertEqual(row['metric_meta']['fwhm']['unit'],'arcsec');self.assertEqual(result['quality']['matched_frames'],1)
        metrics=self.cat.snapshot()['stats']['metrics'];self.assertEqual(metrics['stars']['median'],723);self.assertEqual(metrics['eccentricity']['median'],.4)
    def test_plugin_json_and_explicit_external_export(self):
        fits(self.images/'a.fits');p=self.root/'custom.json';p.write_text(json.dumps([{'FilePath':r'D:\Astro\a.fits','FWHM':2.2,'DetectedStars':805,'Eccentricity':.31}]))
        self.cat.add_quality_export(p);self.cat.scan();row=self.cat.frames()[0]
        self.assertEqual(row['stars'],805);self.assertEqual(row['metric_meta']['stars']['kind'],'export')
        self.assertEqual(row['metric_meta']['stars']['source'],str(p))
    def test_changed_or_removed_exports_do_not_leave_stale_measurements(self):
        fits(self.images/'a.fits');p=self.images/'ImageMetaData.json';p.write_text(json.dumps([{'FilePath':'a.fits','FWHM':2.5}]))
        self.cat.scan();self.assertEqual(self.cat.frames()[0]['fwhm'],2.5)
        p.write_text(json.dumps([{'FilePath':'a.fits','FWHM':4.5}]))
        self.assertEqual(self.cat.scan()['unchanged'],1);self.assertEqual(self.cat.frames()[0]['fwhm'],4.5)
        p.unlink();self.cat.scan();self.assertIsNone(self.cat.frames()[0]['fwhm'])
    def test_embedded_metrics_take_precedence_over_exports(self):
        fits(self.images/'a.fits',FWHM=2.1)
        self.csv(self.images/'history.csv',[{'Filename':'a.fits','FWHM':9,'Stars':321}])
        self.cat.scan();row=self.cat.frames()[0]
        self.assertEqual(row['fwhm'],2.1);self.assertEqual(row['stars'],321)
        self.assertEqual(row['metric_meta']['fwhm']['kind'],'embedded')
    def test_ambiguous_basenames_are_not_joined(self):
        for folder in ['one','two']:
            (self.images/folder).mkdir();fits(self.images/folder/'a.fits')
        self.csv(self.images/'history.csv',[{'Filename':r'C:\old\a.fits','Stars':500}])
        result=self.cat.scan();self.assertEqual(result['quality']['ambiguous_rows'],1);self.assertTrue(all(r['stars'] is None for r in self.cat.frames()))
    def test_conflicting_export_values_remain_unknown(self):
        fits(self.images/'a.fits')
        for i,value in enumerate([2.5,3.5]):self.csv(self.images/f'history{i}.csv',[{'Filename':'a.fits','FWHM':value}])
        result=self.cat.scan();self.assertEqual(result['quality']['conflicting_values'],1);self.assertIsNone(self.cat.frames()[0]['fwhm'])
    def test_multi_image_exports_require_image_index(self):
        multi_xisf(self.images/'multi.xisf')
        p=self.csv(self.images/'history.csv',[{'Filename':'multi.xisf','Stars':500}]);self.assertEqual(self.cat.scan()['quality']['ambiguous_rows'],1)
        self.csv(p,[{'Filename':'multi.xisf','ImageIndex':1,'Stars':500}]);self.cat.scan()
        rows=sorted(self.cat.frames(),key=lambda r:r['image_index']);self.assertIsNone(rows[0]['stars']);self.assertEqual(rows[1]['stars'],500)
    def test_metadata_reader_revision_invalidates_unchanged_cache(self):
        fits(self.images/'a.fits',STARCNT=654);self.cat.scan()
        with self.cat.connect() as c:c.execute('UPDATE frames SET stars=NULL');c.execute("UPDATE catalog_meta SET value='older' WHERE key='metadata_revision'")
        self.cat=Catalog(self.db);self.assertEqual(self.cat.scan()['indexed'],1);self.assertEqual(self.cat.frames()[0]['stars'],654)
    def test_different_units_not_pooled_in_statistics(self):
        fits(self.images/'a.fits');fits(self.images/'b.fits')
        self.csv(self.images/'history.csv',[{'Filename':'a.fits','FWHM':2,'FWHM Unit':'Pixels'},{'Filename':'b.fits','FWHM':4,'FWHM Unit':'Arcseconds'}])
        self.cat.scan();m=self.cat.snapshot()['stats']['metrics']['fwhm']
        self.assertIsNone(m['median']);self.assertEqual(set(m['by_unit']),{'px','arcsec'});self.assertEqual(m['by_unit']['px']['median'],2)
    def test_export_without_shape_measurements_does_not_invent_them(self):
        fits(self.images/'a.fits');self.csv(self.images/'history.csv',[{'Filename':'a.fits','HFR':2.5,'Stars':610}]);self.cat.scan();row=self.cat.frames()[0]
        self.assertEqual(row['stars'],610);self.assertIsNone(row['fwhm']);self.assertIsNone(row['eccentricity'])

    def test_quality_export_registration_and_scan_api(self):
        import threading,time
        from http.server import ThreadingHTTPServer
        from urllib.request import Request,urlopen
        from astrovault.__main__ import make_handler
        fits(self.images/'a.fits');export=self.csv(self.root/'external.csv',[{'Filename':'a.fits','Stars':771,'FWHM':2.9,'Eccentricity':.35}])
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.cat));thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();base=f'http://127.0.0.1:{server.server_port}'
        try:
            request=Request(base+'/api/quality-exports',data=json.dumps({'path':str(export)}).encode(),headers={'Content-Type':'application/json'})
            with urlopen(request) as response:self.assertEqual(response.status,200)
            request=Request(base+'/api/scan',data=b'{}',headers={'Content-Type':'application/json'})
            with urlopen(request) as response:self.assertEqual(response.status,200)
            deadline=time.monotonic()+5
            while True:
                with urlopen(base+'/api/scan') as response:state=json.load(response)
                if not state['running']:break
                if time.monotonic()>deadline:self.fail('Quality scan timed out')
            with urlopen(base+'/api/catalog') as response:data=json.load(response)
            self.assertEqual(data['frames'][0]['stars'],771)
            self.assertEqual(data['frames'][0]['metric_meta']['stars']['kind'],'export')
            self.assertEqual(state['result']['quality']['updated_frames'],1)
        finally:server.shutdown();server.server_close();thread.join()

if __name__=='__main__':unittest.main()
