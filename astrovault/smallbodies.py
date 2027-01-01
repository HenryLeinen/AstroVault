"""What is known about a named asteroid or comet: its type in plain words, size, orbit, discovery, and where to read more.

The details come from the Small-Body Database of NASA's Jet Propulsion Laboratory. Without it, the type follows from the class that SkyBoT gives.
"""
import json
import math
import re
import urllib.error
import urllib.parse
import urllib.request

SBDB = 'https://ssd-api.jpl.nasa.gov/sbdb.api'
JPL_PAGE = 'https://ssd.jpl.nasa.gov/tools/sbdb_lookup.html#/?sstr='
MPC_PAGE = 'https://www.minorplanetcenter.net/db_search/show_object?object_id='

# Orbit classes of the JPL: what to call the object, and what that means.
CLASSES = {
    'IEO': ('Near-Earth asteroid (Atira)', 'Its orbit lies entirely inside that of the Earth.'),
    'ATE': ('Near-Earth asteroid (Aten)', 'It crosses the orbit of the Earth and is mostly closer to the Sun than we are.'),
    'APO': ('Near-Earth asteroid (Apollo)', 'It crosses the orbit of the Earth and is mostly farther from the Sun than we are.'),
    'AMO': ('Near-Earth asteroid (Amor)', 'It comes close to the orbit of the Earth from outside, but does not cross it.'),
    'MCA': ('Mars-crossing asteroid', 'Its orbit crosses that of Mars, but does not come close to the Earth.'),
    'IMB': ('Inner main-belt asteroid', 'It orbits the Sun at the inner edge of the asteroid belt between Mars and Jupiter.'),
    'MBA': ('Main-belt asteroid', 'It orbits the Sun in the asteroid belt between Mars and Jupiter, as most known asteroids do.'),
    'OMB': ('Outer main-belt asteroid', 'It orbits the Sun in the outer part of the asteroid belt, towards Jupiter.'),
    'TJN': ('Jupiter trojan', 'It shares the orbit of Jupiter, ahead of the planet or behind it.'),
    'CEN': ('Centaur', 'It orbits the Sun between Jupiter and Neptune, and resembles both asteroids and comets.'),
    'TNO': ('Trans-Neptunian object', 'It is an icy body that orbits the Sun mostly beyond Neptune.'),
    'HYA': ('Object on an open orbit', 'It passes the Sun only once and may come from another star.'),
    'HYP': ('Comet on an open orbit', 'It passes the Sun once and will probably not return.'),
    'PAR': ('Comet on a nearly open orbit', 'It returns after a very long time, if at all.'),
    'COM': ('Comet with a long period', 'It needs more than 200 years for one orbit around the Sun.'),
    'JFC': ('Jupiter-family comet', 'It has a short period, and Jupiter controls its orbit.'),
    'HTC': ('Halley-type comet', 'It returns every 20 to 200 years, as Halley’s Comet does.'),
    'ETC': ('Encke-type comet', 'It has a short orbit that stays inside that of Jupiter.'),
    'CTC': ('Chiron-type comet', 'It orbits the Sun beyond Jupiter.'),
}
ASTEROID = ('Asteroid', 'It is a small rocky body that orbits the Sun.')
COMET = ('Comet', 'It is an icy body that grows a coma and often a tail near the Sun.')
DWARF = ('Dwarf planet', 'It is massive enough to be round, but has not cleared its orbit of other bodies.')
DWARFS = {'1', '134340', '136108', '136199', '136472'}  # Ceres, Pluto, Haumea, Eris, Makemake
# SkyBoT's classes, by their beginning
SKYBOT = (('NEA>Atira', 'IEO'), ('NEA>Aten', 'ATE'), ('NEA>Apollo', 'APO'), ('NEA>Amor', 'AMO'), ('Mars-Crosser', 'MCA'), ('Hungaria', 'IMB'), ('MB>Cybele', 'OMB'),
          ('MB>Hilda', 'OMB'), ('MB', 'MBA'), ('Trojan', 'TJN'), ('Centaur', 'CEN'), ('KBO', 'TNO'), ('IOC', 'TNO'))
ALBEDO = 0.25, 0.05  # bright and dark surfaces


def designation(name):
    """The number of '(7) Iris', otherwise the name itself."""
    number = re.match(r'\((\d+)\)', name)
    return number[1] if number else name


def about(name, skybot=None):
    """What can be said without asking anyone."""
    key = designation(name)
    code = next((c for start, c in SKYBOT if str(skybot or '').startswith(start)), None)
    kind, meaning = DWARF if key in DWARFS else CLASSES[code] if code else COMET if skybot == 'Comet' else ASTEROID
    quoted = urllib.parse.quote(key, safe='')
    return {'type': kind, 'meaning': meaning, 'links': [{'name': 'NASA JPL Small-Body Database', 'url': JPL_PAGE+quoted}, {'name': 'Minor Planet Center', 'url': MPC_PAGE+quoted}]}


def _number(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def read(answer, name, skybot=None):
    """The answer of the database in the form that the page shows; None if it names no object."""
    body = answer.get('object') if isinstance(answer, dict) else None
    if not isinstance(body, dict):
        return None
    result = about(name, skybot)
    comet = str(body.get('kind', '')).startswith('c')
    if designation(name) not in DWARFS:
        code = str((body.get('orbit_class') or {}).get('code') or '').upper()
        result['type'], result['meaning'] = CLASSES.get(code, COMET if comet else ASTEROID)
    result.update(full_name=str(body.get('fullname') or name).strip(), hazardous=bool(body.get('pha')))

    physical = {p.get('name'): _number(p.get('value')) for p in answer.get('phys_par') or []}
    if physical.get('diameter'):
        result['diameter'] = physical['diameter']
    elif not comet and physical.get('H') is not None:
        # The brightness alone gives a range, because nobody knows how dark the surface is.
        result['diameter_range'] = [1329/math.sqrt(p)*10**(-physical['H']/5) for p in ALBEDO]

    elements = {e.get('name'): _number(e.get('value')) for e in (answer.get('orbit') or {}).get('elements') or []}
    axis, eccentricity, nearest, days = (elements.get(k) for k in ('a', 'e', 'q', 'per'))
    if nearest:
        closed = eccentricity is not None and eccentricity < 1 and axis and days
        result['orbit'] = {'nearest': nearest, 'farthest': axis*(1+eccentricity) if closed else None, 'years': days/365.25 if closed else None}

    found = answer.get('discovery') or {}
    if found.get('date') or found.get('who'):
        result['discovery'] = {'date': found.get('date'), 'by': found.get('who') or None, 'place': found.get('location') or None}
    return result


def ask(name, skybot=None):
    """Asks the JPL about one object; sends its number or designation, nothing else. None if it is not known there; OSError if the service cannot be used."""
    values = {'des': designation(name), 'phys-par': '1', 'discovery': '1'}
    request = urllib.request.Request(SBDB+'?'+urllib.parse.urlencode(values), headers={'User-Agent': 'asteroid-lookup'})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            answer = json.loads(response.read(5_000_000).decode('utf-8', 'replace'))
    except urllib.error.HTTPError as error:
        error.close()
        if error.code in (400, 404):
            return None
        raise
    except ValueError:
        raise OSError('The Small-Body Database gave no usable answer') from None
    return read(answer, name, skybot)
