'use strict';
// Sessions & campaigns: calibration, stacks, processed results and WBPP evidence.
const contentsState={attention:false};
function contentBadges(list){return list.map(b=>tag(b.label,b.tone)).join(' ');}
function sessionContentsCell(s){const a=s.association;return a?`<div class="content-badges">${contentBadges(AstroContents.badges(a))}</div><button data-session-contents="${esc(a.ref)}">Contents</button>`:'—';}
function sessionByRef(ref){return db.sessions.find(s=>AstroArchive.sessionRef(s)===ref);}
function warningList(items){return items&&items.length?`<ul class="content-warnings">${items.map(w=>`<li>${tag('!','amber')} ${esc(w)}</li>`).join('')}</ul>`:'<p class="hint">No open questions for this selection.</p>';}
function candidateRow(c){return `<div class="candidate"><strong>${esc(c.name)}</strong>${c.count>1?` · ${c.count} frames`:''} · ${esc(c.stage)}${c.night?' · '+esc(c.night):''}${c.reason?` <span class="muted">(${esc(c.reason)})</span>`:''}<p class="path">${esc(c.folder)}</p></div>`;}
function calibrationTable(rows){
  if(!rows.length)return '<p class="hint">No dated raw lights to calibrate.</p>';
  return table(['Type','For','Status','Selected','Evidence / alternatives'],rows.map(c=>{const l=AstroContents.level(c.status);
    const alternatives=c.alternatives.length?`<details><summary>${c.status==='ambiguous'?`${c.equal_count} equally ranked candidates`:`${c.candidate_count-1} other compatible`}${c.alternatives.length<(c.candidate_count-(c.status==='ambiguous'?0:1))?` (showing ${c.alternatives.length})`:''}</summary>${c.alternatives.map(candidateRow).join('')}</details>`:'';
    return tr([esc(c.kind)+(c.required?'':' <span class="muted">(optional)</span>'),esc(c.label),tag(l.label,l.tone),c.chosen.length?c.chosen.map(candidateRow).join(''):'—',
      `<span class="hint">${esc(c.evidence)}${c.unknown&&c.unknown.length?'<br>Unverified: '+esc(c.unknown.join(', ')):''}</span>${alternatives}`]);}));
}
function stackTable(stacks){
  if(!stacks.length)return '<p class="hint">No stacked light (master light) is associated yet.</p>';
  return table(['Stacked image','Filter','Frames','Real integration','Evidence'],stacks.map(s=>tr([
    `<button class="link" data-content-frame="${s.id}">${esc(s.name||s.image_name)}</button><p class="path">${esc(s.path)}</p>`,esc(s.filter),
    `${s.input_count||'—'}${s.session_inputs?` <span class="muted">(${s.session_inputs} from this session)</span>`:''}${s.ncombine?`<br><span class="muted">NCOMBINE ${s.ncombine}</span>`:''}`,
    `<strong>${AstroContents.duration(s.integration_seconds)}</strong><br><span class="muted">${esc(AstroContents.integrationNote(s))}</span>`,
    `${tag(s.level==='documented'?'Documented':'Suggested',s.level==='documented'?'green':'')} <span class="hint">${esc(s.evidence||'Target, filter and night match only')}${s.nights&&s.nights.length?' · nights '+esc(s.nights.join(', ')):''}</span>${(s.warnings||[]).map(w=>`<p class="hint">${tag('!','amber')} ${esc(w)}</p>`).join('')}`])));
}
function processedList(confirmed,target){
  const rows=[...confirmed,...target];
  if(!rows.length)return '<p class="hint">No processed image found for this target.</p>';
  return table(['Image','Format','Association'],rows.map(p=>tr([`<button class="link" data-content-frame="${p.id}">${esc(p.path.split(/[\\/]/).pop())}</button><p class="path">${esc(p.path)}</p>`,esc(p.format),
    p.level==='confirmed'?tag('Confirmed lineage','green'):`${tag('Same target','')} <span class="hint">${esc(p.association||'')}</span>`])));
}
function logList(logs){return logs.length?logs.map(p=>`<p class="path">▸ ${esc(p)}</p>`).join(''):'<p class="hint">No WBPP log references these frames.</p>';}
function openContents(scope){
  let title,body;
  if(scope.session){
    const s=sessionByRef(scope.session);if(!s)return;const a=s.association;
    title=`${esc(s.target)} · ${esc(s.night)}`;
    body=`<p class="hint">${esc(s.train)} · ${s.count} raw lights · ${hours(s.exposure)} h acquired${a.stacked_integration_seconds!=null?` · ${AstroContents.duration(a.stacked_integration_seconds)} of it in stacks (${a.stacked_frames} frames)`:''}${s.guiding?.length?`<br>Guiding: ${esc(s.guiding.join(', '))}`:''}</p>
      <div class="content-badges">${contentBadges(AstroContents.badges(a))}</div>
      ${a.target_candidates&&a.target_candidates.length?`<p class="hint">Coordinate candidates: ${a.target_candidates.map(c=>`${esc(c.target)} (${Number(c.separation).toFixed(2)}°)`).join(', ')}</p>`:''}
      <h3>Open questions</h3>${warningList(a.warnings)}
      <h3>Calibration</h3>${calibrationTable(a.calibration)}
      <h3>Stacked images</h3>${stackTable(a.stacks)}
      <h3>Processed images</h3>${processedList(a.processed,a.target_processed)}
      <h3>WBPP logs</h3>${logList(a.logs)}
      <p class="hint">Automatic matches and suggestions are not stored. Confirm them with “Assign processing & calibration” to record relationships.</p>
      <div class="row"><button data-content-assign="${esc(a.ref)}">Assign processing & calibration</button><button data-content-files="${esc(a.ref)}">Folders & files</button></div>`;
  }else{
    const c=db.campaigns[scope.campaign];if(!c)return;const a=c.association,members=AstroSessions.campaignMembers(db.sessions,c);
    title=`${esc(c.target)} · ${esc(c.first)} → ${esc(c.last)}`;
    body=`<p class="hint">${c.sessions} sessions · ${hours(c.exposure)} h acquired${a.stacked_integration_seconds!=null?` · ${AstroContents.duration(a.stacked_integration_seconds)} of it in stacks (${a.stacked_frames} frames)`:''}</p>
      <div class="content-badges">${contentBadges(AstroContents.campaignBadges(a))}</div>
      <h3>Open questions</h3>${warningList(a.warnings)}
      <h3>Sessions</h3>${table(['Night','Optical train','Calibration','Notes',''],members.map(s=>{const l=AstroContents.level(s.association.calibration_status);return tr([esc(s.night),sessionTrainCell(s),tag(l.label,l.tone),esc(s.association.warnings.join(' · ')||'—'),`<button data-session-contents="${esc(s.association.ref)}">Contents</button>`]);}))}
      <h3>Stacked images</h3>${stackTable(a.stacks)}
      <h3>Processed images</h3>${processedList(a.processed.filter(p=>p.level==='confirmed'),a.processed.filter(p=>p.level!=='confirmed'))}
      <h3>WBPP logs</h3>${logList(a.logs)}`;
  }
  const dialog=$('#session-contents');
  $('#session-contents-body').innerHTML=`<div class="viewer-head"><h2>${title}</h2><button id="close-session-contents" aria-label="Close contents">×</button></div>${body}`;
  $('#close-session-contents').onclick=()=>dialog.close();
  if(!dialog.open)dialog.showModal();
}
document.addEventListener('click',e=>{const b=e.target.closest('button');if(!b)return;
  if(b.dataset.sessionContents)openContents({session:b.dataset.sessionContents});
  if(b.dataset.contentFrame)guard(()=>details(Number(b.dataset.contentFrame)));
  if(b.dataset.contentAssign){$('#session-contents').close();openProcessing({sessions:[b.dataset.contentAssign]});}
  if(b.dataset.contentFiles)guard(()=>openFiles({session:b.dataset.contentFiles}));
});
// A work list for the whole archive, so it starts closed; the browser remembers what you open, as for the sections in Settings.
function contentsOverview(){const open=db.sessions.filter(s=>AstroContents.needsAttention(s.association)).length;
 return settingsSection('session-contents','Session contents',open?tag(`${open.toLocaleString()} with open questions`,'amber'):tag('No open questions','green'),`<label class="row"><input type="checkbox" id="contents-attention" ${contentsState.attention?'checked':''}> Only sessions with open questions</label><p class="hint">Calibration, stacks and processed images detected for each session. Green: confirmed or documented by a WBPP log. Amber: needs your decision. Red: missing.</p><div id="session-overview-table"></div>`);}
function renderContentsOverview(sessions){
  const destination=$('#session-overview-table');if(!destination)return;
  $('#contents-attention').onchange=e=>{contentsState.attention=e.target.checked;renderContentsOverview(sessions);};
  const rows=sessions.filter(s=>!contentsState.attention||AstroContents.needsAttention(s.association));
  destination.innerHTML=rows.length?table(['Target / observing night','Optical train','Integration','Contents','Open questions'],rows.map(s=>tr([`<strong>${esc(s.target)}</strong><br><span class="muted">${esc(s.night)}</span>`,sessionTrainCell(s),`${hours(s.exposure)} h`,sessionContentsCell(s),esc((s.association?.warnings||[]).join(' · ')||'—')]))):'<p class="hint">No sessions match.</p>';
}
function stackDetails(s){return `<h3>Stack contents</h3><p><strong>${AstroContents.duration(s.integration_seconds)}</strong> real integration · ${esc(AstroContents.integrationNote(s))}</p><p class="hint">${esc(s.integration_method)}${s.ncombine?` · NCOMBINE ${s.ncombine}`:''}${s.evidence?' · evidence: '+esc(s.evidence):''}${s.nights.length?' · nights '+esc(s.nights.join(', ')):''}</p>${s.warnings.map(w=>`<p class="hint">${tag('!','amber')} ${esc(w)}</p>`).join('')}${s.logs.map(p=>`<p class="path">▸ ${esc(p)}</p>`).join('')}`;}
