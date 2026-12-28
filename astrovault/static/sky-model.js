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
 const combine=(...parts)=>[0,1,2].map(i=>parts.reduce((s,[k,p])=>s+k*p[i],0));
 /** Directions of the zenith and of the north and east points of the horizon, in J2000 coordinates like everything else here. */
 function site(latitude,longitude,time){const days=time/864e5+2440587.5-2451545,T=days/36525,a=(280.46061837+360.98564736629*days+.000387933*T*T+longitude)%360*RAD,d=latitude*RAD;
  // The axis of the Earth has moved since 2000: about a third of a degree by now.
  const s=RAD/3600,zeta=(2306.2181*T+.30188*T*T+.017998*T**3)*s,z=(2306.2181*T+1.09468*T*T+.018203*T**3)*s,theta=(2004.3109*T-.42665*T*T-.041833*T**3)*s;
  const spin=([x,y,w],t)=>[x*Math.cos(t)-y*Math.sin(t),x*Math.sin(t)+y*Math.cos(t),w],tip=([x,y,w],t)=>[x*Math.cos(t)+w*Math.sin(t),y,w*Math.cos(t)-x*Math.sin(t)],old=p=>spin(tip(spin(p,-z),theta),-zeta);
  return {zenith:old([Math.cos(d)*Math.cos(a),Math.cos(d)*Math.sin(a),Math.sin(d)]),north:old([-Math.sin(d)*Math.cos(a),-Math.sin(d)*Math.sin(a),Math.cos(d)]),east:old([-Math.sin(a),Math.cos(a),0])};}
 /** Altitude and azimuth (from north through east) of a direction, without refraction. */
 function horizontal(at,p){return [Math.asin(Math.max(-1,Math.min(1,dot(at.zenith,p))))/RAD,(Math.atan2(dot(at.east,p),dot(at.north,p))/RAD+360)%360];}
 /** The part of the great circle from a towards b that can be in view, as [angle in degrees, pixel position or null]. Finer when zoomed in. */
 function circle(v,a,b,steps=240){const middle=Math.atan2(dot(v.m,b),dot(v.m,a)),half=Math.min(Math.PI,2*Math.hypot(v.width,v.height)/v.scale);
  return Array.from({length:steps+1},(_,i)=>{const t=middle+half*(2*i/steps-1);return [t/RAD,project(v,combine([Math.cos(t),a],[Math.sin(t),b]))];});}
 /** Outline of everything below the horizon, to be filled with the even-odd rule. The horizon is a circle in this projection. */
 function ground(v,zenith){const raw=dot(v.m,zenith),depth=Math.abs(raw)<1e-7?(raw<0?-1e-7:1e-7):raw,k=2*v.scale,cx=v.width/2-dot(v.east,zenith)/depth*k,cy=v.height/2-dot(v.north,zenith)/depth*k,radius=k/Math.abs(depth);
  const diagonal=Math.hypot(v.width,v.height),toward=Math.atan2(v.height/2-cy,v.width/2-cx),half=Math.min(Math.PI,3*diagonal/radius),whole=half===Math.PI;
  const ring=Array.from({length:181},(_,i)=>{const t=toward+half*(i/90-1);return [cx+radius*Math.cos(t),cy+radius*Math.sin(t)];}),far=4*diagonal,frame=[[-far,-far],[far,-far],[far,far],[-far,far]];
  if(whole)return depth>0?[frame,ring]:[ring];
  // Seen from close by only a piece of the circle matters; it is closed on the side of the ground.
  const away=depth>0?far:-far,push=([x,y])=>[x+away*Math.cos(toward),y+away*Math.sin(toward)];return [[...ring,push(ring.at(-1)),push(ring[0])]];}
 const api={RAD,dot,combine,site,horizontal,circle,ground,vector,position,view,project,unproject,hold,inside,uncovered,clearEmpty,order};
 if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.AstroSky=api;
})(typeof window==='undefined'?globalThis:window);
