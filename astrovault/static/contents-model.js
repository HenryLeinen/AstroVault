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
// Stacking status of a session: s.stacking comes from the server (stack_status.py).
const STACK_STATES={none:{label:'No stack found',tone:'red'},partial:{label:'Partly stacked',tone:'amber'},possible:{label:'Possibly stacked',tone:''},
  stacked:{label:'Stacked',tone:'green'},marked:{label:'Already stacked',tone:'green'},skipped:{label:'Won’t stack',tone:''}};
const STACK_FILTERS=[['open','To stack'],['none','No stack found'],['partial','Partly stacked'],['possible','Possibly stacked'],['stacked','Stacked (proven)'],['marked','Already stacked (your decision)'],['skipped','Won’t stack (your decision)'],['all','All sessions']];
const STACK_ORDER=['none','possible','stacked'];
function stackState(key){return STACK_STATES[key]||{label:String(key||'Unknown'),tone:''};}
function stackEvidence(found){return {none:{label:'No stack found',tone:''},possible:{label:'Possibly stacked',tone:'amber'},stacked:{label:'Stacked',tone:'green'}}[found]||{label:'Unknown',tone:''};}
function stackMatches(s,filter){const state=s.stacking&&s.stacking.state;return filter==='all'||(filter==='open'?state==='none'||state==='partial':state===filter);}
// Hours of an open session are those of its filters without a stack; otherwise all its hours.
function stackSeconds(sessions){return sessions.reduce((sum,s)=>sum+(stackMatches(s,'open')?s.stacking.open_seconds:s.exposure||0),0);}
function stackGroups(sessions,filter,sort){
  const groups=new Map();
  for(const s of sessions)if(stackMatches(s,filter)){if(!groups.has(s.target))groups.set(s.target,[]);groups.get(s.target).push(s);}
  const done=new Set(sessions.filter(s=>['stacked','marked'].includes(s.stacking&&s.stacking.state)).map(s=>s.target));
  const rows=[...groups].map(([target,members])=>{
    const nights=members.map(s=>s.night).sort(),filters={};
    for(const s of members)for(const [name,found] of Object.entries(s.stacking.filters))if(!(name in filters)||STACK_ORDER.indexOf(found)<STACK_ORDER.indexOf(filters[name]))filters[name]=found;
    return {target,sessions:[...members].sort((a,b)=>b.night.localeCompare(a.night)),first:nights[0],last:nights.at(-1),seconds:stackSeconds(members),filters:Object.fromEntries(Object.entries(filters).sort(([a],[b])=>a.localeCompare(b))),
      elsewhere:done.has(target)&&!members.some(s=>['stacked','marked'].includes(s.stacking.state))};});
  const name=(a,b)=>a.target.localeCompare(b.target,undefined,{numeric:true});
  return rows.sort(sort==='name'?name:sort==='date'?(a,b)=>b.last.localeCompare(a.last)||name(a,b):(a,b)=>b.seconds-a.seconds||name(a,b));
}
// Todo's Done and Dismissed are the same decisions; proof of a stack still wins, as in stack_status.py.
function stackDecided(evidence,status){return evidence==='stacked'?evidence:{done:'marked',dismissed:'skipped'}[status]||evidence;}
const api={STACK_FILTERS,stackDecided,stackState,stackEvidence,stackMatches,stackSeconds,stackGroups,LEVELS,level,duration,integrationNote,badges,campaignBadges,needsAttention};
if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.AstroContents=api;
})(typeof globalThis!=='undefined'?globalThis:this);
