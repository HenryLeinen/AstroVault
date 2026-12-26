'use strict';
// Best stack: one session at a time. Measures its raw lights and stacks from the pixels.
const bestStack={target:'',session:'',filter:'',others:false,values:new Map(),loaded:new Set(),request:0,timer:null,job:null};
const BEST_METRICS=[
 ['transparency','Light of the same stars, compared with the clearest frames of this filter. Clouds and haze lower it. Higher is better.'],
 ['noise','Pixel scatter of the sky, mostly caused by sky glow. Lower is better.'],
 ['background','Brightness of the sky, including the camera offset. Lower is better.'],
 ['gradient','Difference between the darkest and the brightest parts of the sky. Raw lights include vignetting. Lower is better.'],
 ['fwhm','Star width in pixels: seeing, focus and guiding. Lower is better.'],
 ['eccentricity','0 is a round star; from about 0.6 elongation becomes visible. Lower is better.'],
 ['stars','Number of detected stars. Higher is better.']];
const bestLink=id=>`<button class="link" data-best-frame="${id}">`;
function bestSession(){return db.sessions.find(s=>AstroSessions.key(s)===bestStack.session);}
function bestFrames(session){return AstroCharts.rawFrames(db.frames,session.frame_ids);}
// Stacks documented or suggested for this session come first; any other stack of the target can be added.
function bestStacks(session){const own=new Set((session.association?.stacks||[]).map(s=>s.id)),usable=f=>f.present&&!f.scan_error&&f.kind==='LIGHT'&&f.stage==='MASTER';
 return db.frames.filter(f=>usable(f)&&(own.has(f.id)||bestStack.others&&frameTitle(f)===session.target)).map(f=>({frame:f,own:own.has(f.id)})).sort((a,b)=>b.own-a.own||String(a.frame.filter).localeCompare(String(b.frame.filter))||a.frame.path.localeCompare(b.frame.path));}
function bestRow(f){const v=bestStack.values.get(f.id)||{},row={...f,metric_meta:{fwhm:{unit:'px'}}};for(const [key] of BEST_METRICS)row[key]=v[key]??null;return row;}
function bestStackPage(){
 const targets=[...new Set(db.sessions.map(s=>s.target))].sort((a,b)=>a.localeCompare(b,undefined,{numeric:true}));
 if(!targets.length)return empty('No sessions yet','Scan dated raw lights first.');
 if(!targets.includes(bestStack.target)){bestStack.target='';bestStack.session='';}
 const sessions=db.sessions.filter(s=>s.target===bestStack.target);if(!sessions.some(s=>AstroSessions.key(s)===bestStack.session))bestStack.session=sessions.length===1?AstroSessions.key(sessions[0]):'';
 return panel('Choose a session',`<div class="toolbar best-toolbar"><label>Target<select id="best-target"><option value="">Choose a target…</option>${targets.map(t=>`<option ${t===bestStack.target?'selected':''}>${esc(t)}</option>`).join('')}</select></label><label>Session<select id="best-session" ${sessions.length?'':'disabled'}><option value="">Choose a session…</option>${sessions.map(s=>`<option value="${esc(AstroSessions.key(s))}" ${AstroSessions.key(s)===bestStack.session?'selected':''}>${esc(s.night)} · ${esc(s.train)} · ${s.count} lights · ${hours(s.exposure)} h</option>`).join('')}</select></label></div><div id="best-job" role="status"></div>`)+'<div id="best-content"></div>';}
function bindBestStack(){
 if(!$('#best-target'))return;
 $('#best-target').onchange=e=>{Object.assign(bestStack,{target:e.target.value,session:'',filter:'',others:false});render();};
 $('#best-session').onchange=e=>{Object.assign(bestStack,{session:e.target.value,filter:'',others:false});render();};
 drawBestStack();watchMeasuring();}
function bestIds(session){return [...bestFrames(session).map(f=>f.id),...bestStacks(session).map(s=>s.frame.id)];}
async function loadBestValues(session){const ids=bestIds(session);if(!ids.length)return;const frames=(await api('measurements',{ids})).result.frames;for(const id of ids){const value=frames[id];value?bestStack.values.set(id,value):bestStack.values.delete(id);bestStack.loaded.add(id);}}
async function drawBestStack(reload=false){
 const box=$('#best-content'),session=bestSession();if(!box)return;if(!session){box.innerHTML=empty('Which session shall we look at?','Choose a target and one of its sessions.');return;}
 const request=++bestStack.request,ids=bestIds(session);
 if(reload||ids.some(id=>!bestStack.loaded.has(id))){if(!reload)box.innerHTML='<p role="status">Loading measurements…</p>';try{await loadBestValues(session);}catch(error){if(request===bestStack.request)box.innerHTML=`<p role="alert">${esc(error.message)}</p>`;return;}}
 if(request!==bestStack.request||page!=='best-stack'||!$('#best-content'))return;
 $('#best-content').innerHTML=bestLights(session)+bestStackList(session);bindBestContent(session);drawMeasuring();}
function bestMeasureButtons(kind,frames){const open=frames.filter(f=>!bestStack.values.has(f.id)).length;
 return open?`<button class="primary" data-best-measure="${kind}">Measure ${open} ${kind==='lights'?(open===1?'light':'lights'):(open===1?'stack':'stacks')}</button>`:frames.length?`<button data-best-measure="${kind}" data-best-again>Measure again</button>`:'';}
function bestFailures(frames){const failed=frames.filter(f=>bestStack.values.get(f.id)?.error);return failed.length?`<details class="best-failed"><summary>${failed.length} could not be measured</summary>${failed.map(f=>`<p class="path">${esc(f.path)}<br>${esc(bestStack.values.get(f.id).error)}</p>`).join('')}</details>`:'';}
function bestLights(session){
 const frames=bestFrames(session),filters=[...new Set(frames.map(f=>f.filter||'Unknown filter'))].sort();if(!filters.includes(bestStack.filter))bestStack.filter=filters[0]||'';
 const measured=frames.filter(f=>bestStack.values.has(f.id)),shown=frames.filter(f=>(f.filter||'Unknown filter')===bestStack.filter),rows=shown.map(bestRow),any=shown.some(f=>{const v=bestStack.values.get(f.id);return v&&!v.error;});
 const known=v=>typeof v==='number';
 const chart=([key,text])=>`<section class="metric-plot" data-best-plot="${key}"><h3>${esc(AstroCharts.label(key))} <span class="muted">[${esc(AstroCharts.metricUnitLabel(rows,key))}]</span></h3><p class="hint">${esc(text)}</p>${rows.some(r=>known(r[key]))?AstroCharts.scatter(rows,key):`<div class="chart-empty">${key==='transparency'?'The stars of these frames could not be matched with each other.':'No usable measurement in these frames.'}</div>`}</section>`;
 const cell=(v,n)=>known(v)?num(v,n):'—';
 return `<section class="panel"><div class="panel-head"><h2>Raw lights</h2><div class="row">${bestMeasureButtons('lights',frames)}</div></div><p class="hint">${measured.length} of ${frames.length} lights measured. AstroVault reads the images and measures them all in the same way. The files and the values recorded by your capture software stay unchanged.</p>${bestFailures(frames)}
 <div class="toolbar best-filters" role="group" aria-label="Filter">${filters.map(f=>`<button data-best-filter="${esc(f)}" class="${f===bestStack.filter?'primary':''}" aria-pressed="${f===bestStack.filter}">${esc(f)} <span>${frames.filter(x=>(x.filter||'Unknown filter')===f).length}</span></button>`).join('')}</div>
 ${any?`<div class="analysis-grid">${BEST_METRICS.map(chart).join('')}</div><p class="hint">Levels use a 16-bit scale (0–65,535) for every camera. Click a dot to open the image.</p>
 <details class="best-table"><summary>All values</summary>${table(['Image','Time (UTC)','Transparency','Noise','Background','Gradient','FWHM px','Eccentricity','Stars'],rows.slice().sort((a,b)=>String(a.observed).localeCompare(String(b.observed))).map(r=>tr([`${bestLink(r.id)}${esc(r.path.split(/[\\/]/).pop())}</button>`,esc(String(r.observed||'').slice(11,19)),cell(r.transparency,2),cell(r.noise,1),cell(r.background,0),cell(r.gradient,0),cell(r.fwhm,2),cell(r.eccentricity,2),cell(r.stars,0)])))}</details>`:empty('Not measured yet','Measure the lights to see clouds, sky glow, noise and star shapes for this filter.')}</section>`;}
function bestStackList(session){
 const stacks=bestStacks(session),frames=stacks.map(s=>s.frame),cell=(v,n)=>typeof v==='number'?num(v,n):'—';
 return `<section class="panel"><div class="panel-head"><h2>Finished stacks</h2><div class="row"><label class="check-label"><input type="checkbox" id="best-others" ${bestStack.others?'checked':''}> Show all stacks of ${esc(session.target)}</label>${bestMeasureButtons('stacks',frames)}</div></div>
 <p class="hint">Stacked but unprocessed images (master lights). Stretched or processed images are not listed, because processing changes noise and brightness. Values are only comparable between stacks of the same size and scaling: drizzle, for example, changes star width and noise.</p>${bestFailures(frames)}
 ${stacks.length?table(['Stack','Filter','Image size','Noise','Background','Gradient','FWHM px','Eccentricity','Stars','Star flux'],stacks.map(({frame:f,own})=>{const v=bestStack.values.get(f.id)||{};return tr([`${bestLink(f.id)}${esc(f.path.split(/[\\/]/).pop())}</button>${f.image_index?` <span class="muted">image ${f.image_index+1}</span>`:''}${own?'':' '+tag('Other session')}<p class="path">${esc(f.path.replace(/[\\/][^\\/]*$/,''))}</p>`,esc(f.filter),v.width?`${v.width} × ${v.height}`:f.width?`${f.width} × ${f.height}`:'—',cell(v.noise,2),cell(v.background,1),cell(v.gradient,1),cell(v.fwhm,2),cell(v.eccentricity,2),cell(v.stars,0),cell(v.flux,0)]);})):'<p class="hint">No stack is associated with this session. If you stacked it before, show all stacks of the target.</p>'}</section>`;}
function bindBestContent(session){const box=$('#best-content');
 box.querySelectorAll('[data-best-filter]').forEach(b=>b.onclick=()=>{bestStack.filter=b.dataset.bestFilter;drawBestStack();});
 const open=(id,list)=>{galleryMatches=list;showViewer(id);},shown=()=>bestFrames(session).filter(f=>(f.filter||'Unknown filter')===bestStack.filter);
 box.querySelectorAll('circle[data-frame-id]').forEach(dot=>dot.onclick=()=>open(Number(dot.dataset.frameId),shown()));
 box.querySelectorAll('[data-best-frame]').forEach(b=>b.onclick=()=>{const id=Number(b.dataset.bestFrame),lights=shown();open(id,lights.some(f=>f.id===id)?lights:bestStacks(session).map(s=>s.frame));});
 $('#best-others').onchange=e=>{bestStack.others=e.target.checked;drawBestStack();};
 box.querySelectorAll('[data-best-measure]').forEach(b=>b.onclick=()=>guard(async()=>{const again='bestAgain' in b.dataset,ids=(b.dataset.bestMeasure==='lights'?bestFrames(session):bestStacks(session).map(s=>s.frame)).map(f=>f.id);b.disabled=true;try{bestStack.job=(await api('measure',{ids,again})).result;notice('');}finally{b.disabled=false;}drawMeasuring();if(bestStack.job.running)watchMeasuring();else drawBestStack(true);}));}
function drawMeasuring(){const box=$('#best-job'),job=bestStack.job;if(!box)return;const running=!!job?.running;document.querySelectorAll('[data-best-measure]').forEach(b=>b.disabled=running);
 if(!job||!job.total){box.innerHTML='';return;}
 if(running){const seconds=Date.now()/1000-job.started,left=job.done>4?Math.round(seconds/job.done*(job.total-job.done)):null;box.innerHTML=`<div class="best-progress"><progress max="${job.total}" value="${job.done}" aria-label="Measuring images"></progress><span>Measuring images: ${job.done} of ${job.total}${left===null?'':left<60?' · less than a minute left':` · about ${Math.round(left/60)} min left`}</span><button id="best-cancel">Stop</button></div>`;$('#best-cancel').onclick=()=>guard(async()=>{$('#best-cancel').disabled=true;await api('measure-cancel',{cancel:true});});return;}
 const failed=job.failed?`${job.failed} of ${job.total} images could not be measured. ${job.errors[0]?.error||''}`:'';
 box.innerHTML=job.error?`<p role="alert">Measuring stopped: ${esc(job.error)}</p>`:job.cancelled?`<p class="hint">Stopped after ${job.done} of ${job.total} images. The values measured so far are saved.</p>`:failed?`<p role="alert">${esc(failed)}</p>`:'';}
// Follows the background job while this page is open; the job itself continues when you leave it.
async function watchMeasuring(){clearTimeout(bestStack.timer);if(page!=='best-stack')return;const before=!!bestStack.job?.running;let job;try{job=await api('measure');}catch{bestStack.timer=setTimeout(watchMeasuring,3000);return;}if(page!=='best-stack')return;bestStack.job=job;drawMeasuring();if(job.running)bestStack.timer=setTimeout(watchMeasuring,1000);else if(before){bestStack.loaded.clear();await drawBestStack(true);}}
// Image details: the measured values, if there are any.
async function measuredDetails(f){if(f.kind!=='LIGHT'||!['RAW','MASTER'].includes(f.stage))return '';let v;try{v=(await api('measurements',{ids:[f.id]})).result.frames[f.id];}catch{return '';}if(!v||v.error)return '';
 return '<h3>Measured by AstroVault</h3>'+table(['Metric','Value','Unit'],['background','gradient','noise','fwhm','eccentricity','stars','flux'].filter(k=>typeof v[k]==='number').map(k=>tr([esc(AstroCharts.label(k)),esc(Number(v[k].toPrecision(4))),esc(k==='fwhm'?'px':AstroCharts.metricUnitLabel([],k))])));}
