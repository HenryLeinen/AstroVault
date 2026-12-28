"""Searches the lights of a session for moving objects in the background, and keeps what was found.

Tables in the catalog database:
  moving_searches  one row per searched session: which lights were used, and where they lie on the sky
  moving_objects   the objects found, with their positions, speed and two small pictures
"""
import contextlib
import io
import json
import math
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import measure, moving, platesolve, skyobjects
from .archive import session_ref
from .objects import SUFFIXES

WORKERS = 4
# SkyBoT of the IMCCE (Paris Observatory) knows the positions of all numbered and unnumbered asteroids and comets at any time.
SKYBOT = 'https://ssp.imcce.fr/webservices/skybot/api/conesearch.php'
NEAR = 25.0               # arcsec; positions are asked for the center of the Earth, which shifts main-belt objects by up to 9
LARGEST = 36000           # arcsec, the largest radius SkyBoT accepts


def initialize(c):
    c.execute('''CREATE TABLE IF NOT EXISTS moving_searches(session TEXT PRIMARY KEY, lights TEXT NOT NULL, revision INTEGER NOT NULL, searched TEXT NOT NULL,
        used INTEGER NOT NULL, problems TEXT NOT NULL, reference INTEGER, width INTEGER, height INTEGER, solution TEXT, unsolved TEXT, named TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS moving_objects(id INTEGER PRIMARY KEY, session TEXT NOT NULL REFERENCES moving_searches(session), signal REAL NOT NULL,
        detections INTEGER NOT NULL, covered INTEGER NOT NULL, started REAL NOT NULL, ended REAL NOT NULL, ra REAL, dec REAL, ra_end REAL, dec_end REAL,
        pixels_per_minute REAL NOT NULL, arcsec_per_minute REAL, angle REAL, positions TEXT NOT NULL, picture BLOB, overview BLOB, name TEXT, details TEXT)''')
    c.execute('CREATE INDEX IF NOT EXISTS moving_objects_session ON moving_objects(session)')


def _png(values, path=None):
    """A small picture; with a path, thin marks beside both ends of the way the object took."""
    import numpy as np
    from PIL import Image, ImageDraw
    low, high = np.percentile(values, [25, 99.7])
    image = Image.fromarray((np.clip((values-low)/max(high-low, 1e-6), 0, 1)**0.8*255).astype(np.uint8))
    if path:
        image = image.convert('RGB')
        draw = ImageDraw.Draw(image)
        for x, y in (path[0], path[-1]):
            draw.ellipse((x-9, y-9, x+9, y+9), outline=(255, 180, 60))
    data = io.BytesIO()
    image.save(data, 'PNG', optimize=True)
    return data.getvalue()


def _motion(ra, dec, ra_end, dec_end, minutes):
    """Arcseconds per minute and position angle: 0° north, 90° east."""
    east = ((ra_end-ra+180) % 360-180)*math.cos(math.radians((dec+dec_end)/2))*3600
    north = (dec_end-dec)*3600
    return math.hypot(east, north)/max(minutes, 1e-6), math.degrees(math.atan2(east, north)) % 360


def _degrees(text, hours=False):
    parts = [float(p) for p in str(text).replace('+', '').replace('-', '').split()]
    value = sum(p/60**n for n, p in enumerate(parts))
    return value*15 if hours else -value if str(text).strip().startswith('-') else value


class Movers:
    def __init__(self, catalog, measurements):
        self.catalog = catalog
        self.measurements = measurements  # shares its limit for decoded pixels
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.job = None

    # --- sessions --------------------------------------------------------------
    def _lights(self, ref):
        """The lights of a session that can be compared: those of the most common image size, without copies."""
        snapshot = self.catalog.snapshot()
        session = next((s for s in snapshot['sessions'] if session_ref(s) == ref), None)
        if session is None:
            raise ValueError('This session is no longer available; refresh the archive')
        return session, self._usable(session, {f['id']: f for f in snapshot['frames']})

    @staticmethod
    def _usable(session, frames):
        wanted = set(session['frame_ids'])
        lights, times, sizes = [], set(), {}
        for f in sorted((frames[i] for i in wanted if i in frames), key=lambda f: (str(f['observed']), f['path'])):
            when = moving.middle_time(f['observed'], f['exposure'])
            if when is None or not f['present'] or f['scan_error'] or f['stage'] != 'RAW' or Path(f['path']).suffix.lower() not in SUFFIXES or (when, f['filter']) in times:
                continue
            times.add((when, f['filter']))
            lights.append({k: f[k] for k in ('id', 'path', 'image_index', 'width', 'height', 'exposure', 'mtime')} | {'time': when})
            size = f['width'], f['height']
            sizes[size] = sizes.get(size, 0)+1
        common = max(sizes, key=sizes.get, default=None)
        return [l for l in lights if (l['width'], l['height']) == common]

    def _waiting(self):
        """Sessions with enough lights that were not searched yet, or have changed since then: [(session, lights)]."""
        snapshot = self.catalog.snapshot()
        frames = {f['id']: f for f in snapshot['frames']}
        with self.catalog.connect() as c:
            done = {r['session']: (r['revision'], set(json.loads(r['lights']))) for r in c.execute('SELECT session,revision,lights FROM moving_searches')}
        result = []
        for session in snapshot['sessions']:
            lights = self._usable(session, frames)
            if len(lights) >= moving.MIN_LIGHTS and done.get(session_ref(session)) != (moving.REVISION, {l['id'] for l in lights}):
                result.append((session, lights))
        return result

    def running(self):
        return bool(self.job and self.job['running'])

    def status(self):
        with self.lock:
            return dict(self.job) if self.job else {'running': False}

    def cancel(self):
        self.stop.set()
        return self.status()

    # --- the job ---------------------------------------------------------------
    def start(self, ref=None, everything=False):
        """Searches one session, or all sessions that were not searched yet."""
        if everything:
            chosen = self._waiting()
            if not chosen:
                raise ValueError('All sessions with enough lights have been searched')
        elif not isinstance(ref, str):
            raise ValueError('Choose a session')
        else:
            chosen = [self._lights(ref)]
            if len(chosen[0][1]) < moving.MIN_LIGHTS:
                raise ValueError(f'At least {moving.MIN_LIGHTS} raw lights in XISF or FITS format, with their time, are needed')
        with self.lock:
            if self.running():
                raise ValueError('Another session is being searched. Wait for it, or stop the search.')
            self.stop.clear()
            self.job = {'running': True, 'session': None, 'title': '', 'step': 'Starting', 'done': 0, 'total': 0, 'sessions': len(chosen), 'finished': 0,
                        'found': 0, 'failed': [], 'cancelled': False, 'error': None}
            threading.Thread(target=self._work, args=(chosen, [Path(p) for p in self.catalog.roots()]), daemon=True).start()
            return dict(self.job)

    def _report(self, step, done=0, total=0):
        with self.lock:
            self.job.update(step=step, done=done, total=total)

    def _work(self, chosen, roots):
        for session, lights in chosen:
            if self.stop.is_set():
                break
            title = f"{session['target']} · {session['night']}"
            with self.lock:
                self.job.update(session=session_ref(session), title=title)
            problem = self._search(session_ref(session), lights, roots)
            with self.lock:
                self.job['finished'] += not self.stop.is_set()
                if problem:
                    self.job['failed'].append({'title': title, 'error': problem})
                    if len(chosen) == 1:
                        self.job['error'] = problem
        with self.lock:
            self.job.update(running=False, cancelled=self.stop.is_set())

    def _search(self, ref, lights, roots):
        """Searches one session and stores the result. Returns what went wrong."""

        @contextlib.contextmanager
        def read(light):
            with self.measurements.decoding(light, roots) as source:
                yield measure.load(source, light['image_index'])
        try:
            found = moving.search(lights, read, WORKERS, self._report, self.stop.is_set)
            if not self.stop.is_set() and not found['lights']:
                raise ValueError('No light could be used. First problem: '+next(iter(found['problems'].values()), 'unknown'))
            if not self.stop.is_set():
                solution, unsolved = None, None
                if found['objects']:
                    self._report('Finding the sky position')
                    light = next(l for l in lights if l['id'] == found['reference'])
                    solution, unsolved = self._position(light, roots)
                if not self.stop.is_set():
                    self._save(ref, lights, found, solution, unsolved)
                    with self.lock:
                        self.job['found'] += len(found['objects'])
        except Exception as error:
            return str(error) or type(error).__name__
        return None

    def _position(self, light, roots):
        """The solution of the reference light, from the file or from PixInsight, or why there is none."""
        with self.measurements.decoding(light, roots) as source:
            solution = skyobjects.read(source, light['image_index'])
        if solution:
            return solution, None
        answer = {}
        try:
            platesolve.solve([{'id': light['id'], 'path': Path(light['path']).as_posix(), 'index': light['image_index']}], self.stop,
                             lambda identifier, points, error: answer.update(points=points, error=error), platesolve.QUICK_SLOT)
            if answer.get('points'):
                return skyobjects.fit(answer['points'])[0], None
        except ValueError as error:
            return None, str(error)
        return None, answer.get('error') or 'PixInsight found no sky position'

    def _save(self, ref, lights, found, solution, unsolved):
        width, height = lights[0]['width'], lights[0]['height']
        rows = []
        for o in found['objects']:
            minutes = (o['end']-o['start'])/60
            sky, speed, angle = [None]*4, None, None
            if solution:
                sky = [float(v) for v in (*skyobjects.to_sky(solution, *o['from']), *skyobjects.to_sky(solution, *o['to']))]
                speed, angle = _motion(*sky, minutes)
            rows.append((ref, o['signal'], o['detections'], o['covered'], o['start'], o['end'], *sky, o['speed'], speed, angle, json.dumps(o['lights']),
                         _png(o['picture']), _png(o['overview'], o['overview_path'])))
        with self.catalog.connect() as c:
            c.execute('DELETE FROM moving_objects WHERE session=?', (ref,))
            c.execute('INSERT OR REPLACE INTO moving_searches VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL)',
                      (ref, json.dumps([l['id'] for l in lights]), moving.REVISION, datetime.now().strftime('%Y-%m-%dT%H:%M:%S'), found['lights'],
                       json.dumps([{'id': i, 'error': e} for i, e in found['problems'].items()]), found['reference'], width, height,
                       json.dumps(solution) if solution else None, unsolved))
            c.executemany('''INSERT INTO moving_objects(session,signal,detections,covered,started,ended,ra,dec,ra_end,dec_end,pixels_per_minute,arcsec_per_minute,angle,
                positions,picture,overview) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', rows)

    # --- queries ---------------------------------------------------------------
    def overview(self):
        """The searched sessions by reference, everything found in them, and how many sessions are left."""
        waiting = len(self._waiting())
        with self.catalog.connect() as c:
            objects = [dict(r) for r in c.execute('SELECT id,session,signal,started,pixels_per_minute,arcsec_per_minute,angle,name FROM moving_objects ORDER BY started DESC,signal DESC')]
            return {'waiting': waiting, 'objects': objects, 'searches': {r['session']: {'searched': r['searched'], 'objects': r['objects']} for r in c.execute(
                'SELECT s.session,s.searched,(SELECT COUNT(*) FROM moving_objects o WHERE o.session=s.session) AS objects FROM moving_searches s')}}

    def session(self, ref):
        _, lights = self._lights(ref)
        with self.catalog.connect() as c:
            search = c.execute('SELECT * FROM moving_searches WHERE session=?', (ref,)).fetchone()
            rows = [dict(r) for r in c.execute('''SELECT id,signal,detections,covered,started,ended,ra,dec,ra_end,dec_end,pixels_per_minute,arcsec_per_minute,angle,positions,
                name,details FROM moving_objects WHERE session=? ORDER BY signal DESC,id''', (ref,))]
        result = {'session': ref, 'lights': len(lights), 'enough': len(lights) >= moving.MIN_LIGHTS, 'search': None, 'objects': []}
        if search:
            for r in rows:
                r['positions'], r['details'] = json.loads(r['positions']), json.loads(r['details'] or 'null')
            result.update(objects=rows, search={'searched': search['searched'], 'used': search['used'], 'problems': json.loads(search['problems']), 'solved': bool(search['solution']),
                                                'unsolved': search['unsolved'], 'named': search['named'],
                                                'current': search['revision'] == moving.REVISION and set(json.loads(search['lights'])) == {l['id'] for l in lights}})
        return result

    def marks(self, identifier):
        """Where moving objects lie in one light."""
        with self.catalog.connect() as c:
            rows = c.execute('''SELECT o.id,o.session,o.name,json_extract(p.value,'$.x') AS x,json_extract(p.value,'$.y') AS y,
                (SELECT COUNT(*) FROM moving_objects b WHERE b.session=o.session AND (b.signal>o.signal OR b.signal=o.signal AND b.id<=o.id)) AS number
                FROM moving_objects o,json_each(o.positions) p WHERE json_extract(p.value,'$.id')=? ORDER BY number''', (identifier,)).fetchall()
            size = c.execute('SELECT width,height FROM frames WHERE id=?', (identifier,)).fetchone()
        return {'width': size['width'] if size else None, 'height': size['height'] if size else None, 'marks': [dict(r) for r in rows]}

    def picture(self, identifier, kind):
        if kind not in {'picture', 'overview'}:
            raise ValueError('Unknown picture')
        with self.catalog.connect() as c:
            row = c.execute(f'SELECT {kind} FROM moving_objects WHERE id=?', (identifier,)).fetchone()
        return row[0] if row else None

    # --- names -----------------------------------------------------------------
    def names(self, ref):
        """Asks SkyBoT which known objects were in the field. Sends the center and size of the field and one time, nothing else."""
        with self.catalog.connect() as c:
            search = c.execute('SELECT * FROM moving_searches WHERE session=?', (ref,)).fetchone()
            rows = c.execute('SELECT * FROM moving_objects WHERE session=? ORDER BY signal DESC', (ref,)).fetchall()
        if not search or not rows:
            raise ValueError('Search this session for moving objects first')
        if not search['solution']:
            raise ValueError('Without a sky position the objects cannot be looked up')
        solution = json.loads(search['solution'])
        width, height = search['width'], search['height']
        ra, dec = skyobjects.to_sky(solution, (width-1)/2, (height-1)/2)
        moment = (min(r['started'] for r in rows)+max(r['ended'] for r in rows))/2
        radius = min(math.hypot(width, height)/2*skyobjects.scale(solution)*1.1, LARGEST)
        known, taken = self._ask(float(ra), float(dec), radius, moment), set()
        named = []
        for r in rows:
            part = (moment-r['started'])/max(r['ended']-r['started'], 1e-6)
            at_ra, at_dec = r['ra']+part*((r['ra_end']-r['ra']+180) % 360-180), r['dec']+part*(r['dec_end']-r['dec'])
            east = r['arcsec_per_minute']*60*math.sin(math.radians(r['angle']))
            north = r['arcsec_per_minute']*60*math.cos(math.radians(r['angle']))
            best = None
            for n, k in enumerate(known):
                away = math.hypot(((k['ra']-at_ra+180) % 360-180)*math.cos(math.radians(at_dec)), k['dec']-at_dec)*3600
                # The place on the turning Earth also changes the apparent speed a little.
                if n not in taken and away < NEAR+k['error'] and math.hypot(k['east']-east, k['north']-north) < 4+0.15*math.hypot(east, north) and (best is None or away < best[0]):
                    best = away, n
            if best:
                taken.add(best[1])
                k = known[best[1]]
                named.append((k['name'], json.dumps({'class': k['class'], 'magnitude': k['magnitude'], 'away': round(best[0], 1)}), r['id']))
            else:
                named.append((None, None, r['id']))
        with self.catalog.connect() as c:
            c.executemany('UPDATE moving_objects SET name=?,details=? WHERE id=?', named)
            c.execute('UPDATE moving_searches SET named=? WHERE session=?', (datetime.now().strftime('%Y-%m-%dT%H:%M:%S'), ref))
        return self.session(ref)

    def _ask(self, ra, dec, radius, moment):
        when = datetime.fromtimestamp(moment, timezone.utc)
        values = {'-ep': f'{when.timestamp()/86400+2440587.5:.5f}', '-ra': f'{ra:.4f}', '-dec': f'{dec:.4f}', '-rs': f'{radius:.0f}', '-mime': 'json', '-output': 'all',
                  '-loc': '500', '-objFilter': '101'}
        request = urllib.request.Request(SKYBOT+'?'+urllib.parse.urlencode(values), headers={'User-Agent': 'asteroid-lookup'})
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                text = response.read(20_000_000).decode('utf-8', 'replace')
        except OSError as error:
            raise ValueError(f'The SkyBoT service cannot be reached: {error}') from None
        try:
            answer = json.loads(text or '[]')
        except ValueError:
            raise ValueError('The SkyBoT service gave no usable answer. Try again later.') from None
        if not isinstance(answer, list):
            raise ValueError('The SkyBoT service gave no usable answer. Try again later.')
        known = []
        for k in answer:
            try:
                number = k.get('Num')
                known.append({'name': f"({number}) {k['Name']}" if number else k['Name'], 'class': k.get('Class'), 'magnitude': k.get('VMag (mag)'),
                              'ra': _degrees(k['RA (hms)'], True), 'dec': _degrees(k['DEC (dms)']), 'error': min(float(k.get('Err (arcsec)') or 0), 60),
                              'east': float(k['dRA (arcsec/h)']), 'north': float(k['dDEC (arcsec/h)'])})
            except (KeyError, TypeError, ValueError):
                continue
        return known
