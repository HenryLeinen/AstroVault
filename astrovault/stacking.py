"""Test stacks for the Best stack page, made by PixInsight.

The lights of one session and filter are calibrated and registered once. Every selection is then integrated from the same
registered files with the same settings, so that two stacks differ only in their lights. Archive files are only read.

Every stack is measured, and compared with the stack of all lights, which is made first.
"""
import atexit
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from . import measure, trails, wbpp_icon
from .sessions import compatibility

SCRIPT = Path(__file__).parent/'pixinsight'/'stack.js'
SLOT = 9                  # PixInsight keeps separate settings per instance, so the ones of the user stay unchanged
START_SECONDS = 240       # without a first sign of life PixInsight waits for something, for example a license
SILENT_SECONDS = 2700     # combining many large frames from a slow disk is the longest step without a report
FEWEST = 3
SETTINGS = 2              # increased when stacks are integrated differently; 2 added large-scale rejection
MARKER = 'astrovault-stacking.json'
WORKING = ('in', 'masters', 'flats', 'calibrated', 'registered')


def initialize(c):
    c.execute('CREATE TABLE IF NOT EXISTS stack_sets(id TEXT PRIMARY KEY, created REAL NOT NULL, data TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS stack_results(id TEXT PRIMARY KEY, set_id TEXT NOT NULL REFERENCES stack_sets(id), created REAL NOT NULL, data TEXT NOT NULL)')
    c.execute('CREATE TABLE IF NOT EXISTS stack_folder(id INTEGER PRIMARY KEY CHECK(id=1), path TEXT NOT NULL)')


def executable():
    """The PixInsight program, or None. ASTROVAULT_PIXINSIGHT names one in an unusual place."""
    chosen = os.environ.get('ASTROVAULT_PIXINSIGHT')
    if chosen:
        return chosen if Path(chosen).is_file() else None
    for path in ('/opt/PixInsight/bin/PixInsight.sh', '/Applications/PixInsight/PixInsight.app/Contents/MacOS/PixInsight',
                 'C:/Program Files/PixInsight/bin/PixInsight.exe'):
        if Path(path).is_file():
            return path
    return shutil.which('PixInsight')


def command(program, job, script=None, slot=SLOT):
    return [program, f'-n={slot}', '--automation-mode', '--no-splash', '--default-modules', '--no-startup-scripts',
            '--no-startup-gui-messages', '--no-startup-check-updates', '--no-focus-stealing', f'-r={script or SCRIPT},{job}', '--force-exit']


def environment():
    value = dict(os.environ)
    if sys.platform.startswith('linux'):
        # Without any screen: nothing appears on the desktop, and it also works on a server.
        for name in ('DISPLAY', 'WAYLAND_DISPLAY'):
            value.pop(name, None)
        value['QT_QPA_PLATFORM'] = 'offscreen'
    return value


def terminate(process):
    """Stops PixInsight with the shell script that started it; they share a process group."""
    if process.poll() is not None:
        return
    try:
        if os.name == 'posix':
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
        else:
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(process.pid)], capture_output=True)
        process.wait(10)
    except (ProcessLookupError, subprocess.TimeoutExpired):
        pass


def _days(a, b):
    return abs((date.fromisoformat(a)-date.fromisoformat(b)).days) if a and b else 10**6


class Stacking:
    def __init__(self, catalog, measurements):
        self.catalog, self.measurements = catalog, measurements
        self.lock = threading.Lock()
        self.job = None
        self.process = None
        self.stop = threading.Event()
        self.levels = {}
        atexit.register(self.close)

    def close(self):
        self.stop.set()
        if self.process:
            terminate(self.process)

    # ---- lights ---------------------------------------------------------------
    @staticmethod
    def _ids(ids):
        if not isinstance(ids, list) or not ids or len(ids) > 5000 or any(type(i) is not int for i in ids):
            raise ValueError('Choose the lights of one filter')
        return sorted(set(ids))

    def _lights(self, ids):
        ids = self._ids(ids)
        frames = {f['id']: f for f in self.catalog.snapshot()['frames']}
        lights = [frames[i] for i in ids if i in frames]
        if len(lights) != len(ids) or any(f['kind'] != 'LIGHT' or f['stage'] != 'RAW' or not f['present'] for f in lights):
            raise ValueError('Only raw lights that are in the catalog can be stacked')
        if any(f['image_index'] for f in lights):
            raise ValueError('Files with several images cannot be stacked')
        if len({(f['camera'], f['filter'], f['exposure'], f['gain'], f['offset'], f['binx'], f['readmode'], f['width'], f['height']) for f in lights}) > 1:
            raise ValueError('Lights with different filters, exposures or camera settings cannot be stacked together')
        return lights, frames

    def _rated(self, ids):
        """Transparency, noise and star width of every light that can be stacked."""
        values = self.measurements.values(ids)['frames']
        usable = {}
        for i in ids:
            v = values.get(str(i)) or {}
            if all(isinstance(v.get(k), (int, float)) and v[k] > 0 for k in ('transparency', 'noise', 'fwhm', 'background')):
                usable[i] = {'t': min(1, v['transparency']), 'noise': v['noise'], 'fwhm': v['fwhm'], 'background': v['background']}
        return usable

    def _source(self, frame):
        source = Path(frame['path']).resolve()
        if not source.is_file():
            raise ValueError(f'{source.name} cannot be reached. Is its disk connected?')
        if not any(source.is_relative_to(r) for r in self.catalog.roots()):
            raise ValueError(f'{source.name} is outside the registered archive folders')
        return source

    # ---- calibration ------------------------------------------------------------
    def _level(self, frame):
        """Median pixel level. Headers alone do not show a changed camera offset, which would ruin the stack."""
        key = (frame['id'], frame['mtime'], frame['size'])
        if key not in self.levels:
            import numpy as np
            data, _ = measure.load(self._source(frame), frame['image_index'])
            self.levels[key] = float(np.nanmedian(data[::4, ::4]))
        return self.levels[key]

    @staticmethod
    def _sets(frames, fewest=FEWEST):
        groups = {}
        for f in frames.values():
            if f['kind'] not in {'DARK', 'BIAS', 'FLAT', 'DARKFLAT'} or f['stage'] not in {'RAW', 'MASTER'} or not f['present'] or f['scan_error']:
                continue
            if f['stage'] == 'MASTER':
                key = ('master', f['id'])
            else:
                key = (f['kind'], f['night'], f['filter'] if f['kind'] == 'FLAT' else None, f['exposure'], f['camera'], f['gain'], f['offset'],
                       f['readmode'], f['binx'], f['width'], f['height'], str(Path(f['path']).parent))
            groups.setdefault(key, []).append(f)
        return [sorted(g, key=lambda f: f['id']) for k, g in groups.items() if k[0] == 'master' or len(g) >= fewest]

    def _matching(self, light, sets, kinds, settings):
        """Compatible sets, the nearest in time first, masters before raw frames."""
        found = []
        for members in sets:
            head = members[0]
            if head['kind'] in kinds:
                # A dark for flats may be stored as DARKFLAT; both must have the exposure of the frames they correct.
                seen = {**head, 'kind': 'DARK'} if head['kind'] == 'DARKFLAT' else head
                _, unknown, conflicts = compatibility(light, seen, settings)
                if not conflicts and not {'camera', 'width', 'height'} & set(unknown):
                    found.append((kinds.index(head['kind']), _days(head['night'], light['night']), head['stage'] != 'MASTER', head['id'], members))
        return [f[-1] for f in sorted(found, key=lambda f: f[:-1])]

    def _assigned(self, lights, frames):
        """Calibration frames that the user assigned to these lights: whole sets for raw frames."""
        ids = {f['id'] for f in lights}
        parents = {l['parent_id'] for l in self.catalog.links() if l['relation'] == 'calibration' and l['child_id'] in ids}
        return [s for s in self._sets(frames, fewest=1) if any(f['id'] in parents for f in s)] if parents else []

    @staticmethod
    def _misfit(light, members, settings):
        """(problem, note) for assigned frames. The user decides, except where the result would certainly be wrong."""
        head = members[0]
        _, _, conflicts = compatibility(light, {**head, 'kind': 'DARK'} if head['kind'] == 'DARKFLAT' else head, settings)
        names = {'width': 'image size', 'height': 'image size', 'binx': 'binning', 'biny': 'binning', 'readmode': 'readout mode', 'train_id': 'optical train'}
        said = lambda keys: ', '.join(dict.fromkeys(names.get(k, k) for k in conflicts if k in keys))
        wrong = said({'width', 'height', 'binx', 'biny', 'gain', 'offset', 'exposure'})
        if wrong:
            return f'Assigned by you, but not usable for these lights: different {wrong}', None
        if head['stage'] == 'RAW' and len(members) < FEWEST:
            return f'Assigned by you, but at least {FEWEST} frames are needed', None
        differs = said({'camera', 'readmode', 'temperature', 'filter', 'train_id', 'age'})
        return None, f'Different {differs}'.replace('Different age', 'Taken long before or after the lights').replace(', age', ', and taken long before or after the lights') if differs else None

    @staticmethod
    def _describe(members, light, level, problem):
        head, days = members[0], _days(members[0]['night'], light['night'])
        return {'id': head['id'], 'kind': head['kind'], 'master': head['stage'] == 'MASTER', 'count': len(members), 'night': head['night'],
                'days': None if days == 10**6 else days, 'exposure': head['exposure'], 'name': Path(head['path']).name,
                'folder': str(Path(head['path']).parent), 'level': level, 'problem': problem}

    def _flat_dark(self, flat, sets, settings, level, assigned=()):
        own = [m for m in assigned if m[0]['kind'] in {'DARKFLAT', 'BIAS'} and not self._misfit(flat, m, settings)[0]]
        for members in own+self._matching(flat, sets, ('DARKFLAT', 'DARK', 'BIAS'), settings)[:6]:
            try:
                if self._level(members[0]) < level*.7:
                    return members
            except (ValueError, OSError):
                continue
        return None

    def _calibration(self, lights, frames):
        settings, light, sets = self.catalog.settings(), lights[0], self._sets(frames)
        assigned = self._assigned(lights, frames)
        yours = {m[0]['id'] for m in assigned}
        rated = self._rated([f['id'] for f in lights])
        if not rated:
            raise ValueError('Measure the lights first')
        sky = min(v['background'] for v in rated.values())

        def dark(members):
            head = members[0]
            if head['id'] not in yours and (head['kind'] == 'DARK' and head['exposure'] is None or head['stage'] == 'RAW' and any(head[k] is None and light[k] is not None for k in ('gain', 'offset'))):
                return None, 'Its files do not record the exposure, gain and offset, so it cannot be checked', None
            level = self._level(members[0])
            return level, f'Its level ({level:,.0f}) is above the sky of your lights ({sky:,.0f}), so it was taken with other camera settings' if level > sky else None, None

        def flat(members):
            level = self._level(members[0])
            if members[0]['stage'] == 'MASTER':
                return level, None if level > 0 else 'It is empty', None
            if level > 62000:
                return level, 'It is overexposed', None
            helper = self._flat_dark(members[0], sets, settings, level, assigned)
            return level, None if helper else 'No matching flat darks or bias frames were found for these raw flats', helper

        def judge(members, check):
            mine = members[0]['id'] in yours
            wrong, note = self._misfit(light, members, settings) if mine else (None, None)
            try:
                level, problem, helper = (None, wrong, None) if wrong else check(members)
            except (ValueError, OSError) as error:
                level, problem, helper = None, str(error), None
            return {'members': members, 'helper': helper, 'info': {**self._describe(members, light, level, problem), 'assigned': mine, 'note': note}}

        darks = self._matching(light, sets, ('DARK', 'BIAS'), settings)
        # Both kinds stay visible, even if there are many darks.
        darks = [m for m in darks if m[0]['kind'] == 'DARK'][:8]+[m for m in darks if m[0]['kind'] == 'BIAS'][:6]
        flats = self._matching(light, sets, ('FLAT',), settings)[:10]
        # What the user assigned comes first, also where the headers do not agree. A dark tells more than a bias.
        first = lambda kinds, others: sorted((m for m in assigned if m[0]['kind'] in kinds), key=lambda m: (kinds.index(m[0]['kind']), m[0]['stage'] != 'MASTER', m[0]['id']))+[m for m in others if m[0]['id'] not in yours]
        with ThreadPoolExecutor(4) as pool:
            return {'dark': list(pool.map(lambda m: judge(m, dark), first(('DARK', 'BIAS'), darks))),
                    'flat': list(pool.map(lambda m: judge(m, flat), first(('FLAT',), flats)))}

    def calibration(self, ids):
        """The calibration frames that fit, with a recommendation for each kind."""
        lights, frames = self._lights(ids)
        result = {}
        for kind, options in self._calibration(lights, frames).items():
            infos = [o['info'] for o in options]
            result[kind] = {'options': infos, 'choice': next((i['id'] for i in infos if not i['problem']), None)}
        return result

    def export(self, ids, use, calibrate=True, chosen=None):
        """The lights in use, of all lights ids of a filter, as a process icon for WBPP. chosen are the calibration frames
        picked on the page, {'dark': id or None, 'flat': id or None}; otherwise those of the test stacks or the best fitting."""
        lights, frames = self._lights(ids)
        use = set(self._ids(use))
        picked = sorted((f for f in lights if f['id'] in use), key=lambda f: (f['observed'] or '', f['path']))
        if len(picked) != len(use):
            raise ValueError('Choose lights of this filter')
        files, used, left_out = [('LIGHT', self._source(f)) for f in picked], {'dark': None, 'flat': None}, []
        if calibrate:
            entry = self._find([f['id'] for f in lights])
            if entry:
                chosen = {k: (entry['calibration'][k] or {}).get('id') for k in used}
            for kind, options in self._calibration(lights, frames).items():
                fits = [o for o in options if not o['info']['problem']]
                option = next((o for o in fits if o['info']['id'] == chosen.get(kind)), None) if chosen else next(iter(fits), None)
                if not option:
                    if chosen and chosen.get(kind) is not None:
                        left_out.append(f'The chosen {kind} is not available any more')
                    continue
                sets = [option['members']]+([option['helper']] if option['helper'] else [])
                # WBPP gives lights the dark with the nearest exposure, however far away. Without darks of their own, that would be a flat dark.
                if option['helper'] and option['helper'][0]['kind'] != 'BIAS' and (used['dark'] or {}).get('kind') != 'DARK':
                    sets.pop()
                    left_out.append('The flat darks are left out, because WBPP would also use them for the lights. '+('It uses the bias frames for the flats instead' if used['dark'] else 'It does not calibrate the flats'))
                sources = [[(f['kind'], self._source(f)) for f in members] for members in sets]
                # WBPP refuses masters in other formats, and would take them for single raw frames otherwise.
                wrong = [p[0][1].name for m, p in zip(sets, sources) if m[0]['stage'] == 'MASTER' and p[0][1].suffix.lower() != '.xisf']
                if wrong:
                    left_out.append(f'{", ".join(wrong)}: WBPP accepts masters only as XISF files')
                    continue
                files += [f for s in sources for f in s]
                used[kind] = option['info']
        head = picked[0]
        nights = sorted({f['night'] for f in picked if f['night']})
        name = ' '.join(str(p) for p in (head['target'], nights[0] if nights else None, head['filter'], f'{len(picked)} lights') if p)
        content = wbpp_icon.icon(name, [(kind, path.as_posix()) for kind, path in files], f'{name}. Selected in AstroVault on {date.today()}.')
        return {'name': ''.join('-' if c in '<>:"/\\|?*' or ord(c) < 32 else c for c in name)+'.xpsm', 'content': content, 'lights': len(picked),
                'files': len({p for _, p in files}), 'calibration': used, 'left_out': left_out}

    # ---- folders ------------------------------------------------------------------
    def folder(self):
        with self.catalog.connect() as c:
            row = c.execute('SELECT path FROM stack_folder').fetchone()
        return Path(row[0]) if row else Path(self.catalog.db).resolve().parent/'stacking'

    def set_folder(self, value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError('Choose a folder')
        folder = Path(value).expanduser().resolve()
        if not folder.is_dir():
            raise ValueError('Choose an existing folder')
        if any(folder.is_relative_to(Path(r).resolve()) for r in self.catalog.roots()):
            raise ValueError('This folder belongs to your image archive. Choose one outside it, so that test stacks are not cataloged.')
        if not os.access(folder, os.W_OK):
            raise ValueError('AstroVault may not write to this folder')
        if folder != self.folder():
            with self.catalog.connect() as c:
                c.execute('INSERT INTO stack_folder VALUES(1,?) ON CONFLICT(id) DO UPDATE SET path=excluded.path', (str(folder),))
        return {'folder': str(folder), 'free': shutil.disk_usage(folder).free}

    @staticmethod
    def _owned(entry):
        """The work folder of a set, if it really is one that AstroVault made."""
        folder = Path(entry['work'])
        try:
            return folder if json.loads((folder/MARKER).read_text(encoding='utf-8')).get('id') == entry['id'] else None
        except (OSError, ValueError):
            return None

    # ---- stored sets and stacks ------------------------------------------------------
    def _stored(self, set_id):
        with self.catalog.connect() as c:
            row = c.execute('SELECT id,created,data FROM stack_sets WHERE id=?', (set_id if isinstance(set_id, str) else '',)).fetchone()
        if not row:
            raise ValueError('These lights are not prepared any more')
        return {'id': row['id'], 'created': row['created'], **json.loads(row['data'])}

    def _find(self, ids):
        with self.catalog.connect() as c:
            for row in c.execute('SELECT id,created,data FROM stack_sets ORDER BY created DESC'):
                data = json.loads(row['data'])
                if data['ids'] == ids:
                    return {'id': row['id'], 'created': row['created'], **data}
        return None

    def _keep(self, entry):
        with self.catalog.connect() as c:
            c.execute('INSERT INTO stack_sets VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data',
                      (entry['id'], entry['created'], json.dumps({k: v for k, v in entry.items() if k not in {'id', 'created'}})))

    def _results(self, set_id):
        with self.catalog.connect() as c:
            rows = c.execute('SELECT id,created,data FROM stack_results WHERE set_id=? ORDER BY created DESC', (set_id,)).fetchall()
        return [{'id': r['id'], 'created': r['created'], **json.loads(r['data'])} for r in rows]

    @staticmethod
    def _everything(entry):
        """The lights of the stack that all others are compared with."""
        return sorted(int(i) for i in entry['scales'] if int(i) not in entry.get('failed', []))

    @staticmethod
    def _older(result):
        """Whether the stack was made with other settings than the ones used now."""
        return result.get('settings', 1) != SETTINGS

    @staticmethod
    def _measured(result):
        return result.get('measured', {}).get('revision') == measure.REVISION

    def _current(self, result, searched):
        """Whether nothing can be added to the measurement, such as trails of lights that were searched later."""
        done = result.get('measured', {})
        return self._measured(result) and ('error' in done or done.get('trail_revision') == trails.REVISION and done['searched'] >= len(searched & set(result['ids'])))

    def _size(self, light, count, color):
        return int((light['width'] or 0)*(light['height'] or 0)*4*(3 if color else 1)*(count+8))

    def overview(self, ids):
        # Asked after every stack, so this does without the catalog overview, which is rebuilt after each change.
        ids = self._ids(ids)
        with self.catalog.connect() as c:
            light = c.execute('SELECT width,height,raw FROM frames WHERE id=?', (ids[0],)).fetchone()
        if not light:
            raise ValueError('Only raw lights that are in the catalog can be stacked')
        folder = self.folder()
        place = folder
        while not place.exists() and place != place.parent:
            place = place.parent
        entry = self._find(ids)
        result = {'pixinsight': executable() is not None, 'folder': str(folder), 'place': str(place), 'free': shutil.disk_usage(place).free,
                  'needed': self._size(light, len(ids), self._color(light)), 'set': None, 'job': self.status()}
        if entry:
            owned = self._owned(entry)
            found, everything = self._results(entry['id']), self._everything(entry)
            base = next((r for r in found if r['ids'] == everything and self._measured(r) and 'error' not in r['measured']), None)
            searched = set(self.measurements.trails(ids))
            stacks = [{**{k: v for k, v in r.items() if k != 'measured'}, 'exists': Path(r['path']).is_file(), 'older': self._older(r), 'base': r['ids'] == everything,
                       'measured': self._measured(r), 'current': self._current(r, searched), 'trails': r.get('measured', {}).get('trails'), 'problem': r.get('measured', {}).get('error'),
                       'quality': measure.compare(r['measured'], base['measured']) if base and self._measured(r) and 'error' not in r['measured'] else None} for r in found]
            result['set'] = {'id': entry['id'], 'created': entry['created'], 'calibration': entry['calibration'], 'failed': entry.get('failed', []),
                             'lights': everything, 'work': entry['work'],
                             'ready': bool(owned and entry.get('ready') and (owned/'registered').is_dir()), 'stacks': stacks}
        return result

    @staticmethod
    def _color(light):
        try:
            return bool(json.loads(light['raw'] or '{}').get('BAYERPAT'))
        except (ValueError, AttributeError):
            return False

    # ---- jobs --------------------------------------------------------------------------
    def running(self):
        return bool(self.job and self.job['running'])

    def status(self):
        with self.lock:
            return dict(self.job) if self.job else {'running': False}

    def cancel(self):
        self.stop.set()
        return self.status()

    def _begin(self, kind, entry, work, pixinsight=True):
        """Call with the lock held."""
        if self.running():
            raise ValueError('PixInsight is already working for AstroVault. Wait for it, or stop it.')
        if pixinsight and not executable():
            raise ValueError('PixInsight was not found on the computer running AstroVault. Set ASTROVAULT_PIXINSIGHT to its program file.')
        self.stop.clear()
        self.job = {'running': True, 'kind': kind, 'set': entry['id'], 'step': 'Starting PixInsight', 'done': 0, 'total': 0,
                    'started': time.time(), 'cancelled': False, 'error': None, 'stack': None}
        threading.Thread(target=self._work, args=(work,), daemon=True).start()
        return dict(self.job)

    def _work(self, work):
        problem = None
        try:
            stack = work()
            with self.lock:
                self.job['stack'] = stack
        except Exception as error:
            problem = str(error) or type(error).__name__
        with self.lock:
            self.job.update(running=False, cancelled=self.stop.is_set(), error=None if self.stop.is_set() else problem)

    def _run(self, folder, job):
        """Runs the PixInsight script and returns its result."""
        name, status = folder/'job.json', folder/'status.json'
        for old in (status, folder/'status.json.log'):
            old.unlink(missing_ok=True)
        name.write_text(json.dumps({**job, 'work': folder.as_posix(), 'status': status.as_posix()}), encoding='utf-8')
        call = command(executable(), name.as_posix())
        state, changed, seen = {}, time.monotonic(), None
        with open(folder/'pixinsight.log', 'wb') as log:
            self.process = process = subprocess.Popen(call, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, cwd=folder,
                                                      env=environment(), start_new_session=os.name == 'posix')
            try:
                while True:
                    ended = process.poll() is not None
                    try:
                        text = status.read_text(encoding='utf-8')
                        if text != seen:
                            state, seen, changed = json.loads(text), text, time.monotonic()
                            with self.lock:
                                self.job.update({k: state[k] for k in ('step', 'done', 'total')})
                    except (OSError, ValueError):
                        pass  # it is being replaced
                    if ended or self.stop.is_set():
                        break
                    if time.monotonic()-changed > (SILENT_SECONDS if seen else START_SECONDS):
                        raise ValueError('PixInsight does not respond. Open it once yourself to see whether it asks for something, such as a license.')
                    self.stop.wait(.3)
            finally:
                terminate(process)
                self.process = None
        if self.stop.is_set():
            raise ValueError('Stopped')
        if state.get('error') or not state.get('finished'):
            reason = state.get('error') or 'PixInsight ended unexpectedly'
            try:
                lines = [l for l in (folder/'status.json.log').read_text(encoding='utf-8', errors='replace').splitlines() if '*** Error' in l]
                reason += ': '+lines[-1].split('*** Error', 1)[1].strip(': ') if lines else ''
            except OSError:
                pass
            raise ValueError(reason)
        return state['result']

    @staticmethod
    def _link(source, target):
        """Gives a file a unique name in the work folder without copying it, where the system allows that."""
        if target.is_symlink() or target.exists():
            target.unlink()
        try:
            target.symlink_to(source)
        except OSError:
            shutil.copyfile(source, target)
        return target.as_posix()

    def prepare(self, ids, dark=None, flat=None):
        """Calibrates and registers the lights. dark and flat are ids that calibration() offered, or None."""
        lights, frames = self._lights(ids)
        ids = [f['id'] for f in lights]
        rated = self._rated(ids)
        if len(rated) < FEWEST:
            raise ValueError(f'At least {FEWEST} measured lights are needed')
        entry = self._find(ids)
        if entry:
            if {'dark': dark, 'flat': flat} != {k: (entry['calibration'][k] or {}).get('id') for k in ('dark', 'flat')}:
                raise ValueError('These lights were prepared with other calibration frames. Start over to change them.')
            dark, flat = entry['calibration']['dark'], entry['calibration']['flat']
        options = self._calibration(lights, frames)
        chosen = {}
        for kind, wanted in (('dark', dark), ('flat', flat)):
            wanted = wanted['id'] if isinstance(wanted, dict) else wanted
            chosen[kind] = None if wanted is None else next((o for o in options[kind] if o['info']['id'] == wanted), None)
            if wanted is not None and not chosen[kind]:
                raise ValueError(f'The chosen {kind} does not fit these lights')
            if chosen[kind] and chosen[kind]['info']['problem']:
                raise ValueError(f'The chosen {kind} cannot be used. {chosen[kind]["info"]["problem"]}.')
        used = [f for f in lights if f['id'] in rated]
        sources = {f['id']: self._source(f) for f in used}
        for option in chosen.values():
            for f in (option['members']+(option['helper'] or [])) if option else []:
                sources[f['id']] = self._source(f)
        pattern = measure.load(sources[used[0]['id']], 0)[1]
        if not entry:
            created, base = time.time(), self.folder()
            base.mkdir(parents=True, exist_ok=True)
            if any(base.resolve().is_relative_to(Path(r).resolve()) for r in self.catalog.roots()):
                raise ValueError('The working folder is inside your image archive. Choose another one.')
            identity = uuid.uuid4().hex[:12]
            # The sharpest clear light is the reference. Stars of all lights are brought to the brightness of the haziest one.
            reference = min(rated, key=lambda i: rated[i]['fwhm']/rated[i]['t'])
            faintest = max(.2, min(v['t'] for v in rated.values()))
            entry = {'id': identity, 'created': created, 'ids': ids, 'work': str(base/f'astrovault-{identity}'), 'reference': reference,
                     'calibration': {k: o['info'] if o else None for k, o in chosen.items()}, 'pattern': pattern,
                     'scales': {str(i): faintest/rated[i]['t'] for i in rated}, 'weights': {str(i): (rated[i]['t']/rated[i]['noise'])**2 for i in rated},
                     'sizes': {str(f['id']): f['size'] for f in used}, 'ready': False}
        folder = Path(entry['work'])
        self._unchanged(entry, frames)
        place = folder if folder.exists() else folder.parent
        needed = self._size(used[0], len(entry['scales']), pattern)
        if shutil.disk_usage(place).free < needed*1.05:
            raise ValueError(f'About {needed/1e9:.0f} GB are needed in {place}, but only {shutil.disk_usage(place).free/1e9:.0f} GB are free')

        def frames_of(option, name):
            head = option[0]
            if head['stage'] == 'MASTER':
                return {'master': sources[head['id']].as_posix()}
            return {'name': name, 'files': [self._link(sources[f['id']], folder/'in'/f'{name}-{f["id"]}{sources[f["id"]].suffix}') for f in option]}

        def work():
            # A folder without the marker is not ours; a new one is made only where nothing exists.
            if not folder.exists():
                folder.mkdir()
                (folder/MARKER).write_text(json.dumps({'id': entry['id']}), encoding='utf-8')
            if not self._owned(entry):
                raise ValueError(f'{folder} was not made by AstroVault')
            (folder/'in').mkdir(exist_ok=True)
            self._keep(entry)
            order = sorted((int(i) for i in entry['scales']), key=lambda i: (i != entry['reference'], i))
            spec = {'lights': [{'id': i, 'file': self._link(sources[i], folder/'in'/f'{i}{sources[i].suffix}'), 'scale': entry['scales'][str(i)]} for i in order]}
            if chosen['dark']:
                spec['dark'] = frames_of(chosen['dark']['members'], 'dark')
            if chosen['flat']:
                spec['flat'] = frames_of(chosen['flat']['members'], 'flat')
                if chosen['flat']['helper']:
                    spec['flatDark'] = frames_of(chosen['flat']['helper'], 'flat-dark')
            result = self._run(folder, {'cfa': entry['pattern'], 'prepare': spec})
            entry.update(ready=True, failed=sorted(result['failed']))
            self._keep(entry)
            # Only the registered lights and their reference are needed from now on.
            for name in WORKING:
                if name != 'registered':
                    shutil.rmtree(folder/name, ignore_errors=True)

        with self.lock:
            return self._begin('prepare', entry, work)

    @staticmethod
    def _unchanged(entry, frames):
        for i, size in entry['sizes'].items():
            if int(i) in frames and frames[int(i)]['size'] != size:
                raise ValueError(f'{Path(frames[int(i)]["path"]).name} has changed since the lights were prepared. Start over.')

    def stack(self, set_id, ids, label=''):
        """Integrates and measures a selection of the prepared lights. The same selection is never stacked twice."""
        entry = self._stored(set_id)
        if not isinstance(ids, list) or any(type(i) is not int for i in ids) or not isinstance(label, str):
            raise ValueError('Choose the lights to stack')
        failed = set(entry.get('failed', []))
        ids = sorted(i for i in set(ids) if str(i) in entry['scales'] and i not in failed)
        if len(ids) < FEWEST:
            raise ValueError(f'At least {FEWEST} registered lights are needed')
        everything, results = self._everything(entry), self._results(entry['id'])
        known = next((r for r in results if r['ids'] == ids and not self._older(r) and Path(r['path']).is_file()), None)
        based = any(r['ids'] == everything and not self._older(r) for r in results)
        if known and based:
            return self.measure(set_id) if not self._current(known, set(self.measurements.trails(ids))) else {'running': False, 'stack': known['id'], 'known': True}
        wanted = ([] if based or ids == everything else [(everything, 'All lights')])+([] if known else [(ids, 'All lights' if ids == everything else label[:80])])
        return self._integrate(entry, wanted, known['id'] if known else None)

    def renew(self, set_id):
        """Makes the stacks again that were made with older settings, the stack of all lights first."""
        entry = self._stored(set_id)
        everything = self._everything(entry)
        older = [(r['ids'], r['label']) for r in self._results(entry['id']) if self._older(r)]
        if not older:
            raise ValueError('All stacks were made with the current settings')
        return self._integrate(entry, sorted(older[::-1], key=lambda w: w[0] != everything))

    def _integrate(self, entry, wanted, made=None):
        folder = self._owned(entry)
        if not folder or not entry.get('ready') or any(not (folder/'registered'/f'{i}.xisf').is_file() for i in {i for w in wanted for i in w[0]}):
            raise ValueError('The registered lights are missing. Prepare them again.')

        def make(ids, label):
            identity, started = uuid.uuid4().hex[:12], time.time()
            (folder/'stacks').mkdir(exist_ok=True)
            path = folder/'stacks'/f'{identity}.xisf'
            top = max(entry['weights'][str(i)] for i in ids)
            try:
                result = self._run(folder, {'cfa': entry['pattern'], 'stack': {'output': path.as_posix(), 'lights': [
                    {'id': i, 'weight': entry['weights'][str(i)]/top} for i in ids]}})
                if not path.is_file():
                    raise ValueError('PixInsight wrote no stack')
            except Exception:
                path.unlink(missing_ok=True)
                raise
            with self.catalog.connect() as c:
                # Replaces a stack of the same lights whose file is gone or whose settings are older.
                replaced = [r for r in self._results(entry['id']) if r['ids'] == ids]
                c.executemany('DELETE FROM stack_results WHERE id=?', [(r['id'],) for r in replaced])
                c.execute('INSERT INTO stack_results VALUES(?,?,?,?)', (identity, entry['id'], time.time(), json.dumps(
                    {'ids': ids, 'label': label, 'path': str(path), 'seconds': time.time()-started, 'rejected': result['rejected'], 'settings': SETTINGS})))
            for old in replaced:
                (folder/'stacks'/f'{old["id"]}.xisf').unlink(missing_ok=True)
            return identity

        def work():
            last = made
            for ids, label in wanted:
                last = make(ids, label)
                self._judge(entry)
            return last

        with self.lock:
            return self._begin('stack', entry, work)

    def _judge(self, entry):
        """Measures the stacks that are not measured yet."""
        lights = self.measurements.trails(entry['ids'])
        waiting = [r for r in self._results(entry['id']) if not self._current(r, set(lights)) and Path(r['path']).is_file()]
        for done, result in enumerate(waiting):
            if self.stop.is_set():
                raise ValueError('Stopped')
            with self.lock:
                self.job.update(step='Measuring the stack' if len(waiting) == 1 else 'Measuring stacks', done=done, total=0 if len(waiting) == 1 else len(waiting))
            try:
                pixels = measure.load(result['path'])[0]
                found = measure.measure_stack(pixels)
                members = [lights[i] for i in result['ids'] if i in lights]
                found.update(trails=trails.left_over(pixels, found['shapes'], members), searched=len(members), trail_revision=trails.REVISION)
            except ValueError as error:
                found = {'error': str(error)}
            data = {k: v for k, v in result.items() if k not in {'id', 'created'}}
            with self.catalog.connect() as c:
                c.execute('UPDATE stack_results SET data=? WHERE id=?', (json.dumps({**data, 'measured': {**found, 'revision': measure.REVISION}}), result['id']))

    def measure(self, set_id):
        """Measures stacks that were made before, for example by an older version."""
        entry = self._stored(set_id)
        with self.lock:
            return self._begin('stack', entry, lambda: self._judge(entry), pixinsight=False)

    def remove(self, set_id, what, stack=None):
        """what: 'working' keeps the stacks, 'stack' removes one of them, 'all' starts over."""
        entry = self._stored(set_id)
        with self.lock:
            if self.running():
                raise ValueError('Wait until PixInsight has finished')
            folder = self._owned(entry)
            if what == 'stack':
                found = next((r for r in self._results(entry['id']) if r['id'] == stack), None)
                if not found:
                    raise ValueError('This stack does not exist any more')
                if found['ids'] == self._everything(entry) and len(self._results(entry['id'])) > 1:
                    raise ValueError('The other stacks are compared with the stack of all lights, so it is removed last')
                if folder:
                    (folder/'stacks'/f'{found["id"]}.xisf').unlink(missing_ok=True)
                with self.catalog.connect() as c:
                    c.execute('DELETE FROM stack_results WHERE id=?', (found['id'],))
            elif what == 'working':
                for name in WORKING if folder else ():
                    if (folder/name).is_dir():
                        shutil.rmtree(folder/name)
                entry['ready'] = False
                self._keep(entry)
            elif what == 'all':
                if not folder and Path(entry['work']).exists():
                    raise ValueError(f'{entry["work"]} was not made by AstroVault')
                if not folder and not Path(entry['work']).parent.is_dir():
                    raise ValueError('The working folder cannot be reached. Is its disk connected?')
                if folder:
                    shutil.rmtree(folder)
                with self.catalog.connect() as c:
                    c.execute('DELETE FROM stack_results WHERE set_id=?', (entry['id'],))
                    c.execute('DELETE FROM stack_sets WHERE id=?', (entry['id'],))
            else:
                raise ValueError('Unknown request')
        return {'removed': what}
