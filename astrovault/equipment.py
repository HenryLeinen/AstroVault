"""Equipment observed in headers; absent components remain explicitly unknown.

An optical train is the imaging hardware plus its sensor type (monochrome or
color). Filters are not part of it: they change between lights of the same
train and are recorded per frame.
"""
import hashlib
import json

COMPONENTS=['telescope','mount','camera','filter_wheel','guide_scope','guide_camera','focuser','rotator']
SENSORS=('mono','color')
BAYER_KEYS=('BAYERPAT','BAYER_PATTERN','COLORTYP')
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

def bayer_pattern(frame):
    """The CFA pattern a color sensor reports; mono sensors write none."""
    try:raw=json.loads(frame.get('raw') or '{}')
    except (ValueError,TypeError):return ''
    raw={str(k).upper():v for k,v in raw.items()}
    value=next((str(raw[k]).strip() for k in BAYER_KEYS if isinstance(raw.get(k),str) and str(raw[k]).strip()),'')
    return '' if value.upper() in {'MONO','NONE','BW'} else value

# The signature deliberately leaves out filter and sensor, so saved defaults keep matching.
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
        if frame['kind']!='LIGHT' or frame['stage']!='RAW' or not frame['night'] or not any(values.values()):continue
        key=signature(frame,values)
        g=groups.setdefault(key,{'signature':key,'components':values,'frame_ids':[],'filters':set(),'sessions':set(),'unassigned':0,'bayer':set()})
        g['frame_ids'].append(frame['id']);g['unassigned']+=frame['train_id'] is None
        g['sessions'].add((frame['target'],frame['night']))
        if frame.get('filter'):g['filters'].add(str(frame['filter']))
        if bayer_pattern(frame):g['bayer'].add(bayer_pattern(frame))
    for train in trains:
        for k,v in train['components'].items():
            if k in choices and v:choices[k].add(v)
    rule_map={r['signature']:r['train_id'] for r in rules}
    suggestions=[]
    for g in groups.values():
        g['sessions']=len(g['sessions']);g['filters']=sorted(g['filters']);g['default_train_id']=rule_map.get(g['signature'])
        # A Bayer pattern proves a color sensor; its absence only suggests mono (some software omits it).
        g['bayer']=sorted(g['bayer']);g['sensor']='color' if g['bayer'] else 'mono';g['sensor_evidence']='header' if g['bayer'] else 'presumed'
        suggestions.append(g)
    return {'choices':{k:sorted(v) for k,v in choices.items()},'suggestions':sorted(suggestions,key=lambda g:-len(g['frame_ids']))}

def sensor_conflict(suggestion,train_components):
    """Only a detected Bayer pattern is firm enough to reject a train."""
    chosen=train_components.get('sensor') or ''
    return suggestion.get('sensor_evidence')=='header' and chosen not in ('',suggestion['sensor'])
