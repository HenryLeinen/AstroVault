"""Guide setup of raw lights, read from PHD2 guide logs.

Image headers rarely name the guide scope. PHD2 writes a guide log per evening whose guiding sessions
state the equipment profile, the guide camera and the focal length PHD2 was set to. A light belongs to
the session that guided during its exposure. PHD2 knows no guide-scope model, so the profile name stands
for it until the equipment review names the device; several profiles can be confirmed as one scope.

Log times are local times without a zone, so light times are converted to the archive's timezone.
"""
import bisect
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

LOG_NAME = re.compile(r'phd2_guidelog.*\.txt', re.I)
BEGINS = re.compile(r'Guiding Begins at (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)')
ENDS = re.compile(r'Guiding Ends at (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)')
STEP = re.compile(r'\d+,(\d+(?:\.\d+)?),')
FIELDS = {'profile': re.compile(r'^\s*Equipment Profile = (.*)'), 'camera': re.compile(r'^\s*Camera = ([^,\r\n]*)'),
          'focal': re.compile(r'\bFocal length = (\d+(?:\.\d+)?)')}
OAG = re.compile(r'\bOAG\b|OAG$|off[- ]?axis', re.I)
OAG_NAME = 'Off-axis guider'
KEY = 'PHD2 guide log'
TOLERANCE = 0.05
LONGEST = timedelta(hours=24)


def is_log(path):
    return bool(LOG_NAME.fullmatch(Path(path).name))


def parse(path):
    """Guiding sessions of one log: [{'begin', 'end', 'profile', 'camera', 'focal'}] in local time."""
    sessions, current, last = [], None, 0.0

    def close(end=None):
        nonlocal current
        if current and current.get('profile'):
            # PHD2 writes no end line when it is stopped hard; the last guide step then ends the session.
            begin = datetime.fromisoformat(current['begin'])
            end = datetime.fromisoformat(end) if end else begin + timedelta(seconds=last)
            if begin < end <= begin + LONGEST:
                sessions.append({'camera': '', 'focal': None} | current | {'end': end.isoformat(' ')})
        current = None
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            if current is not None:
                step = STEP.match(line)
                if step:
                    last = float(step[1])
                    continue
            found = BEGINS.match(line)
            if found:
                close()
                current, last = {'begin': found[1]}, 0.0
                continue
            if current is None:
                continue
            found = ENDS.match(line)
            if found:
                close(found[1])
                continue
            for key, pattern in FIELDS.items():
                if key not in current:
                    found = pattern.search(line)
                    if found:
                        current[key] = float(found[1]) or None if key == 'focal' else found[1].strip()
    close()
    return sessions


def _same(a, b):
    return bool(a and b) and abs(a - b) <= TOLERANCE * max(a, b)


def off_axis(profile, focal, imaging_focal):
    """Whether a profile guides through the imaging telescope: it says so, or PHD2 uses that telescope's focal length."""
    return bool(OAG.search(profile or '')) or _same(focal, imaging_focal)


def _setup(session):
    return session['profile'], session['camera'], session['focal']


class Timeline:
    """Guiding sessions of all logs, ordered by time. Copies of one log count once."""

    def __init__(self, logs):
        unique = {(s['begin'], s['end'], *_setup(s)): s for sessions in logs for s in sessions}
        self.sessions = sorted(((datetime.fromisoformat(s['begin']), datetime.fromisoformat(s['end']), s) for s in unique.values()),
                               key=lambda s: s[:2])
        self.begins = [s[0] for s in self.sessions]
        self.longest = max((e - b for b, e, _ in self.sessions), default=timedelta(0))

    def at(self, start, end, imaging_focal=None):
        """The setup that guided longest between two local times. None without guiding, or when two setups guided at once."""
        first = bisect.bisect_left(self.begins, start - self.longest)
        overlaps = {}
        for begin, stop, session in self.sessions[first:bisect.bisect_left(self.begins, end)]:
            shared = (min(end, stop) - max(start, begin)).total_seconds()
            # An off-axis guider works at the focal length of its own telescope: another one means another rig.
            if shared <= 0 or OAG.search(session['profile']) and session['focal'] and imaging_focal and not _same(session['focal'], imaging_focal):
                continue
            overlaps.setdefault(_setup(session), []).append((shared, max(start, begin), min(end, stop)))
        if not overlaps:
            return None
        ranked = sorted(overlaps, key=lambda s: -sum(o[0] for o in overlaps[s]))
        for other in ranked[1:]:
            if any(min(a[2], b[2]) > max(a[1], b[1]) for a in overlaps[ranked[0]] for b in overlaps[other]):
                return None
        return ranked[0]


def _focal(value):
    try:
        return float(value) or None
    except (TypeError, ValueError):
        return None


def match(lights, logs, zone):
    """{light id: (profile, camera, focal length, 'time' or 'night')}.

    lights: (id, observed UTC, exposure, focal length, night, telescope, camera). A light without guiding of its own
    takes the setup of its night when all guided lights of the same telescope and camera that night used one."""
    timeline, result, nights, rest = Timeline(logs), {}, {}, []
    for light_id, observed, exposure, focal, *rig in lights:
        if not observed:
            continue
        start = datetime.fromisoformat(str(observed).replace('Z', '+00:00'))
        start = start.replace(tzinfo=start.tzinfo or timezone.utc)
        end = start + timedelta(seconds=max(exposure or 0, 1))
        setup = timeline.at(*(t.astimezone(zone).replace(tzinfo=None) for t in (start, end)), _focal(focal))
        if setup:
            result[light_id] = (*setup, 'time')
            nights.setdefault(tuple(rig), set()).add(setup)
        else:
            rest.append((light_id, tuple(rig)))
    for light_id, rig in rest:
        if rig[0] and len(nights.get(rig, ())) == 1:
            result[light_id] = (*next(iter(nights[rig])), 'night')
    return result
