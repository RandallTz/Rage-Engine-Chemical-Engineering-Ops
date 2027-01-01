"""Published v2 trees as linear forms in the unknown fields, and their numerical evaluation.

Coefficients are sympy expressions built node by node (text is never parsed),
and ``evaluate`` walks them with NumPy (nothing is compiled).
"""
import math
from functools import lru_cache

import numpy as np
import sympy as sp

from .errors import SpatialError

FUNCTIONS = {'exp': (sp.exp, np.exp), 'log': (sp.log, np.log), 'sin': (sp.sin, np.sin), 'cos': (sp.cos, np.cos),
             'tan': (sp.tan, np.tan), 'tanh': (sp.tanh, np.tanh), 'sinh': (sp.sinh, np.sinh), 'cosh': (sp.cosh, np.cosh),
             'atan': (sp.atan, np.arctan), 'abs': (sp.Abs, np.abs)}


class Log1p(sp.Function):
    """log(1 + s), exact also for a small s."""
    nargs = 1

    def fdiff(self, argindex=1):
        return 1 / (1 + self.args[0])

    def _eval_is_extended_real(self):
        return self.args[0].is_extended_real


class Expm1(sp.Function):
    """exp(s) - 1, exact also for a small s."""
    nargs = 1

    def fdiff(self, argindex=1):
        return sp.exp(self.args[0])

    def _eval_is_extended_real(self):
        return self.args[0].is_extended_real


_NUMERIC = {**{symbolic: numeric for symbolic, numeric in FUNCTIONS.values()}, sp.sign: np.sign, Log1p: np.log1p, Expm1: np.expm1}
# Keys of a linear form: FREE, (VALUE, u), (GRADIENT, u), (SLOPE, u, axis) for the coefficient of du/dx and
# (FLUX, u, axis) for the K of d/dx(K du/dx). (RATE, u) is the coefficient of du/dt.
MAX_STEPS = 20
MAX_SIDES = 60          # operations of a divisor that is written apart on each side of a step
MAX_UNITED, MAX_FACTORED = 3000, 200       # operations of an expression whose steps are looked for over one denominator, and that is then written as a product
MAX_TERMS = 300         # of a sum of products that is put in order by its factors of place
ROUNDING = 1e-14        # of the terms of a sum: a root of something less negative than this is the root of zero
FREE = ('free',)
VALUE, GRADIENT, SLOPE, FLUX, RATE = 'value', 'gradient', 'slope', 'flux', 'rate'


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
            return self._rate(form, tree['orden'])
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

    def _rate(self, form, order):
        if order != 1:
            self.fail('unsupported_form', 'a second derivative in time occurs; only balances of the first order in time are executed.')
        result = {}
        for key, value in form.items():
            if value == 0:
                continue
            if self.depends(value, self.time) and (key != FREE or any(self.time in self.varies.get(str(s), ()) for s in value.free_symbols)):
                self.fail('time_dependent_coefficient', 'the amount that is stored has a factor that changes with time, so its rate is not a constant times the rate of the field. '
                          'Record in Model that this factor does not depend on time.')
            if key == FREE:
                result[FREE] = result.get(FREE, sp.S.Zero) + sp.diff(value, symbol(self.time))
            elif key[0] == VALUE:
                result[(RATE, key[1])] = value
            else:
                self.fail('unsupported_form', 'the rate of a gradient or of a flux occurs.')
        return result


def settled(expression, operation=lambda e: sp.cancel(sp.together(e))):
    """``operation`` done around the functions of the expression and not inside: exp(a + b) stays one number that can be written."""
    names = {part: sp.Dummy(real=True) for part in expression.atoms(sp.Function)}
    return operation(expression.xreplace(names)).xreplace({name: part for part, name in names.items()})


def groups_of(expression, names):
    """[({names in it}, factor)]: a product as factors that share none of ``names``; the one without any of them comes first, if there is one.

    exp(a(x) + b(t)) is a product too. Nothing else is multiplied out: a square of a difference stays as it is written.
    """
    factors, names = [], {symbol(n) for n in names}
    for factor in sp.Mul.make_args(expression):
        inside = factor.args[0] if factor.func is sp.exp else sp.S.Zero
        outside, inside = inside.as_independent(sp.Add) if inside.is_Mul else (sp.S.One, inside)
        if inside.is_Add:
            shares = {}
            for term in inside.args:
                key = frozenset(term.free_symbols & names)
                shares[key] = shares.get(key, sp.S.Zero) + term
            still = shares.pop(frozenset(), sp.S.Zero)
            if still != 0 and shares:
                # exp((a - b)/c) is one number that can be written, and exp(-b/c) may not be: a constant stays with the terms it is subtracted from.
                for term in sp.Add.make_args(still):
                    near = max(sorted(shares, key=lambda k: sorted(map(str, k))), key=lambda k: len(shares[k].free_symbols & term.free_symbols))
                    shares[near] += term
            elif still != 0:
                shares = {frozenset(): still}
            factors += [sp.exp(outside * part, evaluate=False) for part in shares.values()]
        else:
            factors.append(factor)
    groups = []
    for factor in factors:
        inside = factor.free_symbols & names
        alike = [g for g in groups if g[0] & inside or not g[0] and not inside]
        joined = inside.union(*(g[0] for g in alike))
        groups = [g for g in groups if g not in alike] + [(joined, [*(f for g in alike for f in g[1]), factor])]
    return sorted((({s.name for s in inside}, parts[0] if len(parts) == 1 else sp.Mul(*parts, evaluate=False)) for inside, parts in groups), key=lambda g: (len(g[0]) > 0, sorted(g[0])))


def separated(expression, time, axes, joined=False):
    """[(factor without position, factor with position)] whose products add up to the expression, or None when no such sum was found.
    With ``joined`` what depends on neither is kept beside the position."""
    def split(term):
        groups = groups_of(term, {time, *axes})
        if any(time in names and len(names) > 1 for names, _ in groups):
            return None
        return tuple(sp.Mul(*(f for names, f in groups if (time not in names if joined else bool(names & set(axes))) == placed), evaluate=False) for placed in (False, True))
    for terms in ([expression], sp.Add.make_args(expression), sp.Add.make_args(sp.expand_mul(expression, deep=False))):
        parts = [split(term) for term in terms]
        if len(parts) <= MAX_STEPS and all(parts):
            return parts
    # A fraction that joins several sources has many products, but few different factors of place.
    terms, alike = sp.Add.make_args(settled(expression, sp.expand_mul)), {}
    if len(terms) > MAX_TERMS:
        return None
    for term in terms:
        part = split(term)
        if part is None:
            return None
        alike.setdefault(part[1], []).append(part[0])
    return [(sp.Add(*rows), place) for place, rows in alike.items()] if len(alike) <= MAX_STEPS else None


def far(number):
    """Whether a number of an expression is too small or too large to keep its digits: (a/b)^n leaves b^n apart when b is a number."""
    return bool(number.is_Rational and number != 0 and abs(logarithm(number)) > 345)


def logarithm(number):
    """log(abs(a/b)) for whole numbers of any size."""
    return math.log(abs(number.p)) - math.log(number.q)


def fixed(expression, environment, time):
    """(expression, environment) with every part that does not contain ``time`` already evaluated."""
    values = {}

    def walk(part):
        if time not in part.free_symbols:
            if far(part):
                return part
            value = evaluate(part, environment)
            size = np.abs(value)
            if (part.is_Mul or part.is_Pow) and not np.all((size > 1e-250) & (size < 1e250)):
                # Too small or too large to keep its digits: what multiplies it may be the opposite.
                return part.func(*(a if a.is_number else walk(a) for a in part.args), evaluate=False)
            name = 'part ' + str(len(values))
            values[name] = value
            return symbol(name)
        if part.is_Symbol:
            return part
        still = [a for a in part.args if time not in a.free_symbols]
        if (part.is_Add or part.is_Mul) and len(still) > 1:
            return part.func(walk(part.func(*still)), *(walk(a) for a in part.args if time in a.free_symbols), evaluate=False)
        # A whole exponent or a number stays as it is: other rules hold for it than for a value.
        return part.func(*(a if a.is_number and part.is_Pow else walk(a) for a in part.args), evaluate=False)
    return walk(expression), values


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


def _inside(part):
    """The factors of what is inside an absolute value: abs(a b) turns where a does and where b does."""
    return [f for f in sp.Mul.make_args(sp.factor_terms(part.args[0])) if not f.is_number]


def _below(expression):
    """What divides something in the expression, by itself or inside an absolute value."""
    found = {f for p in expression.atoms(sp.Pow) if p.exp.is_Integer and p.exp.is_negative for f in sp.Mul.make_args(sp.factor_terms(p.base))}
    return found | {f for part in found if isinstance(part, sp.Abs) for f in _inside(part)}


def _steps_of(expression):
    """What is inside an absolute value and also divides something."""
    below = _below(expression)
    return sorted({f for part in expression.atoms(sp.Abs) for f in _inside(part) if f in below or -f in below}, key=str)


def _signed(expression, inside, sign):
    """The expression where ``inside`` has the given sign."""
    def one(part):
        factors = _inside(part)
        if inside not in factors and -inside not in factors:
            return part
        return sign * inside * sp.Abs(sp.cancel(part.args[0] / inside))
    return expression.replace(lambda e: isinstance(e, sp.Abs), one)


def _simplified(expression, inside):
    """``settled`` for what ``inside`` divides: every other power of a sum stays as it is written."""
    def closed(part):
        return part.is_Function or part.is_Pow and part.exp.is_Integer and abs(part.exp) > 1 and part.base.is_Add and not settled(part.base / inside).is_number

    def within(part):
        if not {inside, -inside} & _below(part):
            return part
        return part.func(*(_simplified(a, inside) for a in part.args)) if closed(part) else part.func(*(within(a) for a in part.args)) if part.args else part
    expression = within(expression)
    names = {p: sp.Dummy(real=True) for p in expression.atoms(sp.Pow) if closed(p)}
    return settled(expression.xreplace(names)).xreplace({name: p for p, name in names.items()})


def _step(expression, inside):
    """The expression with sign(inside) in the place of the quotients of ``inside`` and its absolute value. The rest keeps its form."""
    if inside not in _steps_of(expression) and -inside not in _steps_of(expression):
        return expression
    if expression.is_Mul:
        def touched(factor):
            if any(inside in _inside(a) or -inside in _inside(a) for a in factor.atoms(sp.Abs)) or {inside, -inside} & _below(factor):
                return True
            return factor.is_Add and inside.free_symbols <= factor.free_symbols and inside not in _below(settled(factor / inside)) and -inside not in _below(settled(factor / inside))
        rest = [a for a in expression.args if not touched(a)]
        if rest:
            return sp.Mul(*rest, _step(sp.Mul(*(a for a in expression.args if a not in rest)), inside))
    if expression.is_Add:
        terms = sp.Add(*(_step(a, inside) for a in expression.args))
        if not {inside, -inside} & _below(terms):
            return terms
        # Only the terms that keep the divisor may need each other to lose it. The others would become one fraction with them.
        kept = [a for a in sp.Add.make_args(terms) if not {inside, -inside} & _below(a)]
        if kept:
            return sp.Add(*kept, _step(terms - sp.Add(*kept), inside))
    # abs(a) = s a with s = 1 or -1, and any f(s) is (f(1) + f(-1))/2 + s (f(1) - f(-1))/2.
    one, other = (_simplified(_signed(expression, inside, s), inside) for s in (1, -1))
    mean, half = _simplified((one + other) / 2, inside), _simplified((one - other) / 2, inside)
    if half == 0:
        return mean
    ratio = _simplified(mean / half, inside)
    # As a product it is exactly zero where the step is, and not a difference of two equal numbers.
    return half * (ratio + sp.sign(inside)) if ratio.is_number else mean + sp.sign(inside) * half


def _parts(expression):
    """A sum over one denominator, as the sum it was before, where every term loses a divisor. In (a + abs(a))/abs(a) one does not, and it stays a product."""
    if expression.is_Add:
        return sp.Add(*(_parts(a) for a in expression.args))

    def divisors(term):
        return sum(p.is_Pow and p.exp.is_Integer and p.exp.is_negative for p in sp.Mul.make_args(term))
    for total in [a for a in expression.args if a.is_Add] if expression.is_Mul else ():
        terms = [expression / total * a for a in total.args]
        if sp.factor_terms(total).is_Add and all(divisors(a) < divisors(expression) for a in terms):
            return sp.Add(*(_parts(a) for a in terms))
    return expression


def _parted(total):
    """The factors of a sum, unless it is so long that finding them takes more than it is worth. exp(1000 t/13957) is one number there, and not a power."""
    return sp.Mul.make_args(settled(total, sp.factor) if total.is_Add and sp.count_ops(total) <= MAX_FACTORED else total)


def _factors(parts):
    """What the absolute values have inside, each factor once and without its power."""
    return {f.as_base_exp()[0] for part in parts for f in _parted(part.args[0]) if not f.is_number}


def _unsettled(expression, factors):
    """How many of the factors of the absolute values still divide something, and how many absolute values turn at two places."""
    below = {f.as_base_exp()[0] for p in expression.atoms(sp.Pow) if p.exp.is_Integer and p.exp.is_negative for f in _parted(p.base)}
    return sum(f in below or -f in below for f in factors) + sum(len(_factors([p])) > 1 for p in expression.atoms(sp.Abs))


def _united(expression, divisors=()):
    """The same function with every abs(a) as s a, s = sign(a), over one denominator, where the steps of a product or of a sum
    multiplied out find the terms that they need to lose their divisors. What is not a step keeps its form.
    ``divisors``: what was inside the absolute values that are signs already."""
    # An absolute value inside another one, or inside a step, waits for its turn as one more number.
    steps_in = {p: sp.Dummy(real=True) for p in expression.atoms(sp.sign)}
    plain = expression.xreplace(steps_in)
    waiting = {q: sp.Dummy(nonnegative=True) for p in plain.atoms(sp.Abs) for q in p.args[0].atoms(sp.Abs)}
    names, rows = {}, dict(waiting)
    for part in plain.atoms(sp.Abs) - waiting.keys():
        rows[part] = value = settled(part.args[0].xreplace(waiting), sp.factor)
        for factor in sp.Mul.make_args(value):
            base, power = factor.as_base_exp() if factor.is_Pow and factor.exp.is_Integer else (factor, 1)
            rows[part] *= sp.sign(factor) if factor.is_number else (names.get(base) or names.setdefault(base, sp.Dummy('s', real=True))) ** power
    plain = plain.xreplace(rows)
    signs = set(names.values())

    def odd(e):
        return e.replace(lambda p: p.is_Pow and p.base in signs and p.exp.is_Integer, lambda p: p.base ** (p.exp % 2))
    plain = odd(sp.expand_power_base(plain))
    closed = {p: sp.Dummy(real=True) for p in plain.atoms(sp.Function, sp.Pow) if not signs & p.free_symbols and not {p.as_base_exp()[0], -p.as_base_exp()[0]} & names.keys() and (p.is_Function or not p.exp.is_Integer or abs(p.exp) > 1 and p.base.is_Add)}
    # Where a sign divides, as in 1/(w - s a), each side of it has its own divisor.
    turning = {sp.expand(f.xreplace(rows)) for f in divisors}
    below = [p.base for p in plain.atoms(sp.Pow) if p.exp.is_Integer and p.exp.is_negative and signs & p.base.free_symbols and sp.count_ops(p.base) <= MAX_SIDES] if turning else []
    below = [b for b in below if any(sp.expand(way * f) in turning for f in _parted(b) for way in (1, -1))]
    for name in [n for n in names.values() if any(n in b.free_symbols for b in below)]:
        plain = sp.Add(*((1 + way * name) / 2 * settled(plain.xreplace({name: sp.Integer(way)})) for way in (1, -1)))
    # The signs change apart from each other, so only the terms with the same ones can lose a divisor together.
    found = {}
    for term in sp.Add.make_args(odd(sp.expand(plain.xreplace(closed)))):
        rest, kind = term.as_independent(*signs, as_Add=False)
        found.setdefault(kind, []).append(rest)
    found = sp.Add(*(kind * settled(sp.Add(*terms)) for kind, terms in found.items()))
    if sp.count_ops(found) <= MAX_FACTORED:     # a product of a step in time and one of place is easier to average
        found = settled(found, sp.factor)
    found = found.xreplace({name: p for p, name in closed.items()})
    later = {name: part for part, name in (*waiting.items(), *steps_in.items())}
    found = found.xreplace({name: sp.sign(base) for base, name in names.items()})
    while later.keys() & found.free_symbols:
        found = found.xreplace(later)
    divisors = {f for f in _factors(expression.atoms(sp.Abs)) if f.has(sp.Abs)}
    return _united(found, divisors) if waiting and _unsettled(found, _factors(waiting) | divisors) else found


@lru_cache(maxsize=512)
def steps(expression):
    """a/abs(a) or abs(a)/a, an ideal step, written with sign(a), so that nothing is divided by zero where it jumps."""
    factors = _factors(expression.atoms(sp.Abs))
    if not factors:
        return expression
    if sp.count_ops(expression) > MAX_UNITED:
        return _one_by_one(expression)
    several = len(factors) > 1 and any(p.exp.is_Integer and p.exp.is_negative and p.base.is_Add and not {p.base, -p.base} & factors for p in expression.atoms(sp.Pow))
    best = None
    for way in (_united, _one_by_one) if several else (_one_by_one, _united):
        found = way(expression)
        if way is _united and sp.count_ops(found) > max(MAX_FACTORED, 4 * sp.count_ops(expression)):
            continue        # a step inside a quotient, multiplied out: what it was is easier to average
        left = _unsettled(found, factors)
        if best is None or left < best[0]:      # data may divide as they are written: a/abs(b) leaves 1/b
            best = left, found
        if not left:
            break
    return best[1]


def _one_by_one(expression):
    plain = expression.replace(lambda e: isinstance(e, sp.Abs), _apart)
    if not _steps_of(plain):
        return expression
    plain = _parts(plain)
    # Equal exponentials that are written in two ways take the form of the first, or their difference would not be seen to be zero.
    alike, forms = {}, {}
    for part in sorted(plain.atoms(sp.exp), key=sp.default_sort_key):
        forms[part] = alike.setdefault(sp.expand(part.args[0]), part)
    plain = plain.xreplace(forms)
    for _ in range(MAX_STEPS):
        found = _steps_of(plain)
        if not found:
            break
        plain = _step(plain, found[-1])
    return plain


def _gathered(product):
    outside = [a for a in product.args if a.func is sp.exp]
    sums = [a for a in product.args if a.as_base_exp()[0].is_Add and a.as_base_exp()[1].is_Integer and a.has(sp.exp)]
    if not outside or not sums:
        return product
    base, power = min(sums, key=lambda a: a.as_base_exp()[1]).as_base_exp()      # a denominator first
    part = sp.exp(sum(a.args[0] for a in outside) / power)
    inside = sp.Add(*(sp.powsimp(a * part, combine='exp').replace(lambda e: e.is_Mul, _gathered) for a in base.args))
    return sp.Mul(*(a for a in product.args if a not in outside and a != base ** power), inside ** power)


def gathered(expression):
    """The same expression with exponents added: exp(a)/(exp(a) + exp(b)) is 1/(1 + exp(b - a)), which stays bounded where exp(a) does not."""
    return sp.powsimp(expression, deep=True, combine='exp').replace(lambda e: e.is_Mul, _gathered)


def evaluate(expression, environment):
    """Value of a coefficient; ``environment`` maps names to numbers or arrays that broadcast together."""
    with np.errstate(over='ignore', under='ignore', divide='ignore', invalid='ignore'):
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


def _size(expression, environment):
    """The size of the terms that a sum adds: its rounding is a small part of them, and not of the sum."""
    if expression.is_Add:
        return sum(_size(a, environment) for a in expression.args)
    if expression.is_Mul:
        return math.prod(_size(a, environment) for a in expression.args)
    return np.abs(evaluate(expression, environment))


def _scaled(expression, environment):
    """(v, p) with the value v exp(p). The parts of a product, a quotient or a sum may be far outside the numbers that can be written."""
    if expression.is_Symbol:
        return environment[expression.name], None
    if not expression.args:
        if far(expression):         # 3600^(-100) is not zero
            return float(sp.sign(expression)), logarithm(expression)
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
    if expression.is_Mul:
        result, total = None, None
        for item in expression.args:
            value, power = _scaled(item, environment)
            value = np.asarray(value, dtype=float)
            total = power if total is None else total if power is None else total + power
            if result is None:          # as it is: only a product can lose digits
                result = value
                continue
            result, total = _apart_from_size(result * value, total, np.sign(result) * np.sign(value), lambda: np.log(np.abs(result)) + np.log(np.abs(value)))
        return result, total
    if expression.is_Pow:
        exponent = expression.exp
        exponent = int(exponent) if exponent.is_Integer else evaluate(exponent, environment)
        value, power = _scaled(expression.base, environment)
        value = np.asarray(value, dtype=float)
        if not expression.exp.is_Integer and np.any(value < 0):
            value = np.where((value < 0) & (-value <= ROUNDING * _size(expression.base, environment)), 0.0, value)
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
    if expression.func is Log1p:
        value, power = _scaled(expression.args[0], environment)
        whole = value if power is None else _times_exp(value, power)
        return np.log1p(whole) if power is None else np.where(np.isposinf(whole), np.log(np.abs(value)) + power, np.log1p(whole)), None
    if expression.func in _NUMERIC:
        return _NUMERIC[expression.func](evaluate(expression.args[0], environment)), None
    raise SpatialError('unsupported_function', str(expression.func), 'The term ' + str(expression) + ' is not evaluated in space.')
