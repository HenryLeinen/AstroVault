"""All stacked images with a known sky position, for the sky page."""
import json
import threading

from . import skyobjects
from .objects import CURRENT

WIDEST = 60               # degrees; wider fields are star trails or wrong solutions, and cannot be drawn on a tangent plane


def overview(catalog, thumbnailer=None):
    """Every solved stack with the sky positions of its corners and whether its preview is ready, and how many stacks are missing."""
    with catalog.connect() as c:
        rows = c.execute(f'''SELECT f.id,f.path,f.image_index,f.mtime,f.size,{CURRENT} AS current,a.error,a.solution,a.width,a.height,h.frame_id IS NOT NULL AS hidden
            FROM frames f LEFT JOIN sky_analyses a ON a.frame_id=f.id LEFT JOIN frame_classifications o ON o.frame_id=f.id
            LEFT JOIN sky_hidden h ON h.frame_id=f.id
            WHERE f.unregistered=0 AND f.present=1 AND f.scan_error IS NULL AND COALESCE(o.kind,f.kind)='LIGHT' AND COALESCE(o.stage,f.stage)='MASTER' ''').fetchall()
    images, waiting, unsolved = [], 0, 0
    for r in rows:
        if not r['current']:
            waiting += 1
        elif not r['solution']:
            unsolved += 1
        else:
            solution, width, height = json.loads(r['solution']), r['width'], r['height']
            step = skyobjects.scale(solution)
            if step*max(width, height)/3600 > WIDEST:
                unsolved += 1
                continue
            # The outer edges of the corner pixels: top left, top right, bottom right, bottom left of the stored rows.
            corners = [[round(float(v), 5) for v in skyobjects.to_sky(solution, x-.5, y-.5)] for x, y in ((0, 0), (width, 0), (width, height), (0, height))]
            images.append({'id': r['id'], 'corners': corners, 'width': width, 'height': height, 'scale': round(step, 3), 'bytes': r['size'], 'hidden': bool(r['hidden']),
                           'ready': bool(thumbnailer and thumbnailer.has(r, stretch='sky'))})
    return {'images': images, 'waiting': waiting, 'unsolved': unsolved}


def hide(catalog, identifier, hidden):
    """Leaves an image out of the sky page, or shows it there again. Nothing else changes."""
    if type(identifier) is not int or type(hidden) is not bool:
        raise ValueError('Choose an image to hide or show')
    with catalog.connect() as c:
        if not c.execute('SELECT 1 FROM frames WHERE id=? AND unregistered=0', (identifier,)).fetchone():
            raise ValueError('This image is not in the catalog')
        if hidden:
            c.execute('INSERT OR IGNORE INTO sky_hidden VALUES(?)', (identifier,))
        else:
            c.execute('DELETE FROM sky_hidden WHERE frame_id=?', (identifier,))
    return {'id': identifier, 'hidden': hidden}


class Previews:
    """Makes previews in advance: large stacks on a hard disk take seconds each."""
    def __init__(self, catalog, thumbnailer):
        self.catalog = catalog
        self.thumbnailer = thumbnailer
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.waiting = []
        self.job = {'running': False, 'done': 0, 'total': 0, 'failed': 0}

    def status(self):
        with self.lock:
            return dict(self.job)

    def cancel(self):
        self.stop.set()
        with self.lock:
            self.waiting.clear()
        return self.status()

    def start(self, ids):
        """Adds images to those to be prepared, in the given order."""
        if not isinstance(ids, list) or not ids or len(ids) > 20000 or any(type(i) is not int for i in ids):
            raise ValueError('Choose images to prepare')
        with self.lock:
            if not self.job['running']:
                self.stop.clear()
                self.job = {'running': True, 'done': 0, 'total': 0, 'failed': 0}
                self.waiting = []
                threading.Thread(target=self._work, daemon=True).start()
            known = set(self.waiting)
            new = [i for i in dict.fromkeys(ids) if i not in known]
            self.waiting += new
            self.job['total'] += len(new)
            return dict(self.job)

    def _work(self):
        while True:
            with self.lock:
                if self.stop.is_set() or not self.waiting:
                    self.job['running'] = False
                    return
                identifier = self.waiting.pop(0)
            failed = False
            try:
                with self.catalog.connect() as c:
                    row = c.execute('SELECT path,image_index FROM frames WHERE id=? AND present=1 AND unregistered=0', (identifier,)).fetchone()
                if row:
                    self.thumbnailer.render(dict(row), 384, 'sky', quiet=True)
            except Exception:  # one unreadable stack must not stop the others; the page marks it when it is shown
                failed = True
            with self.lock:
                self.job['done'] += 1
                self.job['failed'] += failed
