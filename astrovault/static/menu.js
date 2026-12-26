'use strict';
// The left menu. Overview stays first and Settings & import last; everything between can be moved or hidden.
// The menu in index.html is the default: its order, symbols and names are used here.
(function(root){
/** The full order and the hidden items for a saved menu (null: default). Items added by a newer version take their default place. */
function arrange(defaults,saved){
 const order=[...new Set(saved?.order||[])].filter(id=>defaults.includes(id));
 defaults.forEach((id,i)=>{if(!order.includes(id))order.splice(i?order.indexOf(defaults[i-1])+1:0,0,id);});
 return {order,hidden:defaults.filter(id=>(saved?.hidden||[]).includes(id))};}
/** Moves an item to a position. */
function move(menu,id,to){const order=menu.order.filter(x=>x!==id);order.splice(Math.max(0,Math.min(order.length,to)),0,id);return {...menu,order};}
function toggle(menu,id,show){return {...menu,hidden:show?menu.hidden.filter(x=>x!==id):[...new Set([...menu.hidden,id])]};}
const isDefault=(defaults,menu)=>!menu.hidden.length&&menu.order.join()===defaults.join();
const model={arrange,move,toggle,isDefault};if(typeof module!=='undefined'&&module.exports){module.exports=model;return;}
root.AstroMenu=model;

const KEY='astrovault-menu',nav=document.querySelector('aside nav'),buttons=new Map([...nav.querySelectorAll('[data-page]')].map(b=>[b.dataset.page,b]));
const defaults=[...buttons.keys()].filter(id=>!['overview','settings'].includes(id));
let menu=arrange(defaults,null),waiting=0,queue=Promise.resolve();
function show(){for(const id of ['overview',...menu.order,'settings']){const b=buttons.get(id);nav.append(b);b.hidden=menu.hidden.includes(id);}}
// The catalog holds the menu. A copy in this browser only avoids that the default flashes up while the catalog loads.
function remember(saved){try{saved?localStorage.setItem(KEY,JSON.stringify(saved)):localStorage.removeItem(KEY);}catch(error){}}
try{menu=arrange(defaults,JSON.parse(localStorage.getItem(KEY)));}catch(error){}
show();
/** Shows the menu stored in the catalog, unless a newer change is still being saved. */
root.applyMenu=()=>{if(waiting)return;const saved=db.settings.menu;menu=arrange(defaults,saved);remember(saved);show();};
function change(next){menu=next;show();draw();waiting++;const value=isDefault(defaults,next)?null:next;
 queue=queue.then(async()=>{try{const {result}=await api('settings',{menu:value});db.settings.menu=result.menu;}catch(error){notice('The menu was not saved. '+error.message);}finally{if(!--waiting){applyMenu();draw();}}});}
function draw(focus){
 const box=document.querySelector('#menu-items');if(!box)return;const active=focus||(box.contains(document.activeElement)?document.activeElement.dataset:null),kept=active&&{...active};
 const name=id=>buttons.get(id).querySelector('span').textContent,symbol=id=>buttons.get(id).firstChild.textContent.trim(),fixed=(id,text)=>`<li class="menu-fixed"><span></span><span>${esc(symbol(id))} ${esc(name(id))}</span><small>${text}</small></li>`;
 box.innerHTML=fixed('overview','Always first')+menu.order.map((id,i)=>`<li draggable="true" data-menu-item="${id}"><span class="menu-grip" aria-hidden="true">⠿</span><label class="check-label"><input type="checkbox" data-menu-show="${id}" ${menu.hidden.includes(id)?'':'checked'}> ${esc(symbol(id))} ${esc(name(id))}</label><span class="row"><button type="button" data-menu-up="${id}" aria-label="Move ${esc(name(id))} up" ${i?'':'disabled'}>↑</button><button type="button" data-menu-down="${id}" aria-label="Move ${esc(name(id))} down" ${i<menu.order.length-1?'':'disabled'}>↓</button></span></li>`).join('')+fixed('settings','Always last');
 document.querySelector('#menu-reset').disabled=isDefault(defaults,menu);
 for(const [key,step] of [['menuUp',-1],['menuDown',1]])box.querySelectorAll(`[data-${key==='menuUp'?'menu-up':'menu-down'}]`).forEach(b=>b.onclick=()=>{const id=b.dataset[key];change(move(menu,id,menu.order.indexOf(id)+step));});
 box.querySelectorAll('[data-menu-show]').forEach(i=>i.onchange=()=>change(toggle(menu,i.dataset.menuShow,i.checked)));
 // Redrawing must not lose the keyboard focus; at the end of the list it moves to the other arrow.
 if(kept){const id=kept.menuUp||kept.menuDown||kept.menuShow,find=key=>box.querySelector(`[data-menu-${key}="${id}"]:not(:disabled)`);if(id)(kept.menuUp?find('up')||find('down'):kept.menuDown?find('down')||find('up'):find('show'))?.focus();}
 let dragged=null;const clear=()=>box.querySelectorAll('.menu-before,.menu-after').forEach(r=>r.classList.remove('menu-before','menu-after'));
 const below=(row,e)=>{const r=row.getBoundingClientRect();return e.clientY>r.top+r.height/2;};
 box.querySelectorAll('[data-menu-item]').forEach(row=>{
  row.ondragstart=e=>{dragged=row.dataset.menuItem;e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('text/plain',dragged);};
  row.ondragover=e=>{if(!dragged)return;e.preventDefault();clear();if(row.dataset.menuItem!==dragged)row.classList.add(below(row,e)?'menu-after':'menu-before');};
  row.ondrop=e=>{if(!dragged)return;e.preventDefault();const id=dragged,target=row.dataset.menuItem;dragged=null;clear();if(id===target)return;const order=menu.order.filter(x=>x!==id),next=move(menu,id,order.indexOf(target)+(below(row,e)?1:0));if(next.order.join()!==menu.order.join())change(next);};
  row.ondragend=()=>{dragged=null;clear();};});}
root.menuSettings=()=>settingsSection('menu','Menu',null,'<p class="hint">Choose which pages the left menu shows and in which order. Drag an item, or use the arrows. Changes apply at once and are saved in this catalog, so they hold for every browser. Hidden pages keep working, and links to them still open them.</p><ul id="menu-items" class="menu-items"></ul><button type="button" id="menu-reset">Reset menu</button>');
root.bindMenuSettings=()=>{draw();document.querySelector('#menu-reset').onclick=()=>change(arrange(defaults,null));};
})(typeof window!=='undefined'?window:this);
