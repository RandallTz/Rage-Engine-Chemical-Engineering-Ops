"""Published v2 trees as linear forms in the unknown, and their numerical evaluation.

Coefficients are sympy expressions built node by node (text is never parsed),
and ``evaluate`` walks them with NumPy (nothing is compiled).
"""
import numpy as np
import sympy as sp

from .errors import SpatialError

FUNCTIONS = {'exp': (sp.exp, np.exp), 'log': (sp.log, np.log), 'sin': (sp.sin, np.sin), 'cos': (sp.cos, np.cos),
             'tan': (sp.tan, np.tan), 'tanh': (sp.tanh, np.tanh), 'sinh': (sp.sinh, np.sinh), 'cosh': (sp.cosh, np.cosh),
             'atan': (sp.atan, np.arctan), 'abs': (sp.Abs, np.abs)}
_NUMERIC = {symbolic: numeric for symbolic, numeric in FUNCTIONS.values()}
# Keys of a linear form. The rest are pairs: ('slope', axis) is the coefficient of dT/dx and
# ('flux', axis) the K of d/dx(K dT/dx).
FREE, VALUE, GRADIENT = 'free', 'value', 'gradient'


def symbol(name):
    return sp.Symbol(name, real=True)


class Reader:
    """Reads trees of one published problem. ``varies`` maps a symbol id to the coordinates it depends on."""

    def __init__(self, unknown, axes, varies, time=None, definitions=None):
        self.unknown, self.axes, self.varies, self.time = unknown, axes, varies, time
        self.definitions = definitions or {}
        self.place = ''

    def fail(self, code, message):
        raise SpatialError(code, self.place, self.place + ': ' + message)

    def depends(self, expression, axis):
        return any(str(s) == axis or axis in self.varies.get(str(s), ()) for s in expression.free_symbols)

    def read(self, tree, place):
        self.place = place
        return {key: value for key, value in self._form(tree).items() if value != 0}

    def scalar(self, tree, place):
        form = self.read(tree, place)
        if set(form) - {FREE}:
            self.fail('unsupported_form', 'the temperature occurs where only data are expected.')
        return form.get(FREE, sp.S.Zero)

    def _constant(self, form, message):
        if any(value != 0 for key, value in form.items() if key != FREE):
            self.fail('nonlinear', message)
        return form.get(FREE, sp.S.Zero)

    def _scaled(self, form, factor):
        for key in form:
            if key[0] == 'flux' and form[key] != 0 and self.depends(factor, key[1]):
                self.fail('not_conservative', 'a factor that varies along ' + key[1] + ' multiplies the divergence of the flux. '
                          'Keep the balance in its conservative form (the local first law before it is divided or multiplied).')
        return {key: value * factor for key, value in form.items()}

    def _form(self, tree):
        kind = tree['tipo']
        if kind == 'numero':
            return {FREE: sp.Integer(tree['valor']) if isinstance(tree['valor'], int) else sp.Rational(repr(tree['valor']))}
        if kind == 'simbolo':
            name = tree['id']
            if name == self.unknown:
                return {VALUE: sp.S.One}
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
                        self.fail('nonlinear', 'the temperature multiplies itself or its gradient; only linear conduction is executed.')
                    result = form
                else:
                    factor *= form.get(FREE, sp.S.Zero)
            return {FREE: factor} if result is None else self._scaled(result, factor)
        if kind == 'cociente':
            below = self._constant(self._form(tree['denominador']), 'the temperature occurs in a denominator; only linear conduction is executed.')
            if below == 0:
                self.fail('division_by_zero', 'the published equation divides by zero.')
            return self._scaled(self._form(tree['numerador']), 1 / below)
        if kind == 'potencia':
            message = 'the temperature occurs in a power (for example radiation); only linear conduction is executed.'
            return {FREE: self._constant(self._form(tree['base']), message) ** self._constant(self._form(tree['exponente']), message)}
        if kind == 'funcion':
            if tree['nombre'] not in FUNCTIONS:
                self.fail('unsupported_function', 'the function ' + str(tree['nombre']) + ' is not evaluated in space.')
            arguments = [self._constant(self._form(a), 'the temperature occurs inside ' + tree['nombre'] + '; only linear conduction is executed.')
                         for a in tree['argumentos']]
            return {FREE: FUNCTIONS[tree['nombre']][0](*arguments)}
        if kind == 'llamada':
            inside = [self._form(a) for a in tree['argumentos']]
            if any(key != FREE and value != 0 for form in inside for key, value in form.items()):
                self.fail('temperature_dependent', tree['funcionId'] + ' depends on the temperature; the conductivity and the source must be independent of it.')
            self.fail('unsupported_function', tree['funcionId'] + ' is an unknown function of data; declare it as a field of the coordinates or as a constant.')
        if kind == 'gradiente':
            form = self._form(tree['expresion'])
            if {key for key, value in form.items() if value != 0} != {VALUE} or any(self.depends(form[VALUE], a) for a in self.axes):
                self.fail('unsupported_form', 'a gradient of something other than the temperature occurs.')
            return {GRADIENT: form[VALUE]}
        if kind == 'divergencia':
            form = {key: value for key, value in self._form(tree['expresion']).items() if value != 0}
            if set(form) != {GRADIENT} or set(tree['coordenadas']) != set(self.axes):
                self.fail('unsupported_form', 'a divergence of something other than the conductive flux occurs.')
            return {('flux', axis): form[GRADIENT] for axis in self.axes}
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
                elif key == VALUE and not self.depends(value, axis):
                    target, derived = ('slope', axis), value
                elif key == ('slope', axis):
                    target, derived = ('flux', axis), value
                elif key[0] == 'slope':
                    self.fail('cross_derivative', 'a mixed derivative (' + key[1] + ', ' + axis + ') occurs; only isotropic conduction along the axes is executed.')
                else:
                    self.fail('unsupported_form', 'a derivative of higher order than conduction occurs.')
                result[target] = result.get(target, sp.S.Zero) + derived
            form = result
        return form


def evaluate(expression, environment):
    """Value of a coefficient; ``environment`` maps names to numbers or arrays that broadcast together."""
    if expression.is_Symbol:
        return environment[str(expression)]
    if expression.is_number:
        return float(expression)
    if expression.is_Add:
        return sum(evaluate(a, environment) for a in expression.args)
    if expression.is_Mul:
        result = 1.0
        for item in expression.args:
            result = result * evaluate(item, environment)
        return result
    if expression.is_Pow:
        exponent = expression.exp
        base = np.asarray(evaluate(expression.base, environment), dtype=float)
        return base ** (int(exponent) if exponent.is_Integer else evaluate(exponent, environment))
    if expression.func in _NUMERIC:
        return _NUMERIC[expression.func](evaluate(expression.args[0], environment))
    raise SpatialError('unsupported_function', str(expression.func), 'The term ' + str(expression) + ' is not evaluated in space.')
