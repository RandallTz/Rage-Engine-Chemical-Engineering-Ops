"""Admission of rigid rotors: every power that the first laws hold must be proved (F6 rotor).

The integrated budget check compares an inventory with the integral of its own rate. It measures integration
accuracy and accepts a relation with the wrong sign. This check is symbolic and runs before integration.

The rule is a proof obligation, not a search for errors. The first-law rows of all volumes are summed and
resolved through recorded relations, algebraic rows and stored energies. The sum must then be

    sum of r s omega tau  +  terms free of every speed and every contact torque,

with a constant share s for each torque tau (r is the sign with which the rotor row holds omega tau). A term
that keeps a speed or a torque in another form is admitted only if it equals, with the torque laws applied, a
constant combination of the powers omega tau as an identity of rational functions. Abs, Min, Max, roots and any
other function are free generators of that identity, so it holds on every branch or it is not proved. What is
not proved, or cannot be resolved, is refused by name.

An electric motor receives more than its shaft power: V I = omega tau + R I^2 when V = R I + k omega and tau = k I. The
winding heat R I^2 is no multiple of omega tau. It is admitted when one recorded voltage V and one recorded current I of an
external motor satisfy, with every law applied, V I - omega tau = c tau^2. The factor c must hold no speed and no torque, and
the declared domains must prove c >= 0. The first laws together must hold exactly one V I. What remains after V I and the other
shares holds no speed and no torque; it must hold no voltage, current, resistance or motor constant of that motor either, so a
heat such as V^2/R in the place of R I^2, or a wrong heat at constant current, is refused. Any other remainder, such as the
cooling or a constant heat, is named in the notice, which then does not certify the net heat of the winding.

The share s is the part of the power that crosses the outer boundary of the model.
- Fluid and bearing: 0 <= s <= 1.
- Motor and body-force moment: external only when the torque is shown to be independent of every torque and speed of
  the other rotors. Then 0 <= s, with the upper limit 1 for the body-force moment and none for a motor.
  Otherwise it is a coupling: s <= 1, and no more than the share of each torque that drives it.
A power that an algebraic row does not determine in closed form is refused, whatever it depends on.

The run must also integrate the rows that were summed: the rate of each energy inventory and of each speed is
compared with its first law or rotor equation, so two relations for one quantity cannot hide from the proof.

A material stream carries its enthalpy at any flow, so the component flows that multiply the transported averages of
their own stream (`energy_average_k`) stay unresolved in the sum: a displacement pump may set its flow by its speed. The
averages are resolved, so a speed or a torque hidden in them is still seen. In every other term (stress, shear work, heat,
sources) the flows are resolved, so a shaft power written with the flow of the pump is compared like any other.

The proof reads a dynamic document, a steady one or the connected instances of a flowsheet (rotor_connected).

The check proves how much power of the contact torques crosses the outer boundary. It does not judge the torque
laws (a reversed one breaks the second law), which volume receives the power, or heat that no torque causes.
"""
from itertools import combinations, product

import sympy as sp

from core.balances.rotor_reductions import energy_findings
from core.mathematics.constants import si_magnitude
from core.unidades import interpretar
from .derived_graph import LoweringError

TORQUES = {'motor_torque': 1, 'fluid_torque': -1, 'bearing_torque': -1, 'other_torque': 1}
LABELS = {'motor_torque': 'motor torque', 'fluid_torque': 'fluid torque', 'bearing_torque': 'bearing torque', 'other_torque': 'body-force moment'}
DELIVERED = ('fluid_torque', 'bearing_torque')
HEAT, SOURCE = 'energy_heat_rate', 'energy_source_rate'
Applied = sp.core.function.AppliedUndef
ELECTRIC = 'electric supply'
ASK = ' Write the power that a rotor delivers with its recorded torque and its own speed.'


def refuse(message, key=None, code='rotor_interface_power'):
    raise LoweringError(code, message, key)


def check(system, owner, state):
    for code, message in energy_findings(system.model, owner, state):
        refuse(message, 'momentum.' + owner + '.rigid.rotor', code)
    if getattr(system, 'rates', None) is None:
        return      # a steady system resolves its rates after this admission; `check_steady` follows
    rotors = rigid_rotors(system)
    if owner != rotors[-1]:
        return      # the sum over the volumes needs every rotor; it is formed once, with the last one
    system.contact_powers = prove(system, rotors)


def check_steady(system):
    """The proof for the zero-rate specialization: the notices of its rotors, if any."""
    rotors = rigid_rotors(system)
    if not rotors:
        return []
    from .rotor_connected import SteadyView
    return prove(SteadyView(system), rotors)


def rigid_rotors(system):
    return [v['id'] for v in system.model['volumenes'] if v['balances']['momento'] and 'momentum.' + v['id'] + '.rigid.contact-torques' in system.graph.nodes]


def prove(system, rotors):
    """The notices of the contact powers of these rotors, once every power of the first laws is proved."""
    proof = Proof(system, rotors)
    volumes = [v['id'] for v in system.model['volumenes'] if v['balances']['energia']]
    rows = {v: _first_law(system, v) for v in volumes}
    rates = {proof.quantity(name, v) for name in (HEAT, SOURCE) for v in volumes}
    for rotor in rotors:
        _rotor_row(proof, rotor, rows[rotor])
    for volume, (key, equation) in rows.items():
        _executed(proof, volume, equation, key)
    key = rows[rotors[-1]][0]
    total = sp.Add(*(proof.convected(equation.rhs) for _, equation in rows.values()))
    proof.shares(total, rates, 'work', key)
    return proof.notices(proof.shares(total, set(), 'work, heat and sources', key))


def _first_law(system, volume):
    prefix = 'energy.' + volume + '.'
    for key in system.replayed.selected:
        node = system.graph.nodes[key]
        if key.startswith(prefix) and node.kind == 'balance' and isinstance(node.equation.lhs, sp.Derivative):
            return key, node.equation
    refuse('The first law of ' + volume + ' has no integrated inventory rate to compare with the rotor.', code='rotor_energy_inconsistent')


def _rotor_row(proof, rotor, row):
    """The first law of the rotor holds the power of its rotor equation, and the run integrates that equation."""
    key, first_law = row
    node = 'momentum.' + rotor + '.mechanical.power'
    power = proof.system.graph.nodes[node].equation.rhs
    supplied = {proof.quantity(name, rotor): 0 for name in (HEAT, SOURCE)}
    residual = proof.canonical(proof.resolve(first_law.rhs.xreplace(supplied), proof.kept) - proof.resolve(power, proof.kept))
    if not proof.vanishes(residual):
        refuse('The work in the first law of ' + rotor + ' differs from the power of its rotor equation by ' + proof.text(residual)
               + '. Use the deduced traction power and account for the body moment.', key, 'rotor_energy_inconsistent')
    speed = proof.speeds[rotor]
    rate = proof.system.rates.get(sp.Derivative(speed, proof.system.time))
    inertia = proof.quantity('J', rotor)
    if rate is None or not proof.vanishes(proof.full(speed * inertia * rate - power)):
        refuse('The integrated rate of ' + str(speed) + ' does not follow from the rotor equation of ' + rotor + ' with the recorded torque laws. '
               'Keep one law for each torque and integrate the speed.', node, 'rotor_energy_inconsistent')


def _executed(proof, volume, equation, key):
    """The run integrates this first law, with the same relations that the sum uses."""
    # The inventory as the run reconstructs it; a stored energy that is itself integrated keeps its own rate.
    left = equation.lhs if equation.lhs in proof.system.rates else si_magnitude(proof.system._expand(equation.lhs)).doit()
    rates = {d: proof.system.rates[d] for d in left.atoms(sp.Derivative) if d in proof.system.rates}
    if left.xreplace(rates).has(sp.Derivative) or not proof.vanishes(proof.full(left.xreplace(rates) - equation.rhs)):
        refuse('The integrated rate of the energy of ' + volume + ' could not be proved equal to its first law with the recorded relations. '
               'Integrate its inventory and keep one relation for each power and each torque.', key, 'rotor_energy_inconsistent')


class Proof:
    def __init__(self, system, rotors):
        self.system, self.rotors = system, rotors
        self.speeds = {r: self.quantity('omega', r) for r in rotors}
        self.torques = {(r, name): self.quantity(name, r) for r in rotors for name in TORQUES}
        self.kept = {*self.speeds.values(), *self.torques.values()}
        self.flows = {self.quantity('q__' + s['id'], str(i)): s['id'] for s in system.model.get('corrientes', []) for i in s['componenteIds']}
        self.carried = {}               # {marked transport q * average: that product}
        self.dummies, self.originals, self.opaque, self.absolute = {}, {}, {}, {}
        self.signs, self.links = {}, {}
        self.windings, self.supplied, self.chosen, self.unsigned, self.leftover, self.joule = None, {}, {}, None, sp.S.Zero, {}
        for premise in system.graph.domains.values():      # every declared domain is enforced during the run
            for name in ('positive', 'negative', 'nonnegative', 'nonpositive'):
                if premise.domain == name or premise.domain == 'interval' and premise.allowed.is_subset(
                        {'positive': sp.Interval.open(0, sp.oo), 'negative': sp.Interval.open(-sp.oo, 0), 'nonnegative': sp.Interval(0, sp.oo), 'nonpositive': sp.Interval(-sp.oo, 0)}[name]):
                    self.signs.setdefault(premise.quantity, name)
        self.definitions = {q: value for q, value in system.replacements.items() if q not in system.algebraic_quantities}
        self.blocked, self.freed = {}, set()
        self._stored_energies()
        self._algebraic_rows()

    def quantity(self, name, volume):
        return sp.Function(name + '__' + volume)(self.system.time)

    # --- resolution ------------------------------------------------------------------------------------------------

    def resolve(self, expression, kept):
        definitions = {q: value for q, value in self.definitions.items() if q not in kept}
        return si_magnitude(self.system._expand(expression, definitions)).doit()

    def full(self, expression):
        return self.canonical(self.resolve(expression, set()))

    def reach(self, *expressions):
        """Every quantity that the expressions depend on, through relations, algebraic rows and auxiliary states."""
        found, pending = set(), [a for e in expressions for a in self._atoms(e)]
        while pending:
            q = pending.pop()
            if q in found or q == self.system.time:
                continue
            found.add(q)
            if q in self.definitions:
                pending.extend(self._atoms(self.definitions[q]))
            elif q in self.blocked:
                pending.extend(self.blocked[q])
            elif self._auxiliary(q):
                pending.extend(self._atoms(self.system.rates[sp.Derivative(q, self.system.time)]))
        return found

    def _atoms(self, expression):
        return sp.sympify(expression).atoms(sp.Symbol, Applied)

    def _auxiliary(self, q):
        """A state that the user declared: it can hold a speed under another name, unlike a physical inventory."""
        return q in self.system.states and q in self.system.replayed.introduced.values() and q not in self.kept

    def _stored_energies(self):
        """A state with an algebraic definition through a speed (E = U + J omega^2/2, L = J omega) is that definition."""
        time, states = self.system.time, [q for q in self.system.states if q not in self.speeds.values()]
        nodes = [n.equation for n in self.system.graph.nodes.values() if isinstance(getattr(n, 'equation', None), sp.Equality)]
        for q in states:
            for equation in nodes:
                if not equation.has(q) or equation.has(sp.Derivative) or any(f.args != (time,) for f in equation.atoms(Applied)):
                    continue
                if equation.lhs == q:
                    value = equation.rhs
                elif isinstance(equation.lhs, (sp.Symbol, Applied)) and equation.lhs in self.definitions and equation.rhs != q:
                    continue                                    # the definition of another quantity
                else:
                    slope = sp.diff(equation.lhs - equation.rhs, q)
                    if slope == 0 or slope.atoms(Applied) - set(self.system.parameter_symbols):
                        continue
                    value = q - sp.expand((equation.lhs - equation.rhs) / slope)
                    if value.has(q):
                        value = sp.expand(value)
                if value.has(q) or not self.reach(value) & self.kept:
                    continue
                for other in self._atoms(value) - {q}:
                    if q in self.reach(other):                   # E = U + K and U = E - K: U is the independent one
                        self.definitions.pop(other, None)
                        self.freed.add(other)
                self.definitions[q] = value
                break

    def _algebraic_rows(self):
        """Solve each algebraic row that is linear in an unknown with a coefficient that cannot vanish; the others stay blocked."""
        unknowns = set(self.system.algebraic_quantities)
        if not unknowns:
            return
        rows = [self.system._equation(row['equationId']).equation for row in self.system.algebraic_rows]
        residuals = [self.canonical(self.resolve(row.lhs - row.rhs, self.kept)) for row in rows]
        pending, progress = list(residuals), True
        while pending and progress:
            progress = False
            for residual in pending:
                for q in sorted(unknowns, key=str):
                    z = self.dummy(q)
                    slope = sp.cancel(sp.diff(residual, z))
                    if slope == 0 or slope.has(z) or self._hidden(residual, z):
                        continue
                    value = self.number(slope)
                    if not (value is not None and value != 0 or slope.is_zero is False):
                        continue
                    solution = sp.expand(-residual.xreplace({z: sp.S.Zero}) / slope)
                    self.definitions[q] = self.original(solution)
                    unknowns.discard(q)
                    pending = [self.canonical(self.original(r).xreplace({q: self.definitions[q]})) for r in pending if r is not residual]
                    progress = True
                    break
                if progress:
                    break
        everything = set().union(*(self._atoms(self.original(r)) for r in pending)) if pending else set()
        for q in unknowns:
            self.blocked[q] = everything - {q}

    # --- material transport ----------------------------------------------------------------------------------------

    def convected(self, rhs):
        """The first law with each transport q * average of a stream marked, so only that product keeps its flow unresolved."""
        rhs = sp.expand(rhs)
        for flow, stream in self.flows.items():
            factor = rhs.coeff(flow, 1)
            averages = [q for q in factor.atoms(Applied) if q.func.__name__.startswith('energy_average_') and q.func.__name__.endswith('__' + stream)]
            transport = sp.Add(*(sign * q for q in averages for sign in [factor.coeff(q, 1)] if sign in (1, -1)))
            if transport == 0 and factor != 0:              # the row holds the recorded average itself, not its name
                average = self.quantity('energy_average_0', stream)
                if average in self.definitions:
                    transport = next((s * average for s in (1, -1) if self.vanishes(self.canonical(self.resolve(factor - s * average, set())))), sp.S.Zero)
                    if transport != 0:
                        rhs = sp.expand(rhs - flow * factor) + flow * transport
            if transport != 0:
                mark = sp.Dummy('transport', real=True)
                self.carried[mark] = flow * transport
                rhs = sp.expand(rhs - flow * transport) + mark
        return rhs

    # --- canonical form --------------------------------------------------------------------------------------------

    def dummy(self, q):
        if q not in self.dummies:
            sign = self.signs.get(q)
            for original, symbol in self.system.parameter_symbols.items():
                if symbol == q:
                    sign = sign or self.signs.get(original)
            value = self.system.parameter_values.get(q)
            if value is not None and value != 0:
                sign = 'positive' if value > 0 else 'negative'  # a datum is constant during the run
            name = q.func.__name__ if isinstance(q, Applied) else 'rate' if isinstance(q, sp.Derivative) else str(q)
            self.dummies[q] = sp.Dummy(name, real=True, **({sign: True} if sign else {}))
            self.originals[self.dummies[q]] = q
        return self.dummies[q]

    def canonical(self, expression):
        """Speeds, torques, states and data as real symbols; every function that is not arithmetic as one more symbol."""
        expression = sp.sympify(expression)
        for kind in (sp.Derivative, Applied, sp.Symbol):
            expression = expression.xreplace({q: self.dummy(q) for q in expression.atoms(kind) if q not in self.originals and q not in self.opaque})
        expression = expression.xreplace({f: sp.Rational(str(f)) for f in expression.atoms(sp.Float)})     # the decimal as typed
        return sp.expand(self._arithmetic(expression))

    def _arithmetic(self, e):
        if e.is_Rational or e.is_Symbol:
            return e
        if e.is_Add or e.is_Mul:
            return e.func(*(self._arithmetic(a) for a in e.args))
        if e.is_Pow and e.exp.is_Integer:
            return self._arithmetic(e.base) ** e.exp
        if e.is_Pow and e.exp.is_Rational and e.exp.q <= 100:
            root = sp.cancel(self._arithmetic(e.base)) ** sp.Rational(1, e.exp.q)
            return (self._generator(root) if root.is_Pow and not root.exp.is_Integer else self._arithmetic(root)) ** e.exp.p
        if e.args and all(isinstance(a, sp.Expr) for a in e.args):
            value = e.func(*(sp.cancel(self._arithmetic(a)) for a in e.args))
            return self._generator(value) if value.func == e.func else self._arithmetic(value)
        return self._generator(e)

    def _generator(self, e):
        for symbol, known in self.opaque.items():
            if known == e:
                return symbol
        symbol = sp.Dummy('g', real=True)
        self.opaque[symbol] = e
        if isinstance(e, sp.Abs):
            self.absolute[symbol] = e.args[0]
        return symbol

    def _opened(self, expression):
        while expression.free_symbols & set(self.opaque):
            expression = expression.xreplace(self.opaque)
        return expression

    def original(self, expression):
        return self._opened(expression).xreplace(self.originals)

    def text(self, expression):
        """For messages: a datum carries the name of its quantity."""
        return str(self.original(expression).xreplace({symbol: sp.Symbol(str(q).split('(')[0]) for q, symbol in self.system.parameter_symbols.items()}))

    def _symbols(self, expression):
        """Free symbols, also those inside the generators."""
        found, pending = set(), set(expression.free_symbols)
        while pending:
            s = pending.pop()
            found.add(s)
            if s in self.opaque:
                pending |= self.opaque[s].free_symbols - found
        return found

    def _hidden(self, expression, symbol):
        return any(symbol in self._symbols(self.opaque[s]) for s in expression.free_symbols if s in self.opaque)

    def number(self, expression):
        value = expression.xreplace({self.dummies[q]: sp.sympify(v) for q, v in self.system.parameter_values.items() if q in self.dummies})
        value = sp.simplify(value) if value.free_symbols else value
        return value if value.is_number and value.is_real and value.is_finite else None

    def numerator(self, expression):
        """The numerator of a rational expression, with |x|^2 = x^2."""
        while True:
            top = sp.expand(sp.fraction(sp.together(expression))[0])
            powers = {p: self.absolute[p.base] ** (p.exp - p.exp % 2) * p.base ** (p.exp % 2)
                      for p in top.atoms(sp.Pow) if p.base in self.absolute and p.exp.is_Integer and p.exp > 1}
            if not powers:
                return top
            expression = top.xreplace(powers)

    def vanishes(self, expression):
        return self.numerator(expression) == 0

    # --- shares ----------------------------------------------------------------------------------------------------

    def shares(self, total, rates, kind, key):
        """{(rotor, torque): share} proved for the sum of the first laws; `rates` stay unresolved (first the work alone)."""
        self.supplied = {}
        marks = total.free_symbols & set(self.carried)
        transport = sp.Add(*(self.carried[mark] for mark in marks))
        exchanged = total.xreplace(dict.fromkeys(marks, sp.S.Zero))
        total = exchanged + transport
        actors = {self.dummy(q) for q in self.kept}
        shares, rest, free, streams = dict.fromkeys(self.torques, sp.S.Zero), sp.S.Zero, sp.S.Zero, sp.S.Zero
        terms = [(term, False) for term in sp.Add.make_args(self.canonical(self.resolve(exchanged, self.kept | rates)))]
        terms += [(term, True) for term in sp.Add.make_args(self.canonical(self.resolve(transport, self.kept | rates | set(self.flows))))]
        for term, carried in terms:
            if not self._symbols(term) & actors:
                free, streams = (free, streams + term) if carried else (free + term, streams)
                continue
            for pair, torque in self.torques.items():
                factor = term / (self.dummy(self.speeds[pair[0]]) * self.dummy(torque))
                if not self._symbols(factor) & actors:
                    shares[pair] += factor
                    break
            else:
                rest += term
        self._explained(free, rates, kind, key)
        self._explained(streams, rates | set(self.flows), kind, key)
        if rest != 0:
            for pair, extra in self._attribute(rest, kind, key).items():
                if pair[1] == ELECTRIC:
                    self.supplied[pair[0], 'motor_torque'] = extra
                else:
                    shares[pair] += extra
        for pair, times in self.supplied.items():               # V I already holds the shaft power of its motor
            others = self.number(sp.cancel(shares[pair]))
            if self.number(times) != 1 or others is None or others != 0:
                refuse('The ' + kind + ' of the first laws hold ' + self.text(times) + ' times the electric supply V I of the motor of ' + pair[0] + ' and ' + self.text(shares[pair])
                       + ' times its shaft power besides. The supply must enter once, and the shaft power that it holds must leave the winding. '
                       'Check the sign and the factor of the first law of the winding.', key)
            shares[pair] = sp.S.One
        if not rates:
            self._supplies(total, shares, kind, key)
        result = {}
        for pair, share in shares.items():
            value = self.number(TORQUES[pair[1]] * sp.cancel(share))
            if value is None:
                refuse('The share of the ' + LABELS[pair[1]] + ' of ' + pair[0] + ' in the ' + kind + ' of the first laws is ' + self.text(share)
                       + ', which must be a constant.' + ASK, key)
            result[pair] = float(value)
        for pair, value in result.items():
            top, reason = self._limit(pair, result)
            if value < -1e-12 or value > top + 1e-12:
                refuse('The ' + kind + ' of the ' + LABELS[pair[1]] + ' of ' + pair[0] + ' does not balance between the volumes: the share that crosses the outer boundary is '
                       + format(value, '.12g') + ' and must be ' + ('at least 0' if top == sp.oo else 'between 0 and ' + format(float(top), '.12g')) + reason
                       + '. Check the sign and the factor of the interface relations.', key)
        return result

    def _explained(self, free, rates, kind, key):
        """The terms without a visible speed or torque: each quantity must be known, and known to hold none."""
        for symbol in sorted(self._symbols(free) - set(self.opaque), key=str):
            q = self.originals[symbol]
            if q in rates or isinstance(q, sp.Symbol) or q in self.freed and q in {self.quantity('U', r) for r in self.rotors}:
                continue
            if isinstance(q, sp.Derivative) or q not in {*self.system.states, *self.system.algebraic_quantities, *self.system.closure_quantities}:
                refuse('The ' + kind + ' of the first laws keep ' + str(q) + ' without a recorded relation, so its power cannot be compared with the rotors.' + ASK, key)
            if q in self.blocked and self._is_power(q):
                refuse('The ' + kind + ' of the first laws keep ' + str(q) + ', a power that its algebraic row does not determine in closed form.' + ASK, key)
            if (q in self.blocked or self._auxiliary(q)) and self.reach(q) & self.kept:
                refuse('The ' + kind + ' of the first laws keep ' + str(q) + ', which depends on a rotor and could not be resolved into its torques.' + ASK, key)

    def _is_power(self, q):
        unit = self.system.replayed.units.get(q)
        return unit is None or interpretar(unit)['dimension'] == interpretar('W')['dimension']

    def _attribute(self, rest, kind, key):
        """Constant k with rest = sum k omega tau, both sides with every law applied, as an identity of rational functions.

        The rotors whose speeds the term shows are tried first: -omega_b tau_a is a power of rotor b, whatever tau_a is
        proportional to. Every solution is an identity; if it is not unique the shares are not defined.
        """
        target = self.full(self.original(rest))
        columns = {pair: self.full(self.speeds[pair[0]] * torque) for pair, torque in self.torques.items()}
        columns = {pair: column for pair, column in columns.items() if not self.vanishes(column)}
        shown = {r for r, q in self.speeds.items() if self.dummy(q) in self._symbols(rest)}
        solution = self._combine(target, {pair: column for pair, column in columns.items() if pair[0] in shown}) or self._combine(target, columns)
        if not solution:
            motors = {pair: columns[pair] for pair in self._windings()}
            solution = self._with_windings(target, motors) or self._with_windings(target, columns) or solution
        if not solution:
            refuse('The ' + kind + ' of the first laws keep ' + self.text(rest) + ', which is not proved to be a constant multiple of speed times contact torque '
                   'on its whole domain' + ('' if solution is None else ' (two torques have proportional laws, so the split is not unique)') + '.' + (self._current_advice(rest) or ASK)
                   + (' The electric supply of the motor would explain it if ' + self.unsigned + ' cannot be negative: declare the domain of the resistance.' if self.unsigned else ''), key)
        return solution

    def _combine(self, target, columns):
        """{pair: k}, or None without a solution, or {} when the solution is not unique."""
        unknown = {pair: sp.Dummy('k') for pair in columns}
        residual = self.numerator(target - sp.Add(*(unknown[pair] * column for pair, column in columns.items())))
        generators = sorted(residual.free_symbols - set(unknown.values()), key=str)
        equations = sp.Poly(residual, *generators).coeffs() if generators else [residual]
        solution = next(iter(sp.linsolve(equations, *unknown.values())), None) if unknown else None
        if solution is None:
            return None
        return {} if any(value.free_symbols for value in solution) else dict(zip(columns, solution))

    # --- electric motors -------------------------------------------------------------------------------------------

    def _windings(self):
        """{motor pair: [(V I, c, voltage, current)]} for each external motor with V I = omega tau + c tau^2, c free of them and >= 0.

        Several pairs fit when the resistance has several parts: the voltage of the source and that of the terminals.
        """
        if self.windings is None:
            self.windings = {}
            units = lambda unit: sorted((q for q, u in self.system.replayed.units.items() if u is not None
                                         and interpretar(u)['dimension'] == interpretar(unit)['dimension']), key=str)
            volts, amperes = units('V'), units('A')
            for rotor in self.rotors if volts and amperes else ():
                pair = rotor, 'motor_torque'
                torque = self.full(self.torques[pair])
                if self.vanishes(torque) or self._drive(pair)[0]:
                    continue
                shaft = self.full(self.speeds[rotor] * self.torques[pair])
                for voltage, current in ((v, i) for v in volts for i in amperes):
                    supply = self.full(voltage * current)
                    loss = sp.cancel(sp.together((supply - shaft) / torque**2))
                    if self._moving(loss):
                        continue
                    if self.vanishes(loss):
                        continue
                    if self._declared_loss(loss):
                        self.windings.setdefault(pair, []).append((supply, loss, voltage, current))
                    else:
                        self.unsigned = self.text(loss)
        return self.windings

    def _electric(self):
        """{motor pair: (data and quantities of its supply, torque law follows them)} for every motor with a recorded current.

        They are the quantities with an electric unit that its torque depends on. A current belongs to the motor when its
        relation holds the torque, or shares a datum with it: a motor constant, or a torque datum in I = tau/k. The
        quantities of each voltage that shares one of them are added. No voltage needs to be recorded.
        """
        found = {}
        dimension = lambda q: self._units_of(q) or {}
        electric = lambda q: 'I' in dimension(q)
        currents, volts = ([q for q in self._quantities() if dimension(q) == interpretar(u)['dimension']] for u in ('A', 'V'))
        data = set(self.system.parameter_values)
        for rotor in self.rotors if currents else ():
            pair = rotor, 'motor_torque'
            torque = self.reach(self.torques[pair])
            law = {q for q in torque if electric(q)}
            for q in currents:
                reached = self.reach(q)
                if self.torques[pair] in reached or reached & torque & data:
                    law |= {p for p in reached if electric(p)}
            if not law:
                continue
            for q in volts:
                reached = {p for p in self.reach(q) if electric(p)}
                if reached & law:
                    law |= reached
            found[pair] = law
        return found

    def _quantities(self):
        return sorted((q for q, u in self.system.replayed.units.items() if u is not None), key=str)

    def _units_of(self, q):
        """Dimension of a quantity or of the datum that is bound to it."""
        q = next((o for o, symbol in self.system.parameter_symbols.items() if symbol == q), q)
        unit = self.system.replayed.units.get(q)
        return None if unit is None else interpretar(unit)['dimension']

    def _supplies(self, total, shares, kind, key):
        """What V I and the shares leave in the first laws holds nothing of an electric supply."""
        electric = self._electric()
        self.leftover, self.joule = sp.S.Zero, {}
        if not electric:
            return
        rest = self.full(total)
        for pair, share in shares.items():
            rest -= self.chosen[pair][0] if pair in self.supplied else share * self.full(self.speeds[pair[0]] * self.torques[pair])
        rest = self._reduced(rest)
        for pair, quantities in electric.items():
            if pair in self.supplied or not self._holds(rest, quantities):
                continue
            # At constant current no term with the heat moves, so the supply was not needed to explain the powers.
            for choice in self._windings().get(pair, ()) if shares[pair] == 1 else ():
                other = self._reduced(rest - choice[0] + self.full(self.speeds[pair[0]] * self.torques[pair]))
                if not self._holds(other, quantities):
                    rest, self.supplied[pair], self.chosen[pair] = other, sp.S.One, choice
                    break
        for pair, quantities in electric.items():
            held = self._holds(rest, quantities)
            heat = self._joule(rest, quantities) if held and self.number(sp.cancel(shares[pair])) == 1 else None
            if heat:                                            # its supply is not modelled: admitted, never certified
                self.joule[pair] = heat
                rest = self._reduced(rest - sum(self.full(r * i**2) for r, i in heat))
                continue
            if held:
                refuse('The ' + kind + ' of the first laws keep ' + self.text(rest) + ' besides the recorded powers of the motor of ' + pair[0] + '. It holds '
                       + ', '.join(held) + ' of its supply, so the heat of the winding is not the electric supply less the shaft power. '
                       'Give the winding the supply V I once and take the shaft power from it.'
                       + (' The electric supply would explain it if ' + self.unsigned + ' cannot be negative: declare the domain of the resistance.' if self.unsigned else ''), key)
        self.leftover = rest

    def _current_advice(self, rest):
        """What helps when a torque is a datum and the current is recorded from the torque, I = tau/k."""
        ampere, data = interpretar('A')['dimension'], set(self.system.parameter_values)
        currents = [q for q in self._quantities() if self._units_of(q) == ampere]
        for (rotor, name), torque in self.torques.items():
            reached = self.reach(torque)
            if name != 'motor_torque' or self.dummy(torque) not in self._symbols(rest) or not reached & data or reached & set(currents):
                continue
            current = next((q for q in currents if torque in self.reach(q)), None)
            if current is not None:
                return (f' The torque of the motor of {rotor} is given by data, and its current {current} is recorded from that torque. '
                        'Write the current from the torque datum itself, I = T0/k, so that the heat R I^2 can be compared with the electric supply.')
        return ''

    def _joule(self, rest, quantities):
        """[(R, I)]: recorded resistances, each once and not negative, whose heats R I^2 at a current of the motor explain the rest.

        Without V I in the first laws nothing shows which resistance belongs to the motor, its winding or its driver.
        """
        ohm, ampere = (interpretar(unit)['dimension'] for unit in ('ohm', 'A'))
        heats = []
        for current in sorted((q for q in quantities if self._units_of(q) == ampere), key=str):
            for resistance in (q for q in self._quantities() if self._units_of(q) == ohm):
                value = self.full(resistance * current**2)
                if not self.vanishes(value) and not any(self.vanishes(value - other) for _, other in heats):
                    heats.append(((resistance, current), value))
        for size in range(1, min(len(heats), 3) + 1):
            for chosen in combinations(heats, size):
                if self._holds(self._reduced(rest - sum(value for _, value in chosen)), quantities):
                    continue
                negative = next((r for (r, _), _ in chosen if not self._declared_loss(self.full(r)) and self.full(r).is_nonnegative is not True), None)
                if negative is None:
                    return [pair for pair, _ in chosen]
                self.unsigned = str(negative)
        return None

    def _reduced(self, expression):
        return sp.S.Zero if self.vanishes(expression) else sp.expand(sp.cancel(sp.together(expression)))

    def _holds(self, expression, quantities):
        """Names of the quantities that the value of the expression depends on."""
        held = set()
        for symbol in expression.free_symbols:
            if not self.vanishes(sp.diff(expression, symbol)):
                held |= {self.originals[s] for s in self._symbols(symbol) if s in self.originals and self.originals[s] in quantities}
        names = {symbol: q for q, symbol in self.system.parameter_symbols.items()}
        return sorted(str(names.get(q, q)) for q in held)

    def _declared_loss(self, loss):
        """c >= 0 from the declared domains alone: they are enforced in every run, also when a template gets other data."""
        signs = dict(self.signs)
        for original, symbol in self.system.parameter_symbols.items():
            if original in self.signs:
                signs[symbol] = self.signs[original]
        real = {s: sp.Dummy(real=True, **{signs[q]: True for q in [self.originals[s]] if q in signs}) for s in self._symbols(loss) if s in self.originals}
        above, below = sp.fraction(sp.together(self._opened(loss).xreplace(real)))
        return (above * below).is_nonnegative is True

    def _moving(self, expression):
        """Whether it holds a speed, a contact torque or anything else that changes with them."""
        return any(self.reach(self.originals[s]) & self.kept or self.originals[s] in self.kept for s in self._symbols(expression) if s in self.originals)

    def _with_windings(self, target, columns):
        """As `_combine`, with V I of each electric motor as one more column and up to terms free of every speed and torque.

        V I of a motor at a constant voltage has a part that no speed multiplies, V^2/R, and the caller has already
        put such terms aside. So the identity is proved for the derivatives with respect to every moving symbol.
        """
        motors = self._windings()
        for choice in product(*motors.values()) if motors else ():
            found = self._combine_moving(target, {**columns, **{(rotor, ELECTRIC): value[0] for (rotor, _), value in zip(motors, choice)}})
            if found:
                self.chosen = dict(zip(motors, choice))
                return found
        return None

    def _combine_moving(self, target, columns):
        unknown = {pair: sp.Dummy('k') for pair in columns}
        residual = target - sp.Add(*(unknown[pair] * column for pair, column in columns.items()))
        equations = []
        for symbol in sorted((s for s in residual.free_symbols - set(unknown.values()) if self._moving(s)), key=str):
            slope = self.numerator(sp.diff(residual, symbol))   # a function of a speed is one more independent symbol
            generators = sorted(slope.free_symbols - set(unknown.values()), key=str)
            equations += sp.Poly(slope, *generators).coeffs() if generators else [slope]
        solution = next(iter(sp.linsolve(equations, *unknown.values())), None) if equations else None
        if solution is None or any(value.free_symbols for value in solution):
            return None
        return {pair: value for pair, value in zip(columns, solution) if value != 0}

    # --- couplings -------------------------------------------------------------------------------------------------

    def _links(self, pair):
        """(coupled, delivered, received) for a torque that a rotor receives.

        `delivered` and `received` are the torques of other rotors that are the same coupling: one law names the other
        torque, or the laws are equal or opposite. Any other shared torque, speed, datum or state only sets `coupled`.
        """
        if pair not in self.links:
            rotor, torque = pair[0], self.torques[pair]
            own, reached, law = {self.speeds[rotor], torque}, self.reach(torque), self.full(torque)
            foreign = {q for (r, _), q in self.torques.items() if r != rotor} | {q for r, q in self.speeds.items() if r != rotor}
            coupled, named, similar = bool(reached & foreign), [], []
            for other, q in self.torques.items():
                if other[0] == rotor:
                    continue
                theirs, value = self.reach(q), self.full(q)
                if q in reached or torque in theirs:
                    named.append(other)
                elif not self.vanishes(law) and (self.vanishes(law - value) or self.vanishes(law + value)):
                    similar.append(other)
                elif (theirs & reached) - own:
                    coupled = True                               # a datum or a state feeds both torques
            delivered = [p for p in named if p[1] in DELIVERED] or [p for p in similar if p[1] in DELIVERED]
            received = [p for p in named + similar if p[1] not in DELIVERED]
            self.links[pair] = coupled or bool(named or similar), delivered, received
        return self.links[pair]

    def _drive(self, pair):
        """(coupled, torques of other rotors that drive this one). External only if shown independent of every other rotor.

        A received torque is the other side of the coupling only if nothing else drives it: the motor of a rotor may
        have the same constant torque as the clutch that it feeds.
        """
        coupled, delivered, received = self._links(pair)
        return coupled, delivered or [p for p in received if not self._links(p)[1] and self._links(p)[2] == [pair]]

    def _limit(self, pair, shares):
        if pair[1] in DELIVERED:
            return 1, ''
        coupled, drivers = self._drive(pair)
        if not coupled:
            return (sp.oo if pair[1] == 'motor_torque' else 1), ''      # the losses of a motor may enter the model
        if drivers:
            top = min(1., *(shares[driver] for driver in drivers))
            return top, ' because ' + ' and '.join('the ' + LABELS[name] + ' of ' + other for other, name in drivers) + ' drives it inside the model'
        return 1, ' because its law is not independent of the other rotors'

    def notices(self, shares):
        """Silent only for the external torques of a single rotor and for contacts whose two sides are modelled."""
        notices = []
        for pair, share in shares.items():
            (rotor, name), percent = pair, format(100 * share, '.4g') + ' %'
            coupled = name not in DELIVERED and self._drive(pair)[0]
            external = not coupled and name not in DELIVERED
            usual = abs(share - external) < 1e-12 and not (external and len(self.rotors) > 1)
            power = self.resolve(self.system.graph.nodes['momentum.' + rotor + '.mechanical.power'].equation.rhs, self.kept)
            zero = self.number(self.full(self.torques[pair])) == 0
            if pair in self.joule:
                notices.append({'code': 'rotor_contact_power', 'ownerId': rotor, 'torque': name, 'share': share, 'message':
                                'The first laws hold the electric heat ' + ' + '.join(str(r) + '*' + str(i) + '**2' for r, i in self.joule[pair]) + ' at the current of the motor of ' + rotor
                                + ', and not its electric supply. It is not compared with the shaft power, so the heat of the winding is not certified.'
                                + ''.join(' No domain declares that ' + str(r) + ' is not negative.' for r, _ in self.joule[pair] if not self._declared_loss(self.full(r)))})
            if pair in self.supplied:
                _, loss, voltage, current = self.chosen[pair]
                notices.append({'code': 'rotor_contact_power', 'ownerId': rotor, 'torque': name, 'share': share, 'message':
                                'The electric supply of the motor of ' + rotor + ', ' + str(voltage) + ' times ' + str(current) + ', delivers its shaft power and the winding heat '
                                + self.text(loss) + ' times the square of its torque. Both enter the model from outside.'
                                + (' The first laws also hold ' + self.text(self.leftover) + ', which depends neither on a rotor nor on this supply. It is not compared with anything, '
                                   'so the net heat of the winding is not certified.' if self.leftover != 0 else '')})
                continue
            if usual or zero or abs(share) < 1e-12 and not power.has(self.torques[pair]):
                continue
            if name in DELIVERED:
                text = percent + ' of the power of the ' + LABELS[name] + ' of ' + rotor + ' leaves the model: no volume receives it. If its other side is modelled, an interface relation is missing.'
            elif coupled:
                text = (percent + ' of the power of the ' + LABELS[name] + ' of ' + rotor + ' comes from outside the model, and its law is not independent of another rotor. '
                        'Check that it is an external supply and not a coupling without its interface relation.')
            elif share < 1 - 1e-12:
                text = percent + ' of the power of the ' + LABELS[name] + ' of ' + rotor + ' comes from outside the model: the modelled volumes supply the rest. Check that one of them drives the rotor.'
            elif share > 1 + 1e-12:
                text = ('The model receives ' + percent + ' of the shaft power of the motor of ' + rotor + ' from outside. The part above 100 % enters other volumes: '
                        'a loss of the motor gives this result, and so does a wrong sign or factor.')
            else:
                text = percent + ' of the power of the ' + LABELS[name] + ' of ' + rotor + ' comes from outside the model: its torque law is independent of the other rotors.'
            notices.append({'code': 'rotor_contact_power', 'ownerId': rotor, 'torque': name, 'share': share, 'message': text})
        return notices
