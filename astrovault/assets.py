"""Strict processed-image and calibration-master view models."""
import json
from pathlib import Path
from .archive import session_ref
from .duplicates import CALIBRATION_KINDS, candidate_groups
from .tasks import key, fingerprint

PROCESSED_FORMATS = {'.xisf', '.png', '.jpg', '.jpeg', '.gif', '.tif', '.tiff'}


def is_master(frame):
    return frame['kind'] in CALIBRATION_KINDS and frame['stage'] == 'MASTER'


def is_processed_asset(frame):
    return frame['stage'] in {'MASTER', 'PROCESSED'} and Path(frame['path']).suffix.lower() in PROCESSED_FORMATS


def library(snapshot, saved_tasks=()):
    frames = snapshot['frames']
    by_id = {f['id']: f for f in frames}
    masters = {f['id']: f for f in frames if is_master(f)}
    valid_masters = {i for i, f in masters.items() if f['present'] and not f['scan_error']}
    parents = {}
    for link in snapshot['links']:
        parents.setdefault(link['child_id'], set()).add(link['parent_id'])
    usage = {i: [] for i in masters}
    for session in snapshot['sessions']:
        seen = set(session['frame_ids']); frontier = set(seen)
        while frontier:
            ancestors = set().union(*(parents.get(i, set()) for i in frontier))
            frontier = ancestors - seen; seen |= frontier
        entry = {'ref': session_ref(session), 'target': session['target'], 'night': session['night'],
                 'train': session['train'], 'count': session['count']}
        for i in seen & valid_masters:
            usage[i].append(entry)
    saved = {row['key']: json.loads(row['task']) for row in saved_tasks}
    duplicates = {}
    for members in candidate_groups(frames):
        ids = [f['id'] for f in members]
        group_key = key('duplicates', ids)
        group_version = {'fingerprint': [(f['id'], f['size'], f['mtime']) for f in members]}
        previous = saved.get(group_key, {})
        verification = previous.get('verification') if fingerprint(previous) == fingerprint(group_version) else None
        for frame in members:
            identical = next((g for g in verification['groups'] if frame['id'] in g), []) if verification else []
            state = 'confirmed' if identical else 'different' if verification else 'suspected'
            duplicates.setdefault(frame['path'], []).append({
                'key': group_key, 'status': state, 'frame_ids': ids,
                'paths': [by_id[i]['path'] for i in ids], 'identical_ids': identical,
                'method': verification.get('method') if verification else None})
    master_rows = []
    for i, frame in masters.items():
        groups = duplicates.get(frame['path'], [])
        status = 'confirmed' if any(g['status'] == 'confirmed' for g in groups) else 'suspected' if any(g['status'] == 'suspected' for g in groups) else 'different' if groups else 'none'
        master_rows.append(frame | {'sessions': usage[i], 'session_count': len(usage[i]),
                                   'duplicate_status': status, 'duplicate_groups': groups})
    return {'masters': master_rows, 'processed': [f for f in frames if is_processed_asset(f)],
            'summary': {'masters': len(master_rows), 'linked_masters': sum(bool(usage[i]) for i in masters),
                        'suspected': sum(r['duplicate_status'] == 'suspected' for r in master_rows),
                        'confirmed': sum(r['duplicate_status'] == 'confirmed' for r in master_rows)}}
