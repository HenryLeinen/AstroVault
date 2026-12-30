"""Runs the Python tests, several files at the same time.

    python tools/run_tests.py [number of files at a time]
"""
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# macOS and Windows name the folder for temporary files by a link or a short name, which the tests would compare with the real one.
TEMP = os.path.realpath(tempfile.gettempdir())
ENVIRONMENT = {**os.environ, 'PYTHONIOENCODING': 'utf-8', 'TMPDIR': TEMP, 'TEMP': TEMP, 'TMP': TEMP}


def run(name):
    started = time.monotonic()
    done = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-p', name], cwd=ROOT,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8', errors='replace', env=ENVIRONMENT)
    count = re.search(r'^Ran (\d+) tests?', done.stdout, re.M)
    return name, done.returncode, int(count[1]) if count else 0, time.monotonic()-started, done.stdout


def main():
    names = sorted((p.name for p in (ROOT/'tests').glob('test_*.py')), key=lambda n: -(ROOT/'tests'/n).stat().st_size)
    workers = int(sys.argv[1]) if len(sys.argv) > 1 else max(2, min(6, os.cpu_count() or 2))
    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(run, names))
    failed = [r for r in results if r[1] or not r[2]]
    for name, _, _, _, output in failed:
        start = output.find('='*70)
        print(f'\n##### {name}\n{output[start if start >= 0 else -8000:]}')
    slowest = max(results, key=lambda r: r[3])
    print(f'{sum(r[2] for r in results)} tests in {len(results)} files, {len(failed)} files failed. Slowest: {slowest[0]}, {slowest[3]:.0f} s')
    raise SystemExit(bool(failed))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    main()
