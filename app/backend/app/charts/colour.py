"""The colour difference that chart extraction uses: CIE 1976 ΔE*ab between two sRGB colours, through CIE XYZ under the
D65 white point. A plain, published formula with no package behind it; the tests check it against reference values. It is
not CIEDE2000, and nothing here claims to be perceptually uniform: two clusters closer than the profile's threshold are
shown to the person as ambiguous, never decided by it."""
import math
from functools import lru_cache

_WHITE = (0.95047, 1.0, 1.08883)   # D65, 2° observer


def _linear(channel: int) -> float:
    value = channel / 255
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _f(t: float) -> float:
    return t ** (1 / 3) if t > (6 / 29) ** 3 else t / (3 * (6 / 29) ** 2) + 4 / 29


@lru_cache(maxsize=65536)
def lab(rgb: tuple) -> tuple:
    """(L*, a*, b*) of an sRGB colour given as three integers 0..255."""
    r, g, b = (_linear(c) for c in rgb)
    x = 0.4124564 * r + 0.3575761 * g + 0.1804375 * b
    y = 0.2126729 * r + 0.7151522 * g + 0.0721750 * b
    z = 0.0193339 * r + 0.1191920 * g + 0.9503041 * b
    fx, fy, fz = _f(x / _WHITE[0]), _f(y / _WHITE[1]), _f(z / _WHITE[2])
    return 116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz)


def difference(first, second) -> float:
    """ΔE*ab (CIE76) between two sRGB colours."""
    return math.dist(lab(tuple(first)), lab(tuple(second)))
