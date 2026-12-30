"""Bounds of exact arithmetic on numbers written in a document: units, data of Model and relations.

Exact arithmetic has no size limit of its own: 9^9^9^9, 1e999999999 or a constant raised to an exponent with many
decimals never end, and the request cannot be cancelled. Every reader of such text asks here first, before the
number is formed. The units service, `parse_expression`, the bounds of new relations, the kinetic data and
nondimensionalization share these limits.
"""
import math
import re

MAX_EXPONENT = 100          # of a quantity, unit or number, with the powers around it multiplied
MAX_DECADES = 300           # of a number, so that it also fits in binary64
MAX_DIGITS = 3000           # digits of an exact constant; Python prints no integer above 4300
MAX_ROOT_DIGITS = 20000     # digits SymPy forms inside a constant raised to a fraction (a few seconds)


class NumberBoundError(ValueError):
    pass


def literal_decades(text):
    """|log10| of a written decimal number, 0 for zero. Refuses before the number is formed exactly."""
    if len(text) > 40:
        raise NumberBoundError(f'the number {text[:20]}... has too many digits')
    value = abs(complex(text))
    if value == 0 and not re.search('[1-9]', text.lower().partition('e')[0]):
        return 0.
    decades = abs(math.log10(value)) if 0 < value < math.inf else math.inf
    if decades > MAX_DECADES:
        raise NumberBoundError(f'the number {text} is too large or too small')
    return decades


def rational(text):
    """Exact value of a written decimal number."""
    import sympy as sp
    text = text.strip()
    literal_decades(text)
    return sp.Rational(text)


def digits(p, q=1):
    """Decimal digits, rounded up, of the two integers of a fraction."""
    return sum(math.ceil(abs(int(n)).bit_length()*0.30103) for n in (p, q) if abs(int(n)) != 1)


def _root_digits(n, p, q):
    """Digits of the integer that SymPy forms for n**(p/q): it multiplies the factors, each to its power modulo q."""
    from sympy import Integer, perfect_power
    power = perfect_power(n)
    factors = {int(power[0]): int(power[1])} if power else Integer(n).factors(limit=2**15)
    left = {k: v*p % q for k, v in factors.items()}
    left = {k: v for k, v in left.items() if v and math.gcd(v, q) == 1}
    common = math.gcd(*left.values()) if left else 1
    return sum(v//common*math.log10(k) for k, v in left.items())


def admit_rational_power(p, q, ep, eq=1):
    """Refuse (p/q)**(ep/eq) when its exact form is not bounded."""
    p, q, ep, eq = abs(int(p)), int(q), int(ep), int(eq)
    size = digits(p, q)
    if size and size*abs(ep) > MAX_DIGITS*eq:
        raise NumberBoundError(f'it has more than {MAX_DIGITS} digits')
    if eq > 2 and any(n > 1 and _root_digits(n, e, eq) > MAX_ROOT_DIGITS for n, e in ((p, ep), (q, -ep))):
        raise NumberBoundError('this exact root is too long; write the exponent with fewer decimals')


def _logarithm(value):
    """log10 of the size of a constant expression, None when it is zero or has no finite value."""
    number = value.evalf(15)
    if not number.is_Float or not number:
        return None
    # From its binary form, m*2**e: another SymPy expression here would depend on the global flag `evaluate`.
    _, mantissa, exponent, _ = number._mpf_
    try:
        return (math.log2(mantissa) + exponent)*math.log10(2)
    except OverflowError:
        return math.inf if exponent > 0 else -math.inf


def admit_number(value):
    """Refuse a constant outside the range of binary64."""
    if value.is_number and not value.is_zero:
        decades = _logarithm(value)
        if decades is not None and abs(decades) > MAX_DECADES:
            raise NumberBoundError('it is too large or too small')


def admit_power(base, exponent):
    """Refuse base**exponent, typed expressions, before SymPy evaluates it."""
    if not exponent.is_number:
        return
    size = abs(exponent.evalf(15))
    if not size.is_comparable:
        raise NumberBoundError('the exponent is not a real number')
    if size > MAX_EXPONENT:
        raise NumberBoundError(f'the exponent is larger than {MAX_EXPONENT}')
    inner = max((abs(float(f.exp)) for f in base.as_ordered_factors() if f.is_Pow and f.exp.is_Rational), default=0)
    if inner*float(size) > MAX_EXPONENT:
        raise NumberBoundError(f'the exponents multiply to more than {MAX_EXPONENT}')
    if exponent.is_Rational:
        number = base.as_coeff_Mul()[0]
        if number.is_Rational:
            admit_rational_power(number.p, number.q, exponent.p, exponent.q)
    if base.is_number and not base.is_zero:
        decades = _logarithm(base)
        if decades is not None and abs(decades)*float(size) > MAX_DECADES:
            raise NumberBoundError('it is too large or too small')


def admit_exponential(argument):
    """Refuse exp(argument): SymPy turns exp(k*log(a)) into a**k, also inside a sum."""
    import sympy as sp
    for term in sp.Add.make_args(argument):
        factor, rest = term.as_coeff_Mul()
        for logarithm in rest.atoms(sp.log):
            admit_power(logarithm.args[0], factor)
        # A plain number is no danger: SymPy keeps exp(-15000) as it is written, and the other factors of the law can
        # give it an ordinary size, as in exp(50*u-15000). An exponential inside an exponential can grow without limit.
        if term.is_number and not term.is_Rational:
            size = abs(term.evalf(15))
            if size.is_Float and size > MAX_DECADES*math.log(10):
                raise NumberBoundError('it is too large or too small')
