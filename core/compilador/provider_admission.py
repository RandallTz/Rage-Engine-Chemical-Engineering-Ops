"""Laws taken from a provider, and friction factors that depend on the flow, before a hydraulic path is solved (F6).

Two obligations, both proved on the recorded relations that the run uses:

1. A relation whose source names a provider is that provider's law. The recorded expression, with its bound constants,
   is compared with the provider inside its range, and the range is recorded as an interval that is not wider.
2. The coefficient of F |F| in the loss of a path, with the friction factor and the local coefficient, may depend on the flow
   only through the Reynolds number of its own path, 4|F|/(pi D mu), and that number needs a recorded finite interval.
   Algebraic unknowns are followed through their rows. A coefficient given as data depends on nothing and needs none.
3. The law of a pure liquid belongs to a volume that holds only that component, and no known pressure of that volume is
   below the vapour pressure of the package at the temperature of the law.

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
# Mass, mole and volume flow, velocity, mass flux and momentum.
FLOWS = ({'M': 1, 'T': -1}, {'N': 1, 'T': -1}, {'L': 3, 'T': -1}, {'L': 1, 'T': -1}, {'M': 1, 'L': -2, 'T': -1}, {'M': 1, 'L': 1, 'T': -1})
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
    users = _users(system, node.equation.lhs)
    names = {c['id']: c.get('identidadQuimica', {}).get('cas') for c in system.model['componentes']}
    for volume in users:
        others = [str(i) for i in volume['componenteIds'] if names.get(i) != component]
        if others:
            refuse('provider_component_mismatch', f'The {property} of {node.equation.lhs} is that of pure {component}, and {volume["id"]} also holds component ' + ', '.join(others)
                   + '. There is no mixing rule: record the property of the mixture with its own source.', key)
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
    _is_liquid(system, key, law, _number(system, temperature), users)


def _users(system, quantity):
    """The volumes with a momentum balance whose density or loss coefficients depend on the quantity."""
    rows = {system._quantity(r['quantityId']): system._equation(r['equationId']).equation for r in system.selection.get('algebraic', [])}
    found = []
    for volume in system.model['volumenes']:
        if not volume['balances']['momento']:
            continue
        names = {name + '__' + volume['id'] for name in ('f', 'K', 'rho', 'mu')}
        seen, pending = set(), [q for q in system.quantities.values() if isinstance(q, sp.Symbol) and str(q) in names]
        while pending:
            q = pending.pop()
            if q in seen:
                continue
            seen.add(q)
            value = system.replacements.get(q, rows.get(q))
            if value is not None:
                pending.extend(sp.sympify(value).atoms(Applied, sp.Symbol) - {system.time})
        if quantity in seen:
            found.append(volume)
    return found


def _is_liquid(system, key, law, temperature, users):
    """No pressure that the data fix lies below the vapour pressure of the package. Solved pressures are not compared."""
    saturation = None if temperature is None else liquid.vapour_pressure(law.package, law.component, temperature)
    if saturation is None:
        return
    for volume in users:
        for name in ('p1__', 'p2__', 'p_r__'):
            for q in system.quantities.values():
                if str(getattr(q, 'func', q)) != name + volume['id'] or q not in system.replacements:
                    continue
                pressure = _number(system, q)
                if pressure is not None and pressure < saturation:
                    refuse('provider_not_liquid', f'At {temperature:g} K the vapour pressure of {law.component} is {saturation:.6g} Pa in the package {law.package}, above the pressure of '
                           f'{pressure:.6g} Pa in {volume["id"]}: the liquid would boil, and its {law.property} law does not apply.', key)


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
    """The whole coefficient of F |F| in the closure, (f L/D + K)/(2 rho A^2), not the factor f alone."""
    closure = 'momentum.' + path + '.path.darcy-weisbach'
    node = system.graph.nodes.get(closure)
    if node is None or not node.equation.rhs.has(sp.Abs):
        return                                                  # the journal has no turbulent loss closure
    flow = _path_flow(system, closure)
    coefficient = [q for q in sorted(node.equation.rhs.atoms(Applied, sp.Symbol), key=str) if not flow.has(q) and q != system.time]
    factors = {q for q in coefficient if not system._dim(q)}     # f and K: any row that holds one is its law
    diameter = next((q for q in coefficient if str(q) == 'D__' + path), None)
    flows = set()
    for other in {path, *system.momentum_paths}:
        row = 'momentum.' + other + '.path.darcy-weisbach'
        if row in system.graph.nodes and system.graph.nodes[row].equation.rhs.has(sp.Abs):
            flows |= _reach(system, _path_flow(system, row), ends=True) | _path_flow(system, row).atoms(Applied)
    # The relation of a flow may also hold what it carries, such as the phase masses of a drum, which are not flows.
    flows = {q for q in flows if system._dim(q) in FLOWS}
    laws = _Laws(system, path, factors, flows)
    checked, seen, mismatched = set(), set(), None
    pending = [(q, q) for q in coefficient]
    while pending:                                              # every way from the coefficient to a flow passes a Reynolds number
        q, origin = pending.pop()
        if q in seen:
            continue
        seen.add(q)
        if q in flows:
            if mismatched:
                raise mismatched
            _missing(path, origin, q, laws.row(origin) or closure)
        if not laws.follows(q):
            continue
        if q not in factors and _intervals(system, q) and not system._dim(q):
            try:
                _reynolds(system, path, q, flow, diameter, laws.row(q) or closure)
                checked.add(q)
                continue
            except LoweringError as error:
                mismatched = mismatched or error
        pending.extend((p, origin) for p in sorted(laws.inputs(q), key=str))


def _missing(path, factor, flow, row):
    refuse('friction_range_missing', f'The loss of {path} follows the flow {flow} through its coefficient {factor}. Write the friction law with the Reynolds number of the path and record '
           'the interval of Reynolds numbers where the law holds.', row)


class _Laws:
    """What each quantity depends on: its relation, and the rows and recorded laws that determine or rewrite it.

    A coefficient can be an algebraic unknown, or its law can be substituted in the momentum row, so the relations that
    the run evaluates do not show every dependence. The rows deduced from the closure of the path hold the
    coefficient without being its law. For any other quantity a balance is not a law either: a temperature that follows
    the flow through an energy balance does not make a friction law.
    """
    def __init__(self, system, path, factors, flows):
        self.system, self.factors, self.flows = system, factors, flows
        nodes, prefix = system.graph.nodes, 'momentum.' + path + '.path.'
        roots = [k for k in (prefix + 'darcy-weisbach', prefix + 'pressure-form') if k in nodes]
        selected = [row['equationId'] for name in ('states', 'algebraic', 'reconstructions') for row in system.selection.get(name, [])]
        used, pending = set(), list(selected)
        while pending:
            key = pending.pop()
            if key not in used:
                used.add(key)
                pending.extend(nodes[key].inputs)
        descends = {}
        def descended(key):
            if key not in descends:
                descends[key] = key in roots                    # also stops a cycle, which a graph does not have
                descends[key] = descends[key] or any(descended(p) for p in nodes[key].inputs)
            return descends[key]
        rows = {row['equationId'] for name in ('states', 'algebraic') for row in system.selection.get(name, [])}
        self.held = {}                                          # quantity: [(row, other quantities, balance, descended)]
        for key in sorted(used):
            equation = getattr(nodes[key], 'equation', None)
            if not isinstance(equation, sp.Equality) or not (key in rows or key.startswith('operation.')):
                continue
            atoms = {q for q in equation.atoms(Applied, sp.Symbol) if q != system.time}
            for q in atoms:
                self.held.setdefault(q, []).append((key, atoms - {q}, nodes[key].kind == 'balance', descended(key), key in rows))
        self.unknowns = set(getattr(system, 'algebraic_quantities', None) or ()) | set(getattr(system, 'unknowns', None) or ())
        self.paired = {system._quantity(r['quantityId']): r['equationId'] for r in system.selection.get('algebraic', []) if 'quantityId' in r}
        self.known = set(getattr(system, 'parameter_values', {}))
        self.memo = {}

    def inputs(self, q):
        """The quantities that determine q."""
        if q not in self.memo:
            value = self.system.replacements.get(q)
            found = set() if value is None else {p for p in sp.sympify(value).atoms(Applied, sp.Symbol) if p not in self.known and p != self.system.time}
            if q in self.factors:
                laws = [row for row in self.held.get(q, ()) if not row[3]]
                for row in laws:
                    found |= row[1]
                # Two rows hold the coefficient and neither is a law of its own: its law is hidden in the momentum row.
                if not laws and value is None and sum(row[4] for row in self.held.get(q, ())) > 1:
                    found |= self.flows
            elif value is None and q not in self.flows:
                # A row that only uses q, such as the flow of a component F x/M, is not the law of q.
                rows = [row for row in self.held.get(q, ()) if not row[2] and not row[3]]
                laws = [row for row in rows if self.system.graph.nodes[row[0]].equation.lhs == q or row[0] == self.paired.get(q)]
                for row in laws or ([row for row in rows if row[4]] if q in self.unknowns else []):
                    found |= row[1]
            self.memo[q] = found - {q}
        return self.memo[q]

    def follows(self, q):
        seen, pending = set(), [q]
        while pending:
            p = pending.pop()
            if p in self.flows:
                return True
            if p not in seen:
                seen.add(p)
                pending.extend(self.inputs(p))
        return False

    def row(self, q):
        chosen = next((r['equationId'] for name in ('reconstructions', 'algebraic') for r in self.system.selection.get(name, []) if self.system._quantity(r['quantityId']) == q), None)
        return chosen or next((row[0] for row in self.held.get(q, ()) if not row[3]), None)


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
