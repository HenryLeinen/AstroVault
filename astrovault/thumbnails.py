"""On-demand previews with sampled/mapped scientific data and bounded full decodes."""
import contextlib
import time
import hashlib
import hmac
import io
import json
import math
import os
import shutil
import tempfile
import threading
import warnings
from pathlib import Path

MIB = 1024 * 1024
WORK_RESERVE = 192 * MIB
_PIL_LOCK = threading.Lock()

def _name(source, index, mtime, length, size, stretch):
    key=hashlib.sha256(json.dumps(['preview-v3' if stretch=='sky' else 'preview-v2',str(source),index,mtime,length,size,stretch]).encode()).hexdigest()
    return key+'.jpg'

def moved(cache, frames):
    """Keeps the previews of files whose path has changed: [(old path, new path, image index, mtime, size)]."""
    if not cache.is_dir():return
    stored=set(os.listdir(cache))
    for old,new,index,mtime,length in frames:
        for size in (384,1400):
            for stretch in ('auto','linear','sky'):
                name=_name(old,index,mtime,length,size,stretch)
                if name in stored:
                    try:os.replace(cache/name,cache/_name(new,index,mtime,length,size,stretch))
                    except OSError:pass  # It is made again when needed.

class Thumbnailer:
    def __init__(self, cache_dir, memory_mb=None):
        self.cache = Path(cache_dir)
        self.cache.mkdir(parents=True, exist_ok=True)
        try:
            budget = int(memory_mb if memory_mb is not None else os.environ.get('ASTROVAULT_PREVIEW_MEMORY_MB','1024'))
        except (TypeError,ValueError) as error:
            raise ValueError('ASTROVAULT_PREVIEW_MEMORY_MB must be an integer') from error
        if budget < 256:
            raise ValueError('Preview memory budget must be at least 256 MiB')
        self.memory_bytes = budget * MIB
        self.lock = threading.Lock()  # Serialize potentially expensive source decodes.
        self.counting,self.asked=threading.Lock(),0

    def _check_memory(self, estimated, description):
        if estimated > self.memory_bytes:
            raise ValueError(f'{description} needs approximately {math.ceil(estimated/MIB)} MiB of decoding/working memory; '
                             f'preview budget is {self.memory_bytes//MIB} MiB. '
                             'Increase ASTROVAULT_PREVIEW_MEMORY_MB before starting AstroVault if sufficient RAM is available.')

    @staticmethod
    def _close_map(array):
        mapping = getattr(array,'_mmap',None)
        if mapping is not None:
            mapping.close()

    @staticmethod
    def _orient(image, orientation):
        from PIL import Image
        transforms={2:Image.Transpose.FLIP_LEFT_RIGHT,3:Image.Transpose.ROTATE_180,
                    4:Image.Transpose.FLIP_TOP_BOTTOM,5:Image.Transpose.TRANSPOSE,
                    6:Image.Transpose.ROTATE_270,7:Image.Transpose.TRANSVERSE,8:Image.Transpose.ROTATE_90}
        return image.transpose(transforms[orientation]) if orientation in transforms else image

    def _place(self, source, index, mtime, length, size, stretch):
        return self.cache/_name(source,index,mtime,length,size,stretch)

    def has(self, frame, size=384, stretch='auto'):
        """Whether the preview of an unchanged file is stored already; does not touch the file."""
        return self._place(Path(frame['path']),frame['image_index'],frame['mtime'],frame['size'],size,stretch).exists()

    @contextlib.contextmanager
    def _turn(self, quiet):
        """One preview is made at a time. Those made in advance let the ones that somebody waits for go first."""
        if quiet:
            while self.asked:time.sleep(.05)
        else:
            with self.counting:self.asked+=1
        try:
            with self.lock:yield
        finally:
            if not quiet:
                with self.counting:self.asked-=1

    def render(self, record, size=384, stretch='auto', quiet=False):
        if size not in {384,1400} or stretch not in {'auto','linear','sky'}:
            raise ValueError('Invalid preview options')
        source=Path(record['path']);stat=source.stat()
        def place(size):
            return self._place(source,record['image_index'],stat.st_mtime_ns,stat.st_size,size,stretch)
        cached=place(size)
        if cached.exists():return cached.read_bytes()
        with self._turn(quiet):
            if cached.exists():return cached.read_bytes()
            try:
                import numpy as np
                from PIL import Image
            except ImportError as error:
                raise ValueError('Preview dependencies are missing. Run bash start.sh.') from error
            suffix=source.suffix.lower()
            wanted,size=size,1400 if stretch=='sky' else size
            if suffix in {'.tif','.tiff'}:
                image=self._tiff(source,size,stretch)
            elif suffix=='.xisf':
                image=self._xisf(source,record['image_index'],size,stretch)
            elif suffix in {'.fits','.fit','.fts'}:
                try:from astropy.io import fits
                except ImportError as error:raise ValueError('FITS previews require astropy. Run bash start.sh.') from error
                with fits.open(source,mode='readonly',memmap=True,do_not_scale_image_data=True) as hdus:
                    hdu=hdus[0]
                    if not hdu.header.get('NAXIS1') or not hdu.header.get('NAXIS2'):
                        raise ValueError('Preview requires a primary 2D image')
                    if hdu.header.get('NAXIS') not in {2,3}:raise ValueError('FITS cube previews are unsupported')
                    data=hdu.data
                    if data.ndim==3:
                        if data.shape[0] not in {1,3,4}:raise ValueError('Only gray/RGB FITS image planes are supported')
                        data=np.moveaxis(data,0,-1)
                    image=self._display(data,size,stretch,hdu.header.get('BSCALE',1),hdu.header.get('BZERO',0),hdu.header.get('BLANK'))
            else:
                image=self._raster(source,size,stretch)
            def store(image,cached):
                buffer=io.BytesIO();image.save(buffer,format='JPEG',quality=88);payload=buffer.getvalue()
                temporary=cached.with_suffix('.tmp');temporary.write_bytes(payload);temporary.replace(cached)
                return payload
            if stretch!='sky':return store(image,cached)
            # The sky page asks for both sizes; reading the file is what takes long.
            payloads={1400:store(image,place(1400))}
            image.thumbnail((384,384),Image.Resampling.LANCZOS)
            payloads[384]=store(image,place(384))
            return payloads[wanted]

    def _raster(self,source,size,stretch):
        import numpy as np
        from PIL import Image,ImageOps
        # Pillow's pixel threshold is adjusted only inside this serialized scope.
        # Full decode memory is checked from mode/dimensions before loading pixels.
        with _PIL_LOCK:
            previous=Image.MAX_IMAGE_PIXELS
            try:
                Image.MAX_IMAGE_PIXELS=self.memory_bytes
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore',Image.DecompressionBombWarning)
                    with Image.open(source) as original:
                        if original.format=='JPEG':original.draft('RGB',(size*2,size*2))
                        high_depth=original.mode in {'I','F','I;16','I;16B','I;16L'}
                        storage={'1':1,'L':1,'P':1,'LA':2,'RGB':4,'RGBA':4,'CMYK':4,'I':4,'F':4,'I;16':2,'I;16B':2,'I;16L':2}.get(original.mode,4)
                        multiplier=2 if high_depth else 1.25
                        self._check_memory(original.width*original.height*storage*multiplier+WORK_RESERVE,'This raster preview')
                        if high_depth:
                            orientation=original.getexif().get(274,1)
                            image=self._display(np.asarray(original),size,stretch)
                            return self._orient(image,orientation)
                        # Reduce before EXIF transposition, which otherwise copies the full source.
                        original.thumbnail((size,size),Image.Resampling.LANCZOS)
                        return ImageOps.exif_transpose(original).convert('RGB')
            finally:
                Image.MAX_IMAGE_PIXELS=previous

    def _tiff(self,source,size,stretch):
        import numpy as np
        try:import tifffile
        except ImportError as error:raise ValueError('TIFF previews require tifffile/imagecodecs. Run bash start.sh.') from error
        with tifffile.TiffFile(source) as tiff:
            if not tiff.series:raise ValueError('TIFF contains no image series')
            series=tiff.series[0];axes=series.axes;shape=series.shape
            photometric=int(tiff.pages[0].photometric)
            if photometric not in {0,1,2}:return self._raster(source,size,stretch)
            def finish(image):
                if photometric==0:
                    from PIL import ImageOps
                    image=ImageOps.invert(image)
                return self._orient(image,orientation)
            if axes not in {'YX','YXS','SYX','YXC','CYX'} or len(shape) not in {2,3}:
                raise ValueError('TIFF preview requires a 2D grayscale or RGB image, not an image stack')
            if len(shape)==3 and shape[0 if axes[0] in 'SC' else -1] not in {1,3,4}:
                raise ValueError('TIFF preview requires one, three or four channels')
            orientation=tiff.pages[0].tags.get('Orientation')
            orientation=orientation.value if orientation is not None else 1
            try:
                mapped=tifffile.memmap(source,series=0,mode='r')
            except ValueError:
                # Compressed/tiled TIFFs decode into a temporary disk-backed array.
                # Bound codec segment buffers and avoid parallel decoding allocations.
                segment_bytes=max(int(page.tilewidth or page.imagewidth)*int(page.tilelength or page.rowsperstrip or page.imagelength)*int(page.samplesperpixel)*int(page.dtype.itemsize) for page in series.pages)
                self._check_memory(2*segment_bytes+WORK_RESERVE,'A compressed TIFF segment')
                decoded_bytes=math.prod(shape)*series.dtype.itemsize
                if shutil.disk_usage(self.cache).free < decoded_bytes+64*MIB:
                    raise ValueError(f'TIFF preview needs approximately {math.ceil(decoded_bytes/MIB)} MiB of temporary disk space in the preview cache')
                with tempfile.TemporaryDirectory(prefix='preview-tiff-',dir=self.cache) as folder:
                    mapped=tiff.asarray(series=0,out=str(Path(folder)/'decoded.bin'),maxworkers=1,buffersize=8*MIB)
                    try:
                        data=np.moveaxis(mapped,0,-1) if len(shape)==3 and axes[0] in 'SC' else mapped
                        return finish(self._display(data,size,stretch))
                    finally:self._close_map(mapped)
            else:
                try:
                    data=np.moveaxis(mapped,0,-1) if len(shape)==3 and axes[0] in 'SC' else mapped
                    return finish(self._display(data,size,stretch))
                finally:self._close_map(mapped)

    def _xisf(self,source,index,size,stretch):
        import numpy as np
        from .metadata import xisf_images
        images=xisf_images(source)
        if index>=len(images):raise ValueError('This image no longer exists in the XISF file. Rescan the archive.')
        attributes=images[index].attrib
        geometry=tuple(int(n) for n in attributes.get('geometry','').split(':'))
        if len(geometry)!=3 or min(geometry)<=0 or geometry[2] not in {1,3,4}:
            raise ValueError('XISF preview requires a 2D gray/RGB image')
        formats={'UInt8':'u1','UInt16':'u2','UInt32':'u4','UInt64':'u8','Float32':'f4','Float64':'f8'}
        if attributes.get('sampleFormat') not in formats:raise ValueError('Unsupported or complex XISF pixel sample format')
        dtype=np.dtype(('>' if attributes.get('byteOrder','little')=='big' else '<')+formats[attributes['sampleFormat']])
        decoded_bytes=math.prod(geometry)*dtype.itemsize
        location=attributes.get('location','').split(':')
        if not attributes.get('compression') and len(location)==3 and location[0]=='attachment':
            offset,length=map(int,location[1:])
            if offset<16 or length<decoded_bytes or offset+length>source.stat().st_size:
                raise ValueError('Invalid or truncated XISF image attachment')
            if attributes.get('checksum'):
                algorithm,digest=attributes['checksum'].split(':',1)
                algorithm=algorithm.lower().replace('sha3-','sha3_').replace('sha-','sha')
                try:hasher=hashlib.new(algorithm)
                except ValueError as error:raise ValueError('Unsupported XISF checksum algorithm') from error
                with source.open('rb') as handle:
                    handle.seek(offset);remaining=length
                    while remaining:
                        block=handle.read(min(4*MIB,remaining))
                        if not block:raise ValueError('Truncated XISF image attachment')
                        hasher.update(block);remaining-=len(block)
                if not hmac.compare_digest(hasher.hexdigest(),digest.lower()):raise ValueError('XISF image checksum mismatch')
            width,height,channels=geometry
            storage=attributes.get('pixelStorage','Planar')
            if storage not in {'Planar','Normal'}:raise ValueError('Unsupported XISF pixel storage model')
            mapped=np.memmap(source,dtype=dtype,mode='r',offset=offset,shape=(channels,height,width) if storage=='Planar' else (height,width,channels))
            try:
                data=np.moveaxis(mapped,0,-1) if storage=='Planar' else mapped
                return self._display(data,size,stretch)
            finally:self._close_map(mapped)
        # The general decoder covers compression, byte shuffling and inline blocks.
        # It requires full pixel buffers; use a byte budget rather than a pixel cutoff.
        encoded_bytes=int(location[2]) if len(location)==3 and location[0]=='attachment' else source.stat().st_size
        self._check_memory(decoded_bytes*3+encoded_bytes+WORK_RESERVE,'This compressed/embedded XISF preview')
        try:from xisf import XISF
        except ImportError as error:raise ValueError('XISF previews require xisf. Run bash start.sh.') from error
        return self._display(XISF(str(source)).read_image(index),size,stretch)

    @staticmethod
    def _display(data,size,stretch,bscale=1,bzero=0,blank=None):
        import numpy as np
        from PIL import Image
        if data.ndim not in {2,3} or (data.ndim==3 and data.shape[2] not in {1,3,4}):raise ValueError('Preview requires a gray/RGB image')
        step=max(1,math.ceil(max(data.shape[:2])/(size*2)))
        sampled=data[::step,::step]
        if np.iscomplexobj(sampled):raise ValueError('Complex-valued image previews are unsupported')
        arr=np.array(sampled,dtype=np.float32)
        if blank is not None:arr[sampled==blank]=np.nan
        arr*=float(bscale);arr+=float(bzero)
        if arr.ndim==3 and arr.shape[2]==1:arr=arr[:,:,0]
        elif arr.ndim==3 and arr.shape[2]==4:arr=arr[:,:,:3]
        finite=arr[np.isfinite(arr)]
        if not finite.size:raise ValueError('No finite image samples available')
        if stretch=='auto':
            low,high=np.percentile(finite,[0.5,99.8],overwrite_input=True)
            if high<=low:high=low+max(abs(float(low))*1e-6,1)
            arr-=low;arr/=high-low;np.clip(arr,0,1,out=arr)
            arr*=12;np.arcsinh(arr,out=arr);arr/=np.arcsinh(12)
        elif stretch=='sky':
            # Every channel gets the same dark background, so that images of different filters and cameras fit together.
            for plane in ([arr] if arr.ndim==2 else [arr[:,:,i] for i in range(3)]):
                values=plane[np.isfinite(plane)&(plane!=0)]
                if not values.size:continue
                middle=float(np.median(values));spread=1.4826*float(np.median(np.abs(values-middle)));high=float(np.percentile(values,99.95))
                low=max(middle-2.8*spread,float(values.min()));high=max(high,middle+20*spread)
                if high<=low:high=low+max(abs(low)*1e-6,1)
                plane-=low;plane/=high-low;np.clip(plane,0,1,out=plane)
                level=min(max((middle-low)/(high-low),1e-6),.5);target=.19
                m=level*(target-1)/((2*target-1)*level-target)  # the midtones transfer function then takes the background to the target
                plane[...]=(m-1)*plane/((2*m-1)*plane-m)
        else:
            if np.issubdtype(data.dtype,np.integer):
                bounds=np.iinfo(data.dtype);low=bounds.min*float(bscale)+float(bzero);high=bounds.max*float(bscale)+float(bzero)
                arr-=low;arr/=high-low or 1
            np.clip(arr,0,1,out=arr)
        np.nan_to_num(arr,copy=False,nan=0,posinf=1,neginf=0);arr*=255
        image=Image.fromarray(arr.astype(np.uint8)).convert('RGB')
        image.thumbnail((size,size),Image.Resampling.LANCZOS)
        return image
