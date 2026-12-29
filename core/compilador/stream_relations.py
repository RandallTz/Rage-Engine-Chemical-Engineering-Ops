"""Stream relations of a reacting package volume, compared with the declared package state.

The energy and component balances of an open volume are true for any stream enthalpy and any component
flows. Two recorded laws make them describe this volume: material enters with the composition and
enthalpy of its declared exterior state, and leaves with those of the phase that it is drawn from. A
false coefficient in one of those laws changes the solution and violates no balance, so each law is
compared here with the package quantities before anything is integrated.

    feed:    q_i = F(...) w_i,          sum of the transported enthalpies = inlet_specific_enthalpy
    outlet:  q_i = F(...) x_i^k M_i,    sum of the transported enthalpies = h^k / M^k

F is any expression that all components of the stream share. A selective outlet is refused: its material
would not carry the enthalpy h^k / M^k of the phase.

The comparison is a numerical identity test. Every quantity, every datum included, takes a generic
value; the composition, the amounts and the mean molar masses keep their definitions. Two expressions
that agree there to 1e-10 are the same expression, constant terms included. Data are generic because a
template keeps its laws when its data change: a law that holds for one value of a datum only is refused.
"""
import sympy as sp

from core.mathematics.constants import si_magnitude
from core.mathematics.graph import solve_unique
from .derived_graph import LoweringError

DIGITS = 40
TOLERANCE = sp.Float('1e-10', DIGITS)
AppliedUndef = sp.core.function.AppliedUndef


def refuse(code, message, stream=None, key=None):
    error = LoweringError(code, message, key)
    if stream is not None:
        error.diagnostics[0].update(path='corrientes.' + str(stream), streamId=stream)
    raise error


def ancestry(system):
    """The rows behind the selected balances, constraints and reconstructions."""
    used = set()
    pending = [row['equationId'] for part in ('states', 'reconstructions', 'algebraic') for row in system.selection.get(part, [])]
    while pending:
        key = pending.pop()
        if key not in used:
            used.add(key)
            pending.extend(system.graph.nodes[key].inputs)
    return used


class Probe:
    """Values of recorded expressions at one generic state of the volumes that have a package closure."""

    def __init__(self, system, closures):
        self.system = system
        self.values = {}
        self.count = 0
        self.symbols = getattr(system, 'parameter_symbols', {})
        inlets = [q for closure in closures for inlet in closure.inlets.values() for q in inlet['values']]
        masses = {q: M for closure in closures for q, M in closure.constants.items()}
        # Data and package values stay symbols: a law must hold for every value of them.
        free = {*self.symbols, *inlets, *masses}
        self.replacements = {q: value for q, value in system.replacements.items() if q not in free}
        for q, M in masses.items():
            self.set(q, sp.Float(M, DIGITS))
        self.uses = {}
        for key in sorted(ancestry(system)):
            if key.startswith('operation.'):
                operation = system.replayed.definition['operations'][int(key.split('.')[1]) - 1]
                if operation['kind'] in ('substitute', 'apply_zero'):
                    q = system.quantities.get(operation['symbol'])
                    self.uses.setdefault(q, []).append(operation.get('relation'))
        for closure in closures:
            self._state(closure)

    def set(self, quantity, value):
        self.values[self.symbols.get(quantity) or quantity] = value

    def generic(self, atom):
        atom = self.symbols.get(atom) or atom
        if atom not in self.values:
            self.count += 1
            root = sp.sqrt(sp.prime(self.count + 3)).evalf(DIGITS)
            self.values[atom] = sp.Float('0.4', DIGITS) + root - sp.floor(root)
        return self.values[atom]

    def __call__(self, expression):
        expression = self.system._expand(sp.sympify(expression), self.replacements)
        if expression.has(sp.Derivative):
            expression = expression.doit()
        expression = si_magnitude(expression)
        rates = sorted(expression.atoms(sp.Derivative), key=sp.srepr)
        expression = expression.xreplace({d: self.generic(d) for d in rates})
        atoms = sorted(expression.atoms(AppliedUndef, sp.Symbol), key=sp.srepr)
        value = expression.xreplace({a: self.generic(a) for a in atoms}).evalf(DIGITS)
        if value.is_number is not True or value.is_finite is not True:
            raise ValueError('The recorded expression has no value at a generic state.')
        return value

    def _state(self, closure):
        """Amounts of the region, then compositions and mean molar masses that satisfy their definitions."""
        M = [sp.Float(m, DIGITS) for m in closure.molar_masses]
        n = [self(q) for q in closure.amounts]
        for q, amount, m in zip(closure.amounts, n, M):
            self.values.setdefault(q, amount)
            mass = sp.Function('m__' + closure.owner + '__' + q.func.__name__.split('__')[0][2:])(self.system.time)
            if mass not in self.replacements and mass not in self.values:
                self.values[mass] = amount * m
        outputs = {key: q for q, key in closure.output_map}
        for label in closure.phases:
            weights = n if closure.single else [self.generic(outputs['x', label, i]) for i in range(len(M))]
            x = [w / sum(weights) for w in weights]
            for i, value in enumerate(x):
                self.set(outputs['x', label, i], value)
            self.set(outputs['M', label], sum(a * m for a, m in zip(x, M)))
            if closure.single:
                self.set(outputs['amount', label], sum(n))
                self.set(outputs['present', label], sp.Float(1, DIGITS))
        for inlet in closure.inlets.values():
            molar, mean, specific, *fractions = inlet['values']
            weights = [self.generic(w) for w in fractions]
            w = [value / sum(weights) for value in weights]
            for q, value in zip(fractions, w):
                self.set(q, value)
            self.set(mean, 1 / sum(a / m for a, m in zip(w, M)))
            self.set(molar, self.generic(specific) * self.values[self.symbols.get(mean) or mean])

    def laws(self, quantity):
        """[(relation, expression)] by which the selected balances replace this quantity."""
        system, found = self.system, []
        for key in self.uses.get(quantity, []):
            if key is None:
                found.append((None, sp.S.Zero))
                continue
            equation = system.graph.nodes[key].equation
            value = equation.rhs if equation.lhs == quantity else solve_unique(equation, quantity, system.graph.names)[0]
            if (key, value) not in found:
                found.append((key, value))
        if not found and (quantity in system.replacements or quantity in self.symbols):
            found.append((None, quantity))
        return found


def close(a, b):
    return abs(a - b) <= TOLERANCE * max(abs(a), abs(b))


def one_law(probe, quantity, stream):
    """(relation, value) of the quantity; every relation used for it must be the same law."""
    laws = probe.laws(quantity)
    if not laws:
        refuse('stream_law_unverified', 'No recorded relation gives ' + str(quantity) + ' in the balances of this reacting volume, so the stream '
               'cannot be compared with its declared state.', stream)
    try:
        values = [(key, probe(value)) for key, value in laws]
    except (ValueError, TypeError) as error:
        refuse('stream_law_unverified', 'The relation of ' + str(quantity) + ' cannot be compared with the declared state: ' + str(error), stream, laws[0][0])
    for key, value in values[1:]:
        if not close(value, values[0][1]):
            refuse('stream_law_conflict', 'Two different relations give ' + str(quantity) + ' in the selected balances.', stream, key)
    return values[0]


def check_composition(stream, flows, weights, meaning, declared=None):
    """Every flow is one common factor times its weight; name the component that differs from the others."""
    values = [value for _, value in flows]
    factors = [value / weight for value, weight in zip(values, weights)]
    groups = [[j for j, other in enumerate(factors) if close(factor, other)] for factor in factors]
    common = max(groups, key=len)
    wrong = [i for i in range(len(factors)) if i not in common]
    if not wrong:
        return
    if declared is not None:        # component flows given as data: compare them with the declared composition
        data, fractions = declared
        total = sum(data)
        if all(abs(q - total * w) <= 1e-9 * abs(total) for q, w in zip(data, fractions)):
            return
    names = ', '.join(str(i + 1) for i in wrong)
    refuse('stream_composition_mismatch', 'The recorded flow of component ' + names + ' of stream ' + str(stream) + ' is not the common stream rate times '
           + meaning + '. Every component flow of the stream needs the same factor.', stream, flows[wrong[0]][0])


def data_flows(system, closure, stream, laws):
    """(flows, declared fractions) when every component flow of a feed is a number from the data, or None."""
    values = [si_magnitude(system._expand(value)).subs(getattr(system, 'parameter_values', {})) for value in laws]
    inlet = closure.inlets[stream]
    used = set().union(*(system._expand(value, {k: v for k, v in system.replacements.items() if k not in inlet['values']}).atoms(AppliedUndef, sp.Symbol)
                         for value in laws))
    if used & {*inlet['values'], *(system.parameter_symbols.get(q) for q in inlet['values'])} or not all(v.is_number for v in values):
        return None
    return [float(v) for v in values], [float(v) for v in list(inlet['values'].values())[3:]]


def transported(system, owner):
    """Indices of the averages energy_average_k that add up to the enthalpy; a kinetic-energy term is not one of them."""
    state = next(v for v in system.model['volumenes'] if v['id'] == owner)['supuestos']['energia']
    kinetic = [] if state.get('sinCinetica') else ['kinetic']
    parts = ['h', *kinetic] if state.get('entalpia') else ['u', *kinetic, *(['flow work'] if state.get('separarPresion') else [])]
    return [k for k, part in enumerate(parts) if part != 'kinetic']


def check_streams(system, owner, probe=None):
    """Compare every stream of one package volume with its declared state. Returns {stream id: component flow values}."""
    closures = {c.owner: c for c in getattr(system.closures, 'closures', system.closures) or []}
    closure = closures.get(owner)
    streams = [s for s in system.model['corrientes'] if owner in (s['desde'], s['hasta'])]
    if closure is None or not streams:
        return {}
    probe = probe or Probe(system, list(closures.values()))
    volume = next(v for v in system.model['volumenes'] if v['id'] == owner)
    checked = {}
    for stream in streams:
        name = stream['id']
        carried = {str(c) for c in stream.get('componenteIds') or closure.components}
        source = stream['desde']
        inlet = closure.inlets.get(name) if source is None else None
        donor = closures.get(source)
        if inlet is None and donor is None:
            refuse('stream_law_unverified', 'Stream ' + str(name) + ' enters a reacting package volume without a declared exterior state or a donor with a '
                   'package closure, so its composition and enthalpy cannot be verified.', name)
        flows = [one_law(probe, sp.Function(f'q__{name}__{c}')(system.time), name) if str(c) in carried else (None, sp.S.Zero) for c in closure.components]
        averages = [sp.Function(f'energy_average_{k}__{name}')(system.time) for k in transported(system, owner)] if volume['balances']['energia'] else []
        enthalpies = [one_law(probe, q, name) for q in averages]
        carried_enthalpy = sum(value for _, value in enthalpies)
        if inlet is not None:
            quantities = list(inlet['values'])
            laws = [(probe.laws(sp.Function(f'q__{name}__{c}')(system.time)) or [(None, sp.S.Zero)])[0][1] for c in closure.components]
            check_composition(name, flows, [probe(q) for q in quantities[3:]], 'the declared inlet mass fraction',
                              data_flows(system, closure, name, laws))
            expected, meaning = probe(quantities[2]), 'the package enthalpy of the declared inlet state, inlet_specific_enthalpy__' + str(name)
        else:
            outputs = {key: q for q, key in donor.output_map}
            weights = {k: [probe(outputs['x', k, i]) * sp.Float(m, DIGITS) for i, m in enumerate(donor.molar_masses)] for k in donor.phases}
            for label in donor.phases:
                try:
                    check_composition(name, flows, weights[label], 'the mole fraction and molar mass of the phase that it is drawn from '
                                      '(phase_x_i M_i). A selective outlet is not supported')
                    break
                except LoweringError:
                    if label == donor.phases[-1]:
                        raise
            expected = probe(outputs['h', label]) / probe(outputs['M', label])
            meaning = 'the package enthalpy of that phase, phase_h/phase_M'
        if averages and not close(carried_enthalpy, expected):
            refuse('stream_enthalpy_mismatch', 'The specific enthalpy recorded for stream ' + str(name) + ' is not ' + meaning
                   + ' (with the formation reference of the volume).', name, enthalpies[0][0])
        checked[name] = [value for _, value in flows]
    return checked


def check_kinetic_streams(system):
    """The same comparison for every volume with declared kinetic reactions, dynamic or steady."""
    for owner in (system.model['motores'].get('kineticReactions') or {}).get('volumes', {}):
        check_streams(system, owner)
