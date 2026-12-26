const assert=require('node:assert/strict'),Q=require('../astrovault/static/quality-model.js'),C=require('../astrovault/static/charts.js');
const f=(id,values={})=>({id,filter:'Ha',hfr:2,stars:500,temperature:-10,fwhm:3,eccentricity:.4,guiding_rms:.8,trail:1,metric_meta:{},observed:'2026-10-30T23:00:00Z',path:'/image'+id+'.fits',...values});
const rule=(metric,direction,value,unit=({stars:'count',eccentricity:'dimensionless'}[metric]||'as recorded'))=>({metric,direction,value,unit,filter:'Ha'});
const rules=[rule('hfr','min',2),rule('stars','max',500)];
assert.equal(Q.classify(f(1),rules).status,'accepted');
assert.deepEqual(Q.classify(f(1,{hfr:1,stars:501}),rules).reasons,['hfr','stars']);
assert.equal(Q.classify(f(1,{stars:null}),rules).status,'unmeasured');
assert.equal(Q.classify(f(1,{hfr:1,stars:null}),rules).status,'rejected');
assert.equal(Q.classify(f(1,{metric_meta:{hfr:{unit:'px'}}}),rules).status,'unmeasured');
assert.equal(Q.classify(f(1,{filter:'R'}),rules).reviewed,false);
assert.deepEqual([0,5,6].map(trail=>Q.classify(f(1,{trail}),[rule('trail','max',5,'0–10')]).status),['accepted','accepted','rejected']);assert.equal(Q.classify(f(1,{trail:undefined}),[rule('trail','max',5,'0–10')]).status,'unmeasured');
assert.match(C.scatter([f(1,{trail:null})],'trail'),/not searched/);
const rows=[f(1,{hfr:1}),f(2)],result=Q.evaluate(rows,rules);
for(const metric of Object.keys(C.METRICS)){
 const chart=C.scatter(rows,metric,'timeline',{rejected:result.rejected,thresholds:rules});
 assert.match(chart,/data-frame-id="1"[^>]*fill="#ff5555"/);
 assert.doesNotMatch(chart,/data-frame-id="2"[^>]*fill="#ff5555"/);
}
const timeline=C.scatter(rows,'hfr','timeline',{rejected:result.rejected,thresholds:rules});assert.match(timeline,/class="quality-threshold"/);assert.match(timeline,/data-axis="y"/);
const distribution=C.scatter(rows,'hfr','distribution',{rejected:result.rejected,thresholds:rules});assert.match(distribution,/data-axis="x"/);assert.match(distribution,/data-frame-id="1"[^>]*fill="#ff5555"/);
assert.deepEqual(Q.DEFAULTS,{hfr:'min',guiding_rms:'max',fwhm:'min',stars:'max',eccentricity:'min',trail:'max'});
console.log('Quality-selection checks passed: strict directions, equality, combined rejection, missing data, filter/unit isolation and linked red markers in timeline/distribution charts.');
{
 const proposal={'1':{status:'exclude',reasons:['stars 84 vs median 141 (60%)']},'2':{status:'include',reasons:[]}};
 const proposed=Q.decide(f(1),rules,{proposal});
 assert.equal(proposed.status,'rejected');assert.deepEqual(proposed.reasons,[]);assert.deepEqual(proposed.proposal,['stars 84 vs median 141 (60%)']);
 assert.equal(Q.decide(f(2),rules,{proposal}).status,'accepted');
 assert.equal(Q.decide(f(1),rules,{proposal,overrides:new Map([[1,'include']])}).status,'accepted');
 assert.equal(Q.decide(f(2,{hfr:1}),rules,{overrides:new Map([[2,'include']])}).status,'accepted');
 assert.equal(Q.decide(f(2),rules,{overrides:new Map([[2,'exclude']])}).override,'exclude');
 assert.deepEqual([...Q.evaluate([f(1),f(2)],rules,{proposal}).rejected],[1]);
 assert.equal(Q.classify(f(1),rules).status,'accepted');
 console.log('Proposal checks passed: statistical exclusions, manual include/exclude overrides and unchanged threshold rules.');
}
