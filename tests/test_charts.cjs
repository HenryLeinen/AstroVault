const assert=require('node:assert/strict');
const charts=require('../astrovault/static/charts.js');
const fixture=(id,props={})=>({id,present:1,stage:'RAW',kind:'LIGHT',observed:`2026-10-30T22:0${id}:00Z`,filter:'Ha',path:'/a.fits',train_id:1,train_name:'Setup A',exposure:300,...props});
assert.deepEqual(charts.summary([fixture(1,{temperature:-10}),fixture(2,{temperature:0}),fixture(3,{temperature:null})],'temperature'),{min:-10,max:0,median:-5,count:2});
assert.equal(charts.summary([fixture(1,{hfr:null}),fixture(2,{hfr:NaN})],'hfr'),null);
let frames=[fixture(1,{hfr:1.2}),fixture(2,{hfr:null}),fixture(3,{stage:'PROCESSED',hfr:0}),fixture(4,{present:0}),fixture(5,{scan_error:'bad'}),fixture(6,{kind:'FLAT'})];
assert.deepEqual(charts.rawFrames(frames,[1,1,2,3,4,5,6]).map(f=>f.id),[1,2]);
let svg=charts.scatter(frames.slice(0,2),'hfr');
assert.equal((svg.match(/<circle /g)||[]).length,1);
assert.match(svg,/1 \/ 2 frames measured/);
assert.match(svg,/Acquisition time \(UTC\)/);
assert.match(charts.scatter([fixture(1,{hfr:null})],'hfr'),/No HFR measurements/);
assert.match(charts.scatter([fixture(1,{hfr:2,observed:null})],'hfr'),/no valid acquisition timestamps/);
let samples=Array.from({length:2001},(_,i)=>fixture(i,{hfr:1+i/2001,observed:new Date(Date.UTC(2026,9,30,22,0,i)).toISOString()}));
assert.equal((charts.scatter(samples,'hfr').match(/<circle /g)||[]).length,2000);
assert.match(charts.scatter(samples,'hfr'),/Showing 2000 of 2001/);
let distribution=charts.scatter([fixture(1,{stars:100}),fixture(2,{stars:100})],'stars','distribution');
assert.match(distribution,/Detected stars distribution/);assert.match(distribution,/<rect /);
assert.doesNotMatch(distribution,/NaN|Infinity/);
const buckets=charts.groups([fixture(1),fixture(2,{filter:'R',exposure:null}),fixture(3,{exposure:0})],f=>f.filter);
assert.deepEqual(buckets,[{label:'Ha',value:300,known:2,missing:0},{label:'R',value:0,known:0,missing:1}]);
assert.match(charts.bars(buckets,'Exposure'),/Unknown/);
let hostile=charts.scatter([fixture(1,{hfr:2,path:'<script>&bad',filter:'<img onerror=x>'})],'hfr');
assert.doesNotMatch(hostile,/<script>|<img onerror/);assert.match(hostile,/&lt;script&gt;&amp;bad/);
console.log('Chart checks passed: missing values, zero/negative metrics, raw-frame selection, campaign-safe deduplication, timelines, distributions, sampling, exposure coverage and escaping.');
const unitFrames=[fixture(1,{fwhm:2,stars:500,eccentricity:.4,metric_meta:{fwhm:{unit:'px'}}}),fixture(2,{fwhm:4,stars:700,eccentricity:.5,metric_meta:{fwhm:{unit:'arcsec'}}})];
const separated=charts.scatter(unitFrames,'fwhm');
assert.equal((separated.match(/<svg /g)||[]).length,2);assert.match(separated,/Units are shown separately/);
assert.equal(charts.metricUnitLabel(unitFrames,'fwhm'),'multiple units');
assert.match(charts.scatter(unitFrames,'stars'),/Detected stars versus acquisition time/);
assert.match(charts.scatter(unitFrames,'eccentricity'),/Eccentricity versus acquisition time/);

const kinds={l:['L','Lum','luminance','L-Pro'],r:['R','Red'],g:['G','green'],b:['B','Blue'],ha:['Ha','H-alpha','Ha 7nm','Hα'],oiii:['Oiii','OIII 3nm','O3'],sii:['Sii','S2'],duo:['L-Extreme','Ha-Oiii (L-Extreme 7nm)','Sii-Oiii (Altair 4nm)'],none:['No Filter','NoFilter','No Filter-4',null,'Unknown filter'],other:['Moon','<img onerror=x>']};
for(const [kind,names] of Object.entries(kinds))for(const name of names)assert.equal(charts.filterKind(name),kind,String(name));
const twoTrains=charts.scatter([fixture(1,{hfr:2}),fixture(2,{hfr:3,train_id:2,train_name:'Setup B'}),fixture(3,{hfr:3,filter:'R'})],'hfr');
assert.equal((twoTrains.match(/stroke="var\(--filter-ha\)"/g)||[]).length,1);assert.match(twoTrains,/fill="var\(--filter-r\)"/);
assert.match(charts.bars(buckets,'Exposure',charts.filterColor),/background:var\(--filter-ha\).*background:var\(--filter-r\)/s);

const night={night:'2026-10-30',target:'M 1',camera:'C'},run=[fixture(1,{...night,hfr:2,pier_side:'W'}),fixture(3,{...night,hfr:2,filter:'R',pier_side:'W',exposure:60}),fixture(8,{...night,hfr:2,pier_side:'E'})];
const [flip,...more]=charts.flips([run[2],run[0],run[1]]);assert.equal(more.length,0);
assert.deepEqual([flip.from,flip.to].map(t=>new Date(t).toISOString().slice(11,16)),['22:04','22:08']);assert.deepEqual(flip.sides,['W','E']);
// Another target, night or setup, and lights without a side, are no flip.
for(const other of [{target:'M 2'},{night:'2026-10-31'},{train_id:2},{camera:'D'},{pier_side:undefined},{observed:null}])assert.deepEqual(charts.flips([run[0],{...run[2],...other}]),[]);
assert.match(charts.scatter(run,'hfr','timeline',{flips:[flip]}),/class="flip-line"[^]*Meridian flip<\/text>/);
assert.doesNotMatch(charts.scatter(run.slice(0,2),'hfr','timeline',{flips:[flip]}),/flip-line/);
assert.doesNotMatch(charts.scatter(run,'hfr','distribution',{flips:[flip]}),/flip-line/);
assert.doesNotMatch(charts.scatter(run,'hfr','timeline',{flips:[{...flip,target:'<u>'}]}),/<u>/);

// Frame series: numbered in order of time over all shown lights, so gaps between nights take no room.
const later={night:'2026-11-05',observed:'2026-11-05T20:00:00Z'},nights=[{...run[2],...later,id:20},run[1],run[0],run[2],fixture(9,{path:'/z.fits',observed:null,night:null,hfr:9})];
const order=charts.sequence(nights);
assert.deepEqual([1,3,8,20,9].map(id=>order.number.get(id)),[1,2,3,4,5]);
assert.deepEqual(order.nights,[{night:'2026-10-30',from:1,to:3},{night:'2026-11-05',from:4,to:4},{night:'Undated',from:5,to:5}]);
assert.equal(order.place(flip.time),2.5);assert.equal(order.place(0),null);assert.equal(order.place(Date.parse('2027-01-01')),null);
const bySeries=charts.scatter(nights,'hfr','series',{flips:[flip]}),cx=[...bySeries.matchAll(/data-frame-id="(\d+)" cx="([\d.]+)"/g)].sort((a,b)=>a[2]-b[2]);
assert.deepEqual(cx.map(m=>m[1]),['1','3','8','20','9']);
const steps=cx.slice(1).map((m,i)=>m[2]-cx[i][2]);for(const step of steps)assert.ok(Math.abs(step-steps[0])<1e-6);
assert.match(bySeries,/versus frame number/);assert.match(bySeries,/frame 4 of 5/);assert.match(bySeries,/flip-line/);assert.equal((bySeries.match(/chart-night/g)||[]).length,3);assert.doesNotMatch(bySeries,/NaN|Infinity|Acquisition time/);
// Unmeasured lights keep their number, one night needs no separators, one light works.
assert.match(charts.scatter([run[0],{...run[1],hfr:null},run[2]],'hfr','series'),/frame 3 of 3/);
assert.doesNotMatch(charts.scatter(run,'hfr','series'),/chart-night/);assert.doesNotMatch(charts.scatter([run[0]],'hfr','series'),/NaN|Infinity/);
assert.match(charts.scatter(run,'hfr','series',{thresholds:[{metric:'hfr',unit:'as recorded',filter:'Ha',direction:'maximum',value:3}]}),/data-axis="y"/);
for(const n of [1,2,5,7,61,365,12858]){const t=charts.numberTicks(n);assert.ok(t[0]===1&&t.at(-1)<=n&&t.length<=8&&new Set(t).size===t.length,n+': '+t);}
