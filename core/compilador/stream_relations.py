"""Stream relations of a package volume, compared with the declared package state.

The energy and component balances of an open volume are true for any stream enthalpy and any component
flows. Two recorded laws make them describe this volume: material enters with the composition and
enthalpy of its declared exterior state, and leaves with those of the phase that it is drawn from. A
false coefficient in one of those laws changes the solution and violates no balance, so each law is
compared here with the package quantities before anything is integrated.

    feed:    q_i = F(...) w_i,          sum of the transported enthalpies = inlet_specific_enthalpy
    outlet:  q_i = F(...) x_i^k M_i,    sum of the transported enthalpies = h^k / M^k
    or, from two phases, their whole contents: q_i = F(...) n_i M_i and (U + P V) / sum(n_i M_i)

F is any expression that all components of the stream share. A selective outlet is refused: its material
would not carry the enthalpy h^k / M^k of the phase. A species with a declared fraction of exactly zero may
have the flow zero, and a closed stream (every flow zero) needs no enthalpy law if none of its enthalpy is
left in the balances. A region with prescribed T and P has no package enthalpy: only the composition of its
feeds is compared there.

The relations of a feed and an outlet hold for flow in the declared direction only, so a flow that the data
make negative is refused. A flow that also depends on the state or on a time input has no sign before the run.

The comparison is a numerical identity test. Every quantity, every datum included, takes a generic
value; the composition, the amounts and the mean molar masses keep their definitions. Two expressions
that agree there to 1e-10 are the same expression, constant terms included. Data are generic because a
template keeps its laws when its data change: a law that holds for one value of a datum only is refused.

A law with max, abs or a similar function has other branches, and a flow such as rA - rB has either sign at a generic
state. The relations describe the declared direction, so they are compared at up to three generic states with a positive
total flow. A law with branches is also compared once in every other combination of branches that is found with a
positive flow: at the bound data, and at states spread over six decades. A stream whose flow is zero at every state that
is tried is refused, not admitted.
"""
import itertools

import sympy as sp

from core.mathematics.constants import si_magnitude
from core.mathematics.graph import solve_unique
from .derived_graph import LoweringError

DIGITS = 40
TOLERANCE = sp.Float('1e-10', DIGITS)
STATES = 12     # generic states tried for a forward flow
WIDE = 36       # states over six decades, for a law with branches or a flow that no generic state gives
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

    def __init__(self, system, closures, offset=0, bound=None, wide=False):
        self.system = system
        self.values = {}
        self.count = offset      # another offset is another generic state
        self.bound = bound or {}      # data with their bound values instead of generic ones
        self.wide = wide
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
            part = root - sp.floor(root)
            self.values[atom] = sp.Float(self.bound[atom], DIGITS) if atom in self.bound else \
                sp.Float(10, DIGITS) ** (6 * part - 3) if self.wide else sp.Float('0.4', DIGITS) + part
        return self.values[atom]

    def __call__(self, expression, data=None):
        """The value at the generic state; `data` gives the bound value of data symbols, in place of the generic one."""
        return self.measured(expression, data)[0]

    def measured(self, expression, data=None):
        """(value, size of the largest term in it): a value far below that size is the rounding of an exact zero."""
        data = data or {}
        expression = self.system._expand(sp.sympify(expression), self.replacements)
        if expression.has(sp.Derivative):
            expression = expression.doit()
        expression = si_magnitude(expression)
        rates = sorted(expression.atoms(sp.Derivative), key=sp.srepr)
        expression = expression.xreplace({d: self.generic(d) for d in rates})
        atoms = sorted(expression.atoms(AppliedUndef, sp.Symbol), key=sp.srepr)
        numbers = {a: sp.Float(data[s], DIGITS) if (s := self.symbols.get(a) or a) in data else self.generic(a) for a in atoms}
        value = expression.xreplace(numbers).evalf(DIGITS)
        if value.is_number is not True or value.is_finite is not True:
            raise ValueError('The recorded expression has no value at a generic state.')

        def size(e):
            if e.is_Add:
                return max(map(size, e.args))
            if e.is_Mul:
                return sp.prod(map(size, e.args))
            if e.is_Pow and e.exp.is_number and e.exp.is_positive:
                return size(e.base) ** e.exp
            return abs(e.xreplace(numbers).evalf(DIGITS))
        return value, size(expression)

    def define(self, quantity, value):
        """Give a quantity the value that an identity of the package state requires, unless a recorded relation gives it."""
        if quantity not in self.replacements and (self.symbols.get(quantity) or quantity) not in self.values:
            self.set(quantity, value)

    def _state(self, closure):
        """Amounts of the region, then a package state that satisfies its definitions.

        These are the mole balance over the phases, M = sum x_i M_i, h = u + P v, and the totals H (or U) and V of the
        phases. A correct law may use any of them, so two forms of one law have the same value here."""
        M = [sp.Float(m, DIGITS) for m in closure.molar_masses]
        outputs = {key: q for q, key in closure.output_map}
        parts = {}      # phase: (moles, mole fractions)
        if not closure.single:
            for label in closure.phases:
                weights = [self.generic(outputs['x', label, i]) for i in range(len(M))]
                parts[label] = self.generic(outputs['amount', label]), [w / sum(weights) for w in weights]
            for i, (q, m) in enumerate(zip(closure.amounts, M)):
                total = sum(amount * x[i] for amount, x in parts.values())
                self.define(q, total)
                self.define(sp.Function('m__' + closure.owner + '__' + q.func.__name__.split('__')[0][2:])(self.system.time), total * m)
        n = [self(q) for q in closure.amounts]
        for q, amount, m in zip(closure.amounts, n, M):
            self.values.setdefault(q, amount)
            mass = sp.Function('m__' + closure.owner + '__' + q.func.__name__.split('__')[0][2:])(self.system.time)
            if mass not in self.replacements and mass not in self.values:
                self.values[mass] = amount * m
        P, volume, enthalpy = self(closure.P), sp.S.Zero, sp.S.Zero
        for label in closure.phases:
            amount, x = parts.get(label) or (sum(n), [value / sum(n) for value in n])
            for i, value in enumerate(x):
                self.set(outputs['x', label, i], value)
            self.set(outputs['M', label], sum(a * m for a, m in zip(x, M)))
            if closure.single:
                self.set(outputs['amount', label], amount)
                self.set(outputs['present', label], sp.Float(1, DIGITS))
                # A rigid vapour fills the declared V, so v = V/n. A liquid keeps the volume of the package beside it.
                if closure.V not in outputs.values() and label == 'V':
                    self.set(outputs['v', label], self(closure.V) / amount)
            h, v = self.generic(outputs['h', label]), self.generic(outputs['v', label])
            self.set(outputs['u', label], h - P * v)
            volume, enthalpy = volume + amount * v, enthalpy + amount * h
            if ('liquid_volume',) in outputs and label == 'L':
                self.set(outputs['liquid_volume',], amount * v)
        self.define(closure.V, volume)
        self.define(closure.H, enthalpy)
        self.define(closure.U, enthalpy - P * volume)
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
        refuse('stream_law_unverified', 'No recorded relation gives ' + str(quantity) + ' in the balances of this volume, so the stream '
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
    absent = [values[i] == 0 and (weights[i] == 0 or declared is not None and declared[1][i] == 0) for i in range(len(values))]
    factors = {i: value / weight if weight != 0 else sp.zoo for i, (value, weight) in enumerate(zip(values, weights)) if not absent[i]}
    groups = [[j for j, other in factors.items() if factor is not sp.zoo and other is not sp.zoo and close(factor, other)] for factor in factors.values()]
    common = max(groups, key=len, default=[])
    wrong = [i for i in factors if i not in common]
    if not wrong:
        return
    if declared is not None and declared[0] is not None:        # component flows given as data: compare them with the declared composition
        data, fractions = declared
        total = sum(data)
        if all(abs(q - total * w) <= 1e-9 * abs(total) for q, w in zip(data, fractions)):
            return
    names = ', '.join(str(i + 1) for i in wrong)
    refuse('stream_composition_mismatch', 'The recorded flow of component ' + names + ' of stream ' + str(stream) + ' is not the common stream rate times '
           + meaning + '. Every component flow of the stream needs the same factor.', stream, flows[wrong[0]][0])


def data_flows(system, closure, stream, laws):
    """(flows, declared fractions) of a feed; the flows are None unless every one is a number from the data."""
    values = [si_magnitude(system._expand(value)).subs(getattr(system, 'parameter_values', {})) for value in laws]
    inlet = closure.inlets[stream]
    fractions = [float(v) for v in list(inlet['values'].values())[3:]]
    used = set().union(*(system._expand(value, {k: v for k, v in system.replacements.items() if k not in inlet['values']}).atoms(AppliedUndef, sp.Symbol)
                         for value in laws))
    if used & {*inlet['values'], *(system.parameter_symbols.get(q) for q in inlet['values'])} or not all(v.is_number for v in values):
        return None, fractions
    return [float(v) for v in values], fractions


def bound_data(system):
    """{data symbol: bound value}; the steady route keeps the numbers with the other replacements.

    The steady route binds a datum as `value*UnitBasis(...)`, so that the recorded guards keep their
    dimensions (review of 2056f3a4, B1). A bound value is a number in its own units: the magnitude is taken
    here, before the test, or every datum of the route would be dropped and no consumer of this map -- the
    feed-direction check above all -- would see its value (review of 59836739, N1).
    """
    data = getattr(system, 'parameter_values', None)
    if data is not None:
        return data
    found = {}
    for q in system.parameter_symbols:
        value = system.replacements.get(q)
        if value is None:
            continue
        magnitude = si_magnitude(sp.sympify(value))
        if magnitude.is_number:
            found[q] = magnitude
    return found


def branch_conditions(system, probe, laws):
    """Expressions whose signs select the branch of the functions max, min, abs, sign and piecewise in these laws."""
    found = set()
    for law in laws:
        expression = si_magnitude(system._expand(sp.sympify(law), probe.replacements))
        found.update(node.args[0] for node in expression.atoms(sp.Abs, sp.sign, sp.Heaviside))
        for node in expression.atoms(sp.Max, sp.Min):
            found.update(a - b for a, b in itertools.combinations(node.args, 2))
        found.update(node.lhs - node.rhs for node in expression.atoms(sp.core.relational.Relational))
        # (x^2)^(1/2) is |x|
        found.update(inner.base for node in expression.atoms(sp.Pow) if not node.exp.is_integer
                     for inner in node.base.atoms(sp.Pow) if inner.exp.is_even)
    return sorted(found, key=sp.srepr)


def forward_probes(system, closures, probes, laws, stream, relations):
    """States where the stream flows in its declared direction; `probes` keeps the states of this volume.

    `laws` are the component flows; `relations` are all expressions that will be compared, the enthalpy included.
    Without such a state, the first one with another nonzero flow is used, and `check_direction` decides with the data."""
    if all(sp.expand(system._expand(sp.sympify(law), probes[0].replacements)) == 0 for law in laws):
        return [probes[0]]
    conditions = branch_conditions(system, probes[0], relations)
    forward, signatures, other = [], set(), None

    def forward_at(name, **options):
        """The state `name` if the total flow is positive there, else None."""
        nonlocal other
        if name not in probes:
            probes[name] = Probe(system, closures, **options)
        probe = probes[name]
        try:
            measured = [probe.measured(law) for law in laws]
        except (ValueError, TypeError):
            other = other or probe        # the comparison names the relation without a value
            return None
        total, size = sum(value for value, _ in measured), sum(size for _, size in measured)
        if total.is_real and total > sp.Float('1e-12') * size:
            return probe
        if not total.is_real or -total > sp.Float('1e-12') * size:
            other = other or probe
        return None

    def signature(probe):
        signs = []
        for condition in conditions:
            try:
                signs.append(sp.sign(sp.re(probe(condition))))
            except (ValueError, TypeError):
                signs.append(None)
        return tuple(signs)

    for offset in range(0, 40*STATES, 40):
        if probe := forward_at(offset, offset=offset):
            forward.append(probe)
            signatures.add(signature(probe))
            if len(forward) == 3:
                break
    if conditions or not forward:
        candidates = [('bound', {'bound': bound_data(system)}), *((('wide', k), {'offset': 40*k, 'wide': True}) for k in range(WIDE))]
        for name, options in candidates:
            if (probe := forward_at(name, **options)) and (signature(probe) not in signatures or not forward):
                forward.append(probe)
                signatures.add(signature(probe))
            if forward and not conditions:
                break
    if not forward and other is None:
        refuse('stream_law_unverified', 'The recorded flow of stream ' + str(stream) + ' is zero at every state where it was tried, so its composition '
               'and enthalpy cannot be compared with the declared state. Check that its flow law can give a positive rate.', stream)
    return forward or [other]


def check_direction(system, closures, stream, laws, masses):
    """Refuse a stream whose total mass or molar flow is a negative number given by the data.

    The total is independent of the state when it has one value at two generic states. A negative total below 1e-12 of its
    largest term is a zero with rounding, such as 0.34 - 0.01 - 0.33."""
    data = bound_data(system)
    probes = [Probe(system, closures, offset) for offset in (0, 40)]
    for divisors in ([1] * len(laws), masses):
        try:
            totals = [[probe.measured(law, data) for law in laws] for probe in probes]
        except ValueError as error:
            refuse('stream_rate_undefined', 'The data give stream ' + str(stream) + ' no finite flow: ' + str(error), stream)
        first, second = (sum(value / sp.Float(m, DIGITS) for (value, _), m in zip(total, divisors)) for total in totals)
        if close(first, second):
            if first.is_real is not True:
                refuse('stream_rate_undefined', 'The data give stream ' + str(stream) + ' a flow that is not a real number, such as the root of a '
                       'negative pressure difference. Check the data of its flow law.', stream)
            if -first > sp.Float('1e-12') * max(size / sp.Float(m, DIGITS) for (_, size), m in zip(totals[0], divisors)):
                refuse('stream_direction_reversed', 'The data give stream ' + str(stream) + ' a negative flow. Its recorded relations carry the declared inlet '
                       'or donor state, which is wrong for a reversed stream: use a nonnegative rate, or declare a stream in the other direction.', stream)
            return


def remains(system, probe, quantity):
    """Whether a quantity is still in the selected rows after every recorded relation is applied."""
    rows = [row for part in ('states', 'algebraic') for row in system.selection.get(part, [])]
    return any(system._expand(side, probe.replacements).has(quantity) for row in rows
               for side in (system.graph.nodes[row['equationId']].equation.lhs, system.graph.nodes[row['equationId']].equation.rhs))


def declared_fractions(system, stream, components, masses):
    """Mass fractions of the declared exterior composition of a feed, or None."""
    composition = (stream.get('estadoExterior') or {}).get('composicion')
    if stream['desde'] is not None or not composition:
        return None
    try:
        values = [float(composition['fracciones'][str(c)]) for c in components]
    except (KeyError, TypeError, ValueError):
        refuse('missing_inlet_composition', 'Declare one exterior fraction per volume component.', stream['id'])
    if not all(0 <= v <= 1 for v in values) or abs(sum(values) - 1) > 1e-10:
        refuse('invalid_inlet_composition', 'Exterior fractions must be finite, nonnegative and sum to one.', stream['id'])
    weights = [sp.Float(v, DIGITS) * (m if composition.get('base') == 'molar' else 1) for v, m in zip(values, masses)]
    return [w / sum(weights) for w in weights]


def check_prescribed_state(system, owner, probe, masses):
    """The feeds of a region with prescribed T and P: flows with the declared exterior composition, in the declared direction."""
    components = next(v for v in system.model['volumenes'] if v['id'] == owner)['componenteIds']
    for stream in system.model['corrientes']:
        if owner not in (stream['desde'], stream['hasta']):
            continue
        name = stream['id']
        quantities = [sp.Function(f'q__{name}__{c}')(system.time) for c in components]
        fractions = declared_fractions(system, stream, components, masses)
        if fractions is not None:
            flows = [one_law(probe, q, name) for q in quantities]
            numbers = [si_magnitude(system._expand(q)).subs(system.parameter_values) for q in quantities]
            data = [float(v) for v in numbers] if all(v.is_number for v in numbers) else None
            check_composition(name, flows, fractions, 'the declared inlet mass fraction', (data, [float(w) for w in fractions]))
        laws = [(probe.laws(q) or [(None, q)])[0][1] for q in quantities]
        check_direction(system, [], name, laws, masses)


def transported(system, owner):
    """Indices of the averages energy_average_k that add up to the enthalpy; a kinetic-energy term is not one of them."""
    state = next(v for v in system.model['volumenes'] if v['id'] == owner)['supuestos']['energia']
    kinetic = [] if state.get('sinCinetica') else ['kinetic']
    parts = ['h', *kinetic] if state.get('entalpia') else ['u', *kinetic, *(['flow work'] if state.get('separarPresion') else [])]
    return [k for k, part in enumerate(parts) if part != 'kinetic']


def compare_stream(system, closure, name, inlet, donor, probe, averages, laws, flows):
    """Compare the flows and the enthalpy of one stream with its declared inlet or its donor, at one generic state."""
    enthalpies = [one_law(probe, q, name) for q in averages]
    carried_enthalpy = sum(value for _, value in enthalpies)
    if inlet is not None:
        quantities = list(inlet['values'])
        check_composition(name, flows, [probe(q) for q in quantities[3:]], 'the declared inlet mass fraction',
                          data_flows(system, closure, name, laws))
        expected, meaning = probe(quantities[2]), 'the package enthalpy of the declared inlet state, inlet_specific_enthalpy__' + str(name)
    else:
        outputs = {key: q for q, key in donor.output_map}
        masses = [sp.Float(m, DIGITS) for m in donor.molar_masses]
        position = {str(c): i for i, c in enumerate(donor.components)}      # the volumes may list different components
        placed = lambda values: [values[position[str(c)]] if str(c) in position else sp.S.Zero for c in closure.components]
        states = [(placed([probe(outputs['x', k, i]) * m for i, m in enumerate(masses)]), probe(outputs['h', k]) / probe(outputs['M', k])) for k in donor.phases]
        meaning = 'the package enthalpy of that phase, phase_h/phase_M'
        if not donor.single:      # two phases: the outlet may also carry the whole contents of the volume
            contents = [probe(q) * m for q, m in zip(donor.amounts, masses)]
            enthalpy = donor.energy if next(v for v in system.model['volumenes'] if v['id'] == donor.owner)['supuestos']['energia'].get('entalpia') \
                else donor.energy + donor.P * donor.V
            states.append((placed(contents), probe(enthalpy) / sum(contents)))
            meaning = 'the package enthalpy of what it draws: phase_h/phase_M of a phase, or the enthalpy of the contents over their mass'
        for index, (weights, expected) in enumerate(states):
            try:
                check_composition(name, flows, weights, 'the mole fraction and molar mass of the phase that it is drawn from '
                                  '(phase_x_i M_i). A selective outlet is not supported')
                break
            except LoweringError:
                if index == len(states) - 1:
                    raise
    if averages and not close(carried_enthalpy, expected):
        refuse('stream_enthalpy_mismatch', 'The specific enthalpy recorded for stream ' + str(name) + ' is not ' + meaning
               + ' (with the formation reference of the volume).', name, enthalpies[0][0])


def check_streams(system, owner, probe=None):
    """Compare every stream of one package volume with its declared state. Returns {stream id: component flow values}."""
    closures = {c.owner: c for c in getattr(system.closures, 'closures', system.closures) or []}
    closure = closures.get(owner)
    streams = [s for s in system.model['corrientes'] if owner in (s['desde'], s['hasta'])]
    if closure is None or not streams:
        return {}
    probe = probe or Probe(system, list(closures.values()))
    probes = {0: probe}
    volume = next(v for v in system.model['volumenes'] if v['id'] == owner)
    engines = system.model['motores']
    reacting = any(owner in ((engines.get(key) or {}).get('volumes') or {}) for key in ('kineticReactions', 'equilibriumReactions'))
    checked = {}
    for stream in streams:
        name = stream['id']
        carried = {str(c) for c in stream.get('componenteIds') or closure.components}
        source = stream['desde']
        inlet = closure.inlets.get(name) if source is None else None
        donor = closures.get(source)
        if inlet is None and donor is None and not reacting:
            system.unverified_streams = [*getattr(system, 'unverified_streams', []), (name, owner)]
            continue
        if inlet is None and donor is None:
            refuse('stream_law_unverified', 'Stream ' + str(name) + ' enters a reacting package volume without a declared exterior state or a donor with a '
                   'package closure, so its composition and enthalpy cannot be verified.', name)
        quantities = [sp.Function(f'q__{name}__{c}')(system.time) for c in closure.components]
        averages = [sp.Function(f'energy_average_{k}__{name}')(system.time) for k in transported(system, owner)] if volume['balances']['energia'] else []
        laws = [(probe.laws(q) or [(None, sp.S.Zero)])[0][1] if str(c) in carried else sp.S.Zero for c, q in zip(closure.components, quantities)]
        flows = [one_law(probe, q, name) if str(c) in carried else (None, sp.S.Zero) for c, q in zip(closure.components, quantities)]
        checked[name] = [value for _, value in flows]
        relations = [law for q in [*quantities, *averages] for _, law in probe.laws(q)]
        states = forward_probes(system, list(closures.values()), probes, laws, name, relations)
        if all(value == 0 for _, value in flows) and states == [probe] and not any(probe.laws(q) or remains(system, probe, q) for q in averages):
            continue      # a closed stream that leaves no enthalpy in the balances
        for state in states:
            compare_stream(system, closure, name, inlet, donor, state, averages, laws,
                           [one_law(state, q, name) if str(c) in carried else (None, sp.S.Zero) for c, q in zip(closure.components, quantities)])
        check_direction(system, list(closures.values()), name, laws, closure.molar_masses)
    return checked


def check_package_streams(system):
    """The same comparison for every volume with a package closure and no equilibrium reaction, dynamic or steady."""
    for closure in getattr(system.closures, 'closures', system.closures):
        check_streams(system, closure.owner)
