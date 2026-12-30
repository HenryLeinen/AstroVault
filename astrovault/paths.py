"""Fast path containment for catalog-sized loops.

``PurePath.is_relative_to`` builds a path object for every ancestor, which
dominates snapshot time once thousands of frames are compared with many
folders. These helpers compare normalised strings instead. On Windows, upper
and lower case are the same.
"""
import os
from functools import lru_cache
from pathlib import PurePath


@lru_cache(maxsize=1 << 17)
def norm(path):
    return os.path.normcase(PurePath(path))


def within(path, base):
    """True when ``path`` equals ``base`` or lies below it, like ``PurePath.is_relative_to``."""
    p, b = norm(str(path)), norm(str(base))
    return p == b or p.startswith(b if b.endswith(os.sep) else b + os.sep)
