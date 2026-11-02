(function(root){
'use strict';
const sessionRef=s=>'session-'+s.frame_ids.reduce((min,id)=>Math.min(min,id),Infinity);
function slides(db){
 const valid=new Map(db.frames.filter(f=>f.present&&!f.scan_error).map(f=>[f.id,f]));
 const parents=new Map();for(const l of db.links)if(l.relation==='derived_from'){if(!parents.has(l.child_id))parents.set(l.child_id,[]);parents.get(l.child_id).push(l.parent_id);}
 return db.targets.filter(t=>{const f=valid.get(t.cover_id);return f&&f.stage==='PROCESSED'&&!['DARK','FLAT','BIAS','DARKFLAT'].includes(f.kind);}).map(t=>{
  const seen=new Set(),pending=[t.cover_id];while(pending.length){const i=pending.pop();if(seen.has(i))continue;seen.add(i);pending.push(...(parents.get(i)||[]));}
  const recorded=[...seen].map(i=>valid.get(i)).filter(f=>f&&f.kind==='LIGHT'&&f.stage==='RAW');
  const lights=recorded.length?recorded:[...valid.values()].filter(f=>f.kind==='LIGHT'&&f.stage==='RAW'&&f.target===t.name);
  const dates=lights.map(f=>f.observed).filter(Boolean).sort(),trains=[...new Set(lights.map(f=>f.train_name||[f.telescope,f.camera].filter(Boolean).join(' / ')+' (train unassigned)'))];
  return {target:t.name,cover:valid.get(t.cover_id),first:dates[0]||null,last:dates[dates.length-1]||null,
   exposure:lights.reduce((sum,f)=>sum+(Number.isFinite(f.exposure)?f.exposure:0),0),unknown:lights.filter(f=>!Number.isFinite(f.exposure)).length,
   undated:lights.filter(f=>!f.observed).length,count:lights.length,trains,confirmed:recorded.length>0};
 }).sort((a,b)=>a.target.localeCompare(b.target));
}
const api={sessionRef,slides};if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.AstroArchive=api;
})(typeof globalThis!=='undefined'?globalThis:this);
