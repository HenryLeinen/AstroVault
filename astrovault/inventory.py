"""Equipment inventory: reported names, their confirmed identities and specifications.

Acquisition software reports the same device under different names (``ASCOM ToupTek FilterWheel``
and ``ASCOM.ToupTek.FilterWheel``, ``ATR2600M`` and ``ATR2600M(USB2.0)``). The review maps every
reported name to one confirmed equipment item; optical-train detection then groups frames by item
instead of by raw name. Nothing here changes source files.

A name can be reported in the wrong category (a mount written into ``TELESCOP``); known mounts are
moved automatically and the user can move any name. Software is reviewed the same way, but is not part
of an optical train.

Specifications come from three sources, in this order of precedence: values the user entered,
values read from image headers, and suggestions from the local AI model, which stay marked as
unverified until the user accepts them.
"""
import json
import re
import urllib.error
import urllib.request
from collections import Counter

from . import guiding
from .equipment import ALIASES, BAYER_KEYS, COMPONENTS, GUIDE, SPLITTABLE, bayer_pattern, components, header, placements
from .software import CAPTURE, NAMES, PROCESSING, SOFTWARE_KINDS, software

REVIEW_KINDS = COMPONENTS + list(SOFTWARE_KINDS)

KIND_LABELS = {'telescope': 'Optical tubes', 'camera': 'Imaging cameras', 'mount': 'Mounts', 'filter_wheel': 'Filter wheels',
               'guide_scope': 'Guide scopes', 'guide_camera': 'Guide cameras', 'focuser': 'Focusers', 'rotator': 'Rotators',
               CAPTURE: 'Capture software', PROCESSING: 'Processing software'}
_COMMON = [('manufacturer', 'Manufacturer'), ('model', 'Model')]
_SENSOR = [('sensor', 'Sensor (mono or color)'), ('sensor_model', 'Sensor chip'), ('pixel_size_um', 'Pixel size (µm)'),
           ('width_px', 'Width (px)'), ('height_px', 'Height (px)'), ('adc_bits', 'ADC (bits)')]
_OPTICS = [('design', 'Design'), ('aperture_mm', 'Aperture (mm)'), ('focal_length_mm', 'Focal length (mm)'), ('focal_ratio', 'Focal ratio')]
SPEC_FIELDS = {
    'camera': _COMMON + _SENSOR + [('cooled', 'Cooled')],
    'guide_camera': _COMMON + _SENSOR,
    'telescope': _COMMON + _OPTICS,
    'guide_scope': _COMMON + _OPTICS,
    'mount': _COMMON + [('mount_type', 'Type'), ('payload_kg', 'Payload (kg)')],
    'filter_wheel': _COMMON + [('positions', 'Positions'), ('filter_size', 'Filter size')],
    'focuser': _COMMON + [('focuser_type', 'Type')],
    'rotator': _COMMON,
    CAPTURE: [('developer', 'Developer'), ('versions', 'Versions used')],
    PROCESSING: [('developer', 'Developer'), ('versions', 'Versions used')],
}
SENSOR_VALUES = ('mono', 'color')
# Words that say what a device is or who made it; sharing one of them does not suggest the same device.
GENERIC = {'ascom', 'driver', 'camera', 'telescope', 'mount', 'focuser', 'filter', 'wheel', 'filterwheel', 'rotator', 'guide',
           'guider', 'scope', 'usb', 'usb2', 'usb3', 'manual', 'simulator', 'pegasusastro', 'pegasus', 'skywatcher', 'sky',
           'watcher', 'zwo', 'qhy', 'qhyccd', 'touptek', 'altair', 'celestron', 'ioptron', 'svbony', 'player', 'one', 'pro', 'mini',
           'nikon', 'canon', 'sony', 'fuji', 'fujifilm', 'pentax', 'olympus', 'atik', 'moravian', 'starlight', 'playerone', 'risingcam',
           'adobe', 'astro', 'software'}
CONNECTION = re.compile(r'\((usb ?[23](\.0)?|usb)\)|\busb ?[23](\.0)?\b', re.I)


def normalize(name):
    """Compare names without case, punctuation, an ASCOM prefix or a connection suffix such as (USB2.0)."""
    text = CONNECTION.sub(' ', str(name)).lower().replace('ascom', ' ')
    return re.sub(r'[^a-z0-9]', '', text)


def tokens(name):
    words = re.findall(r'[a-z0-9]+', CONNECTION.sub(' ', str(name)).lower())
    return {w for w in words if len(w) >= 4 and w not in GENERIC}


def _mode(counter):
    if not counter:
        return None, 0, 0
    value, count = counter.most_common(1)[0]
    return value, count, sum(counter.values())


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _round(value, digits=2):
    value = round(value, digits)
    return int(value) if value == int(value) else value


def _version_key(version):
    return [int(n) for n in re.findall(r'\d+', version)]


def names(frames, moves=None, cameras=None):
    """Every reported name per category, with frame counts and the header evidence behind it.

    cameras: {reported camera name: confirmed name}, used to count which cameras each accessory was used with."""
    moves, cameras = moves or {}, cameras or {}
    found = {kind: {} for kind in REVIEW_KINDS}

    def seen(kind, name, source, key, frame):
        entry = found[kind].get(name)
        if entry is None:
            entry = found[kind][name] = {'name': name, 'frames': 0, 'first': None, 'last': None, 'keys': Counter(), 'sources': set(), 'versions': Counter(),
                                              'pixel': Counter(), 'size': Counter(), 'bayer': Counter(), 'focal': Counter(), 'aperture': Counter(), 'cameras': Counter(), 'oag': Counter()}
        entry['frames'] += 1
        entry['sources'].add(source)
        entry['keys'][key] += 1
        night = frame.get('night')
        if night:
            entry['first'] = min(entry['first'] or night, night)
            entry['last'] = max(entry['last'] or night, night)
        return entry
    for frame in frames:
        if not frame.get('present', 1) or frame.get('scan_error'):
            continue
        raw = header(frame)
        for source, name, version, key in software(raw, frame.get('stage')):
            entry = seen(moves.get((source, name), source), name, source, key, frame)
            if version:
                entry['versions'][version] += 1
        own = {}
        for kind, name, source in placements(components(frame, raw), moves):
            own.setdefault((kind, name), source)
        if not own:
            continue
        camera = next((name for kind, name in own if kind == 'camera'), '')
        camera = cameras.get(camera, camera)
        bayer = bayer_pattern(frame, raw)
        binning = _number(frame.get('binx')) or 1
        for (kind, name), source in own.items():
            key = next((a for a in ALIASES[source] if raw.get(a) not in (None, '')), guiding.KEY if source in GUIDE else 'normalized ' + source)
            entry = seen(kind, name, source, key, frame)
            if kind in SPLITTABLE:
                entry['cameras'][camera] += 1
            if kind == 'camera':
                pixel = _number(raw.get('XPIXSZ'))
                if pixel:
                    entry['pixel'][_round(pixel / binning, 3)] += 1
                width, height = _number(frame.get('width')), _number(frame.get('height'))
                if width and height and binning == 1:
                    entry['size'][f'{int(width)}×{int(height)}'] += 1
                entry['bayer'][bayer or 'none'] += 1
            elif kind == 'guide_scope' and key == guiding.KEY:
                focal = _number(frame.get('guide_focal'))
                entry['oag'][guiding.off_axis(name, focal, _number(raw.get('FOCALLEN')))] += 1
                if focal:
                    entry['focal'][_round(focal, 0)] += 1
            elif kind == 'telescope':
                focal, aperture = _number(raw.get('FOCALLEN')), _number(raw.get('APTDIA') or raw.get('APERTURE'))
                if focal:
                    entry['focal'][_round(focal, 0)] += 1
                if aperture:
                    entry['aperture'][_round(aperture, 0)] += 1
    return found


def _off_axis(entry):
    """True for an off-axis guider, False for a guide scope, None when no guide log tells."""
    return _mode(entry['oag'])[0]


def _guide_pair(a, b, match):
    """PHD2 profile names carry the guide camera or the imaging telescope, so the way of guiding decides instead."""
    ways = _off_axis(a), _off_axis(b)
    if None in ways:
        return match
    if ways[0] != ways[1]:
        return None
    focal = _mode(a['focal'])[0], _mode(b['focal'])[0]
    same = all(focal) and abs(focal[0] - focal[1]) <= guiding.TOLERANCE * max(focal)
    if ways[0]:
        return {'strength': 'likely' if same else 'possible', 'reasons': ['Both guide through the imaging telescope (off-axis guider)']
                + ([] if same else ['They were used on telescopes with different focal lengths'])}
    if same:
        return {'strength': 'likely', 'reasons': [f'PHD2 used the same focal length for both ({focal[0]} mm)']}
    return None if all(focal) else match


def header_specs(entries):
    """Specifications read from the headers of all names of one item: the most common value and how many frames agree."""
    total = {key: Counter() for key in ('pixel', 'size', 'bayer', 'focal', 'aperture')}
    for entry in entries:
        for key in total:
            total[key].update(entry[key])
    specs = {}

    def put(field, counter, convert=lambda v: v):
        value, count, frames = _mode(counter)
        if value is not None:
            specs[field] = {'value': convert(value), 'source': 'header', 'agree': count, 'frames': frames}
    put('pixel_size_um', total['pixel'])
    size, count, frames = _mode(total['size'])
    if size:
        width, height = size.split('×')
        specs['width_px'] = {'value': int(width), 'source': 'header', 'agree': count, 'frames': frames}
        specs['height_px'] = {'value': int(height), 'source': 'header', 'agree': count, 'frames': frames}
    if total['bayer']:
        frames = sum(total['bayer'].values())
        color = frames - total['bayer'].get('none', 0)
        # A Bayer pattern proves a color sensor; its absence only suggests mono.
        specs['sensor'] = {'value': 'color' if color else 'mono', 'source': 'header', 'agree': color or frames, 'frames': frames,
                           'presumed': not color}
    # An off-axis guider has no focal length of its own; that of a guide scope is the one entered in PHD2.
    if not any(_off_axis(entry) for entry in entries):
        put('focal_length_mm', total['focal'])
        if any(entry['oag'] for entry in entries) and 'focal_length_mm' in specs:
            specs['focal_length_mm']['source'] = 'log'
    put('aperture_mm', total['aperture'])
    versions = {v for entry in entries for v in entry['versions']}
    if versions:
        specs['versions'] = {'value': ', '.join(sorted(versions, key=_version_key)), 'source': 'header'}
    return specs


def sensor_sizes(found, cameras):
    """{confirmed camera name: (width, height) in mm}, from the most common pixel size and image size."""
    total = {}
    for entry in found['camera'].values():
        pixel, size = total.setdefault(cameras.get(entry['name'], entry['name']), (Counter(), Counter()))
        pixel.update(entry['pixel'])
        size.update(entry['size'])
    result = {}
    for camera, (pixels, sizes) in total.items():
        pixel, size = _mode(pixels)[0], _mode(sizes)[0]
        if pixel and size:
            result[camera] = tuple(round(int(n) * pixel / 1000, 1) for n in size.split('×'))
    return result


def _evidence(entry):
    pixel, size, bayer = _mode(entry['pixel'])[0], _mode(entry['size'])[0], _mode(entry['bayer'])[0]
    return {'pixel': pixel, 'size': size, 'bayer': bayer}


def _pair(kind, a, b):
    """Why two reported names may be the same device, or None."""
    na, nb = normalize(a['name']), normalize(b['name'])
    reasons, strength = [], None
    if na and na == nb:
        strength = 'strong'
        reasons.append('Identical apart from case, punctuation, an ASCOM prefix or a connection suffix')
    elif min(len(na), len(nb)) >= 6 and (na.startswith(nb) or nb.startswith(na)):
        strength = 'likely'
        reasons.append('One name is a shortened form of the other')
    else:
        shared = tokens(a['name']) & tokens(b['name'])
        if shared:
            strength = 'possible'
            reasons.append('Both names contain ' + ', '.join(sorted(shared)))
            if any(re.search(r'\d', w) and re.search(r'[a-z]', w) for w in (tokens(a['name']) ^ tokens(b['name']))):
                reasons.append('They also carry different identifiers, which can mean two separate units')
    if strength is None:
        return None
    if kind == 'camera':
        ea, eb = _evidence(a), _evidence(b)
        differ = [label for key, label in (('pixel', 'pixel size'), ('size', 'image size'), ('bayer', 'Bayer pattern'))
                  if ea[key] is not None and eb[key] is not None and ea[key] != eb[key]]
        agree = [label for key, label in (('pixel', 'pixel size'), ('size', 'image size'), ('bayer', 'Bayer pattern'))
                 if ea[key] is not None and ea[key] == eb[key]]
        if differ:
            reasons.append('Headers differ in ' + ', '.join(differ))
            strength = 'possible'
        elif agree:
            reasons.append('Headers agree on ' + ', '.join(agree))
    return {'strength': strength, 'reasons': reasons}


def suggestions(found, aliases, distinct, splits=None):
    """Groups of reported names that may be one device. Names already confirmed as one item, and pairs the
    user marked as different, are not suggested again."""
    order = {'strong': 0, 'likely': 1, 'possible': 2}
    result = []
    for kind in REVIEW_KINDS:
        shared = (splits or {}).get(kind, {})
        entries = sorted((e for e in found.get(kind, {}).values() if e['name'] not in shared), key=lambda e: -e['frames'])
        mapped = aliases.get(kind, {})
        pairs = []
        for i, a in enumerate(entries):
            for b in entries[i + 1:]:
                if mapped.get(a['name']) is not None and mapped.get(a['name']) == mapped.get(b['name']):
                    continue
                if (kind, *sorted((a['name'], b['name']))) in distinct:
                    continue
                match = _pair(kind, a, b)
                if kind == 'guide_scope':
                    match = _guide_pair(a, b, match)
                if match:
                    pairs.append((a['name'], b['name'], match))
        parent = {}

        def root(name):
            while parent.get(name, name) != name:
                name = parent[name]
            return name
        for a, b, _ in pairs:
            parent.setdefault(a, a)
            parent.setdefault(b, b)
            parent[root(a)] = root(b)
        groups = {}
        for a, b, match in pairs:
            group = groups.setdefault(root(a), {'kind': kind, 'names': set(), 'pairs': []})
            group['names'].update((a, b))
            group['pairs'].append({'a': a, 'b': b} | match)
        for group in groups.values():
            members = sorted(group['names'], key=lambda n: (-found[kind][n]['frames'], n))
            strength = min((p['strength'] for p in group['pairs']), key=order.get)
            result.append({'kind': kind, 'names': members, 'pairs': group['pairs'], 'strength': strength,
                           'items': sorted({mapped[n] for n in members if n in mapped}),
                           'label': guiding.OAG_NAME if kind == 'guide_scope' and all(_off_axis(found[kind][n]) for n in members) else None})
    return sorted(result, key=lambda g: (REVIEW_KINDS.index(g['kind']), order[g['strength']]))


def review(frames, items, aliases, distinct, moves=None, splits=None):
    """The equipment review: every reported name, the confirmed items and suggested duplicates.

    items: {id: {'id','kind','name','specs'}}; aliases: {kind: {raw name: item id}}; distinct: {(kind, a, b)};
    moves: {(category as reported, name): category}; splits: {kind: {raw name: {confirmed camera name: item id}}}.
    """
    splits = splits or {}
    cameras = {raw: items[i]['name'] for raw, i in aliases.get('camera', {}).items()}
    found = names(frames, moves, cameras)
    sizes = sensor_sizes(found, cameras)
    by_item, shared = {}, {}
    reported = []
    for kind in REVIEW_KINDS:
        for entry in sorted(found[kind].values(), key=lambda e: -e['frames']):
            item_id = aliases.get(kind, {}).get(entry['name'])
            if item_id is not None:
                by_item.setdefault(item_id, []).append(entry)
            rules = splits.get(kind, {}).get(entry['name'], {})
            used = [{'name': c, 'frames': n, 'size': sizes.get(c), 'item_id': rules.get(c)} for c, n in entry['cameras'].most_common()]
            for camera in used:
                if camera['item_id'] is not None:
                    shared.setdefault(camera['item_id'], []).append({'name': entry['name'], 'camera': camera['name'], 'frames': camera['frames']})
            reported.append({'kind': kind, 'name': entry['name'], 'frames': entry['frames'], 'first': entry['first'], 'last': entry['last'],
                             'keys': dict(entry['keys']), 'sources': sorted(entry['sources']), 'evidence': _evidence(entry) if kind == 'camera' else
                             {'focal': _mode(entry['focal'])[0], 'aperture': _mode(entry['aperture'])[0]} if kind == 'telescope' else
                             {'focal': _mode(entry['focal'])[0], 'oag': _off_axis(entry)} if kind == 'guide_scope' else
                             {'versions': sorted(entry['versions'], key=_version_key)} if kind in SOFTWARE_KINDS else {},
                             'item_id': item_id, 'cameras': used, 'split': bool(rules),
                             'reviewed': all(c['item_id'] is not None for c in used) if rules and item_id is None else item_id is not None})
    confirmed = []
    for item in items.values():
        entries = by_item.get(item['id'], [])
        names_ = [n for n, i in aliases.get(item['kind'], {}).items() if i == item['id']]
        confirmed.append(item | {'aliases': [{'name': n, 'frames': found[item['kind']].get(n, {}).get('frames', 0)} for n in
                                             sorted(names_, key=lambda n: -found[item['kind']].get(n, {}).get('frames', 0))],
                                 'frames': sum(e['frames'] for e in entries) + sum(s['frames'] for s in shared.get(item['id'], [])),
                                 'shared': shared.get(item['id'], []), 'specs': effective_specs(item, header_specs(entries)),
                                 'stored_specs': item.get('specs') or {}})
    confirmed.sort(key=lambda i: (REVIEW_KINDS.index(i['kind']) if i['kind'] in REVIEW_KINDS else 99, -i['frames'], i['name']))
    unreviewed = [r for r in reported if not r['reviewed']]
    return {'kinds': [{'kind': k, 'label': KIND_LABELS[k], 'known': NAMES.get(k, []),
                       'splittable': k in SPLITTABLE,
                       'move_to': [m for m in REVIEW_KINDS if m != k and (m in SOFTWARE_KINDS) == (k in SOFTWARE_KINDS)]} for k in REVIEW_KINDS], 'fields': {k: [list(f) for f in v] for k, v in SPEC_FIELDS.items()},
            'reported': reported, 'items': confirmed, 'suggestions': suggestions(found, aliases, distinct, splits),
            'summary': {'names': len(reported), 'confirmed': len(reported) - len(unreviewed), 'unreviewed': len(unreviewed), 'items': len(confirmed)}}


def effective_specs(item, header):
    """Value shown for each field: the user's entry first, then the headers, then the AI suggestion."""
    stored = item.get('specs') or {}
    result = {}
    for field, _label in SPEC_FIELDS.get(item['kind'], []):
        manual = stored.get(field) if (stored.get(field) or {}).get('source') == 'manual' else None
        ai = stored.get(field) if (stored.get(field) or {}).get('source') == 'ai' else None
        chosen = manual or header.get(field) or ai
        if chosen:
            result[field] = chosen | ({'ai': ai['value']} if ai and chosen is not ai else {})
    focal, aperture = (_number((result.get(f) or {}).get('value')) for f in ('focal_length_mm', 'aperture_mm'))
    if focal and aperture and 'focal_ratio' in dict(SPEC_FIELDS.get(item['kind'], [])) and (result.get('focal_ratio') or {}).get('source') != 'manual':
        result['focal_ratio'] = {'value': f'f/{_round(focal / aperture, 1)}', 'source': 'derived'}
    return result


# --- local AI research -------------------------------------------------------------------------
def research_prompt(item, aliases, header):
    fields = SPEC_FIELDS[item['kind']]
    known = '; '.join(f"{label}: {header[field]['value']}" for field, label in fields if field in header) or 'nothing'
    return ('You help catalog astrophotography equipment. Give the published specifications of this '
            f"{'program' if item['kind'] in SOFTWARE_KINDS else 'device'}.\n"
            f"Device type: {item['kind'].replace('_', ' ')}\n"
            f"Name chosen by the owner: {item['name']}\n"
            f"Names reported by the capture software: {', '.join(aliases) or item['name']}\n"
            f'Already known from image headers: {known}\n'
            'Fill in every field whose published value you know for this model, such as the manufacturer, the sensor chip '
            '(for example IMX571), the optical design (for example Newtonian reflector) or the number of filter positions. '
            'Use null when you do not know the value or the device. The owner reviews every value. '
            'Answer only with the JSON object. Numbers without units. sensor is "mono" or "color".')


def research_schema(kind, skip=()):
    properties = {}
    for field, _label in SPEC_FIELDS[kind]:
        if field in skip:
            continue
        if field == 'sensor':
            properties[field] = {'type': ['string', 'null'], 'enum': ['mono', 'color', None]}
        elif field.endswith(('_mm', '_um', '_px', '_kg', '_bits')) or field == 'positions':
            properties[field] = {'type': ['number', 'null']}
        elif field == 'cooled':
            properties[field] = {'type': ['boolean', 'null']}
        else:
            # A length cap keeps the model from writing explanations into a value.
            properties[field] = {'type': ['string', 'null'], 'maxLength': 60}
    return {'type': 'object', 'properties': properties, 'required': list(properties)}


def _ask(url, body, timeout):
    request = urllib.request.Request(url + '/api/chat', json.dumps(body).encode(), {'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise ValueError(f'Ollama refused the request: {error.read().decode(errors="replace")[:300]}') from None
    except OSError as error:
        raise ValueError(f'Ollama is not reachable at {url}: {error}') from None


def research(item, aliases, header, url, model, timeout=180):
    """Ask the local model for specifications. Returns only the fields it filled in, as unverified suggestions.

    Fields the headers already answer are not asked, so a suggestion never contradicts the headers."""
    # The focal ratio is calculated, never asked: the model also tends to loop on it ("f/5.0000…").
    schema = research_schema(item['kind'], skip=set(header) | {'focal_ratio', 'versions'})
    if not schema['properties']:
        return {}
    body = {'model': model, 'stream': False, 'format': schema, 'think': False,
            'messages': [{'role': 'user', 'content': research_prompt(item, aliases, header)}],
            'options': {'temperature': 0, 'num_predict': 400}}
    try:
        reply = _ask(url, body, timeout)
    except ValueError as error:
        if 'repeat' not in str(error):
            raise
        # The model sometimes loops on one value; a little randomness usually gets it out.
        body['options']['temperature'] = 0.4
        reply = _ask(url, body, timeout)
    try:
        values = json.loads(reply.get('message', {}).get('content') or '{}')
    except ValueError:
        raise ValueError('The model did not return specifications. Try again.') from None
    allowed = schema['properties']
    # An answer that only repeats a reported name ("sensor chip: ATR2600M") carries no information.
    echoes = {normalize(n) for n in [item['name'], *aliases]}
    result = {}
    for field, value in values.items():
        if field not in allowed or value in (None, '', 0):
            continue
        if field != 'model' and isinstance(value, str) and normalize(value) in echoes:
            continue
        if isinstance(value, str):
            # Drop an explanation cut off by the length cap: "Newtonian reflector (reflector telescope with…".
            value = re.sub(r'\s*\([^)]*$', '', value).strip()
            if not value:
                continue
        if field == 'sensor' and value not in SENSOR_VALUES:
            continue
        result[field] = {'value': value, 'source': 'ai', 'verified': False}
    return result


__all__ = ['BAYER_KEYS', 'KIND_LABELS', 'REVIEW_KINDS', 'SPEC_FIELDS', 'SENSOR_VALUES', 'effective_specs', 'header_specs', 'names', 'normalize',
           'research', 'review', 'suggestions', 'tokens']
