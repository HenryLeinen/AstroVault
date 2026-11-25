(function(root){
'use strict';
const CALIBRATION=['DARK','FLAT','BIAS','DARKFLAT'];
const extension=f=>String(f.path||'').split('.').pop().toLowerCase();
const format=f=>({xisf:'XISF',png:'PNG',jpg:'JPG',jpeg:'JPEG',gif:'GIF',tif:'TIFF',tiff:'TIFF'}[extension(f)]||'');
const master=f=>f.stage==='MASTER'&&CALIBRATION.includes(f.kind);
const processed=f=>['MASTER','PROCESSED'].includes(f.stage)&&Boolean(format(f));
function select(rows,calibration,filters={}){
 const q=(filters.q||'').toLowerCase();
 const selected=rows.filter(f=>(calibration?master(f):processed(f))&&(!filters.kind||f.kind===filters.kind)&&
  (!q||[f.path,f.image_name,f.display_target,f.target,f.filter,f.camera,f.train_name].some(v=>String(v||'').toLowerCase().includes(q)))&&
  (!calibration||!filters.usage||(filters.usage==='linked'?f.session_count>0:f.session_count===0))&&
  (!calibration||!filters.duplicate||(filters.duplicate==='flagged'?['suspected','confirmed'].includes(f.duplicate_status):filters.duplicate==='clear'?['none','different'].includes(f.duplicate_status):f.duplicate_status===filters.duplicate))&&
  (!calibration||!filters.camera||f.camera===filters.camera)&&
  (calibration||!filters.stage||f.stage===filters.stage)&&(calibration||!filters.format||format(f)===filters.format)&&
  (calibration||!filters.train||String(f.train_id)===filters.train));
 const sort=filters.sort||'observed';
 return selected.sort((a,b)=>sort==='name'?String(a.image_name||a.path).localeCompare(String(b.image_name||b.path)):sort==='sessions'?(b.session_count||0)-(a.session_count||0):sort==='exposure'?(b.exposure??-1)-(a.exposure??-1):String(b.observed||'').localeCompare(String(a.observed||''))||a.path.localeCompare(b.path)||a.image_index-b.image_index);
}
const api={CALIBRATION,format,master,processed,select};if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.AstroAssets=api;
})(typeof globalThis!=='undefined'?globalThis:this);
