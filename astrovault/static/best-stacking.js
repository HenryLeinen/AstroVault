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
 drawStacking();refreshPlay(false);if(bestPix.data?.job.running)watchStacking();}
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
 ${stackingBoard(set,busy)}
 <div class="toolbar">${set.ready?`<button id="best-pix-clean" ${busy?'disabled':''}>Remove working files</button>`:''}<button id="best-pix-over" ${busy?'disabled':''}>Start over…</button></div>`;}
// Whose stack it is depends on the goal: AstroVault's is the one of its current suggestion.
function bestBoard(view=bestStack.view){const set=bestPix.data?.set;if(!set||!view||bestPix.key!==bestKey())return null;const able=new Set(set.lights),tip=(view.best.choice?.ids||[]).filter(i=>able.has(i));let n=0;
 const predicted=ids=>AstroBest.predict(view.model,view.model.lights.filter(l=>ids.includes(l.id)),bestGoal).effective,base=predicted(set.lights),many=set.stacks.filter(s=>s.label==='You').length>1;
 const stacks=set.stacks.slice().reverse().map(s=>{const by=bestSame(s.ids,tip)?'AstroVault':s.base?'':s.label==='You'?'You':'';if(s.label==='You')n++;const rival=view.rivals.find(r=>r.label!=='AstroVault'&&bestSame(r.ids.filter(i=>able.has(i)),s.ids));
  return {...s,by,name:by==='AstroVault'?'AstroVault'+(s.base?' (all lights)':''):by==='You'?'You'+(many?' '+n:''):s.base?'All lights':s.label||'Selection',note:rival?(rival.label==='Your stack'?'Same lights as your earlier stack':`Same lights as your set “${rival.label}”`):'',predicted:base?predicted(s.ids)/base:null};});
 return {stacks:AstroBest.rank(stacks,bestGoal),base,tip};}
// For the chart above: measured scores, on the scale of its prediction for all lights.
function bestMeasured(view){const board=bestBoard(view);return board?board.stacks.filter(s=>s.score!==null).map(s=>({...s,base:board.base})):[];}
function bestVerdict(board){const of=by=>board.stacks.find(s=>s.by===by&&s.score!==null),you=of('You'),vault=of('AstroVault');
 if(!vault)return ['','Stack AstroVault’s suggestion to set the score to beat.'];if(!you)return ['',`AstroVault’s stack reached ${bestPercent(vault.score)}. Change the selection in the charts and stack your own to beat it.`];
 const gap=you.score/vault.score-1;return Math.abs(gap)<=AstroBest.DRAW?['draw',`Draw: ${esc(you.name)} ${bestPercent(you.score)}, AstroVault ${bestPercent(vault.score)}. Differences up to ${bestPercent(AstroBest.DRAW)} do not count.`]:gap>0?['good',`You win: ${esc(you.name)} is ${bestPercent(gap)} better than AstroVault.`]:['',`AstroVault leads: your best stack is ${bestPercent(-gap)} below its result.`];}
function stackingBoard(set,busy){const board=bestBoard();if(!board?.stacks.length)return '<p class="hint">No test stack yet. The first one also makes the stack of all lights, which every other stack is compared with.</p>';
 const based=board.stacks.some(s=>s.base),waiting=based&&board.stacks.some(s=>!s.measured&&s.exists),[kind,text]=based?bestVerdict(board):['',set.ready?'The stack of all lights is missing. The others are compared with it.':'The stack of all lights is missing. The others are compared with it. Prepare the lights again to make it.'];
 return `<h3>Leaderboard <span class="muted">measured, ${AstroBest.GOALS[bestGoal].label.toLowerCase()}</span></h3><p class="best-verdict ${kind}">${text}</p>
 ${table(['Place','Stack','Lights','Quality score','Predicted','SNR','FWHM px','Eccentricity',''],board.stacks.map(s=>{const i=set.stacks.findIndex(o=>o.id===s.id),q=s.quality,seconds=bestStack.view.rows.filter(r=>s.ids.includes(r.id)).reduce((n,r)=>n+(r.exposure||0),0);
  return tr([s.place??'—',`<strong>${esc(s.name)}</strong>${s.exists?'':' '+tag('File missing','amber')}${s.note?`<p class="hint">${esc(s.note)}</p>`:''}${s.problem?`<p class="hint">Could not be measured: ${esc(s.problem)}</p>`:s.measured&&!q&&based?'<p class="hint">Too few stars to compare it.</p>':''}<details><summary>Details</summary><p class="hint">${bestMinutes(seconds)} · ${((s.rejected[0]+s.rejected[1])*100).toFixed(1)} % of pixels rejected · ${esc(new Date(s.created*1000).toLocaleString())}</p><p class="path">${esc(s.path)}</p></details>`,s.ids.length,s.score===null?'—':`<strong>${bestPercent(s.score)}</strong>`,s.predicted===null?'—':bestPercent(s.predicted),q?bestPercent(q.snr):'—',q?num(q.fwhm,2):'—',q?num(q.eccentricity,2):'—',
   `<div class="row"><button data-best-pix-use="${i}" title="Show this selection in the charts">Use</button>${s.base&&set.stacks.length>1?'':`<button data-best-pix-remove="${i}" ${busy?'disabled':''}>Remove</button>`}</div>`]);}))}
 ${waiting?`<div class="row"><button id="best-pix-measure" ${busy?'disabled':''}>Measure stacks</button></div>`:!based&&set.ready?`<div class="row"><button id="best-pix-base" ${busy?'disabled':''}>Stack all lights and measure (${set.lights.length} lights)</button></div>`:''}<details class="best-explain"><summary>How is this measured?</summary><p class="hint">AstroVault measures the finished stacks and compares them with the stack of all lights (100 %). SNR is the brightness of the stars divided by the noise of the sky. Brightness and width are compared on the same stars in both stacks. The noise is measured in blocks of 2×2 pixels, because aligning the lights smooths single pixels by varying amounts.</p><p class="hint">The score is SNR² ÷ star area, weighted by the goal as in the prediction, so changing the goal can change the order. Stacks within ${bestPercent(AstroBest.DRAW)} share a place. Satellite trails and gradients are not judged: look at the stacks before you decide.</p></details>`;}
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
 ask('#best-pix-base',()=>begin('stacking-stack',{set:data.set.id,ids:data.set.lights,label:'All lights'}));
 ask('#best-pix-measure',()=>begin('stacking-measure',{set:data.set.id}));
 ask('#best-pix-clean',async()=>{await api('stacking-remove',{set:data.set.id,what:'working'});await loadStacking();});
 ask('#best-pix-over',async()=>{const n=data.set.stacks.length;if(!confirm(n?`Start over? This deletes the registered lights and ${n===1?'the test stack':`all ${n} test stacks`} of this filter. Your archive is not touched.`:'Start over? This deletes the registered lights of this filter. Your archive is not touched.'))return;await api('stacking-remove',{set:data.set.id,what:'all'});bestPix.setup=null;await loadStacking();});
 box.querySelectorAll('[data-best-pix-use]').forEach(b=>b.onclick=()=>takeSelection(data.set.stacks[Number(b.dataset.bestPixUse)].ids));
 box.querySelectorAll('[data-best-pix-remove]').forEach(b=>b.onclick=()=>guard(async()=>{const s=data.set.stacks[Number(b.dataset.bestPixRemove)];if(!confirm(`Delete the test stack “${s.label||'Selection'}” of ${s.ids.length} lights?`))return;await api('stacking-remove',{set:data.set.id,what:'stack',stack:s.id});await loadStacking();}));}
// Follows the selection while it changes in the charts.
function drawStackingActions(){
 const box=$('#best-pix-actions'),set=bestPix.data?.set,view=bestStack.view;if(!box||!set||!view)return;const busy=!!bestPix.data.job.running,able=new Set(set.lights),usable=ids=>[...ids].filter(i=>able.has(i));
 const you=usable(bestSelection(view)),tip=usable(view.best.choice?.ids||[]),done=ids=>set.stacks.some(s=>s.exists&&bestSame(s.ids,ids)),same=bestSame(you,tip),goal=AstroBest.GOALS[bestGoal].label.toLowerCase();
 const button=(id,text,ids,main)=>`<button id="${id}" class="${main?'primary':''}" ${busy||ids.length<3||done(ids)?'disabled':''}>${text} (${ids.length} lights)${done(ids)?' ✓':''}</button>`;
 box.innerHTML=button('best-pix-you',same?'Stack your selection, the same as AstroVault’s':'Stack your selection',you,true)+(same||!tip.length?'':button('best-pix-tip','Stack AstroVault’s suggestion',tip,false));
 const start=(id,ids,label)=>{const b=$('#'+id);if(b)b.onclick=()=>guard(async()=>{b.disabled=true;try{bestPix.data.job=(await api('stacking-stack',{set:set.id,ids,label})).result;}finally{await loadStacking();}});};
 start('best-pix-you',you,same?`AstroVault (${goal})`:'You');start('best-pix-tip',tip,`AstroVault (${goal})`);}
