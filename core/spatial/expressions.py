"""Published v2 trees as linear forms in the unknown fields, and their numerical evaluation.

Coefficients are sympy expressions built node by node (text is never parsed),
and ``evaluate`` walks them with NumPy (nothing is compiled).
"""
import math

import numpy as np
import sympy as sp

from .errors import SpatialError

FUNCTIONS = {'exp': (sp.exp, np.exp), 'log': (sp.log, np.log), 'sin': (sp.sin, np.sin), 'cos': (sp.cos, np.cos),
             'tan': (sp.tan, np.tan), 'tanh': (sp.tanh, np.tanh), 'sinh': (sp.sinh, np.sinh), 'cosh': (sp.cosh, np.cosh),
             'atan': (sp.atan, np.arctan), 'abs': (sp.Abs, np.abs)}
_NUMERIC = {**{symbolic: numeric for symbolic, numeric in FUNCTIONS.values()}, sp.sign: np.sign}
# Keys of a linear form: FREE, (VALUE, u), (GRADIENT, u), (SLOPE, u, axis) for the coefficient of du/dx and
# (FLUX, u, axis) for the K of d/dx(K du/dx).
MAX_STEPS = 20
FREE = ('free',)
VALUE, GRADIENT, SLOPE, FLUX = 'value', 'gradient', 'slope', 'flux'


def symbol(name):
    return sp.Symbol(name, real=True)


class Reader:
    """Reads trees of one published problem. ``varies`` maps a symbol id to the coordinates it depends on."""

    def __init__(self, unknowns, axes, varies, time=None, definitions=None):
        self.unknowns, self.axes, self.varies, self.time = unknowns, axes, varies, time
        self.definitions = definitions or {}
        self.place = ''

    def fail(self, code, message):
        raise SpatialError(code, self.place, self.place + ': ' + message)

    def depends(self, expression, axis):
        return any(str(s) == axis or axis in self.varies.get(str(s), ()) for s in expression.free_symbols)

    def read(self, tree, place):
        self.place = place
        return {key: value for key, value in self._form(tree).items() if value != 0}

    def _constant(self, form, message):
        if any(value != 0 for key, value in form.items() if key != FREE):
            self.fail('nonlinear', message)
        return form.get(FREE, sp.S.Zero)

    def _scaled(self, form, factor):
        for key in form:
            if key[0] == FLUX and form[key] != 0 and self.depends(factor, key[2]):
                self.fail('not_conservative', 'a factor that varies along ' + key[2] + ' multiplies the divergence of the flux. '
                          'Keep the balance in its conservative form (the local law before it is divided or multiplied).')
        return {key: value * factor for key, value in form.items()}

    def _form(self, tree):
        kind = tree['tipo']
        if kind == 'numero':
            return {FREE: sp.Integer(tree['valor']) if isinstance(tree['valor'], int) else sp.Rational(repr(tree['valor']))}
        if kind == 'simbolo':
            name = tree['id']
            if name in self.unknowns:
                return {(VALUE, name): sp.S.One}
            if self.time is not None and name == self.time:
                self.fail('transient', 'the model depends on time; only steady models are executed in space.')
            return {FREE: self.definitions.get(name, symbol(name))}
        if kind == 'suma':
            total = {}
            for item in tree['argumentos']:
                for key, value in self._form(item).items():
                    total[key] = total.get(key, sp.S.Zero) + value
            return total
        if kind == 'producto':
            result, factor = None, sp.S.One
            for item in tree['argumentos']:
                form = self._form(item)
                if any(value != 0 for key, value in form.items() if key != FREE):
                    if result is not None:
                        self.fail('nonlinear', 'an unknown field multiplies itself, its gradient or another unknown; only linear balances are executed.')
                    result = form
                else:
                    factor *= form.get(FREE, sp.S.Zero)
            return {FREE: factor} if result is None else self._scaled(result, factor)
        if kind == 'cociente':
            below = self._constant(self._form(tree['denominador']), 'an unknown field occurs in a denominator; only linear balances are executed.')
            if below == 0:
                self.fail('division_by_zero', 'the published equation divides by zero.')
            return self._scaled(self._form(tree['numerador']), 1 / below)
        if kind == 'potencia':
            message = 'an unknown field occurs in a power; only linear balances are executed.'
            return {FREE: self._constant(self._form(tree['base']), message) ** self._constant(self._form(tree['exponente']), message)}
        if kind == 'funcion':
            if tree['nombre'] not in FUNCTIONS:
                self.fail('unsupported_function', 'the function ' + str(tree['nombre']) + ' is not evaluated in space.')
            arguments = [self._constant(self._form(a), 'an unknown field occurs inside ' + tree['nombre'] + '; only linear balances are executed.')
                         for a in tree['argumentos']]
            return {FREE: FUNCTIONS[tree['nombre']][0](*arguments)}
        if kind == 'llamada':
            inside = [self._form(a) for a in tree['argumentos']]
            if any(key != FREE and value != 0 for form in inside for key, value in form.items()):
                self.fail('nonlinear', tree['funcionId'] + ' depends on an unknown field; only linear balances are executed.')
            self.fail('unsupported_function', tree['funcionId'] + ' is an unknown function of data; declare it as a field of the coordinates or as a constant.')
        if kind == 'gradiente':
            form = {key: value for key, value in self._form(tree['expresion']).items() if value != 0}
            if not form or any(key[0] != VALUE or any(self.depends(value, a) for a in self.axes) for key, value in form.items()):
                self.fail('unsupported_form', 'a gradient of something other than the unknown fields occurs.')
            return {(GRADIENT, key[1]): value for key, value in form.items()}
        if kind == 'divergencia':
            form = {key: value for key, value in self._form(tree['expresion']).items() if value != 0}
            if not form or any(key[0] != GRADIENT for key in form) or set(tree['coordenadas']) != set(self.axes):
                self.fail('unsupported_form', 'a divergence of something other than a gradient flux occurs.')
            return {(FLUX, key[1], axis): value for key, value in form.items() for axis in self.axes}
        if kind == 'derivada':
            return self._derivative(tree)
        self.fail('unsupported_form', 'the term ' + str(kind) + ' is not executed in space.')

    def _derivative(self, tree):
        axis, form = tree['respecto'], self._form(tree['expresion'])
        if axis == self.time:
            self.fail('transient', 'the model has a time derivative; only steady models are executed in space.')
        if axis not in self.axes:
            self.fail('unsupported_form', 'a derivative with respect to ' + str(axis) + ' occurs.')
        for _ in range(tree['orden']):
            result = {}
            for key, value in form.items():
                if value == 0:
                    continue
                if key == FREE:
                    if any(axis in self.varies.get(str(s), ()) for s in value.free_symbols):
                        self.fail('not_conservative', 'the derivative of a material property along ' + axis + ' occurs by itself. '
                                  'Keep the divergence of the flux in its conservative form (do not expand the product).')
                    target, derived = FREE, sp.diff(value, symbol(axis))
                elif key[0] == VALUE and not self.depends(value, axis):
                    target, derived = (SLOPE, key[1], axis), value
                elif key[0] == SLOPE and key[2] == axis:
                    target, derived = (FLUX, key[1], axis), value
                elif key[0] == SLOPE:
                    self.fail('cross_derivative', 'a mixed derivative (' + key[2] + ', ' + axis + ') occurs; only isotropic fluxes are executed.')
                else:
                    self.fail('unsupported_form', 'a derivative of an order above the second occurs.')
                result[target] = result.get(target, sp.S.Zero) + derived
            form = result
        return form


def settled(expression, operation=lambda e: sp.cancel(sp.together(e))):
    """``operation`` done around the functions of the expression and not inside: exp(a + b) stays one number that can be written."""
    names = {part: sp.Dummy(real=True) for part in expression.atoms(sp.Function)}
    return operation(expression.xreplace(names)).xreplace({name: part for part, name in names.items()})


def proportion(above, below):
    """``above / below`` with common factors cancelled, also when one has exp(a) where the other has exp(-a)."""
    quotient, names = above / below, {}
    for part in sorted(quotient.atoms(sp.exp), key=sp.default_sort_key):
        if part not in names:
            name = sp.Dummy(positive=True)
            names[part], names[sp.exp(-part.args[0])] = name, 1 / name
    parts = {name: part for part, name in names.items() if name.is_Symbol}
    return settled(quotient.xreplace(names)).xreplace(parts)


def _vanishes(expression):
    """Whether a sum is zero whatever its symbols are. One point where it is not is enough to know that it is not."""
    if not expression.is_Add:
        return expression == 0
    point = {s.name: 0.31 + 0.137 * n for n, s in enumerate(sorted(expression.free_symbols, key=str))}
    with np.errstate(all='ignore'):
        terms = [float(evaluate(a, point)) for a in expression.args]
    if np.all(np.isfinite(terms)) and abs(sum(terms)) > 1e-6 * sum(map(abs, terms)):
        return False
    return settled(expression) == 0


def as_written(expression, *without):
    """The expression with what divides or multiplies it given to each term, where it may cancel, and nothing multiplied out:
    ((t - a)/b)^4 as a polynomial is a small difference of large numbers. A symbol of ``without`` that remains is simplified away."""
    outside, inside = expression.as_independent(sp.Add) if expression.is_Mul else (sp.S.One, expression)
    if inside.is_Add:
        expression = sp.Add(*(outside * term for term in inside.args))
    if _vanishes(expression):
        return sp.S.Zero
    return settled(expression) if any(s in expression.free_symbols for s in without) else expression


def _apart(part):
    above, below = sp.fraction(sp.together(part.args[0]))
    return part if below.is_number else sp.Abs(above) / sp.Abs(below)


def _steps_of(expression):
    """The absolute values that divide something."""
    below = [p.base for p in expression.atoms(sp.Pow) if p.exp.is_Integer and p.exp.is_negative]
    return sorted({f for b in below for f in sp.Mul.make_args(sp.factor_terms(b)) if isinstance(f, sp.Abs)}, key=str)


def steps(expression):
    """a/abs(a), an ideal step, written with sign(a), so that nothing is divided by zero where it jumps."""
    if not any(p.base.has(sp.Abs) for p in expression.atoms(sp.Pow) if p.exp.is_negative):
        return expression
    expression = settled(expression.replace(lambda e: isinstance(e, sp.Abs), _apart))
    for _ in range(MAX_STEPS):
        found = _steps_of(expression)
        if not found:
            break
        inside = found[-1].args[0]
        # abs(a) = s a with s = 1 or -1, and any f(s) is (f(1) + f(-1))/2 + s (f(1) - f(-1))/2.
        one, other = (settled(expression.xreplace({found[-1]: s * inside})) for s in (1, -1))
        expression = settled((one + other) / 2) + sp.sign(inside) * settled((one - other) / 2)
    return expression


def _gathered(product):
    outside = [a for a in product.args if a.func is sp.exp]
    sums = [a for a in product.args if a.as_base_exp()[0].is_Add and a.as_base_exp()[1].is_Integer and a.has(sp.exp)]
    if not outside or not sums:
        return product
    base, power = min(sums, key=lambda a: a.as_base_exp()[1]).as_base_exp()      # a denominator first
    part = sp.exp(sum(a.args[0] for a in outside) / power)
    inside = sp.Add(*(sp.powsimp(a * part, combine='exp') for a in base.args))
    return sp.Mul(*(a for a in product.args if a not in outside and a != base ** power), inside ** power)


def gathered(expression):
    """The same expression with exponents added: exp(a)/(exp(a) + exp(b)) is 1/(1 + exp(b - a)), which stays bounded where exp(a) does not."""
    return sp.powsimp(expression, deep=True, combine='exp').replace(lambda e: e.is_Mul, _gathered)


def evaluate(expression, environment):
    """Value of a coefficient; ``environment`` maps names to numbers or arrays that broadcast together."""
    value, power = _scaled(expression, environment)
    return value if power is None else _times_exp(value, power)


def _times_exp(value, power):
    """value exp(power), also where the exponential alone has no number and the product has one."""
    if np.all(np.abs(power) <= 700):
        return value * np.exp(power)
    half = np.where(np.abs(power) > 700, power / 2, 0.0)
    return np.where(np.asarray(value) == 0, 0.0, value * np.exp(power - half) * np.exp(half))


def _apart_from_size(found, power, sign, logarithm):
    """(v, p) of a number just found. One too small or too large to keep its digits is written as sign exp(logarithm())."""
    size = np.abs(found)
    far = ~((size > SMALL) & (size < 1 / SMALL))
    if not np.any(far):
        return found, power
    logarithm = logarithm()
    far = far & np.isfinite(logarithm)
    return np.where(far, sign, found), np.where(far, logarithm, 0.0) + (0.0 if power is None else power)


SMALL = 1e-150      # the product of two numbers inside 1e-150 .. 1e150 always keeps its digits


def _scaled(expression, environment):
    """(v, p) with the value v exp(p). The parts of a product, a quotient or a sum may be far outside the numbers that can be written."""
    if expression.is_Symbol:
        return environment[expression.name], None
    if not expression.args:
        if expression.is_Rational and expression != 0:
            size = math.log(abs(expression.p)) - math.log(expression.q)
            if abs(size) > 345:         # 3600^(-100) is not zero
                return float(sp.sign(expression)), size
        return float(expression), None
    if expression.is_Add:
        parts = [_scaled(a, environment) for a in expression.args]
        if all(power is None for _, power in parts):
            return sum(value for value, _ in parts), None
        parts = [(value, 0.0 if power is None else power) for value, power in parts]
        largest = -np.inf
        for value, power in parts:
            largest = np.maximum(largest, np.where(np.asarray(value) == 0, -np.inf, power))
        largest = np.where(np.isfinite(largest), largest, 0.0)
        return sum(_times_exp(value, np.minimum(power - largest, 0.0)) for value, power in parts), largest
    with np.errstate(over='ignore', under='ignore', divide='ignore', invalid='ignore'):
        if expression.is_Mul:
            result, total = 1.0, None
            for item in expression.args:
                value, power = _scaled(item, environment)
                value = np.asarray(value, dtype=float)
                total = power if total is None else total if power is None else total + power
                result, total = _apart_from_size(result * value, total, np.sign(result) * np.sign(value), lambda: np.log(np.abs(result)) + np.log(np.abs(value)))
            return result, total
        if expression.is_Pow:
            exponent = expression.exp
            exponent = int(exponent) if exponent.is_Integer else evaluate(exponent, environment)
            value, power = _scaled(expression.base, environment)
            value = np.asarray(value, dtype=float)
            found = value ** exponent
            power = None if power is None else power * exponent
            if expression.exp.is_Integer and abs(exponent) == 1:
                return found, power
            if expression.exp.is_Integer:
                return _apart_from_size(found, power, np.sign(value) ** exponent, lambda: exponent * np.log(np.abs(value)))
            return _apart_from_size(found, power, 1.0, lambda: exponent * np.log(value))         # of a negative number it has no value
    if expression.func is sp.exp:
        return 1.0, np.clip(evaluate(expression.args[0], environment), -1e300, 1e300)
    if expression.func is sp.log:
        value, power = _scaled(expression.args[0], environment)
        return np.log(value) + (0.0 if power is None else power), None
    if expression.func in _NUMERIC:
        return _NUMERIC[expression.func](evaluate(expression.args[0], environment)), None
    raise SpatialError('unsupported_function', str(expression.func), 'The term ' + str(expression) + ' is not evaluated in space.')
