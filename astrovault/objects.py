"""The searchable index of the objects in images, and the background job that fills it.

Tables in the catalog database:
  sky_analyses   one row per searched image: its position on the sky, or why it could not be searched
  sky_objects    the catalog objects found in at least one image
  sky_names      every name of these objects, as a search key
  image_objects  which object lies where in which image, and whether the pixels show it
The view object_sightings joins them, for questions asked directly in SQL.
"""
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import measure, platesolve, skyobjects

WORKERS = 3
SAVE_SECONDS = 20         # every save makes the catalog rebuild its overview
PAGE = 50
MAX_IMAGES = 20000
SUFFIXES = {'.xisf', '.fits', '.fit', '.fts'}
PREFIXES = {'MESSIER': 'M', 'CALDWELL': 'C', 'BARNARD': 'B', 'SHARPLESS': 'SH2', 'SH': 'SH2', 'MELOTTE': 'MEL'}
# The file and the method are still those of the stored result. The scanner marks files to reread with mtime −1.
CURRENT = f'(a.frame_id IS NOT NULL AND a.revision={skyobjects.REVISION} AND a.size=f.size AND f.mtime IN (a.mtime,-1))'


def initialize(c):
    c.execute('''CREATE TABLE IF NOT EXISTS sky_analyses(frame_id INTEGER PRIMARY KEY REFERENCES frames(id), mtime INTEGER, size INTEGER, revision INTEGER NOT NULL,
        analysed TEXT NOT NULL, solved_by TEXT, error TEXT, ra REAL, dec REAL, scale REAL, width REAL, height REAL, solution TEXT)''')
    c.execute('''CREATE TABLE IF NOT EXISTS sky_objects(name TEXT PRIMARY KEY, title TEXT, type TEXT NOT NULL, ra REAL NOT NULL, dec REAL NOT NULL,
        major REAL, minor REAL, angle REAL, magnitude REAL, aliases TEXT NOT NULL)''')
    c.execute('CREATE TABLE IF NOT EXISTS sky_names(key TEXT NOT NULL, object TEXT NOT NULL REFERENCES sky_objects(name), PRIMARY KEY(key,object)) WITHOUT ROWID')
    c.execute('''CREATE TABLE IF NOT EXISTS image_objects(frame_id INTEGER NOT NULL REFERENCES frames(id), object TEXT NOT NULL REFERENCES sky_objects(name),
        x REAL NOT NULL, y REAL NOT NULL, inside INTEGER NOT NULL, contrast REAL, state TEXT NOT NULL, PRIMARY KEY(frame_id,object)) WITHOUT ROWID''')
    c.execute('CREATE INDEX IF NOT EXISTS image_objects_object ON image_objects(object)')
    c.execute('DROP VIEW IF EXISTS object_sightings')
    c.execute(f'''CREATE VIEW object_sightings AS SELECT o.name AS object,o.title,o.type,o.aliases,o.ra,o.dec,o.major AS size_arcmin,o.magnitude,
        i.state,i.contrast,i.inside AS center_inside,i.x,i.y,a.scale AS arcsec_per_pixel,f.id AS frame_id,f.path,f.target,f.night,f.filter,f.exposure,f.camera,f.telescope
        FROM image_objects i JOIN sky_objects o ON o.name=i.object JOIN sky_analyses a ON a.frame_id=i.frame_id JOIN frames f ON f.id=i.frame_id
        WHERE f.unregistered=0 AND f.present=1 AND {CURRENT}''')


def key(name):
    """'Messier 031', 'M31' and 'm 31' are the same name; so are 'Sh 2-155' and 'Sharpless 155'."""
    text = re.sub(r'\s+', ' ', str(name).strip().upper())
    text = re.sub(r'^(?:SHARPLESS|SH)\s*2?\s*-\s*(?=\d)|^(?:SHARPLESS|SH)\s+(?:2\s+)?(?=\d+$)|^SH2\s+(?=\d)', 'SH2-', text)
    found = re.fullmatch(r'([A-Z]+(?:2-)?)[\s_-]*0*(\d+)([A-Z]?)', text)
    if found:
        return PREFIXES.get(found[1], found[1])+found[2]+found[3]
    return re.sub(r'[^A-Z0-9]', '', text)


class Objects:
    def __init__(self, catalog, measurements):
        self.catalog = catalog
        self.measurements = measurements  # shares its limit for decoded pixels
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.job = None

    # --- the job ---------------------------------------------------------------
    def _rows(self, ids=None):
        """Images that can be searched: the given ones, or all stacked lights."""
        base = f'''SELECT f.id,f.path,f.image_index,f.mtime,f.size,f.width,f.height,f.present,f.scan_error,COALESCE(o.kind,f.kind) AS kind,COALESCE(o.stage,f.stage) AS stage,
            {CURRENT} AS current,a.error AS a_error FROM frames f LEFT JOIN sky_analyses a ON a.frame_id=f.id
            LEFT JOIN frame_classifications o ON o.frame_id=f.id WHERE f.unregistered=0'''
        with self.catalog.connect() as c:
            if ids is None:
                rows = c.execute(base+" AND f.present=1 AND f.scan_error IS NULL AND COALESCE(o.kind,f.kind)='LIGHT' AND COALESCE(o.stage,f.stage)='MASTER' ORDER BY f.observed DESC,f.id DESC").fetchall()
            else:
                rows = [r for n in range(0, len(ids), 500) for r in c.execute(base+f" AND f.id IN ({','.join('?'*len(ids[n:n+500]))})", ids[n:n+500])]
        return [dict(r) for r in rows if ids is not None or Path(r['path']).suffix.lower() in SUFFIXES]

    def running(self):
        return bool(self.job and self.job['running'])

    def status(self):
        with self.lock:
            job = dict(self.job) if self.job else {'running': False}
        rows = self._rows()
        return {**job, 'images': len(rows), 'searched': sum(bool(r['current']) and not r['a_error'] for r in rows),
                'unsolved': sum(bool(r['current']) and bool(r['a_error']) for r in rows), 'waiting': sum(not r['current'] for r in rows)}

    def cancel(self):
        self.stop.set()
        return self.status()

    def start(self, ids=None, again=False):
        """Search images for objects: those with the given ids, or all stacked lights that were not searched yet."""
        if ids is not None and (not isinstance(ids, list) or not ids or len(ids) > MAX_IMAGES or any(type(i) is not int for i in ids)):
            raise ValueError('Choose images to search')
        rows = self._rows(None if ids is None else list(dict.fromkeys(ids)))
        for r in rows if ids is not None else ():
            if Path(r['path']).suffix.lower() not in SUFFIXES or not (r['kind'] == 'LIGHT' or r['stage'] == 'PROCESSED'):
                raise ValueError('Only lights, stacks and processed images in XISF or FITS format can be searched for objects')
        rows = [r for r in rows if again or not r['current']]
        with self.lock:
            if self.running():
                raise ValueError('Images are already being searched. Wait for them, or stop the search.')
            self.stop.clear()
            self.job = {'running': bool(rows), 'total': len(rows), 'done': 0, 'found': 0, 'failed': 0, 'errors': [], 'started': time.time(),
                        'cancelled': False, 'solving': 0, 'solver': None, 'error': None}
            if rows:
                threading.Thread(target=self._work, args=(rows, [Path(p) for p in self.catalog.roots()]), daemon=True).start()
            return dict(self.job)

    def _count(self, row, found=0, error=None):
        with self.lock:
            self.job['done'] += 1
            self.job['found'] += bool(found)
            if error:
                self.job['failed'] += 1
                if len(self.job['errors']) < 20:
                    self.job['errors'].append({'path': row['path'], 'error': error})

    def _work(self, rows, roots):
        results, saved, guard, unsolved = [], time.monotonic(), threading.Lock(), []

        def keep(row, **values):
            nonlocal results, saved
            batch = None
            with guard:
                results.append({'row': row, 'solution': None, 'by': None, 'error': None, 'objects': [], 'shape': (row['width'], row['height']), **values})
                if time.monotonic()-saved > SAVE_SECONDS:
                    batch, results, saved = results, [], time.monotonic()
            if batch:
                self._save(batch)

        def search(row, solution, by, source):
            pixels, _ = measure.load(source, row['image_index'])
            found = skyobjects.analyse(pixels, solution)
            keep(row, solution=solution, by=by, objects=found, shape=pixels.shape[::-1])
            self._count(row, found=len(found))

        def attempt(row, solution=None):
            if self.stop.is_set():
                return
            try:
                with self.measurements.decoding(row, roots) as source:
                    by = 'PixInsight' if solution else 'image'
                    solution = solution or skyobjects.read(source, row['image_index'])
                    if solution is None:
                        with guard:
                            unsolved.append(row)
                        return
                    search(row, solution, by, source)
            except OSError as error:
                self._count(row, error=str(error))  # not stored: the file may be readable next time
            except Exception as error:
                message = str(error) or type(error).__name__
                keep(row, error=message)
                self._count(row, error=message)

        problem = None
        try:
            with ThreadPoolExecutor(WORKERS) as pool:
                for future in [pool.submit(attempt, r) for r in rows]:
                    future.result()
                if unsolved and not self.stop.is_set():
                    with self.lock:
                        self.job['solving'] = len(unsolved)
                    self._solve(unsolved, pool, attempt, keep)
        except Exception as error:
            problem = str(error) or type(error).__name__
            self.stop.set()
        try:
            self._save(results)
        except Exception as error:
            problem = problem or str(error)
        with self.lock:
            self.job.update(running=False, solving=0, cancelled=self.stop.is_set() and not problem, error=problem)

    def _solve(self, rows, pool, attempt, keep):
        by_id, futures = {r['id']: r for r in rows}, []

        def solved(identifier, points, error):
            row, solution = by_id[identifier], None
            if points:
                try:
                    solution, _ = skyobjects.fit(points)
                except ValueError as problem:
                    error = str(problem)
            with self.lock:
                self.job['solving'] -= 1
            if solution:
                futures.append(pool.submit(attempt, row, solution))
            else:
                message = f'No sky position found: {error or "unknown reason"}'
                keep(row, error=message)
                self._count(row, error=message)
        try:
            # Newest first, as in the list of images; files that disappeared are reported when they are read.
            platesolve.solve([{'id': r['id'], 'path': Path(r['path']).as_posix(), 'index': r['image_index']} for r in rows], self.stop, solved)
        except platesolve.Unavailable as error:
            # Not stored: these images are searched as soon as solving works.
            with self.lock:
                self.job['solver'] = str(error)
        for future in futures:
            future.result()

    def _save(self, results):
        if not results:
            return
        now = time.strftime('%Y-%m-%dT%H:%M:%S')
        with self.catalog.connect() as c:
            for r in results:
                row, solution = r['row'], r['solution']
                width, height = r['shape']
                ra, dec = skyobjects.to_sky(solution, (width-1)/2, (height-1)/2) if solution else (None, None)
                step = skyobjects.scale(solution) if solution else None
                c.execute('INSERT OR REPLACE INTO sky_analyses VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
                          (row['id'], row['mtime'], row['size'], skyobjects.REVISION, now, r['by'], r['error'], ra, dec, step, width, height, json.dumps(solution) if solution else None))
                c.execute('DELETE FROM image_objects WHERE frame_id=?', (row['id'],))
                for o in r['objects']:
                    c.execute('INSERT OR REPLACE INTO sky_objects VALUES(?,?,?,?,?,?,?,?,?,?)', (o['name'], o['title'], o['type'], o['ra'], o['dec'], o['major'], o['minor'],
                                                                                                o['angle'], o['magnitude'], json.dumps(o['aliases'])))
                    names = {key(n) for n in (o['name'], *o['aliases'], o['title'] or '')}-{''}
                    c.executemany('INSERT OR IGNORE INTO sky_names VALUES(?,?)', [(n, o['name']) for n in names])
                    c.execute('INSERT INTO image_objects VALUES(?,?,?,?,?,?,?)', (row['id'], o['name'], round(o['x'], 1), round(o['y'], 1), o['inside'], o['contrast'], o['state']))

    # --- queries ---------------------------------------------------------------
    @staticmethod
    def _filters(query='', kind='', state='', target=''):
        where, values = ['1=1'], []
        if query:
            exact = key(query)
            where.append('v.object IN (SELECT object FROM sky_names WHERE key=?'+(' OR key LIKE ?' if len(exact) > 2 and not re.search(r'\d$', exact) else '')+')')
            values += [exact]+([f'%{exact}%'] if len(exact) > 2 and not re.search(r'\d$', exact) else [])
        if kind:
            where.append('v.type=?')
            values.append(kind)
        if state:
            if state not in skyobjects.STATES:
                raise ValueError('Unknown state')
            where.append('v.state=?')
            values.append(state)
        if target:
            where.append("REPLACE(LOWER(v.target),' ','') LIKE ?")
            values.append('%'+target.lower().replace(' ', '')+'%')
        return ' AND '.join(where), values

    def query(self, query='', kind='', state='', target='', page=0):
        """The objects that match, those in most images first, each with the image that shows it best."""
        if type(page) is not int or page < 0:
            raise ValueError('Invalid page')
        where, values = self._filters(query, kind, state, target)
        with self.catalog.connect() as c:
            total = c.execute(f'SELECT COUNT(DISTINCT v.object) FROM object_sightings v WHERE {where}', values).fetchone()[0]
            pages = max(1, (total+PAGE-1)//PAGE)
            page = min(page, pages-1)
            rows = [dict(r) for r in c.execute(f'''SELECT v.object,v.title,v.type,v.aliases,v.ra,v.dec,v.size_arcmin,v.magnitude,COUNT(*) AS images,SUM(v.state='visible') AS visible,
                SUM(v.state='uncertain') AS uncertain,MAX(v.contrast) AS best_contrast FROM object_sightings v WHERE {where}
                GROUP BY v.object ORDER BY visible DESC,images DESC,v.size_arcmin DESC,v.object LIMIT ? OFFSET ?''', (*values, PAGE, page*PAGE))]
            for r in rows:
                r['aliases'] = json.loads(r['aliases'])
                r['best'] = c.execute(f'SELECT frame_id FROM object_sightings v WHERE v.object=? AND {where} ORDER BY contrast IS NULL,contrast DESC LIMIT 1', (r['object'], *values)).fetchone()[0]
            types = [r[0] for r in c.execute('SELECT DISTINCT type FROM sky_objects ORDER BY type')]
        return {'objects': rows, 'total': total, 'page': page, 'pages': pages, 'types': types}

    def images(self, name, state='', limit=200):
        """The images an object lies in, those that show it best first."""
        where, values = self._filters(name, state=state)
        with self.catalog.connect() as c:
            return {'images': [dict(r) for r in c.execute(f'''SELECT v.object,v.frame_id,v.path,v.target,v.night,v.filter,v.exposure,v.state,v.contrast,v.center_inside,v.x,v.y
                FROM object_sightings v WHERE {where} ORDER BY v.contrast IS NULL,v.contrast DESC,v.night DESC LIMIT ?''', (*values, limit))]}

    def image(self, identifier, outlines=False):
        """What is known about one image: its place on the sky and its objects, on request with their half axes in pixels."""
        with self.catalog.connect() as c:
            found = c.execute(f'SELECT a.*,{CURRENT} AS current FROM frames f JOIN sky_analyses a ON a.frame_id=f.id WHERE f.id=?', (identifier,)).fetchone()
            if not found or not found['current']:
                return {'searched': False, 'objects': []}
            objects = [dict(r) for r in c.execute('SELECT object,title,type,aliases,size_arcmin,magnitude,state,contrast,center_inside,x,y FROM object_sightings WHERE frame_id=? ORDER BY size_arcmin DESC', (identifier,))]
            shapes = {r['name']: r for r in c.execute('SELECT name,ra,dec,major,minor,angle FROM sky_objects WHERE name IN (SELECT object FROM image_objects WHERE frame_id=?)',
                                                      (identifier,))} if outlines else {}
        solution = json.loads(found['solution']) if found['solution'] else None
        for o in objects:
            o['aliases'] = json.loads(o['aliases'])
            if outlines and solution:
                o['a'], o['b'] = skyobjects.axes(solution, shapes[o['object']], o['x'], o['y']) or (None, None)
        return {'searched': found['error'] is None, **{k: found[k] for k in ('analysed', 'solved_by', 'error', 'ra', 'dec', 'scale', 'width', 'height')}, 'objects': objects}
