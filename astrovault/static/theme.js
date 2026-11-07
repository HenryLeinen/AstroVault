/* Apply the saved appearance before CSS paints, without a server round trip. */
(function(root){
'use strict';
const KEY='astrovault.theme',CHOICES=['dark','light','system'];
function resolve(choice,systemDark){return choice==='light'?'light':choice==='system'?(systemDark?'dark':'light'):'dark';}
function create(environment){let choice='dark';try{const stored=environment.localStorage.getItem(KEY);if(CHOICES.includes(stored))choice=stored;}catch(error){}
 const media=environment.matchMedia?environment.matchMedia('(prefers-color-scheme: dark)'):null;
 function apply(){const theme=resolve(choice,!!media?.matches);environment.document.documentElement.dataset.theme=theme;environment.document.documentElement.dataset.themePreference=choice;environment.document.dispatchEvent(new environment.CustomEvent('astrovault-theme-change',{detail:{choice,theme}}));return theme;}
 function set(value){if(!CHOICES.includes(value))throw Error('Unknown theme');choice=value;try{environment.localStorage.setItem(KEY,value);}catch(error){}apply();}
 media?.addEventListener?.('change',()=>{if(choice==='system')apply();});
 environment.addEventListener?.('storage',e=>{if(e.key===KEY||e.key===null){choice=CHOICES.includes(e.newValue)?e.newValue:'dark';apply();}});
 apply();return {set,preference:()=>choice,current:()=>resolve(choice,!!media?.matches)};
}
if(typeof module!=='undefined'&&module.exports)module.exports={resolve,create,KEY,CHOICES};else root.AstroTheme=create(root);
})(typeof window!=='undefined'?window:this);
