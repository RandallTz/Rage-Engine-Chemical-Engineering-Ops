"""Bounds on newly authored expression text, decided on its syntax tree before any exact arithmetic.

Exact arithmetic has no size limit of its own: a constant power, or the expansion that decides
whether a relation is an identity, can grow without bound. The estimates are upper bounds that
cost no expansion. They apply to new operations only; a saved history replays as recorded.
"""
import functools
import math
import re
from fractions import Fraction

from core.expresiones_motor import ErrorExpresion, analizar

from .dimensions import JournalError

MAX_EXPONENT = 100
MAX_TERMS = 600          # terms of the expanded numerator or denominator
MAX_EXP_TERMS = 20       # terms of an exp argument: each one becomes a factor of the exponential
MAX_DIGITS = 3000        # digits of an exact constant; Python prints no integer above 4300
_CEILING = 10**6         # an estimate above this is only "too large"
_LITERAL = re.compile(r'(?<![A-Za-z0-9_.])((?:\d+(?:\.\d*)?|\.\d+))(?:[eE][+-]?\d+)?')


class _AnyName:
    def __contains__(self, name):
        return name not in ('pi', 'e')     # the constants; a quantity with that name is refused by the parser


def _power_terms(terms, exponent):
    count = math.ceil(exponent)
    return 1 if terms <= 1 else min(_CEILING, math.comb(terms+count-1, count))


def _constant(name, values):
    """Binary64 value of a constant operation; infinity when it overflows, nan when it has no real value."""
    try:
        if name == '^':
            result = values[0]**values[1]
            return result if isinstance(result, float) else math.nan
        operations = {'+': lambda a, b: a+b, '-': lambda a, b: a-b, '*': lambda a, b: a*b, '/': lambda a, b: a/b,
                      'neg': lambda a: -a, 'exp': math.exp, 'log': math.log, 'sqrt': math.sqrt, 'min': min, 'max': max}
        return operations[name](*values)
    except OverflowError:
        return math.inf
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return math.nan   # the typed parser reports it with its own message


class _Size:
    """Value of a constant (None with quantities), numerator terms, denominator factors and constant digits."""

    def __init__(self, value, terms=1, factors=None, digits=1):
        self.value, self.terms, self.factors, self.digits = value, terms, factors or {}, digits

    def denominator(self, without=None):
        without = without or {}
        total = 1
        for base, (terms, exponent) in self.factors.items():
            total = min(_CEILING, total*_power_terms(terms, max(0, exponent-without.get(base, (1, 0))[1])))
        return total


def _merge(first, second, combine):
    merged = dict(first)
    for base, (terms, exponent) in second.items():
        merged[base] = (terms, combine(merged[base][1], exponent) if base in merged else exponent)
    return merged


def _divisor(node, size, exponent):
    """Factors that dividing by node**exponent adds; a power of the same base stays one factor."""
    if node[0] == 'op' and node[1] == '^' and size['exponents'].get(node, 0) > 0:
        return _divisor(node[2][0], size, exponent*size['exponents'][node])
    if node[0] == 'op' and node[1] == '*':
        return _merge(_divisor(node[2][0], size, exponent), _divisor(node[2][1], size, exponent), lambda a, b: a+b)
    terms = size['sizes'][node].terms
    return {node: (terms, exponent)} if terms > 1 else {}


def _measure(tree):
    known = {'sizes': {}, 'exponents': {}}

    def visit(node, power):
        size = known['sizes'][node] = operation(node, power)
        if size.digits > MAX_DIGITS:
            raise JournalError('A constant in this expression is too long for exact arithmetic (more than '+str(MAX_DIGITS)+' digits). Simplify the constant before recording it.')
        if max(size.terms, size.denominator()) > MAX_TERMS:
            raise JournalError('This expression expands to more than '+str(MAX_TERMS)+' terms. Lower its powers, or record its parts as separate relations.')
        return size

    def operation(node, power):
        if node[0] == 'num':
            exact = Fraction(str(node[1]))
            return _Size(node[1], digits=len(str(exact.numerator))+len(str(exact.denominator)))
        if node[0] == 'var':
            return _Size(None)
        name, children = node[1], node[2]
        if name == '^':
            exponent = visit(children[1], 1)
            value = exponent.value
            if value is None:
                if children[1][0] != 'var':   # it could cancel to an unbounded number; the parser names a single quantity
                    raise JournalError('An exponent must be a constant number, without quantities.')
                visit(children[0], power)
                return _Size(None)
            if math.isnan(value):
                return _Size(math.nan)
            if power*max(1, abs(value)) > MAX_EXPONENT:
                raise JournalError('Powers above '+str(MAX_EXPONENT)+' are not admitted in a declared expression.')
            base = visit(children[0], power*max(1, abs(value)))
            known['exponents'][node] = value
            digits = math.ceil(base.digits*max(1, abs(value)))
            constant = None if base.value is None else _constant('^', [float(base.value), float(value)])
            if value >= 0:
                factors = {key: (terms, count*value) for key, (terms, count) in base.factors.items()}
                return _Size(constant, _power_terms(base.terms, value), factors, digits)
            return _Size(constant, _power_terms(base.denominator(), -value), _divisor(children[0], known, -value), digits)
        function = name not in ('+', '-', '*', '/', 'neg')
        # A function is one new generator: the powers around it do not expand its argument.
        sizes = [visit(child, 1 if function and name != 'sqrt' else power) for child in children]
        values = [size.value for size in sizes]
        constant = None if None in values else _constant(name, values)
        digits = sum(size.digits for size in sizes)
        if function:
            if name == 'exp' and constant is not None and math.isinf(values[0]):
                raise JournalError('A constant exponent of exp in this expression is too large to represent.')
            if name == 'exp' and sizes[0].terms > MAX_EXP_TERMS:
                raise JournalError('An argument of exp expands to more than '+str(MAX_EXP_TERMS)+' terms. Record it as a separate quantity.')
            return _Size(constant)
        if name == 'neg':
            return _Size(constant, sizes[0].terms, sizes[0].factors, digits)
        first, second = sizes
        if name in ('+', '-'):
            factors = _merge(first.factors, second.factors, max)
            common = _Size(None, 1, factors)
            return _Size(constant, first.terms*common.denominator(first.factors)+second.terms*common.denominator(second.factors), factors, digits)
        if name == '*':
            return _Size(constant, first.terms*second.terms, _merge(first.factors, second.factors, lambda a, b: a+b), digits)
        return _Size(constant, first.terms*second.denominator(), _merge(first.factors, _divisor(children[1], known, 1), lambda a, b: a+b), digits)

    visit(tree, 1)


def admit_expressions(texts):
    """Reject new text whose exact value would silently change or whose exact form is unbounded.

    The two sides of a relation are measured together, because their difference is simplified.
    """
    trees = [tree for tree in map(_tree, texts) if tree is not None]
    if trees:
        _measure(functools.reduce(lambda left, right: ('op', '-', (left, right)), trees))


def _tree(text):
    for literal in _LITERAL.finditer(text):
        if float(literal[0]) == 0 and re.search('[1-9]', literal[1]):
            shown = literal[0] if len(literal[0]) <= 24 else literal[0][:10]+'...'+literal[0][-4:]
            raise JournalError('The number '+shown+' is too small to represent; it would become zero.')
    try:
        return analizar(text, _AnyName())
    except ErrorExpresion:
        return None   # the typed parser reports syntax with its own message
    except RecursionError as error:
        raise JournalError('The expression is nested too deeply.') from error
