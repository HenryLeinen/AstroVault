"""Equipment observed in headers; absent components remain explicitly unknown."""
import hashlib
import json

COMPONENTS=['telescope','mount','camera','filter_wheel','filters','guide_scope','guide_camera','focuser','rotator']
ALIASES={
 'telescope':['TELESCOP','TELESCOPE','OPTICALTUBE'], 'camera':['INSTRUME','CAMERA','CAMERANAME'],
 'mount':['MOUNT','MOUNTNAME','MOUNT_NAME'], 'filter_wheel':['FILTERWHEEL','FILTER_WHEEL','FWHEEL','FWNAME'],
 'guide_scope':['GUIDESCOPE','GUIDE_SCOPE','GUIDETEL'], 'guide_camera':['GUIDECAM','GUIDECAMERA','GUIDE_CAMERA'],
 'focuser':['FOCUSER','FOCUSERNAME','FOCNAME'], 'rotator':['ROTATOR','ROTATORNAME','ROTNAME']}

def components(frame):
    try:raw=json.loads(frame.get('raw') or '{}')
    except (ValueError,TypeError):raw={}
    raw={str(k).upper():v for k,v in raw.items()}
    result={key:next((str(raw[a]).strip() for a in aliases if isinstance(raw.get(a),(str,int,float)) and str(raw[a]).strip()),'') for key,aliases in ALIASES.items()}
    for key in ('telescope','camera'):
        if frame.get(key):result[key]=str(frame[key]).strip()
    return result

def signature(frame,values=None):
    values=components(frame) if values is None else values
    return hashlib.sha256(json.dumps(values,sort_keys=True).encode()).hexdigest()

def detected(frames,trains,rules):
    choices={k:set() for k in COMPONENTS};groups={}
    for frame in frames:
        if not frame['present'] or frame['scan_error']:continue
        values=components(frame)
        for k,v in values.items():
            if v:choices[k].add(v)
        if frame.get('filter'):choices['filters'].add(str(frame['filter']))
        if frame['kind']!='LIGHT' or frame['stage']!='RAW' or not frame['night'] or not any(values.values()):continue
        key=signature(frame,values)
        g=groups.setdefault(key,{'signature':key,'components':values,'frame_ids':[],'filters':set(),'sessions':set(),'unassigned':0})
        g['frame_ids'].append(frame['id']);g['unassigned']+=frame['train_id'] is None
        g['sessions'].add((frame['target'],frame['night']))
        if frame.get('filter'):g['filters'].add(str(frame['filter']))
    for train in trains:
        for k,v in train['components'].items():
            if k in choices and v:
                choices[k].update([x.strip() for x in v.split(',') if x.strip()] if k=='filters' else [v])
    rule_map={r['signature']:r['train_id'] for r in rules}
    suggestions=[]
    for g in groups.values():
        g['sessions']=len(g['sessions']);g['filters']=sorted(g['filters']);g['default_train_id']=rule_map.get(g['signature'])
        suggestions.append(g)
    return {'choices':{k:sorted(v) for k,v in choices.items()},'suggestions':sorted(suggestions,key=lambda g:-len(g['frame_ids']))}
