/* Small dependency-free SVG charts and pure aggregation helpers. */
(function(root){
'use strict';
const METRICS={hfr:{label:'HFR',unit:'as recorded'},guiding_rms:{label:'Guiding RMS',unit:'as recorded'},temperature:{label:'Sensor temperature',unit:'°C'},fwhm:{label:'FWHM',unit:'as recorded'},eccentricity:{label:'Eccentricity',unit:'dimensionless'},stars:{label:'Detected stars',unit:'count'},trail:{label:'Trails',unit:'0–10'}};
// Measured from the pixels on the Best stack page; recorded metrics above come from headers and exports.
const MEASURED={transparency:{label:'Transparency',unit:'1 = clearest'},noise:{label:'Sky noise',unit:'16-bit levels'},background:{label:'Sky background',unit:'16-bit levels'},gradient:{label:'Background gradient',unit:'16-bit levels'},flux:{label:'Star flux (median)',unit:'16-bit levels'}};
const ALL={...METRICS,...MEASURED},label=key=>ALL[key].label;
// A filter has the same color everywhere, whatever the camera or capture program calls it.
const FILTERS={l:/^(l|lum|luminance|uv|uvir)$/,r:/^(r|red)$/,g:/^(g|green)$/,b:/^(b|blue)$/,ha:/^(ha|h|halpha|hα)$/,oiii:/^(oiii|o3|o)$/,sii:/^(sii|s2|s)$/};
function filterKind(name){const text=String(name??'').toLowerCase().trim(),words=text.split(/[^a-z0-9α]+/).filter(Boolean);
    if(!words.length||/^(no[ _-]?filter|none|clear|empty|unknown)/.test(text))return 'none';
    const lines=['ha','oiii','sii'].filter(k=>words.some(w=>w.length>1&&FILTERS[k].test(w)));
    if(lines.length>1||/extreme|enhance|ultimate|dual|duo/.test(text))return 'duo';
    if(/^h[ -]alpha/.test(text))return 'ha';
    return Object.keys(FILTERS).find(k=>FILTERS[k].test(words[0]))||lines[0]||'other';}
const filterColor=name=>`var(--filter-${filterKind(name)})`;
// Further series with the same filter color, such as another optical train, are drawn as rings.
function seriesStyle(frames){const seen=new Map();return new Map(frames.map(f=>{const color=filterColor(f.filter),n=seen.get(color)||0;seen.set(color,n+1);return [seriesKey(f),{color,ring:n>0,dash:n>1}];}));}
const escape=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const finite=value=>typeof value==='number'&&Number.isFinite(value);
const format=value=>!finite(value)?'—':Math.abs(value)>=1000?value.toLocaleString('en-US',{maximumFractionDigits:0}):Number(value.toPrecision(4)).toString();
function summary(rows,key){let values=rows.map(r=>r[key]).filter(finite).sort((a,b)=>a-b),n=values.length;if(!n)return null;return {min:values[0],max:values[n-1],median:n%2?values[(n-1)/2]:(values[n/2-1]+values[n/2])/2,count:n};}
function rawFrames(frames,ids){let allowed=new Set(ids);return frames.filter(f=>allowed.has(f.id)&&f.present&&!f.scan_error&&f.stage==='RAW'&&f.kind==='LIGHT');}
function trainKey(frame){return frame.train_id!=null?'id:'+frame.train_id:'inferred:'+JSON.stringify([frame.telescope,frame.camera]);}
function trainLabel(frame){return frame.train_name||[frame.telescope||'Unknown telescope',frame.camera||'Unknown camera'].join(' / ');}
function seriesKey(frame){return JSON.stringify([frame.filter||'Unknown filter',trainKey(frame)]);}
function seriesLabel(frame){return `${frame.filter||'Unknown filter'} · ${trainLabel(frame)}`;}
function groups(rows,key){let out=new Map();for(let r of rows){let label=key(r),group=out.get(label)||{label,value:0,known:0,missing:0};if(finite(r.exposure)){group.value+=r.exposure;group.known++;}else group.missing++;out.set(label,group);}return [...out.values()];}
function frameTime(row){if(!row.observed)return NaN;return Date.parse(row.observed);}
/** Meridian flips: the mount changed sides between two lights of one target, night and setup. The time is known to within that gap. */
function flips(frames){const runs=new Map(),found=[];
    for(const f of frames)if(f.pier_side&&f.night&&Number.isFinite(frameTime(f))){const key=JSON.stringify([f.target,f.night,f.camera,trainKey(f)]);runs.has(key)?runs.get(key).push(f):runs.set(key,[f]);}
    for(const run of runs.values()){run.sort((a,b)=>frameTime(a)-frameTime(b));for(let i=1;i<run.length;i++){const a=run[i-1],b=run[i];if(a.pier_side===b.pier_side)continue;const to=frameTime(b),from=Math.min(to,frameTime(a)+(finite(a.exposure)?a.exposure*1000:0));found.push({from,to,time:(from+to)/2,target:a.target,sides:[a.pier_side,b.pier_side]});}}
    return found.sort((a,b)=>a.time-b.time);}
// shown: flips with their horizontal position 'at'; right: the end of the plot.
function flipLines(shown,right,top,bottom){const clock=t=>new Date(t).toISOString().slice(11,16),side={E:'east',W:'west'};
    return shown.map(f=>{const at=f.at,end=at>right-90;return `<g class="chart-flip"><title>${escape(`Meridian flip · ${f.target||'Unknown target'} · between ${clock(f.from)} and ${clock(f.to)} UTC on ${new Date(f.time).toISOString().slice(0,10)} · mount ${side[f.sides[0]]} → ${side[f.sides[1]]} of the pier`)}</title><line class="flip-hit" x1="${at}" x2="${at}" y1="${top}" y2="${bottom}"/><line class="flip-line" x1="${at}" x2="${at}" y1="${top}" y2="${bottom}"/>${shown.length<=3?`<text x="${at+(end?-5:5)}" y="${top-5}" text-anchor="${end?'end':'start'}">Meridian flip</text>`:''}</g>`;}).join('');}
/** The lights in order of time, numbered from 1 whatever the time between them; undated ones come last. nights: where each starts. */
function sequence(rows){const time=r=>{const t=frameTime(r);return Number.isFinite(t)?t:Infinity;},ordered=rows.map(r=>[time(r),r]).sort((a,b)=>a[0]===b[0]?String(a[1].path).localeCompare(String(b[1].path)):a[0]-b[0]),nights=[];
    ordered.forEach(([,r],i)=>{const night=r.night||'Undated';if(nights.at(-1)?.night!==night)nights.push({night,from:i+1,to:i+1});else nights.at(-1).to=i+1;});
    // A flip lies between two numbers; outside the shown lights it has no place.
    const place=t=>{const n=ordered.filter(([at])=>at<t).length;return n&&n<ordered.filter(([at])=>at<Infinity).length?n+.5:null;};
    return {number:new Map(ordered.map(([,r],i)=>[r.id,i+1])),nights,place};}
function numberTicks(n){const raw=n/6,power=10**Math.floor(Math.log10(Math.max(raw,1))),step=Math.max(1,[1,2,5,10].map(k=>k*power).find(s=>s>=raw)||1),ticks=[1];for(let t=step;t<=n;t+=step)if(t>1)ticks.push(t);return ticks;}
function timeLabel(t,span){let iso=new Date(t).toISOString();return span>=86400000?iso.slice(5,10)+' '+iso.slice(11,16):iso.slice(11,19);}
function metricUnit(row,key){return row.metric_meta?.[key]?.unit||ALL[key].unit;}
function metricUnitLabel(rows,key){const units=[...new Set(rows.filter(r=>finite(r[key])).map(r=>metricUnit(r,key)))];return units.length===1?units[0]:units.length?'multiple units':ALL[key].unit;}
function scatter(rows,key,mode='timeline',options={}){
    const units=[...new Set(rows.filter(r=>finite(r[key])).map(r=>metricUnit(r,key)))];
    if(units.length<=1)return scatterPlot(rows,key,mode,units[0],options);
    return '<p class="hint">Units are shown separately; no conversion is assumed.</p>'+units.map(unit=>'<h4 class="hint">'+escape(unit)+'</h4>'+scatterPlot(rows.map(r=>metricUnit(r,key)===unit?r:{...r,[key]:null}),key,mode,unit,options)).join('');
}
function scatterPlot(rows,key,mode='timeline',measuredUnit,options={}){
    const metric={...ALL[key],unit:measuredUnit||ALL[key].unit},stats=summary(rows,key),valid=rows.filter(r=>finite(r[key]));
    const measured=`${stats?.count||0} / ${rows.length} frames measured`;
    if(!stats)return `<div class="chart-empty">${key==='trail'?'These lights were not searched for satellite and airplane trails yet.':`No ${escape(metric.label)} measurements recorded or imported. Add an image-history/session metadata export in Settings & import, then scan.`}</div><p class="chart-coverage">${measured}</p>`;
    const footer=`<div class="chart-range"><span>Min <b>${format(stats.min)}</b></span><span>Median <b>${format(stats.median)}</b></span><span>Max <b>${format(stats.max)}</b></span></div><p class="chart-coverage">${measured} · ${escape(metric.unit)}</p>`;
    if(mode==='distribution')return histogram(valid,key,metric.unit,options)+footer;
    const series=mode==='series'?sequence(rows):null;
    let points=series?valid:valid.filter(r=>Number.isFinite(frameTime(r)));
    if(!points.length)return `<div class="chart-empty">Measurements have no valid acquisition timestamps.</div>`+footer;
    const w=600,h=240,left=62,right=22,top=16,bottom=series?.nights.length>1?62:48;
    let allTimes=series?[.5,rows.length+.5]:rows.map(frameTime).filter(Number.isFinite),xmin=allTimes.reduce((a,b)=>Math.min(a,b),Infinity),xmax=allTimes.reduce((a,b)=>Math.max(a,b),-Infinity),span=xmax-xmin;
    if(xmax===xmin){xmin-=30000;xmax+=30000;}
    const limits=(options.thresholds||[]).filter(r=>r.metric===key&&r.unit===metric.unit).map(r=>r.value);let ymin=Math.min(stats.min,...limits),ymax=Math.max(stats.max,...limits),padding=(ymax-ymin)*.12||Math.max(Math.abs(ymin)*.05,.1);ymin-=padding;ymax+=padding;
    const x=t=>left+(t-xmin)/(xmax-xmin)*(w-left-right),y=v=>h-bottom-(v-ymin)/(ymax-ymin)*(h-top-bottom);
    let content='';
    for(let i=0;i<=4;i++){let v=ymin+(ymax-ymin)*i/4,yy=y(v);content+=`<line x1="${left}" x2="${w-right}" y1="${yy}" y2="${yy}" class="chart-gridline"/><text x="${left-10}" y="${yy+4}" text-anchor="end">${escape(format(v))}</text>`;}
    const at=series?row=>x(series.number.get(row.id)):row=>x(frameTime(row));
    if(series){
        for(const n of numberTicks(rows.length))content+=`<text x="${x(n)}" y="${h-bottom+18}" text-anchor="middle">${n}</text>`;
        // Nights share the axis evenly; a date is written only where its night has room for it.
        if(series.nights.length>1)for(const [i,{night,from,to}] of series.nights.entries()){const start=x(from-.5),end=x(to+.5);content+=`<g class="chart-night"><title>${escape(night)} · frames ${from}–${to}</title>${i?`<line x1="${start}" x2="${start}" y1="${top}" y2="${h-bottom+30}"/>`:''}${end-start>=62?`<text x="${(start+end)/2}" y="${h-bottom+36}" text-anchor="middle">${escape(night)}</text>`:''}</g>`;}
        content+=`<text x="${w-right}" y="${h-5}" text-anchor="end">Frame number (in order of time)</text>`;
    }else{
    for(let i=0;i<=2;i++){let t=xmin+(xmax-xmin)*i/2;content+=`<text x="${x(t)}" y="${h-bottom+22}" text-anchor="${i===0?'start':i===2?'end':'middle'}">${timeLabel(t,span)}</text>`;}
    content+=`<text x="${w-right}" y="${h-5}" text-anchor="end">Acquisition time (UTC)</text>`;
    }
    const placed=(options.flips||[]).map(f=>({...f,place:series?series.place(f.time):f.time>=xmin&&f.time<=xmax?f.time:null})).filter(f=>f.place!==null).map(f=>({...f,at:x(f.place)}));
    content+=flipLines(placed,w-right,top,h-bottom);
    const first=new Map();for(const p of points)if(!first.has(seriesKey(p)))first.set(seriesKey(p),p);const styles=seriesStyle([...first.values()]);let shown=points;
    if(points.length>2000&&!options.rejected)shown=Array.from({length:2000},(_,i)=>points[Math.round(i*(points.length-1)/1999)]);
    for(let row of shown){let style=styles.get(seriesKey(row)),color=options.rejected?.has(row.id)?'#ff5555':style.color,label=`${metric.label}: ${format(row[key])} ${metric.unit} · ${series?`frame ${series.number.get(row.id)} of ${rows.length} · `:''}${row.observed} · ${seriesLabel(row)} · ${row.path}`;content+=`<circle data-base-fill="${style.color}"${style.ring?` fill-opacity=".15" stroke="${style.color}" stroke-width="1.6"${style.dash?' stroke-dasharray="2 1.5"':''}`:''} data-frame-id="${row.id}" cx="${at(row)}" cy="${y(row[key])}" r="3.3" fill="${color}" opacity=".85"><title>${escape(label)}</title></circle>`;}
    const thresholdRules=(options.thresholds||[]).filter(r=>r.metric===key&&r.unit===metric.unit);
    content+=thresholdRules.map(r=>thresholdLine(r,y(r.value),'y',ymin,ymax,left,w-right,top,h-bottom)).join('');
    const legend=[...first].map(([k,row])=>{const {color,ring,dash}=styles.get(k);return `<span><i style="${ring?`border:2px ${dash?'dotted':'solid'} ${color};background:none`:`background:${color}`}"></i>${escape(seriesLabel(row))}</span>`;}).join('');
    return `<svg class="stat-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="${escape(metric.label)} versus ${series?'frame number':'acquisition time'}"><title>${escape(metric.label)} ${series?'by frame number':'over time'}; dots represent measured raw light frames</title>${content}</svg><div class="chart-legend">${legend}</div>${shown.length<points.length?`<p class="hint">Showing ${shown.length} of ${points.length} ${series?'':'timed '}measurements; range statistics use all measurements.</p>`:''}`+footer;
}
function histogram(rows,key,measuredUnit,options={}){let values=rows.map(r=>r[key]).filter(finite),lo=Math.min(...(options.thresholds||[]).filter(r=>r.metric===key&&r.unit===measuredUnit).map(r=>r.value),values.reduce((a,b)=>Math.min(a,b),Infinity)),hi=Math.max(...(options.thresholds||[]).filter(r=>r.metric===key&&r.unit===measuredUnit).map(r=>r.value),values.reduce((a,b)=>Math.max(a,b),-Infinity)),count=Math.min(16,Math.max(1,Math.ceil(Math.sqrt(values.length))));if(lo===hi)count=1;let width=(hi-lo)/count||1,bins=Array(count).fill(0);for(let v of values)bins[Math.min(count-1,Math.floor((v-lo)/width))]++;
    const kinds=new Set(rows.map(r=>filterColor(r.filter))),fill=kinds.size===1?[...kinds][0]:'var(--series-1)';let w=600,h=240,left=62,right=22,top=16,bottom=48,max=Math.max(4,Math.ceil(Math.max(...bins)/4)*4);let content='';
    for(let i=0;i<=4;i++){let n=max*i/4,y=h-bottom-(h-top-bottom)*i/4;content+=`<line x1="${left}" x2="${w-right}" y1="${y}" y2="${y}" class="chart-gridline"/><text x="${left-10}" y="${y+4}" text-anchor="end">${format(n)}</text>`;}
    bins.forEach((n,i)=>{let step=(w-left-right)/count,bh=n/max*(h-top-bottom);content+=`<rect x="${left+i*step+2}" y="${h-bottom-bh}" width="${Math.max(1,step-4)}" height="${bh}" fill="${fill}" opacity=".8"><title>${escape(format(lo+i*width))}–${escape(format(lo+(i+1)*width))}: ${n} frames</title></rect>`;});
    content+=`<text x="${left}" y="${h-bottom+22}">${format(lo)}</text><text x="${w-right}" y="${h-bottom+22}" text-anchor="end">${format(hi)}</text><text x="${w-right}" y="${h-5}" text-anchor="end">${escape(ALL[key].label)} (${escape(measuredUnit||ALL[key].unit)})</text><text x="${left}" y="12">Frame count</text>`;
    const scale=v=>left+(hi===lo?.5:(v-lo)/(hi-lo))*(w-left-right);
    if(options.rejected)for(const row of rows)content+=`<circle data-base-fill="${filterColor(row.filter)}" data-frame-id="${row.id}" cx="${scale(row[key])}" cy="${h-bottom-5-(row.id%5)*4}" r="3" fill="${options.rejected.has(row.id)?'#ff5555':filterColor(row.filter)}"><title>${escape(row.path)} · ${format(row[key])}</title></circle>`;
    content+=(options.thresholds||[]).filter(r=>r.metric===key&&r.unit===measuredUnit).map(r=>thresholdLine(r,scale(r.value),'x',lo,hi===lo?lo+1:hi,left,w-right,top,h-bottom)).join('');
    return `<svg class="stat-chart" viewBox="0 0 ${w} ${h}" role="img" aria-label="${escape(ALL[key].label)} distribution"><title>Distribution of available ${escape(ALL[key].label)} measurements</title>${content}</svg>`;
}
function thresholdLine(rule,position,axis,min,max,left,right,top,bottom){const attrs=`data-threshold-metric="${escape(rule.metric)}" data-threshold-unit="${escape(rule.unit)}" data-threshold-filter="${escape(rule.filter)}" data-axis="${axis}" data-min="${min}" data-max="${max}" data-left="${left}" data-right="${right}" data-top="${top}" data-bottom="${bottom}"`;return `<g class="quality-threshold" ${attrs} tabindex="0" role="slider" aria-label="${escape(rule.metric+' '+rule.filter+' '+rule.direction+' threshold')}" aria-valuenow="${rule.value}" aria-valuemin="${min}" aria-valuemax="${max}"><title>Drag to change threshold; arrow keys adjust. ${escape(rule.filter)}: ${rule.direction} ${format(rule.value)} ${escape(rule.unit)}</title><line class="threshold-hit" x1="${axis==='y'?left:position}" x2="${axis==='y'?right:position}" y1="${axis==='y'?position:top}" y2="${axis==='y'?position:bottom}"/><line class="threshold-visible" x1="${axis==='y'?left:position}" x2="${axis==='y'?right:position}" y1="${axis==='y'?position:top}" y2="${axis==='y'?position:bottom}"/><text x="${axis==='y'?left+4:position+4}" y="${axis==='y'?position-5:top+12}">${escape(rule.filter+' '+rule.direction+' '+format(rule.value))}</text></g>`;}
function bars(items,label,color=()=>'var(--series-1)'){if(!items.length)return '<div class="chart-empty">No exposure data available.</div>';let maximum=Math.max(1,...items.map(i=>i.value));return `<div class="exposure-bars" role="img" aria-label="${escape(label)}">${items.map(item=>`<div class="exposure-row"><span title="${escape(item.label)}">${escape(item.label)}</span><div><i style="width:${item.value/maximum*100}%;background:${color(item.label)}"></i></div><b>${item.known===0?'Unknown':(item.value/3600).toFixed(2)+' h'}${item.missing?`<small title="${item.missing} frames have no exposure metadata"> + ?</small>`:''}</b></div>`).join('')}</div>`;}
const api={sequence,numberTicks,filterKind,filterColor,METRICS,MEASURED,label,summary,rawFrames,trainKey,trainLabel,groups,flips,scatter,bars,frameTime,metricUnitLabel};
if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.AstroCharts=api;
})(typeof window!=='undefined'?window:this);
