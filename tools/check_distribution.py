"""Check that a distributable wheel contains the app's runtime source and assets."""
import sys
import zipfile
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    wheels = sorted(Path(sys.argv[1] if len(sys.argv) > 1 else 'dist').glob('astrovault-*.whl'))
    if len(wheels) != 1:
        raise SystemExit('Expected exactly one AstroVault wheel in the output directory')
    package = root / 'astrovault'
    expected = {p.relative_to(root).as_posix() for p in package.rglob('*')
                if p.is_file() and '__pycache__' not in p.parts
                and (p.suffix == '.py' or p.parent.name in {'static', 'data', 'pixinsight', 'installer'})}
    with zipfile.ZipFile(wheels[0]) as archive:
        missing = expected - set(archive.namelist())
        if missing:
            raise SystemExit('Wheel is missing runtime files: ' + ', '.join(sorted(missing)))
        if archive.testzip() is not None:
            raise SystemExit('Wheel failed its ZIP integrity check')
    print(f'{wheels[0].name}: all {len(expected)} runtime source, web and data files are present')


if __name__ == '__main__':
    main()
