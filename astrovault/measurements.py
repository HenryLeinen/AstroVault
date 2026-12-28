"""Stored image measurements and the background job that takes them."""
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

from . import measure, trails

WORKERS = 4
PIXELS = 110_000_000      # pixels decoded at the same time, which keeps the job within about 4 GB of memory
SAVE_SECONDS = 15         # every save makes the catalog rebuild its overview, so results are saved in batches
MAX_IMAGES = 20000
BACKGROUND_SAVE_SECONDS = 120  # nobody waits for these, so the catalog may be rebuilt less often


def initialize(c):
    c.execute('CREATE TABLE IF NOT EXISTS measurements(frame_id INTEGER PRIMARY KEY REFERENCES frames(id), mtime INTEGER, size INTEGER, revision INTEGER NOT NULL, data TEXT NOT NULL, stars TEXT NOT NULL)')


def measurable(frame):
    return frame['kind'] == 'LIGHT' and frame['stage'] in {'RAW', 'MASTER'}


def group(frame):
    """Star flux is comparable only between raw lights taken with the same settings."""
    return tuple(frame[k] for k in ('target', 'camera', 'telescope', 'filter', 'exposure', 'gain', 'offset', 'binx', 'readmode', 'width', 'height'))


class Measurements:
    def __init__(self, catalog):
        self.catalog = catalog
        self.lock = threading.Lock()
        self.job = None
        self.stop = threading.Event()
        self.room = threading.Condition()
        self.pixels = 0
        self.scales, self.scales_lock = {}, threading.Lock()
        # Lights measured without anybody waiting for them. They give way to a scan and to measurements started by the user.
        self.busy = lambda: False
        self.queue, self.queue_lock = {}, threading.Lock()
        self.background, self.background_stop = None, threading.Event()

    def _ids(self, value):
        if not isinstance(value, list) or not value or len(value) > MAX_IMAGES or any(type(i) is not int for i in value):
            raise ValueError('Choose images to measure')
        return list(dict.fromkeys(value))

    def _rows(self, ids):
        rows = []
        with self.catalog.connect() as c:
            for start in range(0, len(ids), 500):
                part = ids[start:start+500]
                marks = ','.join('?'*len(part))
                rows += [dict(r) for r in c.execute(
                    f'SELECT f.*,m.mtime AS m_mtime,m.size AS m_size,m.revision AS m_revision,m.data AS m_data,m.stars AS m_stars,o.kind AS o_kind,o.stage AS o_stage '
                    f'FROM frames f LEFT JOIN measurements m ON m.frame_id=f.id LEFT JOIN frame_classifications o ON o.frame_id=f.id WHERE f.unregistered=0 AND f.id IN ({marks})', part)]
        for r in rows:
            r['kind'], r['stage'] = r['o_kind'] or r['kind'], r['o_stage'] or r['stage']
            # A changed file, or a changed method, makes the old values worthless. The scanner marks files to reread with mtime −1.
            r['current'] = r['m_data'] is not None and r['m_revision'] == measure.REVISION and r['m_size'] == r['size'] and r['mtime'] in {r['m_mtime'], -1}
        return rows

    def values(self, ids):
        """{'frames': {id: metrics}, 'transparency': …} for the given images; unmeasured ones are left out."""
        rows = self._rows(self._ids(ids))
        result, groups = {}, {}
        for r in rows:
            if not r['current']:
                continue
            result[r['id']] = data = json.loads(r['m_data'])
            if data.pop('trail_revision', None) != trails.REVISION:
                data.pop('trail', None), data.pop('trails', None)
            if r['stage'] == 'RAW' and 'error' not in result[r['id']]:
                groups.setdefault(group(r), {})[r['id']] = r
        # Matching stars takes a moment, so it waits until all frames are there.
        if not self.running():
            for members in groups.values():
                if len(members) > 1:
                    for i, found in self._transparency(members).items():
                        result[i]['transparency'], result[i]['matched_stars'] = found['value'], found['pairs']
        return {'frames': {str(k): v for k, v in result.items()}}

    def trails(self, ids):
        """The trails and stars of those lights that were searched for trails."""
        return {r['id']: {'id': r['id'], 'trails': json.loads(r['m_data']).get('trails') or [], 'stars': json.loads(r['m_stars']), 'height': json.loads(r['m_data'])['height']}
                for r in self._rows(ids) if r['current'] and self._searched(r) and 'error' not in json.loads(r['m_data'])}

    @staticmethod
    def _searched(row):
        """Whether trails need no search any more. Stacks are checked on their own, unreadable images never."""
        if row['stage'] != 'RAW':
            return True
        data = json.loads(row['m_data'])
        return 'error' in data or data.get('trail_revision') == trails.REVISION

    def _transparency(self, members):
        key = tuple(sorted((i, r['m_mtime'], r['m_size']) for i, r in members.items()))
        with self.scales_lock:
            if key not in self.scales:
                if len(self.scales) >= 32:
                    self.scales.pop(next(iter(self.scales)))
                self.scales[key] = measure.transparency({i: json.loads(r['m_stars']) for i, r in members.items()})
            return self.scales[key]

    def running(self):
        return bool(self.job and self.job['running'])

    def status(self):
        with self.lock:
            job = dict(self.job) if self.job else {'running': False}
        with self.queue_lock:
            job['background'] = {**self.background, 'waiting': self.running() or self.busy()} if self.background else {'running': False}
        return job

    def cancel(self):
        self.stop.set()
        return self.status()

    def start(self, ids, again=False):
        ids = self._ids(ids)
        with self.lock:
            if self.running():
                raise ValueError('Images are already being measured. Wait for them, or stop the measurement.')
            rows = self._rows(ids)
            if any(not measurable(r) for r in rows):
                raise ValueError('Only raw lights and stacked lights can be measured')
            waiting = [r for r in rows if again or not r['current'] or not self._searched(r)]
            self.stop.clear()
            self.job = {'running': bool(waiting), 'total': len(waiting), 'done': 0, 'failed': 0, 'errors': [], 'started': time.time(), 'cancelled': False, 'error': None}
            if waiting:
                threading.Thread(target=self._work, args=(waiting, [Path(p) for p in self.catalog.roots()]), daemon=True).start()
            return dict(self.job)

    @contextmanager
    def decoding(self, row, roots):
        """The image file, once there is room in memory for its pixels. Everything that reads whole images shares this limit."""
        size = min(int((row['width'] or 6000)*(row['height'] or 4000)), PIXELS)
        with self.room:
            self.room.wait_for(lambda: self.pixels == 0 or self.pixels+size <= PIXELS)
            self.pixels += size
        try:
            source = Path(row['path']).resolve()
            if not source.is_file():
                raise OSError('The file cannot be reached. Is its disk connected?')
            if not any(source.is_relative_to(root) for root in roots):
                raise OSError('The file is outside the registered archive folders')
            yield source
        finally:
            with self.room:
                self.pixels -= size
                self.room.notify_all()

    def _measure(self, row, roots):
        with self.decoding(row, roots) as source:
            pixels, pattern = measure.load(source, row['image_index'])
            data, stars = measure.measure(pixels, pattern)
            if row['stage'] == 'RAW':
                try:
                    found = trails.detect(pixels, pattern)
                    data.update(trail=trails.level(found), trails=found)
                except ValueError:
                    data['trail'] = None
                data['trail_revision'] = trails.REVISION
            return data, stars

    def _record(self, row, roots):
        """The database row of one measured image, and what went wrong."""
        message = None
        try:
            data, stars = self._measure(row, roots)
        except OSError as error:
            return None, str(error)  # Not stored: the file may be readable next time.
        except Exception as error:
            message = str(error) or type(error).__name__
            data, stars = {'error': message}, []
        return (row['id'], row['mtime'], row['size'], measure.REVISION, json.dumps(data), json.dumps(stars)), message

    def waiting(self):
        """Raw lights without current measurements, newest first."""
        with self.catalog.connect() as c:
            return {r['id']: dict(r) for r in c.execute('''SELECT f.id,f.path,f.image_index,f.mtime,f.size,f.width,f.height,'RAW' AS stage
                FROM frames f LEFT JOIN measurements m ON m.frame_id=f.id LEFT JOIN frame_classifications o ON o.frame_id=f.id
                WHERE f.unregistered=0 AND f.present=1 AND f.scan_error IS NULL AND COALESCE(o.kind,f.kind)='LIGHT' AND COALESCE(o.stage,f.stage)='RAW'
                AND NOT (m.frame_id IS NOT NULL AND m.revision=? AND m.size=f.size AND f.mtime IN (m.mtime,-1)
                         AND (json_extract(m.data,'$.error') IS NOT NULL OR COALESCE(json_extract(m.data,'$.trail_revision'),0)=?))
                ORDER BY f.observed DESC''', (measure.REVISION, trails.REVISION))}

    def measure_waiting(self, known=None):
        """Measure all waiting lights in the background; with known ids, only those that are not among them."""
        rows = self.waiting()
        roots = [Path(p) for p in self.catalog.roots()]
        there = [r for r in roots if r.is_dir()]
        with self.queue_lock:
            running = bool(self.background and self.background['running'])
            chosen = {i: r for i, r in rows.items() if known is None or i not in known or i in self.queue}
            reachable = {i: r for i, r in chosen.items() if any(Path(r['path']).is_relative_to(root) for root in there)}
            added = [i for i in reachable if i not in self.queue]
            self.queue.update(reachable)  # also refreshes files that changed while they waited
            if not running and reachable:
                self.background_stop.clear()
                self.background = {'running': True, 'total': 0, 'done': 0, 'failed': 0, 'errors': [], 'seconds': 0, 'cancelled': False, 'error': None}
                threading.Thread(target=self._background, daemon=True).start()
            if self.background:
                self.background['total'] += len(added)
        return {'added': len(added), 'offline': len(chosen)-len(reachable)}

    def cancel_background(self):
        self.background_stop.set()
        with self.queue_lock:
            self.queue.clear()
        return self.status()

    def _background(self):
        results, saved, active = [], time.monotonic(), 0
        if sys.platform == 'linux':
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 10)  # this thread and those it starts

        def work():
            nonlocal results, saved, active
            while not self.background_stop.is_set():
                if self.running() or self.busy():
                    self.background_stop.wait(0.5)
                    continue
                with self.queue_lock:
                    if not self.queue:
                        return
                    row = self.queue.pop(next(iter(self.queue)))
                started, batch = time.monotonic(), None
                record, message = self._record(row, [Path(p) for p in self.catalog.roots()])
                with self.queue_lock:
                    active += (time.monotonic()-started)/WORKERS
                    if record:
                        results.append(record)
                    if time.monotonic()-saved > BACKGROUND_SAVE_SECONDS:
                        batch, results, saved = results, [], time.monotonic()
                    self.background['done'] += 1
                    self.background['seconds'] = active
                    if message:
                        self.background['failed'] += 1
                        if len(self.background['errors']) < 20:
                            self.background['errors'].append({'path': row['path'], 'error': message})
                if batch:
                    self._save(batch)

        problem = None
        while True:
            try:
                with ThreadPoolExecutor(WORKERS) as pool:
                    for future in [pool.submit(work) for _ in range(WORKERS)]:
                        future.result()
                batch, results = results, []
                self._save(batch)
            except Exception as error:
                problem = str(error) or type(error).__name__
            with self.queue_lock:
                if problem or self.background_stop.is_set():
                    self.queue.clear()
                if not self.queue:
                    self.background.update(running=False, cancelled=self.background_stop.is_set() and not problem, error=problem)
                    return

    def _save(self, results):
        if results:
            with self.catalog.connect() as c:
                c.executemany('INSERT INTO measurements VALUES(?,?,?,?,?,?) ON CONFLICT(frame_id) DO UPDATE SET mtime=excluded.mtime,size=excluded.size,revision=excluded.revision,data=excluded.data,stars=excluded.stars', results)

    def _work(self, rows, roots):
        results, saved, guard = [], time.monotonic(), threading.Lock()

        def one(row):
            nonlocal results, saved
            if self.stop.is_set():
                return
            record, message = self._record(row, roots)
            batch = None
            with guard:
                if record:
                    results.append(record)
                if time.monotonic()-saved > SAVE_SECONDS:
                    batch, results, saved = results, [], time.monotonic()
            if batch:
                self._save(batch)
            with self.lock:
                self.job['done'] += 1
                if message:
                    self.job['failed'] += 1
                    if len(self.job['errors']) < 20:
                        self.job['errors'].append({'path': row['path'], 'error': message})

        problem = None
        try:
            with ThreadPoolExecutor(WORKERS) as pool:
                for future in [pool.submit(one, r) for r in rows]:
                    future.result()
        except Exception as error:
            problem = str(error)
            self.stop.set()
        try:
            self._save(results)
        except Exception as error:
            problem = problem or str(error)
        with self.lock:
            self.job.update(running=False, cancelled=self.stop.is_set() and not problem, error=problem)
