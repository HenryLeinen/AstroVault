import hashlib
import io
import json
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image
from astropy.io import fits
from xisf import XISF
import tifffile
from astrovault.thumbnails import Thumbnailer, MIB, WORK_RESERVE

class LargePreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.thumbs=Thumbnailer(self.root/'cache')
    def tearDown(self):self.temp.cleanup()
    def render(self,path,**kwargs):return self.thumbs.render({'path':str(path),'image_index':0},**kwargs)
    def image(self,payload):return Image.open(io.BytesIO(payload))
    def test_100_megapixel_float_tiff_maps_source_read_only(self):
        path=self.root/'drizzled.tif';data=tifffile.memmap(path,shape=(10000,10000),dtype='float32',photometric='minisblack')
        data[0,:]=.1;data[5000,:]=.9;data.flush();data._mmap.close();before=path.stat()
        payload=self.render(path)
        self.assertEqual(self.image(payload).size,(384,384))
        self.assertEqual((path.stat().st_size,path.stat().st_mtime_ns),(before.st_size,before.st_mtime_ns))
        check=tifffile.memmap(path,mode='r');self.assertAlmostEqual(float(check[5000,5000]),.9,places=6);check._mmap.close()
        self.assertFalse(list(self.thumbs.cache.glob('preview-tiff-*')))
    def test_100_megapixel_png_no_legacy_limit_and_pillow_guard_restored(self):
        path=self.root/'large.png'
        image=Image.new('L',(10000,10000),color=80);image.save(path);image.close()
        before=path.read_bytes();limit=Image.MAX_IMAGE_PIXELS
        payload=self.render(path)
        self.assertEqual(self.image(payload).size,(384,384));self.assertEqual(Image.MAX_IMAGE_PIXELS,limit)
        self.assertEqual(path.read_bytes(),before)
    def test_100_megapixel_fits_samples_mapped_pixels(self):
        path=self.root/'large.fits'
        header=fits.Header({'SIMPLE':True,'BITPIX':16,'NAXIS':2,'NAXIS1':10000,'NAXIS2':10000})
        prefix=header.tostring().encode('ascii');length=10000*10000*2
        with path.open('wb') as handle:handle.write(prefix);handle.truncate(len(prefix)+((length+2879)//2880)*2880)
        stat=path.stat();payload=self.render(path)
        self.assertEqual(self.image(payload).size,(384,384));self.assertEqual(path.stat().st_mtime_ns,stat.st_mtime_ns)
    def test_100_megapixel_uncompressed_xisf_does_not_use_full_decoder(self):
        path=self.root/'large.xisf'
        xml=b'<xisf xmlns="http://www.pixinsight.com/xisf"><Image id="large" geometry="10000:10000:1" sampleFormat="Float32" colorSpace="Gray" location="attachment:4096:400000000"/></xisf>'
        with path.open('wb') as handle:
            handle.write((b'XISF0100'+struct.pack('<I',len(xml))+b'\0'*4+xml).ljust(4096,b'\0'));handle.truncate(4096+400000000)
        with patch.object(XISF,'read_image',side_effect=AssertionError('full decode used')):
            payload=self.render(path)
        self.assertEqual(self.image(payload).size,(384,384))
    def test_compressed_float_rgb_tiff_decodes_to_temporary_map_and_cleans_up(self):
        rng=np.random.default_rng(44);data=rng.random((80,120,3),dtype=np.float32);path=self.root/'compressed.tif'
        tifffile.imwrite(path,data,photometric='rgb',compression='deflate',rowsperstrip=8)
        before=path.read_bytes();payload=self.render(path)
        self.assertEqual(self.image(payload).size,(120,80));self.assertEqual(path.read_bytes(),before)
        self.assertFalse(list(self.thumbs.cache.glob('preview-tiff-*')))
    def test_planar_uint16_rgb_tiff_and_orientation(self):
        data=np.zeros((3,20,30),dtype=np.uint16);data[0]=50000;data[1]=10000
        path=self.root/'rgb.tif';tifffile.imwrite(path,data,photometric='rgb',planarconfig='separate',extratags=[(274,'H',1,6,False)])
        image=self.image(self.render(path,stretch='linear'))
        self.assertEqual(image.size,(20,30));pixel=np.asarray(image)[10,10];self.assertGreater(pixel[0],pixel[1])
    def test_low_memory_budget_checked_before_large_raster_decode(self):
        path=self.root/'large.png';image=Image.new('L',(10000,10000),80);image.save(path);image.close()
        limited=Thumbnailer(self.root/'limited',memory_mb=256);limit=Image.MAX_IMAGE_PIXELS
        with self.assertRaisesRegex(ValueError,'ASTROVAULT_PREVIEW_MEMORY_MB'):
            limited.render({'path':str(path),'image_index':0})
        self.assertEqual(Image.MAX_IMAGE_PIXELS,limit)
    def test_compressed_xisf_memory_estimate_rejects_before_decoder(self):
        path=self.root/'compressed.xisf';xml=b'<xisf><Image geometry="10000:10000:3" sampleFormat="Float32" compression="zlib:1200000000" location="attachment:4096:10"/></xisf>'
        path.write_bytes((b'XISF0100'+struct.pack('<I',len(xml))+b'\0'*4+xml).ljust(4096,b'\0')+b'not-a-zlib')
        with patch.object(XISF,'read_image',side_effect=AssertionError('full decoder must not run')):
            with self.assertRaisesRegex(ValueError,'preview budget'):self.render(path)
    def test_uncompressed_xisf_checksum_and_byte_order(self):
        path=self.root/'checked.xisf';pixels=np.arange(12,dtype='>u2').tobytes();digest=hashlib.sha256(pixels).hexdigest()
        xml=f'<xisf><Image geometry="4:3:1" sampleFormat="UInt16" byteOrder="big" pixelStorage="Normal" location="attachment:4096:24" checksum="sha-256:{digest}"/></xisf>'.encode()
        path.write_bytes((b'XISF0100'+struct.pack('<I',len(xml))+b'\0'*4+xml).ljust(4096,b'\0')+pixels)
        self.assertEqual(self.image(self.render(path)).size,(4,3))
        with path.open('r+b') as handle:handle.seek(4096);handle.write(b'\xff')
        later=path.stat().st_mtime_ns+10**9;os.utime(path,ns=(later,later))  # the clock of Windows may not have moved on yet
        with self.assertRaisesRegex(ValueError,'checksum mismatch'):self.render(path)
    def test_miniswhite_tiff_retains_photometric_orientation(self):
        path=self.root/'white.tif';tifffile.imwrite(path,np.array([[0,255],[255,0]],dtype=np.uint8),photometric='miniswhite')
        image=np.asarray(self.image(self.render(path,stretch='linear')))
        self.assertGreater(int(image[0,0,0]),int(image[0,1,0]))

    def test_environment_budget_validation(self):
        with patch.dict(os.environ,{'ASTROVAULT_PREVIEW_MEMORY_MB':'2048'}):self.assertEqual(Thumbnailer(self.root/'env').memory_bytes,2048*MIB)
        for value in ['invalid','0']:
            with patch.dict(os.environ,{'ASTROVAULT_PREVIEW_MEMORY_MB':value}):
                with self.assertRaises(ValueError):Thumbnailer(self.root/'invalid')

if __name__=='__main__':unittest.main()
