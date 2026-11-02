"""Conservative master classification; inferred status never proves calibration lineage."""
import re

KINDS = {'DARK', 'FLAT', 'BIAS', 'DARKFLAT'}

def classify(path, header, kind, stage):
    def compact(value):
        return re.sub(r'[^a-z0-9]', '', str(value).lower())
    name = compact(path.stem)
    # Require the processing word immediately beside a calibration type.
    named = next((k for k in ('DARKFLAT', 'BIAS', 'DARK', 'FLAT')
                  if any(mark+k.lower() in name or k.lower()+mark in name
                         for mark in ('master', 'stacked', 'integrated'))), None)
    if named and kind == 'UNKNOWN':
        kind = named
    info = {}
    if kind not in KINDS:
        return kind, stage, info
    if header.get('AVSTAGE') not in (None, ''):
        return kind, stage, {'source':'AVSTAGE metadata', 'inferred':False}
    if 'MASTER' in str(header.get('IMAGETYP', header.get('FRAME', ''))).upper():
        return kind, 'MASTER', {'source':'Frame-type metadata', 'inferred':False}
    if named and named != kind:
        return kind, stage, {'source':'Filename conflicts with frame-type metadata; stage unchanged', 'inferred':True}
    for key in ('NCOMBINE', 'NSTACK', 'STACKCNT'):
        try:
            count = float(header.get(key, 0))
            if count >= 2 and count.is_integer():
                return kind, 'MASTER', {'source':f'{key}={int(count)} stacked inputs', 'inferred':True}
        except (ValueError, TypeError, OverflowError):
            pass
    if named:
        info = {'source':'Master/stacked calibration filename', 'inferred':True}
    elif compact(path.parent.name) in {'master', 'masters', 'masterframes', 'mastercalibration', 'stackedcalibration'}:
        info = {'source':'Immediate master-calibration folder', 'inferred':True}
    return kind, 'MASTER' if info else stage, info
