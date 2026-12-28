'use strict';
const assert=require('node:assert'),S=require('../astrovault/static/sky-model.js');
const near=(a,b,e=1e-6)=>assert(Math.abs(a-b)<e,`${a} is not ${b}`);
const v=S.view(83.8,-5.4,2000,1000,800);
let p=S.project(v,S.vector([83.8,-5.4]));near(p[0],500);near(p[1],400);
p=S.project(v,S.vector([84.8,-5.4]));assert(p[0]<500,'east is left');p=S.project(v,S.vector([83.8,-4.4]));assert(p[1]<400,'north is up');
for(const [ra,dec] of [[83.8,-5.4],[0.01,60],[200,89.5]])for(const [x,y] of [[10,20],[900,700],[500,400]]){const w=S.view(ra,dec,900,1000,800),q=S.project(w,S.vector(S.unproject(w,x,y)));near(q[0],x,1e-5);near(q[1],y,1e-5);}
// The place under the pointer stays there while dragging and zooming, also over the 0h line.
for(const sky of [[359.9,40],[0.2,41]]){const w=S.hold(S.view(0,40,3000,1000,800),sky,300,650),q=S.project(w,S.vector(sky));near(q[0],300,.5);near(q[1],650,.5);}
assert.equal(S.project(v,S.vector([263.8,5.4])),null,'nothing from the far side');
const box=[[0,0],[10,2],[9,12],[-1,10]];assert(S.inside(box,5,6));assert(!S.inside(box,20,6));assert(S.inside(box.slice().reverse(),5,6),'mirrored images');
const square=(x,y,s)=>[[x,y],[x+s,y],[x+s,y+s],[x,y+s]];
assert.deepEqual(S.uncovered([square(20,20,10),square(300,20,50),square(-90,0,50),square(10,10,60)],200,200),[false,false,false,true],'covered or outside');
assert.deepEqual(S.uncovered([square(10,10,60),square(20,20,10)],200,200),[true,true]);
assert.deepEqual(S.uncovered([square(20,20,10),square(10,10,60)],200,200,[true,false]),[true,true],'visible through empty borders');
const pixels=[0,3,2,255,40,45,50,255];near(S.clearEmpty(pixels),.5);assert.deepEqual([pixels[3],pixels[7]],[0,255]);
const image=(id,width,color,seconds)=>({id,width,height:1000,scale:1,color,seconds});
assert.deepEqual(S.order([image(1,1000,0,50),image(2,8000,1,90),image(3,1000,1,10),image(4,1000,0,90)]).map(i=>i.id),[2,1,4,3]);
assert.deepEqual(S.order([{...image(1,1000,1,90),bytes:12e8},{...image(2,1000,1,50),bytes:3e8}]).map(i=>i.id),[1,2],'the small file lies on top');
