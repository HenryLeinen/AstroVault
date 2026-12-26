const assert=require('node:assert/strict'),fs=require('node:fs');
const {resolve,create,KEY}=require('../astrovault/static/theme.js');
function environment(stored=null,systemDark=false,blocked=false){const events={},changes=[],media={matches:systemDark,addEventListener:(name,fn)=>events.media=fn},data={dataset:{}};return {events,changes,media,document:{documentElement:data,dispatchEvent:event=>changes.push(event.detail)},CustomEvent:class{constructor(name,options){this.detail=options.detail;}},matchMedia:()=>media,localStorage:{getItem:()=>{if(blocked)throw Error('blocked');return stored;},setItem:(key,value)=>{if(blocked)throw Error('blocked');stored=value;}},addEventListener:(name,fn)=>events[name]=fn};}
assert.equal(resolve('system',true),'dark');assert.equal(resolve('system',false),'light');assert.equal(resolve('invalid',false),'dark');
const env=environment();const theme=create(env);assert.equal(theme.current(),'dark');theme.set('light');assert.equal(env.document.documentElement.dataset.theme,'light');assert.equal(create(environment(env.localStorage.getItem(KEY))).preference(),'light');
theme.set('system');assert.equal(theme.current(),'light');env.media.matches=true;env.events.media();assert.equal(env.document.documentElement.dataset.theme,'dark');
theme.set('light');env.media.matches=false;env.events.media();assert.equal(theme.current(),'light');
env.events.storage({key:KEY,newValue:'dark'});assert.equal(theme.preference(),'dark');assert.equal(env.document.documentElement.dataset.theme,'dark');
env.events.storage({key:KEY,newValue:'invalid'});assert.equal(theme.preference(),'dark');assert.throws(()=>theme.set('bad'));
const blocked=environment('light',false,true),fallback=create(blocked);assert.equal(fallback.current(),'dark');fallback.set('light');assert.equal(fallback.current(),'light');assert.equal(blocked.document.documentElement.dataset.theme,'light');
// Guard readable text and chart colors in both built-in palettes.
const css=fs.readFileSync(require.resolve('../astrovault/static/themes.css'),'utf8');
const blocks=[...css.matchAll(/\{([^}]+)\}/g)].map(m=>Object.fromEntries([...m[1].matchAll(/--([\w-]+):([^;]+);/g)].map(x=>[x[1],x[2]])));
function luminance(hex){if(hex.length===4)hex='#'+hex.slice(1).split('').map(c=>c+c).join('');const rgb=hex.slice(1).match(/../g).slice(0,3).map(x=>parseInt(x,16)/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4);return rgb[0]*.2126+rgb[1]*.7152+rgb[2]*.0722;}
function contrast(a,b){const x=luminance(a),y=luminance(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05);}
assert.equal(blocks.length,2);assert.deepEqual(Object.keys(blocks[0]).sort(),Object.keys(blocks[1]).sort());
for(const palette of blocks){for(const [foreground,background] of [['text','bg'],['text','panel'],['muted','panel'],['text','input'],['primary-text','primary'],['nav-text','nav-bg'],['tag-text','tag-bg'],['warning-text','warning-bg'],['good-text','good-bg'],['heat-selected-text','heat-selected']])assert.ok(contrast(palette[foreground],palette[background])>=4.5,`${foreground}/${background} contrast is too low`);const heat='#'+palette['heat-rgb'].split(' ').map(v=>Number(v).toString(16).padStart(2,'0')).join('');assert.ok(contrast(palette['heat-text'],heat)>=4.5,'Heatmap text contrast is too low');for(let i=1;i<=8;i++)assert.ok(contrast(palette['series-'+i],palette.surface)>=3,`Series ${i} contrast is too low`);}
for(const palette of blocks)for(const [name,color] of Object.entries(palette).filter(([k])=>k.startsWith('filter-')))for(const back of ['surface','bar-track'])assert.ok(contrast(color,palette[back])>=3,`${name} is too close to ${back}`);
console.log('Theme checks passed: default/saved preference, system changes, cross-tab updates, unavailable storage and readable dark/light text/chart palettes.');
