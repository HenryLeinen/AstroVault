const assert=require('node:assert/strict');
const monthly=require('../astrovault/static/monthly.js');
const cells=()=>Array.from({length:12},()=>({exposure:0,frames:0,unknown_exposure:0,targets:0}));
let group={months:cells(),targets:[{name:'M 31',months:cells(),exposure:3661,frames:2,unknown_exposure:0},{name:'<Target & X>',months:cells(),exposure:0,frames:1,unknown_exposure:1}],exposure:3661,frames:3,unknown_exposure:1};
group.months[0]={exposure:3661,frames:2,unknown_exposure:0,targets:1};group.months[1]={exposure:0,frames:1,unknown_exposure:1,targets:1};group.targets[0].months[0]={exposure:3661,frames:2,unknown_exposure:0};group.targets[1].months[1]={exposure:0,frames:1,unknown_exposure:1};
let html=monthly.matrix(group);
assert.equal((html.match(/class="month-column /g)||[]).length,12);assert.match(html,/Jan/);assert.match(html,/Dec/);
assert.match(html,/1\.02h/);assert.match(html,/3,661 s/);assert.match(html,/Exposure unknown/);assert.match(html,/No raw light frames/);
assert.doesNotMatch(html,/<Target & X>/);assert.match(html,/&lt;Target &amp; X&gt;/);
let filtered=monthly.matrix(group,'m 31');assert.match(filtered,/M 31/);assert.doesNotMatch(filtered,/data-month-target="&lt;Target/);
assert.match(monthly.matrix(group,'missing'),/No matching targets/);
assert.match(monthly.matrix(group,'',{month:0,target:'M 31'}),/month-cell  selected/);
assert.equal(monthly.duration(30),'30s');assert.equal(monthly.duration(90),'1.5m');assert.equal(monthly.duration(3600),'1h');assert.equal(monthly.duration(0),'0');
assert.ok(monthly.intensity(200,1000)>monthly.intensity(100,1000));assert.ok(monthly.intensity(0,1000)>0);
console.log('Monthly dashboard checks passed: 12 columns, time labels, missing exposure, no-activity cells, safe target labels, filtering and selection.');

const monthOnly=monthly.matrix(group,'',{month:0,target:null});
assert.match(monthOnly,/M 31/);assert.doesNotMatch(monthOnly,/data-month-target="&lt;Target/);
assert.match(monthly.matrix(group,'',{month:5,target:null}),/No matching targets imaged in Jun/);
