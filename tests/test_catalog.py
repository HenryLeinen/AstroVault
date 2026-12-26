import json
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from http.server import ThreadingHTTPServer
from urllib.request import urlopen, Request
from urllib.error import HTTPError
from astrovault.catalog import Catalog
from astrovault.metadata import metadata
from astrovault.__main__ import make_handler

def fits(path, **headers):
    data = {'SIMPLE':'T','BITPIX':16,'NAXIS':2,'NAXIS1':2,'NAXIS2':2,
            'IMAGETYP':'LIGHT','OBJECT':'M 31','DATE-OBS':'2026-10-30T23:00:00',
            'EXPTIME':300,'INSTRUME':'Camera A','TELESCOP':'Newton',
            'FILTER':'Ha','GAIN':100,'OFFSET':20,'XBINNING':1,'YBINNING':1,
            'CCD-TEMP':-10,'READMODE':'Mode 1'} | headers
    cards=[]
    for k,v in data.items():
        if v is None: continue
        val="'"+v.replace("'","''")+"'" if isinstance(v,str) else str(v)
        cards.append(f'{k:<8}= {val}'.ljust(80).encode())
    blob=b''.join(cards)+b'END'.ljust(80)
    path.write_bytes(blob.ljust((len(blob)+2879)//2880*2880,b' ')+b'\0'*2880)
    return path

class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name)
        self.images=self.root/'images'
        self.images.mkdir()
        self.cat=Catalog(self.root/'db.sqlite')
        self.cat.add_root(self.images)
    def tearDown(self): self.temp.cleanup()
    def test_scan_idempotent_and_preserves_sources(self):
        path=fits(self.images/'a.fits'); before=path.read_bytes()
        self.assertEqual(self.cat.scan()['indexed'],1)
        self.assertEqual(self.cat.scan()['unchanged'],1)
        self.assertEqual(len(self.cat.frames()),1)
        self.assertEqual(path.read_bytes(),before)
    def test_nights_campaigns_and_raw_exposure_only(self):
        fits(self.images/'a.fits',**{'DATE-OBS':'2026-10-30T23:00:00'})
        fits(self.images/'b.fits',**{'DATE-OBS':'2026-10-31T02:00:00'})
        fits(self.images/'c.fits',**{'DATE-OBS':'2026-10-31T23:00:00'})
        fits(self.images/'processed.fits',AVSTAGE='PROCESSED',EXPTIME=900)
        fits(self.images/'dark.fits',IMAGETYP='MASTER DARK')
        self.cat.scan(); s=self.cat.snapshot()
        self.assertEqual(s['stats']['exposure'],900)
        self.assertEqual(len(s['sessions']),2)
        self.assertEqual(s['campaigns'][0]['nights'],2)
    def test_dst_boundary(self):
        fits(self.images/'dst.fits',**{'DATE-OBS':'2026-10-25T01:30:00Z'})
        self.cat.scan()
        self.assertEqual(self.cat.frames()[0]['night'],'2026-10-24')
    def test_setting_change_forces_reindex(self):
        fits(self.images/'a.fits',**{'DATE-OBS':'2026-10-31T02:00:00Z'})
        self.cat.scan();self.cat.configure({'night_boundary_hour':0});self.cat.scan()
        self.assertEqual(self.cat.frames()[0]['night'],'2026-10-31')
    def test_pier_side_of_lights(self):
        for name,side in (('a','East'),('b','pierWest'),('c','Unknown'),('d',None)):
            fits(self.images/f'pier-{name}.fits',IMAGETYP='LIGHT',OBJECT='M31',**({'PIERSIDE':side} if side else {}))
        fits(self.images/'pier-dark.fits',IMAGETYP='DARK',PIERSIDE='East')
        self.cat.scan()
        self.assertEqual({Path(f['path']).stem:f.get('pier_side') for f in self.cat.snapshot()['frames'] if 'pier-' in f['path']},{'pier-a':'E','pier-b':'W','pier-c':None,'pier-d':None,'pier-dark':None})
    def test_menu_is_saved_and_checked(self):
        import re
        from astrovault.catalog import MENU
        page=(Path(__file__).parents[1]/'astrovault/static/index.html').read_text(encoding='utf-8')
        self.assertEqual(set(re.findall('data-page="([^"]+)"',page.split('</nav>')[0]))-{'overview','settings'},MENU)
        self.assertIsNone(self.cat.settings()['menu'])
        menu={'order':['todo','targets'],'hidden':['trains']};self.cat.configure({'menu':menu})
        self.cat.configure({'campaign_gap_days':2})
        self.assertEqual(Catalog(self.cat.db).snapshot()['settings']['menu'],menu)
        for bad in ([],'x',{},{'order':[]},{'order':['settings'],'hidden':[]},{'order':[],'hidden':['overview']},{'order':['todo','todo'],'hidden':[]},{'order':[1],'hidden':[]},{'order':[],'hidden':[[]]}):
            with self.assertRaises(ValueError):self.cat.configure({'menu':bad})
        self.assertEqual(self.cat.settings()['menu'],menu)
        self.assertIsNone(self.cat.configure({'menu':None})['menu'])
    def test_unknown_date_not_invented(self):
        fits(self.images/'a.fits',**{'DATE-OBS':None})
        self.cat.scan(); s=self.cat.snapshot()
        self.assertEqual(s['stats']['missing_dates'],1)
        self.assertEqual(s['sessions'],[])
    def test_calibration_rejects_mismatch_and_flags_unknowns(self):
        fits(self.images/'light.fits')
        fits(self.images/'dark.fits',IMAGETYP='MASTER DARK')
        fits(self.images/'bad.fits',IMAGETYP='DARK',EXPTIME=60)
        fits(self.images/'unknown.fits',IMAGETYP='BIAS',GAIN=None)
        self.cat.scan();light=next(f for f in self.cat.frames() if f['kind']=='LIGHT')
        candidates=self.cat.candidates(light['id'])
        self.assertEqual(len(candidates),2)
        dark=next(c for c in candidates if c['kind']=='DARK')
        self.assertEqual(dark['status'],'compatible metadata')
        self.assertIn('gain',next(c for c in candidates if c['kind']=='BIAS')['unknown'])
    def test_flats_always_need_review_and_filter_must_match(self):
        fits(self.images/'light.fits');fits(self.images/'flat.fits',IMAGETYP='FLAT')
        fits(self.images/'bad.fits',IMAGETYP='FLAT',FILTER='R')
        self.cat.scan();light=next(f for f in self.cat.frames() if f['kind']=='LIGHT')
        candidates=self.cat.candidates(light['id'])
        self.assertEqual(len(candidates),1)
        self.assertEqual(candidates[0]['status'],'review')
        self.assertIn('train_id',candidates[0]['unknown'])
    def test_missing_file_excluded_and_offline_root_retained(self):
        p=fits(self.images/'a.fits');self.cat.scan();p.unlink();self.cat.scan()
        self.assertFalse(self.cat.frames()[0]['present'])
        fits(p);self.cat.scan();self.images.rename(self.root/'offline')
        self.assertEqual(self.cat.scan()['offline_roots'],[str(self.images)])
        self.assertTrue(self.cat.frames()[0]['present'])
    def test_sidecar_overrides_and_assignment_survive_rescan(self):
        p=fits(self.images/'a.fits');self.cat.scan()
        id=self.cat.add_train({'name':'Setup A','mount':'Mount 1','guide_camera':'Guide A'})
        self.cat.assign([self.cat.frames()[0]['id']],id)
        Path(str(p)+'.json').write_text(json.dumps({'OBJECT':'M 33','AVSTAGE':'PROCESSED'}))
        self.cat.scan();row=self.cat.frames()[0]
        self.assertEqual(row['target'],'M 33');self.assertEqual(row['train_id'],id)
        self.assertEqual(self.cat.snapshot()['stats']['exposure'],0)
    def test_corrupt_file_does_not_abort_scan(self):
        (self.images/'bad.fits').write_bytes(b'invalid')
        fits(self.images/'good.fits');r=self.cat.scan()
        self.assertEqual(len(r['errors']),1);self.assertEqual(r['indexed'],1)
    def test_relationship_cycle_rejected(self):
        fits(self.images/'a.fits');fits(self.images/'b.fits');self.cat.scan()
        a,b=[r['id'] for r in self.cat.frames()]
        self.cat.link(a,b,'derived_from')
        with self.assertRaisesRegex(ValueError,'cycle'):self.cat.link(b,a,'derived_from')
    def test_xisf_header_without_loading_pixels(self):
        xml=b'<xisf><Image geometry="6248:4176:1"><FITSKeyword name="OBJECT" value="M 42"/><FITSKeyword name="IMAGETYP" value="LIGHT"/></Image></xisf>'
        p=self.images/'test.xisf';p.write_bytes(b'XISF0100'+struct.pack('<I',len(xml))+b'\0'*4+xml)
        self.cat.scan();row=self.cat.frames()[0]
        self.assertEqual(row['width'],6248);self.assertEqual(row['target'],'M 42')
    def test_nan_not_stored_as_metric(self):
        fits(self.images/'a.fits',HFR='NaN');self.cat.scan()
        self.assertIsNone(self.cat.frames()[0]['hfr'])
    def test_processed_png_without_metadata_remains_unassigned(self):
        (self.images/'final.png').write_bytes(b'placeholder')
        self.cat.scan();r=self.cat.frames()[0]
        self.assertEqual(r['stage'],'PROCESSED');self.assertEqual(r['target'],'Unassigned')
    def test_http_api_and_origin_guard(self):
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.cat))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f'http://127.0.0.1:{server.server_port}'
        try:
            with urlopen(base+'/') as r:self.assertIn(b'AstroVault',r.read())
            with urlopen(base+'/api/catalog') as r:self.assertEqual(json.load(r)['stats']['raw_lights'],0)
            request=Request(base+'/api/roots',data=json.dumps({'path':str(self.images)}).encode(),headers={'Content-Type':'application/json','Origin':'https://example.com'})
            with self.assertRaises(HTTPError) as e:urlopen(request)
            self.assertEqual(e.exception.code,403)
            request=Request(base+'/api/catalog',headers={'Host':'malicious.test'})
            with self.assertRaises(HTTPError) as e:urlopen(request)
            self.assertEqual(e.exception.code,403)
        finally:
            server.shutdown();server.server_close();thread.join()
    def test_snapshot_cache_follows_every_database_change(self):
        fits(self.images/'a.fits');self.cat.scan()
        first=self.cat.snapshot()
        self.assertIs(self.cat.snapshot(),first)
        fits(self.images/'b.fits',**{'DATE-OBS':'2026-10-30T23:10:00'});self.cat.scan()
        self.assertEqual(self.cat.snapshot()['stats']['raw_lights'],2)
        # A second process (e.g. a command-line scan) writing the same database is noticed too.
        Catalog(self.cat.db).configure({'campaign_gap_days':3})
        self.assertEqual(self.cat.snapshot()['settings']['campaign_gap_days'],3)
    def test_http_catalog_is_compressed_and_revalidated(self):
        import gzip
        fits(self.images/'a.fits');self.cat.scan()
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.cat))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f'http://127.0.0.1:{server.server_port}'
        try:
            with urlopen(Request(base+'/api/catalog',headers={'Accept-Encoding':'gzip'})) as r:
                self.assertEqual(r.headers['Content-Encoding'],'gzip')
                body=gzip.decompress(r.read());etag=r.headers['ETag']
                self.assertEqual(int(r.headers['X-Content-Length']),len(body))
                self.assertEqual(json.loads(body)['stats']['raw_lights'],1)
            with self.assertRaises(HTTPError) as e:urlopen(Request(base+'/api/catalog',headers={'If-None-Match':etag}))
            self.assertEqual(e.exception.code,304)
            fits(self.images/'b.fits',**{'DATE-OBS':'2026-10-30T23:10:00'});self.cat.scan()
            with urlopen(Request(base+'/api/catalog',headers={'If-None-Match':etag})) as r:
                self.assertNotEqual(r.headers['ETag'],etag)
                self.assertEqual(json.load(r)['stats']['raw_lights'],2)
            with urlopen(base+'/api/assets') as r:
                self.assertTrue(all('raw' not in f for f in json.load(r)['processed']))
        finally:
            server.shutdown();server.server_close();thread.join()

if __name__=='__main__':unittest.main()
