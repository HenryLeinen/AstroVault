const assert=require('node:assert/strict');
const c=require('../astrovault/static/contents-model.js');
assert.equal(c.duration(null),'—');
assert.equal(c.duration(45),'45 s');
assert.equal(c.duration(1200),'20 min');
assert.equal(c.duration(3600),'1 h');
assert.equal(c.duration(3600*2+15*60),'2 h 15 min');
assert.equal(c.duration(3600+59.6*60),'2 h');
assert.equal(c.integrationNote({integration_status:'estimated'}),'estimated from NCOMBINE × EXPTIME');
assert.equal(c.level('ambiguous').tone,'amber');
assert.equal(c.level('documented').tone,'green');
const session={calibration_status:'ambiguous',stacks:[{level:'documented'},{level:'suggested'}],multiple_stacks:{L:2},processed:[],target_processed:[{}],target_source:'coordinates',warnings:['x']};
assert.deepEqual(c.badges(session).map(b=>[b.label,b.tone]),[
 ['Calibration: Ambiguous','amber'],['2 stacks (1 suggested)','amber'],['Multiple stacks: L ×2','amber'],['1 processed (target only)',''],['Target from coordinates','amber']]);
assert.deepEqual(c.badges({calibration_status:'missing',stacks:[],multiple_stacks:{},processed:[],target_processed:[],target_source:'unknown',warnings:[]}).map(b=>b.label),
 ['Calibration: Missing','No stack','No processed image','Target unknown']);
assert.deepEqual(c.campaignBadges({calibration_counts:{documented:2,missing:1},stacks:[{}],multiple_stacks:{},processed:[{level:'target'}]}).map(b=>b.label),
 ['2 × calibration documented','1 × calibration missing','1 stack','1 processed (target only)']);
assert.equal(c.campaignBadges({stacks:[],processed:[{level:'confirmed'},{level:'target'}]}).at(-1).label,'1 processed');
assert.equal(c.needsAttention({warnings:[]}),false);
assert.equal(c.needsAttention(session),true);
assert.deepEqual(c.badges(null),[]);
console.log('contents model ok');
