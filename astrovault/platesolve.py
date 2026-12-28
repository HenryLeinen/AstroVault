"""Sky positions of images without an astrometric solution, found by PixInsight with the Gaia files on this computer."""
import contextlib
import html
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from . import stacking

SCRIPT = Path(__file__).parent/'pixinsight/solve.js'
SLOT = 8                  # not the one of the test stacks, so that both can run
QUICK_SLOT = 7            # for single images that must not wait until a long search is done
START_SECONDS = 240
SILENT_SECONDS = 300      # for a single image
# Settings of the Gaia process → its data release and PixInsight's name for the catalog, the most suitable first.
RELEASES = (('DR3DatabaseFilePath', 'DataRelease_3', 'Gaia DR3 (XPSD)'), ('DR3SPDatabaseFilePath', 'DataRelease_3_SP', 'Gaia DR3/SP (XPSD)'))
BUSY = {SLOT: threading.Lock(), QUICK_SLOT: threading.Lock()}  # one PixInsight each
FILES = (('gdr3-*.xpsd', 0), ('gdr3sp-*.xpsd', 1))


class Unavailable(ValueError):
    """Solving is not possible on this computer at present; the images themselves are not to blame."""


class NotStarted(Unavailable):
    """PixInsight ended before it reached the first image."""


def gaia(folder=None):
    """The Gaia files: those in ASTROVAULT_GAIA, or those chosen in the user's PixInsight settings, which are only read."""
    named = os.environ.get('ASTROVAULT_GAIA')
    if named:
        for pattern, release in FILES:
            files = sorted(p.as_posix() for p in Path(named).rglob(pattern) if not p.name.startswith('gdr3-idx'))
            if files:
                index = sorted(p.as_posix() for p in Path(named).rglob('gdr3-idx*.xpsd'))
                return {'files': files, 'release': RELEASES[release][1], 'catalog': RELEASES[release][2], 'index': index[-1] if index else ''}
        return None
    for settings in sorted(Path(folder or Path.home()/'.PixInsight').glob('core-*-pxi.settings')):
        if settings.name in {f'core-{n:03d}-pxi.settings' for n in (SLOT, QUICK_SLOT, stacking.SLOT)}:
            continue
        try:
            text = settings.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        found = {k: html.unescape(v) for k, v in re.findall(r'<v k="(\w*(?:DatabaseFilePath\d+|AstrometricIndexFilePath))" t="s">([^<]*)</v>', text)}
        for key, release, catalog in RELEASES:
            files = [v for k, v in sorted(found.items()) if re.fullmatch(key+r'\d+', k)]
            if files and all(Path(f).is_file() for f in files):
                index = found.get('AstrometricIndexFilePath', '')
                return {'files': files, 'release': release, 'catalog': catalog, 'index': index if index and Path(index).is_file() else ''}
    return None


def check():
    if not stacking.executable():
        raise Unavailable('PixInsight was not found on the computer running AstroVault. Set ASTROVAULT_PIXINSIGHT to its program file.')
    found = gaia()
    if not found:
        raise Unavailable('No Gaia star files were found. Select them in PixInsight (Process → Gaia → preferences), or set ASTROVAULT_GAIA to their folder.')
    return found


def solve(images, stopped, solved, slot=SLOT):
    """Solves images [{'id','path','index'}] one after the other; calls solved(id, points, error) for each of them."""
    catalog, waiting = check(), list(images)
    while not BUSY[slot].acquire(timeout=.5):
        if stopped.is_set():
            return
    try:
        _solve(catalog, waiting, stopped, solved, slot)
    finally:
        BUSY[slot].release()


def _solve(catalog, waiting, stopped, solved, slot):
    retried = False
    while waiting and not stopped.is_set():
        with tempfile.TemporaryDirectory(prefix='astrovault-solve-') as folder:
            try:
                done, silent = _run(Path(folder), waiting, catalog, stopped, solved, slot)
            except NotStarted:
                # Seen once on a busy computer; the next start worked.
                if retried:
                    raise
                retried = True
                continue
        waiting = waiting[done:]
        if waiting and not stopped.is_set():
            # PixInsight stopped at this image. Leave it out and go on with the others.
            image = waiting.pop(0)
            solved(image['id'], None, 'PixInsight did not finish this image' if silent else 'PixInsight ended while it worked on this image')


def _run(folder, images, catalog, stopped, solved, slot=SLOT):
    name, status = folder/'job.json', folder/'status.json'
    name.write_text(json.dumps({**catalog, 'images': images, 'status': status.as_posix()}), encoding='utf-8')
    done, started, changed, state = 0, False, time.monotonic(), {}
    with open(folder/'pixinsight.log', 'wb') as log:
        process = subprocess.Popen(stacking.command(stacking.executable(), name.as_posix(), SCRIPT, slot), stdin=subprocess.DEVNULL, stdout=log,
                                   stderr=subprocess.STDOUT, cwd=folder, env=stacking.environment(), start_new_session=os.name == 'posix')
        try:
            while True:
                ended = process.poll() is not None
                try:
                    state = json.loads(status.read_text(encoding='utf-8'))
                    if not started or state['done'] > done:
                        started, changed = True, time.monotonic()
                except (OSError, ValueError):
                    pass  # it is being replaced
                for result in state.get('results', [])[done:]:
                    solved(result['id'], result.get('points'), result.get('error'))
                    done += 1
                if ended or stopped.is_set() or state.get('finished') or state.get('error'):
                    break
                if time.monotonic()-changed > (SILENT_SECONDS if started else START_SECONDS):
                    break
                stopped.wait(.3)
        finally:
            ended = process.poll() is not None
            stacking.terminate(process)
    if state.get('error'):
        raise Unavailable(state['error'])
    if not started and not stopped.is_set():
        with contextlib.suppress(OSError):
            said = [line.strip() for line in (folder/'pixinsight.log').read_text(encoding='utf-8', errors='replace').splitlines() if line.strip()]
            print(f'PixInsight (exit code {process.returncode}) did not start the solver:', *said[-12:], sep='\n  ', file=sys.stderr)
        raise (NotStarted if ended else Unavailable)('PixInsight does not respond. Open it once yourself to see whether it asks for something, such as a license.')
    return done, not ended
