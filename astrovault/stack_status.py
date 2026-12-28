"""Which sessions still need stacking, from the evidence in the catalog and the user's own decision.

Evidence is judged per filter: a WBPP log or a confirmed assignment proves that its lights were stacked, a
stack with the same target, filter and night only suggests it. Decisions are the Done and Dismissed states of
the session's Todo task, so both pages always agree. Image files are never changed.
"""
import json
from .archive import session_ref
from .processing import completed

OPEN = ('none', 'partial')
DECISIONS = {'stacked': 'done', 'skip': 'dismissed', None: None}


def filter_name(frame):
    return frame['filter'] or 'Unknown filter'


def state(evidence, status):
    """The state shown to the user. Proof of a stack wins; otherwise the user's decision counts."""
    if evidence == 'stacked':
        return 'stacked'
    return {'done': 'marked', 'dismissed': 'skipped'}.get(status, evidence)


def judge(session, frames, proven):
    """Evidence for one session. proven: ids of lights with confirmed processing."""
    lights = [frames[i] for i in session['frame_ids']]
    association = session['association']
    documented = set(association['stacked_filters']) | {filter_name(f) for f in lights if f['id'] in proven}
    # Suggested stacks already match target and night. Without a recorded filter one could hold any of them.
    names = {st['filter'] for st in association['stacks'] if st['level'] == 'suggested'}
    filters = {}
    for f in lights:
        name = filter_name(f)
        filters[name] = 'stacked' if name in documented else 'possible' if f['filter'] in names or None in names else 'none'
    found = set(filters.values())
    evidence = 'none' if found == {'none'} else 'partial' if 'none' in found else 'stacked' if found == {'stacked'} else 'possible'
    return {'evidence': evidence, 'filters': dict(sorted(filters.items())),
            'open_seconds': sum(f['exposure'] or 0 for f in lights if filters[filter_name(f)] == 'none')}


def annotate(snapshot, sources, decisions):
    """Add 'stacking' to every session. decisions: Todo status by task key."""
    from .tasks import key
    frames = {f['id']: f for f in snapshot['frames']}
    proven = completed(snapshot, sources)
    for session in snapshot['sessions']:
        result = judge(session, frames, proven)
        session['stacking'] = result | {'state': state(result['evidence'], decisions.get(key('stack', session_ref(session))))}


def task(session, outputs=()):
    """The Todo task of a session. outputs: stacked or processed images registered for its target."""
    stacking = session['stacking']
    missing = [name for name, found in stacking['filters'].items() if found == 'none']
    detail = f"{session['night']} · {session['train']} · {session['count']} lights · "
    if stacking['evidence'] == 'partial':
        detail += 'no stack found for ' + ', '.join(missing) + '.'
    elif stacking['evidence'] == 'none':
        detail += 'no stack found for this session.'
    else:
        detail += 'a matching stack was found.'
    if outputs:
        detail += f' {len(outputs)} stacked or processed images of this target exist. If one of them contains these lights, assign it or mark this task as done.'
    return {'title': 'Stack the missing filters' if stacking['evidence'] == 'partial' else 'Stack this session',
            'session': session_ref(session), 'target': session['target'], 'frame_ids': session['frame_ids'],
            'existing_outputs': list(outputs), 'detail': detail}


def decide(catalog, data):
    """Mark sessions as already stacked or not to be stacked; None takes the decision back."""
    from .tasks import key
    refs, decision = data.get('sessions'), data.get('decision')
    if not isinstance(refs, list) or not refs or any(not isinstance(r, str) for r in refs):
        raise ValueError('Choose at least one session')
    if not isinstance(decision, (str, type(None))) or decision not in DECISIONS:
        raise ValueError('Choose stacked, skip or no decision')
    sessions = {session_ref(s): s for s in catalog.snapshot()['sessions'] if session_ref(s) in refs}
    if set(sessions) != set(refs):
        raise ValueError('A session is no longer available; refresh the archive')
    status = DECISIONS[decision]
    with catalog.connect() as c:
        for ref, session in sessions.items():
            identifier = key('stack', ref)
            if status:
                saved = {'key': identifier, 'type': 'stack', 'notes': '', 'status': status, 'manual': False} | task(session)
                c.execute('INSERT INTO todo_state VALUES(?,?,?,?) ON CONFLICT(key) DO UPDATE SET status=excluded.status,task=excluded.task',
                          (identifier, status, '', json.dumps(saved)))
            else:
                c.execute("DELETE FROM todo_state WHERE key=? AND notes=''", (identifier,))
                c.execute("UPDATE todo_state SET status='open' WHERE key=?", (identifier,))
    return {'states': {ref: state(s['stacking']['evidence'], status) for ref, s in sessions.items()}}
