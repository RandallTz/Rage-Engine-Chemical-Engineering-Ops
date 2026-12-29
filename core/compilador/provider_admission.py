"""Laws taken from a provider, and friction factors that depend on the flow, before a hydraulic path is solved (F6).

Two obligations, both proved on the recorded relations that the run uses:

1. A relation whose source names a provider is that provider's law. The recorded expression, with its bound constants,
   is compared with the provider inside its range, and the range is recorded as an interval that is not wider.
2. A friction factor may depend on the flow only through the Reynolds number of its own path, 4|F|/(pi D mu), and that
   number needs a recorded finite interval. A factor given as one datum depends on nothing and needs none.

The interval itself is an ordinary recorded domain: the run is refused outside it at the start, and it stops there,
with the equation and the time, when the flow or the temperature leaves it later.
"""
import math

import sympy as sp

from core.balances import friction_relations as friction
from core.mathematics.constants import si_magnitude
from core.termodinamica import liquid_properties as liquid
from core.unidades import interpretar
from .derived_graph import LoweringError

SAMPLES = (0., .23, .5, .77, 1.)
Applied = sp.core.function.AppliedUndef


def check(system):
    system.provider_laws = False    # True: the admission read data, so another instance needs its own
    for key, node in system.graph.nodes.items():
        source = getattr(node, 'source', None) or {}
        if source.get('kind') == liquid.PROVIDER:
            system.provider_laws = True
            _liquid(system, key, node, source)
        elif source.get('kind') == friction.PROVIDER:
            system.provider_laws = True
            _friction_law(system, key, node, source)
    for path in getattr(system, 'momentum_paths', ()):
        _path_factor(system, path)


def refuse(code, message, key):
    raise LoweringError(code, message, key)


def _intervals(system, quantity):
    """[(key, premise)] of the finite recorded intervals of one quantity."""
    return [(k, p) for k, p in system.graph.domains.items() if p.quantity == quantity and p.domain == 'interval']


def _inside(system, quantity, lower, upper):
    """The recorded interval of the quantity, when one lies within [lower, upper]."""
    return next((p.allowed for _, p in _intervals(system, quantity) if p.allowed.is_subset(sp.Interval(lower, upper))), None)


def _number(system, expression):
    value = si_magnitude(system._expand(expression)).doit().subs(getattr(system, 'parameter_values', {}))
    return float(value) if value.is_number and value.is_real and value.is_finite else None


def _same_law(system, key, node, argument, allowed, law, name):
    """The recorded right side, as a function of its argument, has the values of the provider."""
    for part in SAMPLES:
        point = allowed.start + (allowed.end - allowed.start) * sp.Rational(str(part))
        found, expected = _number(system, node.equation.rhs.xreplace({argument: point})), law(float(point))
        if found is None or not math.isclose(found, expected, rel_tol=1e-9):
            refuse('provider_law_mismatch', f'The relation of {node.equation.lhs} is not the law of its source, {name}: at {argument} = {float(point):g} it gives '
                   + ('no number' if found is None else f'{found:.10g}') + f' and the source gives {expected:.10g}. Record the law of the source, with its constants, or name another source.', key)


def _arguments(system, node, dimension):
    return [q for q in sorted(node.equation.rhs.atoms(Applied, sp.Symbol), key=str) if system._dim(q) == dimension and _intervals(system, q)]


# --- liquid properties ----------------------------------------------------------------------------------------------

def _liquid(system, key, node, source):
    try:
        property, package, component = source.get('table', '').split(':')
    except ValueError:
        refuse('provider_law_unknown', 'The source of this property names no provider law.', key)
    declared = {c.get('identidadQuimica', {}).get('cas') for c in system.model['componentes']}
    packages = {p['modelo']['id'] for p in system.model['termodinamica']['paquetes']}
    if component not in declared or package not in packages:
        refuse('provider_law_unknown', f'The model declares no component {component} with the package {package}, so it cannot use their {property}.', key)
    try:
        law = liquid.liquid_law(property, package, component)
    except liquid.PropertyError as error:
        refuse('provider_law_unknown', str(error), key)
    if not law.exponents:                                       # constant liquid volume: no temperature to follow
        found, expected = _number(system, node.equation.rhs), law.value(law.lower)
        if found is None or not math.isclose(found, expected, rel_tol=1e-9):
            refuse('provider_law_mismatch', f'The {property} of {node.equation.lhs} is not that of its source: the package gives {expected:.10g} kg/m3.', key)
        return
    temperature = next(iter(_arguments(system, node, {'Theta': 1})), None)
    lower, upper = (sp.Rational(repr(v)) for v in (law.lower, law.upper))
    allowed = None if temperature is None else _inside(system, temperature, lower, upper)
    if allowed is None:
        refuse('provider_range_missing', f'Record the temperature range of the {property} law of {component} as an interval of its temperature, from {law.lower:g} K to {law.upper:g} K or narrower.', key)
    _same_law(system, key, node, temperature, allowed, law.value, law.citation)


# --- friction -------------------------------------------------------------------------------------------------------

def _friction_law(system, key, node, source):
    law = friction.LAWS.get(source.get('table'))
    if law is None:
        refuse('provider_law_unknown', 'The source of this friction factor names no law of the catalogue: ' + ', '.join(friction.LAWS) + '.', key)
    arguments = [q for q in sorted(node.equation.rhs.atoms(Applied, sp.Symbol), key=str) if _intervals(system, q)]
    allowed = _inside(system, arguments[0], sp.Rational(law.lower), sp.Rational(law.upper)) if len(arguments) == 1 else None
    if allowed is None:
        refuse('friction_range_missing', f'Record the range of the {law.key} friction law as an interval of its Reynolds number, from {law.lower} to {law.upper} or narrower.', key)
    _same_law(system, key, node, arguments[0], allowed, law.value, law.citation)


def _path_factor(system, path):
    quantity = lambda name: next((q for q in system.quantities.values() if isinstance(q, sp.Symbol) and str(q) == name + '__' + path), None)
    factor, diameter = quantity('f'), quantity('D')
    if factor is None or factor not in system.replacements:
        return                                                  # the journal has no wall friction, or the row does not use it
    closure = 'momentum.' + path + '.path.darcy-weisbach'
    row = next((r['equationId'] for r in system.selection.get('reconstructions', []) if system._quantity(r['quantityId']) == factor), closure)
    flow = _path_flow(system, closure)
    moving = lambda e: bool(_reach(system, e) & _reach(system, flow, ends=True))
    if not moving(factor):
        return
    pending, seen = [factor], set()
    while pending:                                              # every way from the factor to the flow passes a Reynolds number
        q = pending.pop()
        if q in seen or not moving(q):
            continue
        seen.add(q)
        if _intervals(system, q):
            _reynolds(system, path, q, flow, diameter, row)
            continue
        value = system.replacements.get(q)
        if value is None:
            refuse('friction_range_missing', f'The friction factor of {path} follows the flow through {q}. Write it with the Reynolds number of the path and record the interval of '
                   'Reynolds numbers where the friction law holds.', row)
        pending.extend(sp.sympify(value).atoms(Applied, sp.Symbol))


def _path_flow(system, closure):
    """The signed mass flow of the path, as its friction closure holds it: loss = c F |F|."""
    node = system.graph.nodes[closure]
    magnitudes = sorted(node.equation.rhs.atoms(sp.Abs), key=sp.srepr)
    return magnitudes[0].args[0]


def _reach(system, expression, ends=False):
    """Every quantity that the expression depends on; `ends`: only those that no relation defines."""
    found, pending = set(), list(sp.sympify(expression).atoms(Applied, sp.Symbol))
    while pending:
        q = pending.pop()
        if q in found or q == system.time:
            continue
        found.add(q)
        if q in system.replacements:
            pending.extend(sp.sympify(system.replacements[q]).atoms(Applied, sp.Symbol))
    known = set(getattr(system, 'parameter_values', {}))
    return {q for q in found if q not in known and not (ends and q in system.replacements)}


def _reynolds(system, path, number, flow, diameter, row):
    """number = 4 |F| / (pi D mu) for this path, with mu one recorded viscosity."""
    viscosity = interpretar('Pa*s')['dimension']
    kept = {q for q in system.replacements if isinstance(q, (sp.Symbol, Applied)) and (q == diameter or q in system.quantities.values() and system._dim(q) == viscosity)}
    definitions = {q: value for q, value in system.replacements.items() if q not in kept}
    resolve = lambda e: si_magnitude(system._expand(e, definitions)).doit()
    value, signed = resolve(number), resolve(flow)
    implied = sp.cancel(4 * sp.Abs(signed) / (diameter * value)) if value != 0 else sp.nan
    if implied.has(sp.Abs) or implied.has(signed):
        implied = sp.cancel(4 * signed / (diameter * value))    # a recorded direction has already removed the magnitude
    factor, atom = implied.as_coeff_Mul()
    if not (atom in kept and system._dim(atom) == viscosity and factor.is_number and math.isclose(abs(float(factor)), math.pi, rel_tol=1e-12)):
        refuse('friction_reynolds_mismatch', f'The range of the friction law of {path} is recorded for {number}, which is not the Reynolds number of this path, 4*|F|/(pi*D*viscosity) '
               'with its own flow and diameter and one recorded viscosity.', row)
