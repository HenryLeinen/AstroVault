#!/usr/bin/env python3
"""Builds astrovault/data/sky-map.json, the stars and constellations behind the images of the sky page.

Usage: build_sky_map.py FOLDER, with these downloads in the folder:
  bsc.tsv     VizieR V/50 (Yale Bright Star Catalogue, 5th edition), columns HR, _RAJ2000, _DEJ2000, Vmag, B-V
  lines.json  constellations.lines.json from https://github.com/ofrohn/d3-celestial (data folder)
  names.json  constellations.json from the same place
"""
import json
import sys
from pathlib import Path

folder = Path(sys.argv[1])
stars = []
for line in (folder/'bsc.tsv').read_text(encoding='utf-8').splitlines():
    parts = [p.strip() for p in line.split('\t')]
    if line.startswith('#') or len(parts) != 5 or not parts[0].isdigit() or not all(parts[1:4]):
        continue  # novae and other entries without a position or brightness
    stars.append([round(float(parts[1]), 3), round(float(parts[2]), 3), round(float(parts[3]), 1), round(float(parts[4] or 0.5), 1)])
stars.sort(key=lambda s: s[2])


def turn(p):
    return [round(p[0] % 360, 2), round(p[1], 2)]


lines = [[turn(p) for p in part] for f in json.loads((folder/'lines.json').read_text(encoding='utf-8'))['features'] for part in f['geometry']['coordinates']]
names = [[f['properties']['la'], *turn(f['geometry']['coordinates'])] for f in json.loads((folder/'names.json').read_text(encoding='utf-8'))['features']]
target = Path(__file__).resolve().parent.parent/'astrovault/data/sky-map.json'
target.write_text(json.dumps({'stars': stars, 'lines': lines, 'names': names}, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
print(len(stars), 'stars,', len(lines), 'lines,', len(names), 'names,', target.stat().st_size, 'bytes')
