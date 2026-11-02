"""Review suggestions and persistent task decisions. Source data are never changed."""
import hashlib
import json
import math
from pathlib import Path
from .archive import session_ref

DEFAULTS={'eccentricity_max':0.75,'stars_min':20,'fwhm_max':6.0,'fwhm_unit':'px','bad_fraction':0.5,'minimum_bad_frames':3}
TYPES={'stack','quality','duplicates','cover','other'}
STATES={'open','done','dismissed'}

def key(prefix,value):
    return prefix+'-'+hashlib.sha256(str(value).encode()).hexdigest()[:24]

def validate_settings(values):
    if set(values)-set(DEFAULTS):raise ValueError('Unknown task preference')
    result=DEFAULTS|values
    for name,low,high in [('eccentricity_max',0,1),('stars_min',0,100000),('fwhm_max',0,1000),('bad_fraction',0.01,1),('minimum_bad_frames',1,10000)]:
        if type(result[name]) not in (int,float) or not math.isfinite(result[name]) or not low<=result[name]<=high:raise ValueError('Invalid task preference: '+name)
    if type(result['minimum_bad_frames']) is not int:raise ValueError('Minimum bad frames must be an integer')
    if result['fwhm_unit'] not in {'px','arcsec'}:raise ValueError('Choose pixels or arcseconds for FWHM')
    return result

def generated(snapshot,settings):
    valid={f['id']:f for f in snapshot['frames'] if f['present'] and not f['scan_error']}
    tasks=[]
    def add(kind,title,**fields):
        task={'key':key(kind,fields.get('session') or fields.get('target') or fields.get('frame_ids')),
              'type':kind,'title':title,'notes':'','status':'open','manual':False}|fields
        tasks.append(task)
    parents={}
    for link in snapshot['links']:
        if link['relation']=='derived_from':parents.setdefault(link['child_id'],set()).add(link['parent_id'])
    confirmed_sources=set()
    for f in valid.values():
        if f['stage']!='PROCESSED':continue
        frontier={f['id']};seen=set()
        while frontier:
            seen|=frontier;frontier=set().union(*(parents.get(i,set()) for i in frontier))-seen
        confirmed_sources|={i for i in seen if i in valid and valid[i]['kind']=='LIGHT' and valid[i]['stage']=='RAW'}
    for session in snapshot['sessions']:
        ids=session['frame_ids'];ref=session_ref(session);lights=[valid[i] for i in ids if i in valid]
        missing=[i for i in ids if i not in confirmed_sources]
        if missing:
            add('stack','Stack session / record processing output',session=ref,target=session['target'],frame_ids=ids,
                detail=f"{session['night']} · {session['train']} · {len(missing)} of {len(ids)} lights have no confirmed derived processed output. A cover alone does not prove this session was stacked.")
        bad=[];counts={};measured=0
        for frame in lights:
            reasons=[];has_metric=False
            for metric,threshold,mode in [('eccentricity',settings['eccentricity_max'],'max'),('stars',settings['stars_min'],'min'),('fwhm',settings['fwhm_max'],'max')]:
                value=frame.get(metric)
                if not threshold or value is None:continue
                if metric=='fwhm' and frame.get('metric_meta',{}).get(metric,{}).get('unit')!=settings['fwhm_unit']:continue
                has_metric=True
                if (value>threshold if mode=='max' else value<threshold):reasons.append(metric)
            measured+=has_metric
            if reasons:
                bad.append(frame['id'])
                for reason in reasons:counts[reason]=counts.get(reason,0)+1
        if len(bad)>=settings['minimum_bad_frames'] and len(bad)/max(1,len(lights))>=settings['bad_fraction']:
            add('quality','Review poor-quality image set',session=ref,target=session['target'],frame_ids=ids,bad_frame_ids=bad,
                detail=f"{session['night']} · {len(bad)}/{len(lights)} lights exceed your limits ({measured} measured). Metrics: "+', '.join(f'{m}: {n}' for m,n in counts.items())+'. Review graphs before deciding whether to retain or delete files externally.')
    for target in snapshot['targets']:
        if target['cover_id'] is None:
            add('cover','Import / assign a processed cover',target=target['name'],frame_ids=[],detail='No available processed cover is associated with this target. Register the output folder, scan it and check OBJECT metadata or the target association.')
    groups={}
    for f in valid.values():
        if f['kind'] not in {'DARK','FLAT','BIAS','DARKFLAT'} or not f.get('camera') or not f.get('size'):continue
        if f['stage']!='MASTER' and not f.get('observed'):continue
        fields=['kind','stage','camera','filter','exposure','gain','offset','binx','biny','width','height','temperature','readmode','size']
        signature=tuple(f.get(k) for k in fields)+(f.get('observed') if f['stage']!='MASTER' else None,)
        groups.setdefault(signature,[]).append(f)
    for group in groups.values():
        # Different image members of one XISF are not duplicate physical files.
        paths={}
        for f in sorted(group,key=lambda f:f['id']):paths.setdefault(f['path'],f)
        values=list(paths.values())
        if len(values)<2:continue
        for start in range(0,len(values),32):
            members=values[start:start+32]
            if len(members)<2:continue
            ids=[f['id'] for f in members]
            add('duplicates','Review possible duplicate calibration files',frame_ids=ids,
                fingerprint=[(f['id'],f['size'],f['mtime']) for f in members],
                detail=f"{members[0]['kind']} · {members[0]['stage']} · {len(members)} distinct files have matching recorded settings and file size. This is a candidate group, not proof of identical pixels. Compare full-file hashes to confirm byte-identical copies.")
    return tasks

def fingerprint(task):
    return json.dumps(task.get('fingerprint',[]),sort_keys=True)

def view(catalog):
    snapshot=catalog.snapshot();settings=catalog.todo_settings();current={t['key']:t for t in generated(snapshot,settings)}
    with catalog.connect() as c:stored=[dict(r) for r in c.execute('SELECT * FROM todo_state')]
    for row in stored:
        saved=json.loads(row['task']);task=current.get(row['key'])
        if task is None:
            task=saved|{'status':row['status'] if saved.get('manual') or row['status']!='open' else 'resolved'}
            current[row['key']]=task
        else:
            task.update(status=row['status'],notes=row['notes'])
            if 'verification' in saved and fingerprint(saved)==fingerprint(task):task['verification']=saved['verification']
        task['notes']=row['notes']
    tasks=list(current.values());tasks.sort(key=lambda t:({'quality':0,'duplicates':1,'stack':2,'cover':3,'other':4}[t['type']],t['title'],t['key']))
    return {'tasks':tasks,'settings':settings,'counts':{s:sum(t['status']==s for t in tasks) for s in ['open','done','dismissed','resolved']}}

def verify(catalog,task):
    if task['type']!='duplicates' or len(task.get('frame_ids',[]))<2:raise ValueError('Choose a duplicate-calibration review task')
    frames={f['id']:f for f in catalog.frames()};groups={};checks=[]
    for i in task['frame_ids']:
        f=frames.get(i)
        if not f or not f['present'] or f['scan_error']:raise ValueError('A candidate is unavailable; rescan and retry')
        path=Path(f['path']).resolve()
        if not any(path.is_relative_to(Path(root)) for root in catalog.roots()):raise ValueError('Candidate is outside archive roots')
        before=path.stat()
        side=Path(str(path)+'.json')
        current_mtime=max(before.st_mtime_ns,side.stat().st_mtime_ns if side.exists() else 0)
        if before.st_size!=f['size'] or current_mtime!=f['mtime']:raise ValueError('A candidate changed; rescan before comparing')
        digest=hashlib.sha256()
        with path.open('rb') as stream:
            while chunk:=stream.read(4*1024*1024):digest.update(chunk)
        after=path.stat()
        if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise ValueError('A candidate changed during comparison; retry after scanning')
        value=digest.hexdigest();groups.setdefault(value,[]).append(i);checks.append({'id':i,'sha256':value})
    return {'groups':[ids for ids in groups.values() if len(ids)>1],'checks':checks,'method':'SHA-256 of entire physical file; no files modified'}
