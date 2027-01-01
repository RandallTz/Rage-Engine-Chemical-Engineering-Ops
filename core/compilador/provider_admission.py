"""Laws taken from a provider, and friction factors that depend on the flow, before a hydraulic path is solved (F6).

Two obligations, both proved on the recorded relations that the run uses:

1. A relation whose source names a provider is that provider's law. The recorded expression, with its bound constants,
   is compared with the provider inside its range, and the range is recorded as an interval that is not wider.
2. No term of the momentum balance of a path follows a flow in silence. The coefficient of F |F| in the loss, whatever relation
   gives it, may depend on the flow only through the Reynolds number of its own path, 4|F|/(pi D mu), with a recorded
   finite interval and a viscosity that does not follow the flow. Algebraic unknowns are followed through their rows, and
   declared rates through theirs. What is not a friction law, or depends on the flow only through a balance, is published.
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
    system.flow_laws = []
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
        Path(system, path).check()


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


class Path:
    """Every term of the momentum balance of one path that follows a flow (path.pressure-form).

    The loss is a friction law. Divided by F |F| with the recorded relations applied, it must hold no flow except through
    the Reynolds number of the path with a recorded interval; otherwise the run is refused. Any other term, such as a
    pump curve in the drive, is a law of another kind: it is admitted, and a notice names its relation. A coefficient that
    is constant, or that follows the flow only through a balance or one end pressure, is also named in a notice.
    """
    def __init__(self, system, path):
        self.system, self.path = system, path
        nodes, prefix = system.graph.nodes, 'momentum.' + path + '.path.'
        self.balance = prefix + 'pressure-form'
        self.closure = prefix + 'darcy-weisbach' if prefix + 'darcy-weisbach' in nodes else None
        self.flow = _path_flow(system, path)
        rhs = nodes[self.closure].equation.rhs if self.closure else sp.S.Zero
        self.coefficient = [q for q in sorted(rhs.atoms(Applied, sp.Symbol), key=str) if not self.flow.has(q) and q != system.time]
        self.factors = {q for q in self.coefficient if not system._dim(q)}     # f and K: any row that holds one is its law
        quantity = lambda name: next((q for q in system.quantities.values() if str(q) == name + '__' + path), None)
        self.diameter = quantity('D') or 2 * (quantity('R') or sp.nan)
        flows = set()
        for other in {path, *system.momentum_paths}:
            flow = _path_flow(system, other)
            flows |= _reach(system, flow, ends=True) | flow.atoms(Applied)
        # The relation of a flow may also hold what it carries, such as the phase masses of a drum, which are not flows.
        self.flows = {q for q in flows if system._dim(q) in FLOWS}
        self.laws = _Laws(system, path, self.factors, self.flows)
        self.ends = [self._pressures(name) for name in ('p1', 'p2')]
        self.numbers = {}

    def _pressures(self, name):
        """The pressures that fix one end of the path."""
        pressure = interpretar('Pa')['dimension']
        found = self.laws.reach({q for q in self.system.graph.nodes[self.balance].equation.atoms(Applied) if q.func.__name__ == name + '__' + self.path})
        return {q for q in found if self.system._dim(q) == pressure}

    def check(self):
        terms = self.system.graph.nodes[self.balance].equation.rhs.atoms(Applied, sp.Symbol) - {self.system.time}
        loss = next((q for q in terms if str(getattr(q, 'func', q)) == 'loss__' + self.path), None)
        self._loss(loss)
        for q in sorted(terms - {loss} - self.flow.atoms(Applied), key=str):
            self._other(q)

    # --- the loss ---------------------------------------------------------------------------------------------------

    def _loss(self, loss):
        if loss is None:
            return
        laws = self.laws.expressions(loss)
        implicit = [row for row in self.laws.held.get(loss, ()) if row[4] and not row[2] and not row[3]]
        if not laws and any(self.laws.follows(q) for row in implicit for q in row[1]):
            _missing(self.path, loss, 'of its row', implicit[0][0])
        notes = {}
        for row, expression in laws:
            for q in self._coefficient(loss, row, expression):
                self._walk(q, q, notes)
        if not laws:
            self._notice('solved', self.balance, [loss])
        elif not notes and not self.numbers and all(expression != 0 for _, expression in laws) and not self._vanishes(laws):
            self._notice('constant' if all(self._reduces(expression, (loss,)) for _, expression in laws[:1]) else 'other', laws[0][0], [loss])
        for kind, (row, quantities) in notes.items():
            self._notice(kind, row, quantities)

    def _data(self, q, above=()):
        """Whether the quantity, apart from the flow in it, reduces to data: no explicit time, no state and no quantity without a law."""
        laws = self.laws
        if q in laws.known or q in self.flows:
            return True
        if q in above or q in laws.lags or q in laws.states - laws.unknowns:
            return False
        value = self.system.replacements.get(q)                 # what the run evaluates
        if value is None:
            value = next((law for _, law in laws.expressions(q)), None)
        return value is not None and self._reduces(sp.sympify(value), (*above, q))

    def _reduces(self, expression, above):
        time = self.system.time
        return time not in expression.xreplace({p: sp.S.One for p in expression.atoms(Applied)}).free_symbols and all(
            self._data(p, above) for p in expression.atoms(Applied, sp.Symbol) - {time})

    def _vanishes(self, laws):
        """No loss at all: every factor is recorded as zero."""
        return all(_number(self.system, expression.xreplace({f: self.system._expand(f) for f in self.factors}).subs({q: 1 for q in self.flows})) == 0 for _, expression in laws)

    def _coefficient(self, loss, row, expression):
        """The quantities in loss/(F |F|), opened only as far as needed for F to leave it."""
        while True:
            for divisor in self._squares(expression):
                left = sp.cancel(sp.together(expression / divisor)) if divisor != 1 else expression
                atoms = left.atoms(Applied, sp.Symbol) - {self.system.time}
                if not any(self.laws.follows(q) and q not in self.factors and not self._opaque(q) for q in atoms):
                    return sorted(atoms - self.laws.known, key=str)
            opened = {}
            for q in expression.atoms(Applied, sp.Symbol) - self.factors:
                if q in self.flows:                             # only the name that the run uses for it, never its definition by a speed
                    if q in self.system.replacements:
                        opened[q] = self.system.replacements[q]
                elif self.laws.follows(q) and not self._opaque(q):
                    found = self.laws.expressions(q)
                    if found and not found[0][1].has(q):
                        opened[q] = found[0][1]
            if not opened:
                flow = next((q for q in sorted(expression.atoms(Applied), key=str) if q in self.flows), self.flow)
                _missing(self.path, loss, flow, row)
            expression = expression.xreplace(opened)

    def _squares(self, expression):
        """1, u |u| and u^2 (a recorded direction has removed the magnitude) for every flow u in the expression."""
        yield sp.S.One
        found = {m.args[0] for m in expression.atoms(sp.Abs)} | {self.flow} | {q for q in expression.atoms(Applied) if self.laws.follows(q)}
        for u in sorted(found, key=sp.srepr):
            yield u * sp.Abs(u)
            yield u**2

    def _opaque(self, q):
        return q not in self.factors and not self.system._dim(q) and bool(_intervals(self.system, q))

    def _walk(self, start, origin, notes):
        """Every way from a coefficient to a flow must pass a Reynolds number of this path with a recorded interval."""
        system, laws, seen, mismatched = self.system, self.laws, set(), None
        sides, pending = [set(), set()], [(start, False)]
        while pending:
            q, lagged = pending.pop()
            if (q, lagged) in seen:
                continue
            seen.add((q, lagged))
            if q in self.flows:
                if mismatched:
                    raise mismatched
                if not lagged or not self.numbers and not self._any_number():
                    _missing(self.path, origin, q, laws.row(origin) or self.closure or self.balance)
                notes.setdefault('lag', (laws.row(origin) or self.balance, []))[1].append(origin)
                continue
            if self._opaque(q) and laws.follows(q):
                try:
                    self._number(q)
                    continue
                except LoweringError as error:
                    mismatched = mismatched or error
            for side, pressures, others in zip(sides, self.ends, reversed(self.ends)):
                if q in pressures - others:
                    side.add(q)
            if laws.state(q):
                notes.setdefault('balance', (laws.row(origin) or self.balance, []))[1].append(q)
            pending.extend((p, lagged or q in laws.lags) for p in sorted(laws.inputs(q), key=str))
        if all(sides):
            _missing(self.path, origin, 'through the pressure drop of the path', laws.row(origin) or self.closure or self.balance)
        if any(sides):
            notes.setdefault('pressure', (laws.row(origin) or self.balance, []))[1].extend(sides[0] | sides[1])

    def _number(self, q):
        if q not in self.numbers:
            _reynolds(self.system, self, q, self.laws.row(q) or self.closure or self.balance)
            self.numbers[q] = True

    def _any_number(self):
        """Whether some recorded interval bounds the Reynolds number of the path during the run."""
        for premise in list(self.system.graph.domains.values()):
            q = premise.quantity
            if self._opaque(q) and self.laws.expressions(q) and self.laws.follows(q):
                try:
                    self._number(q)
                except LoweringError:
                    continue
        return bool(self.numbers)

    # --- the other terms ----------------------------------------------------------------------------------------------

    def _other(self, term):
        laws, seen, pending = self.laws, set(), [term]
        while pending:
            q = pending.pop()
            if q in seen:
                continue
            seen.add(q)
            inputs = laws.inputs(q)
            if q not in self.flows and inputs & self.flows:
                recorded = [p for p in (q, *sorted(inputs, key=str)) if (p == q or p in self.flows or laws.follows(p)) and any(premise.quantity == p for premise in self.system.graph.domains.values())]
                self._notice('range' if recorded else 'law', laws.row(q) or self.balance, [term, *(recorded[:1])])
            pending.extend(sorted((p for p in inputs if p not in self.flows), key=str, reverse=True))

    def _notice(self, kind, row, quantities):
        entry = {'code': 'flow_law_range', 'kind': kind, 'ownerId': self.path, 'equationId': row, 'quantities': list(dict.fromkeys(str(q) for q in quantities))}
        if entry not in self.system.flow_laws:
            self.system.flow_laws.append(entry)


NOTICES = {
    'constant': '{q} of path {path} follows the square of the flow with a constant coefficient (equation {row}). No range of Reynolds numbers is recorded for it.',
    'other': '{q} of path {path} follows the square of the flow with a coefficient that does not follow the flow and is not constant (equation {row}). No range of Reynolds numbers is recorded for it.',
    'balance': 'The loss coefficient of path {path} (equation {row}) depends on {q}, which a balance solves. No range of Reynolds numbers is recorded for that dependence.',
    'pressure': 'The loss coefficient of path {path} (equation {row}) depends on the pressure at one end, {q}. No range of Reynolds numbers is recorded for that dependence.',
    'lag': 'The loss coefficient {q} of path {path} (equation {row}) follows a flow through a declared rate. The recorded range is that of the present Reynolds number of the path.',
    'solved': '{q} of path {path} has no recorded law: the balance solves it. It is not compared with a friction law.',
    'law': 'In the momentum balance of path {path}, {q} follows the flow by its own law (equation {row}). No validity range is recorded for that law. It is not checked as a friction law.',
    'range': 'In the momentum balance of path {path}, {q} follows the flow by its own law (equation {row}), with a recorded condition on {on}. It is not checked as a friction law.'}


def notices(system):
    """The published notices. They are written for the instance that runs, because a template renames its paths."""
    found = []
    for entry in getattr(system, 'flow_laws', ()):
        names = [name.split('(')[0] for name in entry['quantities']]
        names = names if entry['kind'] == 'range' else sorted(names)
        text = NOTICES[entry['kind']].format(path=entry['ownerId'], row=entry['equationId'], q=names[0] if entry['kind'] == 'range' else ', '.join(names), on=names[-1])
        found.append({'code': entry['code'], 'ownerId': entry['ownerId'], 'equationId': entry['equationId'], 'message': text})
    # The notices of one path are found by walking the inputs of its quantities, and the published order must
    # not depend on the order that walk happens to take: it followed the hash seed of the process, so the same
    # document published two different reports in two runs (review of 02cdd892, R4).
    found.sort(key=lambda row: (row['ownerId'], row['equationId'] or '', row['code'], row['message']))
    for stream, owner in getattr(system, 'unverified_streams', ()):
        found.append({'code': 'stream_state_unverified', 'ownerId': owner, 'equationId': None, 'message':
                      f'Stream {stream} of volume {owner} has no declared exterior state and no donor with a thermodynamic package. '
                      'Its recorded composition and enthalpy were not checked.'})
    return found


def _missing(path, factor, flow, row):
    refuse('friction_range_missing', f'The loss of {path} follows the flow {flow} through {"its coefficient " if not str(factor).startswith("loss__") else ""}{factor}. Write the friction law with the Reynolds number of the path and record '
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
        self.used = sorted(used)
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
        # A declared rate can hold a copy of the flow under another name; the rate of a physical inventory is a balance.
        declared = set(system.replayed.introduced.values())
        states = {system._quantity(row['quantityId']): row['equationId'] for row in system.selection['states']}
        self.lags = {q: row for q, row in states.items() if q in declared and q not in flows}
        self.states = (set(states) | self.unknowns) - set(self.lags) - flows
        self.memo = {}

    def expressions(self, q):
        """[(row, right side)] of every used relation that gives q, with the one that the run evaluates first."""
        nodes, found = self.system.graph.nodes, []
        chosen = next((r['equationId'] for r in self.system.selection['reconstructions'] if self.system._quantity(r['quantityId']) == q), None)
        for key in ([chosen] if chosen else []) + [k for k in self.used if k != chosen]:
            equation = getattr(nodes[key], 'equation', None)
            if not isinstance(equation, sp.Equality) or nodes[key].kind == 'balance' and key != chosen:
                continue
            value = equation.rhs if equation.lhs == q else equation.lhs if equation.rhs == q else None
            if value is not None and not value.has(sp.Derivative, sp.Integral) and all(f.args == (self.system.time,) for f in value.atoms(Applied)):
                found.append((key, value))
        value = self.system.replacements.get(q)
        if not found and value is not None:
            found.append((chosen or '', sp.sympify(value)))
        return found

    def state(self, q):
        """Solved by a balance: an inventory or an unknown without a law of its own."""
        return q in self.states and not self.inputs(q)

    def reach(self, quantities):
        seen, pending = set(), list(quantities)
        while pending:
            q = pending.pop()
            if q not in seen:
                seen.add(q)
                pending.extend(self.inputs(q))
        return seen

    def inputs(self, q):
        """The quantities that determine q."""
        if q not in self.memo:
            value = self.system.replacements.get(q)
            found = set() if value is None else {p for p in sp.sympify(value).atoms(Applied, sp.Symbol) if p not in self.known and p != self.system.time}
            if q in self.lags:
                found |= {p for p in nodes_of(self.system, self.lags[q]) if p != q}
            elif q in self.factors:
                laws = [row for row in self.held.get(q, ()) if not row[3]]
                for row in laws:
                    found |= row[1]
                # Two rows hold the coefficient and neither is a law of its own: its law is hidden in the momentum row.
                if not laws and value is None and sum(row[4] for row in self.held.get(q, ())) > 1:
                    found |= self.flows
            elif q not in self.flows:
                # A row that only uses q, such as the flow of a component F x/M, is not the law of q.
                rows = [row for row in self.held.get(q, ()) if not row[2] and not row[3]]
                laws = [row for row in rows if self.system.graph.nodes[row[0]].equation.lhs == q or self.system.graph.nodes[row[0]].equation.rhs == q or row[0] == self.paired.get(q)]
                for row in laws or ([row for row in rows if row[4]] if q in self.unknowns and value is None else []):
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


def nodes_of(system, key):
    return system.graph.nodes[key].equation.atoms(Applied, sp.Symbol) - {system.time}


def _path_flow(system, path):
    """The signed mass flow whose rate the momentum balance of the path holds, (L/A) dF/dt."""
    inertia = system.graph.nodes['momentum.' + path + '.path.pressure-form'].equation.lhs
    rates = sorted(inertia.atoms(sp.Derivative), key=sp.srepr)
    return sp.Add(*(d.expr for d in rates))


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


def _reynolds(system, path, number, row):
    """number = 4 |F| / (pi D mu) for this path, with mu one recorded viscosity."""
    viscosity, flow, diameter, laws = interpretar('Pa*s')['dimension'], path.flow, path.diameter, path.laws
    kept = {q for q in system.replacements if isinstance(q, (sp.Symbol, Applied)) and (diameter.has(q) or q in system.quantities.values() and system._dim(q) == viscosity)}
    definitions = {q: value for q, value in system.replacements.items() if q not in kept}
    resolve = lambda e: si_magnitude(system._expand(e, definitions)).doit()
    value, signed = resolve(number), resolve(flow)
    implied = sp.cancel(4 * sp.Abs(signed) / (diameter * value)) if value != 0 else sp.nan
    if implied.has(sp.Abs) or implied.has(signed):
        implied = sp.cancel(4 * signed / (diameter * value))    # a recorded direction has already removed the magnitude
    factor, atom = implied.as_coeff_Mul()
    if not (atom in kept and system._dim(atom) == viscosity and factor.is_number and math.isclose(abs(float(factor)), math.pi, rel_tol=1e-12)):
        refuse('friction_reynolds_mismatch', f'The range of the friction law of {path.path} is recorded for {number}, which is not the Reynolds number of this path, 4*|F|/(pi*D*viscosity) '
               'with its own flow and diameter and one recorded viscosity.', row)
    reached = laws.reach({atom})
    if laws.follows(atom) or all(reached & (one - other) for one, other in (path.ends, path.ends[::-1])):
        refuse('friction_reynolds_mismatch', f'The viscosity {atom} in the Reynolds number {number} of {path.path} follows the flow, so the recorded range does not bound the flow. '
               'Use the viscosity of the liquid at its own state.', laws.row(atom) or row)
