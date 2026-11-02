(function(root){
'use strict';
function monthRange(month){
    if(!/^\d{4}-(0[1-9]|1[0-2])$/.test(month))return null;
    const [year,m]=month.split('-').map(Number);
    const days=new Date(Date.UTC(year,m,0)).getUTCDate();
    return {from:month+'-01',to:month+'-'+String(days).padStart(2,'0')};
}
function select(targets,frames,sessions,filters={}){
    const {from='',to='',q='',train=''}=filters;
    const active=Boolean(from||to),matched=new Map();
    if(active){
        for(const f of frames){
            if(!f.present||f.scan_error||f.kind!=='LIGHT'||f.stage!=='RAW'||!f.observed)continue;
            const date=f.observed.slice(0,10);
            if((from&&date<from)||(to&&date>to)||(train&&(f.train_name||'Unassigned')!==train))continue;
            if(!matched.has(f.target))matched.set(f.target,[]);
            matched.get(f.target).push(f);
        }
    }
    return targets.filter(t=>t.name.toLowerCase().includes(q.toLowerCase())&&
        (active?matched.has(t.name):!train||t.trains.includes(train))).map(t=>{
        if(!active)return t;
        const lights=matched.get(t.name),ids=new Set(lights.map(f=>f.id)),dates=lights.map(f=>f.observed.slice(0,10)).sort();
        return {...t,period:{count:lights.length,exposure:lights.reduce((sum,f)=>sum+(Number.isFinite(f.exposure)?f.exposure:0),0),
            unknown:lights.filter(f=>!Number.isFinite(f.exposure)).length,first:dates[0],last:dates[dates.length-1],
            sessions:sessions.filter(s=>s.target===t.name&&s.frame_ids.some(id=>ids.has(id))).length}};
    });
}
const api={monthRange,select};
if(typeof module!=='undefined'&&module.exports)module.exports=api;
else root.AstroTargets=api;
})(typeof globalThis!=='undefined'?globalThis:this);
