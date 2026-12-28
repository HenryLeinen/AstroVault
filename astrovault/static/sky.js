'use strict';
// Sky: all stacked images at their place among the stars. Drag to move, use the wheel or two fingers to zoom.
const sky={view:null,images:null,map:null,info:null,target:'',filter:'',pictures:new Map(),loading:0,wanted:[],top:null,timer:null,open:new Set(),frame:0,picked:null,drawn:[]};
const SKY_LEAST=60,SKY_MOST=6e6,SKY_KEEP=300,SKY_SMALL=14;
function skyPage(){return `<section class="panel sky-panel"><div class="toolbar sky-toolbar"><label>Go to<select id="sky-target"><option value="">Whole sky</option></select></label><label>Filter<select id="sky-filter"><option value="">All filters</option></select></label><div class="row"><button type="button" id="sky-out" aria-label="Zoom out">−</button><button type="button" id="sky-in" aria-label="Zoom in">+</button></div><label class="check-label"><input type="checkbox" id="sky-frames" checked> Frames</label><label class="check-label"><input type="checkbox" id="sky-lines" checked> Constellations</label></div><div class="sky-box"><canvas id="sky" tabindex="0" role="img" aria-label="Your stacked images on the sky. Arrow keys move, plus and minus zoom."></canvas><p id="sky-place" class="sky-place"></p><p id="sky-loading" class="sky-place sky-loading"></p></div><p class="hint" id="sky-note" role="status">Loading…</p><p class="hint" id="sky-prepare"></p><div id="sky-here"></div></section>`;}
// 1 for color images, 0 for single filters, −1 for the helper files of WBPP, which lie below all others of their size.
const skyColor=f=>/^LN_Reference/i.test(f.path.split('/').pop())?-1:+skyInColor(f);
const skyInColor=f=>/rgb|nofilter|no filter|l-extreme|oiii.*l-ex/i.test(f.path.split('/').pop())&&!/_mono/i.test(f.path);
async function loadSky(){const [data,map]=await Promise.all([api('sky'),sky.map||api('sky-map')]),frames=new Map(db.frames.map(f=>[f.id,f]));
 if(!sky.map)sky.map={stars:map.stars.map(s=>[AstroSky.vector(s),s[2],s[3]]),lines:map.lines.map(l=>l.map(AstroSky.vector)),names:map.names.map(([n,...p])=>[n,AstroSky.vector(p)])};
 sky.info=data;sky.images=AstroSky.order(data.images.filter(i=>frames.has(i.id)).map(i=>{const f=frames.get(i.id),v=i.corners.map(AstroSky.vector),sum=[0,1,2].map(k=>v.reduce((s,c)=>s+c[k],0)),l=Math.hypot(...sum);
  return {...i,frame:f,target:frameTitle(f),filter:f.filter||'No filter',color:skyColor(f),seconds:f.stack?.integration_seconds||0,vectors:v,middle:sum.map(k=>k/l)};}));}
function bindSky(){const canvas=$('#sky'),box=canvas.parentElement;
 const fit=()=>{const r=devicePixelRatio||1,w=box.clientWidth,h=Math.max(360,innerHeight-box.getBoundingClientRect().top-scrollY-110);if(!w)return;canvas.style.height=h+'px';canvas.width=Math.round(w*r);canvas.height=Math.round(h*r);const v=sky.view;sky.view=v?AstroSky.view(v.ra,v.dec,v.scale,w,h):AstroSky.view(150,45,Math.min(w,h)/2.6,w,h);drawSky();};
 const watch=new ResizeObserver(()=>canvas.isConnected?fit():watch.disconnect());watch.observe(box);
 const zoom=(factor,x=sky.view.width/2,y=sky.view.height/2)=>{const v=sky.view,at=AstroSky.unproject(v,x,y),scale=Math.max(SKY_LEAST,Math.min(SKY_MOST,v.scale*factor));sky.view=AstroSky.hold(AstroSky.view(v.ra,v.dec,scale,v.width,v.height),at,x,y);drawSky();};
 const where=e=>{const r=canvas.getBoundingClientRect();return [e.clientX-r.left,e.clientY-r.top];},fingers=new Map();let start=null,moved=false;
 canvas.onwheel=e=>{e.preventDefault();zoom(Math.exp(-Math.max(-300,Math.min(300,e.deltaY*(e.deltaMode?30:1)))*.0022),...where(e));};
 canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);fingers.set(e.pointerId,where(e));moved=fingers.size>1;const p=where(e);start={sky:AstroSky.unproject(sky.view,...p),at:p};};
 canvas.onpointermove=e=>{const p=where(e),at=AstroSky.unproject(sky.view,...p);$('#sky-place').textContent=movingSky(...at);if(!fingers.has(e.pointerId))return;
  if(fingers.size===2){const [a,b]=[...fingers.values()],before=Math.hypot(a[0]-b[0],a[1]-b[1]);fingers.set(e.pointerId,p);const [c,d]=[...fingers.values()];zoom(Math.hypot(c[0]-d[0],c[1]-d[1])/Math.max(before,1),(c[0]+d[0])/2,(c[1]+d[1])/2);return;}
  fingers.set(e.pointerId,p);if(!moved&&Math.hypot(p[0]-start.at[0],p[1]-start.at[1])<5)return;moved=true;canvas.classList.add('dragging');sky.view=AstroSky.hold(sky.view,start.sky,...p);drawSky();};
 canvas.onpointerup=canvas.onpointercancel=e=>{fingers.delete(e.pointerId);canvas.classList.remove('dragging');if(fingers.size){const p=[...fingers.values()][0];start={sky:AstroSky.unproject(sky.view,...p),at:p};return;}if(!moved&&e.type==='pointerup')pickSky(...where(e));};
 canvas.onkeydown=e=>{const v=sky.view,step={ArrowLeft:[60,0],ArrowRight:[-60,0],ArrowUp:[0,60],ArrowDown:[0,-60]}[e.key];if(step){e.preventDefault();sky.view=AstroSky.hold(v,AstroSky.unproject(v,v.width/2,v.height/2),v.width/2+step[0],v.height/2+step[1]);drawSky();}else if(e.key==='+'||e.key==='=')zoom(1.5);else if(e.key==='-')zoom(1/1.5);};
 $('#sky-in').onclick=()=>zoom(1.8);$('#sky-out').onclick=()=>zoom(1/1.8);$('#sky-frames').onchange=$('#sky-lines').onchange=drawSky;
 $('#sky-filter').onchange=e=>{sky.filter=e.target.value;sky.top=null;$('#sky-here').innerHTML='';drawSky();};
 $('#sky-target').onchange=e=>{sky.target=e.target.value;const v=sky.view;if(!sky.target){sky.view=AstroSky.view(v.ra,v.dec,Math.min(v.width,v.height)/2.6,v.width,v.height);return drawSky();}
  const own=sky.images.filter(i=>i.target===sky.target),i=own.at(-1);if(!i)return;const size=Math.max(...own.map(o=>o.scale*Math.hypot(o.width,o.height)))/3600*AstroSky.RAD;sky.view=AstroSky.view(...AstroSky.position(i.middle),Math.min(v.width,v.height)/size/1.1,v.width,v.height);drawSky();};
 fit();loadSky().then(()=>{if(page!=='sky'||!$('#sky'))return;const names=k=>[...new Set(sky.images.map(i=>i[k]))].sort((a,b)=>a.localeCompare(b,undefined,{numeric:true})),fill=(id,list,chosen)=>$(id).insertAdjacentHTML('beforeend',list.map(n=>`<option ${n===chosen?'selected':''}>${esc(n)}</option>`).join(''));
  fill('#sky-target',names('target'),sky.target);fill('#sky-filter',names('filter'),sky.filter);const {waiting,unsolved}=sky.info;
  $('#sky-note').innerHTML=`${sky.images.length.toLocaleString()} stacked images. Drag to move, scroll to zoom, click an image to see what lies there.${unsolved?` ${unsolved.toLocaleString()} have no usable sky position.`:''}${waiting?` ${waiting.toLocaleString()} still need one: <button type="button" class="link" data-goto="objects">search them in Objects in images</button>.`:''}`;drawSky();return prepareSky();}).catch(e=>{if($('#sky-note'))$('#sky-note').textContent=e.message;});}
// The best image of every target is prepared at once, the others on request.
async function prepareSky(){const seen=new Set(),best=sky.images.slice().reverse().filter(i=>!seen.has(i.target)&&seen.add(i.target)&&!i.ready).map(i=>i.id);if(best.length&&!(await api('sky-status')).running)await api('sky-prepare',{ids:best});await watchSky();}
async function watchSky(){clearTimeout(sky.timer);const s=await api('sky-status'),box=$('#sky-prepare');if(page!=='sky'||!box)return;
 if(s.running){box.innerHTML=`Preparing previews in the background: ${s.done.toLocaleString()} of ${s.total.toLocaleString()} <button type="button" class="link" id="sky-stop">Stop</button>`;$('#sky-stop').onclick=()=>guard(async()=>{await api('sky-cancel',{cancel:true});await watchSky();});
  const again=()=>watchSky().catch(()=>{sky.timer=setTimeout(again,5000);});sky.timer=setTimeout(again,2000);return;}
 const fresh=new Map((await api('sky')).images.map(i=>[i.id,i.ready]));for(const i of sky.images)i.ready=fresh.get(i.id);const open=sky.images.filter(i=>!i.ready).reverse();if(!$('#sky-prepare'))return;
 box.innerHTML=open.length?`${open.length.toLocaleString()} images have no preview yet and take a moment when you first look at them. <button type="button" class="link" id="sky-all">Prepare all in the background</button> (reads ${num(open.reduce((n,i)=>n+i.bytes,0)/1e9,0)} GB)`:'';
 if(open.length)$('#sky-all').onclick=()=>guard(async()=>{await api('sky-prepare',{ids:open.map(i=>i.id)});await watchSky();});}
const skyShown=()=>(sky.images||[]).filter(i=>!sky.filter||i.filter===sky.filter);
function drawSky(){if(!sky.frame)sky.frame=requestAnimationFrame(()=>{sky.frame=0;paintSky();});}
function skyPicture(image,size){const key=image.id+'-'+size,known=sky.pictures.get(key);if(known){sky.pictures.delete(key);sky.pictures.set(key,known);return known.ready?known.image:null;}sky.wanted.push([key,image,size]);return null;}
// Pictures are made on the first request, so only a few are asked for at a time, those on top first.
function loadPictures(){while(sky.loading<2&&sky.wanted.length){const [key,image,size]=sky.wanted.pop();if(sky.pictures.has(key))continue;const picture=new Image(),entry={image:picture,ready:false};sky.pictures.set(key,entry);sky.loading++;
  const done=()=>{sky.loading--;if(page==='sky')drawSky();};picture.onload=()=>{
   const c=document.createElement('canvas');c.width=picture.naturalWidth;c.height=picture.naturalHeight;const g=c.getContext('2d',{willReadFrequently:true});g.drawImage(picture,0,0);const pixels=g.getImageData(0,0,c.width,c.height);
   if(AstroSky.clearEmpty(pixels.data)>.02){g.putImageData(pixels,0,0);entry.image=c;sky.open.add(image.id);}entry.ready=true;done();};picture.onerror=()=>{entry.failed=true;done();};picture.src=previewURL(image.frame,size,'sky');}
 for(const [key,entry] of sky.pictures){if(sky.pictures.size<=SKY_KEEP)break;if(entry.ready)sky.pictures.delete(key);}}
function skyGrid(g,v,line){const degrees=v.width/v.scale/AstroSky.RAD,step=[45,30,15,10,5,2,1,.5,.25,.1].find(s=>degrees/s>4)||.05,[ra,dec]=[v.ra,v.dec],reach=Math.min(180,degrees);
 const trace=points=>{g.beginPath();let on=false;for(const p of points){const q=AstroSky.project(v,AstroSky.vector(p));if(q&&Math.abs(q[0])<1e5&&Math.abs(q[1])<1e5){on?g.lineTo(...q):g.moveTo(...q);on=true;}else on=false;}g.stroke();};
 g.strokeStyle=line;g.lineWidth=1;const low=Math.max(-90,dec-reach),high=Math.min(90,dec+reach),wide=high>80||low<-80?180:Math.min(180,reach/Math.cos(Math.max(Math.abs(low),Math.abs(high))*AstroSky.RAD)),raStep=wide>=180?Math.max(step,15):[15,5,2.5,1,.5,.25,.1].find(s=>wide/s>3)||.05;
 for(let d=Math.ceil(low/step)*step;d<=high;d+=step)trace(Array.from({length:97},(_,i)=>[ra-wide+i*wide/48,d]));
 for(let a=Math.ceil((ra-wide)/raStep)*raStep;a<=ra+wide;a+=raStep)trace(Array.from({length:61},(_,i)=>[a,low+i*(high-low)/60]));}
function paintSky(){const canvas=$('#sky'),v=sky.view;if(!canvas||!v)return;const g=canvas.getContext('2d'),r=devicePixelRatio||1,style=getComputedStyle(document.documentElement);g.setTransform(r,0,0,r,0,0);
 g.fillStyle='#05080f';g.fillRect(0,0,v.width,v.height);skyGrid(g,v,'rgba(120,150,200,.13)');sky.wanted=[];
 const field=v.width/v.scale/AstroSky.RAD,near=([x,y],m=0)=>x>-m&&y>-m&&x<v.width+m&&y<v.height+m;
 if(sky.map){if($('#sky-lines').checked){g.strokeStyle='rgba(120,160,230,.35)';g.beginPath();for(const l of sky.map.lines){let on=false;for(const p of l){const q=AstroSky.project(v,p);if(q){on?g.lineTo(...q):g.moveTo(...q);on=true;}else on=false;}}g.stroke();
   g.fillStyle='rgba(140,170,225,.6)';g.font='12px system-ui';g.textAlign='center';if(field>12)for(const [n,p] of sky.map.names){const q=AstroSky.project(v,p);if(q&&near(q))g.fillText(n,...q);}}
  const faint=field>100?4.6:field>50?5.6:9;for(const [p,magnitude,tint] of sky.map.stars){if(magnitude>faint)break;const q=AstroSky.project(v,p);if(!q||!near(q))continue;const s=Math.max(.6,Math.min(6,(6.8-magnitude)*.62*(field>100?.75:1)));g.fillStyle=tint<.1?'#bcd0ff':tint<.6?'#f4f6ff':tint<1.1?'#ffeccb':'#ffcf9e';g.beginPath();g.arc(q[0],q[1],s/1.4,0,7);g.fill();}}
 const labels=new Map();sky.drawn=[];const frames=$('#sky-frames').checked,visible=[];
 for(const i of skyShown()){const c=AstroSky.project(v,i.middle);if(!c)continue;const size=i.scale*Math.max(i.width,i.height)/3600*AstroSky.RAD*v.scale;if(!near(c,size))continue;const q=i.vectors.map(p=>AstroSky.project(v,p));if(q.some(p=>!p))continue;visible.push([i,q,size]);}
 // The chosen image lies on top. Images without any visible part are neither loaded nor drawn; their frames are.
 const pile=[...visible.filter(x=>x[0].id!==sky.top),...visible.filter(x=>x[0].id===sky.top)],large=pile.filter(x=>x[2]>SKY_SMALL),shown=new Set(AstroSky.uncovered(large.map(x=>x[1]),v.width,v.height,large.map(x=>!sky.open.has(x[0].id))).flatMap((s,n)=>s?[large[n][0].id]:[]));
 for(const [i,q,size] of pile){
  // What is loaded already is shown until the image above it has arrived.
  if(shown.has(i.id)||size>SKY_SMALL&&sky.pictures.get(i.id+'-384')?.ready){const small=skyPicture(i,384),picture=(small||sky.pictures.get(i.id+'-384')?.failed)&&shown.has(i.id)&&size*r>420&&skyPicture(i,1400)||small;
   if(picture){const w=picture.naturalWidth||picture.width,h=picture.naturalHeight||picture.height;g.save();g.transform((q[1][0]-q[0][0])/w,(q[1][1]-q[0][1])/w,(q[3][0]-q[0][0])/h,(q[3][1]-q[0][1])/h,q[0][0],q[0][1]);g.drawImage(picture,0,0);g.restore();}
   else{g.fillStyle=sky.pictures.get(i.id+'-384')?.failed?'rgba(200,80,80,.18)':'rgba(110,145,210,.16)';g.beginPath();q.forEach((p,n)=>n?g.lineTo(...p):g.moveTo(...p));g.closePath();g.fill();}}
  if(frames||size<=SKY_SMALL||shown.has(i.id)&&!sky.pictures.get(i.id+'-384')?.ready){g.strokeStyle=i.id===sky.top?'#ffb02e':'rgba(150,190,255,.55)';g.lineWidth=i.id===sky.top?2:1;g.beginPath();q.forEach((p,n)=>n?g.lineTo(...p):g.moveTo(...p));g.closePath();g.stroke();}
  if(size<9){g.fillStyle='#ffb02e';g.beginPath();g.arc((q[0][0]+q[2][0])/2,(q[0][1]+q[2][1])/2,2.5,0,7);g.fill();}
  sky.drawn.push([i,q]);labels.set(i.target,[(q[0][0]+q[2][0])/2,Math.max(...q.map(p=>p[1]))]);}
 g.font='600 13px system-ui';g.textAlign='center';g.lineWidth=3;g.strokeStyle='rgba(0,0,0,.8)';g.fillStyle='#e8eefc';const used=[];
 for(const [name,[x,y]] of labels){const w=g.measureText(name).width/2+4,at=y+15;if(used.some(u=>Math.abs(u[0]-x)<u[2]+w&&Math.abs(u[1]-at)<15))continue;used.push([x,at,w]);g.strokeText(name,x,at);g.fillText(name,x,at);}
 loadPictures();const left=sky.loading+sky.wanted.length;$('#sky-loading').textContent=left?`Loading ${left} ${left===1?'image':'images'}…`:'';}
/** Lists every image under a point, the top one first. */
function pickSky(x,y){const here=sky.drawn.filter(([,q])=>AstroSky.inside(q,x,y)||Math.hypot((q[0][0]+q[2][0])/2-x,(q[0][1]+q[2][1])/2-y)<7).map(([i])=>i).reverse(),box=$('#sky-here');
 if(sky.top&&here.some(i=>i.id===sky.top))here.sort((a,b)=>(b.id===sky.top)-(a.id===sky.top));else sky.top=null;if(!here.length){box.innerHTML='';drawSky();return;}
 const hours=s=>s?`${num(s/3600,1)} h`:'';
 box.innerHTML=`<h3>${here.length} ${here.length===1?'image':'images'} here</h3><ul class="sky-list">${here.map(i=>`<li><button type="button" class="sky-card" data-sky-top="${i.id}" aria-pressed="${i.id===sky.top}"><img src="${previewURL(i.frame)}" alt="" loading="lazy"><strong>${esc(i.target)}</strong><small>${[i.frame.night,i.filter,hours(i.seconds)].filter(Boolean).map(esc).join(' · ')}</small></button><button type="button" class="link" data-sky-open="${i.id}">Open image</button></li>`).join('')}</ul>`;
 box.querySelectorAll('[data-sky-top]').forEach(b=>b.onclick=()=>{const id=Number(b.dataset.skyTop);sky.top=sky.top===id?null:id;box.querySelectorAll('[data-sky-top]').forEach(o=>o.setAttribute('aria-pressed',String(Number(o.dataset.skyTop)===sky.top)));drawSky();});
 box.querySelectorAll('[data-sky-open]').forEach(b=>b.onclick=()=>{galleryMatches=here.map(i=>i.frame);showViewer(Number(b.dataset.skyOpen));});}
