const assert=require('node:assert/strict');
const model=require('../astrovault/static/target-model.js');
assert.deepEqual(model.monthRange('2026-11'),{from:'2026-11-01',to:'2026-11-30'});
assert.deepEqual(model.monthRange('2024-02'),{from:'2024-02-01',to:'2024-02-29'});
assert.deepEqual(model.monthRange('2026-12'),{from:'2026-12-01',to:'2026-12-31'});
assert.equal(model.monthRange('2026-13'),null);
const targets=['M 31','M 42','Processed only','Gap target'].map(name=>({name,trains:['Train A','Train B'],exposure:9999}));
const base={present:1,kind:'LIGHT',stage:'RAW',train_name:'Train A',exposure:300};
const frames=[
 {...base,id:1,target:'M 31',observed:'2026-10-31T23:59:59+00:00'},
 {...base,id:2,target:'M 31',observed:'2026-11-01T00:00:00+00:00'},
 {...base,id:3,target:'M 31',observed:'2026-11-30T23:59:59+00:00',train_name:'Train B',exposure:null},
 {...base,id:4,target:'M 42',observed:'2026-12-01T00:00:00+00:00'},
 {...base,id:5,target:'Processed only',stage:'PROCESSED',observed:'2026-11-15T00:00:00+00:00'},
 {...base,id:6,target:'M 42',observed:null},
 {...base,id:7,target:'M 42',observed:'2026-11-15T00:00:00+00:00',kind:'FLAT'},
 {...base,id:8,target:'M 42',observed:'2026-11-15T00:00:00+00:00',present:0},
 {...base,id:9,target:'M 42',observed:'2026-11-15T00:00:00+00:00',scan_error:'bad'},
 {...base,id:10,target:'Gap target',observed:'2026-10-01T00:00:00+00:00'},
 {...base,id:11,target:'Gap target',observed:'2026-12-31T00:00:00+00:00'},
 {...base,id:12,target:'M 42',observed:'2025-11-15T00:00:00+00:00'}
];
const sessions=[{target:'M 31',frame_ids:[1,2]},{target:'M 31',frame_ids:[3]}];
const options=model.monthRange('2026-11');
let result=model.select(targets,frames,sessions,options);
assert.deepEqual(result.map(t=>t.name),['M 31']);
assert.deepEqual(result[0].period,{count:2,exposure:300,unknown:1,first:'2026-11-01',last:'2026-11-30',sessions:2});
assert.equal(result[0].exposure,9999); // Lifetime totals stay intact.
assert.equal(targets[0].period,undefined); // No catalog mutation.
result=model.select(targets,frames,sessions,{...options,train:'Train B'});
assert.equal(result[0].period.count,1);assert.equal(result[0].period.sessions,1);
assert.deepEqual(model.select(targets,frames,sessions,{...options,train:'Train C'}),[]);
assert.deepEqual(model.select(targets,frames,sessions,{...options,q:'m 42'}),[]);
assert.equal(model.select(targets,frames,sessions,{}).length,4); // Includes processed-only targets without a time restriction.
assert.deepEqual(model.select(targets,frames,sessions,{from:'2026-12-01'}).map(t=>t.name),['M 42','Gap target']);
assert.deepEqual(model.select(targets,frames,sessions,{from:'2025-11-01',to:'2025-11-30'}).map(t=>t.name),['M 42']);
assert.equal(model.select(targets,frames,sessions,{to:'2025-11-30'})[0].period.count,1);
console.log('Target interval checks passed: inclusive UTC/month boundaries, actual acquisitions rather than first/last overlap, train intersection, unknown exposures, undated/missing/calibration/processed exclusion, lifetime preservation and open intervals.');
