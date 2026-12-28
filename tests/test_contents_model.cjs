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
// Stacking status: one row per target, open hours only, and the worst evidence per filter.
const night=(target,night,state,filters,open_seconds)=>({target,night,exposure:3600,stacking:{state,filters,open_seconds}});
const list=[night('M 5','2026-01-02','none',{L:'none'},3600),night('M 5','2026-01-01','partial',{L:'none',R:'stacked'},1800),night('M 31','2026-02-01','none',{L:'none'},7200),
 night('M 31','2025-02-01','stacked',{L:'stacked'},0),night('M 101','2026-03-01','skipped',{L:'none'},3600),night('M 101','2026-03-02','possible',{L:'possible'},0)];
const groups=c.stackGroups(list,'open','hours');
assert.deepEqual(groups.map(g=>[g.target,g.sessions.length,g.seconds,g.first,g.last,g.elsewhere]),[['M 31',1,7200,'2026-02-01','2026-02-01',true],['M 5',2,5400,'2026-01-01','2026-01-02',false]]);
assert.deepEqual(groups[1].filters,{L:'none',R:'stacked'});
assert.deepEqual(c.stackGroups(list,'all','name').map(g=>g.target),['M 5','M 31','M 101']);
assert.deepEqual(c.stackGroups(list,'all','date').map(g=>g.target),['M 101','M 31','M 5']);
assert.deepEqual(c.stackGroups(list,'skipped','hours').map(g=>[g.target,g.seconds]),[['M 101',3600]]);
for(const [key] of c.STACK_FILTERS)assert.ok(key==='open'||key==='all'||c.stackState(key).label!==key);
assert.equal(c.stackMatches({},'open'),false);
assert.deepEqual([['none','done'],['possible','dismissed'],['partial','open'],['none'],['stacked','dismissed']].map(a=>c.stackDecided(...a)),['marked','skipped','partial','none','stacked']);
console.log('contents model ok');
