"""Statistical stacking proposal: flag raw LIGHTS that are clear outliers within their own group.

Frames are compared only with frames from the same night, target, filter, exposure and camera,
because absolute HFR, star counts and guiding differ between nights, optics and filters.
A frame is proposed for exclusion only when a metric is both a robust outlier (median absolute
deviation) and clearly worse in relative terms, so a very consistent night does not flag frames
for differences nobody could see. The proposal never changes files or saved rules.
"""
import math
import statistics
from collections import defaultdict


UNITS = {'hfr': 'as recorded', 'fwhm': 'as recorded', 'guiding_rms': 'as recorded', 'eccentricity': 'dimensionless', 'stars': 'count'}
MIN_GROUP = 5
ROBUST_Z = 3.0
# metric: (direction that is worse, relative limit compared with the group median)
LIMITS = {
    'stars': ('low', 0.70),          # clouds, haze, dew, lost focus
    'hfr': ('high', 1.25),
    'fwhm': ('high', 1.25),
    'eccentricity': ('high', 1.30),  # trailing, wind, tilt
    'guiding_rms': ('high', 1.60),
}
LABELS = {'stars': 'stars', 'hfr': 'HFR', 'fwhm': 'FWHM', 'eccentricity': 'eccentricity', 'guiding_rms': 'guiding RMS'}


def _value(frame, metric):
    value = frame.get(metric)
    return value if type(value) in (int, float) and math.isfinite(value) else None


def _unit(frame, metric):
    return frame.get('metric_meta', {}).get(metric, {}).get('unit') or UNITS[metric]


def _group(frame):
    return (frame.get('night'), frame.get('target'), frame.get('filter') or 'Unknown filter', frame.get('exposure'), frame.get('camera'))


def _number(value):
    return f'{value:.0f}' if abs(value) >= 100 else f'{value:.3g}'


def propose(frames):
    """Return {frame id: {'status': 'include'|'exclude', 'reasons': [...], 'compared': [...metrics]}}."""
    groups = defaultdict(list)
    for frame in frames:
        groups[_group(frame)].append(frame)
    result = {}
    for members in groups.values():
        reference = {}
        for metric in LIMITS:
            by_unit = defaultdict(list)
            for frame in members:
                value = _value(frame, metric)
                if value is not None:
                    by_unit[_unit(frame, metric)].append(value)
            for unit, values in by_unit.items():
                if len(values) >= MIN_GROUP:
                    median = statistics.median(values)
                    spread = 1.4826 * statistics.median(abs(v - median) for v in values)
                    reference[metric, unit] = (median, spread)
        for frame in members:
            reasons, compared = [], []
            for metric, (worse, relative) in LIMITS.items():
                value = _value(frame, metric)
                ref = reference.get((metric, _unit(frame, metric)))
                if value is None or ref is None or ref[0] <= 0:
                    continue
                compared.append(metric)
                median, spread = ref
                z = (value - median) / spread if spread > 0 else (math.inf if value > median else -math.inf if value < median else 0)
                ratio = value / median
                if (worse == 'high' and z > ROBUST_Z and ratio > relative) or (worse == 'low' and z < -ROBUST_Z and ratio < relative):
                    reasons.append(f'{LABELS[metric]} {_number(value)} vs median {_number(median)} ({ratio:.0%})')
            result[frame['id']] = {'status': 'exclude' if reasons else 'include', 'reasons': reasons, 'compared': compared}
    return result
