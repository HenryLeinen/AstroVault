(function(root){
'use strict';
const DEFAULTS={hfr:'min',guiding_rms:'max',fwhm:'min',stars:'max',eccentricity:'min'};
const UNITS={hfr:'as recorded',guiding_rms:'as recorded',fwhm:'as recorded',stars:'count',eccentricity:'dimensionless'};
function unit(f,key){return f.metric_meta?.[key]?.unit||UNITS[key];}
function classify(frame,rules){const applicable=rules.filter(r=>r.filter===(frame.filter||'Unknown filter')),reasons=[],missing=[];for(const metric of [...new Set(applicable.map(r=>r.metric))].sort()){const rule=applicable.find(r=>r.metric===metric&&r.unit===unit(frame,metric)),value=frame[metric];if(!rule||typeof value!=='number'||!Number.isFinite(value)){missing.push(metric);continue;}if((rule.direction==='min'&&value<rule.value)||(rule.direction==='max'&&value>rule.value))reasons.push(metric);}return {status:reasons.length?'rejected':missing.length?'unmeasured':'accepted',reasons,missing,reviewed:!!applicable.length};}
function evaluate(frames,rules){const decisions=new Map(frames.map(f=>[f.id,classify(f,rules)])),rejected=new Set(frames.filter(f=>decisions.get(f.id).status==='rejected').map(f=>f.id));return {decisions,rejected};}
const api={DEFAULTS,unit,classify,evaluate};if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.AstroQuality=api;
})(typeof window!=='undefined'?window:this);
