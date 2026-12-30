"""What differs between Linux, macOS and Windows: where the catalog lies, and starting from a menu entry."""
import json
import os
import socket
import string
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

PORTS = 10                # tried one after the other when another program uses the first one
WAIT = 15                 # seconds for an older version to end


def data_folder():
    """Where the catalog lies unless --db names another place."""
    chosen = os.environ.get('XDG_DATA_HOME')
    if chosen:
        return Path(chosen)/'astrovault'
    if sys.platform == 'win32':
        return Path(os.environ.get('LOCALAPPDATA') or Path.home()/'AppData/Local')/'AstroVault'
    if sys.platform == 'darwin':
        return Path.home()/'Library/Application Support/AstroVault'
    return Path.home()/'.local/share/astrovault'


def drives():
    """The drives of a Windows computer, such as C:\\."""
    if sys.platform != 'win32':
        return []
    if hasattr(os, 'listdrives'):
        return os.listdrives()
    return [f'{letter}:\\' for letter in string.ascii_uppercase if os.path.exists(f'{letter}:\\')]


def shortcuts():
    """Places to start from in the folder picker: [(name, folder)]."""
    if sys.platform == 'win32':
        return [('Home', Path.home())]+[(drive.rstrip('\\'), Path(drive)) for drive in drives()]
    if sys.platform == 'darwin':
        return [('Home', Path.home()), ('Disks', Path('/Volumes')), ('Filesystem', Path('/'))]
    return [('Home', Path.home()), ('Filesystem', Path('/')), ('Mounted drives', Path('/mnt')), ('Media', Path('/media')), ('User media', Path('/run/media'))]


def terminal():
    """Whether messages are seen. isatty() is no use here: on Windows it is also true for output that goes nowhere."""
    try:
        os.get_terminal_size(sys.stdout.fileno())
        return True
    except (AttributeError, OSError, ValueError):
        return False


def log_to(folder):
    """Without a terminal, messages go to a file beside the catalog. The previous one is kept."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder/'astrovault.log'
    try:
        os.replace(path, folder/'astrovault.old.log')
    except OSError:
        pass  # there is none, or another AstroVault writes to it
    sys.stdout = sys.stderr = open(path, 'a', encoding='utf-8', errors='replace', buffering=1)


def _ask(port, path, data=None):
    request = urllib.request.Request(f'http://127.0.0.1:{port}{path}', None if data is None else json.dumps(data).encode(), {'Content-Type': 'application/json'})
    # Never through a proxy: this is the computer itself.
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=5) as answer:
        return answer.read()


def running(port):
    """What answers on this port: None, {} for another program, or AstroVault with its version and whether it can be ended from here."""
    with socket.socket() as s:
        s.settimeout(2)
        if s.connect_ex(('127.0.0.1', port)):
            return None
    try:
        return json.loads(_ask(port, '/api/app'))
    except (OSError, ValueError):
        pass
    try:
        return {'app': 'AstroVault', 'version': None, 'quit': False} if b'<title>AstroVault' in _ask(port, '/') else {}
    except (OSError, ValueError):
        return {}


def end(first):
    """Ends this installation of AstroVault, before an update for example. False if it keeps running. Other installations are left alone."""
    result = True
    for port in range(first, first+PORTS):
        found = running(port)
        if found and found.get('program') == sys.prefix:
            result = bool(found['quit']) and _end(port) and result
    return result


def _end(port):
    _ask(port, '/api/quit', {})
    for _ in range(WAIT*5):
        if running(port) is None:
            return True
        time.sleep(.2)
    return False


def show(port):
    webbrowser.open(f'http://127.0.0.1:{port}/')


def place(first, version, database):
    """The port to start on, or None when this catalog is open already; then its page is shown."""
    for port in range(first, first+PORTS):
        found = running(port)
        if found is None:
            return port
        if found.get('app') != 'AstroVault' or found.get('catalog') not in (None, str(database)):
            continue
        if found['version'] != version and found['quit']:  # left over from before an update
            if _end(port):
                return port
        show(port)
        return None
    raise SystemExit(f'The ports {first} to {first+PORTS-1} are used by other programs. Choose another one with --port.')
