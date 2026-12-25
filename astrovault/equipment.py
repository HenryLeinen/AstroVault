"""Equipment observed in headers; absent components remain explicitly unknown.

An optical train is the imaging hardware plus its sensor type (monochrome or
color). Filters are not part of it: they change between lights of the same
train and are recorded per frame.
"""
import hashlib
import json
import re

COMPONENTS=['telescope','mount','camera','filter_wheel','guide_scope','guide_camera','focuser','rotator']
SENSORS=('mono','color')
GUIDE=('guide_scope','guide_camera')
# Accessories whose driver name can stand for several units, such as two filter wheels of one brand.
SPLITTABLE=('filter_wheel','focuser','rotator','guide_scope','guide_camera')
BAYER_KEYS=('BAYERPAT','BAYER_PATTERN','COLORTYP')
ALIASES={
 'telescope':['TELESCOP','TELESCOPE','OPTICALTUBE'], 'camera':['INSTRUME','CAMERA','CAMERANAME'],
 'mount':['MOUNT','MOUNTNAME','MOUNT_NAME'], 'filter_wheel':['FILTERWHEEL','FILTER_WHEEL','FWHEEL','FWNAME'],
 'guide_scope':['GUIDESCOPE','GUIDE_SCOPE','GUIDETEL'], 'guide_camera':['GUIDECAM','GUIDECAMERA','GUIDE_CAMERA'],
 'focuser':['FOCUSER','FOCUSERNAME','FOCNAME'], 'rotator':['ROTATOR','ROTATORNAME','ROTNAME']}

# Some capture software writes the mount into TELESCOP. Names of known mounts count as mounts unless the
# name also describes an optical tube ("200P", "80/480", "f/5", "480mm").
MOUNTS=re.compile(r'\b(?:H?EQ-?[3568]\b|(?:H|N|C|AZ-?)?EQ-?[3568]|EQM-?35|EQ-?AL55|AZ-?GTI|Star ?Adventurer|Sky ?Guider|Sky ?Tracker|SmartEQ|i?Optron (?:C|G|H)[EA][MEZ]\w*|'
 r'(?:CEM|GEM|HEM|HAE|HAZ)-?\d{2,3}\w*|NYX-?\d+|ZWO AM[357]N?|AM[357]N?|RST-?\d{3}\w*|GM-?[1-4]000\w*|10 ?micron|EQMOD|CGEM|CGX|Advanced VX|AVX|Losmandy|Paramount|Wave ?1[05]0i|MyT)\b|\bmount\b',re.I)
TUBES=re.compile(r'\b\d{2,3}P(?:DS)?\b|\b\d{2,4}\s?/\s?\d{2,4}\b|\bf/?\d|\d\s?mm\b|newton|refractor|\bapo\b|quattro|esprit|evostar',re.I)

def destination(kind,name,moves):
    """The category of a reported name: the user's decision, else a known mount reported as telescope, else as reported."""
    if (kind,name) in moves:return moves[kind,name]
    return 'mount' if kind=='telescope' and MOUNTS.search(name) and not TUBES.search(name) else kind

def placements(values,moves=None):
    """[(category, name, reported as)] for every reported name."""
    return [(destination(k,v,moves or {}),v,k) for k,v in values.items() if v and k in COMPONENTS]

def placed(values,moves=None):
    """Component values with every name in its own category. A name already reported in that category wins."""
    items=placements(values,moves)
    if all(to==source for to,_,source in items):return values
    result=values|{k:'' for k in COMPONENTS if k in values}
    for to,name,source in sorted(items,key=lambda i:i[0]!=i[2]):
        if not result.get(to):result[to]=name
    return result

def header(frame):
    try:raw=json.loads(frame.get('raw') or '{}')
    except (ValueError,TypeError):return {}
    return {str(k).upper():v for k,v in raw.items()}

def components(frame,raw=None):
    raw=header(frame) if raw is None else raw
    result={key:next((str(raw[a]).strip() for a in aliases if isinstance(raw.get(a),(str,int,float)) and str(raw[a]).strip()),'') for key,aliases in ALIASES.items()}
    for key in ('telescope','camera'):
        if frame.get(key):result[key]=str(frame[key]).strip()
    # The PHD2 guide log fills in what the headers leave open; its profile name stands for the guide scope.
    for key,column in (('guide_scope','guide_profile'),('guide_camera','guide_camera')):
        if not result[key] and frame.get(column):result[key]=str(frame[column]).strip()
    return result

def bayer_pattern(frame,raw=None):
    """The CFA pattern a color sensor reports; mono sensors write none."""
    raw=header(frame) if raw is None else raw
    value=next((str(raw[k]).strip() for k in BAYER_KEYS if isinstance(raw.get(k),str) and str(raw[k]).strip()),'')
    return '' if value.upper() in {'MONO','NONE','BW'} else value

def canonical(values,aliases,splits=None):
    """Replace reported names with the confirmed equipment name from the equipment review.

    splits: {kind: {reported name: {confirmed camera name: confirmed name}}} for names that several devices share."""
    if not aliases and not splits:return values
    result={k:(aliases.get(k,{}).get(v,v) if v else v) for k,v in values.items()}
    camera=result.get('camera') or ''
    for kind,names in (splits or {}).items():
        device=names.get(values.get(kind),{}).get(camera)
        if device:result[kind]=device
    return result

# The signature deliberately leaves out filter and sensor, so saved defaults keep matching.
# Unreviewed names map to themselves, so signatures only change for names merged in the review.
def signature(frame,values=None):
    values=components(frame) if values is None else values
    return hashlib.sha256(json.dumps(values,sort_keys=True).encode()).hexdigest()

def default_for(rules,key,raw_keys):
    """The default train for a configuration: its own rule, else the one rule its reported-name variants agree on."""
    if key in rules:return rules[key]
    found={rules[k] for k in raw_keys if k in rules}
    return found.pop() if len(found)==1 else None

def detected(frames,trains,rules,aliases=None,sensors=None,moves=None,known=None,splits=None):
    """aliases: {kind: {reported name: confirmed name}}; sensors: {confirmed camera name: 'mono'|'color'} set in the review;
    moves: {(reported as, name): category}; known: {kind: [confirmed names]}, offered even when no header reports them;
    splits: see canonical()."""
    aliases=aliases or {};sensors=sensors or {};moves=moves or {};splits=splits or {}
    choices={k:set((known or {}).get(k,())) for k in COMPONENTS};groups={};corrected={}
    for frame in frames:
        if not frame['present'] or frame['scan_error']:continue
        reported=components(frame);own=placed(reported,moves);values=canonical(own,aliases,splits)
        for k,v in values.items():
            if v:choices[k].add(v)
        if frame['kind']!='LIGHT' or frame['stage']!='RAW' or not frame['night'] or not any(values.values()):continue
        key=signature(frame,values)
        g=groups.setdefault(key,{'signature':key,'components':values,'frame_ids':[],'filters':set(),'sessions':set(),'unassigned':0,'bayer':set(),'raw_signatures':set(),'unreviewed':set()})
        g['raw_signatures'].add(signature(frame,reported))
        g['unreviewed'].update(f'{k}:{v}' for k,v in own.items() if v and v not in aliases.get(k,{}) and (values.get('camera') or '') not in splits.get(k,{}).get(v,{}))
        g['frame_ids'].append(frame['id']);g['unassigned']+=frame['train_id'] is None
        g['sessions'].add((frame['target'],frame['night']))
        if frame.get('filter'):g['filters'].add(str(frame['filter']))
        if bayer_pattern(frame):g['bayer'].add(bayer_pattern(frame))
    for train in trains:
        saved={k:v for k,v in train['components'].items() if k in choices}
        for to,name,source in placements(saved,moves):
            if to!=source:corrected.setdefault(source,{})[name]=to
        for k,v in canonical(placed(saved,moves),aliases,splits).items():
            if v:choices[k].add(v)
    rule_map={r['signature']:r['train_id'] for r in rules}
    suggestions=[]
    for g in groups.values():
        g['sessions']=len(g['sessions']);g['filters']=sorted(g['filters']);g['default_train_id']=default_for(rule_map,g['signature'],g.pop('raw_signatures'))
        g['unreviewed']=sorted(g['unreviewed'])
        # A sensor confirmed in the equipment review wins; a Bayer pattern proves color; its absence only suggests mono.
        g['bayer']=sorted(g['bayer']);confirmed=sensors.get(g['components'].get('camera'))
        g['sensor'],g['sensor_evidence']=(confirmed,'confirmed') if confirmed else ('color','header') if g['bayer'] else ('mono','presumed')
        suggestions.append(g)
    return {'choices':{k:sorted(v) for k,v in choices.items()},'suggestions':sorted(suggestions,key=lambda g:-len(g['frame_ids'])),'aliases':aliases,'moves':corrected,'splits':splits}

def component_conflicts(detected_components,chosen):
    """Detected components a train contradicts. A train that names no guide equipment fits every guide setup."""
    return [k for k,v in detected_components.items() if v and chosen.get(k)!=v and (chosen.get(k) or k not in GUIDE)]

def sensor_conflict(suggestion,train_components):
    """Only a Bayer pattern or a sensor confirmed in the review is firm enough to reject a train."""
    chosen=train_components.get('sensor') or ''
    return suggestion.get('sensor_evidence') in ('header','confirmed') and chosen not in ('',suggestion['sensor'])
