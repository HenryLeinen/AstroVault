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

# WBPP/PixInsight intermediate light products. Folder names are those WBPP writes
# below its output directory; filename suffixes are its post-processing chain.
INTERMEDIATE_FOLDERS = {'calibrated', 'cosmetized', 'debayered', 'registered', 'measured', 'approved',
                        'trimmed', 'normalized', 'fastintegration', 'drizzled', 'aligned'}
INTERMEDIATE_SUFFIX = re.compile(r'(?:_(?:c|cc|d|a|r|n|w))+$', re.IGNORECASE)
PROCESSED_FOLDERS = {'processed', 'processing', 'final', 'finals', 'finished', 'export', 'exports',
                     'results', 'edit', 'edits', 'published'}

def raw_stem(stem):
    """Original acquisition stem for a WBPP intermediate name (M31_0001_c_cc_r -> M31_0001)."""
    return INTERMEDIATE_SUFFIX.sub('', stem)

def classify_light(path, header, kind, stage):
    """Separate pipeline intermediates and processed XISF results from acquisitions.

    Returns (stage, info) where info is empty when the detected stage is unchanged.
    An explicit AVSTAGE always wins.
    """
    if header.get('AVSTAGE') not in (None, '') or kind not in {'LIGHT', 'UNKNOWN'}:
        return stage, {}
    suffix = path.suffix.lower()
    folders = [p.name.casefold().replace(' ', '') for p in list(path.parents)[:4]]
    if kind == 'LIGHT' and stage == 'RAW' and suffix in {'.xisf', '.fits', '.fit', '.fts'}:
        if folders and folders[0] in INTERMEDIATE_FOLDERS:
            return 'INTERMEDIATE', {'source': 'WBPP intermediate folder “'+path.parent.name+'”', 'inferred': True}
        if suffix == '.xisf' and INTERMEDIATE_SUFFIX.search(path.stem) and re.search(r'_(?:c|r)$', path.stem, re.IGNORECASE):
            return 'INTERMEDIATE', {'source': 'Calibrated/registered filename suffix', 'inferred': True}
    if kind == 'UNKNOWN' and stage == 'RAW' and suffix == '.xisf':
        # Acquisition software records a frame type; an XISF without one is a working/processed image.
        return 'PROCESSED', {'source': 'XISF without acquisition frame type', 'inferred': True}
    if kind == 'LIGHT' and stage == 'MASTER' and not path.stem.casefold().startswith('master') \
            and (not folders or folders[0] != 'master') and any(f in PROCESSED_FOLDERS for f in folders):
        return 'PROCESSED', {'source': 'Stacked light in a processing folder', 'inferred': True}
    return stage, {}
