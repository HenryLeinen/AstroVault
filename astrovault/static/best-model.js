/* Predicts the quality of a stack from the measurements of its lights. Pure functions, tested in tests/test_best_model.cjs.
 *
 * Noise: normalized frames averaged with inverse-variance weights w = (transparency / noise)², so 1/noise² of the stack is Σw.
 * Stars: the stack's star is the weighted sum of the frames' stars. It is fitted with the adaptive moments that
 * astrovault/measure.py uses, which for Gaussians has a closed form. A few trailed frames therefore widen it only a little.
 * All elongations are assumed to point the same way, the worst case.
 */
(function(root){
'use strict';
// Exponent of the star size in the score: none for faint, extended light; the full star area for fine detail.
const GOALS={balanced:{label:'Balanced',size:.5},detail:{label:'Fine detail',size:1},faint:{label:'Faint signal',size:0}};
const DRAW=.03; // predictions are not more exact than this
const ENOUGH=.995; // lights that add less than the rest of this are not worth their risk
const known=v=>typeof v==='number'&&Number.isFinite(v);
const quantile=(values,q)=>{const s=[...values].sort((a,b)=>a-b),p=(s.length-1)*q,i=Math.floor(p);return s[i]+(s[Math.min(i+1,s.length-1)]-s[i])*(p-i);};
const starSize=(a,b)=>(a+b)/2; // mean squared width: elongation counts, whatever its direction
/** rows: lights of one filter and exposure with transparency, noise, fwhm, eccentricity and exposure. */
function prepare(rows){
 const lights=[],unusable=[];
 for(const r of rows){if(![r.transparency,r.noise,r.fwhm,r.eccentricity].every(known)||r.noise<=0||r.transparency<=0||r.fwhm<=0){unusable.push(r.id);continue;}
  const ratio=Math.sqrt(Math.max(1e-4,1-r.eccentricity**2));
  // Transparency above 1 is measurement scatter, mostly of trailed frames.
  lights.push({id:r.id,exposure:known(r.exposure)?r.exposure:0,w:(Math.min(1,r.transparency)/r.noise)**2,a:r.fwhm**2/ratio,b:r.fwhm**2*ratio});}
 const reference=lights.length?{w:quantile(lights.map(l=>l.w),.9),size:quantile(lights.map(l=>starSize(l.a,l.b)),.1)}:null;
 return {lights,unusable,reference};}
function fit(lights,start){
 let a=start?.a||16,b=start?.b||16,n=0;
 for(let step=0;step<80;step++){n=0;let ma=0,mb=0;for(const l of lights){const ca=a*l.a/(a+l.a),cb=b*l.b/(b+l.b),k=l.w*Math.sqrt(ca*cb/(l.a*l.b));n+=k;ma+=k*ca;mb+=k*cb;}
  const na=2*ma/n,nb=2*mb/n,change=Math.abs(na-a)+Math.abs(nb-b);a=na;b=nb;if(change<1e-6*(a+b))break;}
 return {a,b,n};}
function rate(weight,flux,size,reference,goal,exposure){return exposure*weight/reference.w*flux*flux*(reference.size/size)**GOALS[goal].size;}
/** Effective exposure: the time that only the best frames would need for the same result. */
function predict(model,lights,goal,start){
 if(!lights.length)return {count:0,seconds:0,effective:0,noise:null,fwhm:null,eccentricity:null};
 let weight=0,seconds=0;for(const l of lights){weight+=l.w;seconds+=l.exposure;}
 const star=fit(lights,start),size=starSize(star.a,star.b),big=Math.max(star.a,star.b),small=Math.min(star.a,star.b);
 return {count:lights.length,seconds,effective:rate(weight,2*star.n/weight,size,model.reference,goal,seconds/lights.length),noise:1/Math.sqrt(weight),fwhm:(star.a*star.b)**.25,eccentricity:Math.sqrt(1-small/big),star};}
/** The best selection for every number of lights: the least useful light leaves first.
 *  best: the highest prediction; choice: the fewest lights that practically reach it. */
function optimize(model,goal){
 let left=[...model.lights];if(!left.length)return {path:[],best:null,choice:null};
 const path=[];let start;
 for(;;){const now=predict(model,left,goal,start);start=now.star;path.push({count:left.length,effective:now.effective,ids:left.map(l=>l.id)});if(left.length===1)break;
  // Every candidate is judged with one step of the star fit; one step covers half of the change.
  const {a,b}=start;let weight=0,n=0,ma=0,mb=0;const parts=left.map(l=>{const ca=a*l.a/(a+l.a),cb=b*l.b/(b+l.b),k=l.w*Math.sqrt(ca*cb/(l.a*l.b));weight+=l.w;n+=k;ma+=k*ca;mb+=k*cb;return [k,k*ca,k*cb];});
  let drop=0,top=-Infinity;const exposure=now.seconds/left.length;
  left.forEach((l,i)=>{const [k,ka,kb]=parts[i],m=n-k,na=Math.max(a/4,2*(2*(ma-ka)/m)-a),nb=Math.max(b/4,2*(2*(mb-kb)/m)-b),value=rate(weight-l.w,2*m/(weight-l.w),starSize(na,nb),model.reference,goal,exposure);if(value>top){top=value;drop=i;}});
  left=left.filter((_,i)=>i!==drop);}
 // Try to improve the best one by single changes.
 let best=path.reduce((x,y)=>y.effective>x.effective?y:x),chosen=new Set(best.ids);
 for(let round=0;round<3;round++){let improved=false;for(const l of model.lights){const next=new Set(chosen);if(!next.delete(l.id))next.add(l.id);if(!next.size)continue;const value=predict(model,model.lights.filter(x=>next.has(x.id)),goal,start).effective;if(value>best.effective*(1+1e-9)){best={count:next.size,effective:value,ids:[...next]};chosen=next;improved=true;}}if(!improved)break;}
 const same=path.findIndex(p=>p.count===best.count);if(same>=0&&path[same].effective<best.effective)path[same]=best;
 path.reverse();return {path,best,choice:path.find(p=>p.effective>=best.effective*ENOUGH)||best};}
/** The measured score of a stack relative to the stack of all lights, with the same formula as the prediction. */
const measured=(quality,goal)=>quality?quality.snr**2/quality.size**GOALS[goal].size:null;
/** Measured stacks from best to worst. Those within DRAW of the best one share its place, and so on. */
function rank(stacks,goal){const list=stacks.map(s=>({...s,score:measured(s.quality,goal)})).sort((a,b)=>(b.score??-1)-(a.score??-1));let lead=null,place=0;
 list.forEach((s,i)=>{if(s.score===null){s.place=null;return;}if(lead===null||s.score<lead*(1-DRAW)){lead=s.score;place=i+1;}s.place=place;});return list;}
/** Files of the same exposure add no light: {copy id: id of the one that counts}. */
function copies(rows){const first=new Map(),result={};for(const r of [...rows].sort((a,b)=>String(a.path).localeCompare(String(b.path))||a.id-b.id)){if(!r.observed)continue;const key=JSON.stringify([r.observed,r.camera]);if(first.has(key))result[r.id]=first.get(key);else first.set(key,r.id);}return result;}
/** Metrics for which more is better reject below their limit, the others above it. */
const MORE=new Set(['transparency','stars']);
const passes=(row,metric,limit)=>!known(row[metric])||(MORE.has(metric)?row[metric]>=limit:row[metric]<=limit);
/** The ids kept by the limits and by explicit choices, which win. */
function select(rows,limits,choices={}){return new Set(rows.filter(r=>r.id in choices?choices[r.id]:Object.entries(limits).every(([m,v])=>passes(r,m,v))).map(r=>r.id));}
/** The result for every useful position of one limit while all others stay. */
function sweep(model,rows,limits,choices,metric,goal){
 const values=[...new Set(rows.map(r=>r[metric]).filter(known))].sort((a,b)=>a-b),result=[];let before=null;
 for(const value of values){const ids=select(rows,{...limits,[metric]:value},choices),key=[...ids].join();if(key===before?.key){result.push({...before,value});continue;}
  before={key,count:ids.size,effective:predict(model,model.lights.filter(l=>ids.has(l.id)),goal).effective};result.push({...before,value});}
 return result.map(({value,count,effective})=>({value,count,effective}));}
const api={GOALS,DRAW,MORE,measured,rank,copies,prepare,predict,optimize,select,sweep,passes};if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.AstroBest=api;
})(typeof window!=='undefined'?window:this);
