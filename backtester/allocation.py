"""Exact whole ticks for capped, volatility-scaled momentum weights."""
from decimal import Decimal
from fractions import Fraction
from math import isqrt, lcm
from statistics import variance

TICKS = 10**12
CAP = Decimal("0.20")
CAP_NUM, CAP_DEN = CAP.as_integer_ratio()
LIMIT = CAP_NUM*TICKS // CAP_DEN


def centered(values):
    """Clear denominators and center. The common positive scale cancels."""
    unit = lcm(*(v.denominator for v in values.values()))
    raw = {s: v.numerator * (unit // v.denominator) for s, v in values.items()}
    total = sum(raw.values())
    return {s: len(raw)*v - total for s, v in raw.items()}


def _positive(x, y, a, b):
    """Sign of x sqrt(b) + y sqrt(a), including exact cancellation."""
    if x >= 0 and y >= 0:
        return bool(x or y)
    if x <= 0 and y <= 0:
        return False
    delta = x*x*b - y*y*a
    return delta > 0 if x > 0 else delta < 0


def _square(x, y, a, b):
    # Rational and sqrt(a*b) coefficients of the squared score.
    return x*x*b + y*y*a, 2*x*y


def _floor(pair, total, a, b, scale2):
    """Resolve a tick boundary exactly by squaring nonnegative quantities."""
    x, y = pair
    u, v = total
    if _positive(CAP_DEN*x-CAP_NUM*u, CAP_DEN*y-CAP_NUM*v, a, b):
        x, y, u, v = CAP_NUM, 0, CAP_DEN, 0
    p, q = _square(x, y, a, b)
    r, s = _square(u, v, a, b)
    num = scale2.numerator*TICKS*TICKS
    den = scale2.denominator
    low, high = 0, LIMIT + 1
    while high-low > 1:
        mid = (low+high)//2
        # Is mid strictly greater than the exact scaled target?
        k = mid*mid*den
        if _positive(k*r-num*p, k*s-num*q, a*b, 1):
            high = mid
        else:
            low = mid
    return low


def _bounds(pair, roots):
    lo = hi = 0
    for value, root in zip(pair, roots):
        product = value*root
        lo += product + min(value, 0)
        hi += product + max(value, 0)
    return max(0, lo), max(0, hi)


def allocate_ticks(left, right, returns):
    """Each horizon contributes its centered integer vector divided by its norm.

    Enclose the two square roots and the risk multiplier between adjacent
    fixed-point integers. Only ambiguous floors need the exact comparison.
    """
    scale2 = Fraction(1)
    if len(returns) >= 20:
        risk2 = variance([Fraction(x) for x in list(returns)[-20:]]) * 252
        if risk2:
            scale2 = min(scale2, Fraction(9, 400) / risk2)
    if not right:
        # One horizon has a common denominator. Floor the squared ratio
        # using integer square root, including when volatility binds.
        total = sum(max(0, x) for x in left.values()) or 1
        result = {}
        for s, x in left.items():
            budget = min(max(0, x)*TICKS, LIMIT*total)
            ticks = isqrt(budget**2 * scale2.numerator // (total**2 * scale2.denominator))
            result[s] = Decimal(ticks).scaleb(-12)
        return result
    a = sum(x*x for x in left.values()) or 1
    b = sum(y*y for y in right.values()) or 1
    unit = 1 << 96
    scale = isqrt(scale2.numerator * unit**2 // scale2.denominator)
    roots = isqrt(b*unit**2), isqrt(a*unit**2)
    active = {}
    result = dict.fromkeys(left, Decimal("0E-12"))
    for s, x in left.items():
        y = right.get(s, 0)
        if _positive(x, y, a, b):
            active[s] = x, y
    if not active:
        return result
    total = tuple(map(sum, zip(*active.values())))
    low, high = _bounds(total, roots)
    for s, pair in active.items():
        lo, hi = _bounds(pair, roots)
        lower = min(CAP_DEN*lo, CAP_NUM*high)*scale*TICKS // (CAP_DEN*high*unit)
        upper = (min(CAP_DEN*hi, CAP_NUM*low)*(scale+1)*TICKS // (CAP_DEN*low*unit)
                 if low else None)
        ticks = lower if lower == upper else _floor(pair, total, a, b, scale2)
        result[s] = Decimal(ticks).scaleb(-12)
    return result
