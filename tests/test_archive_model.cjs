const assert=require('node:assert/strict');const model=require('../astrovault/static/archive-model.js');
const light={present:1,kind:'LIGHT',stage:'RAW',target:'M31',observed:'2026-11-01T23:00:00+00:00',exposure:300,telescope:'Newton',camera:'Mono'};
const cover={id:10,present:1,kind:'UNKNOWN',stage:'PROCESSED',target:'M31'};
let db={targets:[{name:'M31',cover_id:10},{name:'Missing',cover_id:99}],frames:[light,{...light,id:2,exposure:null,observed:null,train_name:'Train B'},cover],links:[]};db.frames[0].id=1;
let slides=model.slides(db);assert.equal(slides.length,1);assert.equal(slides[0].exposure,300);assert.equal(slides[0].unknown,1);assert.equal(slides[0].undated,1);assert.equal(slides[0].confirmed,false);assert.deepEqual(slides[0].trains,['Newton / Mono (train unassigned)','Train B']);
db.links=[{child_id:10,parent_id:2,relation:'derived_from'}];slides=model.slides(db);assert.equal(slides[0].confirmed,true);assert.equal(slides[0].count,1);assert.equal(slides[0].exposure,0);assert.equal(slides[0].first,null);
db.frames.find(f=>f.id===10).kind='FLAT';assert.equal(model.slides(db).length,0);assert.equal(model.sessionRef({frame_ids:[6,3,9]}),'session-3');
console.log('Slideshow model checks passed: processed-only available covers, linked source lineage, fallback acquisition history, exposure/units, missing metadata, train provenance and stable session references.');
