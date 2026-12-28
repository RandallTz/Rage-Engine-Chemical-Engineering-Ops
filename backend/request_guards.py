"""Guards for values of a decoded JSON body that a diagram route echoes or converts.

A JSON body can carry integers beyond the float range, NaN and Infinity (Python's reader accepts them) and lone
surrogates. The first breaks math.isfinite; the others cannot be written back in a strict UTF-8 JSON response.
"""

import math


def number(v):
    """A finite int or float; a bool or an integer beyond the float range is not one."""
    try:
        return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v)
    except OverflowError:
        return False


def text(v):
    """Non-empty text that UTF-8 can encode."""
    if not isinstance(v, str) or not v:
        return False
    try:
        v.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def printable(v):
    """`v` as text that can be written in a response: a lone surrogate is shown as its escape."""
    return str(v).encode("utf-8", "backslashreplace").decode("utf-8")
