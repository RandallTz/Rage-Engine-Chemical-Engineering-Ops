"""What the run reads for a thermodynamic quantity of a reaction region must be the executed phase.

`DerivedSystem.replacements` is the only map from a quantity to the expression that takes its place, in a published
reconstruction and in every law that reads it. A declared relation, a selected row of any shape (`f = mu_1`, `2 S = ...`, an
isolated, substituted or fundamental row), a name of the author, a datum and a recorded zero all end there. So one check of
that map, after the last route has written to it, covers every shape of row and every kind of region:

- each entry of a protected quantity is evaluated at states of the executed phase, through the replacements that the run would
  use, and compared with the value of the provider;
- an entry that holds a quantity outside the state is refused, because nothing can compare it.

The quantities of the state (T, P, V, n and the protected ones) keep the value of the phase inside an entry: T, P, V and n
are data, closure outputs or checked coordinates, and each protected entry is compared by itself."""
import math

import numpy as np
import sympy as sp
from sympy.core.function import AppliedUndef

from core.mathematics.constants import si_magnitude
from core.reactions import chemical_equilibrium as chemistry
from .derived_graph import LoweringError

TOLERANCE = 1e-9
FRACTIONS = (.21, .52, .83)      # of the recorded temperature interval
RIGID_PRESSURES = (5e4, 1.7e5, 4.1e5)      # Pa; a rigid region has no pressure datum, and an identity of the phase holds at any


def phase_properties(provider, T, P, n):
    """(H, V) of the provider's phase at (T, P, n), with the formation reference of its chemical potentials."""
    from core.termodinamica import derived_bridge as bridge
    from core.termodinamica.eos_closure import EOSPhase
    n = np.asarray(n, dtype=float)
    if isinstance(provider, EOSPhase):
        state = provider.sistema.phase(provider.tipo, T, P, n)
        return float(state['H'] + n @ provider.Hf), float(state['V'])
    if isinstance(provider, chemistry.PackagePhase):
        H, V, _, _ = bridge._phase_props(provider.sistema, 'vapor' if provider.tipo == 'vapor' else 'liquid', T, P, n, provider.Hf)
        return float(H), float(V)
    molar = np.array([e.h_ig(T) for e in provider.especies]) + provider.Hf
    return float(np.dot(molar, n)), float(sum(n) * chemistry.R * T / P)


class PhaseStates:
    """Three states of the executed phase, as {quantity: value}, for one reaction region."""

    def __init__(self, block, system, mu, amounts, equation_id=None):
        from core import mezclas
        from core.solvers import Detencion
        from core.termodinamica.derived_bridge import DerivedThermoError
        self.block, self.system, self.mu, self.amounts = block, system, mu, amounts
        closure, provider, owner = block.closure, block.provider, block.owner
        q = lambda name: sp.Function(name + '__' + owner)(system.time)
        self.q, self.potential = q, sp.Function('G_package__' + owner)
        self.temperature, self.pressure = (system._quantity(block.declaration[f]) for f in ('temperatureId', 'pressureId'))
        self.gibbs = self.potential(self.temperature, self.pressure, *amounts)
        # {standard potential or activity coefficient: (species, is a coefficient)}
        self.standard = {f: (i, False) for f, i in block.phase.standard.items()} if block.eos else {}
        for key, value in block.standard_functions.items():
            i = mu.index(system.graph.nodes[key].equation.lhs)
            self.standard.update({f: (i, bool(k)) for k, f in enumerate(value if isinstance(value, tuple) else (value,)) if f is not None})
        low, high = block.temperature_box() if closure is not None else [float(block.temperature)] * 2
        self.potentials = [sp.Dummy('standard' + str(i)) for i in range(len(mu))]
        self.points = []
        for k, fraction in enumerate(FRACTIONS):
            T, n = low + fraction * (high - low), [.4 + ((3 * i + 2 * k) % 5) * .31 + .07 * i for i in range(len(amounts))]
            P = RIGID_PRESSURES[k] if block.rigid else float(block.pressure)
            try:
                potential = np.asarray(provider.mu(T, P, n), dtype=float)
                pure = np.asarray(provider.mu_standard(T, P), dtype=float)
                H, V = phase_properties(provider, T, P, n)
            except (Detencion, LoweringError, DerivedThermoError, chemistry.ChemicalEquilibriumError, mezclas.FueraDeAlcance, ValueError) as error:
                raise LoweringError('package_relation_unsupported', 'Volume ' + owner + ': the relations recorded for U, S, G or a chemical potential cannot be compared '
                                    'with the package at ' + repr(T) + ' K: ' + str(error) + (' Narrow the recorded temperature interval.' if closure is not None else ''),
                                    equation_id) from error
            G = float(np.dot(potential, n)); U, entropy = H - P * V, (H - G) / T
            N = sum(n)
            state = {self.temperature: T, self.pressure: P, q('V'): V, q('H'): H, q('U'): U, q('G'): G, q('S'): entropy, **dict(zip(amounts, n)), **dict(zip(mu, potential))}
            if closure is not None:
                state.update({f: v for f, v in closure.phase_state(N, H, U, V, n).items() if f not in state})
            for f, (i, coefficient) in self.standard.items():
                state[f] = math.exp((potential[i] - pure[i]) / (chemistry.R * T)) * N / n[i] if coefficient else pure[i]
            state.update(zip(self.potentials, pure))
            state = {f: sp.Float(float(v), 30) for f, v in state.items()}
            state[self.gibbs] = state[q('G')]
            state[self.gibbs.xreplace({f: v for f, v in state.items() if f in (self.temperature, self.pressure, *amounts)})] = state[q('G')]
            self.points.append(state)

    def text(self, state):
        return 'at T = %.6g K and P = %.6g Pa.' % (float(state[self.temperature]), float(state[self.pressure]))


class Replacements:
    """The comparison of `system.replacements` with those states."""

    def __init__(self, block, system, mu, amounts):
        self.system, self.block, self.owner = system, block, block.owner
        self.phase = PhaseStates(block, system, mu, amounts)
        q, points, gibbs = self.phase.q, self.phase.points, self.phase.gibbs
        phase_mu = [sp.Function(f.func.__name__.replace('mu_', 'mu_phase_', 1))(system.time) for f in mu]
        partial = lambda variable: sp.Derivative(gibbs, variable, evaluate=False)
        # At prescribed T and P the recorded volume is that of the vessel, so an entry that reads it takes the recorded value.
        self.vessel = {q('V'), sp.Symbol('V__' + self.owner, positive=True)} if block.closure is None else set()
        coordinates = self._coordinates()
        for state in points:
            state.update(zip(phase_mu, [state[f] for f in mu]))
            state.update({partial(self.phase.temperature): -state[q('S')], partial(self.phase.pressure): state[q('V')], **{partial(n): state[f] for n, f in zip(amounts, mu)}})
            state.update({f: sp.N(value.xreplace(state), 30) for f, value in coordinates.items()})
            for f in self.vessel:
                state.pop(f, None)
        self.known = set(points[0])
        self.closed, self.open = {}, []
        self.data = {**system.parameter_values, **{s: sp.Float(float(v), 30) for s, v in (block.closure.constants if block.closure is not None else {}).items()}}
        self.means = {q('u_mean'): lambda state, mass, volume: state[q('U')] / mass, q('rho_mean_mixture'): lambda state, mass, volume: mass / volume}
        self.masses = [sp.Function('m__' + self.owner + '__' + f.func.__name__.split('__')[0].removeprefix('mu_'))(system.time) for f in mu]
        self.protected = {q('U'), q('H'), q('S'), q('G'), gibbs, *mu, *phase_mu, *self.phase.standard, *self.means}
        self.functions = {f.func for f in self.protected}
        self.variables = set()      # of the deductions of standard potentials: no datum gives them a value
        self._temperature_functions()

    def _temperature_functions(self):
        """A standard potential deduced as a function g(theta), theta = T/T_ref: g has the value of the provider at every
        recorded argument that is theta at the state. The free variable of the deduction takes that same value."""
        deduced = {f.func: (i, f.args[0]) for f, (i, _) in self.phase.standard.items() if f.args != (self.system.time,)}
        if not deduced:
            return
        read = set().union(*(sp.sympify(e).atoms(AppliedUndef) for item in self.system.replacements.items() for e in item))
        for f in sorted((f for f in read if f.func in deduced and len(f.args) == 1), key=sp.srepr):
            i, theta = deduced[f.func]
            argument = self._explicit(f.args[0])
            for state in self.phase.points:
                expected = sp.N(theta.xreplace({s: state[q] for q, s in self.block.T_local.items()}), 30)
                if argument.is_Symbol and argument not in state and argument not in self.data:
                    state[argument] = expected
                    self.variables.add(argument)
                value = self._value(argument, state)
                if value.is_number and abs(value - expected) <= TOLERANCE * abs(expected):
                    state[f] = state[self.phase.potentials[i]]
        self.known = set.intersection(*(set(state) for state in self.phase.points))

    def _coordinates(self):
        """The conserved coordinates and extents as functions of the amounts, from n = n_ref + N xi."""
        amounts, unknowns = self.block.amounts, [*self.system.states, *self.system.algebraic_quantities]
        unknowns = [u for u in unknowns if any(a.has(u) for a in amounts)]
        dummies = {u: sp.Dummy() for u in unknowns}
        try:
            solution = sp.linsolve([a.xreplace(dummies) - n for a, n in zip(amounts, self.phase.amounts)], *dummies.values())
        except (ValueError, sp.PolynomialError):      # not linear: an entry in these coordinates is refused as unknown
            return {}
        values = next(iter(solution), ())
        return {} if len(values) != len(unknowns) or any(v.free_symbols & set(dummies.values()) for v in values) else dict(zip(unknowns, values))

    def _close(self, quantity):
        """The entry of a quantity with every quantity outside the state replaced, as the run replaces it."""
        if quantity not in self.closed:
            if quantity in self.open:
                return quantity      # a cycle: the quantity stays, and the entry is refused
            self.open.append(quantity)
            self.closed[quantity] = self._replace(self.system.replacements[quantity])
            self.open.pop()
        return self.closed[quantity]

    def _replace(self, expression):
        expression = sp.sympify(expression)
        # g(T/T_ref) of the state is one quantity: its argument keeps the recorded form that names it.
        held = {f: sp.Dummy() for f in expression.atoms(AppliedUndef) if f in self.known and f.args != (self.system.time,)}
        expression = expression.xreplace(held)
        inner = {f for f in expression.atoms(sp.Symbol, AppliedUndef, sp.Derivative) if f in self.system.replacements and f not in self.known}
        # Closed first, then inserted: a partial derivative must see the whole body of its function.
        expression = expression.xreplace({f: self._close(f) for f in inner}) if inner else expression
        return expression.xreplace({v: f for f, v in held.items()})

    def _value(self, expression, state):
        return sp.N(expression.xreplace(state).xreplace(self.data).xreplace(state), 30)

    def _explicit(self, expression):
        value = self._replace(si_magnitude(sp.sympify(expression)))
        if value.has(sp.Derivative):
            held = {d: sp.Dummy() for d in value.atoms(sp.Derivative) if d in self.known}
            value = value.xreplace(held).doit().xreplace({v: d for d, v in held.items()})
        return si_magnitude(value)

    def _expected(self, quantity, state):
        if quantity not in self.means:
            return state[quantity]
        mass = sum(self._value(self._explicit(m), state) for m in self.masses)
        return self.means[quantity](state, mass, self._value(self._explicit(self.phase.q('V')), state))

    def _source(self, quantity):
        """(equation id, the words that name the entry)."""
        system = self.system
        for row in system.selection['reconstructions']:
            if system._quantity(row['quantityId']) == quantity:
                return row['equationId'], 'the recorded row ' + row['equationId'] + ', selected as its reconstruction,'
        if quantity in system.parameter_symbols:
            return None, 'the bound datum'
        for key, node in system.graph.nodes.items():
            if node.rule == 'declared_relation' and isinstance(node.equation, sp.Equality) and node.equation.lhs == quantity:
                return key, 'the recorded relation ' + key
        return None, 'the recorded domain'

    def _reject(self, code, quantity, problem):
        key, words = self._source(quantity)
        error = LoweringError(code, 'Volume ' + self.owner + ': the run would read ' + str(quantity) + ' from ' + words.rstrip(',') + ', which ' + problem, key)
        if key is None:
            error.diagnostics[0]['path'] = 'motores.derivedExecution.parameters'
        raise error

    def check(self):
        energy = self.block.closure.energy if self.block.closure is not None else None
        for f in [*self.system.states, *self.system.algebraic_quantities]:
            if f in self.protected and f != energy:
                raise LoweringError('package_relation_unsupported', 'Volume ' + self.owner + ': ' + str(f) + ' is a state function of the executed phase; '
                                    'it cannot be an independent state or unknown of the run.')
        for quantity in list(self.system.replacements):
            # Also a derivative of a protected quantity, or the quantity at other arguments.
            if any(f.func in self.functions for f in quantity.atoms(AppliedUndef)):
                self._check(quantity)
        # The Helmholtz proof expands the declared relation of each author's name (mixture co-volume, residual energy): the run must read the same.
        for name, body in (self.block.phase.definitions if self.block.eos else {}).items():
            entry = self.system.replacements.get(name)
            if entry is not None and entry != body and not self._same(entry, body):
                self._reject('package_relation_mismatch', name, 'is not the relation declared for that name and proved against the executed ' + self.block._provider_text() + '.')

    def _same(self, left, right):
        left, right = self._explicit(left), self._explicit(right)
        for state in self.phase.points:
            a, b = self._value(left, state), self._value(right, state)
            if not all(v.is_number and v.is_finite and v.is_real for v in (a, b)) or abs(a - b) > TOLERANCE * max(abs(a), abs(b)):
                return False
        return True

    def _check(self, quantity):
        unsupported = ('contains a quantity outside the state of the region (T, P, V, the amounts, U, H, S, G and the chemical potentials), so it cannot be compared '
                       'with the executed phase. Undo that selection or state it in those quantities.')
        if quantity not in self.known and quantity not in self.means:
            self._reject('package_relation_unsupported', quantity, 'cannot be compared with the executed phase: only the quantity itself can, not a derivative of it or its '
                         'value at another state.')
        entry = self._explicit(self.system.replacements[quantity])
        if quantity.args and quantity.args[0] in self.variables:
            unknown = {f for f in entry.atoms(AppliedUndef) if f not in self.known}
            if unknown and all(f.args and f.args[0] in self.variables for f in unknown):
                return      # g = h - T s inside the deduction: h and s have no value in the run, so nothing can read a number from it
        for state in self.phase.points:
            terms = [self._value(term, state) for term in sp.Add.make_args(entry)]
            expected = self._expected(quantity, state)
            if not all(t.is_number and t.is_finite and t.is_real for t in (*terms, expected)):
                self._reject('package_relation_unsupported', quantity, unsupported)
            if abs(sum(terms) - expected) <= TOLERANCE * max(abs(expected), *(abs(t) for t in terms)):
                continue
            volume = self.phase.q('V')
            if self.vessel and volume in self.system.parameter_symbols and entry.has(self.system.parameter_symbols[volume]):
                self._reject('package_relation_volume_mismatch', quantity, 'reads V. This region binds V to the volume of the vessel, not to the volume of the reacting phase. '
                             'Write the relation without V, or record V as the volume of the phase.')
            self._reject('package_relation_mismatch', quantity, 'is false for the executed ' + self.block._provider_text() + ' ' + self.phase.text(state))
