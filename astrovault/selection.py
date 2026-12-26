"""Persistent quality rules and explicit, non-destructive stacking selections."""
from collections import Counter
import hashlib
import json
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .proposal import UNITS as RECORDED_UNITS, propose

# Trails are rated by AstroVault itself; the statistical proposal compares recorded metrics only.
UNITS = {**RECORDED_UNITS,'trail':'0–10'}
METRICS = {'hfr','fwhm','guiding_rms','eccentricity','stars','trail'}


def initialize(c):
    c.execute('CREATE TABLE IF NOT EXISTS quality_thresholds(scope TEXT,filter TEXT,metric TEXT,unit TEXT,value REAL NOT NULL,direction TEXT NOT NULL,PRIMARY KEY(scope,filter,metric,unit))')
    c.execute('CREATE TABLE IF NOT EXISTS stacking_sets(id TEXT PRIMARY KEY,name TEXT NOT NULL,created TEXT NOT NULL,manifest TEXT NOT NULL)')


def scope_frames(catalog, scope):
    if not isinstance(scope,dict): raise ValueError('Choose a statistics scope')
    snapshot=catalog.snapshot(); kind=scope.get('type')
    if not isinstance(kind,str):raise ValueError('Unknown statistics scope')
    if kind in {'session','campaign'}:
        groups=snapshot['sessions' if kind=='session' else 'campaigns']
        group=next((s for s in groups if kind+'-'+str(min(s['frame_ids']))==scope.get('id')),None)
        if not group: raise ValueError('Statistics scope is no longer available')
        ids=set(group['frame_ids']); key=scope['id']
    elif kind=='set':
        supplied=scope.get('ids')
        if not isinstance(supplied,list) or not supplied or len(supplied)>100000 or any(type(i) is not int for i in supplied):raise ValueError('Choose a nonempty session set')
        ids=set(supplied); key='set-'+hashlib.sha256(json.dumps(sorted(ids)).encode()).hexdigest()
    else: raise ValueError('Unknown statistics scope')
    rows=[f for f in snapshot['frames'] if f['id'] in ids and f['present'] and not f['scan_error'] and f['kind']=='LIGHT' and f['stage']=='RAW']
    if {f['id'] for f in rows}!=ids:raise ValueError('Scope contains unavailable or non-raw-light records; refresh the catalog')
    return key, rows


def rules(catalog,key):
    with catalog.connect() as c:return [dict(r) for r in c.execute('SELECT filter,metric,unit,value,direction FROM quality_thresholds WHERE scope=? ORDER BY filter,metric,unit',(key,))]


def classify(frame, thresholds):
    reasons=[];missing=[]
    applicable=[r for r in thresholds if r['filter']==(frame.get('filter') or 'Unknown filter')]
    for metric in sorted({r['metric'] for r in applicable}):
        value=frame.get(metric);unit=frame.get('metric_meta',{}).get(metric,{}).get('unit') or UNITS[metric]
        rule=next((r for r in applicable if r['metric']==metric and r['unit']==unit),None)
        if not rule or type(value) not in (int,float) or not math.isfinite(value):missing.append(metric);continue
        if (rule['direction']=='min' and value<rule['value']) or (rule['direction']=='max' and value>rule['value']):reasons.append(metric)
    return {'status':'rejected' if reasons else 'unmeasured' if missing else 'accepted','reasons':reasons,'missing':missing,'reviewed':bool(applicable)}


def decide(frame,thresholds,proposal=None,overrides=None):
    """Threshold decision, then the statistical proposal, then the user's explicit per-frame choice."""
    decision=classify(frame,thresholds);suggested=(proposal or {}).get(frame['id'])
    decision['proposal']=suggested['reasons'] if suggested and suggested['status']=='exclude' else []
    if decision['proposal'] and decision['status']!='rejected':decision['status']='rejected'
    choice=(overrides or {}).get(frame['id'])
    if choice:decision['override']=choice;decision['status']='accepted' if choice=='include' else 'rejected'
    return decision


def parse_overrides(value,ids):
    if value is None:return {}
    if not isinstance(value,dict) or len(value)>100000:raise ValueError('Invalid manual frame choices')
    out={}
    for key,choice in value.items():
        try:frame_id=int(key)
        except (TypeError,ValueError):raise ValueError('Invalid manual frame choices') from None
        if str(frame_id)!=str(key) or frame_id not in ids or choice not in {'include','exclude'}:raise ValueError('Manual frame choices must be include/exclude for lights in this scope')
        out[frame_id]=choice
    return out


def revision(thresholds):
    return hashlib.sha256(json.dumps(thresholds,sort_keys=True).encode()).hexdigest()


def state(catalog,scope):
    key,rows=scope_frames(catalog,scope)
    with catalog.connect() as c:sets=[{'id':r['id'],'name':r['name'],'created':r['created']} for r in c.execute('SELECT id,name,created FROM stacking_sets ORDER BY created DESC')]
    thresholds=rules(catalog,key)
    return {'scope_key':key,'rules':thresholds,'revision':revision(thresholds),'sets':sets,'proposal':{str(k):v for k,v in propose(rows).items()}}


def update(catalog,data):
    key,rows=scope_frames(catalog,data['scope'])
    metric=data.get('metric');unit=data.get('unit');filter_name=data.get('filter');direction=data.get('direction')
    if metric not in METRICS or direction not in {'min','max'}:raise ValueError('Choose a supported metric and minimum/maximum direction')
    if not isinstance(unit,str) or not unit or len(unit)>100:raise ValueError('Choose a measurement unit')
    matching=[f for f in rows if (f.get('filter') or 'Unknown filter')==filter_name]
    if not matching:raise ValueError('Choose a filter in this scope')
    if not any((f.get('metric_meta',{}).get(metric,{}).get('unit') or UNITS[metric])==unit for f in matching):raise ValueError('Unit is not present in this scope/filter')
    value=data.get('value')
    if value is not None and (type(value) not in (int,float) or not math.isfinite(value) or value<0 or value>1e12):raise ValueError('Threshold must be finite and nonnegative')
    with catalog.connect() as c:
        if value is None:c.execute('DELETE FROM quality_thresholds WHERE scope=? AND filter=? AND metric=? AND unit=?',(key,filter_name,metric,unit))
        else:c.execute('INSERT INTO quality_thresholds VALUES(?,?,?,?,?,?) ON CONFLICT(scope,filter,metric,unit) DO UPDATE SET value=excluded.value,direction=excluded.direction',(key,filter_name,metric,unit,value,direction))
    return state(catalog,data['scope'])


def create_set(catalog,data):
    key,rows=scope_frames(catalog,data['scope']);thresholds=rules(catalog,key)
    name=data.get('name');ids=data.get('frame_ids');include=data.get('include_unmeasured',False)
    if data.get('expected_revision') is not None and data['expected_revision']!=revision(thresholds):raise ValueError('Thresholds changed. Refresh the browser, review the selection and save again.')
    if not isinstance(name,str) or not name.strip() or len(name)>200:raise ValueError('Give the stacking set a name (maximum 200 characters)')
    if not isinstance(ids,list) or not ids or any(type(i) is not int for i in ids) or not set(ids).issubset({f['id'] for f in rows}):raise ValueError('Choose raw lights within this scope')
    if type(include) is not bool:raise ValueError('Invalid missing-measurement policy')
    use_proposal=data.get('use_proposal',False)
    if type(use_proposal) is not bool:raise ValueError('Invalid proposal setting')
    ids=set(ids);overrides=parse_overrides(data.get('overrides'),ids)
    suggested=propose(rows) if use_proposal else None
    entries=[];rejected=0;unmeasured=0;proposed=0
    for f in rows:
        if f['id'] not in ids:continue
        decision=decide(f,thresholds,suggested,overrides)
        if decision['status']=='rejected':
            rejected+=1;proposed+=bool(decision['proposal'] and not decision.get('override') and not classify(f,thresholds)['reasons']);continue
        if decision['status']=='unmeasured':
            unmeasured+=1
            if not include:continue
        entries.append({k:f[k] for k in ('id','path','image_index','image_name','target','night','filter','exposure','train_id','mtime','size','train_name')}|{'quality':decision,'metrics':{metric:{'value':f.get(metric),'unit':f.get('metric_meta',{}).get(metric,{}).get('unit') or UNITS[metric]} for metric in sorted(METRICS)}})
    if not entries:raise ValueError('No accepted lights remain for this stacking set')
    identifier=uuid.uuid4().hex;created=datetime.now(timezone.utc).isoformat()
    manifest={'id':identifier,'name':name.strip(),'created':created,'scope':data['scope'],'scope_key':key,'rules':thresholds,'include_unmeasured':include,'use_proposal':use_proposal,'overrides':{str(k):v for k,v in sorted(overrides.items())},'rejected':rejected,'proposed_exclusions':proposed,'unmeasured':unmeasured,'frames':entries}
    with catalog.connect() as c:c.execute('INSERT INTO stacking_sets VALUES(?,?,?,?)',(identifier,name.strip(),created,json.dumps(manifest)))
    return manifest


def export_set(catalog,identifier,format='json'):
    if format not in {'json','paths'}:raise ValueError('Choose JSON manifest or path list')
    with catalog.connect() as c:row=c.execute('SELECT manifest FROM stacking_sets WHERE id=?',(identifier,)).fetchone()
    if not row:raise ValueError('Unknown stacking set')
    manifest=json.loads(row['manifest']);current={f['id']:f for f in catalog.frames()}
    for entry in manifest['frames']:
        f=current.get(entry['id'])
        if not f or not f['present'] or f['scan_error'] or any(f[k]!=entry[k] for k in ('path','image_index','mtime','size')):raise ValueError('A saved light changed or became unavailable. Review and create a new set.')
        try:stat=Path(f['path']).stat()
        except OSError:raise ValueError('A saved source file is unavailable')
        # Scanner records nanosecond mtimes.
        side=Path(f['path']+'.json')
        mtime=max(stat.st_mtime_ns,side.stat().st_mtime_ns if side.exists() else 0)
        if stat.st_size!=f['size'] or mtime!=f['mtime']:raise ValueError('A source file changed since scanning. Rescan and review the set.')
    if format=='paths':
        paths={f['path'] for f in manifest['frames']}
        counts=Counter(f['path'] for f in current.values())
        if any(counts[p]>1 for p in paths):raise ValueError('Multi-image files require the JSON manifest with image indices; a plain path list would lose member selection')
        if any('\n' in p or '\r' in p for p in paths):raise ValueError('A filename contains a newline; use the JSON manifest')
        return {'name':manifest['name'],'content':'\n'.join(sorted(paths))+'\n','count':len(paths)}
    return manifest


def saved_for(catalog,ids):
    """Saved stacking sets that contain some of these lights, by record or, for a moved archive, by file name and size."""
    if not isinstance(ids,list) or not ids or len(ids)>20000 or any(type(i) is not int for i in ids):raise ValueError('Choose images')
    rows=[];ids=list(dict.fromkeys(ids))
    with catalog.connect() as c:
        for start in range(0,len(ids),500):
            part=ids[start:start+500];rows+=c.execute('SELECT id,path,image_index,size FROM frames WHERE id IN ('+','.join('?'*len(part))+')',part).fetchall()
        sets=c.execute('SELECT id,name,created,manifest FROM stacking_sets ORDER BY created DESC').fetchall()
    exact={(r['id'],r['path']) for r in rows};moved={}
    for r in rows:moved.setdefault((Path(r['path']).name,r['image_index'],r['size']),[]).append(r['id'])
    result=[]
    for r in sets:
        found=set()
        for f in json.loads(r['manifest'])['frames']:
            if (f['id'],f['path']) in exact:found.add(f['id']);continue
            same=moved.get((Path(f['path']).name,f['image_index'],f['size']),[])
            if len(same)==1:found.add(same[0])
        if found:result.append({'id':r['id'],'name':r['name'],'created':r['created'],'frame_ids':sorted(found)})
    return result
