const assert=require('node:assert/strict'),model=require('../astrovault/static/asset-model.js');
const base={path:'/archive/master.xisf',stage:'MASTER',kind:'DARK',session_count:0,duplicate_status:'none',image_index:0};
const rows=[{...base,id:1},{...base,id:2,kind:'LIGHT'}, {...base,id:3,kind:'FLAT',stage:'RAW'},
 {...base,id:4,kind:'LIGHT',stage:'PROCESSED',path:'/archive/final.PNG',train_id:7},
 {...base,id:5,kind:'BIAS',session_count:2,duplicate_status:'suspected',camera:'Mono'},
 {...base,id:6,kind:'FLAT',session_count:1,duplicate_status:'confirmed'},
 {...base,id:7,kind:'FLAT',stage:'PROCESSED',path:'/archive/flat.tiff'},
 {...base,id:8,kind:'DARK',path:'/archive/master.fits'}];
assert.deepEqual(new Set(model.select(rows,true).map(f=>f.id)),new Set([1,5,6,8]));
assert.equal(model.select(rows,true,{kind:'LIGHT'}).length,0);
assert.equal(model.select(rows,true,{stage:'RAW'}).some(f=>f.stage==='RAW'),false);
assert.deepEqual(new Set(model.select(rows,false).map(f=>f.id)),new Set([1,2,4,5,6,7]));
assert.equal(model.select(rows,false,{stage:'RAW'}).length,0);
assert.deepEqual(model.select(rows,false,{format:'PNG',train:'7'}).map(f=>f.id),[4]);
assert.deepEqual(model.select(rows,true,{usage:'linked',duplicate:'suspected'}).map(f=>f.id),[5]);
assert.deepEqual(model.select(rows,true,{duplicate:'flagged',sort:'sessions'}).map(f=>f.id),[5,6]);
assert.deepEqual(model.select(rows,true,{camera:'Mono'}).map(f=>f.id),[5]);
assert.equal(model.processed({...base,path:'image.raw'}),false);assert.equal(model.format({...base,path:'image.TIF'}),'TIFF');
console.log('Asset checks passed: strict master kinds, processed-only stages/formats, raw exclusion, session/duplicate filters, equipment selection and numeric session sorting.');
