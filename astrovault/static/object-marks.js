'use strict';
// Where the outlines and names of catalog objects go on an image in the viewer.
(function(root){
 const LARGEST=1500,SMALLEST=5,RING=16;
 /** Which objects to mark, the picked one last so that it lies on top. The others come by size; very wide images hold thousands. */
 function choose(objects,mode,picked){const own=objects.filter(o=>o.object===picked);if(mode==='nothing')return [];
  if(mode==='picked')return own;return [...objects.filter(o=>o.object!==picked&&(mode==='all'||o.state==='visible')).slice(0,LARGEST),...own];}
 /** Ellipses and name positions in an image of width×height pixels that is shown with w×h. a and b are the half axes in image pixels. */
 function place(objects,width,height,w,h,picked){const s=w/width,taken=[];
  const shapes=objects.map(o=>{const own=o.object===picked,x=(o.x+.5)*s,y=(o.y+.5)*h/height,a=(o.a||[0,0]).map(v=>v*s),b=(o.b||[0,0]).map(v=>v*s),ra=Math.hypot(...a),rb=Math.hypot(...b);
   // A ring around something tiny is easier to find than an outline of a few pixels.
   const ring=Math.max(ra,rb)<(own?RING:SMALLEST),rx=ring?(own?RING:SMALLEST):Math.max(ra,3),ry=ring?rx:Math.max(rb,3),turn=ring?0:Math.atan2(a[1],a[0])*180/Math.PI;
   const t=turn*Math.PI/180,ex=Math.hypot(rx*Math.cos(t),ry*Math.sin(t)),ey=Math.hypot(rx*Math.sin(t),ry*Math.cos(t));
   const within=([px,py])=>{const dx=px-x,dy=py-y;return ((dx*Math.cos(t)+dy*Math.sin(t))/rx)**2+((dy*Math.cos(t)-dx*Math.sin(t))/ry)**2<1;};
   return {object:o.object,own,x,y,rx,ry,ex,ey,turn,ring,fills:[[0,0],[w,0],[w,h],[0,h]].every(within)};});
  // The picked object gets its name first, then the larger ones. Names that would cover another one are left out.
  for(const p of shapes.slice().sort((p,q)=>q.own-p.own)){const text=p.fills?`${p.object} fills the image`:p.object,half=text.length*(p.own?4.5:3.6)+4,gap=p.own&&p.ring?26:14;
   const lx=Math.min(Math.max(p.x,half),Math.max(w-half,half)),below=p.y+p.ey+gap,above=p.y-p.ey-gap+9;
   const ly=p.fills?22:below<h-5?Math.max(below,14):above>14?Math.min(above,h-6):h-8;
   const box=[lx-half,ly-12,lx+half,ly+4];if(!p.own&&taken.some(k=>box[0]<k[2]&&box[2]>k[0]&&box[1]<k[3]&&box[3]>k[1]))continue;taken.push(box);p.label={x:lx,y:ly,text};}
  return shapes;}
 const api={LARGEST,choose,place};
 if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.ObjectMarks=api;
})(typeof window==='undefined'?globalThis:window);
