'use strict';
// Geometry of the sky page: a stereographic view of the sky, east on the left as seen from the Earth.
(function(root){
 const RAD=Math.PI/180;
 function vector([ra,dec]){const a=ra*RAD,d=dec*RAD,c=Math.cos(d);return [c*Math.cos(a),c*Math.sin(a),Math.sin(d)];}
 function position([x,y,z]){return [(Math.atan2(y,x)/RAD+360)%360,Math.asin(Math.max(-1,Math.min(1,z)))/RAD];}
 // scale: pixels per radian in the middle of the view
 function view(ra,dec,scale,width,height){const m=vector([ra,dec]),a=ra*RAD,d=dec*RAD;
  const east=[-Math.sin(a),Math.cos(a),0],north=[-Math.sin(d)*Math.cos(a),-Math.sin(d)*Math.sin(a),Math.cos(d)];return {ra,dec,scale,width,height,m,east,north};}
 const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
 /** Pixel position of a direction, or null on the far side of the sky. */
 function project(v,p){const c=dot(v.m,p);if(c<-.5)return null;const k=2/(1+c)*v.scale;return [v.width/2-dot(v.east,p)*k,v.height/2-dot(v.north,p)*k];}
 function unproject(v,x,y){const e=(v.width/2-x)/v.scale,n=(v.height/2-y)/v.scale,r2=(e*e+n*n)/4,c=(1-r2)/(1+r2),k=1/(1+r2);
  return position([0,1,2].map(i=>c*v.m[i]+k*(e*v.east[i]+n*v.north[i])));}
 /** Turns the view so that a sky position comes to lie under a pixel. */
 function hold(v,sky,x,y){let w=v;for(let i=0;i<4;i++){const now=unproject(w,x,y),dRa=((sky[0]-now[0]+540)%360)-180;w=view((w.ra+dRa+360)%360,Math.max(-90,Math.min(90,w.dec+sky[1]-now[1])),v.scale,v.width,v.height);}return w;}
 function inside(corners,x,y){let sign=0;for(let i=0;i<4;i++){const [ax,ay]=corners[i],[bx,by]=corners[(i+1)%4],s=Math.sign((bx-ax)*(y-ay)-(by-ay)*(x-ax));if(s&&sign&&s!==sign)return false;if(s)sign=s;}return true;}
 /** Makes the empty borders of a preview transparent and returns their share. The sky itself is never that dark. */
 function clearEmpty(data){let empty=0;for(let i=0;i<data.length;i+=4)if(data[i]<7&&data[i+1]<7&&data[i+2]<7){data[i+3]=0;empty++;}return empty*4/data.length;}
 /** Which of the outlines, listed from the bottom to the top, show at all. Judged at sample points in the visible part.
  * Images that are not solid have empty borders, through which others can be seen. */
 function uncovered(outlines,width,height,solid){const above=[],shown=new Array(outlines.length).fill(false);
  for(let n=outlines.length-1;n>=0;n--){const q=outlines[n];
   for(let a=0;a<=6&&!shown[n];a++)for(let b=0;b<=6;b++){const s=.02+a*.16,t=.02+b*.16,x=q[0][0]+(q[1][0]-q[0][0])*s+(q[3][0]-q[0][0])*t,y=q[0][1]+(q[1][1]-q[0][1])*s+(q[3][1]-q[0][1])*t;
    if(x>=0&&y>=0&&x<width&&y<height&&!above.some(o=>inside(o,x,y))){shown[n]=true;break;}}
   if(shown[n]&&(!solid||solid[n]))above.push(q);}
  return shown;}
 /** Draw order: large fields first, so that small ones stay visible; among equal fields the color image and the longest exposure on top.
  * Drizzled stacks take several times as long to read and look the same in a preview, so they lie below. */
 function order(images){const area=i=>i.scale*i.scale*i.width*i.height,step=i=>Math.round(Math.log2(area(i))*1.5),cost=i=>Math.max(0,Math.round(Math.log2((i.bytes||0)/4e8+1e-9)));return images.slice().sort((a,b)=>step(b)-step(a)||a.color-b.color||cost(b)-cost(a)||(a.seconds||0)-(b.seconds||0)||a.id-b.id);}
 const api={RAD,vector,position,view,project,unproject,hold,inside,uncovered,clearEmpty,order};
 if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.AstroSky=api;
})(typeof window==='undefined'?globalThis:window);
