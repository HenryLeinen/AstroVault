"""Chat about the archive with a local vision model served by Ollama.

The model answers from read-only tools over the catalog snapshot and can look at frame previews.
Nothing leaves the machine unless ASTROVAULT_OLLAMA_URL points elsewhere, and no tool changes
files, rules or the catalog.
"""
import base64
import json
import math
import os
import re
import statistics
import urllib.error
import urllib.request
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .proposal import propose

OLLAMA_URL = os.environ.get('ASTROVAULT_OLLAMA_URL', 'http://127.0.0.1:11434').rstrip('/')
MODEL = os.environ.get('ASTROVAULT_AI_MODEL') or None  # None: the first installed of PREFERRED
PREFERRED = ('qwen3.5:9b', 'qwen3-vl:8b-instruct', 'qwen3-vl:8b')
# 'on' or 'off' for models that can reason before they answer; anything else keeps the model's own default.
THINK = {'on': True, 'off': False}.get(os.environ.get('ASTROVAULT_AI_THINK', '').lower())
CONTEXT = int(os.environ.get('ASTROVAULT_AI_CONTEXT', '16384'))
MAX_STEPS = 8
MAX_RESULT = 6000
MAX_CONVERSATIONS = 100
# Working-memory budget: rough token estimate for text, a fixed cost per attached preview, and room
# for the model's reasoning and answer (this model can think for 3,000 tokens before replying).
MAX_OUTPUT = int(os.environ.get('ASTROVAULT_AI_MAX_OUTPUT', '4096'))  # reasoning + answer per step; stops runaway thinking
CHARS_PER_TOKEN = 3.0
IMAGE_TOKENS = 1500
RESERVED_TOKENS = 4500 + 1500  # reasoning and answer, plus system prompt and tool definitions
MAX_MESSAGE = 8000
METRICS = ('hfr', 'fwhm', 'eccentricity', 'stars', 'guiding_rms')

NUDGE = ('Stop reasoning now and answer the question directly from the information above, briefly. '
         'If the information is not enough, say exactly what is missing.')

SYSTEM = """You are the assistant inside AstroVault, a local catalog of the user's own astrophotography archive.
Answer questions about their targets, observing nights, frames, equipment and image quality.

Rules:
- Use the tools for every fact about the archive. Never invent counts, dates, hours or metric values.
- Every number in your answer must appear in a tool result. If the result you have does not contain the number asked for
  (for example hours per filter for one year), call the more specific tool (find_frames with filter and nights) instead of estimating.
- If a tool returns nothing, say so plainly and suggest how the user could check (for example a different target spelling).
- Kinds: LIGHT, DARK, FLAT, BIAS, DARKFLAT. Stages: RAW (single subs), INTERMEDIATE, MASTER (stacked results).
- HFR and FWHM: lower is sharper. Eccentricity: 0 is round, above ~0.5 is visibly elongated. More detected stars usually means clearer sky.
  Guiding RMS is in arcseconds when recorded. Values are only comparable within one night, filter and setup.
- HFR and FWHM are stored as recorded by the capture software, normally in pixels: never call them arcseconds unless a unit says so.
- Filter names: L or Lum is luminance (not infrared); R, G, B are colour; Ha, OIII, SII are narrowband; names like L-Extreme or L-eNhance are dual-band filters.
- For calibration, stacks or processed results of a session, use session_contents: calibration frames usually have no target name,
  so searching frames by target does not find them.
- To judge what an image shows (clouds, trails, gradients, framing, the object itself), call look_at_frame and describe what you see.
  A preview is a small auto-stretched JPEG: do not claim fine detail it cannot show.
- This is an ongoing conversation: earlier questions, your lookups and their results are above. Reuse them for follow-up
  questions ("those nights", "that image") instead of asking the user to repeat themselves.
- Mention frame ids (#1234) when you refer to specific frames, so the user can open them.
- You cannot change, move or delete anything. Be concise; use short lists or small tables when they help.
- Answer in the language the user writes in."""

TOOLS = [
    {'name': 'archive_overview', 'description': 'Totals of the archive: frame counts by kind and stage, light integration, date range, targets, cameras, telescopes and filters.',
     'parameters': {'type': 'object', 'properties': {}}},
    {'name': 'list_targets', 'description': 'Targets with raw light integration, frame count, filters, number of nights and first/last night. Sorted by integration.',
     'parameters': {'type': 'object', 'properties': {'name_contains': {'type': 'string', 'description': 'Case-insensitive part of the target name, e.g. "M 31" or "Veil"'},
                                                       'limit': {'type': 'integer', 'description': 'Maximum targets, default 25'}}}},
    {'name': 'list_sessions', 'description': 'Observing sessions (one target on one night with one optical train): light count, integration and median quality metrics. '
     'Also returns observing_nights, the number of different nights: use it for "how many nights", because one night can hold several sessions.',
     'parameters': {'type': 'object', 'properties': {'target': {'type': 'string', 'description': 'Part of the target name'},
                                                       'night': {'type': 'string', 'description': 'One observing night, YYYY-MM-DD'},
                                                       'night_from': {'type': 'string', 'description': 'YYYY-MM-DD or YYYY-MM'},
                                                       'night_to': {'type': 'string', 'description': 'YYYY-MM-DD or YYYY-MM'},
                                                       'limit': {'type': 'integer', 'description': 'Maximum sessions, default 20, newest first'}}}},
    {'name': 'find_frames', 'description': 'Search frames. Returns the count, integration hours, a per-filter breakdown, median metrics and example frames (best and worst by HFR when sort is not given).',
     'parameters': {'type': 'object', 'properties': {'target': {'type': 'string'}, 'filter': {'type': 'string'},
                                                       'night': {'type': 'string', 'description': 'One observing night, YYYY-MM-DD (the evening date)'},
                                                       'night_from': {'type': 'string', 'description': 'YYYY-MM-DD or YYYY-MM'}, 'night_to': {'type': 'string', 'description': 'YYYY-MM-DD or YYYY-MM'},
                                                       'kind': {'type': 'string', 'description': 'LIGHT (default), DARK, FLAT, BIAS, DARKFLAT or ANY'},
                                                       'stage': {'type': 'string', 'description': 'RAW (default), INTERMEDIATE, MASTER or ANY'},
                                                       'camera': {'type': 'string'}, 'telescope': {'type': 'string'},
                                                       'sort': {'type': 'string', 'description': 'One of hfr, fwhm, eccentricity, stars, guiding_rms, observed. Prefix with - for descending.'},
                                                       'limit': {'type': 'integer', 'description': 'Example frames to list, default 10, max 40'}}}},
    {'name': 'frame_details', 'description': 'All recorded information about one frame, including selected FITS/XISF header keywords.',
     'parameters': {'type': 'object', 'properties': {'frame_id': {'type': 'integer'}}, 'required': ['frame_id']}},
    {'name': 'assess_session', 'description': 'Statistical stacking proposal for the raw lights of one target on one night: which frames are clear outliers (fewer stars, softer, elongated, poor guiding) and why.',
     'parameters': {'type': 'object', 'properties': {'target': {'type': 'string'}, 'night': {'type': 'string', 'description': 'YYYY-MM-DD'}}, 'required': ['target', 'night']}},
    {'name': 'session_contents', 'description': 'What belongs to an observing session: the calibration used or matched for its lights (flats per filter, darks per exposure, bias) with how certain each match is, the stacked masters made from its lights with their integration, processed results, WBPP logs and open warnings.',
     'parameters': {'type': 'object', 'properties': {'target': {'type': 'string'}, 'night': {'type': 'string', 'description': 'YYYY-MM-DD'}}, 'required': ['target', 'night']}},
    {'name': 'find_objects', 'description': 'Which catalog objects (galaxies, nebulae, clusters; names such as M 101, NGC 5473, Sh2-155) lie in the stacked images, and in which images. '
     'Give object to list its images, frame_id to list the objects of one image, or only type/state/target to browse. State: visible (stands out in the pixels), uncertain, '
     'not detected, or not measured (in the field, but too large or without a known size). Only images searched for objects are covered.',
     'parameters': {'type': 'object', 'properties': {'object': {'type': 'string', 'description': 'Name of the object'}, 'frame_id': {'type': 'integer'},
                                                       'type': {'type': 'string', 'description': 'For example galaxy, nebula, dark nebula, open cluster, globular cluster, planetary nebula'},
                                                       'state': {'type': 'string', 'description': 'visible, uncertain, not detected or not measured'},
                                                       'target': {'type': 'string', 'description': 'Part of the target name of the images'}}}},
    {'name': 'look_at_frame', 'description': 'Look at an auto-stretched preview image of a frame. Use this to answer what an image shows or whether it has visible problems.',
     'parameters': {'type': 'object', 'properties': {'frame_id': {'type': 'integer'}}, 'required': ['frame_id']}},
]


def _hours(seconds):
    return round(seconds / 3600, 2)


def _num(value, digits=3):
    return round(value, digits) if isinstance(value, float) and math.isfinite(value) else value


def _match(value, query):
    return not query or (value is not None and query.lower().replace(' ', '') in str(value).lower().replace(' ', ''))


def _nights(args):
    """night_from/night_to, or a single night given as night."""
    night = args.get('night')
    return (night, night) if night else (args.get('night_from'), args.get('night_to'))


def _in_range(night, start, end):
    if not night:
        return not start and not end
    return (not start or night[:len(start)] >= start) and (not end or night[:len(end)] <= end)


def _limit(value, default, high):
    return max(1, min(high, value if type(value) is int else default))


def _median(values):
    values = [v for v in values if isinstance(v, (int, float)) and math.isfinite(v)]
    return _num(statistics.median(values)) if values else None


def _frame_summary(f):
    out = {'id': f['id'], 'file': Path(f['path']).name, 'night': f.get('night'), 'target': f.get('target'),
           'filter': f.get('filter'), 'exposure_s': f.get('exposure')}
    for metric in METRICS:
        if f.get(metric) is not None:
            out[metric] = _num(f[metric])
    if '/rejected/' in f['path'].replace('\\', '/').lower():
        out['in_rejected_folder'] = True
    return out


class Assistant:
    def __init__(self, catalog, thumbnailer):
        self.catalog = catalog
        self.thumbnailer = thumbnailer
        self.model = MODEL or PREFERRED[0]
        self.objects = None

    # --- Ollama -------------------------------------------------------------
    def status(self):
        try:
            with urllib.request.urlopen(OLLAMA_URL + '/api/tags', timeout=3) as r:
                models = [m['name'] for m in json.load(r).get('models', [])]
        except (OSError, ValueError) as error:
            return {'available': False, 'model': MODEL or PREFERRED[0], 'error': f'Ollama is not reachable at {OLLAMA_URL} ({error}). Start it with: ollama serve'}
        installed = lambda name: name in models or name + ':latest' in models
        model = MODEL or next((m for m in PREFERRED if installed(m)), PREFERRED[0])
        if not installed(model):
            return {'available': False, 'model': model, 'error': f'Model {model} is not installed. Run: ollama pull {model}', 'installed': models}
        self.model = model
        return {'available': True, 'model': model}

    def _stream(self, messages):
        body = {'model': self.model, 'messages': messages, 'stream': True, 'tools': [{'type': 'function', 'function': t} for t in TOOLS],
                'options': {'temperature': 0.2, 'num_ctx': CONTEXT, 'num_predict': MAX_OUTPUT}}
        if THINK is not None:
            body['think'] = THINK
        request = urllib.request.Request(OLLAMA_URL + '/api/chat', json.dumps(body).encode(), {'Content-Type': 'application/json'})
        try:
            response = urllib.request.urlopen(request, timeout=600)
        except urllib.error.HTTPError as error:
            raise ValueError(f'Ollama refused the request: {error.read().decode(errors="replace")[:300]}') from None
        except OSError as error:
            raise ValueError(f'Ollama is not reachable at {OLLAMA_URL}: {error}') from None
        with response:
            for line in response:
                if line.strip():
                    yield json.loads(line)

    # --- conversation storage ------------------------------------------------
    def _db(self):
        c = self.catalog.connect()
        c.execute('CREATE TABLE IF NOT EXISTS assistant_conversations(id TEXT PRIMARY KEY,title TEXT NOT NULL,created TEXT NOT NULL,updated TEXT NOT NULL,messages TEXT NOT NULL)')
        return c

    def conversations(self):
        with self._db() as c:
            return [dict(r) for r in c.execute('SELECT id,title,created,updated FROM assistant_conversations ORDER BY updated DESC LIMIT 50')]

    def _load(self, identifier):
        if not isinstance(identifier, str) or not re.fullmatch(r'[0-9a-f]{32}', identifier):
            raise ValueError('Unknown conversation')
        with self._db() as c:
            row = c.execute('SELECT * FROM assistant_conversations WHERE id=?', (identifier,)).fetchone()
        if not row:
            raise ValueError('This conversation no longer exists. Start a new chat.')
        return dict(row) | {'messages': json.loads(row['messages'])}

    def conversation(self, identifier):
        """The conversation as shown in the chat: questions and answers with their lookups and images."""
        row = self._load(identifier)
        shown = [{'role': m['role'], 'content': m.get('display', m['content']), 'steps': m.get('steps', []), 'frames': m.get('frames', [])}
                 for m in row['messages'] if m['role'] == 'user' and 'display' in m or m['role'] == 'assistant' and m.get('final')]
        return {'id': row['id'], 'title': row['title'], 'updated': row['updated'], 'messages': shown}

    def delete(self, identifier):
        self._load(identifier)
        with self._db() as c:
            c.execute('DELETE FROM assistant_conversations WHERE id=?', (identifier,))
        return {'deleted': identifier}

    def _save(self, identifier, title, messages, created):
        now = datetime.now(timezone.utc).isoformat()
        with self._db() as c:
            c.execute('INSERT INTO assistant_conversations VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET messages=excluded.messages,updated=excluded.updated',
                      (identifier, title, created or now, now, json.dumps(messages, ensure_ascii=False)))
            c.execute('DELETE FROM assistant_conversations WHERE id NOT IN (SELECT id FROM assistant_conversations ORDER BY updated DESC LIMIT ?)', (MAX_CONVERSATIONS,))

    # --- prompt within the model's working memory -----------------------------
    def _prompt(self, stored, turn, images):
        """Build the model's messages from the stored conversation, fitted into the context budget.

        Lookup results from earlier turns are shortened before whole turns are dropped (oldest first).
        Previews stay attached for the current and the previous image turn; older ones become a note.
        """
        image_turns = sorted({m['turn'] for m in stored if m.get('image')}, reverse=True)[:2]
        def build(m):
            out = {'role': m['role'], 'content': m['content']}
            if m.get('tool_calls'):
                out['tool_calls'] = m['tool_calls']
            if m.get('tool_name'):
                out['tool_name'] = m['tool_name']
            if m.get('image'):
                data = images.get(m['image']) if m['turn'] in image_turns else None
                if data is None and m['turn'] in image_turns:
                    try:
                        data = self.look_at_frame({'frame_id': m['image']})[1]
                        images[m['image']] = data
                    except (ValueError, OSError):
                        data = None
                if data is not None:
                    out['images'] = [base64.b64encode(data).decode()]
                else:
                    out['content'] = f'[Earlier you looked at a preview of frame #{m["image"]}; it is no longer attached. Call look_at_frame again if you need to see it.]'
            return out
        messages = [build(m) for m in stored]
        turns = [m['turn'] for m in stored]
        def size():
            return sum(len(json.dumps({k: v for k, v in m.items() if k != 'images'}, ensure_ascii=False)) for m in messages) / CHARS_PER_TOKEN \
                + IMAGE_TOKENS * sum(1 for m in messages if m.get('images'))
        budget = CONTEXT - RESERVED_TOKENS
        for i, m in enumerate(messages):  # 1. shorten old lookup results
            if size() <= budget:
                break
            if turns[i] < turn and m['role'] == 'tool' and len(m['content']) > 500:
                m['content'] = m['content'][:400] + ' …(older lookup shortened; call the tool again for full details)'
        omitted = 0
        while size() > budget and turns and turns[0] < turn:  # 2. drop the oldest turns
            oldest = turns[0]
            while turns and turns[0] == oldest:
                turns.pop(0); messages.pop(0)
            omitted += 1
        note = f'\n\nThe {omitted} oldest exchange(s) of this conversation were left out to fit your memory.' if omitted else ''
        return messages, note

    # --- conversation -------------------------------------------------------
    def chat(self, data, emit):
        """Run one user turn. emit(event) receives conversation, status, tool, image, delta and answer events."""
        question = data.get('question')
        if not isinstance(question, str) or not question.strip():
            raise ValueError('Ask a question first')
        if len(question) > MAX_MESSAGE:
            raise ValueError(f'Questions are limited to {MAX_MESSAGE} characters')
        identifier = data.get('conversation_id')
        if identifier:
            row = self._load(identifier)
            stored, title, created = row['messages'], row['title'], row['created']
        else:
            identifier, stored, created = uuid.uuid4().hex, [], None
            title = ' '.join(question.split())[:80]
        state = self.status()
        if not state['available']:
            raise ValueError(state['error'])
        emit({'type': 'conversation', 'id': identifier, 'title': title})
        turn = max((m['turn'] for m in stored), default=0) + 1
        stored = list(stored)
        stored.append({'role': 'user', 'content': self._context(data.get('context')) + question.strip(), 'display': question.strip(), 'turn': turn})
        looked, steps, images, nudged = [], [], {}, False
        for step in range(MAX_STEPS):
            content, thinking, calls, usage = '', 0, [], None
            emit({'type': 'status', 'text': 'Thinking…' if step == 0 else 'Thinking about the results…'})
            messages, note = self._prompt(stored, turn, images)
            if nudged:
                messages.append({'role': 'user', 'content': NUDGE})
            for chunk in self._stream([{'role': 'system', 'content': SYSTEM + note}] + messages):
                message = chunk.get('message', {})
                if message.get('thinking'):
                    thinking += 1
                    if thinking % 40 == 0:
                        emit({'type': 'status', 'text': 'Thinking…'})
                if message.get('content'):
                    content += message['content']
                    emit({'type': 'delta', 'text': message['content']})
                calls += message.get('tool_calls') or []
                if chunk.get('error'):
                    raise ValueError('Ollama: ' + str(chunk['error']))
                if chunk.get('done'):
                    usage = chunk.get('prompt_eval_count')
            answer = re.sub(r'<think>.*?</think>', '', content, flags=re.S).strip()
            if not calls and not answer and not nudged:
                # The model reasoned until its output limit (or stopped) without answering: ask once for a direct answer.
                nudged = True
                emit({'type': 'status', 'text': 'Asking the model for a direct answer…'})
                continue
            if not calls:
                answer = answer or 'The model did not reach an answer. Try a narrower question, e.g. name the target and night.'
                stored.append({'role': 'assistant', 'content': answer, 'turn': turn, 'final': True, 'steps': steps, 'frames': looked})
                self._save(identifier, title, stored, created)
                emit({'type': 'answer', 'text': answer, 'frames': looked, 'memory': {'used': usage, 'size': CONTEXT}})
                return
            stored.append({'role': 'assistant', 'content': content, 'tool_calls': calls, 'turn': turn})
            for call in calls:
                name = call.get('function', {}).get('name')
                args = call.get('function', {}).get('arguments') or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        args = {}
                emit({'type': 'tool', 'name': name, 'args': args})
                steps.append({'name': name, 'args': args})
                image = None
                try:
                    result, image = self.run_tool(name, args)
                except (ValueError, KeyError, TypeError, OSError) as error:
                    result = {'error': str(error)}
                text = json.dumps(result, ensure_ascii=False, default=str)
                if len(text) > MAX_RESULT:
                    text = text[:MAX_RESULT] + ' …(truncated; narrow the search)'
                stored.append({'role': 'tool', 'content': text, 'tool_name': name, 'turn': turn})
                if image:
                    looked.append(args['frame_id'])
                    images[args['frame_id']] = image
                    emit({'type': 'image', 'frame_id': args['frame_id']})
                    stored.append({'role': 'user', 'content': f'[Preview image of frame #{args["frame_id"]} as requested]', 'image': args['frame_id'], 'turn': turn})
        answer = 'I needed too many lookups for this question. Please ask something narrower.'
        stored.append({'role': 'assistant', 'content': answer, 'turn': turn, 'final': True, 'steps': steps, 'frames': looked})
        self._save(identifier, title, stored, created)
        emit({'type': 'answer', 'text': answer, 'frames': looked})

    def _context(self, context):
        """A note in front of the question naming the image the user asks from; it stays in the conversation."""
        if not isinstance(context, dict) or type(context.get('frame_id')) is not int:
            return ''
        frame = next((f for f in self.catalog.snapshot()['frames'] if f['id'] == context['frame_id']), None)
        if not frame:
            return ''
        return ('[The user is asking about frame #%d, which they have selected; "this image" refers to it: %s]\n'
                % (frame['id'], json.dumps(_frame_summary(frame), ensure_ascii=False)))

    # --- tools --------------------------------------------------------------
    def run_tool(self, name, args):
        if not isinstance(args, dict):
            raise ValueError('Tool arguments must be an object')
        schema = next((t['parameters']['properties'] for t in TOOLS if t['name'] == name), None)
        if schema is not None and set(args) - set(schema):
            # Ignoring an unknown option would silently widen the search; let the model correct the call.
            raise ValueError(f'Unknown option(s) {", ".join(sorted(set(args) - set(schema)))} for {name}. Allowed: {", ".join(schema) or "none"}')
        tools = {'archive_overview': self.archive_overview, 'list_targets': self.list_targets, 'list_sessions': self.list_sessions,
                 'find_frames': self.find_frames, 'frame_details': self.frame_details, 'assess_session': self.assess_session,
                 'session_contents': self.session_contents, 'find_objects': self.find_objects}
        if name == 'look_at_frame':
            return self.look_at_frame(args)
        if name not in tools:
            raise ValueError(f'Unknown tool {name}')
        return tools[name](args), None

    def _frames(self):
        return [f for f in self.catalog.snapshot()['frames'] if f.get('present')]

    def archive_overview(self, args):
        frames = self._frames()
        lights = [f for f in frames if f['kind'] == 'LIGHT' and f['stage'] == 'RAW']
        nights = sorted({f['night'] for f in lights if f.get('night')})
        snap = self.catalog.snapshot()
        return {'frames_by_kind': dict(Counter(f['kind'] for f in frames)),
                'lights_by_stage': dict(Counter(f['stage'] for f in frames if f['kind'] == 'LIGHT')),
                'raw_light_hours': _hours(sum(f.get('exposure') or 0 for f in lights)),
                'observing_nights': len(nights), 'first_night': nights[0] if nights else None, 'last_night': nights[-1] if nights else None,
                'targets': len(snap['targets']), 'sessions': len(snap['sessions']),
                'cameras': dict(Counter(f.get('camera') or 'unknown' for f in lights).most_common(10)),
                'telescopes': dict(Counter(f.get('telescope') or 'unknown' for f in lights).most_common(10)),
                'filters': dict(Counter(f.get('filter') or 'unknown' for f in lights).most_common(15)),
                'lights_with_quality_metrics': sum(1 for f in lights if f.get('hfr') is not None or f.get('stars') is not None)}

    def list_targets(self, args):
        targets = [t for t in self.catalog.snapshot()['targets'] if _match(t['name'], args.get('name_contains'))]
        targets.sort(key=lambda t: -(t.get('exposure') or 0))
        limit = _limit(args.get('limit'), 25, 100)
        return {'matching_targets': len(targets), 'targets': [
            {'name': t['name'], 'raw_light_hours': _hours(t.get('exposure') or 0), 'lights': t.get('count'), 'filters': t.get('filters'),
             'nights': len(t.get('nights') or []), 'first': t.get('first'), 'last': t.get('last'), 'processed_results': t.get('processed_count')}
            for t in targets[:limit]]}

    def list_sessions(self, args):
        sessions = [s for s in self.catalog.snapshot()['sessions']
                    if _match(s['target'], args.get('target')) and _in_range(s.get('night'), *_nights(args))]
        sessions.sort(key=lambda s: s.get('night') or '', reverse=True)
        limit = _limit(args.get('limit'), 20, 60)
        out = []
        for s in sessions[:limit]:
            metrics = {k: _num(v.get('median')) for k, v in (s.get('metrics') or {}).items() if isinstance(v, dict) and v.get('median') is not None}
            out.append({'target': s['target'], 'night': s.get('night'), 'train': s.get('train'), 'lights': s.get('count'),
                        'hours': _hours(s.get('exposure') or 0), 'median_metrics': metrics})
        return {'matching_sessions': len(sessions), 'observing_nights': len({s['night'] for s in sessions if s.get('night')}), 'sessions': out}

    def find_frames(self, args):
        kind = (args.get('kind') or 'LIGHT').upper()
        stage = (args.get('stage') or 'RAW').upper()
        frames = [f for f in self._frames()
                  if (kind == 'ANY' or f['kind'] == kind) and (stage == 'ANY' or f['stage'] == stage)
                  and _match(f.get('target'), args.get('target')) and _match(f.get('filter'), args.get('filter'))
                  and _match(f.get('camera'), args.get('camera')) and _match(f.get('telescope'), args.get('telescope'))
                  and _in_range(f.get('night'), *_nights(args))]
        by_filter = defaultdict(lambda: {'frames': 0, 'seconds': 0})
        for f in frames:
            entry = by_filter[f.get('filter') or 'unknown']
            entry['frames'] += 1
            entry['seconds'] += f.get('exposure') or 0
        limit = _limit(args.get('limit'), 10, 40)
        sort = args.get('sort') or ''
        key = sort.lstrip('-')
        if key in METRICS or key == 'observed':
            ordered = sorted((f for f in frames if f.get(key) is not None), key=lambda f: f[key], reverse=sort.startswith('-'))
            examples = ordered[:limit]
        else:
            measured = sorted((f for f in frames if f.get('hfr') is not None), key=lambda f: f['hfr'])
            examples = measured[:limit // 2] + measured[-(limit - limit // 2):] if len(measured) > limit else measured or frames[:limit]
        nights = sorted({f['night'] for f in frames if f.get('night')})
        return {'count': len(frames), 'hours': _hours(sum(f.get('exposure') or 0 for f in frames)),
                'nights': len(nights), 'first_night': nights[0] if nights else None, 'last_night': nights[-1] if nights else None,
                'by_filter': {k: {'frames': v['frames'], 'hours': _hours(v['seconds'])} for k, v in sorted(by_filter.items())},
                'median_metrics': {m: _median(f.get(m) for f in frames) for m in METRICS},
                'example_frames': [_frame_summary(f) for f in examples]}

    def _frame(self, frame_id):
        if type(frame_id) is not int:
            raise ValueError('frame_id must be an integer')
        frame = next((f for f in self._frames() if f['id'] == frame_id), None)
        if not frame:
            raise ValueError(f'No available frame #{frame_id}')
        return frame

    def frame_details(self, args):
        frame = self._frame(args.get('frame_id'))
        out = {k: _num(v) for k, v in frame.items() if k not in {'raw', 'metric_meta', 'calibration_meta', 'mtime', 'unregistered', 'position'} and v not in (None, '')}
        units = {m: (frame.get('metric_meta') or {}).get(m, {}).get('unit') for m in METRICS if frame.get(m) is not None}
        if units:
            out['metric_units'] = units
        header = self.catalog.frame_header(frame['id'])['raw']
        wanted = ('OBJECT', 'DATE-OBS', 'EXPTIME', 'EXPOSURE', 'FILTER', 'GAIN', 'OFFSET', 'CCD-TEMP', 'SET-TEMP', 'FOCALLEN', 'FOCPOS', 'FOCUSPOS',
                  'AIRMASS', 'CENTALT', 'OBJCTALT', 'XPIXSZ', 'RA', 'DEC', 'OBJCTRA', 'OBJCTDEC', 'SITELAT', 'SITELONG', 'SWCREATE', 'BAYERPAT', 'ROTATOR', 'PIERSIDE')
        if isinstance(header, dict):
            picked = {k: header[k] for k in wanted if k in header}
            out['header'] = {k: (v.get('value') if isinstance(v, dict) else v) for k, v in picked.items()}
        return out

    def assess_session(self, args):
        night = args.get('night')
        if not isinstance(night, str) or not night:
            raise ValueError('Give the night as YYYY-MM-DD')
        rows = [f for f in self._frames() if f['kind'] == 'LIGHT' and f['stage'] == 'RAW' and not f.get('scan_error')
                and _match(f.get('target'), args.get('target')) and (f.get('night') or '') == night]
        if not rows:
            return {'lights': 0, 'note': 'No raw lights for this target and night. Use list_sessions to find exact names and nights.'}
        result = propose(rows)
        flagged = [_frame_summary(f) | {'reasons': result[f['id']]['reasons']} for f in rows if result[f['id']]['status'] == 'exclude']
        return {'target_matches': sorted({f.get('target') or '' for f in rows}), 'lights': len(rows),
                'compared': sum(1 for f in rows if result[f['id']]['compared']), 'proposed_exclusions': len(flagged), 'frames': flagged[:40],
                'note': 'Comparison is within the same night, filter, exposure and camera. Frames without metrics cannot be judged; visual problems need look_at_frame.'}

    def find_objects(self, args):
        if self.objects is None:
            raise ValueError('The object search is not available')
        if args.get('frame_id') is not None:
            found = self.objects.image(args['frame_id'])
            if not found['searched']:
                return {'searched': False, 'note': found.get('error') or 'This image was not searched for objects yet. The user can start the search on the page Objects in images.'}
            rows = [o for o in found['objects'] if (not args.get('type') or o['type'] == args['type']) and (not args.get('state') or o['state'] == args['state'])]
            return {'searched': True, 'objects_in_image': len(rows), 'states': dict(Counter(o['state'] for o in rows)),
                    'objects': [{k: o[k] for k in ('object', 'title', 'type', 'state') if o[k]} for o in rows[:40]]}
        status = self.objects.status()
        out = {'images_searched': status['searched'], 'images_not_searched': status['waiting']+status['unsolved']}
        found = self.objects.query(args.get('object') or '', args.get('type') or '', args.get('state') or '', args.get('target') or '')
        out |= {'matching_objects': found['total'], 'objects': [{k: o[k] for k in ('object', 'title', 'type', 'images', 'visible') if o[k] is not None} for o in found['objects'][:25]]}
        if args.get('object'):
            rows = [r for r in self.objects.images(args['object'], args.get('state') or '')['images'] if _match(r['target'], args.get('target'))]
            out['images'] = [{'frame_id': r['frame_id'], 'object': r['object'], 'target': r['target'], 'night': r['night'], 'filter': r['filter'], 'state': r['state']} for r in rows[:25]]
        return out

    def session_contents(self, args):
        night = args.get('night')
        if not isinstance(night, str) or not night:
            raise ValueError('Give the night as YYYY-MM-DD')
        sessions = [s for s in self.catalog.snapshot()['sessions'] if _match(s['target'], args.get('target')) and s.get('night') == night]
        if not sessions:
            return {'sessions': 0, 'note': 'No session for this target and night. Use list_sessions to find exact names and nights.'}
        def frame(c):
            return {k: v for k, v in {'file': c.get('name'), 'stage': c.get('stage'), 'filter': c.get('filter'), 'exposure_s': c.get('exposure'),
                                      'night': c.get('night'), 'folder': c.get('folder'), 'reason': c.get('reason'),
                                      'frames_in_set': c.get('count') if (c.get('count') or 1) > 1 else None}.items() if v not in (None, '')}
        out = []
        for s in sessions:
            a = s.get('association') or {}
            out.append({'target': s['target'], 'night': s['night'], 'train': s.get('train'), 'lights': s.get('count'),
                        'calibration_status': a.get('calibration_status'),
                        'calibration': [{'kind': c['kind'], 'for': c['label'], 'status': c['status'], 'evidence': c.get('evidence'), 'required': c.get('required'),
                                         'used': [frame(x) for x in c.get('chosen', [])[:6]],
                                         **({'other_candidates': len(c['alternatives'])} if c.get('alternatives') else {})} for c in a.get('calibration', [])],
                        'stacks': [{'file': Path(x['path']).name, 'filter': x.get('filter'), 'level': x.get('level'), 'input_frames': x.get('input_count'),
                                    'integration_hours': _hours(x['integration_seconds']) if x.get('integration_seconds') else None} for x in a.get('stacks', [])[:12]],
                        'processed_results': len(a.get('processed', [])), 'same_target_results': len(a.get('target_processed', [])),
                        'wbpp_logs': a.get('logs', []), 'warnings': a.get('warnings', [])})
        return {'sessions': len(out), 'details': out,
                'status_meaning': {'confirmed': 'linked by the user', 'documented': 'named in the WBPP log of a stack of these lights',
                                   'matched': 'chosen automatically as the best compatible set', 'ambiguous': 'several equally good candidates',
                                   'missing': 'nothing compatible found'}}

    def look_at_frame(self, args):
        frame = self._frame(args.get('frame_id'))
        source = Path(frame['path']).resolve()
        if not source.is_file():
            raise ValueError('The image file is currently unavailable')
        if not any(source.is_relative_to(Path(root)) for root in self.catalog.roots()):
            raise ValueError('The image is outside registered archive roots')
        image = self.thumbnailer.render(frame, 1400, 'auto')
        return {'frame': _frame_summary(frame) | {'kind': frame['kind'], 'stage': frame['stage']},
                'note': 'The auto-stretched preview follows as an image.'}, image
