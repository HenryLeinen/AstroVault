"""Metadata-based duplicate candidates, shared by Todo and calibration views."""
CALIBRATION_KINDS = {'DARK', 'FLAT', 'BIAS', 'DARKFLAT'}


def candidate_groups(frames):
    groups = {}
    for frame in frames:
        if not frame['present'] or frame['scan_error'] or frame['kind'] not in CALIBRATION_KINDS:
            continue
        if not frame.get('camera') or not frame.get('size'):
            continue
        if frame['stage'] != 'MASTER' and not frame.get('observed'):
            continue
        fields = ['kind', 'stage', 'camera', 'filter', 'exposure', 'gain', 'offset',
                  'binx', 'biny', 'width', 'height', 'temperature', 'readmode', 'size']
        signature = tuple(frame.get(k) for k in fields) + (frame.get('observed') if frame['stage'] != 'MASTER' else None,)
        groups.setdefault(signature, []).append(frame)
    result = []
    for group in groups.values():
        # An XISF container can have several records; compare physical files once.
        paths = {}
        for frame in sorted(group, key=lambda f: f['id']):
            paths.setdefault(frame['path'], frame)
        values = list(paths.values())
        for start in range(0, len(values), 32):
            batch = values[start:start + 32]
            if len(batch) > 1:
                result.append(batch)
    return result
