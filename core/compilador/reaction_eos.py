"""Equilibrium region at fixed U and V whose phase is closed by the Peng-Robinson package (F5, 29 December 2026).

Three parts of the coupling that differ from an ideal-gas or incompressible phase:

- `RecordedPhase` proves the recorded rows. The Model records the residual Helmholtz energy A_res(T, V, n) and the
  relations mu_i = mu_i0(T) + R T ln(n_i R T/(V P0)) + dA_res/dn_i and P = n R T/V - dA_res/dV, whose partial
  derivatives are taken by the operation `state_derivative`. Every row is evaluated with 50 digits at generic states
  of the executed package, so a wrong parameter, mixing rule, sign or gas constant is refused at its own row.
  U, H, S and G are those of the package too: a recorded relation for one of them is proved, never taken as its
  definition, and a relation that fixes a standard potential mu_i0(T) is refused.
- `certify_at_volume` proves, over the declared extent box times the recorded temperature interval, that every state
  is one locally stable phase inside the pressure window of the package and that the extent Jacobian at fixed U and V
      J = (dg/dn|_{T,V}) N + R T^2 (dg/dT|_V)(dg/dT|_V)^T / C_v
  is nonsingular. The enclosures are those of core/reactions/helmholtz_bounds.py.
- `positive_at_volume` discharges the recorded domain premises (arguments of logarithms and roots, denominators)
  for every T > 0, n_i > 0 and V > sum b_i n_i, which each certified leaf and each executed state satisfy.

The shared operations do not yet hold the Helmholtz differential dA = -S dT - P dV + sum mu_i dn_i, so mu_i = dA/dn_i
and P = -dA/dV enter as declared relations, not as consequences of the fundamental relation."""
from itertools import product

import mpmath
import sympy as sp
from sympy.core.function import AppliedUndef

from core.mathematics.constants import si_magnitude
from core.mathematics.numeric_lowering import lambdify_checked
from core.reactions import chemical_equilibrium as chemistry
from core.reactions import helmholtz_bounds as helmholtz
from core.termodinamica import cubic_eos
from core.termodinamica.eos_package import P_BOUNDS
from .derived_closure import introduced_definitions
from .derived_graph import LoweringError
from .reaction_extent import add, divide, multiply, nonsingular, pair, reject, scalar, square

CONSEQUENCES = ('state_derivative', 'substitute', 'multiply', 'divide', 'expand', 'factor', 'isolate', 'combine')
DIGITS, TOLERANCE = 50, 1e-12


class RecordedPhase:
    """The rows of one region that define its Helmholtz energy, chemical potentials and pressure."""

    def __init__(self, system, owner, provider, amounts, mu, located):
        self.system, self.owner, self.provider, self.mu, self.located = system, owner, provider, mu, located
        q = lambda name: sp.Function(name + '__' + owner)(system.time)
        self.T, self.V, self.P = sp.symbols('T V P', positive=True)
        self.n = [sp.Symbol('amount_' + str(i), positive=True) for i in range(len(amounts))]
        self.local = {q('T'): self.T, q('V'): self.V, q('P'): self.P, **dict(zip(amounts, self.n))}
        self.pressure = q('P')
        self.functions = {name: q(name) for name in ('U', 'H', 'S', 'G')}      # state functions of the package, never defined by a row
        self.potential = sp.Function('G_package__' + owner)
        self.introduced = {f.func for f in system.replayed.introduced.values() if isinstance(f, AppliedUndef)}
        # The constant symbol of the fixed-boundary balances is the same volume, but no thermodynamic row may use it.
        self.data = {s: sp.Rational(float(system.parameter_values[p])) for s, p in system.parameter_symbols.items() if s not in self.local}
        self.definitions, self.standard, self.pressure_relation = {}, {}, None
        self._collect()
        self._state()
        for key in self.rows:
            self._prove(key)
        self.pressure_relation = next((key for key in reversed(self.rows) if self._node(key).equation.lhs == self.pressure
                                       and not self._node(key).equation.rhs.has(sp.Derivative)), None)

    def _node(self, key):
        return self.system.graph.nodes[key]

    def _kind(self, key):
        return self.system.replayed.definition['operations'][int(key.split('.')[1]) - 1]['kind'] if key.startswith('operation.') else None

    def _collect(self):
        """The declared relations and their consequences, in recorded order. A row that names a state function of the package or
        a standard potential is proved whatever its family, because nothing else would compare it with the executed phase."""
        region = {*self.mu, self.pressure}
        coordinates = {f for f in self.local if f != self.pressure}
        self.rows, derived = [], {}
        self._define(coordinates, region)
        self._standard_potentials()
        # Names that the author gives to combinations of the package quantities, for example flowWork = P V.
        known = {*self.local, *region, *self.functions.values(), *self.standard, *self.system.closures[0].outputs, *self.definitions}
        self.definitions.update(introduced_definitions(self.system, known))
        owned = {*self.functions.values(), *self.standard}
        for key, node in self.system.graph.nodes.items():
            if not isinstance(node.equation, sp.Equality) or self._kind(key) is None:
                continue
            lhs = node.equation.lhs
            if self._kind(key) not in CONSEQUENCES and lhs not in region and (lhs in owned or lhs.func == self.potential or node.equation.has(*self.standard)):
                self.rows.append(key)
            elif node.family != 'thermodynamics':
                continue
            elif node.rule == 'declared_relation':
                if not isinstance(lhs, AppliedUndef) or lhs in coordinates:
                    continue
                if lhs not in region and lhs not in self.definitions:
                    continue
                if lhs in region and node.kind != 'constitutive':
                    if lhs in self.mu:
                        reject('reaction_chemical_potential_not_constitutive', 'A chemical potential enters the affinity only through a thermodynamic constitutive relation.', key)
                    continue
                if lhs in derived:
                    reject('reaction_chemical_potential_ambiguous', 'Record one relation for ' + str(lhs) + '.', key)
                derived[lhs] = key
                self.rows.append(key)
            elif self._kind(key) in CONSEQUENCES and node.inputs and all(i in self.rows or i in self.system.graph.domains for i in node.inputs):
                self.rows.append(key)
        for premise in self.system.graph.domains.values():
            if premise.quantity in self.standard:
                self._fixed(next(k for k, v in self.system.graph.domains.items() if v is premise))

    def _fixed(self, key):
        raise LoweringError('reaction_standard_potential_fixed', 'Volume ' + self.owner + ': the recorded relation ' + key + ' fixes a standard potential mu_i0(T). '
                            'The executed package supplies mu_i0(T) for every T, so the Model leaves it as one undefined function per species.', key)

    def _standard_potentials(self):
        """{mu_i0: i} from the constitutive relation of each species."""
        for key, node in self.system.graph.nodes.items():
            if (node.rule != 'declared_relation' or not isinstance(node.equation, sp.Equality) or self._kind(key) is None
                    or node.family != 'thermodynamics' or node.kind != 'constitutive' or node.equation.lhs not in self.mu):
                continue
            i = self.mu.index(node.equation.lhs)
            if i in self.standard.values():
                reject('reaction_chemical_potential_ambiguous', 'Record one relation for ' + str(node.equation.lhs) + '.', key)
            unknown = [f for f in self._node(key).equation.rhs.atoms(AppliedUndef)
                       if f not in self.local and f not in self.definitions and f not in self.mu]
            claimed = {*self.system.states, *self.system.algebraic_quantities, *self.standard}
            if len(unknown) != 1 or unknown[0].args != (self.system.time,) or unknown[0] in claimed:
                reject('reaction_chemical_potential_provider_mismatch', 'The recorded relation is not mu_i0(T) + R T log(n_i R T/(V P0)) + dA_res/dn_i '
                       'with one standard potential mu_i0 of its own species.', key)
            self.standard[unknown[0]] = i

    def _define(self, coordinates, region):
        """Quantities that the author introduced (`declare_function`) as functions of T, V, n and other such quantities, each after
        those it uses. Such a relation only gives a meaning to a new name; a second relation for the same name is refused."""
        candidates = [node.equation for key, node in self.system.graph.nodes.items() if node.rule == 'declared_relation' and self._kind(key)
                      and node.family == 'thermodynamics' and isinstance(node.equation, sp.Equality) and isinstance(node.equation.lhs, AppliedUndef)
                      and node.equation.lhs.func in self.introduced
                      and node.equation.lhs not in region and node.equation.lhs not in coordinates
                      and (set(node.equation.lhs.args) <= coordinates or node.equation.lhs.args == (self.system.time,))]
        found = True
        while found:
            found = False
            for equation in candidates:
                used = equation.rhs.atoms(AppliedUndef)
                if equation.lhs not in self.definitions and used and used <= {*coordinates, *self.definitions}:
                    self.definitions[equation.lhs] = equation.rhs
                    found = True

    def _state(self):
        """Every quantity of the region as an explicit function of (T, V, n), from the data of the executed package.
        The standard potentials are arbitrary smooth functions of T: a true row holds for any of them."""
        T, V, n = self.T, self.V, self.n
        exact = lambda values: [sp.Rational(float(v)) for v in values]
        eos = self.provider.sistema.full
        b, ac, m, Tc = map(exact, (eos.b, eos.ac, eos.m, eos.Tc))
        R, P0 = sp.Rational(float(cubic_eos.R)), sp.Rational(float(chemistry.P0))
        B = sum(x * y for x, y in zip(n, b))
        root = [sp.sqrt(a) * (1 + s * (1 - sp.sqrt(T / c))) for a, s, c in zip(ac, m, Tc)]
        D = sum(n[i] * n[j] * root[i] * root[j] * (1 - sp.Rational(float(eos.kij[i, j]))) for i in range(len(n)) for j in range(len(n)))
        r2 = sp.sqrt(2)
        residual = -R * T * sum(n) * sp.log(1 - B / V) - D / (2 * r2 * B) * sp.log((V + (1 + r2) * B) / (V + (1 - r2) * B))
        standard = lambda i: (3 + 2 * i) * 1000 * (1 + T / (300 + 7 * i) + (T / (400 + 11 * i)) ** 2)
        self.affinity_scale = R * T
        self.state = {self.P: sum(n) * R * T / V - sp.diff(residual, V)}
        for i, mu in enumerate(self.mu):
            self.state[mu] = standard(i) + R * T * sp.log(n[i] * R * T / (V * P0)) + sp.diff(residual, n[i])
        self.state.update({f: standard(i) for f, i in self.standard.items()})
        # A = sum n_i (mu_i0 - R T + R T ln(n_i R T/(V P0))) + A_res, S = -dA/dT, U = A + T S, H = U + P V, G = A + P V
        total = sum(n[i] * (standard(i) - R * T + R * T * sp.log(n[i] * R * T / (V * P0))) for i in range(len(n))) + residual
        S, P = -sp.diff(total, T), self.state[self.P]
        values = {'U': total + T * S, 'H': total + T * S + P * V, 'S': S, 'G': total + P * V}
        self.state.update({self.functions[name]: value for name, value in values.items()})
        self.state[self.potential(T, self.P, *n)] = values['G']
        N, closure = sum(n), self.system.closures[0]
        self.state.update({q: v for q, v in closure.phase_state(N, values['H'], values['U'], V, n).items() if q not in self.local})
        self.data.update({s: sp.Rational(float(v)) for s, v in closure.constants.items()})
        self.bodies = {}
        for lhs, body in self.definitions.items():
            self.bodies[lhs.xreplace(self.local)] = self._explicit(body)
        low = sum(b)
        self.points = [{T: sp.Integer(353), V: 9 * low, **{x: sp.Rational(i + 2, 7) for i, x in enumerate(n)}},
                       {T: sp.Integer(431), V: 40 * low, **{x: sp.Rational(11, 3 * i + 5) for i, x in enumerate(n)}},
                       {T: sp.Rational(1503, 5), V: 3 * low, **{x: sp.Rational(7 + i, 10 + 2 * i) for i, x in enumerate(n)}}]

    def _explicit(self, expression):
        """The expression in the symbols T, V and n: data inserted, definitions expanded and derivatives evaluated."""
        value = si_magnitude(expression.xreplace(self.local)).xreplace(self.data)
        value = value.xreplace(self.bodies)
        if value.has(sp.Derivative):
            value = value.doit()
        return value.xreplace(self.state)

    def _values(self, terms, key):
        symbols = [self.T, self.V, *self.n]
        if any(t.free_symbols - set(symbols) or t.has(sp.Derivative) or t.atoms(AppliedUndef) for t in terms):
            raise LoweringError('package_relation_unsupported', 'Volume ' + self.owner + ': the recorded relation ' + key + ' contains a quantity outside the state '
                                '(T, P, V, the amounts, U, H, S, G and the chemical potentials) of the equation-of-state phase, so this rigid region cannot prove it.', key)
        function = lambdify_checked(symbols, terms, modules='mpmath', cse=True)
        with mpmath.workdps(DIGITS):
            number = lambda v: mpmath.mpf(v.p) / v.q if isinstance(v, sp.Rational) else mpmath.mpf(sp.Float(v, DIGITS)._mpf_)
            return [function(*(number(sp.nsimplify(point[s], rational=True)) for s in symbols)) for point in self.points]

    def _agree(self, left, right, key):
        with mpmath.workdps(DIGITS):
            for values in self._values([*sp.Add.make_args(self._explicit(left)), *(-t for t in sp.Add.make_args(self._explicit(right)))], key):
                if not all(mpmath.isfinite(v) and mpmath.im(v) == 0 for v in values) or abs(mpmath.fsum(values)) > TOLERANCE * max(map(abs, values)):
                    return False
        return True

    def _prove(self, key):
        equation = self._node(key).equation
        if not self._agree(equation.lhs, equation.rhs, key):
            if self._kind(key) not in CONSEQUENCES and equation.lhs not in self.state and equation.has(*self.standard) or equation.lhs in self.standard:
                self._fixed(key)
            raise LoweringError('package_relation_mismatch', 'Volume ' + self.owner + ': the recorded relation ' + key + ' is false for the executed '
                                'package ' + self.provider.sistema.paquete.id + ' (a_c, b, m, T_c, van der Waals mixing and R = ' + repr(cubic_eos.R)
                                + ' J/(mol K)).', key)

    def deduced(self, i, key):
        """Whether the chemical-potential row descends from a partial derivative of a recorded state function."""
        pending, seen = [key], set()
        while pending:
            current = pending.pop()
            if current in seen:
                continue
            seen.add(current)
            if self._kind(current) == 'state_derivative':
                return True
            pending.extend(self._node(current).inputs)
        return False

    def descendants(self):
        """The proved rows and every row obtained from them."""
        found = set(self.rows)
        for key, node in self.system.graph.nodes.items():   # insertion order: every input precedes its consequence
            if any(i in found for i in node.inputs):
                found.add(key)
        return found

    def closures(self, visited):
        """{species index: the chemical-potential row substituted into the affinity}, for the rows of that ancestry."""
        operations = self.system.replayed.definition['operations']
        used = {}
        for key in sorted(visited & set(self.rows), key=lambda k: int(k.split('.')[1])):
            lhs = self._node(key).equation.lhs
            if lhs in self.mu:
                used[self.mu.index(lhs)] = key       # the last one is the row that the affinity uses
        for i, key in used.items():
            if not self.deduced(i, key):
                reject('reaction_chemical_potential_not_deduced', 'Deduce the residual part of the chemical potential from a recorded residual Helmholtz energy '
                       'A_res(T, V, n) by the partial derivative with respect to the amount (state_derivative).', key)
        for key in visited:
            if self._kind(key) == 'substitute' and key not in self.rows and operations[int(key.split('.')[1]) - 1]['relation'] not in used.values():
                reject('reaction_constraint_not_deduced', 'Only the recorded chemical-potential relations may be substituted into the equilibrium affinity.', key)
        return used

    def check_affinity(self, key, nu, located):
        """The selected row is +-sum_i nu_i mu_i/(R T) of the executed package."""
        equation = self._node(key).equation
        expected = sum(c * self.state[mu] for c, mu in zip(nu, self.mu)) / self.affinity_scale
        row = self._explicit(equation.lhs) - self._explicit(equation.rhs)
        with mpmath.workdps(DIGITS):
            pairs = self._values([row, expected], key)
            size = lambda a, b: TOLERANCE * max(abs(a), abs(b), 1)
            if not any(all(abs(a - sign * b) <= size(a, b) for a, b in pairs) for sign in (1, -1)):
                ratios = [a / b for a, b in pairs]
                if all(abs(r - ratios[0]) <= 1e-9 * abs(r) for r in ratios) and ratios[0] != 0:
                    reject('reaction_gas_constant_mismatch', 'Normalize affinity with the provider gas constant 8.314462618 J/(mol K).', located)
                reject('reaction_constraint_not_deduced', 'Select the normalized affinity derived from the fundamental Gibbs differential.', located)

    def positive_at_volume(self, predicate):
        """Whether a recorded premise holds for every T > 0, n_i > 0 and V > sum b_i n_i.

        With V = B (1 + w), w > 0, a positive quantity becomes a quotient of polynomials whose coefficients are all
        positive. A premise that does not take that form stays an ordinary runtime condition."""
        if not isinstance(predicate, (sp.StrictGreaterThan, sp.GreaterThan, sp.Unequality)) or not predicate.atoms(AppliedUndef) & {*self.local, *self.definitions}:
            return False
        value = self._explicit(predicate.lhs - predicate.rhs)
        excess = sp.Symbol('excess_volume', positive=True)
        B = sum(x * sp.Rational(float(b)) for x, b in zip(self.n, self.provider.sistema.full.b))
        symbols = (self.T, *self.n, excess)
        if value.free_symbols - {self.T, self.V, *self.n} or value.has(AppliedUndef, sp.log):
            return False
        numerator, denominator = sp.fraction(sp.cancel(sp.together(value.xreplace({self.V: B * (1 + excess)}))))
        try:
            signs = [{sp.sign(sp.N(c, 30)) for c in sp.Poly(sp.expand(side), *symbols).coeffs()} for side in (numerator, denominator)]
        except sp.PolynomialError:
            return False
        if any(len(s) != 1 or s & {sp.S.Zero} for s in signs):
            return False
        return isinstance(predicate, sp.Unequality) or signs[0] == signs[1]


def certify_at_volume(provider, nu, reference_box, extent_box, temperature, volume, *, phase_id):
    """Index-one proof of the extent block of an equation-of-state phase at fixed U and V (module docstring).

    The closed boxes of a bisection of (extents, T) cover the declared box. A leaf is accepted only with certified
    enclosures; a leaf whose midpoint violates a condition rejects the declared box at once, because it contains a
    state that is not one stable phase inside the package domain."""
    rows = sp.Matrix([[sp.Rational(str(v)) for v in row] for row in nu])
    if any(sp.Rational(float(v)) != v for v in rows):
        reject('reaction_coefficient_not_representable', 'The public provider accepts binary64 coefficients; this exact rational cannot be transported without changing its value.',
               'equilibriumReactions.stoichiometry')
    independent = list(rows.T.rref()[1])
    if not independent or len(extent_box) != len(independent) or len(reference_box) != rows.cols:
        reject('reaction_partition_invalid', 'Use one extent per independent reaction column.', 'equilibriumReactions.extents')
    N = rows[independent, :].T
    budget = [LEAF_BUDGET]
    _corners(provider, rows, N, [pair(p) for p in reference_box], [pair(p) for p in extent_box], pair(temperature), pair(volume), phase_id)
    proof = _certify(provider, rows, independent, N, [pair(p) for p in reference_box], [pair(p) for p in extent_box], pair(temperature),
                     pair(volume), phase_id, 0, budget)
    return {'format': 'rage.reaction-extent-proof', 'version': 1, 'certified': True, 'index': 1, 'independent': independent,
            'N': [[str(v) for v in row] for row in N.tolist()], 'referenceBox': [list(pair(p)) for p in reference_box], 'thermal': True,
            'volume': list(pair(volume)), 'phaseId': phase_id, 'boxes': LEAF_BUDGET - budget[0], **proof, 'method': METHOD}


LEAF_BUDGET, DEPTH = 1024, 20
METHOD = ('Outward binary64-box interval composition of the coupled Jacobian at fixed U and V over the declared extent box crossed with the recorded '
          'closure-temperature interval (T is kept inside that interval by a runtime check, not by this proof), with adaptive bisection of both and every '
          'leaf certified. P = P(T, V, n) of the Peng-Robinson package, dg/dxi = (dg/dn|_{T,V}) N + R T^2 (dg/dT|_V)(dg/dT|_V)^T / C_v from the residual '
          'Helmholtz derivatives A_nn, A_nT and A_TT, interval Gaussian elimination. Every leaf also proves C_v > 0, dP/dV < 0, A_nn positive definite '
          '(local stability of the declared phase; the tangent-plane test of the package decides global stability at each accepted state) and the '
          'pressure window of the package.')


def _amounts(N, reference, extents):
    amounts = []
    for i, start in enumerate(reference):
        value = start
        for j, extent in enumerate(extents):
            value = add(value, multiply(scalar(N[i, j]), extent))
        amounts.append(list(value))
    return amounts


def _bounds(provider, rows, temperature, volume, amounts, phase_id):
    try:
        return helmholtz.helmholtz_bounds(provider, [[float(v) for v in row] for row in rows.tolist()],
                                          {'T': list(temperature), 'V': list(volume), 'n': amounts}, phase_id=phase_id)
    except chemistry.ChemicalEquilibriumError as error:
        reject(error.code, str(error), 'equilibriumReactions.' + error.detail.get('path', 'provider'))


def _corners(provider, rows, N, reference, extents, temperature, volume, phase_id):
    """Reject at once a box with an inadmissible corner. This only saves a long bisection: passing it proves nothing."""
    for corner in product(*extents, temperature):
        amounts = _amounts(N, reference, [(v, v) for v in corner[:-1]])
        if any(v[0] <= 0 for v in amounts):
            continue     # `_certify` reports the amounts of the whole box
        bounds = _bounds(provider, rows, (corner[-1], corner[-1]), volume, amounts, phase_id)
        place = 'corner extents ' + str(list(corner[:-1])) + ' mol, T = ' + str(corner[-1]) + ' K of the declared box'
        if bounds['refuted']:
            row = bounds['diagnostics'][0]
            reject(row['code'], row['message'] + ' The ' + place + ' violates it: narrow the extent box or the temperature interval.', 'equilibriumReactions.' + row['path'])
        if bounds['bounds'] is not None and (bounds['bounds']['P'][1] < P_BOUNDS[0] or bounds['bounds']['P'][0] > P_BOUNDS[1]):
            reject('OUT_OF_DOMAIN', 'The pressure ' + str(bounds['bounds']['P']) + ' Pa at the ' + place + ' lies outside the package window ' + str(list(P_BOUNDS))
                   + ' Pa: narrow the extent box or the temperature interval.', 'equilibriumReactions.pressure')


def _certify(provider, rows, independent, N, reference, extents, temperature, volume, phase_id, depth, budget):
    budget[0] -= 1
    if budget[0] < 0:
        reject('reaction_index_not_certified', 'Extent subdivision exhausted its ' + str(LEAF_BUDGET) + '-box budget. Narrow the extent box or the temperature '
               'interval.', 'equilibriumReactions.extentJacobian')
    amounts = _amounts(N, reference, extents)
    cause = None
    if any(v[0] <= 0 for v in amounts):
        reject('reaction_amount_not_positive', 'The declared extent and state box admits a zero or negative amount, so the chemical potentials '
               'and the pressure P(T, V, n) are not defined on all of it; amount bounds ' + str(amounts) + ' mol.', 'equilibriumReactions.extents')
    bounds = _bounds(provider, rows, temperature, volume, amounts, phase_id)
    place = 'leaf box extents ' + str([list(p) for p in extents]) + ' mol, T ' + str(list(temperature)) + ' K'
    if not bounds['certified']:
        row = bounds['diagnostics'][0]
        if bounds['refuted']:
            reject(row['code'], row['message'] + ' The midpoint of the ' + place + ' violates it: narrow the declared extent box or the temperature interval '
                   'to the states of the declared phase.', 'equilibriumReactions.' + row['path'])
        cause = row['message']
    else:
        values = bounds['bounds']
        P = values['P']
        if P[1] < P_BOUNDS[0] or P[0] > P_BOUNDS[1]:
            reject('OUT_OF_DOMAIN', 'The pressure ' + str(P) + ' Pa of the ' + place + ' lies outside the package window ' + str(list(P_BOUNDS)) + ' Pa.',
                   'equilibriumReactions.pressure')
        if P[0] < P_BOUNDS[0] or P[1] > P_BOUNDS[1]:
            cause = 'the pressure enclosure ' + str(P) + ' Pa leaves the package window'
    if cause is None:
        factor = divide(multiply(scalar(cubic_eos.R), multiply(temperature, temperature)), pair(values['Cv']))
        slope = [pair(values['dg_dT'][row]) for row in independent]
        jacobian = []
        for a, row in enumerate(independent):
            cells = []
            for j in range(N.cols):
                value = multiply(square(slope[a]) if a == j else multiply(slope[a], slope[j]), factor)
                for i in range(N.rows):
                    value = add(value, multiply(pair(values['dg_dn'][row][i]), scalar(N[i, j])))
                cells.append(list(value))
            jacobian.append(cells)
        try:
            determinant = nonsingular(jacobian)
            return {'extentBox': [list(p) for p in extents], 'temperatureBox': list(temperature), 'provider': bounds, 'jacobianBounds': jacobian,
                    'determinantBounds': list(determinant), 'heatCapacityBounds': list(values['Cv']), 'pressureBox': list(P)}
        except LoweringError as error:
            if error.diagnostics[0]['code'] != 'reaction_index_not_certified':
                raise
            cause = error.diagnostics[0]['message']
    axes = [*extents, temperature]
    widths = [(hi - lo) / max(1., abs(lo), abs(hi)) for lo, hi in axes]
    axis = max(range(len(widths)), key=widths.__getitem__)
    lo, hi = axes[axis]
    middle = lo / 2 + hi / 2
    if depth >= DEPTH or not lo < middle < hi:
        reject('reaction_index_not_certified', 'Extent subdivision reached its depth limit without proving the ' + place + '. Last cause: ' + cause,
               'equilibriumReactions.extentJacobian')
    children = []
    for part in ((lo, middle), (middle, hi)):
        child = [part if k == axis else p for k, p in enumerate(axes)]
        children.append(_certify(provider, rows, independent, N, reference, child[:-1], child[-1], volume, phase_id, depth + 1, budget))
    hull = lambda key: [min(c[key][0] for c in children), max(c[key][1] for c in children)]
    # Publish enclosures of the certified leaves, not the failed coarse hull.
    return {'extentBox': [list(p) for p in extents], 'temperatureBox': list(temperature), 'provider': bounds,
            'jacobianBounds': [[[min(c['jacobianBounds'][i][j][0] for c in children), max(c['jacobianBounds'][i][j][1] for c in children)]
                                for j in range(N.cols)] for i in range(N.cols)],
            **{key: hull(key) for key in ('determinantBounds', 'heatCapacityBounds', 'pressureBox')},
            'split': {'axis': axis if axis < len(extents) else 'T', 'point': middle, 'children': children}}
