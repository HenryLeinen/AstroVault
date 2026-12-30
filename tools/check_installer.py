"""Installs AstroVault from this folder as a user would, starts, updates and removes it. For the automatic tests, and for trying it by hand:

    python tools/check_installer.py <empty folder>

On Windows it replaces and removes the Start menu entry of an installed AstroVault.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WINDOWS, MAC = sys.platform == 'win32', sys.platform == 'darwin'
PORT = 8787 if MAC or WINDOWS else 8931  # the menu entries have no options


def app():
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{PORT}/api/app', timeout=3) as answer:
            return json.load(answer)
    except OSError:
        return None


def until(check, seconds=60):
    end = time.monotonic()+seconds
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(.3)
    raise SystemExit('It took too long')


def main():
    base = Path(sys.argv[1]).resolve()
    base.mkdir(parents=True, exist_ok=True)
    if any(base.iterdir()):
        raise SystemExit('Choose an empty folder')
    home = base/'My Home'  # a home folder of its own, with a space in its name
    home.mkdir()
    env = {**os.environ, 'ASTROVAULT_SOURCE': str(ROOT), 'HOME': str(home), 'ASTROVAULT_ALLOW_ROOT': '1', 'PYTHONIOENCODING': 'utf-8', 'BROWSER': 'true'}
    for name in ('XDG_DATA_HOME', 'ASTROVAULT_HOST', 'ASTROVAULT_PROGRAM'):
        env.pop(name, None)
    if WINDOWS:
        env['LOCALAPPDATA'] = str(home)
        program, data = home/'Programs/AstroVault', home/'AstroVault'
        shell = ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File']
        install, remove = [*shell, str(ROOT/'astrovault/installer/install.ps1')], [*shell, str(program/'uninstall.ps1'), '-Uninstall']
    else:
        program = home/'.local/lib/astrovault'
        data = home/('Library/Application Support/AstroVault' if MAC else '.local/share/astrovault')
        install, remove = ['sh', str(ROOT/'astrovault/installer/install.sh')], ['sh', str(program/'uninstall.sh')]

    def run(command, stdin=None):
        print('>', *command, flush=True)
        subprocess.run(command, env=env, check=True, stdin=stdin)

    def paste():
        # Like the line from the README, which passes the downloaded script on.
        if WINDOWS:
            run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-c', f"[IO.File]::ReadAllText('{ROOT/'astrovault/installer/install.ps1'}') | iex"])
        else:
            with open(ROOT/'astrovault/installer/install.sh', 'rb') as script:
                run(['sh'], script)

    def start():
        if WINDOWS:
            command = [next((program/'versions').glob('*/Scripts/astrovaultw.exe')), '--open']
        elif MAC:
            command = [home/'Applications/AstroVault.app/Contents/MacOS/AstroVault']
        else:
            command = [program/'current/bin/astrovault', '--open', '--port', str(PORT)]
        return subprocess.Popen([str(c) for c in command], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def start_from_menu():
        if not WINDOWS:
            return start()
        os.environ.update(env)
        os.startfile(Path(os.environ['APPDATA'])/'Microsoft/Windows/Start Menu/Programs/AstroVault.lnk')

    def end():
        # The installer ends AstroVault on the usual port; here it may run on another one.
        command = next((program/'versions').glob('*/Scripts/astrovault.exe' if WINDOWS else '*/bin/astrovault'))
        subprocess.run([str(command), '--quit', '--port', str(PORT)], env=env, check=True)

    if app():
        raise SystemExit(f'Something runs on port {PORT} already')
    run(install)
    first = start_from_menu()
    found = until(app)
    print(found, flush=True)
    if not found['quit'] or Path(found['catalog']) != data/'catalog.sqlite3' or not (data/'astrovault.log').is_file():
        raise SystemExit('It does not run as expected')
    if start().wait(60) or app() != found:
        raise SystemExit('A second start has to show the page of the first one')
    if PORT != 8787:
        end()
    paste()  # an update
    if first:
        first.wait(60)
    if app() or len(list((program/'versions').iterdir())) != 1:
        raise SystemExit('The update left the old version behind')
    second = start()
    until(app)
    if PORT != 8787:
        end()
    run(remove)
    second.wait(60)
    if not (data/'catalog.sqlite3').is_file():
        raise SystemExit('The catalog is gone')
    left = [str(p.relative_to(home)) for p in home.rglob('*') if 'astrovault' in p.relative_to(home).as_posix().lower() and not p.is_relative_to(data)]
    if left:
        raise SystemExit(f'Not removed: {left[:20]}')
    print('Installed, started, updated and removed.')


if __name__ == '__main__':
    main()
