"""Reuse of pure symbolic functions, and exact witnesses for contradiction tests.

Two devices, neither of which skips a check:

- `pure` keeps the results of a deterministic function of its arguments. The key is the complete
  argument tuple and the SymPy context (assumptions and evaluation flags). An argument with a
  floating-point number is never matched, because SymPy equality ignores its precision. Failures are
  not kept. Memory only, bounded.
- `consistent_point` and `can_be_nonzero` answer the only question that `validate` asks of a proof
  engine: is a contradiction *proved*? A point of the declared domains that satisfies every premise
  and makes the expression nonzero shows that no sound proof of the contradiction exists, so the
  (much slower) proof search is needed only when no such point is found.
"""
from collections import OrderedDict
from dataclasses import fields, is_dataclass
import functools
from threading import RLock

import sympy as sp
from sympy.core.assumptions import _assume_defined

from .preparation import proof_reuse, symbolic_context


def exact(value):
    """True when SymPy equality of this argument implies identity (no floating-point precision)."""
    if isinstance(value, (tuple, list)):
        return all(map(exact, value))
    if is_dataclass(value):
        return all(exact(getattr(value, field.name)) for field in fields(value))
    return not (isinstance(value, sp.Basic) and _floating(value))


@functools.lru_cache(maxsize=65536)
def _floating(expression):
    # Two equal expressions both contain a Float or neither does, so this memo is itself exact.
    return isinstance(expression, sp.Float) or any(_floating(argument) for argument in expression.args if isinstance(argument, sp.Basic))


def by_object(limit):
    """Bounded memo of a function of one expression, matched by the expression object itself.

    Equal expressions may print differently (a symbol keeps the assumptions it was declared with, in
    order), so equality never answers here. The object is kept alive beside its result.
    """
    def decorate(function):
        kept, lock = OrderedDict(), RLock()

        @functools.wraps(function)
        def wrapper(expression):
            if not proof_reuse():
                return function(expression)
            key = id(expression)
            with lock:
                if key in kept:
                    return kept[key][1]
            result = function(expression)
            with lock:
                kept[key] = (expression, result)
                while len(kept) > limit:
                    kept.popitem(last=False)
            return result
        wrapper.kept = kept
        return wrapper
    return decorate


@by_object(65536)
def structure(expression):
    """`sp.srepr`, the text used by identities and signatures, printed once per expression object."""
    return sp.srepr(expression)


def printed(value):
    """The printed structure of every expression in an argument, beside which equality is still compared."""
    if isinstance(value, (tuple, list)):
        return tuple(map(printed, value))
    if is_dataclass(value):
        return tuple(printed(getattr(value, field.name)) for field in fields(value))
    return structure(value) if isinstance(value, sp.Basic) else None


def exact_items(mapping):
    """A key for a mapping of expressions, by equality and printed structure."""
    return frozenset((key, value, printed(key), printed(value)) for key, value in mapping.items())


def pure(maxsize, expressions=False):
    """`expressions`: the result contains expressions, so equal arguments that print differently are
    different arguments; otherwise a later signature could show the declaration of an earlier one."""
    def decorate(function):
        kept = OrderedDict()
        lock = RLock()
        counts = {'hits': 0, 'misses': 0}

        @functools.wraps(function)
        def wrapper(*args):
            if not proof_reuse() or not exact(args):
                return function(*args)
            key = (args, printed(args) if expressions else None, symbolic_context())
            with lock:
                if key in kept:
                    kept.move_to_end(key)
                    counts['hits'] += 1
                    return kept[key]
            result = function(*args)
            with lock:
                counts['misses'] += 1
                kept[key] = result
                while len(kept) > maxsize:
                    kept.popitem(last=False)
            return result

        def clear():
            with lock:
                kept.clear()
                counts.update(hits=0, misses=0)
        wrapper.uncached = function
        wrapper.clear = clear
        wrapper.evidence = lambda: {'entries': len(kept), **counts}
        return wrapper
    return decorate


_FACTS = tuple(sorted(_assume_defined))


def _admits(quantity, point):
    """The point has every property that SymPy knows of the quantity.

    Each fact is asked by name: `assumptions0` is empty for an applied function, whatever its typing.
    """
    known = ((name, getattr(quantity, 'is_' + name)) for name in _FACTS)
    return all(value is None or getattr(point, 'is_' + name) is value for name, value in known)


def consistent_point(quantity, allowed, start=1):
    """An exact point of the allowed real set that the typing of the quantity admits, or None."""
    if sp.assumptions.global_assumptions:
        return None
    candidates = [sp.Integer(start), sp.Integer(-start), sp.S.Zero]
    if isinstance(allowed, sp.Interval) and allowed.inf.is_finite and allowed.sup.is_finite:
        candidates = [(allowed.inf + allowed.sup)/2, allowed.inf + (allowed.sup - allowed.inf)/sp.Integer(start + 2)]
    elif isinstance(allowed, sp.FiniteSet):
        candidates = list(allowed)
    for point in candidates:
        if point.is_Rational and allowed.contains(point) is sp.S.true and _admits(quantity, point):
            return point
    return None


def _quantities(expression, found):
    """Opaque scalar quantities of an algebraic expression; False for any other construction."""
    if isinstance(expression, (sp.Symbol, sp.core.function.AppliedUndef)):
        found.add(expression)
        return True
    if expression.is_Rational:
        return True
    if expression.is_Add or expression.is_Mul or expression.is_Pow and expression.exp.is_Rational:
        return all(_quantities(argument, found) for argument in expression.args)
    return False


def can_be_nonzero(expression, sets):
    """True when a point of the declared sets makes the expression finite and nonzero; None if not found."""
    found = set()
    if not _quantities(expression, found):
        return None
    point = {}
    for index, quantity in enumerate(sorted(found, key=sp.srepr)):
        value = consistent_point(quantity, sets.get(quantity, sp.S.Reals), sp.prime(index + 1))
        if value is None:
            return None
        point[quantity] = value
    value = expression.xreplace(point)
    return True if value.is_finite is True and value.is_nonzero is True else None
