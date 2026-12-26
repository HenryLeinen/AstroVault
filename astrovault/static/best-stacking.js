'use strict';
// Best stack: test stacks by PixInsight. The lights of a filter are prepared once, then every selection takes only seconds.
const bestPix={key:'',data:null,error:'',setup:null,choice:{},request:0,timer:null};
const bestPixIds=()=>bestStack.view?bestStack.view.rows.map(r=>r.id).sort((a,b)=>a-b):[];
const bestSize=bytes=>bytes>=1e10?`${Math.round(bytes/1e9)} GB`:bytes>=1e9?`${(bytes/1e9).toFixed(1)} GB`:`${Math.max(1,Math.round(bytes/1e6))} MB`;
const bestSame=(a,b)=>a.length===b.length&&a.every(i=>b.includes(i));
async function bindStacking(){
 const box=$('#best-pixinsight');if(!box)return;const key=bestKey();
 if(bestPix.key!==key)Object.assign(bestPix,{key,data:null,error:'',setup:null,choice:{}});
 drawStacking();await loadStacking();}
async function loadStacking(){
 const request=++bestPix.request,ids=bestPixIds();clearTimeout(bestPix.timer);if(!ids.length)return;
 try{const data=(await api('stacking',{ids})).result;if(request!==bestPix.request)return;bestPix.data=data;bestPix.error='';}catch(error){if(request!==bestPix.request)return;bestPix.error=error.message;}
 drawStacking();if(bestPix.data?.job.running)watchStacking();}
// Follows PixInsight while this page is open; it continues when you leave the page.
function watchStacking(){clearTimeout(bestPix.timer);bestPix.timer=setTimeout(async()=>{
 if(page!=='best-stack'||!$('#best-pixinsight')||!bestPix.data)return;let job;try{job=await api('stacking');}catch{return watchStacking();}
 if(!bestPix.data)return;if(!job.running)return loadStacking();bestPix.data.job=job;const box=$('#best-pix-job');if(box)box.innerHTML=stackingJob(job);bindStop();watchStacking();},700);}
function stackingJob(job){const other=job.set!==bestPix.data?.set?.id&&job.kind==='stack';
 return `<div class="best-progress">${job.total?`<progress max="${job.total}" value="${job.done}" aria-label="PixInsight progress"></progress>`:'<progress aria-label="PixInsight is working"></progress>'}<span>${other?'Another session: ':''}${esc(job.step)}${job.total?`: ${job.done} of ${job.total}`:'…'}</span><button id="best-pix-stop">Stop</button></div>`;}
function bindStop(){const stop=$('#best-pix-stop');if(stop)stop.onclick=()=>guard(async()=>{stop.disabled=true;await api('stacking-cancel',{cancel:true});});}
function calibrationText(o){if(!o)return 'None';const what=o.master?`Master ${o.kind==='DARKFLAT'?'flat dark':o.kind.toLowerCase()}`:`${o.count} ${{DARK:'darks',BIAS:'bias frames',FLAT:'flats'}[o.kind]||'frames'}`;
 return `${what}, ${o.night||'date unknown'}${o.days?` (${o.days} ${o.days===1?'day':'days'} apart)`:o.days===0?' (same night)':''}${o.kind==='DARK'&&o.exposure!==null?`, ${num(o.exposure,0)} s`:''}`;}
function stackingSetup(data,busy){const s=bestPix.setup;
 if(!s)return `<p class="hint">PixInsight calibrates and registers the lights of this filter once. After that, every selection you want to test is stacked in seconds, always from the same registered files and with the same settings. Your archive files are only read.</p><button class="primary" id="best-pix-setup" ${busy?'disabled':''}>Set up test stacks…</button>`;
 if(s==='loading')return '<p role="status">Checking calibration frames…</p>';
 const count=bestStack.view.model.lights.length,select=(kind,label,none)=>{const {options}=s[kind],choice=bestPix.choice[kind],bad=options.filter(o=>o.problem);
  return `<label>${label}<select data-best-cal="${kind}">${options.map(o=>`<option value="${o.id}" ${o.id===choice?'selected':''} ${o.problem?'disabled':''}>${esc(calibrationText(o))}${o.problem?' – does not fit':''}</option>`).join('')}<option value="" ${choice===null?'selected':''}>${none}</option></select></label>${choice!==null?`<p class="path">${esc(options.find(o=>o.id===choice)?.folder||'')}</p>`:`<p class="hint">${tag('!','amber')} ${kind==='flat'?'Vignetting and dust stay in the stack.':'Without darks or bias frames, flats cannot correct the lights properly.'}</p>`}${bad.length?`<details><summary>${bad.length} ${bad.length===1?'set does':'sets do'} not fit</summary>${bad.map(o=>`<p class="hint">${esc(calibrationText(o))}: ${esc(o.problem)}.</p>`).join('')}</details>`:''}`;};
 const tight=data.needed*1.05>data.free;
 return `<div class="best-setup"><div>${select('dark','Darks or bias','No darks or bias')}</div><div>${select('flat','Flats','No flats')}</div><div><label>Working folder<span class="row"><input readonly value="${esc(data.folder)}" aria-label="Working folder"><button type="button" id="best-pix-folder">Browse…</button></span></label><p class="hint">${tight?tag('Not enough space','red')+' ':''}About ${bestSize(data.needed)} needed, ${bestSize(data.free)} free. You can remove the files at any time.</p></div></div>
 <p class="hint">AstroVault compares the pixel levels of your calibration frames with your lights, because headers alone do not reveal every wrong set.</p><div class="row"><button class="primary" id="best-pix-prepare" ${busy||tight?'disabled':''}>Prepare ${count} lights</button></div>`;}
function stackingReady(data,busy){const set=data.set,cal=set.calibration,facts=`<p class="hint">Calibrated with: ${esc(calibrationText(cal.dark))} · flats: ${esc(calibrationText(cal.flat))}.${set.failed.length?` ${set.failed.length} ${set.failed.length===1?'light':'lights'} could not be registered and cannot be stacked.`:''}</p>`;
 return `${facts}${set.ready?'<div class="row" id="best-pix-actions"></div>':`<p class="hint">${busy?'':set.stacks.length?'The registered lights are not there any more. Your stacks are kept. To stack more selections, prepare the lights again with the same calibration.':'The lights are not prepared completely. Preparing continues where it stopped.'}</p><button class="primary" id="best-pix-prepare" ${busy?'disabled':''}>${set.stacks.length?'Prepare the lights again':'Continue preparing'}</button>`}
 ${set.stacks.length?table(['Stack','Lights','Exposure','Rejected pixels','Made',''],set.stacks.map((s,i)=>{const seconds=bestStack.view.rows.filter(r=>s.ids.includes(r.id)).reduce((n,r)=>n+(r.exposure||0),0);
  return tr([`<strong>${esc(s.label||'Selection')}</strong>${s.exists?'':' '+tag('File missing','amber')}<p class="path">${esc(s.path)}</p>`,s.ids.length,bestMinutes(seconds),`${((s.rejected[0]+s.rejected[1])*100).toFixed(1)} %`,esc(new Date(s.created*1000).toLocaleString()),`<div class="row"><button data-best-pix-use="${i}" title="Show this selection in the charts">Use</button><button data-best-pix-remove="${i}">Remove</button></div>`]);})):'<p class="hint">No test stack yet.</p>'}
 <div class="toolbar">${set.ready?`<button id="best-pix-clean" ${busy?'disabled':''}>Remove working files</button>`:''}<button id="best-pix-over" ${busy?'disabled':''}>Start over…</button></div>`;}
function drawStacking(){
 const box=$('#best-pixinsight');if(!box)return;const data=bestPix.data,job=data?.job,busy=!!job?.running;let body;
 if(!bestStack.view||bestStack.view.model.lights.length<3)body='<p class="hint">Measure at least three lights of this filter first.</p>';
 else if(!data)body=bestPix.error?`<p role="alert">${esc(bestPix.error)}</p>`:'<p role="status">Loading…</p>';
 else if(!data.pixinsight)body='<p class="hint">PixInsight was not found on the computer running AstroVault. If it is installed in an unusual place, start AstroVault with <code>ASTROVAULT_PIXINSIGHT</code> set to its program file.</p>';
 else{const own=data.set&&(data.set.ready||data.set.stacks.length||!busy);
  body=`<div id="best-pix-job" role="status">${busy?stackingJob(job):job?.error&&(!job.set||job.set===data.set?.id||!data.set)?`<p role="alert">${esc(job.error)}</p>`:job?.cancelled?'<p class="hint">PixInsight was stopped.</p>':''}</div>${bestPix.error?`<p role="alert">${esc(bestPix.error)}</p>`:''}`+(own?stackingReady(data,busy):busy&&data.set?'':stackingSetup(data,busy));}
 box.innerHTML=`<div class="panel-head"><h2>Test stacks with PixInsight</h2></div>${body}`;bindStop();drawStackingActions();if(!data)return;
 const ask=(selector,action)=>{const b=$(selector);if(b)b.onclick=()=>guard(async()=>{b.disabled=true;try{await action();}finally{if(b.isConnected)b.disabled=false;}});};
 const begin=async(path,value)=>{bestPix.data.job=(await api(path,value)).result;await loadStacking();};
 ask('#best-pix-setup',async()=>{const key=bestPix.key;bestPix.setup='loading';drawStacking();try{const found=(await api('stacking-calibration',{ids:bestPixIds()})).result;if(bestPix.key!==key)return;bestPix.setup=found;bestPix.choice={dark:found.dark.choice,flat:found.flat.choice};}catch(error){bestPix.setup=null;throw error;}finally{if(bestPix.key===key)drawStacking();}});
 box.querySelectorAll('[data-best-cal]').forEach(s=>s.onchange=()=>{bestPix.choice[s.dataset.bestCal]=s.value?Number(s.value):null;drawStacking();});
 if($('#best-pix-folder'))$('#best-pix-folder').onclick=()=>openFolderPicker('stacking',data.place);
 ask('#best-pix-prepare',()=>{const cal=data.set?.calibration;return begin('stacking-prepare',{ids:bestPixIds(),dark:cal?cal.dark?.id??null:bestPix.choice.dark,flat:cal?cal.flat?.id??null:bestPix.choice.flat});});
 ask('#best-pix-clean',async()=>{await api('stacking-remove',{set:data.set.id,what:'working'});await loadStacking();});
 ask('#best-pix-over',async()=>{const n=data.set.stacks.length;if(!confirm(n?`Start over? This deletes the registered lights and ${n===1?'the test stack':`all ${n} test stacks`} of this filter. Your archive is not touched.`:'Start over? This deletes the registered lights of this filter. Your archive is not touched.'))return;await api('stacking-remove',{set:data.set.id,what:'all'});bestPix.setup=null;await loadStacking();});
 box.querySelectorAll('[data-best-pix-use]').forEach(b=>b.onclick=()=>takeSelection(data.set.stacks[Number(b.dataset.bestPixUse)].ids));
 box.querySelectorAll('[data-best-pix-remove]').forEach(b=>b.onclick=()=>guard(async()=>{const s=data.set.stacks[Number(b.dataset.bestPixRemove)];if(!confirm(`Delete the test stack “${s.label||'Selection'}” of ${s.ids.length} lights?`))return;await api('stacking-remove',{set:data.set.id,what:'stack',stack:s.id});await loadStacking();}));}
// Follows the selection while it changes in the charts.
function drawStackingActions(){
 const box=$('#best-pix-actions'),set=bestPix.data?.set,view=bestStack.view;if(!box||!set||!view)return;const busy=!!bestPix.data.job.running,able=new Set(set.lights.map(Number)),usable=ids=>[...ids].filter(i=>able.has(i));
 const you=usable(bestSelection(view)),tip=usable(view.best.choice?.ids||[]),done=ids=>set.stacks.some(s=>s.exists&&bestSame(s.ids,ids)),same=bestSame(you,tip),goal=AstroBest.GOALS[bestGoal].label.toLowerCase();
 const button=(id,text,ids,main)=>`<button id="${id}" class="${main?'primary':''}" ${busy||ids.length<3||done(ids)?'disabled':''}>${text} (${ids.length} lights)${done(ids)?' ✓':''}</button>`;
 box.innerHTML=button('best-pix-you',same?'Stack your selection, the same as AstroVault’s':'Stack your selection',you,true)+(same||!tip.length?'':button('best-pix-tip','Stack AstroVault’s suggestion',tip,false));
 const start=(id,ids,label)=>{const b=$('#'+id);if(b)b.onclick=()=>guard(async()=>{b.disabled=true;try{bestPix.data.job=(await api('stacking-stack',{set:set.id,ids,label})).result;}finally{await loadStacking();}});};
 start('best-pix-you',you,same?`AstroVault (${goal})`:'You');start('best-pix-tip',tip,`AstroVault (${goal})`);}
