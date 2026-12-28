"""Explicit session processing and calibration associations."""
import json
from .archive import session_ref

CALIBRATION={'DARK','FLAT','BIAS','DARKFLAT'}

def output(frame):
    return frame['kind'] in {'LIGHT','UNKNOWN'} and frame['stage'] in {'MASTER','PROCESSED'}

def ancestry(frames,links):
    valid={f['id']:f for f in frames if f['present'] and not f['scan_error']}
    parents={}
    for link in links:
        if link['relation']=='derived_from' and link['child_id'] in valid and link['parent_id'] in valid:
            parents.setdefault(link['child_id'],set()).add(link['parent_id'])
    result={}
    for i,f in valid.items():
        if not output(f):continue
        seen={i};front={i}
        while front:
            front=set().union(*(parents.get(j,set()) for j in front))-seen;seen|=front
        result[i]={j for j in seen if valid[j]['kind']=='LIGHT' and valid[j]['stage']=='RAW'}
    return result

def completed(snapshot,sources=None):
    valid={f['id']:f for f in snapshot['frames'] if f['present'] and not f['scan_error']}
    if sources is None:sources=ancestry(snapshot['frames'],snapshot['links'])
    result=set().union(*sources.values()) if sources else set()
    for record in snapshot.get('processing_records',[]):
        if record['output_id'] in sources:
            result|={i for i in record['reviewed_ids'] if i in valid and valid[i]['kind']=='LIGHT' and valid[i]['stage']=='RAW'}
    return result

def assign(catalog,data):
    refs=data.get('sessions');outputs=data.get('outputs',[]);masters=data.get('masters',[]);filter_name=data.get('filter','');stack_id=data.get('stacking_set')
    if not isinstance(refs,list) or not refs or any(not isinstance(r,str) for r in refs):raise ValueError('Choose at least one session')
    for ids in (outputs,masters):
        if not isinstance(ids,list) or len(ids)>1000 or any(type(i) is not int for i in ids):raise ValueError('Choose registered image records')
    if not outputs and not masters:raise ValueError('Choose a processing output or calibration master')
    if not isinstance(filter_name,str):raise ValueError('Invalid filter')
    snapshot=catalog.snapshot();valid={f['id']:f for f in snapshot['frames'] if f['present'] and not f['scan_error']}
    sessions=[s for s in snapshot['sessions'] if session_ref(s) in refs]
    if {session_ref(s) for s in sessions}!=set(refs):raise ValueError('A session is no longer available; refresh the archive')
    reviewed={session_ref(s):[i for i in s['frame_ids'] if not filter_name or (valid[i]['filter'] or 'Unknown filter')==filter_name] for s in sessions}
    if any(not ids for ids in reviewed.values()):raise ValueError('The selected filter has no lights in one of these sessions')
    lights=set().union(*(set(ids) for ids in reviewed.values()))
    if any(i not in valid or not output(valid[i]) for i in outputs):raise ValueError('Processing outputs must be stacked or processed LIGHT/UNKNOWN images. Use classification controls for an unrecognized output.')
    if any(i not in valid or valid[i]['kind'] not in CALIBRATION or valid[i]['stage']!='MASTER' for i in masters):raise ValueError('Choose stacked calibration masters only')
    inputs=lights
    if stack_id:
        from .selection import export_set
        manifest=export_set(catalog,stack_id)
        inputs={f['id'] for f in manifest['frames']}
        if not inputs or not inputs.issubset(lights) or any(not inputs.intersection(ids) for ids in reviewed.values()):raise ValueError('Select exactly the sessions/filters covered by this stacking set')
    if (len(set(outputs))+len(set(masters)))*len(inputs)>100000:raise ValueError('Choose smaller groups: at most 100,000 relationships per assignment')
    additions={(o,i,'derived_from') for o in outputs for i in inputs}|{(i,m,'calibration') for i in inputs for m in masters}
    # Check the complete proposed graph before writing any relationship.
    with catalog.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        parents={}
        for r in c.execute('SELECT child_id,parent_id FROM links'):parents.setdefault(r['child_id'],set()).add(r['parent_id'])
        for child,parent,_ in additions:parents.setdefault(child,set()).add(parent)
        for child,parent,_ in additions:
            seen=set();front={parent}
            while front:
                if child in front:raise ValueError('Assignment would create a processing relationship cycle')
                seen|=front;front=set().union(*(parents.get(i,set()) for i in front))-seen
        c.executemany('INSERT OR IGNORE INTO links VALUES(?,?,?)',sorted(additions))
        for o in set(outputs):
            for ref,ids in reviewed.items():
                old=c.execute('SELECT reviewed_ids,input_ids FROM session_processing WHERE session=? AND output_id=?',(ref,o)).fetchone()
                known=set(json.loads(old['reviewed_ids'])) if old else set();used=set(json.loads(old['input_ids'])) if old else set()
                c.execute('INSERT INTO session_processing VALUES(?,?,?,?) ON CONFLICT(session,output_id) DO UPDATE SET reviewed_ids=excluded.reviewed_ids,input_ids=excluded.input_ids',(ref,o,json.dumps(sorted(known|set(ids))),json.dumps(sorted(used|(inputs&set(ids))))))
    return {'sessions':len(sessions),'outputs':len(set(outputs)),'calibration_masters':len(set(masters)),'input_lights':len(inputs),'reviewed_lights':len(lights)}

def classify(catalog,data):
    identifier=data.get('id');stage=data.get('stage');kind=data.get('kind')
    if type(identifier) is not int:raise ValueError('Choose an image')
    f=next((f for f in catalog.frames() if f['id']==identifier),None)
    if not f or not f['present'] or f['scan_error']:raise ValueError('Choose an available registered image')
    with catalog.connect() as c:
        if stage is None:c.execute('DELETE FROM frame_classifications WHERE frame_id=?',(identifier,))
        else:
            if stage not in {'MASTER','PROCESSED'} or kind not in {'LIGHT','DARK','FLAT','BIAS','DARKFLAT','UNKNOWN'}:raise ValueError('Choose a stacked/processed image classification')
            if stage=='PROCESSED' and kind in CALIBRATION:raise ValueError('Calibration library requires stacked calibration masters')
            c.execute('INSERT INTO frame_classifications VALUES(?,?,?) ON CONFLICT(frame_id) DO UPDATE SET kind=excluded.kind,stage=excluded.stage',(identifier,kind,stage))
    return {'id':identifier,'stage':stage,'kind':kind}
