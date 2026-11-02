/* Stable identities for a browser-local statistics set; no database row index assumptions. */
(function(root){
'use strict';
function key(session){return JSON.stringify([session.target,session.night,session.train_key]);}
function members(sessions,keys){return sessions.filter(s=>keys.has(key(s)));}
function reconcile(sessions,keys){const valid=new Set(sessions.map(key));for(const value of keys)if(!valid.has(value))keys.delete(value);}
function matches(session,filters){const query=(filters.q||'').toLowerCase();return (!filters.target||session.target===filters.target)&&(!query||(session.target+' '+session.train).toLowerCase().includes(query))&&(!filters.from||session.night>=filters.from)&&(!filters.to||session.night<=filters.to);}
function campaignMembers(sessions,campaign){const ids=new Set(campaign?.frame_ids||[]);return sessions.filter(s=>s.frame_ids.some(id=>ids.has(id)));}
const api={key,members,reconcile,matches,campaignMembers};
if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.AstroSessions=api;
})(typeof window!=='undefined'?window:this);
