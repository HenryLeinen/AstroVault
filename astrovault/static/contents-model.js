(function(root){
'use strict';
// Display rules for derived session/campaign contents. Evidence levels come from the server.
const LEVELS={confirmed:{label:'Confirmed',tone:'green'},documented:{label:'Documented',tone:'green'},
  matched:{label:'Automatic match',tone:''},ambiguous:{label:'Ambiguous',tone:'amber'},missing:{label:'Missing',tone:'red'}};
const INTEGRATION={measured:'from identified input frames',estimated:'estimated from NCOMBINE × EXPTIME',uncertain:'input count unconfirmed',unknown:'unknown'};
function level(status){return LEVELS[status]||{label:String(status||'Unknown'),tone:''};}
function duration(seconds){
  if(seconds==null||!Number.isFinite(Number(seconds)))return '—';
  const s=Math.round(Number(seconds));
  if(s<60)return s+' s';
  const h=Math.floor(s/3600),m=Math.round((s-h*3600)/60);
  if(!h)return m+' min';
  return m===60?(h+1)+' h':m?`${h} h ${m} min`:`${h} h`;
}
function integrationNote(stack){return INTEGRATION[stack&&stack.integration_status]||'unknown';}
function badges(a){
  if(!a)return [];
  const out=[{label:'Calibration: '+level(a.calibration_status).label,tone:level(a.calibration_status).tone}];
  const stacks=a.stacks||[],documented=stacks.filter(s=>s.level==='documented').length;
  const multiple=Object.keys(a.multiple_stacks||{}).length;
  out.push({label:stacks.length?`${stacks.length} stack${stacks.length===1?'':'s'}${documented<stacks.length?' ('+(stacks.length-documented)+' suggested)':''}`:'No stack',tone:multiple?'amber':stacks.length?'green':''});
  if(multiple)out.push({label:'Multiple stacks: '+Object.entries(a.multiple_stacks).map(([f,n])=>`${f} ×${n}`).join(', '),tone:'amber'});
  const confirmed=(a.processed||[]).length,target=(a.target_processed||[]).length;
  out.push({label:confirmed?`${confirmed} processed`:target?`${target} processed (target only)`:'No processed image',tone:confirmed?'green':''});
  if(a.target_source==='coordinates')out.push({label:'Target from coordinates',tone:'amber'});
  if(a.target_source==='unknown')out.push({label:'Target unknown',tone:'red'});
  return out;
}
function campaignBadges(a){
  if(!a)return [];
  const counts=a.calibration_counts||{},out=[];
  for(const key of ['confirmed','documented','matched','ambiguous','missing'])if(counts[key])out.push({label:`${counts[key]} × calibration ${level(key).label.toLowerCase()}`,tone:level(key).tone});
  const stacks=a.stacks||[],multiple=Object.keys(a.multiple_stacks||{}).length;
  out.push({label:stacks.length?`${stacks.length} stack${stacks.length===1?'':'s'}`:'No stack',tone:multiple?'amber':stacks.length?'green':''});
  if(multiple)out.push({label:'Multiple stacks: '+Object.entries(a.multiple_stacks).map(([f,n])=>`${f} ×${n}`).join(', '),tone:'amber'});
  const processed=a.processed||[],confirmed=processed.filter(p=>p.level==='confirmed').length;
  out.push({label:confirmed?`${confirmed} processed`:processed.length?`${processed.length} processed (target only)`:'No processed image',tone:confirmed?'green':''});
  return out;
}
function needsAttention(a){return Boolean(a&&(a.warnings||[]).length);}
const api={LEVELS,level,duration,integrationNote,badges,campaignBadges,needsAttention};
if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.AstroContents=api;
})(typeof globalThis!=='undefined'?globalThis:this);
