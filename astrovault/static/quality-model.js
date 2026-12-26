(function(root){
'use strict';
const DEFAULTS={hfr:'min',guiding_rms:'max',fwhm:'min',stars:'max',eccentricity:'min',trail:'max'};
const UNITS={hfr:'as recorded',guiding_rms:'as recorded',fwhm:'as recorded',stars:'count',eccentricity:'dimensionless',trail:'0–10'};
function unit(f,key){return f.metric_meta?.[key]?.unit||UNITS[key];}
function classify(frame,rules){const applicable=rules.filter(r=>r.filter===(frame.filter||'Unknown filter')),reasons=[],missing=[];for(const metric of [...new Set(applicable.map(r=>r.metric))].sort()){const rule=applicable.find(r=>r.metric===metric&&r.unit===unit(frame,metric)),value=frame[metric];if(!rule||typeof value!=='number'||!Number.isFinite(value)){missing.push(metric);continue;}if((rule.direction==='min'&&value<rule.value)||(rule.direction==='max'&&value>rule.value))reasons.push(metric);}return {status:reasons.length?'rejected':missing.length?'unmeasured':'accepted',reasons,missing,reviewed:!!applicable.length};}
// Same order as selection.decide on the server: thresholds, then the statistical proposal, then the user's explicit choice.
function decide(frame,rules,options={}){const decision=classify(frame,rules),suggested=options.proposal?.[String(frame.id)];decision.proposal=suggested?.status==='exclude'?suggested.reasons:[];if(decision.proposal.length&&decision.status!=='rejected')decision.status='rejected';const choice=options.overrides?.get(frame.id);if(choice){decision.override=choice;decision.status=choice==='include'?'accepted':'rejected';}return decision;}
function evaluate(frames,rules,options={}){const decisions=new Map(frames.map(f=>[f.id,decide(f,rules,options)])),rejected=new Set(frames.filter(f=>decisions.get(f.id).status==='rejected').map(f=>f.id));return {decisions,rejected};}
const api={DEFAULTS,unit,classify,decide,evaluate};if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.AstroQuality=api;
})(typeof window!=='undefined'?window:this);
