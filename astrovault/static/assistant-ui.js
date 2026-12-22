'use strict';
// Chat drawer for the local AI assistant (Ollama). Conversations, including the lookups behind each
// answer, are stored by the server so follow-up questions and reloads keep their context.
const ASSISTANT_KEY='astrovault-assistant-conversation';
const assistantState={messages:[],frameId:null,busy:false,status:null,conversationId:null,conversations:[],memory:null};
try{assistantState.conversationId=localStorage.getItem(ASSISTANT_KEY);}catch(e){}
const assistantToolLabels={archive_overview:'Reading archive totals',list_targets:'Looking up targets',list_sessions:'Looking up sessions',find_frames:'Searching frames',frame_details:'Reading frame details',assess_session:'Checking session statistics',session_contents:'Reading session contents',look_at_frame:'Looking at the image'};

function assistantMarkdown(text){
  const inline=s=>esc(s).replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>').replace(/`([^`]+)`/g,'<code>$1</code>').replace(/#(\d{1,9})\b/g,'<button class="link" data-assistant-frame="$1">#$1</button>');
  const lines=text.split('\n'),out=[];let list=null,table=null;
  const flush=()=>{if(list){out.push('<ul>'+list.map(i=>'<li>'+inline(i)+'</li>').join('')+'</ul>');list=null;}if(table){const rows=table.filter(r=>!/^\s*\|?[\s:|-]+\|?\s*$/.test(r)).map(r=>r.replace(/^\s*\||\|\s*$/g,'').split('|').map(c=>c.trim()));out.push('<table>'+rows.map((r,i)=>'<tr>'+r.map(c=>i?`<td>${inline(c)}</td>`:`<th>${inline(c)}</th>`).join('')+'</tr>').join('')+'</table>');table=null;}};
  for(const line of lines){
    const bullet=line.match(/^\s*(?:[-*•]|\d+\.)\s+(.*)$/);
    if(/^\s*\|.*\|\s*$/.test(line)){if(list)flush();(table??=[]).push(line);continue;}
    if(bullet){if(table)flush();(list??=[]).push(bullet[1]);continue;}
    flush();
    const heading=line.match(/^#{1,4}\s+(.*)$/);
    if(heading)out.push('<p><strong>'+inline(heading[1])+'</strong></p>');else if(line.trim())out.push('<p>'+inline(line)+'</p>');
  }
  flush();return out.join('');
}

function assistantFrameLabel(id){const f=db?.frames?.find(x=>x.id===id);return f?`${f.target||'Unknown target'} · ${f.filter||'no filter'} · ${f.night||''} · #${id}`:'#'+id;}

function assistantStepLabel(step){if(typeof step==='string')return step;const args=Object.entries(step.args||{});return (assistantToolLabels[step.name]||step.name)+(args.length?' ('+args.map(([k,v])=>k+': '+v).join(', ')+')':'');}
function assistantRemember(id){assistantState.conversationId=id;try{id?localStorage.setItem(ASSISTANT_KEY,id):localStorage.removeItem(ASSISTANT_KEY);}catch(e){}}

function drawAssistant(){
  const panel=$('#assistant');if(!panel)return;const s=assistantState;
  const available=s.status?.available;
  panel.querySelector('.assistant-model').textContent=s.status?(available?s.status.model+' · local'+(s.memory?.used?` · memory ${Math.min(100,Math.round(100*s.memory.used/s.memory.size))} % used`:''):'not available'):'checking…';
  const chats=panel.querySelector('#assistant-chats');chats.innerHTML=`<option value="">${s.conversationId?'Earlier chats…':'New conversation'}</option>`+s.conversations.map(c=>`<option value="${esc(c.id)}" ${c.id===s.conversationId?'selected':''}>${esc(c.title)} · ${esc((c.updated||'').slice(0,10))}</option>`).join('');chats.disabled=s.busy;
  panel.querySelector('#assistant-delete').hidden=!s.conversationId;
  panel.querySelector('.assistant-context').innerHTML=s.frameId?`<span class="assistant-chip">About: ${esc(assistantFrameLabel(s.frameId))} <button class="link" id="assistant-clear-context" aria-label="Stop referring to this image">×</button></span>`:'';
  const log=panel.querySelector('.assistant-log');
  log.innerHTML=(s.status&&!available?`<div class="assistant-msg assistant-error"><p>${esc(s.status.error||'The assistant is not available.')}</p><p class="hint">The assistant uses Ollama on this computer. Set ASTROVAULT_OLLAMA_URL or ASTROVAULT_AI_MODEL before starting AstroVault to use another server or model.</p><button id="assistant-retry">Check again</button></div>`:'')
    +(s.messages.length?'':`<div class="assistant-msg assistant-hint"><p>Ask about your archive or an image, for example:</p><ul>${['How many hours do I have on M 31, per filter?','Which nights had the best seeing this year?','Check the NGC 2841 session of 2025-04-01 for bad frames.','Open an image and ask: what do you see, is it usable?'].map(q=>`<li><button class="link" data-assistant-example>${esc(q)}</button></li>`).join('')}</ul><p class="hint">Runs on your local model; nothing leaves this computer. It can read the catalog and look at previews but never changes anything. Answers can be wrong — check numbers that matter.</p></div>`)
    +s.messages.map(m=>`<div class="assistant-msg assistant-${m.role}">${m.role==='user'?'<p>'+esc(m.content).replace(/\n/g,'<br>')+'</p>':assistantMarkdown(m.content)}${(m.steps||[]).length?`<details class="assistant-steps"><summary>${m.steps.length} lookup${m.steps.length===1?'':'s'}</summary><ul>${m.steps.map(x=>'<li>'+esc(assistantStepLabel(x))+'</li>').join('')}</ul></details>`:''}${(m.frames||[]).map(id=>`<button class="assistant-thumb" data-assistant-frame="${id}" aria-label="Open frame ${id}"><img src="/api/thumbnail?id=${id}&size=384" alt="Preview of frame ${id}" loading="lazy"></button>`).join('')}</div>`).join('');
  log.scrollTop=log.scrollHeight;
  panel.querySelector('#assistant-send').disabled=s.busy||!available;
  bindAssistantLinks(panel);
}

function bindAssistantLinks(panel){
  panel.querySelectorAll('[data-assistant-frame]').forEach(b=>b.onclick=()=>{const id=Number(b.dataset.assistantFrame);if(!db.frames.some(f=>f.id===id))return notice('Frame #'+id+' is not in the loaded catalog.');galleryMatches=[];showViewer(id);});
  panel.querySelectorAll('[data-assistant-example]').forEach(b=>b.onclick=()=>{$('#assistant-input').value=b.textContent;$('#assistant-input').focus();});
  const clear=panel.querySelector('#assistant-clear-context');if(clear)clear.onclick=()=>{assistantState.frameId=null;drawAssistant();};
  const retry=panel.querySelector('#assistant-retry');if(retry)retry.onclick=()=>checkAssistant();
}

async function loadAssistantChats(){try{assistantState.conversations=(await api('assistant-conversations')).conversations;}catch(e){assistantState.conversations=[];}drawAssistant();}
async function openAssistantChat(id){
  const s=assistantState;if(s.busy)return;
  if(!id){assistantRemember(null);s.messages=[];s.memory=null;return drawAssistant();}
  try{const chat=await api('assistant-conversation?'+new URLSearchParams({id}));assistantRemember(chat.id);s.messages=chat.messages;s.memory=null;}
  catch(error){assistantRemember(null);s.messages=[];notice(error.message);}
  drawAssistant();
}
async function checkAssistant(){try{assistantState.status=await api('assistant-status');}catch(error){assistantState.status={available:false,error:error.message};}drawAssistant();}

function openAssistant(frameId){
  const panel=$('#assistant');panel.hidden=false;$('#assistant-toggle').setAttribute('aria-expanded','true');
  if(frameId!==undefined)assistantState.frameId=frameId;
  if(!assistantState.status||!assistantState.status.available)checkAssistant();else drawAssistant();
  loadAssistantChats();if(assistantState.conversationId&&!assistantState.messages.length&&!assistantState.busy)openAssistantChat(assistantState.conversationId);
  $('#assistant-input').focus();
}

async function sendAssistant(question){
  const s=assistantState;if(s.busy||!question.trim())return;
  s.messages.push({role:'user',content:question.trim()});
  const reply={role:'assistant',content:'',steps:[],frames:[]};s.messages.push(reply);s.busy=true;drawAssistant();
  const status=$('#assistant-status');status.textContent='Thinking…';
  try{
    const response=await fetch('/api/assistant',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({conversation_id:s.conversationId,question:question.trim(),context:s.frameId?{frame_id:s.frameId}:null})});
    if(!response.ok){const body=await response.json().catch(()=>({}));throw Error(body.error||response.statusText);}
    const reader=response.body.getReader(),decoder=new TextDecoder();let buffer='',done=false;
    while(!done){
      const chunk=await reader.read();if(chunk.done)break;buffer+=decoder.decode(chunk.value,{stream:true});
      let index;while((index=buffer.indexOf('\n'))>=0){
        const line=buffer.slice(0,index);buffer=buffer.slice(index+1);if(!line.trim())continue;const event=JSON.parse(line);
        if(event.type==='conversation'){if(event.id!==s.conversationId){assistantRemember(event.id);s.conversations=[{id:event.id,title:event.title,updated:new Date().toISOString()},...s.conversations.filter(c=>c.id!==event.id)];}}
        else if(event.type==='status')status.textContent=event.text;
        else if(event.type==='tool'){const step={name:event.name,args:event.args};reply.steps.push(step);status.textContent=assistantStepLabel(step)+'…';drawAssistant();}
        else if(event.type==='image'){reply.frames.push(event.frame_id);drawAssistant();}
        else if(event.type==='delta'){reply.content+=event.text;status.textContent='Writing…';drawAssistant();}
        else if(event.type==='answer'){reply.content=event.text;s.memory=event.memory||null;s.frameId=null;done=true;}
        else if(event.type==='error')throw Error(event.text);
      }
    }
    if(!reply.content)throw Error('The connection ended before an answer arrived.');
    status.textContent='';
  }catch(error){reply.content='⚠ '+error.message+' (this question was not saved)';reply.failed=true;status.textContent='';}
  finally{
    // The server saves only completed turns, so a failed question is shown here but not remembered.
    s.busy=false;drawAssistant();
  }
}

function setupAssistant(){
  document.body.insertAdjacentHTML('beforeend',`<button id="assistant-toggle" aria-controls="assistant" aria-expanded="false" title="Ask the AI assistant about your images">✦ Ask AI</button><section id="assistant" hidden aria-label="AI assistant"><div class="assistant-head"><div><strong>Assistant</strong> <span class="assistant-model hint"></span></div><div><select id="assistant-chats" aria-label="Open an earlier conversation"></select><button id="assistant-delete" title="Delete this conversation" hidden>Delete</button><button id="assistant-new" title="Start a new conversation">New chat</button><button id="assistant-close" aria-label="Close assistant">×</button></div></div><div class="assistant-context"></div><div class="assistant-log" aria-live="polite"></div><p id="assistant-status" class="hint" role="status"></p><form id="assistant-form"><textarea id="assistant-input" rows="2" maxlength="8000" placeholder="Ask about your targets, nights or an image…" aria-label="Question for the assistant"></textarea><button id="assistant-send" class="primary">Send</button></form></section>`);
  $('#assistant-toggle').onclick=()=>$('#assistant').hidden?openAssistant():($('#assistant').hidden=true,$('#assistant-toggle').setAttribute('aria-expanded','false'));
  $('#assistant-close').onclick=()=>{$('#assistant').hidden=true;$('#assistant-toggle').setAttribute('aria-expanded','false');$('#assistant-toggle').focus();};
  $('#assistant-new').onclick=()=>{if(assistantState.busy)return;assistantState.frameId=null;openAssistantChat(null);};
  $('#assistant-chats').onchange=e=>openAssistantChat(e.target.value);
  $('#assistant-delete').onclick=()=>guard(async()=>{const s=assistantState;if(s.busy||!s.conversationId||!confirm('Delete this conversation?'))return;await api('assistant-delete',{id:s.conversationId});s.conversations=s.conversations.filter(c=>c.id!==s.conversationId);openAssistantChat(null);});
  $('#assistant-form').onsubmit=e=>{e.preventDefault();const input=$('#assistant-input'),q=input.value;if(!q.trim()||assistantState.busy)return;input.value='';sendAssistant(q.replace(/^\s+|\s+$/g,''));};
  $('#assistant-input').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();$('#assistant-form').requestSubmit();}};
  // "Ask AI" in the image viewer: the viewer is modal, so close it and continue in the drawer.
  document.addEventListener('click',e=>{if(e.target.closest('#ask-viewer')&&viewerId!=null){const id=viewerId;$('#viewer').close();openAssistant(id);}});
}
if(typeof module!=='undefined'&&module.exports)module.exports={assistantMarkdown,assistantStepLabel};
else document.addEventListener('DOMContentLoaded',setupAssistant);
