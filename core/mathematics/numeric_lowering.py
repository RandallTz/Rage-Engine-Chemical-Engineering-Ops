"""Numeric lowering of exact expressions: declared exact data must reach numpy as floats.

``sympy.lambdify`` prints an exact Integer or Rational as Python ints. A declared datum with many
digits (for example 0.0007000000000000001) produces integers beyond int64 inside ``sqrt``, ``log``
or fractional powers, and numpy then receives an object array: "loop of ufunc does not support
argument 0 of type int". Replacing those exact numbers by correctly rounded floats before printing
is the same value the evaluation would use anyway; the symbolic derivation is not touched.
"""
import sympy as sp
from sympy.core.function import AppliedUndef

from core.cancellation import check as check_cancelled
from core.mathematics.errors import MathematicsError

_INT64 = 2 ** 62


def float_constants(expression):
    """Replace every exact Integer/Rational with a magnitude or denominator beyond a safe int64 by a Float.

    Accepts an expression or a (nested) list/tuple/Matrix of expressions and returns the same shape.
    """
    if isinstance(expression, (list, tuple)):
        return type(expression)(float_constants(e) for e in expression)
    if isinstance(expression, sp.MatrixBase):
        return expression.applyfunc(float_constants)
    if not isinstance(expression, sp.Basic):
        return expression
    replacements = {}
    for number in expression.atoms(sp.Rational):
        if abs(number.p) > _INT64 or number.q > _INT64:
            replacements[number] = sp.Float(number, 17)
    return expression.xreplace(replacements) if replacements else expression


class UnboundQuantity(MathematicsError):
    """An expression to evaluate names a quantity that is not one of its arguments."""


def _flat(items):
    for item in items if isinstance(items, (list, tuple, sp.MatrixBase)) else [items]:
        if isinstance(item, (list, tuple, sp.MatrixBase)):
            yield from _flat(item)
        else:
            yield item


def require_bound(arguments, expression):
    """Refuse an expression with a symbol or an undefined function that is not an argument.

    ``sympy.lambdify`` executes generated source. It renames unsafe argument names, but writes the name of
    any other symbol or undefined function into that source as it is. Those names come from the model
    document, so an unbound one could run as code or silently mean a library function.
    """
    arguments = set(_flat(arguments))
    compound = {a: sp.Dummy() for a in arguments if isinstance(a, sp.Basic) and not isinstance(a, sp.Symbol)}
    for item in _flat(expression):
        if not isinstance(item, sp.Basic):
            continue
        if not (item.atoms(sp.Symbol) <= arguments and item.atoms(AppliedUndef) <= arguments):
            item = item.xreplace(compound)      # an argument x(t) also binds the t inside it
            bound = arguments | set(compound.values())
            loose = (item.free_symbols - bound) | item.atoms(AppliedUndef)
            loose |= {q for q in item.atoms(sp.Symbol) - bound if not q.name.isidentifier()}     # a sum index is printed too
            if loose:
                raise UnboundQuantity('The equations to evaluate contain a quantity without a value or an equation: '
                                      + ', '.join(sorted(str(q)[:80] for q in loose)[:5]) + '.')


def lambdify_checked(arguments, expression, *args, **kwargs):
    """``sympy.lambdify`` after ``require_bound``. Model expressions are never lowered without this check."""
    check_cancelled()
    require_bound(arguments, expression)
    return sp.lambdify(arguments, expression, *args, **kwargs)


def lambdify_numeric(arguments, expression, *args, **kwargs):
    """``lambdify_checked`` over ``float_constants(expression)``."""
    return lambdify_checked(arguments, float_constants(expression), *args, **kwargs)
