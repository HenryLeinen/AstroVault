"""Draws the star chart on the website from the bundled sky data and puts it into site/index.html.

    python tools/build_site_chart.py
"""
import gzip
import json
import math
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WIDTH, HEIGHT = 1600, 900
CENTER = 322.0, 43.0      # Cygnus, Cepheus and Andromeda
SCALE = 1150.0            # pixels per radian in the middle
FAINTEST = 6.0
# Fields drawn into the chart, as in the demo archive: name, center, width and height in degrees, rotation.
FIELDS = [('M 31', 10.685, 41.269, 4.2, 2.8, 35), ('NGC 7000', 314.0, 44.0, 4.6, 3.1, 0), ('IC 1396', 324.8, 57.5, 4.6, 3.1, 12), ('M 33', 23.46, 30.66, 3, 2, 0),
          ('NGC 6888', 303.03, 38.35, 2.4, 1.6, 0), ('NGC 6960', 312.6, 31.0, 5, 3.4, 90), ('IC 1318', 305.8, 40.8, 5, 3.4, 25), ('NGC 7380', 341.8, 58.1, 2.6, 1.8, 0)]


def project(ra, dec):
    """Stereographic, north up and east to the left. None for the other half of the sky."""
    a, d, d0 = math.radians(ra-CENTER[0]), math.radians(dec), math.radians(CENTER[1])
    cosine = math.sin(d0)*math.sin(d)+math.cos(d0)*math.cos(d)*math.cos(a)
    if cosine < 0:
        return None
    k = 2/(1+cosine)*SCALE
    return WIDTH/2-k*math.cos(d)*math.sin(a), HEIGHT/2-k*(math.cos(d0)*math.sin(d)-math.sin(d0)*math.cos(d)*math.cos(a))


def inside(p, margin=0):
    return p is not None and -margin < p[0] < WIDTH+margin and -margin < p[1] < HEIGHT+margin


def line(points):
    parts, pen = [], False
    for p in (project(*q) for q in points):
        if not inside(p, 300):
            pen = False
            continue
        parts.append(f'{"L" if pen else "M"}{p[0]:.0f} {p[1]:.0f}')
        pen = True
    return ''.join(parts)


def tint(color):
    """The class of a star by its color index B−V."""
    return 'white' if color is None else 'blue' if color < 0.1 else 'white' if color < 0.7 else 'yellow' if color < 1.2 else 'orange'


def chart():
    sky = json.loads((ROOT/'astrovault/data/sky-map.json').read_text(encoding='utf-8'))
    with gzip.open(ROOT/'astrovault/data/sky-objects.json.gz') as file:
        objects = json.load(file)['objects']
    out = []
    grid = [line([(ra, dec) for dec in range(-20, 86, 3)]) for ra in range(0, 360, 15)]
    grid += [line([(ra, dec) for ra in range(0, 364, 4)]) for dec in range(-10, 90, 10)]
    out.append(f'<path class="grid" d="{"".join(grid)}"/>')
    out.append(f'<path class="figure" d="{"".join(line(l) for l in sky["lines"])}"/>')

    symbols = {'galaxy': [], 'nebula': [], 'cluster': []}
    for name, kind, ra, dec, major, _, angle, magnitude, aliases, _ in objects:
        p = project(ra, dec)
        if not inside(p) or not major:
            continue
        size = max(5, major/60*math.pi/180*SCALE/2)
        if kind == 'galaxy' and (magnitude or 99) < 10.6:
            symbols['galaxy'].append(f'<ellipse cx="{p[0]:.0f}" cy="{p[1]:.0f}" rx="{size:.0f}" ry="{max(2.5, size*.45):.0f}" transform="rotate({90-(angle or 0):.0f} {p[0]:.0f} {p[1]:.0f})"/>')
        elif 'cluster' in kind and 'neb' not in kind and (magnitude or 99) < 7.5:
            symbols['cluster'].append(f'<circle cx="{p[0]:.0f}" cy="{p[1]:.0f}" r="{size:.0f}"/>')
        elif 'neb' in kind and 'dark' not in kind and major > 30 and name.split()[0] in {'M', 'NGC', 'IC'}:
            symbols['nebula'].append(f'<rect x="{p[0]-size:.0f}" y="{p[1]-size*.7:.0f}" width="{2*size:.0f}" height="{1.4*size:.0f}" rx="{size*.5:.0f}"/>')
    out += [f'<g class="{kind}">{"".join(items)}</g>' for kind, items in symbols.items()]

    classes = {}
    for ra, dec, magnitude, color in sky['stars']:
        p = project(ra, dec)
        if magnitude <= FAINTEST and inside(p):
            classes.setdefault((round(max(magnitude, 0)*2)/2, tint(color)), []).append(f'M{p[0]:.0f} {p[1]:.0f}h0')
    for (magnitude, kind), dots in sorted(classes.items()):
        width = 1.5+1.75*(FAINTEST-magnitude)**1.12
        out.append(f'<path class="halo" stroke-width="{width+2.5:.1f}" d="{"".join(dots)}"/><path class="star {kind}" stroke-width="{width:.1f}" d="{"".join(dots)}"/>')
    for name, ra, dec in sky['names']:
        p = project(ra, dec)
        if inside(p, -50):
            out.append(f'<text class="name" x="{p[0]:.0f}" y="{p[1]:.0f}">{name}</text>')
    for name, ra, dec, w, h, turn in FIELDS:
        x, y = project(ra, dec)
        w, h = (math.radians(v)*SCALE for v in (w, h))
        below = (w*abs(math.sin(math.radians(turn)))+h*abs(math.cos(math.radians(turn))))/2+20
        below = -below+12 if name == 'IC 1318' else below
        out.append(f'<g class="field"><rect x="{x-w/2:.0f}" y="{y-h/2:.0f}" width="{w:.0f}" height="{h:.0f}" transform="rotate({turn} {x:.0f} {y:.0f})"/>'
                   f'<text x="{x+(75 if name == "NGC 6888" else 0):.0f}" y="{y+(5 if name == "NGC 6888" else below):.0f}">{name}</text></g>')
    return (f'<svg class="chart" viewBox="0 0 {WIDTH} {HEIGHT}" preserveAspectRatio="xMaxYMid slice" role="img" '
            'aria-label="Star chart from Cygnus to Andromeda with eight imaged fields outlined">'+'\n'.join(out)+'</svg>')


if __name__ == '__main__':
    page = ROOT/'site/index.html'
    text, count = re.subn(r'(<!-- chart -->).*?(<!-- /chart -->)', lambda m: m[1]+chart()+m[2], page.read_text(encoding='utf-8'), flags=re.S)
    if count != 1:
        raise SystemExit('The place for the chart was not found in site/index.html')
    page.write_text(text, encoding='utf-8')
