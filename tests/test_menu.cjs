'use strict';
const assert=require('assert'),M=require('../astrovault/static/menu.js');
const all=['a','b','c','d'];
assert.deepEqual(M.arrange(all,null),{order:all,hidden:[]});
assert.deepEqual(M.arrange(all,{order:['d','a','b','c'],hidden:['b']}),{order:['d','a','b','c'],hidden:['b']});
// Pages of a newer version appear after their default neighbor; removed and repeated ones are ignored.
assert.deepEqual(M.arrange(all,{order:['d','b','gone','d'],hidden:['gone']}),{order:['a','d','b','c'],hidden:[]});
const menu=M.arrange(all,null);
assert.deepEqual(M.move(menu,'a',2).order,['b','c','a','d']);assert.deepEqual(M.move(menu,'d',-1).order,['d','a','b','c']);assert.deepEqual(M.move(menu,'a',9).order,['b','c','d','a']);
assert.deepEqual(menu.order,all);
const hidden=M.toggle(menu,'c',false);assert.deepEqual(hidden.hidden,['c']);assert.ok(!M.isDefault(all,hidden));assert.ok(M.isDefault(all,M.toggle(hidden,'c',true)));assert.ok(!M.isDefault(all,M.move(menu,'a',1)));
console.log('menu ok');
