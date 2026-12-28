"""Build astrovault/data/sky-objects.json.gz from downloaded catalogs.

Usage: python tools/build_sky_objects.py FOLDER

The folder holds NGC.csv and addendum.csv (OpenNGC, https://github.com/mattiaverga/OpenNGC) and tab-separated VizieR
exports with decimal positions (-oc.form=d, -out.add=_RAJ2000,_DEJ2000, -out.max=unlimited):
  sh2.tsv      VII/20/catalog      Sh2, Diam
  barnard.tsv  VII/220A/barnard    Barn, Diam
  ldn.tsv      VII/7A/ldn          LDN, Area, Opacity
  lbn.tsv      VII/9/catalog       Seq, Name, Diam1, Diam2
  pgc.tsv      VII/237/pgc         PGC, OType, logD25, logR25, PA   (logD25 > 0.7: larger than about 0.5 arcminutes)
"""
import csv
import gzip
import hashlib
import json
import math
import re
import sys
from pathlib import Path

TYPES = {'*': 'star', '**': 'star', '*Ass': 'open cluster', 'OCl': 'open cluster', 'GCl': 'globular cluster', 'Cl+N': 'cluster with nebula',
         'G': 'galaxy', 'GPair': 'galaxy group', 'GTrpl': 'galaxy group', 'GGroup': 'galaxy group', 'PN': 'planetary nebula',
         'HII': 'nebula', 'EmN': 'nebula', 'Neb': 'nebula', 'RfN': 'nebula', 'DrkN': 'dark nebula', 'SNR': 'supernova remnant',
         'Nova': 'star', 'Other': 'other'}
COLUMNS = ['name', 'type', 'ra', 'dec', 'major', 'minor', 'angle', 'magnitude', 'aliases', 'title']


def number(text):
    text = (text or '').strip()
    return float(text) if text else None


def degrees(text, hours=False):
    parts = [abs(float(p)) for p in text.split(':')]
    value = parts[0]+parts[1]/60+parts[2]/3600
    return (-value if text.startswith('-') else value)*(15 if hours else 1)


def label(name):
    """'NGC5457' and 'NGC0224' as people write them: 'NGC 5457', 'NGC 224'."""
    found = re.fullmatch(r'(NGC|IC|B|C|M|H|Mel|Cl|ESO|HCG|PGC|UGC)\s*0*(\d+)(.*)', name.strip())
    return ' '.join(filter(None, (f'{found[1]} {found[2]}{"" if found[3][:1] in {"", " "} else found[3]}', found[3].strip() if found[3][:1] == ' ' else ''))) if found else name.strip()


def table(path):
    rows = [l.rstrip('\n').split('\t') for l in path.read_text(encoding='utf-8').splitlines() if l.strip() and not l.startswith('#')]
    names = [n.strip() for n in rows[0]]
    return [dict(zip(names, (v.strip() for v in r))) for r in rows[3:] if len(r) == len(names)]


def main():
    folder = Path(sys.argv[1])
    objects, by_alias, duplicates = [], {}, []

    def add(name, kind, ra, dec, major, minor, angle, magnitude, aliases, title):
        entry = [name, kind, round(ra, 5), round(dec, 5), major and round(major, 2), minor and round(minor, 2),
                 None if angle is None else round(angle), magnitude, sorted(set(aliases)-{name}), title]
        objects.append(entry)
        for n in [name]+aliases:
            by_alias.setdefault(n, entry)

    for name in ('NGC.csv', 'addendum.csv'):
        for r in csv.DictReader((folder/name).open(encoding='utf-8'), delimiter=';'):
            if r['Type'] == 'NonEx' or not r['RA']:
                continue
            aliases = [label(r['Name'])]
            if r['Type'] == 'Dup':
                target = f"NGC {int(re.match(r'0*(\d+)', r['NGC'])[1])}" if re.match(r'\d', r['NGC']) else f"IC {int(re.match(r'0*(\d+)', r['IC'])[1])}" if re.match(r'\d', r['IC']) else None
                duplicates.append((aliases[0], target))
                continue
            if r['M']:
                aliases.insert(0, f"M {int(r['M'])}")
            for other in r['Identifiers'].split(','):
                found = re.fullmatch(r'\s*(PGC|LBN|LDN|UGC|SH ?2-|Barnard|C|B)\s*0*(\d+)\s*', other, re.I)
                if found:
                    prefix = found[1].upper().replace(' ', '')
                    aliases.append({'SH2-': 'Sh2-', 'BARNARD': 'B ', }.get(prefix, prefix+' ')+found[2])
            magnitude = number(r['V-Mag']) or number(r['B-Mag'])
            add(aliases[0], TYPES[r['Type']], degrees(r['RA'], True), degrees(r['Dec']), number(r['MajAx']), number(r['MinAx']) or number(r['MajAx']),
                number(r['PosAng']), magnitude, aliases, (r['Common names'] or '').split(',')[0].strip() or None)
    for alias, target in duplicates:
        if target in by_alias:
            by_alias[target][8] = sorted(set(by_alias[target][8]) | {alias})
            by_alias.setdefault(alias, by_alias[target])
    aliases = json.loads((Path(__file__).resolve().parents[1]/'astrovault/data/catalog-aliases.json').read_text())
    for n, names in aliases['caldwell'].items():
        entry = next((by_alias[a] for a in names if a in by_alias), None)
        if entry:
            entry[8] = sorted(set(entry[8]) | {f'C {n}'}-{entry[0]})
            by_alias.setdefault(f'C {n}', entry)

    def merge(name, *others):
        """Whether the object is already there under one of its names; it then gets this name too."""
        entry = next((by_alias[n] for n in (name, *others) if n in by_alias), None)
        if entry is not None:
            entry[8] = sorted((set(entry[8]) | {name, *others})-{entry[0]})
            for n in (name, *others):
                by_alias.setdefault(n, entry)
        return entry is not None

    for r in table(folder/'sh2.tsv'):
        if not merge(f"Sh2-{int(r['Sh2'])}"):
            add(f"Sh2-{int(r['Sh2'])}", 'nebula', float(r['_RAJ2000']), float(r['_DEJ2000']), number(r['Diam']), number(r['Diam']), None, None, [], None)
    for r in table(folder/'lbn.tsv'):
        sharpless = re.fullmatch(r'S\s*(\d+)', r['Name'])
        if not merge(f"LBN {int(r['Seq'])}", *([f'Sh2-{int(sharpless[1])}'] if sharpless else [])):
            add(f"LBN {int(r['Seq'])}", 'nebula', float(r['_RAJ2000']), float(r['_DEJ2000']), number(r['Diam1']), number(r['Diam2']) or number(r['Diam1']), None, None, [], None)
    for r in table(folder/'barnard.tsv'):
        if not merge(f"B {r['Barn'].strip()}"):
            add(f"B {r['Barn'].strip()}", 'dark nebula', float(r['_RAJ2000']), float(r['_DEJ2000']), number(r['Diam']), number(r['Diam']), None, None, [], None)
    for r in table(folder/'ldn.tsv'):
        if not r['LDN']:
            continue  # entries that Lynds did not number
        area = number(r['Area'])
        size = 2*math.sqrt(area/math.pi)*60 if area else None  # the catalog gives an area only
        if not merge(f"LDN {int(r['LDN'])}"):
            add(f"LDN {int(r['LDN'])}", 'dark nebula', float(r['_RAJ2000']), float(r['_DEJ2000']), size, size, None, None, [], None)
    for r in table(folder/'pgc.tsv'):
        if merge(f"PGC {int(r['PGC'])}") or not r['OType'].startswith('G'):
            continue
        major = 10**float(r['logD25'])/10
        add(f"PGC {int(r['PGC'])}", 'galaxy', float(r['_RAJ2000']), float(r['_DEJ2000']), major, major/10**(number(r['logR25']) or 0), number(r['PA']), None, [], None)

    names = [o[0] for o in objects]
    assert len(names) == len(set(names)), [n for n in names if names.count(n) > 1][:9]
    files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.iterdir()) if p.name in
             {'NGC.csv', 'addendum.csv', 'sh2.tsv', 'barnard.tsv', 'ldn.tsv', 'lbn.tsv', 'pgc.tsv'}}
    data = {'columns': COLUMNS, 'units': 'degrees J2000; major and minor axis in arcminutes', 'sha256': files, 'objects': objects}
    target = Path(__file__).resolve().parents[1]/'astrovault/data/sky-objects.json.gz'
    target.write_bytes(gzip.compress(json.dumps(data, separators=(',', ':'), ensure_ascii=False).encode(), 9, mtime=0))
    print(len(objects), 'objects,', target.stat().st_size, 'bytes')


if __name__ == '__main__':
    main()
