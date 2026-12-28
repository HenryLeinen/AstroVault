'use strict';
// Sessions & campaigns: which sessions still need stacking, one row per target. The rules are in stack_status.py.
const stackList={filter:'open',sort:'hours',all:false,opened:new Set()},STACK_ROWS=10;
function stackSummary(){const open=db.sessions.filter(s=>AstroContents.stackMatches(s,'open'));
 return open.length?tag(`${open.length.toLocaleString()} session${open.length===1?'':'s'} to stack · ${hours(AstroContents.stackSeconds(open))} h`,'amber'):tag('Nothing to stack','green');}
function stackSection(){return settingsSection('stack-status','Stacking status',`<span id="stack-summary">${stackSummary()}</span>`,`<p class="hint">Sessions of one target are listed together, because you normally stack all its nights. A stack counts as proven when a WBPP log or your own assignment names its lights, and as possible when only target, filter and night match. Your images are never changed.</p><div class="toolbar"><label>Show <select id="stack-filter"></select></label><label>Order <select id="stack-sort"><option value="hours">Most hours first</option><option value="date">Newest first</option><option value="name">Target name</option></select></label></div><div id="stack-list"></div>`);}
function stackFilterTags(filters){return Object.entries(filters).map(([name,found])=>`<span class="tag ${AstroContents.stackEvidence(found).tone}" title="${esc(AstroContents.stackEvidence(found).label)}">${esc(name)}</span>`).join(' ');}
function stackButtons(refs,decided){const list=esc(refs.join(' '));
 return decided?`<button data-stack-decide="" data-stack-refs="${list}">Undo decision</button>`:`<button data-stack-decide="stacked" data-stack-refs="${list}">Already stacked</button> <button data-stack-decide="skip" data-stack-refs="${list}">Won’t stack</button>`;}
function stackRow(g){
 const refs=g.sessions.map(AstroArchive.sessionRef),open=stackList.opened.has(g.target),decided=g.sessions.every(s=>['marked','skipped'].includes(s.stacking.state)),proven=g.sessions.every(s=>s.stacking.state==='stacked');
 const processed=db.targets.find(t=>t.name===g.target)?.processed_count||0,n=g.sessions.length;
 const states=[...new Set(g.sessions.map(s=>s.stacking.state))].map(k=>tag(AstroContents.stackState(k).label,AstroContents.stackState(k).tone)).join(' ');
 const note=[g.elsewhere?'Other sessions of this target are stacked':'',processed?`${processed} processed image${processed===1?'':'s'}`:''].filter(Boolean).join(' · ');
 const row=tr([`<strong>${esc(g.target)}</strong>${note?`<br><span class="muted">${esc(note)}</span>`:''}`,`<button class="link" data-stack-open="${esc(g.target)}" aria-expanded="${open}">${n} session${n===1?'':'s'} ${open?'▾':'▸'}</button><br><span class="muted">${esc(g.first)}${g.last!==g.first?' → '+esc(g.last):''}</span>`,`${hours(g.seconds)} h`,stackFilterTags(g.filters),states,proven?'':stackButtons(refs,decided)]);
 return row+(open?g.sessions.map(s=>{const ref=AstroArchive.sessionRef(s),k=s.stacking.state;return tr(['',`${esc(s.night)}<br><span class="muted">${esc(s.train)} · ${s.count} lights</span>`,`${hours(AstroContents.stackSeconds([s]))} h`,stackFilterTags(s.stacking.filters),tag(AstroContents.stackState(k).label,AstroContents.stackState(k).tone),`<button data-stack-graphs="${esc(ref)}">Graphs</button> <button data-session-contents="${esc(ref)}">Contents</button>${k==='stacked'?'':' '+stackButtons([ref],['marked','skipped'].includes(k))}`]).replace('<tr>','<tr class="stack-night">');}).join(''):'');
}
function drawStackList(){
 const box=$('#stack-list');if(!box)return;
 $('#stack-summary').innerHTML=stackSummary();
 $('#stack-filter').innerHTML=AstroContents.STACK_FILTERS.map(([key,label])=>`<option value="${key}" ${stackList.filter===key?'selected':''}>${esc(label)} (${db.sessions.filter(s=>AstroContents.stackMatches(s,key)).length})</option>`).join('');
 $('#stack-sort').value=stackList.sort;
 $('#stack-filter').onchange=e=>{stackList.filter=e.target.value;stackList.all=false;drawStackList();};
 $('#stack-sort').onchange=e=>{stackList.sort=e.target.value;drawStackList();};
 const groups=AstroContents.stackGroups(db.sessions,stackList.filter,stackList.sort),shown=stackList.all?groups:groups.slice(0,STACK_ROWS);
 box.innerHTML=groups.length?table(['Target','Sessions',['open','none','partial'].includes(stackList.filter)?'To stack':'Integration','Filters','Status',''],shown.map(stackRow))+(groups.length>STACK_ROWS?`<button id="stack-more">${stackList.all?'Show fewer':`Show all ${groups.length} targets`}</button>`:''):`<p class="hint">${stackList.filter==='open'?'Every session is stacked or decided.':'No sessions with this status.'}</p>`;
 if($('#stack-more'))$('#stack-more').onclick=()=>{stackList.all=!stackList.all;drawStackList();};
}
document.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;
 if(b.dataset.stackOpen!==undefined){const t=b.dataset.stackOpen;if(!stackList.opened.delete(t))stackList.opened.add(t);drawStackList();}
 if(b.dataset.stackGraphs){const i=db.sessions.findIndex(s=>AstroArchive.sessionRef(s)===b.dataset.stackGraphs);if(i>=0)openStatistics('session:'+i);}
 if(b.dataset.stackDecide!==undefined)guard(async()=>{const refs=b.dataset.stackRefs.split(' '),decision=b.dataset.stackDecide||null;b.disabled=true;
  try{const {states}=(await api('session-stacking',{sessions:refs,decision})).result;
   for(const s of db.sessions){const next=states[AstroArchive.sessionRef(s)];if(next)s.stacking.state=next;}
   drawStackList();const n=refs.length,what=`${n} session${n===1?'':'s'}`;
   notice(decision?`${what} marked as “${AstroContents.stackState(decision==='skip'?'skipped':'marked').label}”. To undo this, choose that status under Show.`:`Decision removed for ${what}.`);
  }finally{b.disabled=false;}});
});
