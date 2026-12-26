'use strict';
const assert=require('assert'),B=require('../astrovault/static/best-model.js');
const light=(id,o={})=>({id,exposure:120,transparency:1,noise:20,fwhm:4,eccentricity:.4,stars:300,...o});
const near=(a,b,d,m)=>assert.ok(Math.abs(a-b)<=d,`${m||''} ${a} ≠ ${b}`);
const run=(rows,goal,ids)=>{const m=B.prepare(rows);return B.predict(m,m.lights.filter(l=>!ids||ids.includes(l.id)),goal);};
// Equal frames: every goal gives the captured time, and noise falls with the square root.
const same=Array.from({length:16},(_,i)=>light(i+1));
for(const goal of Object.keys(B.GOALS)){near(run(same,goal).effective,1920,.01,goal);near(run(same,goal,[1,2,3,4]).effective,480,.01);}
near(run(same,'detail',[1,2,3,4]).noise/run(same,'detail').noise,2,1e-9);near(run(same,'detail').fwhm,4,1e-3);near(run(same,'detail').eccentricity,.4,1e-3);
// Half the light or double the noise is worth a quarter.
near(run([...same,light(99,{transparency:.5})],'faint',[99]).effective,30,.01);near(run([...same,light(99,{noise:40})],'faint',[99]).effective,30,.01);
assert.equal(run(same,'detail',[]).effective,0);
// Measured in real stacks of M 108: a few trailed frames hardly widen the stars, as the core of the star survives.
const trailed=[...same,...Array.from({length:4},(_,i)=>light(20+i,{fwhm:9,eccentricity:.95}))];
assert.ok(run(trailed,'detail').fwhm<4.4&&run(trailed,'detail').fwhm>4);
// Lights without usable stars cannot be registered.
const model=B.prepare([light(1),light(2,{fwhm:null}),light(3,{transparency:null}),light(4,{noise:0})]);assert.deepEqual([model.lights.length,model.unusable],[1,[2,3,4]]);
assert.deepEqual(B.optimize(B.prepare([]),'detail'),{path:[],best:null,choice:null});
// The optimum, compared with every possible selection of twelve mixed lights.
let seed=7;const random=()=>(seed=(seed*16807)%2147483647)/2147483647;
for(let trial=0;trial<6;trial++){const rows=Array.from({length:12},(_,i)=>light(i+1,{transparency:.3+.7*random(),noise:18+20*random(),fwhm:3+5*random()**2,eccentricity:.3+.6*random()})),m=B.prepare(rows);
 for(const goal of Object.keys(B.GOALS)){let top=0;for(let mask=1;mask<4096;mask++)top=Math.max(top,B.predict(m,m.lights.filter((_,i)=>mask>>i&1),goal).effective);
  const found=B.optimize(m,goal);assert.ok(found.best.effective>=top*.999,`${goal} ${found.best.effective} < ${top}`);
  assert.deepEqual(found.path.map(p=>p.count),Array.from({length:12},(_,i)=>i+1));assert.ok(found.path.every(p=>p.effective<=found.best.effective*(1+1e-9)&&p.ids.length===p.count));
  if(goal==='faint')assert.equal(found.best.count,12);}}
// Lights behind clouds add next to nothing: the suggestion does without them.
const cloudy=[...same,...Array.from({length:5},(_,i)=>light(40+i,{transparency:.05}))],plan=B.optimize(B.prepare(cloudy),'faint');assert.deepEqual([plan.best.count,plan.choice.count],[21,16]);
// Two files of one exposure count once.
assert.deepEqual(B.copies([{id:5,path:'/b/x',observed:'t1',camera:'c'},{id:6,path:'/a/x',observed:'t1',camera:'c'},{id:7,path:'/a/y',observed:'t2',camera:'c'},{id:8,path:'/c/x',observed:'t1',camera:'d'},{id:9,path:'/c',observed:null}]),{5:6});
// Limits: equality passes, unknown values pass, explicit choices win.
const rows=[light(1,{fwhm:4}),light(2,{fwhm:6}),light(3,{fwhm:null}),light(4,{transparency:.5})];
assert.deepEqual([...B.select(rows,{fwhm:4,transparency:.8})],[1,3]);assert.deepEqual([...B.select(rows,{fwhm:4},{1:false,2:true})],[2,3,4]);
const s=B.sweep(B.prepare(trailed),trailed,{},{},'fwhm','detail');assert.deepEqual(s.map(p=>[p.value,p.count]),[[4,16],[9,20]]);assert.ok(s[0].effective>s[1].effective);
// Measured scores use the same formula; close results share a place, unmeasured stacks come last.
const q=(snr,size=1)=>({quality:{snr,size}});near(B.measured(q(.9,.81).quality,'detail'),1,1e-9);near(B.measured(q(.9,.81).quality,'balanced'),.9,1e-9);near(B.measured(q(.9,.81).quality,'faint'),.81,1e-9);
assert.equal(B.measured(null,'faint'),null);
assert.deepEqual(B.rank([{id:1,quality:null},{id:2,...q(1)},{id:3,...q(.99)},{id:4,...q(.9)}],'faint').map(s=>[s.id,s.place]),[[2,1],[3,1],[4,3],[1,null]]);
// Large sessions stay quick enough to follow a dragged line.
const many=Array.from({length:400},(_,i)=>light(i,{transparency:.5+.5*random(),noise:20+20*random(),fwhm:3+4*random()})),t=Date.now(),big=B.prepare(many);B.optimize(big,'balanced');assert.ok(Date.now()-t<3000,'optimize took '+(Date.now()-t)+' ms');console.log('400 lights: '+(Date.now()-t)+' ms');
console.log('best model ok');
