import io
import json
import sqlite3
import struct
import tempfile
import threading
import time
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from http.server import ThreadingHTTPServer
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from astrovault.catalog import Catalog
from astrovault.metadata import xisf_headers
from astrovault.thumbnails import Thumbnailer
from astrovault.__main__ import make_handler
from test_catalog import fits

try:
    import numpy as np
    from PIL import Image
    from astropy.io import fits as afits
    from xisf import XISF
    PREVIEWS=True
except ImportError:
    PREVIEWS=False

# A tiny standards-shaped, uncompressed, multi-image fixture with distinct pixels.
def multi_xisf(path,count=2,namespace=True):
    prefix='{http://www.pixinsight.com/xisf}' if namespace else ''
    root=ET.Element(prefix+'xisf',version='1.0')
    payloads=[]
    for index in range(count):
        image=ET.SubElement(root,prefix+'Image',id=f'layer_{index+1}',geometry='4:3:1',sampleFormat='UInt16',colorSpace='Gray',location=f'attachment:{4096+index*24}:24')
        for key,val in {'OBJECT':f'Target {index+1}','IMAGETYP':'LIGHT','EXPTIME':str(120*(index+1)),'DATE-OBS':'2026-10-30T22:00:00'}.items():
            ET.SubElement(image,prefix+'FITSKeyword',name=key,value="'"+val+"'" if key in {'OBJECT','IMAGETYP','DATE-OBS'} else val,comment='')
        payloads.append(struct.pack('<12H',*range(index*200,index*200+12)))
    ET.SubElement(root,prefix+'Metadata')
    raw=ET.tostring(root)
    path.write_bytes((b'XISF0100'+struct.pack('<I',len(raw))+b'\0'*4+raw).ljust(4096,b'\0')+b''.join(payloads))
    return path

class GalleryCatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.images=self.root/'images';self.images.mkdir();self.cat=Catalog(self.root/'catalog.db');self.cat.add_root(self.images)
    def tearDown(self):self.temp.cleanup()
    def test_multi_image_distinct_records_and_rescan_ids(self):
        p=multi_xisf(self.images/'multi.xisf');result=self.cat.scan()
        self.assertEqual(result['indexed'],1);self.assertEqual(result['indexed_records'],2)
        rows=sorted(self.cat.frames(),key=lambda r:r['image_index'])
        self.assertEqual([r['target'] for r in rows],['Target 1','Target 2'])
        self.assertEqual([r['image_name'] for r in rows],['layer_1','layer_2'])
        self.assertEqual(len({r['id'] for r in rows}),2)
        self.assertEqual(self.cat.snapshot()['stats']['exposure'],360)
        ids=[r['id'] for r in rows];self.assertEqual(self.cat.scan()['unchanged'],1)
        self.assertEqual(ids,[r['id'] for r in sorted(self.cat.frames(),key=lambda r:r['image_index'])])
        # Removed container members remain as historical records, never reappear on unchanged scans.
        multi_xisf(p,count=1);self.cat.scan();self.cat.scan()
        self.assertEqual(sum(r['present'] for r in self.cat.frames()),1)
        self.assertEqual(self.cat.scan()['unchanged'],1)
    def test_nested_thumbnail_is_not_an_acquisition(self):
        xml=b'<xisf><Image geometry="2:2:1"><Thumbnail><Image geometry="1:1:1"/></Thumbnail><FITSKeyword name="OBJECT" value="M31"/></Image></xisf>'
        path=self.images/'thumb.xisf';path.write_bytes(b'XISF0100'+struct.pack('<I',len(xml))+b'\0'*4+xml)
        self.assertEqual(len(xisf_headers(path)),1)
        self.assertEqual(xisf_headers(path)[0]['OBJECT'],'M31')
    def test_non_namespaced_and_empty_containers(self):
        multi_xisf(self.images/'plain.xisf',namespace=False);self.assertEqual(len(xisf_headers(self.images/'plain.xisf')),2)
        xml=b'<xisf><Metadata/></xisf>';p=self.images/'empty.xisf';p.write_bytes(b'XISF0100'+struct.pack('<I',len(xml))+b'\0'*4+xml)
        with self.assertRaisesRegex(ValueError,'no top-level'):xisf_headers(p)
    def test_progress_includes_discovery_and_monotonic_file_counts(self):
        fits(self.images/'good.fits');(self.images/'broken.fits').write_bytes(b'broken')
        multi_xisf(self.images/'multi.xisf');events=[];result=self.cat.scan(progress=lambda p:events.append(dict(p)))
        self.assertEqual(events[0]['phase'],'discovering');self.assertIsNone(events[0]['total'])
        indexed=[e for e in events if e['phase']=='indexing']
        self.assertEqual([e['processed'] for e in indexed],sorted(e['processed'] for e in indexed))
        self.assertEqual(events[-1]['phase'],'complete');self.assertEqual(events[-1]['processed'],3)
        self.assertEqual(events[-1]['total'],3);self.assertEqual(events[-1]['error_count'],1)
        self.assertEqual(result['indexed_records'],3)
    def test_empty_scan_completes(self):
        events=[];self.cat.scan(progress=events.append)
        self.assertEqual(events[-1]['phase'],'complete');self.assertEqual(events[-1]['total'],0)
    def test_legacy_database_upgrade_preserves_ids_and_links(self):
        legacy=self.root/'legacy.db'
        schema='''CREATE TABLE frames(id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL,
              kind TEXT, stage TEXT, target TEXT, observed TEXT, night TEXT, exposure REAL, camera TEXT,
              telescope TEXT, filter TEXT, gain REAL, offset REAL, binx REAL, biny REAL, width REAL, height REAL,
              temperature REAL, readmode TEXT, hfr REAL, fwhm REAL, eccentricity REAL, stars REAL, guiding_rms REAL,
              train_id INTEGER REFERENCES trains(id), raw TEXT, mtime INTEGER, size INTEGER, present INTEGER DEFAULT 1,
              scan_error TEXT)'''
        with sqlite3.connect(legacy) as c:
            c.execute('CREATE TABLE trains(id INTEGER PRIMARY KEY,name TEXT NOT NULL,components TEXT NOT NULL)')
            c.execute("INSERT INTO trains VALUES(5,'Existing train','{}')")
            c.execute(schema)
            c.execute("INSERT INTO frames(id,path,kind,train_id,mtime) VALUES(11,?,'LIGHT',5,123)",(str(self.images/'a.xisf'),))
            c.execute("INSERT INTO frames(id,path,kind,mtime) VALUES(22,?,'DARK',123)",(str(self.images/'b.fits'),))
            c.execute('CREATE TABLE links(child_id INTEGER REFERENCES frames(id),parent_id INTEGER REFERENCES frames(id),relation TEXT,PRIMARY KEY(child_id,parent_id,relation))')
            c.execute("INSERT INTO links VALUES(11,22,'calibration')")
        migrated=Catalog(legacy)
        with migrated.connect() as c:
            self.assertEqual(c.execute('SELECT image_index,train_id FROM frames WHERE id=11').fetchone()[:],(0,5))
            self.assertEqual(c.execute('SELECT * FROM links').fetchone()[:],(11,22,'calibration'))
            self.assertFalse(c.execute('PRAGMA foreign_key_check').fetchall())
            c.execute("INSERT INTO frames(path,image_index) VALUES(?,1)",(str(self.images/'a.xisf'),))
        self.assertTrue(Path(str(legacy)+'.pre-v0.2.sqlite3').exists())
        Catalog(legacy) # Reopening does not attempt another migration.
    def test_previous_errors_are_retried_even_with_same_timestamp(self):
        p=fits(self.images/'a.fits');self.cat.scan()
        with self.cat.connect() as c:c.execute("UPDATE frames SET scan_error='old parser error'")
        self.assertEqual(self.cat.scan()['indexed'],1)
        self.assertIsNone(self.cat.frames()[0]['scan_error'])
    @unittest.skipUnless(PREVIEWS,'Preview dependencies not installed')
    def test_raster_thumbnail_http_and_scan_progress_api(self):
        Image.new('RGB',(80,40),'navy').save(self.images/'final.png');self.cat.scan()
        frame_id=self.cat.frames()[0]['id'];server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.cat))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();base=f'http://127.0.0.1:{server.server_port}'
        try:
            with urlopen(base+f'/api/thumbnail?id={frame_id}') as response:
                self.assertEqual(response.headers['Content-Type'],'image/jpeg');self.assertEqual(Image.open(io.BytesIO(response.read())).size,(80,40))
            with self.assertRaises(HTTPError) as error:urlopen(base+'/api/thumbnail?id=999999')
            self.assertEqual(error.exception.code,404)
            request=Request(base+'/api/scan',data=b'{}',headers={'Content-Type':'application/json'})
            with urlopen(request) as response:self.assertTrue(json.load(response)['result']['running'])
            deadline=time.monotonic()+5
            while True:
                with urlopen(base+'/api/scan') as response:state=json.load(response)
                if not state['running']:break
                if time.monotonic()>deadline:self.fail('Scan did not finish')
            self.assertEqual(state['progress']['processed'],1);self.assertEqual(state['progress']['phase'],'complete')
        finally:server.shutdown();server.server_close();thread.join()

@unittest.skipUnless(PREVIEWS,'Preview dependencies not installed')
class ThumbnailTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.thumbs=Thumbnailer(self.root/'cache')
    def tearDown(self):self.temp.cleanup()
    def render(self,p,index=0,**kwargs):return self.thumbs.render({'path':str(p),'image_index':index},**kwargs)
    def test_uint16_fits_stretch_source_preservation_and_cache(self):
        p=self.root/'light.fits';data=np.arange(600,dtype=np.uint16).reshape(20,30)+32000;afits.writeto(p,data)
        before=p.read_bytes();payload=self.render(p);self.assertEqual(p.read_bytes(),before)
        image=Image.open(io.BytesIO(payload));self.assertEqual(image.size,(30,20));self.assertGreater(np.asarray(image).max(),230)
        cache=next((self.root/'cache').glob('*.jpg'));mtime=cache.stat().st_mtime_ns
        self.assertEqual(self.render(p),payload);self.assertEqual(cache.stat().st_mtime_ns,mtime)
        self.assertNotEqual(self.render(p,stretch='linear'),payload)
    def test_cache_invalidates_when_source_changes(self):
        p=self.root/'final.png';Image.new('RGB',(20,20),'red').save(p);first=self.render(p)
        Image.new('RGB',(20,20),'blue').save(p);self.assertNotEqual(self.render(p),first)
    def test_multiple_xisf_images_have_separate_previews(self):
        p=multi_xisf(self.root/'multi.xisf')
        a=self.render(p,0,stretch='linear');b=self.render(p,1,stretch='linear')
        self.assertEqual(Image.open(io.BytesIO(a)).size,(4,3))
        # Linear values near zero can quantize identically; distinct cache entries are mandatory.
        self.assertEqual(len(list((self.root/'cache').glob('*.jpg'))),2)
    def test_xisf_compressed_shuffled_codec_roundtrips(self):
        data=np.arange(64*48*3,dtype=np.uint16).reshape(48,64,3)*5
        for codec in ['zlib','lz4','lz4hc','zstd']:
            with self.subTest(codec=codec):
                p=self.root/(codec+'.xisf');XISF.write(str(p),data,codec=codec,shuffle=True)
                image=Image.open(io.BytesIO(self.render(p)))
                self.assertEqual(image.size,(64,48));self.assertEqual(image.mode,'RGB')
    def test_nan_constant_and_rgb_images(self):
        for shape in [(20,30),(20,30,3),(20,30,1)]:
            data=np.ones(shape,dtype=np.float32)
            image=self.thumbs._display(data,384,'auto');self.assertEqual(image.size,(30,20))
        with self.assertRaisesRegex(ValueError,'finite'):self.thumbs._display(np.full((2,2),np.nan),384,'auto')
    def test_sky_previews_share_one_background(self):
        random=np.random.default_rng(1);data=random.normal(0,.0005,(300,400,3))+np.array([.02,.3,.08]);data[140:150,200:210]+=.2;data[:,:40]=0
        image=np.asarray(self.thumbs._display(data.astype(np.float32),1400,'sky'),dtype=float)
        background=np.median(image[:,60:],axis=(0,1))
        self.assertLess(np.ptp(background),6);self.assertTrue((background>35).all() and (background<65).all())
        self.assertGreater(image[145,205].min(),200);self.assertLess(image[:,:30].max(),5)
    def test_invalid_preview_options(self):
        p=self.root/'x.png';Image.new('RGB',(2,2)).save(p)
        with self.assertRaises(ValueError):self.render(p,size=999999)

if __name__=='__main__':unittest.main()
