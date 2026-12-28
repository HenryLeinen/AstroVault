"""Derived session contents: calibration, stacks, processed results and WBPP evidence.

Everything here is computed from the catalog snapshot and is never written back.
Evidence levels, strongest first:

* confirmed  – an explicit relationship stored by the user
* documented – a WBPP log or WBPP intermediate files name the frames
* matched    – exactly one best metadata/folder/date candidate (automatic)
* ambiguous  – several equally good candidates; the user must decide
* missing    – no compatible candidate
"""
import json
import re
from datetime import date
from pathlib import PurePath
from .archive import session_ref
from .calibration import raw_stem
from .paths import within
from .wbpp import PathIndex, output_directory

CALIBRATION = {'DARK', 'FLAT', 'BIAS', 'DARKFLAT'}
REQUIRED = ('FLAT', 'DARK')
OPTIONAL = ('BIAS', 'DARKFLAT')

def camera_of(frame):
    """The camera confirmed in the equipment review, because capture programs report one camera under several names."""
    return frame.get('camera_device') or frame['camera']

def compatibility(light, cal, settings):
    """Metadata comparison of a raw light and a calibration frame: (matched, unknown, conflicts)."""
    reasons, missing, conflicts = [], [], []
    if cal.get('calibration_meta', {}).get('inferred'):
        missing.append('inferred master classification (manual review)')
    def match(key, tolerance=0, other=None):
        a, b = (camera_of(light), camera_of(cal)) if key == 'camera' else ((other if other is not None else light[key]), cal[key])
        if a is None or b is None or a == '' or b == '':
            missing.append(key)
        elif abs(a - b) <= tolerance if isinstance(a, (int, float)) and isinstance(b, (int, float)) else a == b:
            reasons.append(key)
        else:
            conflicts.append(key)
    for key in ['camera', 'gain', 'offset', 'binx', 'biny', 'width', 'height', 'readmode']:
        match(key)
    if cal['kind'] == 'DARK':
        match('exposure', 0.001)
        match('temperature', settings['temperature_tolerance'])
    if cal['kind'] == 'FLAT':
        match('filter')
        match('train_id')
        # Even an identical named train cannot prove unchanged dust or rotation.
        missing.append('unchanged dust pattern / camera rotation (manual review)')
    if cal['night'] and light['night']:
        if abs((date.fromisoformat(cal['night']) - date.fromisoformat(light['night'])).days) > settings['calibration_age_days']:
            conflicts.append('age')
    else:
        missing.append('date')
    return reasons, missing, conflicts

def _header(frame):
    try:
        value = json.loads(frame.get('raw') or '{}')
        return value if isinstance(value, dict) else {}
    except ValueError:
        return {}

def _integer(value):
    try:
        v = float(value)
        return int(v) if v.is_integer() and v >= 1 else None
    except (TypeError, ValueError, OverflowError):
        return None

def stack_profile(master):
    """Grouping keys WBPP encodes in master names (BIN-1_EXPOSURE-300.00s_FILTER-Ha), header as fallback."""
    tokens = {k.upper(): v for k, v in re.findall(r'(?:^|_)(BIN|EXPOSURE|FILTER)-([^_]+)', PurePath(master['path']).stem, re.IGNORECASE)}
    header = _header(master)
    exposure = None
    if 'EXPOSURE' in tokens:
        try: exposure = float(tokens['EXPOSURE'].rstrip('sS'))
        except ValueError: pass
    binning = _integer(tokens.get('BIN')) if 'BIN' in tokens else None
    ncombine = next((_integer(header.get(k)) for k in ('NCOMBINE', 'NSTACK', 'STACKCNT') if _integer(header.get(k))), None)
    return {'filter': tokens.get('FILTER') or master['filter'], 'binning': binning or master['binx'],
            'exposure': exposure if exposure is not None else master['exposure'], 'camera': camera_of(master), 'ncombine': ncombine}

def _fits_stack(profile, light):
    def same(a, b, numeric=False):
        if a in (None, '') or b in (None, ''):
            return True
        return abs(float(a) - float(b)) < 0.01 if numeric else str(a).casefold() == str(b).casefold()
    return (same(profile['filter'], light['filter']) and same(profile['binning'], light['binx'], True)
            and same(profile['exposure'], light['exposure'], True) and same(profile['camera'], camera_of(light)))

def _raw_light(frame):
    return frame['kind'] == 'LIGHT' and frame['stage'] == 'RAW'

def _seconds(value):
    return round(value, 3)

class Associator:
    def __init__(self, frames, links, logs, settings, roots, ancestry):
        self.valid = {f['id']: f for f in frames if f['present'] and not f['scan_error']}
        self.links, self.settings, self.ancestry = links, settings, ancestry
        self.roots = sorted((PurePath(r) for r in roots), key=lambda p: len(p.parts), reverse=True)
        self.index = PathIndex(self.valid.values())
        self.logs = [self._resolve_log(log) for log in logs]
        self.parents = {}
        for link in links:
            if link['child_id'] in self.valid and link['parent_id'] in self.valid:
                self.parents.setdefault(link['child_id'], []).append(link)
        # WBPP intermediates indexed by every enclosing folder: masters look up their output directory directly.
        self.intermediates = {}
        for f in self.valid.values():
            if f['stage'] == 'INTERMEDIATE' and f['kind'] == 'LIGHT':
                for folder in PurePath(f['path']).parents:
                    self.intermediates.setdefault(str(folder), []).append(f)
        self.stacks = {f['id']: self._stack(f) for f in self.valid.values() if f['kind'] == 'LIGHT' and f['stage'] == 'MASTER'}
        self._inherit_variants()
        self.sets = self._calibration_sets()

    # ---- WBPP logs and stacks -------------------------------------------------
    def _resolve_log(self, log):
        entries, mentioned = [], {}
        for ref in log.get('references', []):
            matched, how = self.index.resolve(ref['path'])
            ids = [f['id'] for f in matched]
            entries.append({'path': ref['path'], 'excluded': ref['excluded'], 'how': how, 'ids': ids})
            for i in ids:
                mentioned[i] = mentioned.get(i, False) or ref['excluded']
        return {'path': log['path'], 'version': log.get('version'), 'truncated': log.get('truncated', False),
                'entries': entries, 'mentioned': mentioned,
                'unresolved': sum(e['how'] == 'missing' for e in entries), 'ambiguous': sum(e['how'] == 'ambiguous' for e in entries)}

    def _inherit_variants(self):
        """Crop/drizzle variants (masterLight_…_autocrop) share the inputs of the master whose name they extend."""
        documented = {}
        for st in self.stacks.values():
            if st['evidence']:
                p = PurePath(st['path'])
                documented.setdefault(p.parent, []).append((p.stem.casefold() + '_', st))
        for i, st in list(self.stacks.items()):
            if st['evidence']:
                continue
            path = PurePath(st['path'])
            stem = path.stem.casefold()
            bases = [b for prefix, b in documented.get(path.parent, []) if stem.startswith(prefix)]
            if bases:
                base = max(bases, key=lambda b: len(b['path']))
                self.stacks[i] = self._stack(self.valid[i], inherit=base)

    def _stack(self, master, inherit=None):
        profile = stack_profile(master)
        evidence, inputs, excluded, logs, calibration = None, set(), set(), [], set()
        confirmed = self.ancestry.get(master['id'], set())
        if confirmed:
            evidence, inputs = 'Confirmed relationships', set(confirmed)
        elif inherit:
            evidence = f'{inherit["evidence"]} of {PurePath(inherit["path"]).name}'
            inputs, excluded = set(inherit['input_ids']), set(inherit['excluded_ids'])
            logs, calibration = list(inherit['logs']), set(inherit['calibration_ids'])
        if not evidence:
            for log in self.logs:
                if master['id'] not in log['mentioned']:
                    continue
                logs.append(log['path'])
                for i, was_excluded in log['mentioned'].items():
                    f = self.valid[i]
                    if _raw_light(f) and _fits_stack(profile, f):
                        (excluded if was_excluded else inputs).add(i)
                    # Only the integration image of a master: WBPP .xisf masters also hold rejection maps
                    # (rejection_low/high, slope) without filter or exposure, which would match every filter.
                    elif f['kind'] in CALIBRATION and f['stage'] == 'MASTER' and not was_excluded and not f['image_index']:
                        if f['kind'] != 'FLAT' or _fits_stack({'filter': profile['filter'], 'binning': profile['binning'],
                                                                'exposure': None, 'camera': profile['camera']}, f):
                            calibration.add(i)
            if inputs or excluded:
                evidence = 'WBPP log'
        if not evidence:
            # Registered/calibrated frames WBPP left beside its master directory.
            base = output_directory(master['path'])
            for f in self.intermediates.get(str(base), []):
                originals = [o for o in self.index.by_stem.get(raw_stem(PurePath(f['path']).stem).casefold(), []) if _raw_light(o)]
                if len({o['path'] for o in originals}) == 1 and _fits_stack(profile, originals[0]):
                    inputs.add(originals[0]['id'])
            if inputs:
                evidence = 'WBPP intermediate files'
        # A named stack is restricted to frames of that target when the log mixes targets.
        target = master.get('display_target') or master['target']
        if evidence == 'WBPP log' and target not in (None, '', 'Unassigned'):
            named = {i for i in inputs if self.valid[i]['target'] == target}
            if named:
                inputs = named | {i for i in inputs if self.valid[i]['target'] == 'Unassigned'}
        warnings = []
        ncombine = profile['ncombine']
        count = len(inputs)
        exposures = [self.valid[i]['exposure'] for i in inputs]
        known = [e for e in exposures if e is not None]
        if ncombine and count and count != ncombine:
            warnings.append(f'{evidence} identifies {count} input frames, but the header records NCOMBINE={ncombine}'
                            + (' (frames may have been rejected during integration)' if count > ncombine else ' (some inputs are not indexed)'))
        if len(known) < len(exposures):
            warnings.append(f'{len(exposures) - len(known)} input frames have no recorded exposure')
        if evidence == 'WBPP log' and excluded:
            warnings.append(f'The log reports {len(excluded)} matching frames as rejected/excluded; they are not counted')
        uniform = sorted({e for e in known})
        per_frame = uniform[0] if len(uniform) == 1 else profile['exposure'] if not inputs else None
        if count and (not ncombine or count == ncombine):
            status, seconds, method = 'measured', sum(known), f'Σ exposure of {count} identified input frames'
        elif ncombine and per_frame:
            status, seconds, method = 'estimated', ncombine * per_frame, f'NCOMBINE {ncombine} × {per_frame:g} s'
        elif count:
            status, seconds, method = 'uncertain', sum(known), f'Σ exposure of {count} identified frames (count unconfirmed)'
        else:
            status, seconds, method = 'unknown', None, 'No input frames or NCOMBINE/EXPTIME recorded'
        nights = sorted({self.valid[i]['night'] for i in inputs if self.valid[i]['night']})
        return {'id': master['id'], 'path': master['path'], 'image_index': master['image_index'], 'image_name': master['image_name'],
                'target': target, 'filter': profile['filter'], 'exposure_per_frame': profile['exposure'], 'binning': profile['binning'],
                'ncombine': ncombine, 'input_ids': sorted(inputs), 'input_count': count, 'excluded_ids': sorted(excluded),
                'evidence': evidence, 'logs': logs, 'calibration_ids': sorted(calibration), 'nights': nights,
                'integration_seconds': _seconds(seconds) if seconds is not None else None,
                'integration_status': status, 'integration_method': method, 'warnings': warnings}

    # ---- calibration ----------------------------------------------------------
    def _calibration_sets(self):
        groups = {}
        for f in self.valid.values():
            if f['kind'] not in CALIBRATION or f['stage'] not in {'RAW', 'MASTER'}:
                continue
            key = ('master', f['id']) if f['stage'] == 'MASTER' else (
                'raw', f['kind'], f['night'], f['filter'], f['exposure'], f['camera'], str(PurePath(f['path']).parent))
            groups.setdefault(key, []).append(f)
        sets = {}
        for members in groups.values():
            members.sort(key=lambda f: f['id'])
            head = members[0]
            sets.setdefault((head['kind'], camera_of(head)), []).append({
                'id': ('master-' if head['stage'] == 'MASTER' else 'set-') + str(head['id']), 'kind': head['kind'],
                'stage': head['stage'], 'frame': head, 'frame_ids': [f['id'] for f in members], 'count': len(members),
                'folder': str(PurePath(head['path']).parent), 'night': head['night'], 'filter': head['filter'],
                'exposure': head['exposure'], 'path': head['path'], 'name': PurePath(head['path']).name,
                'day': date.fromisoformat(head['night']).toordinal() if head['night'] else None,
                'parts': PurePath(head['path']).parent.parts})
        return sets

    def _root_depth(self, folder):
        root = next((r for r in self.roots if within(folder, r)), None)
        return len(root.parts) if root else 0

    @staticmethod
    def _shared_depth(pa, pb, root_depth):
        n = 0
        while n < min(len(pa), len(pb)) and pa[n] == pb[n]:
            n += 1
        return max(0, n - root_depth)

    @staticmethod
    def _folder(lights):
        parents = [PurePath(f['path']).parent.parts for f in lights]
        common = list(parents[0])
        for parts in parents[1:]:
            n = 0
            while n < min(len(common), len(parts)) and common[n] == parts[n]:
                n += 1
            common = common[:n]
        return str(PurePath(*common)) if common else '/'

    def _summary(self, s, how=None):
        return {'id': s['id'], 'kind': s['kind'], 'stage': s['stage'], 'name': s['name'], 'folder': s['folder'],
                'night': s['night'], 'filter': s['filter'], 'exposure': s['exposure'], 'count': s['count'],
                **({'reason': how} if how else {})}

    def _calibrate(self, kind, label, lights, folder, ids, documented_ids):
        light = lights[0]
        cal_links = {l['parent_id'] for i in ids for l in self.parents.get(i, []) if l['relation'] == 'calibration'}
        def relevant(f):
            return f['kind'] == kind and (kind != 'FLAT' or not f['filter'] or not light['filter'] or f['filter'] == light['filter'])
        confirmed = sorted(i for i in cal_links if relevant(self.valid[i]))
        if confirmed:
            return {'kind': kind, 'label': label, 'status': 'confirmed', 'evidence': 'Confirmed relationships',
                    'chosen': [self._frame_summary(self.valid[i]) for i in confirmed], 'alternatives': []}
        documented = sorted(i for i in documented_ids if relevant(self.valid[i]))
        if documented:
            return {'kind': kind, 'label': label, 'status': 'documented', 'evidence': 'WBPP log of a stack containing these lights',
                    'chosen': [self._frame_summary(self.valid[i]) for i in documented], 'alternatives': []}
        ranked = []
        folder_parts, root_depth = PurePath(folder).parts, self._root_depth(folder)
        day = date.fromisoformat(light['night']).toordinal() if light['night'] else None
        limit = self.settings['calibration_age_days']
        for s in self.sets.get((kind, camera_of(light)), []):
            # Cheap pre-filters for conflicts compatibility() would report anyway.
            age = abs(s['day'] - day) if s['day'] is not None and day is not None else 10**6
            if age != 10**6 and age > limit:
                continue
            if kind == 'FLAT' and s['filter'] and light['filter'] and s['filter'] != light['filter']:
                continue
            _, unknown, conflicts = compatibility(light, s['frame'], self.settings)
            if conflicts:
                continue
            ranked.append(((-self._shared_depth(s['parts'], folder_parts, root_depth), age), s, unknown))
        if not ranked:
            return {'kind': kind, 'label': label, 'status': 'missing', 'evidence': 'No compatible calibration frames', 'chosen': [], 'alternatives': []}
        ranked.sort(key=lambda r: (r[0], r[1]['stage'] != 'MASTER', r[1]['id']))
        best = ranked[0][0]
        top = [r for r in ranked if r[0] == best]
        def reason(key):
            depth, age = -key[0], key[1]
            where = 'same folder tree' if depth else 'elsewhere in the archive'
            when = 'same night' if age == 0 else 'date unknown' if age == 10**6 else f'{age} days apart'
            return f'{where}, {when}'
        masters = [r for r in top if r[1]['stage'] == 'MASTER']
        # Lower-ranked candidates are context only; the count is kept, the list is capped.
        others = [self._summary(r[1], reason(r[0])) for r in ranked[len(top):len(top) + 3]]
        if len(top) == 1 or len(masters) == 1:
            chosen = top[0] if len(top) == 1 else masters[0]
            note = reason(chosen[0]) + ('' if len(top) == 1 else '; raw frames of equal rank are also available')
            return {'kind': kind, 'label': label, 'status': 'matched', 'evidence': 'Best metadata, folder and date match: ' + note,
                    'unknown': chosen[2], 'chosen': [self._summary(chosen[1], reason(chosen[0]))], 'candidate_count': len(ranked),
                    'alternatives': [self._summary(r[1], reason(r[0])) for r in top if r is not chosen] + others}
        return {'kind': kind, 'label': label, 'status': 'ambiguous',
                'evidence': f'{len(top)} equally ranked candidates ({reason(best)}); choose one in “Assign processing & calibration”',
                'chosen': [], 'candidate_count': len(ranked), 'equal_count': len(top),
                'alternatives': [self._summary(r[1], reason(r[0])) for r in top[:20]] + (others if len(top) <= 20 else [])}

    def _frame_summary(self, f):
        return {'id': 'frame-' + str(f['id']), 'kind': f['kind'], 'stage': f['stage'], 'name': PurePath(f['path']).name, 'path': f['path'],
                'folder': str(PurePath(f['path']).parent), 'night': f['night'], 'filter': f['filter'], 'exposure': f['exposure'],
                'count': 1}

    # ---- sessions and campaigns ---------------------------------------------
    def _outputs(self, frame_id, seen=None):
        """Every stored descendant-to-ancestor chain is followed up; returns ancestor ids."""
        seen = set() if seen is None else seen
        front = {frame_id}
        while front:
            parents = {l['parent_id'] for i in front for l in self.parents.get(i, []) if l['relation'] == 'derived_from'}
            front = parents - seen
            seen |= front
        return seen

    def session(self, s, processed_frames):
        ids = set(s['frame_ids'])
        lights = sorted((self.valid[i] for i in ids if i in self.valid), key=lambda f: f['id'])
        ref = session_ref(s)
        warnings = []
        documented = [st for st in self.stacks.values() if ids & set(st['input_ids'])]
        documented_ids = {st['id'] for st in documented}
        filters = {f['filter'] for f in lights}
        suggested = [st for st in self.stacks.values() if st['id'] not in documented_ids and not st['input_ids']
                     and st['target'] == s['target'] and (not st['filter'] or st['filter'] in filters)
                     and self.valid[st['id']]['night'] == s['night']]
        stacks = [self._stack_entry(st, ids, 'documented') for st in documented] + [self._stack_entry(st, ids, 'suggested') for st in suggested]
        stacks.sort(key=lambda st: (st['level'] != 'documented', (st['filter'] or '').casefold(), st['name'].casefold()))
        by_filter = {}
        for st in stacks:
            by_filter.setdefault(st['filter'] or 'Unknown filter', []).append(st)
        multiple = {k: len(v) for k, v in by_filter.items() if len(v) > 1}
        for name, n in sorted(multiple.items()):
            warnings.append(f'{n} stacked images for filter {name}')
        # Calibration per filter (flats) and per exposure (darks).
        folder = self._folder(lights)
        cal_from_logs = {i for st in documented for i in st['calibration_ids']}
        calibration = []
        for kind in REQUIRED + OPTIONAL:
            groups = {}
            for f in lights:
                key = (f['filter'] or 'Unknown filter') if kind == 'FLAT' else (f'{f["exposure"]:g} s' if f['exposure'] is not None else 'unknown exposure') if kind == 'DARK' else 'all lights'
                groups.setdefault(key, []).append(f)
            for label, members in sorted(groups.items()):
                result = self._calibrate(kind, label, members, folder, {f['id'] for f in members}, cal_from_logs)
                result['required'] = kind in REQUIRED
                if kind in REQUIRED or result['status'] != 'missing':
                    calibration.append(result)
        required = [c for c in calibration if c['required']]
        order = ['missing', 'ambiguous', 'matched', 'documented', 'confirmed']
        status = min((c['status'] for c in required), key=order.index) if required else 'missing'
        for c in calibration:
            if c['status'] == 'ambiguous':
                warnings.append(f'{c["kind"].title()} for {c["label"]}: {c["equal_count"]} equally good candidates, no clear choice')
            elif c['status'] == 'missing' and c['required']:
                warnings.append(f'No compatible {c["kind"].lower()} for {c["label"]}')
        # Processed results: proven through stored lineage, otherwise only target-level.
        stack_ids = documented_ids
        proven, target_level = [], []
        for f in processed_frames:
            sources = self.ancestry.get(f['id'], set())
            if sources & ids or self._outputs(f['id']) & stack_ids:
                proven.append(f)
            elif (f.get('display_target') or f['target']) == s['target']:
                target_level.append(f)
        logs = sorted({log['path'] for log in self.logs if ids & set(log['mentioned'])})
        # Target identity of the lights themselves.
        sources = [f.get('target_source') for f in lights if f.get('target_source')]
        coordinate = [x for x in sources if x['source'] == 'coordinates']
        unclear = [x for x in sources if x['source'] == 'ambiguous coordinates']
        conflicts = [x for x in sources if x['source'] == 'coordinate conflict']
        if s['target'] == 'Unassigned':
            warnings.append('Target unknown: no OBJECT name' + (' and the coordinates match several targets' if unclear else
                            ' and no recorded coordinates match a known target' if any(f.get('position') for f in lights) else ' and no coordinates recorded'))
        if coordinate:
            warnings.append(f'Target assigned from coordinates for {len(coordinate)} of {len(lights)} frames')
        if conflicts:
            warnings.append(f'{len(conflicts)} frames point closer to another target: ' + ', '.join(sorted({c["nearest"] for c in conflicts})))
        stacked = set().union(*(set(st['input_ids']) for st in documented)) & ids
        return {'ref': ref, 'calibration_status': status, 'stacked_frames': len(stacked),
                'stacked_filters': sorted({self.valid[i]['filter'] or 'Unknown filter' for i in stacked}),
                'stacked_integration_seconds': _seconds(sum(self.valid[i]['exposure'] or 0 for i in stacked)) if stacked else None, 'calibration': calibration, 'stacks': stacks,
                'multiple_stacks': multiple, 'processed': [self._processed_entry(f, 'confirmed') for f in proven],
                'target_processed': [self._processed_entry(f, 'target') for f in target_level], 'logs': logs,
                'target_source': 'coordinates' if coordinate else 'unknown' if s['target'] == 'Unassigned' else 'OBJECT',
                'target_candidates': (unclear[0]['candidates'] if unclear else []), 'folder': folder, 'warnings': warnings}

    def _stack_entry(self, st, ids, level):
        return {k: st[k] for k in ('id', 'path', 'image_index', 'image_name', 'filter', 'input_count', 'ncombine', 'evidence',
                                    'integration_seconds', 'integration_status', 'integration_method', 'nights', 'warnings', 'logs')} | {
            'level': level, 'session_inputs': len(ids & set(st['input_ids'])), 'name': PurePath(st['path']).name}

    @staticmethod
    def _processed_entry(f, level):
        return {'id': f['id'], 'path': f['path'], 'image_index': f['image_index'], 'image_name': f['image_name'],
                'format': PurePath(f['path']).suffix.lstrip('.').upper(), 'level': level, 'association': f.get('target_association')}

    def campaign(self, c, members):
        stacks, processed, logs, warnings = {}, {}, set(), []
        counts = {}
        for m in members:
            a = m['association']
            counts[a['calibration_status']] = counts.get(a['calibration_status'], 0) + 1
            for st in a['stacks']:
                stacks.setdefault(st['id'], st)
            for p in a['processed'] + a['target_processed']:
                processed.setdefault(p['id'], p)
            logs |= set(a['logs'])
        nights = {m['night'] for m in members}
        for st in self.stacks.values():
            night = self.valid[st['id']]['night']
            if st['id'] not in stacks and not st['input_ids'] and st['target'] == c['target'] and (night in nights or night is None):
                stacks[st['id']] = self._stack_entry(st, set(), 'suggested')
        by_filter = {}
        for st in stacks.values():
            by_filter.setdefault(st['filter'] or 'Unknown filter', []).append(st)
        multiple = {k: len(v) for k, v in by_filter.items() if len(v) > 1}
        for name, n in sorted(multiple.items()):
            warnings.append(f'{n} stacked images for filter {name}')
        if counts.get('ambiguous'):
            warnings.append(f'{counts["ambiguous"]} sessions with ambiguous calibration')
        if counts.get('missing'):
            warnings.append(f'{counts["missing"]} sessions with missing calibration')
        # Each light counts once even when several stacks (e.g. crop or drizzle variants) share it.
        stacked = set().union(*(set(self.stacks[i]['input_ids']) for i in stacks)) & {i for m in members for i in m['frame_ids']}
        return {'calibration_counts': counts, 'stacks': sorted(stacks.values(), key=lambda s: (s['filter'] or '', s['path'])),
                'multiple_stacks': multiple, 'processed': list(processed.values()), 'logs': sorted(logs), 'warnings': warnings,
                'stacked_frames': len(stacked),
                'stacked_integration_seconds': _seconds(sum(self.valid[i]['exposure'] or 0 for i in stacked)) if stacked else None}

def associate(frames, sessions, campaigns, links, logs, settings, roots, ancestry, campaign_members):
    a = Associator(frames, links, logs, settings, roots, ancestry)
    processed = [f for f in a.valid.values() if f['stage'] == 'PROCESSED' and f['kind'] not in CALIBRATION]
    for s in sessions:
        s['association'] = a.session(s, processed)
    for c in campaigns:
        c['association'] = a.campaign(c, campaign_members(c))
    for f in frames:
        if f['id'] in a.stacks:
            f['stack'] = a.stacks[f['id']]
    return {'logs': [{k: log[k] for k in ('path', 'version', 'truncated', 'unresolved', 'ambiguous')} | {'references': len(log['entries'])}
                     for log in a.logs]}
