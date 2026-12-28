'use strict';
// Best stack: one session at a time. Measures its raw lights and stacks from the pixels.
const bestStack={target:'',session:'',group:'',others:false,values:new Map(),loaded:new Set(),sets:new Map(),request:0,timer:null,job:null,mark:false,metric:'fwhm',view:null};
const BEST_METRICS=[
 ['transparency','Light of the same stars, compared with the clearest frames of this filter. Clouds and haze lower it. Higher is better.'],
 ['noise','Pixel scatter of the sky, mostly caused by sky glow. Lower is better.'],
 ['background','Brightness of the sky, including the camera offset. Lower is better.'],
 ['gradient','Difference between the darkest and the brightest parts of the sky. Raw lights include vignetting. Lower is better.'],
 ['fwhm','Star width in pixels: seeing, focus and guiding. Lower is better.'],
 ['eccentricity','0 is a round star; from about 0.6 elongation becomes visible. Lower is better.'],
 ['stars','Number of detected stars. Higher is better.'],
 ['trail','Satellites and airplanes: 0 is none, 1–3 barely visible, 10 a bright airplane. Open a light to see its trails marked. Stacking removes most of a trail, so check the stack before you reject a light.']];
const trailsOpen=f=>{const v=bestStack.values.get(f.id);return f.stage==='RAW'&&v&&!v.error&&v.trail===undefined;};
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
 $('#best-target').onchange=e=>{Object.assign(bestStack,{target:e.target.value,session:'',group:'',others:false});render();};
 $('#best-session').onchange=e=>{Object.assign(bestStack,{session:e.target.value,group:'',others:false});render();};
 drawBestStack();watchMeasuring();}
function bestIds(session){return [...bestFrames(session).map(f=>f.id),...bestStacks(session).map(s=>s.frame.id)];}
async function loadBestValues(session){const ids=bestIds(session);if(!ids.length)return;const frames=(await api('measurements',{ids})).result.frames;for(const id of ids){const value=frames[id];value?bestStack.values.set(id,value):bestStack.values.delete(id);bestStack.loaded.add(id);}
 const lights=bestFrames(session).map(f=>f.id);if(lights.length&&!bestStack.sets.has(bestStack.session))bestStack.sets.set(bestStack.session,(await api('saved-selections',{ids:lights})).result);}
async function drawBestStack(reload=false){
 const box=$('#best-content'),session=bestSession();if(!box)return;if(!session){box.innerHTML=empty('Which session shall we look at?','Choose a target and one of its sessions.');return;}
 const request=++bestStack.request,ids=bestIds(session);
 if(reload||ids.some(id=>!bestStack.loaded.has(id))){if(!reload)box.innerHTML='<p role="status">Loading measurements…</p>';try{await loadBestValues(session);}catch(error){if(request===bestStack.request)box.innerHTML=`<p role="alert">${esc(error.message)}</p>`;return;}}
 if(request!==bestStack.request||page!=='best-stack'||!$('#best-content'))return;
 const open=$('.best-table')?.open;bestStack.view=null;$('#best-content').innerHTML=bestLights(session)+'<section class="panel" id="best-pixinsight"></section>'+bestStackList(session);bindBestContent(session);bindStacking();if(open&&$('.best-table'))$('.best-table').open=true;drawMeasuring();}
function bestMeasureButtons(kind,frames){const open=frames.filter(f=>!bestStack.values.has(f.id)).length,trails=frames.filter(trailsOpen).length;
 if(!open&&trails)return `<button class="primary" data-best-measure="${kind}">Look for trails in ${trails} ${trails===1?'light':'lights'}</button>`;
 return open?`<button class="primary" data-best-measure="${kind}">Measure ${open} ${kind==='lights'?(open===1?'light':'lights'):(open===1?'stack':'stacks')}</button>`:frames.length?`<button data-best-measure="${kind}" data-best-again>Measure again</button>`:'';}
function bestFailures(frames){const failed=frames.filter(f=>bestStack.values.get(f.id)?.error);return failed.length?`<details class="best-failed"><summary>${failed.length} could not be measured</summary>${failed.map(f=>`<p class="path">${esc(f.path)}<br>${esc(bestStack.values.get(f.id).error)}</p>`).join('')}</details>`:'';}
// Only lights with the same filter and exposure settings go into one stack.
function bestGroups(session){const groups=new Map(),name=f=>f.filter||'Unknown filter';
 for(const f of bestFrames(session)){const key=JSON.stringify([f.camera,f.telescope,name(f),f.exposure,f.gain,f.offset,f.binx,f.readmode,f.width,f.height]);if(!groups.has(key))groups.set(key,{key,filter:name(f),frames:[]});groups.get(key).frames.push(f);}
 const list=[...groups.values()].sort((x,y)=>x.filter.localeCompare(y.filter)||y.frames.length-x.frames.length);
 for(const g of list){const f=g.frames[0],twins=list.filter(o=>o.filter===g.filter);g.label=g.filter+(twins.length>1?` · ${num(f.exposure,0)} s`+(twins.some(o=>o!==g&&o.frames[0].exposure===f.exposure)?` · gain ${f.gain??'?'}`:''):'');}
 return list;}
function bestLights(session){
 const frames=bestFrames(session),groups=bestGroups(session);if(!groups.some(g=>g.key===bestStack.group))bestStack.group=groups.slice().sort((x,y)=>y.frames.length-x.frames.length)[0]?.key||'';
 const group=groups.find(g=>g.key===bestStack.group),measured=frames.filter(f=>bestStack.values.has(f.id)),shown=group?.frames||[],any=shown.some(f=>{const v=bestStack.values.get(f.id);return v&&!v.error;});
 return `<section class="panel"><div class="panel-head"><h2>Raw lights</h2><div class="row">${bestMeasureButtons('lights',frames)}</div></div><p class="hint">${measured.length} of ${frames.length} lights measured. AstroVault reads the images and measures them all in the same way. The files and the values recorded by your capture software stay unchanged.</p>${bestFailures(frames)}
 <div class="toolbar best-filters" role="group" aria-label="Filter">${groups.map(g=>`<button data-best-group="${esc(g.key)}" class="${g===group?'primary':''}" aria-pressed="${g===group}">${esc(g.label)} <span>${g.frames.length}</span></button>`).join('')}</div>
 ${any?bestPlay(session,group):empty('Not measured yet','Measure the lights to see clouds, sky glow, noise and star shapes for this filter.')}</section>`;}
// --- Playing: limits and single choices, kept in this browser per session and filter -------------------------
const bestStore={all(){try{return JSON.parse(localStorage.getItem('astrovault-best-stack'))||{};}catch{return {};}},save(change){try{localStorage.setItem('astrovault-best-stack',JSON.stringify({...this.all(),...change}));}catch{/* private window: lasts until the page is left */}}};
const bestKey=()=>bestStack.session+bestStack.group,bestGames=new Map();
let bestGoal=AstroBest.GOALS[bestStore.all().goal]?bestStore.all().goal:'balanced';
let bestPlot=bestStore.all().plot==='series'?'series':'timeline';
function bestGame(){const key=bestKey();if(!bestGames.has(key)){const old=bestStore.all().games?.[key];bestGames.set(key,{limits:{...old?.limits},choices:{...old?.choices},trail:[]});}return bestGames.get(key);}
function saveGame(){const game=bestGame(),games={...bestStore.all().games};if(Object.keys(game.limits).length||Object.keys(game.choices).length)games[bestKey()]={limits:game.limits,choices:game.choices};else delete games[bestKey()];bestStore.save({games});}
const bestMinutes=s=>s>=5940?`${(s/3600).toFixed(2)} h`:`${(s/60).toFixed(1)} min`;
const bestPercent=v=>`${(v*100).toFixed(0)} %`;
const bestMore=metric=>AstroBest.MORE.has(metric);
// Where a limit rests while it rejects nothing: just outside the values.
function bestEdge(rows,metric){const s=AstroCharts.summary(rows,metric);if(!s)return null;const room=(s.max-s.min)*.06||Math.max(Math.abs(s.max)*.05,.05);return bestMore(metric)?s.min-room:s.max+room;}
// Everything that stays the same while a line is dragged.
function bestView(session,group){
 const copies=AstroBest.copies(group.frames),rows=group.frames.filter(f=>!(f.id in copies)).map(bestRow),model=AstroBest.prepare(rows),best=AstroBest.optimize(model,bestGoal),usable=new Set(model.lights.map(l=>l.id)),rivals=[];
 const add=(label,note,ids)=>{const kept=[...new Set(ids.map(i=>copies[i]??i))].filter(i=>usable.has(i)),key=kept.slice().sort((a,b)=>a-b).join();if(!kept.length)return;const twin=rivals.find(r=>r.key===key);if(twin){if(twin.label==='AstroVault'&&!twin.same)twin.same=label;return;}rivals.push({key,label,note,ids:kept,...AstroBest.predict(model,model.lights.filter(l=>kept.includes(l.id)),bestGoal)});};
 if(best.choice)add('AstroVault','The fewest lights that practically reach the best prediction',best.choice.ids);
 for(const s of bestStack.sets.get(bestStack.session)||[])add(s.name,'Your saved stacking set',s.frame_ids);
 for(const f of db.frames)if(rivals.length<8&&f.stage==='MASTER'&&f.kind==='LIGHT'&&f.present&&f.stack?.input_ids?.length)add('Your stack',f.path,f.stack.input_ids);
 return {session,group,rows,copies:Object.keys(copies).length,model,best,rivals,usable,everything:AstroBest.predict(model,model.lights,bestGoal)};}
function bestSelection(view=bestStack.view){const game=bestGame(),ids=AstroBest.select(view.rows,game.limits,game.choices);return new Set([...ids].filter(i=>view.usable.has(i)));}
function bestResult(view,ids){return AstroBest.predict(view.model,view.model.lights.filter(l=>ids.has(l.id)),bestGoal);}
// Signal to noise relative to all lights. The score for faint signal is its square.
const bestSnr=(view,ids)=>{const faint=lights=>AstroBest.predict(view.model,lights,'faint').effective;return Math.sqrt(faint(view.model.lights.filter(l=>ids.has(l.id)))/faint(view.model.lights));};
function bestPlay(session,group){
 const view=bestStack.view=bestView(session,group),{rows}=view,game=bestGame(),known=v=>typeof v==='number',cell=(v,n)=>known(v)?num(v,n):'—',kept=bestSelection(view),rejected=new Set(rows.filter(r=>!kept.has(r.id)).map(r=>r.id)),flips=AstroCharts.flips(bestFrames(session));
 const chart=([key,text])=>{const edge=bestEdge(rows,key),unit=AstroCharts.metricUnitLabel(rows,key),rule=edge===null?[]:[{metric:key,unit,filter:'keep',direction:bestMore(key)?'≥':'≤',value:game.limits[key]??edge}];
  // The chart always spans the resting position, so that a line can be dragged back there.
  if(edge!==null&&key in game.limits)rule.push({metric:key,unit,filter:'edge',direction:'',value:edge});
  return `<section class="metric-plot" data-best-plot="${key}"><h3>${esc(AstroCharts.label(key))} <span class="muted">[${esc(unit)}]</span></h3><p class="hint">${esc(text)}</p>${edge!==null?AstroCharts.scatter(rows,key,bestPlot,{thresholds:rule,rejected,flips}):`<div class="chart-empty">${key==='transparency'?'The stars of these frames could not be matched with each other.':key==='trail'?'Not searched yet. Use the button above to look for trails.':'No usable measurement in these frames.'}</div>`}</section>`;};
 return `<div class="best-play"><div><p class="hint">Drag the dashed line in a chart to reject lights beyond it; red dots are rejected. Click a dot to open the image, Shift+click to keep or reject that light alone. Nothing is moved or deleted.</p><div class="toolbar"><label>Plot type<select id="best-plot"><option value="timeline" ${bestPlot==='timeline'?'selected':''}>Time series</option><option value="series" ${bestPlot==='series'?'selected':''}>Frame series</option></select></label></div><div class="best-charts">${BEST_METRICS.map(chart).join('')}</div><p class="hint">Levels use a 16-bit scale (0–65,535) for every camera.</p></div>
 <aside class="best-result" aria-label="Predicted result"><div class="best-goal"><label>Goal<select id="best-goal">${Object.entries(AstroBest.GOALS).map(([k,g])=>`<option value="${k}" ${k===bestGoal?'selected':''}>${g.label}</option>`).join('')}</select></label><button id="best-reset">Keep all lights</button></div><div id="best-score" aria-live="polite"></div><section class="best-export"><h3>Stack it yourself in PixInsight</h3><label class="check-label"><input type="checkbox" id="best-export-cal" ${bestStore.all().bare?'':'checked'}> Include calibration frames</label><button id="best-export">Export selection for WBPP</button><div id="best-export-note" role="status"></div></section><div id="best-curves"></div><label class="check-label"><input type="checkbox" id="best-mark" ${bestStack.mark?'checked':''}> Circle the lights AstroVault would reject</label>
 <details class="best-explain"><summary>How is this predicted?</summary><p class="hint">The quality score combines signal to noise and star shape: (star signal ÷ noise)² ÷ star area. All lights together are 100 %. Star area, which is FWHM² including elongation, counts fully for fine detail, as its square root for balanced and not at all for faint signal.</p><p class="hint">Signal to noise is squared because it then grows evenly with time: twice the exposure doubles the score. The minutes tell how long you would need with only your best lights for the same result.</p><p class="hint">With good weighting even poor lights add a little, so for faint signal keeping everything usually wins. Satellite trails, gradients and calibration are not part of the prediction; test stacks are checked for trails. Selections within ${AstroBest.DRAW*100} % are practically equal.</p></details></aside></div>
 <details class="best-table"><summary>All values and single choices</summary>${table(['Use','Image','Time (UTC)','Transparency','Noise','Background','Gradient','FWHM px','Eccentricity','Stars','Trails'],rows.slice().sort((a,b)=>String(a.observed).localeCompare(String(b.observed))).map(r=>tr([view.usable.has(r.id)?`<input type="checkbox" data-best-use="${r.id}" aria-label="Use ${esc(r.path.split(/[\\/]/).pop())}">`:tag('Unusable'),`${bestLink(r.id)}${esc(r.path.split(/[\\/]/).pop())}</button>`,esc(String(r.observed||'').slice(11,19)),cell(r.transparency,2),cell(r.noise,1),cell(r.background,0),cell(r.gradient,0),cell(r.fwhm,2),cell(r.eccentricity,2),cell(r.stars,0),cell(r.trail,1)])))}</details>`;}
function bestLine(points,options){// points: [{x,y}], options: {xlabel,tick,marks,band,trail,label}
 // Differences between good selections are small, so the axis starts at half of the best result, or lower if a mark is there.
 const w=400,h=220,left=42,right=12,top=16,bottom=40,best=Math.max(...points.map(p=>p.y),...options.marks.map(m=>m.y),.01),high=best*1.04,low=Math.max(0,Math.min(best*.5,...options.marks.map(m=>m.y*.9)));
 const first=points.findIndex(p=>p.y>=low),last=points.findLastIndex(p=>p.y>=low);points=points.slice(Math.max(0,first-1),last+2);
 const xs=[...points.map(p=>p.x),...options.marks.map(m=>m.x)],from=Math.min(...xs),to=Math.max(...xs),px=v=>left+(to===from?.5:(v-from)/(to-from))*(w-left-right),py=v=>h-bottom-(Math.max(low,v)-low)/(high-low)*(h-top-bottom);
 let out='';for(let i=0;i<=4;i++){const v=low+(high-low)*i/4;out+=`<line x1="${left}" x2="${w-right}" y1="${py(v)}" y2="${py(v)}" class="chart-gridline"/><text x="${left-8}" y="${py(v)+4}" text-anchor="end">${(v*100).toFixed(high-low<.08?1:0)}</text>`;}
 if(options.band)out+=`<rect x="${left}" width="${w-left-right}" y="${py(options.band[1])}" height="${py(options.band[0])-py(options.band[1])}" class="best-band"><title>Practically equal to the best</title></rect>`;
 out+=[from,(from+to)/2,to].map((v,i)=>`<text x="${px(v)}" y="${h-bottom+20}" text-anchor="${['start','middle','end'][i]}">${options.tick(v)}</text>`).join('')+`<text x="${w-right}" y="${h-4}" text-anchor="end">${esc(options.xlabel)}</text><text x="${left}" y="${top-3}">%</text>`;
 out+=`<polyline class="best-line" points="${points.map(p=>px(p.x).toFixed(1)+','+py(p.y).toFixed(1)).join(' ')}"/>`;
 out+=(options.trail||[]).filter(p=>p.x>=from&&p.x<=to&&p.y>=low).map((p,i,all)=>`<circle cx="${px(p.x)}" cy="${py(p.y)}" r="2.5" class="best-trail" opacity="${(.15+.5*(i+1)/all.length).toFixed(2)}"/>`).join('');
 out+=options.marks.map(m=>`<circle cx="${px(m.x)}" cy="${py(m.y)}" r="${m.you?6:5}" class="${m.you?'best-you':m.measured?'best-measured':'best-rival'}"><title>${esc(m.label)}</title></circle>`).join('');
 return `<svg class="stat-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(options.label)}"><title>${esc(options.label)}</title>${out}</svg>`;}
// Called for every movement of a line: only the dots, the score and the curves change.
function refreshPlay(sweepAgain=true){
 const view=bestStack.view,box=$('.best-play');if(!view||!box)return;const game=bestGame(),kept=bestSelection(view),you=bestResult(view,kept),suggested=new Set(view.best.choice?.ids||[]);
 box.querySelectorAll('circle[data-frame-id]').forEach(dot=>{const id=Number(dot.dataset.frameId);dot.setAttribute('fill',kept.has(id)?dot.dataset.baseFill:'#ff5555');dot.classList.toggle('best-marked',bestStack.mark&&!suggested.has(id));});
 document.querySelectorAll('[data-best-use]').forEach(i=>{i.checked=kept.has(Number(i.dataset.bestUse));});
 const all=view.everything,share=v=>all.effective?v/all.effective:0,top=Math.max(you.effective,all.effective,...view.rivals.map(r=>r.effective),1),best=view.best.best?.effective||0,gap=best?you.effective/best-1:0,seconds=view.rows.reduce((n,r)=>n+(r.exposure||0),0);
 const bar=(label,note,r,kind,use)=>`<div class="best-bar ${kind}"><span title="${esc(note)}">${esc(label)}</span><div><i style="width:${(r.effective/top*100).toFixed(1)}%"></i></div><b title="Worth ${bestMinutes(r.effective)} of your best lights">${bestPercent(share(r.effective))}<small>${r.count} lights</small></b>${use===undefined?'<span></span>':`<button data-best-take="${use}" title="Start from this selection" aria-label="Start from ${esc(label)}">Use</button>`}</div>`;
 const unusable=view.model.unusable.length,choices=Object.keys(game.choices).length;
 $('#best-score').innerHTML=`<p class="eyebrow">PREDICTED QUALITY SCORE</p><div class="value">${bestPercent(share(you.effective))}</div><p class="hint">All lights = 100 %. Worth ${bestMinutes(you.effective)} of your best lights.</p><p><strong>${you.count} of ${view.rows.length} lights</strong> · ${bestMinutes(you.seconds)} of ${bestMinutes(seconds)} captured</p><p class="best-verdict ${!you.count?'':gap>=-AstroBest.DRAW?'good':''}">${!you.count?'No light is left.':gap>=-AstroBest.DRAW?'Practically equal to the predicted best.':`${Math.round(-gap*100)} % below the predicted best.`}</p>
 ${you.count?`<dl class="best-facts"><div><dt>SNR vs. all lights</dt><dd>${bestPercent(bestSnr(view,kept))}</dd></div><div><dt>Star width</dt><dd>${num(you.fwhm,2)} px</dd></div><div><dt>Eccentricity</dt><dd>${num(you.eccentricity,2)}</dd></div></dl>`:''}${you.eccentricity>.6?`<p class="hint">${tag('!','amber')} The stars may look elongated.</p>`:''}
 <div class="best-bars">${bar('You','Your current selection',you,'you')}${view.rivals.map((r,i)=>bar(r.label==='Your stack'?'Your stack'+(view.rivals.filter(o=>o.label==='Your stack').length>1?' '+(view.rivals.slice(0,i+1).filter(o=>o.label==='Your stack').length):''):r.label,r.note,r,'',i)).join('')}${bar('All lights','Every usable light',all,'','all')}</div>
 ${choices?`<p class="hint">${choices} single ${choices===1?'choice':'choices'} by you. <button class="link" id="best-clear-choices">Clear</button></p>`:''}${unusable?`<p class="hint">${unusable} ${unusable===1?'light is':'lights are'} left out, because ${unusable===1?'its':'their'} stars could not be measured or matched.</p>`:''}${view.rivals[0]?.same?`<p class="hint">${view.rivals[0].same==='Your stack'?'Your earlier stack':'Your set “'+esc(view.rivals[0].same)+'”'} used exactly the lights AstroVault suggests.</p>`:''}${view.copies?`<p class="hint">${view.copies} ${view.copies===1?'file is a copy':'files are copies'} of an exposure already in this session and ${view.copies===1?'does':'do'} not count.</p>`:''}`;
 const stacks=bestMeasured(view),path=view.best.path,band=best?[share(best)*(1-AstroBest.DRAW),share(best)]:null,point={x:you.count,y:share(you.effective)},metric=bestStack.metric,edge=bestEdge(view.rows,metric);
 let second='';if(edge!==null){if(sweepAgain||!view.sweep||view.sweep.metric!==metric)view.sweep={metric,points:AstroBest.sweep(view.model,view.rows,game.limits,game.choices,metric,bestGoal)};
  const points=view.sweep.points.map(p=>({x:p.value,y:share(p.effective)})),here=game.limits[metric]??edge;
  // The result jumps at every light, and beyond the last value nothing more changes.
  const steps=[];(bestMore(metric)?points.slice().reverse():points).forEach((p,i,all)=>{if(i)steps.push({x:p.x,y:all[i-1].y});steps.push(p);});if(steps.length)steps.push({x:edge,y:steps[steps.length-1].y});
  second=`<h3>Effect of the ${esc(AstroCharts.label(metric))} limit</h3>`+bestLine(steps,{xlabel:`Limit (${AstroCharts.metricUnitLabel(view.rows,metric)})`,tick:v=>esc(Number(v.toPrecision(3))),marks:[{x:here,y:share(you.effective),you:true,label:'You'}],band,label:'Predicted quality score for every position of this limit'});}
 $('#best-curves').innerHTML=path.length?`<h3>Best possible result by number of lights</h3>${bestLine(path.map(p=>({x:p.count,y:share(p.effective)})),{xlabel:'Lights kept',tick:v=>Math.round(v),marks:[...view.rivals.map(r=>({x:r.count,y:share(r.effective),label:r.label+' · '+r.count+' lights · '+bestPercent(share(r.effective))})),...stacks.map(s=>({x:s.ids.length,y:s.score*share(s.base),measured:true,label:s.name+' · '+s.ids.length+' lights · measured '+bestPercent(s.score)})),...(you.count?[{...point,you:true,label:'You'}]:[])],trail:game.trail.filter(p=>p.goal===bestGoal),band,label:'Best predicted quality score for every number of lights'})}<p class="hint"><span class="best-key you"></span> You <span class="best-key"></span> Others${stacks.length?' <span class="best-key measured"></span> Measured stacks':''} · shaded: practically equal to the best</p>${second}`:'';
 $('#best-score').querySelectorAll('[data-best-take]').forEach(b=>b.onclick=()=>takeSelection(b.dataset.bestTake==='all'?null:view.rivals[Number(b.dataset.bestTake)].ids));
 if($('#best-clear-choices'))$('#best-clear-choices').onclick=()=>{game.choices={};playMoved();};
 drawStackingActions();return you;}
function playMoved(){const you=refreshPlay(),game=bestGame();if(you?.count){game.trail.push({x:you.count,y:you.effective/bestStack.view.everything.effective,goal:bestGoal});if(game.trail.length>30)game.trail.shift();}saveGame();}
function takeSelection(ids){const game=bestGame(),view=bestStack.view;game.limits={};game.choices={};if(ids)for(const r of view.rows)if(view.usable.has(r.id)&&!ids.includes(r.id))game.choices[r.id]=false;saveGame();drawBestStack();}
function toggleLight(id){const game=bestGame(),view=bestStack.view;if(!view.usable.has(id))return;const keep=!bestSelection(view).has(id);delete game.choices[id];if(bestSelection(view).has(id)!==keep)game.choices[id]=keep;playMoved();}
function bindLimit(line){
 const metric=line.dataset.thresholdMetric,svg=line.ownerSVGElement,game=bestGame(),view=bestStack.view,d=line.dataset,low=Number(d.min),high=Number(d.max),top=Number(d.top),bottom=Number(d.bottom),edge=bestEdge(view.rows,metric);let dragging=false;
 const set=value=>{value=Math.min(high,Math.max(low,value));const s=AstroCharts.summary(view.rows,metric),off=bestMore(metric)?value<=s.min:value>=s.max;if(off){delete game.limits[metric];value=edge;}else game.limits[metric]=value;
  const y=bottom-(value-low)/(high-low)*(bottom-top);line.querySelectorAll('line').forEach(l=>{l.setAttribute('y1',y);l.setAttribute('y2',y);});const text=line.querySelector('text');text.setAttribute('y',y-5);text.textContent=off?'keep all':`keep ${bestMore(metric)?'≥':'≤'} ${Number(value.toPrecision(3))}`;line.setAttribute('aria-valuenow',value);line.setAttribute('aria-valuetext',text.textContent);line.classList.toggle('best-off',off);};
 const title=line.querySelector('title');title.textContent='Drag to reject lights. Arrow keys move the line, double-click removes the limit.';
 line.setAttribute('aria-label',AstroCharts.label(metric)+' limit');set(game.limits[metric]??edge);
 const other=()=>{const changed=bestStack.metric!==metric;bestStack.metric=metric;return changed;};
 line.onpointerdown=e=>{if(e.button)return;e.preventDefault();line.focus();dragging=true;line.setPointerCapture(e.pointerId);other();refreshPlay();};
 line.onpointermove=e=>{if(!dragging)return;const matrix=svg.getScreenCTM();if(!matrix)return;const p=new DOMPoint(e.clientX,e.clientY).matrixTransform(matrix.inverse());set(low+(bottom-p.y)/(bottom-top)*(high-low));refreshPlay(false);};
 line.onpointerup=line.onpointercancel=e=>{if(!dragging)return;dragging=false;playMoved();};
 line.ondblclick=()=>{set(edge);playMoved();};
 line.onkeydown=e=>{const step={ArrowUp:1,ArrowRight:1,ArrowDown:-1,ArrowLeft:-1}[e.key];if(!step)return;e.preventDefault();other();set((game.limits[metric]??edge)+step*(high-low)/(e.shiftKey?20:100));playMoved();};}
function bindPlay(session){const view=bestStack.view,box=$('.best-play');if(!box||!view)return;
 box.querySelectorAll('.quality-threshold[data-threshold-filter="edge"]').forEach(l=>l.remove());box.querySelectorAll('.quality-threshold').forEach(bindLimit);
 $('#best-goal').onchange=e=>{bestGoal=e.target.value;bestStore.save({goal:bestGoal});drawBestStack();};
 $('#best-plot').onchange=e=>{bestPlot=e.target.value;bestStore.save({plot:bestPlot});drawBestStack();};
 $('#best-export').onclick=exportSelection;$('#best-export-cal').onchange=e=>bestStore.save({bare:!e.target.checked});
 $('#best-reset').onclick=()=>takeSelection(null);$('#best-mark').onchange=e=>{bestStack.mark=e.target.checked;refreshPlay(false);};
 document.querySelectorAll('[data-best-use]').forEach(i=>i.onchange=()=>toggleLight(Number(i.dataset.bestUse)));refreshPlay();}
function bestStackList(session){
 const stacks=bestStacks(session),frames=stacks.map(s=>s.frame),cell=(v,n)=>typeof v==='number'?num(v,n):'—';
 return `<section class="panel"><div class="panel-head"><h2>Finished stacks</h2><div class="row"><label class="check-label"><input type="checkbox" id="best-others" ${bestStack.others?'checked':''}> Show all stacks of ${esc(session.target)}</label>${bestMeasureButtons('stacks',frames)}</div></div>
 <p class="hint">Stacked but unprocessed images (master lights). Stretched or processed images are not listed, because processing changes noise and brightness. Values are only comparable between stacks of the same size and scaling: drizzle, for example, changes star width and noise.</p>${bestFailures(frames)}
 ${stacks.length?table(['Stack','Filter','Image size','Noise','Background','Gradient','FWHM px','Eccentricity','Stars','Star flux'],stacks.map(({frame:f,own})=>{const v=bestStack.values.get(f.id)||{};return tr([`${bestLink(f.id)}${esc(f.path.split(/[\\/]/).pop())}</button>${f.image_index?` <span class="muted">image ${f.image_index+1}</span>`:''}${own?'':' '+tag('Other session')}<p class="path">${esc(f.path.replace(/[\\/][^\\/]*$/,''))}</p>`,esc(f.filter),v.width?`${v.width} × ${v.height}`:f.width?`${f.width} × ${f.height}`:'—',cell(v.noise,2),cell(v.background,1),cell(v.gradient,1),cell(v.fwhm,2),cell(v.eccentricity,2),cell(v.stars,0),cell(v.flux,0)]);})):'<p class="hint">No stack is associated with this session. If you stacked it before, show all stacks of the target.</p>'}</section>`;}
function bindBestContent(session){const box=$('#best-content');
 box.querySelectorAll('[data-best-group]').forEach(b=>b.onclick=()=>{bestStack.group=b.dataset.bestGroup;drawBestStack();});bindPlay(session);
 const open=(id,list)=>{galleryMatches=list;showViewer(id);},shown=()=>bestGroups(session).find(g=>g.key===bestStack.group)?.frames||[];
 box.querySelectorAll('circle[data-frame-id]').forEach(dot=>dot.onclick=e=>e?.shiftKey?toggleLight(Number(dot.dataset.frameId)):open(Number(dot.dataset.frameId),shown()));
 box.querySelectorAll('[data-best-frame]').forEach(b=>b.onclick=()=>{const id=Number(b.dataset.bestFrame),lights=shown();open(id,lights.some(f=>f.id===id)?lights:bestStacks(session).map(s=>s.frame));});
 $('#best-others').onchange=e=>{bestStack.others=e.target.checked;drawBestStack();};
 box.querySelectorAll('[data-best-measure]').forEach(b=>b.onclick=()=>guard(async()=>{const again='bestAgain' in b.dataset,ids=(b.dataset.bestMeasure==='lights'?bestFrames(session):bestStacks(session).map(s=>s.frame)).map(f=>f.id);b.disabled=true;try{bestStack.job=(await api('measure',{ids,again})).result;notice('');}finally{b.disabled=false;}drawMeasuring();if(bestStack.job.running)watchMeasuring();else drawBestStack(true);}));}
function drawMeasuring(){const box=$('#best-job'),job=bestStack.job;if(!box)return;const running=!!job?.running;document.querySelectorAll('[data-best-measure]').forEach(b=>b.disabled=running);
 if(!job||!job.total){box.innerHTML='';return;}
 if(running){const seconds=Date.now()/1000-job.started,left=job.done>4?Math.round(seconds/job.done*(job.total-job.done)):null;box.innerHTML=`<div class="best-progress"><progress max="${job.total}" value="${job.done}" aria-label="Measuring images"></progress><span>Measuring images: ${job.done} of ${job.total}${left===null?'':left<60?' · less than a minute left':` · about ${Math.round(left/60)} min left`}</span><button id="best-cancel">Stop</button></div>`;$('#best-cancel').onclick=()=>guard(async()=>{$('#best-cancel').disabled=true;await api('measure-cancel',{cancel:true});});return;}
 const failed=job.failed?`${job.failed} of ${job.total} images could not be measured. ${job.errors[0]?.error||''}`:'';
 box.innerHTML=job.error?`<p role="alert">Measuring stopped: ${esc(job.error)}</p>`:job.cancelled?`<p class="hint">Stopped after ${job.done} of ${job.total} images. The values measured so far are saved.</p>`:failed?`<p role="alert">${esc(failed)}</p>`:'';}
// Follows the background job while this page is open; the job itself continues when you leave it.
async function watchMeasuring(){clearTimeout(bestStack.timer);if(page!=='best-stack')return;const before=!!bestStack.job?.running;let job;try{job=await api('measure');}catch{bestStack.timer=setTimeout(watchMeasuring,3000);return;}if(page!=='best-stack')return;bestStack.job=job;drawMeasuring();if(job.running)bestStack.timer=setTimeout(watchMeasuring,1000);else if(before){bestStack.loaded.clear();await drawBestStack(true);refreshCatalog().catch(()=>{});}}
// The viewer marks measured trails with a line on each side, so that the trail itself stays visible.
function drawTrails(id){const image=$('#large-preview'),v=bestStack.values.get(id),box=$('#viewer-trails');if(!image||!box)return;const on=$('#viewer-show-trails')?.checked&&v?.trails?.length&&image.clientWidth;box.toggleAttribute('hidden',!on);if(!on)return;
 const {width:w,height:h}=v,gap=Math.hypot(w,h)*.008;box.setAttribute('viewBox',`0 0 ${w} ${h}`);Object.assign(box.style,{left:image.offsetLeft+'px',top:image.offsetTop+'px',width:image.clientWidth+'px',height:image.clientHeight+'px'});
 box.innerHTML=v.trails.map(t=>{const [a,b,c,d]=t.line,l=Math.hypot(c-a,d-b)||1,x=-(d-b)/l,y=(c-a)/l;return [1,-1].map(s=>{const o=s*(gap+t.width/2);return `<line x1="${a+x*o}" y1="${b+y*o}" x2="${c+x*o}" y2="${d+y*o}" vector-effect="non-scaling-stroke"/>`;}).join('');}).join('');}
function trailControl(id){return bestStack.values.get(id)?.trails?.length||db.frames.find(f=>f.id===id)?.trail>0?'<label class="check-label"><input type="checkbox" id="viewer-show-trails" checked> Mark trails</label>':'';}
function bindTrails(id){const box=$('#viewer-show-trails');if(!box)return;box.onchange=()=>drawTrails(id);
 // Outside of Best stack the positions are not loaded yet.
 if(!bestStack.values.get(id)?.trails)api('measurements',{ids:[id]}).then(({result})=>{if(result.frames[id])bestStack.values.set(id,result.frames[id]);if(viewerId===id)drawTrails(id);}).catch(()=>{});
 const watch=new ResizeObserver(()=>{if(viewerId!==id||!box.isConnected)return watch.disconnect();drawTrails(id);});watch.observe($('#large-preview'));}
// Image details: the measured values, if there are any.
async function measuredDetails(f){if(f.kind!=='LIGHT'||!['RAW','MASTER'].includes(f.stage))return '';let v;try{v=(await api('measurements',{ids:[f.id]})).result.frames[f.id];}catch{return '';}if(!v||v.error)return '';
 return '<h3>Measured by AstroVault</h3>'+table(['Metric','Value','Unit'],['background','gradient','noise','fwhm','eccentricity','stars','flux'].filter(k=>typeof v[k]==='number').map(k=>tr([esc(AstroCharts.label(k)),esc(Number(v[k].toPrecision(4))),esc(k==='fwhm'?'px':AstroCharts.metricUnitLabel([],k))])));}
