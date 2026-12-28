"""Second-law balance and deduced equilibrium conditions (F5, 27 December 2026).

Every deduction is authored with the shared recorded operations in
`second_law_inputs.py`. The references are computed here, outside the Engine:

(a) ideal-gas reaction A = 2 B at constant U, V and at constant P with heat:
    entropy S(U,V,n) or S(H,P,n) of the mixture, differentiated numerically
    along the process, minus the entropy received with the heat;
(b) the composition of maximum entropy, found by direct maximisation of S;
(c) heat through a wall: the local Fourier production k (T'/T)^2 integrated by
    quadrature over the wall thickness.
Run: python -m pytest tests/test_second_law.py
"""
import copy
import math
import sys
import threading
import time as clock
import unittest
from unittest import mock
from functools import lru_cache
from pathlib import Path

import sympy as sp
from scipy.integrate import quad
from scipy.optimize import brentq, minimize_scalar

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

import second_law_inputs as author
from second_law_inputs import T as time, f
from core.mathematics import admissibility
from core.mathematics.dimensions import dimension
from core.mathematics.errors import MathematicsError
from core.mathematics.session import edit_history
from core.modelo.equation_workbench import _known_unit, describe, ensure_executable

NU = (-1, 2)


@lru_cache(maxsize=None)
def region(case):
    """Each deduction is authored once; the tests read it and work on forks."""
    if case == 'two reactions':
        return author.reacting_region(True, True, ((-1, 2, 0), (-1, 0, 1)), ('real', 'real'))
    d, out = author.reacting_region(*{'rigid adiabatic': (True, True), 'isobaric adiabatic': (False, True), 'isobaric heated': (False, False)}[case], (NU,))
    out['condition'], out['normalized'] = author.equilibrium(d, out)
    return d, out


@lru_cache(maxsize=None)
def wall():
    return author.heat_through_wall()


def fork(d, last):
    """The same source with the history cut after operation `last`."""
    other = copy.copy(d)
    other.author = copy.copy(d.author)
    other.author.definition = {**d.author.definition, 'operations': d.author.definition['operations'][:last], 'cursor': last}
    other.author.refresh()
    return again(other)


def again(d):
    """An independent copy: every recorded step replaces the definition and the result of its author."""
    other = copy.copy(d)
    other.author = copy.copy(d.author)
    other.add, other.q = other.author.append, other.author.quantity
    return other


def number(key):
    return int(key.split('.')[1])


class IdealGas:
    """A = 2 B with constant heat capacities; written without any Engine code."""
    R, T0, P0 = 8.314462618, 298.15, 1e5
    h0, s0, cp = (10000.0, 20000.0), (300.0, 200.0), (80.0, 45.0)

    def h(self, i, T): return self.h0[i] + self.cp[i] * (T - self.T0)

    def mu(self, i, T, P, n):
        s = self.s0[i] + self.cp[i] * math.log(T / self.T0) - self.R * math.log(P * n[i] / sum(n) / self.P0)
        return self.h(i, T) - T * s

    def S(self, T, P, n):
        return sum(n[i] * (self.h(i, T) - self.mu(i, T, P, n)) / T for i in (0, 1))

    def T_from_H(self, H, n):
        cp = sum(n[i] * self.cp[i] for i in (0, 1))
        return self.T0 + (H - sum(n[i] * self.h0[i] for i in (0, 1))) / cp

    def T_from_U(self, U, n):
        cv = sum(n[i] * (self.cp[i] - self.R) for i in (0, 1))
        return self.T0 + (U - sum(n[i] * (self.h0[i] - self.R * self.T0) for i in (0, 1))) / cv


def n_at(xi): return (1.0 - xi, 0.5 + 2 * xi)


class DeducedExpressions(unittest.TestCase):
    def affinity_rate(self, matrix=(NU,), rates=('reactionRate',)):
        mu = [f(f'mu_{i}__region') for i in range(1, len(matrix[0]) + 1)]
        return -sum(f(r) * nu * m for r, row in zip(rates, matrix) for nu, m in zip(row, mu)) / f('T__region')

    def test_production_is_affinity_times_rate_over_temperature(self):
        for case in ('rigid adiabatic', 'isobaric adiabatic', 'isobaric heated'):
            with self.subTest(case=case):
                d, out = region(case)
                production = d.equation(out['production'])
                self.assertEqual(production.lhs, f('entropy_production_rate__region'))
                self.assertEqual(sp.simplify(production.rhs - self.affinity_rate()), 0)
                inequality = d.equation(out['inequality'])
                self.assertIsInstance(inequality, sp.GreaterThan)
                self.assertEqual((inequality.lhs, inequality.rhs), (production.rhs, 0))

    def test_equilibrium_condition_is_the_stoichiometric_sum(self):
        for case in ('rigid adiabatic', 'isobaric adiabatic', 'isobaric heated'):
            with self.subTest(case=case):
                d, out = region(case)
                equation = d.equation(out['normalized'])
                self.assertEqual(sp.expand(equation.lhs - equation.rhs - 2 * f('mu_2__region') + f('mu_1__region')), 0)

    def test_two_reactions_give_one_condition_each(self):
        d, out = region('two reactions')
        self.assertEqual(sp.simplify(d.equation(out['production']).rhs - self.affinity_rate(((-1, 2, 0), (-1, 0, 1)), out['rates'])), 0)
        mu = [f(f'mu_{i}__region') for i in (1, 2, 3)]
        e = fork(d, d.author.definition['cursor'])
        for index, expected in enumerate((2 * mu[1] - mu[0], mu[2] - mu[0])):
            _, normalized = author.equilibrium(e, out, index)
            equation = e.equation(normalized)
            self.assertEqual(sp.expand(equation.lhs - equation.rhs - expected), 0)
        # Naming one rate leaves the production of the other unexplained.
        with self.assertRaises(MathematicsError) as caught:
            author.equilibrium(e, out, 0, [out['sign'], out['directions'][0]])
        self.assertEqual(caught.exception.code, 'production_other_process')

    def test_entropy_row_carries_the_heat_only_when_there_is_heat(self):
        S, sigma = sp.diff(f('S__region'), time), f('entropy_production_rate__region')
        for case, received in (('rigid adiabatic', 0), ('isobaric adiabatic', 0), ('isobaric heated', f('energy_heat_rate__region') / f('T__region'))):
            d, out = region(case)
            row = d.equation(out['entropy'])
            self.assertEqual(sp.simplify(row.lhs - row.rhs - (S - sigma - received)), 0, case)

    def test_heat_through_a_wall(self):
        d, out = wall()
        Q, hot, cold = f('wallHeat'), f('T__hot'), f('T__cold')
        for owner in ('hot', 'cold'):
            self.assertEqual(d.equation(out['production'][owner]).rhs, 0)
        self.assertEqual(sp.simplify(d.equation(out['production']['wall']).rhs - Q * (1 / cold - 1 / hot)), 0)
        self.assertIsInstance(d.equation(out['inequality']), sp.GreaterThan)
        condition = d.equation(out['condition'])
        self.assertEqual(sp.solve(condition, cold), [hot])

    def test_no_virtual_variation_and_every_result_descends_from_the_laws(self):
        for case in ('rigid adiabatic', 'isobaric adiabatic', 'isobaric heated'):
            d, out = region(case)
            self.assertNotIn('state_variation', {o['kind'] for o in d.author.definition['operations']})
            from core.mathematics.second_law import ancestry
            found = ancestry(d.author.result.graph, out['normalized'])
            for law in (out['law'], out['law'] + '.second-law', 'thermodynamics.region.fundamental', 'energy.region.local'):
                self.assertIn(law, found, case)
            self.assertTrue(any(k.startswith('matter.region.') for k in found), case)

    def test_recorded_equations_have_consistent_units(self):
        for d in (region('isobaric heated')[0], wall()[0]):
            result = d.author.result
            for key, node in result.graph.nodes.items():
                if key.startswith('operation.') and isinstance(node.equation, sp.Equality):
                    left, right = (dimension(side, result.units, _known_unit) for side in node.equation.args)
                    if left is not None and right is not None:
                        self.assertEqual(left, right, key)


class IndependentNumbers(unittest.TestCase):
    gas = IdealGas()

    def engine_production(self, case, T, P, n, rate):
        d, out = region(case)
        values = {f('T__region'): T, f('reactionRate'): rate, **{f(f'mu_{i + 1}__region'): self.gas.mu(i, T, P, n) for i in (0, 1)}}
        return float(d.equation(out['production']).rhs.subs(values))

    def test_isolated_rigid_reactor(self):
        g, V, rate = self.gas, 0.05, 1e-3
        U = sum(n_at(0.3)[i] * (g.h(i, 400.0) - g.R * 400.0) for i in (0, 1))

        def S(xi):
            n = n_at(xi)
            T = g.T_from_U(U, n)
            return g.S(T, sum(n) * g.R * T / V, n)
        for xi in (0.1, 0.3, 0.6):
            n, step = n_at(xi), 1e-5
            T = g.T_from_U(U, n)
            reference = (S(xi + step) - S(xi - step)) / (2 * step) * rate
            self.assertAlmostEqual(self.engine_production('rigid adiabatic', T, sum(n) * g.R * T / V, n, rate) / reference, 1, delta=1e-6)
        best = minimize_scalar(lambda xi: -S(xi), bounds=(1e-6, 1 - 1e-6), method='bounded', options={'xatol': 1e-10}).x
        self.assertTrue(0.01 < best < 0.99, best)
        self.assertAlmostEqual(best, self.condition_root('rigid adiabatic', lambda n: (lambda T: (T, sum(n) * g.R * T / V))(g.T_from_U(U, n))), delta=1e-6)

    def test_isobaric_reactor_with_and_without_heat(self):
        g, P, rate, step = self.gas, 2e5, 1e-3, 1e-2
        n0 = n_at(0.3)
        T = 420.0
        H = sum(n0[i] * g.h(i, T) for i in (0, 1))
        for case, heat in (('isobaric adiabatic', 0.0), ('isobaric heated', 35.0)):
            def S(t):
                n = n_at(0.3 + rate * t)
                return g.S(g.T_from_H(H + heat * t, n), P, n)
            reference = (S(step) - S(-step)) / (2 * step) - heat / T
            self.assertAlmostEqual(self.engine_production(case, T, P, n0, rate) / reference, 1, delta=1e-5)

        def S_adiabatic(xi):
            n = n_at(xi)
            return g.S(g.T_from_H(H, n), P, n)
        best = minimize_scalar(lambda xi: -S_adiabatic(xi), bounds=(1e-6, 1 - 1e-6), method='bounded', options={'xatol': 1e-10}).x
        self.assertTrue(0.01 < best < 0.99, best)
        self.assertAlmostEqual(best, self.condition_root('isobaric adiabatic', lambda n: (g.T_from_H(H, n), P)), delta=1e-6)

    def condition_root(self, case, state):
        d, out = region(case)
        equation = d.equation(out['normalized'])
        condition = sp.lambdify([f('mu_1__region'), f('mu_2__region')], equation.lhs - equation.rhs)

        def residual(xi):
            n = n_at(xi)
            T, P = state(n)
            return condition(*(self.gas.mu(i, T, P, n) for i in (0, 1)))
        return brentq(residual, 1e-6, 1 - 1e-6, xtol=1e-13)

    def test_wall_production_against_the_fourier_field(self):
        d, out = wall()
        k, A, L, hot, cold = 0.8, 2.0, 0.1, 360.0, 300.0
        gradient = (cold - hot) / L
        reference = quad(lambda x: A * k * (gradient / (hot + gradient * x)) ** 2, 0, L, epsabs=0, epsrel=1e-12)[0]
        values = {f('wallHeat'): -k * A * gradient, f('T__hot'): hot, f('T__cold'): cold}
        self.assertAlmostEqual(float(d.equation(out['production']['wall']).rhs.subs(values)) / reference, 1, delta=1e-10)


class RejectedSteps(unittest.TestCase):
    """What the kernel must not accept. Each case forks a finished deduction."""

    @classmethod
    def setUpClass(cls):
        cls.d, cls.out = region('rigid adiabatic')
        cls.before_direction = number(cls.out['directions'][0]) - 1

    def rejected(self, code, action):
        with self.assertRaises(MathematicsError) as caught:
            action()
        if code is not None:
            self.assertEqual(getattr(caught.exception, 'code', None), code, str(caught.exception))
        return str(caught.exception)

    def domain(self, e, **fields):
        return e.thermo('declare_domain', self.out['production'], symbol=e.q(f('reactionRate')), reason='Test premise', **fields)

    def test_a_one_sided_rate_never_gives_an_equality(self):
        interval = {'domain': 'interval', 'upper': '1', 'lowerOpen': False, 'upperOpen': False}
        for fields in ({'domain': 'nonnegative'}, {'domain': 'positive'}, {'domain': 'nonpositive'}, {**interval, 'lower': '0'}):
            with self.subTest(**fields):
                e = fork(self.d, self.before_direction)
                direction = self.domain(e, **fields)
                self.rejected('one_sided_direction', lambda: author.equilibrium(e, self.out, 0, [self.out['sign'], direction]))
        e = fork(self.d, self.before_direction)
        direction = self.domain(e, **{**interval, 'lower': '-1'})
        author.equilibrium(e, self.out, 0, [self.out['sign'], direction])

    def test_an_omitted_one_sided_premise_is_still_found(self):
        e = fork(self.d, number(self.out['directions'][0]))
        self.domain(e, domain='nonnegative')
        self.rejected('one_sided_direction', lambda: author.equilibrium(e, self.out))

    def test_the_equality_needs_the_law_and_the_direction(self):
        e = fork(self.d, number(self.out['directions'][0]))
        self.rejected('process_direction', lambda: author.equilibrium(e, self.out, 0, [self.out['sign']]))
        self.rejected('production_inequality', lambda: author.equilibrium(e, self.out, 0, self.out['directions']))
        self.rejected('inequality_premise', lambda: author.equilibrium(e, self.out, 0, [self.out['entropy'], *self.out['directions']]))
        declared = e.thermo('declare_domain', self.out['production'], symbol=e.q(f('entropy_production_rate__region')), domain='nonnegative', reason='Declared by hand')
        self.rejected('production_inequality', lambda: author.equilibrium(e, self.out, 0, [declared, *self.out['directions']]))

    def test_a_state_quantity_is_not_a_process_rate(self):
        e = fork(self.d, number(self.out['directions'][0]))
        potential = f('mu_1__region')
        free = e.thermo('declare_domain', self.out['production'], symbol=e.q(potential), domain='real', reason='Test premise')
        self.rejected('process_direction', lambda: e.thermo('equilibrium_condition', self.out['production'], symbol=e.q(potential),
                                                          domains=[self.out['sign'], free], reason='Test'))

    def condition(self, e, source=None, rate='reactionRate', domains=None):
        return e.thermo('equilibrium_condition', source or self.out['production'], symbol=e.q(f(rate)),
                        domains=domains or [self.out['sign'], *self.out['directions']], reason='Test')

    def restrictions(self):
        """Recorded facts that fix, or restrict the sign of, the reaction rate (review F1)."""
        r, n1 = f('reactionRate'), f('n_1__region')

        def positive_law(e):
            e.add('declare_symbol', name='kf', unit='mol/s')
            law = e.author.relation(e.q(r), 'kf', 'Irreversible rate law', kind='constitutive', family='thermodynamics')
            e.thermo('declare_domain', law, symbol='kf', domain='positive', reason='Rate constant')

        def hidden_law(e):
            e.add('declare_symbol', name='kc', unit='1/s')
            e.author.relation(e.q(r), 'kc*' + e.q(n1), 'First-order rate law', kind='constitutive')

        def coupled(e):
            e.add('declare_function', name='otherRate', unit='mol/s', dependencies=[e.q(time)])
            e.author.relation('otherRate', '2*' + e.q(r), 'Second extent')
            e.author.relation('otherRate', '0*' + e.q(r), 'Second extent is zero')

        def local_law(e):
            e.add('declare_symbol', name='kl', unit='1/s')
            e.author.relation(e.q(author.local('c__region__1')), 'kl*' + e.q(author.local('rho__region__1')), 'Local first-order law', kind='constitutive')

        def aliased_law(e):
            e.add('declare_symbol', name='kc', unit='1/s')
            for name in ('first', 'second'):
                e.add('declare_function', name=name, unit='mol/s', dependencies=[e.q(time)])
            e.author.relation('first', 'kc*' + e.q(n1), 'Rate law', kind='constitutive')
            e.author.relation('second', '2*first', 'Alias')
            e.author.relation('second', '2*' + e.q(r), 'Alias of the rate')

        def state_function(e):
            e.add('declare_function', name='law', unit='mol/s', dependencies=[e.q(n1)])
            e.author.relation(e.q(r), 'law', 'Unspecified rate law', kind='constitutive')

        def constant_rate(e):
            e.add('declare_symbol', name='rc', unit='mol/s')
            e.author.relation(e.q(r), 'rc', 'Constant rate')

        def hidden_chain(e):
            e.add('declare_function', name='stored', unit='mol*s', dependencies=[e.q(time)])
            e.add('declare_symbol', name='level', unit='mol*s')
            e.add('declare_symbol', name='outflow', unit='mol')
            e.add('declare_rate', symbol=e.q(f('stored')), right=e.q(n1) + '-outflow', reason='Integrator')
            e.author.relation('stored', 'level', 'Integrator at rest')

        def square_root(e):
            e.add('declare_function', name='root', unit='mol/s', dependencies=[e.q(time)])
            e.add('declare_symbol', name='scale', unit='mol/s')
            e.author.relation('root', 'scale*sqrt(' + e.q(r) + '/scale)', 'Square root of the rate')

        def gas_state(e):
            # n_1 + n_2 = P V/(R T) is constant, while A = 2 B changes it: found from three relations together.
            for name, unit in (('Rg', 'J/(mol*K)'), ('Tb', 'K'), ('Pb', 'Pa')):
                e.add('declare_symbol', family='thermodynamics', name=name, unit=unit)
            for left, right in ((e.q(f('T__region')), 'Tb'), (e.q(f('P__region')), 'Pb'),
                                (e.q(f('P__region')) + '*' + e.q(f('V__region')), '(' + e.q(n1) + '+' + e.q(f('n_2__region')) + ')*Rg*' + e.q(f('T__region')))):
                e.author.relation(left, right, 'Gas state', kind='constitutive', family='thermodynamics')

        def reversible(e):
            for name in ('kf', 'kr'):
                e.add('declare_symbol', name=name, unit='1/s')
            e.author.relation(e.q(r), 'kf*' + e.q(n1) + '-kr*' + e.q(f('n_2__region')), 'Reversible law', kind='constitutive')

        def constant_amount(e):
            e.add('declare_symbol', name='amount', unit='mol')
            e.author.relation(e.q(n1), 'amount', 'Constant amount')

        # Third review: a constant named like a coordinate, a slope, a divisor that is zero, a fixed temperature.
        def named(symbol, unit, right, domain=None):
            def record(e):
                e.add('declare_symbol', name=symbol, unit=unit)
                law = e.author.relation(e.q(r), right.replace('n1', e.q(n1)), 'Rate law', kind='constitutive')
                if domain:
                    e.add('declare_domain', sources=[law], symbol=symbol, domain=domain, reason='Rate constant')
            return record

        def slope(e):
            e.add('declare_symbol', name='aa', unit='1')
            e.add('declare_function', name='gg', unit='mol/s', dependencies=['aa'])
            e.add('declare_symbol', name='g0', unit='mol/s')
            e.add('differentiate', sources=[e.author.relation('gg', 'g0*aa', 'Linear function')], symbol='aa')
            a = sp.Symbol('aa', real=True)
            e.author.relation(e.q(r), e.q(sp.Derivative(sp.Function('gg')(a), a)), 'The rate is a slope')

        def divisor(product, *facts):
            """product*free = r, where the product of constants is zero."""
            def record(e):
                for name in ('ka', 'kb'):
                    e.add('declare_symbol', name=name, unit='1')
                for name, unit in (('stored', 'mol'), ('free', 'mol/s')):
                    e.add('declare_function', name=name, unit=unit, dependencies=[e.q(time)])
                e.add('declare_rate', symbol=e.q(f('stored')), right='free', reason='Storage')
                law = e.author.relation(product + '*free', e.q(r), 'Contact')
                for fact in facts:
                    if len(fact) == 1:
                        e.add('declare_domain', sources=[law], symbol='ka', domain=fact[0], reason='No contact')
                    else:
                        e.author.relation(*fact, 'No contact')
            return record

        def bath(e, *relations):
            for name, unit in (('Tb', 'K'), ('Pb', 'Pa'), ('Rg', 'J/(mol*K)'), ('ua', 'J/mol'), ('ub', 'J/mol')):
                e.add('declare_symbol', family='thermodynamics', name=name, unit=unit)
            e.author.relation(e.q(author.local('T__region')), 'Tb', 'Constant temperature', kind='constitutive', family='thermodynamics')
            for left, right in relations:
                e.author.relation(left, right, 'State', kind='constitutive', family='thermodynamics')

        def bath_gas(e):
            P, n = e.q(f('P__region')), '(' + e.q(n1) + '+' + e.q(f('n_2__region')) + ')'
            bath(e, (P, 'Pb'), (P + '*' + e.q(f('V__region')), n + '*Rg*' + e.q(f('T__region'))))

        def bath_energy(e):
            bath(e, (e.q(f('U__region')), e.q(n1) + '*ua+' + e.q(f('n_2__region')) + '*ub'))

        def affinity_divisor(e):
            e.add('declare_function', name='free', unit='mol2/(J*s)', dependencies=[e.q(time)])
            e.author.relation('free', e.q(r) + '/(' + e.q(f('mu_1__region')) + '-2*' + e.q(f('mu_2__region')) + ')', 'Finite away from equilibrium only')

        def affinity_sign(e):
            e.add('declare_function', family='thermodynamics', name='affinity', unit='J/mol', dependencies=[e.q(time)])
            law = e.author.relation('affinity', e.q(f('mu_1__region')) + '-2*' + e.q(f('mu_2__region')), 'Affinity', kind='definition', family='thermodynamics')
            e.thermo('declare_domain', law, symbol=e.q(f('affinity')), domain='positive', reason='The reaction advances')

        def catalyst(e):
            e.add('declare_function', name='active', unit='mol', dependencies=[e.q(time)])
            e.add('declare_symbol', name='kc', unit='1/s')
            e.author.relation(e.q(r), 'kc*active', 'Proportional to the active amount', kind='constitutive')
            e.add('declare_rate', symbol=e.q(f('active')), right='-kc*active', reason='Decay: the active amount is a state')

        def two_laws(e):
            self.two_way(e, None)
            for name in ('kf', 'kr'):
                e.add('declare_symbol', name=name, unit='1/s')
            e.author.relation('forward', 'kf*' + e.q(n1), 'Mass action', kind='constitutive')
            e.author.relation('backward', 'kr*' + e.q(f('n_2__region')), 'Mass action', kind='constitutive')
        # Fourth review: a premise that a sign adds, unread rows that fix the state, a constant temperature written with the amounts.
        def late_premise(e):
            for name in ('k1', 'k2'):
                e.add('declare_symbol', name=name, unit='mol/s')
            e.add('declare_function', name='gross', unit='mol/s', dependencies=[e.q(time)])
            law = e.author.relation('gross', 'k1+k2+' + e.q(r), 'Shifted rate')
            for name in ('k1', 'k2'):
                e.author.relation(name + '^2', '0*k1*k2', 'No shift')
            e.add('declare_domain', sources=[law], symbol=e.q(f('gross')), domain='positive', reason='Positive')

        def fixed_by_slope(quantity, unit):
            return lambda e: self.slope_of(e, quantity, unit)

        def conserved_combination(e):
            for name, unit in (('Tb', 'K'), ('N0', 'mol')):
                e.add('declare_symbol', family='thermodynamics', name=name, unit=unit)
            e.author.relation(e.q(author.local('T__region')), 'Tb*(2*' + e.q(n1) + '+' + e.q(f('n_2__region')) + ')/N0', 'Constant temperature', kind='constitutive', family='thermodynamics')
        return {'premise added by a sign': (late_premise, 'rate_not_established'),
                'pressure fixed by a slope': (fixed_by_slope('P__region', 'Pa'), 'field_not_supported'),
                'potential fixed by a slope': (fixed_by_slope('mu_1__region', 'J/mol'), 'field_not_supported'),
                'temperature from a conserved amount': (conserved_combination, 'rate_restricted'),
                'zero rate constant named s': (named('s', 'mol/s', 's', 'zero'), 'rate_restricted'),
                'positive rate constant named r': (named('r', 'mol/s', 'r', 'positive'), 'rate_restricted'),
                'first-order law with a constant named s': (named('s', '1/s', 's*n1'), 'rate_restricted'),
                'the rate is a slope': (slope, 'field_not_supported'), 'zero divisor': (divisor('ka', ('zero',)), 'rate_restricted'),
                'divisor that is a zero sum': (divisor('(ka+kb)', ('ka+kb', '0*ka')), 'rate_restricted'),
                'divisor with a zero square': (divisor('ka', ('ka^2', '0*ka')), 'rate_not_established'),
                'constant local temperature, isolated': (bath, 'rate_restricted'), 'constant temperature and pressure, ideal gas': (bath_gas, 'rate_restricted'),
                'constant temperature, energy of the amounts': (bath_energy, 'rate_restricted'),
                'divisor that vanishes at equilibrium': (affinity_divisor, 'rate_restricted'), 'positive affinity': (affinity_sign, 'equilibrium_excluded'),
                'proportional to another state': (catalyst, 'rate_restricted'), 'difference of two rate laws': (two_laws, 'rate_restricted'),
                'irreversible forward rate': (lambda e: self.two_way(e, 'zero'), 'one_sided_direction'),
                'zero rate': (lambda e: e.thermo('zero', self.out['production'], symbol=e.q(r), reason='No catalyst'), 'rate_restricted'),
                'positive law': (positive_law, 'rate_restricted'), 'kinetic law': (hidden_law, 'rate_restricted'), 'two extents': (coupled, 'rate_restricted'),
                'constant amount': (constant_amount, 'rate_restricted'),
                'zero amount rate': (lambda e: e.add('zero', family='matter', sources=[self.out['components'][0]], symbol=e.q(sp.diff(n1, time)), reason='Steady amount'), 'rate_restricted'),
                'zero local consumption': (lambda e: e.add('zero', family='matter', sources=['matter.region.1.local'], symbol=e.q(author.local('c__region__1')), reason='No catalyst'), 'rate_restricted'),
                'one-sided local consumption': (lambda e: e.add('declare_domain', family='matter', sources=['matter.region.1.local'], symbol=e.q(author.local('c__region__1')),
                                                                domain='nonnegative', reason='Irreversible'), 'one_sided_direction'),
                'steady local density': (lambda e: e.add('change_dependencies', family='matter', sources=['matter.region.1.inventory'], symbol=e.q(author.local('rho__region__1')),
                                                         dependencies=[e.q(x) for x in author.XYZ], reason='Steady'), 'field_not_supported'),
                'local law of the source': (local_law, 'field_not_supported'), 'kinetic law through an alias': (aliased_law, 'rate_restricted'),
                'rate as a function of the state': (state_function, 'rate_restricted'), 'constant rate': (constant_rate, 'rate_restricted'),
                'integrated amount kept constant': (hidden_chain, 'rate_restricted'), 'square root of the rate': (square_root, 'one_sided_direction'),
                'reversible rate law': (reversible, 'rate_restricted'),
                'isothermal ideal gas at constant pressure': (gas_state, 'rate_restricted'),
                'no entropy production': (lambda e: e.thermo('declare_domain', self.out['production'], symbol=e.q(f('entropy_production_rate__region')), domain='zero', reason='Reversible'), 'rate_restricted'),
                'one-sided domain': (lambda e: self.domain(e, domain='nonnegative'), 'one_sided_direction'),
                'one-sided amount source': (lambda e: self.source_domain(e), 'one_sided_direction')}

    def slope_of(self, e, quantity, unit):
        """quantity = d(g0 a)/da: a constant, written with a derivative that the elimination does not read."""
        fields = {'family': 'thermodynamics'}
        e.add('declare_symbol', name='aa', unit='1', **fields)
        e.add('declare_symbol', name='g0', unit=unit, **fields)
        e.add('declare_function', name='gg', unit=unit, dependencies=['aa'], **fields)
        e.add('differentiate', sources=[e.author.relation('gg', 'g0*aa', 'Linear function', **fields)], symbol='aa', **fields)
        a = sp.Symbol('aa', real=True)
        e.author.relation(e.q(f(quantity)), e.q(sp.Derivative(sp.Function('gg')(a), a)), 'Constant', **fields)

    def two_way(self, e, backward):
        for name in ('forward', 'backward'):
            e.add('declare_function', name=name, unit='mol/s', dependencies=[e.q(time)])
        e.author.relation(e.q(f('reactionRate')), 'forward-backward', 'Net rate', kind='definition')
        law = 'operation.' + str(e.author.definition['cursor'])
        for name, domain in (('forward', 'positive'), ('backward', backward)):
            if backward:
                e.add('declare_domain', sources=[law], symbol=e.q(f(name)), domain=domain, reason='Elementary rate')

    def source_domain(self, e):
        g = f('g__region__1')
        source = next(k for k, n in e.author.result.graph.nodes.items() if k.startswith('operation.') and isinstance(n.equation, sp.Equality) and n.equation.lhs == f('c__region__1'))
        return e.add('declare_domain', sources=[source], symbol=e.q(f('c__region__1')), domain='nonnegative', reason='Consumption only')

    def test_a_restricted_rate_gives_no_condition_whatever_the_order(self):
        start = fork(self.d, number(self.out['directions'][0]))
        finished = again(start)
        self.condition(finished)
        for name, (record, code) in self.restrictions().items():
            with self.subTest(name=name, order='before the condition'):
                e = again(start)
                record(e)
                message = self.rejected(code, lambda: self.condition(e))
                if code == 'rate_restricted':
                    self.assertIn('not supported', message)
            with self.subTest(name=name, order='after the condition'):
                e = again(finished)
                self.rejected(code, lambda: record(e))

    def in_both_orders(self, d, out, record, code=None):
        """Record before and after the condition; the condition stays, or is refused with the code."""
        start = fork(d, number(out['directions'][0]))
        condition = lambda e: e.thermo('equilibrium_condition', out['production'], symbol=e.q(f('reactionRate')), domains=[out['sign'], *out['directions']], reason='Test')

        def before(e):
            record(e)
            return e.equation(condition(e))

        def after(e):
            row = condition(e)
            record(e)
            return e.equation(row)
        for order in (before, after):
            with self.subTest(order=order.__name__):
                e = again(start)
                if code:
                    self.rejected(code, lambda: order(e))
                else:
                    self.assertIsInstance(order(e), sp.Equality)

    def test_the_time_derivative_of_a_balance_adds_nothing(self):
        self.in_both_orders(self.d, self.out, lambda e: e.add('differentiate', sources=[self.out['components'][0]], symbol=e.q(time)))

        def constant_slope(e):
            row = e.add('differentiate', sources=[self.out['components'][0]], symbol=e.q(time))
            e.add('zero', sources=[row], symbol=e.q(sp.Derivative(f('n_1__region'), (time, 2))), reason='Constant rate')
        self.in_both_orders(self.d, self.out, constant_slope, 'field_not_supported')

    def test_a_positive_rate_constant_may_be_recorded_after_its_law(self):
        def mass_action(domain):
            def record(e):
                self.two_way(e, 'positive')
                e.add('declare_symbol', name='kf', unit='1/s')
                law = e.author.relation('forward', 'kf*' + e.q(f('n_1__region')), 'Mass action', kind='constitutive')
                e.add('declare_domain', sources=[law], symbol='kf', domain=domain, reason='Rate constant')
            return record
        self.in_both_orders(self.d, self.out, mass_action('positive'))
        self.in_both_orders(self.d, self.out, mass_action('negative'), 'rate_not_established')

    def test_two_fixed_state_quantities_determine_the_heat(self):
        d, out = region('isobaric heated')

        def bath(domain, *names):
            def record(e):
                for name, unit in (('P', 'Pa'), ('T', 'K')):
                    if name in names:
                        e.add('declare_symbol', family='thermodynamics', name=name + 'b', unit=unit)
                        e.author.relation(e.q(f(name + '__region')), name + 'b', 'Constant', kind='constitutive', family='thermodynamics')
                if domain:
                    e.add('declare_domain', family='energy', sources=['energy.region.rate-heat'], symbol=e.q(f('energy_heat_rate__region')), domain=domain, reason='Heat received')
            return record
        self.in_both_orders(d, out, bath(None, 'P', 'T'))
        self.in_both_orders(d, out, bath('positive', 'P'))
        self.in_both_orders(d, out, bath('positive', 'P', 'T'), 'one_sided_direction')
        self.in_both_orders(d, out, lambda e: self.slope_of(e, 'V__region', 'm3'), 'field_not_supported')

    def test_fluxes_at_two_fixed_state_quantities_take_both_signs(self):
        d, out = region('isobaric heated')

        def heat(right, functions, constants=()):
            """Q = right at constant T and P, with every named part positive."""
            def record(e):
                for name, unit in (('P', 'Pa'), ('T', 'K')):
                    e.add('declare_symbol', family='thermodynamics', name=name + 'b', unit=unit)
                    e.author.relation(e.q(f(name + '__region')), name + 'b', 'Constant', kind='constitutive', family='thermodynamics')
                for name, unit in functions:
                    e.add('declare_function', family='energy', name=name, unit=unit, dependencies=[e.q(time)])
                for name, unit in constants:
                    e.add('declare_symbol', family='energy', name=name, unit=unit)
                law = e.author.relation(e.q(f('energy_heat_rate__region')), right, 'Heat received', family='energy')
                for name in [n for n, _ in functions if n != 'I'] + [n for n, _ in constants]:
                    e.add('declare_domain', family='energy', sources=[law], symbol=name if name == 'Rel' else e.q(f(name)), domain='positive', reason='Positive')
            return record
        gains = [(name, 'W') for name in ('Qa', 'Qb')]
        self.in_both_orders(d, out, heat('Rel*I^2', [('I', 'A')], [('Rel', 'ohm')]), 'one_sided_direction')
        self.in_both_orders(d, out, heat('Qa+Qb', gains), 'one_sided_direction')
        self.in_both_orders(d, out, heat('Qa-Qb', gains))
        self.in_both_orders(d, out, heat('Qa+Qb-Qc', [*gains, ('Qc', 'W')]))

    def test_a_potential_of_temperature_and_pressure_is_an_equation_of_state(self):
        c, reference, energy, M = (sp.Symbol(name, real=True) for name in ('caloric_capacity__hot', 'T_reference__hot', 'u_reference__hot', 'molarMass_hot'))
        for pressure in ('{P}/P0', '{n}*Rg*{T}/({V}*P0)'):
            with self.subTest(pressure=pressure):
                e = again(wall()[0])
                q = {name: e.q(f(symbol + '__hot')) for name, symbol in (('T', 'T'), ('P', 'P'), ('V', 'V'), ('n', 'n_1'), ('mu', 'mu_1'))}
                q.update({name: e.q(symbol) for name, symbol in (('c', c), ('Tr', reference), ('ur', energy), ('M', M))})
                for name, unit in (('Rg', 'J/(mol*K)'), ('s0', 'J/(mol*K)'), ('P0', 'Pa')):
                    e.add('declare_symbol', family='thermodynamics', name=name, unit=unit)
                e.author.relation('{P}*{V}'.format(**q), '{n}*Rg*{T}'.format(**q), 'Ideal gas', kind='constitutive', family='thermodynamics')
                right = '{M}*({c}*({T}-{Tr})+{ur})+Rg*{T}-{T}*(({M}*{c}+Rg)*log({T}/{Tr})-Rg*log(' + pressure + ')+s0)'
                e.author.relation(q['mu'], right.format(**q), 'Ideal-gas potential', kind='constitutive', family='thermodynamics')
                self.assertTrue(any(n.rule == 'two_sided_inequality' for n in e.author.result.graph.nodes.values()))

    def test_a_fixed_pressure_in_a_heated_wall_region(self):
        e = again(wall()[0])
        e.add('declare_symbol', family='thermodynamics', name='Pb', unit='Pa')
        self.rejected('rate_restricted', lambda: e.author.relation(e.q(f('P__hot')), 'Pb', 'Rigid, with fixed amounts', family='thermodynamics'))

    def test_requests_at_the_same_time_share_the_results(self):
        class Slow(dict):
            """Leaves time between the question whether a key is present and its reading."""
            def __contains__(self, key):
                found = super().__contains__(key)
                clock.sleep(0.002)
                return found
        graph = mock.Mock(domains={}, nodes={})
        errors = []

        def request(start):
            try:
                for i in range(60):
                    found = admissibility.establish(graph, 'key', sp.Symbol('production' + str((start + i) % 70)), (), ())
                    self.assertEqual(found, 'level')
            except Exception as error:
                errors.append(repr(error))
        with mock.patch.object(admissibility, 'ESTABLISHED', Slow()), mock.patch.object(admissibility, '_establish', return_value='level'):
            threads = [threading.Thread(target=request, args=(7 * i,)) for i in range(12)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(errors, [])

    def test_a_kept_admission_is_not_served_in_another_context(self):
        from sympy.core.parameters import distribute
        from core.mathematics.preparation import preparation_policy
        graph, production = mock.Mock(domains={}, nodes={}), sp.Symbol('production')
        with mock.patch.dict(admissibility.ESTABLISHED, clear=True), mock.patch.object(admissibility, '_establish', return_value='level') as proof:
            ask = lambda: admissibility.establish(graph, 'key', production, (), ())
            ask(), ask()
            self.assertEqual(proof.call_count, 1)
            for context in (lambda: distribute(False), lambda: preparation_policy(cached=False), lambda: sp.assuming(sp.Q.positive(sp.Symbol('marker')))):
                before = proof.call_count
                with context():
                    ask()
                self.assertEqual(proof.call_count, before + 1)

    def test_a_premise_recorded_on_the_condition_row_is_a_premise(self):
        e = fork(self.d, number(self.out['directions'][0]))
        condition = self.condition(e)
        row = e.thermo('multiply', condition, right=e.q(f('reactionRate')))
        self.rejected('rate_restricted', lambda: e.thermo('zero', row, symbol=e.q(f('reactionRate')), reason='Frozen'))

    def test_a_harmless_relation_leaves_the_condition(self):
        e = fork(self.d, number(self.out['directions'][0]))
        self.condition(e)
        e.add('declare_function', name='density', unit='mol/(m3*s)', dependencies=[e.q(time)])
        e.add('declare_symbol', name='size', unit='m3')
        e.author.relation('density', e.q(f('reactionRate')) + '/size', 'Rate per volume', kind='definition')
        self.condition(e)
        # An extent, a heat release and the constant total mass follow the rate; they do not restrict it.
        r = e.q(f('reactionRate'))
        e.add('declare_function', name='extent', unit='mol', dependencies=[e.q(time)])
        e.add('declare_symbol', name='initial', unit='mol')
        e.add('declare_rate', symbol=e.q(f('extent')), right=r, reason='Extent of reaction')
        e.author.relation(e.q(f('n_1__region')), 'initial-extent', 'Amount from the extent')
        e.add('declare_function', name='heatOfReaction', unit='J/mol', dependencies=[e.q(time)])
        e.add('declare_function', name='release', unit='W', dependencies=[e.q(time)])
        e.author.relation('release', '-heatOfReaction*' + r, 'Heat release')
        e.add('declare_symbol', name='totalMass', unit='kg')
        e.author.relation(e.q(f('m_total__region')), 'totalMass', 'Closed region')
        self.condition(e)
        # A heat-transfer law fixes the heat, not the reaction rate.
        d, out = region('isobaric heated')
        e = fork(d, d.author.definition['cursor'])
        e.add('declare_symbol', family='energy', name='conductance', unit='W/K')
        e.add('declare_symbol', family='energy', name='bath', unit='K')
        e.author.relation(e.q(f('energy_heat_rate__region')), 'conductance*(bath-' + e.q(f('T__region')) + ')', 'Heating jacket', family='energy', kind='constitutive')
        author.equilibrium(e, out)

    def test_a_free_quantity_that_carries_the_rate_leaves_the_condition(self):
        # Third review: r = omega V as well as omega = r/V, and r = forward - backward with free elementary rates.
        e = fork(self.d, number(self.out['directions'][0]))
        e.add('declare_function', name='omega', unit='mol/(m3*s)', dependencies=[e.q(time)])
        law = e.author.relation(e.q(f('reactionRate')), 'omega*' + e.q(f('V__region')), 'Rate per volume', kind='definition')
        self.condition(e)
        self.rejected('one_sided_direction', lambda: e.add('declare_domain', sources=[law], symbol=e.q(f('omega')), domain='positive', reason='Irreversible'))
        e = fork(self.d, number(self.out['directions'][0]))
        self.two_way(e, 'positive')
        self.condition(e)
        # A later divisor becomes a stated premise of the condition.
        condition = 'operation.' + str(e.author.definition['cursor'])
        e.add('declare_symbol', name='contact', unit='1')
        e.add('declare_function', name='free', unit='mol/s', dependencies=[e.q(time)])
        law = e.author.relation('contact*free', e.q(f('reactionRate')), 'Contact')
        self.assertTrue(any('contact is nonzero' in a for a in e.author.result.graph.nodes[condition].assumptions))
        self.rejected('rate_restricted', lambda: e.add('declare_domain', sources=[law], symbol='contact', domain='zero', reason='No contact'))

    def test_recorded_ideal_gas_potentials_lead_to_the_mass_action_law(self):
        # Third review: the potentials and the equation of state may be recorded before the condition.
        def record(e):
            for name, unit in (('Rg', 'J/(mol*K)'), ('m10', 'J/mol'), ('m20', 'J/mol'), ('P0', 'Pa')):
                e.add('declare_symbol', family='thermodynamics', name=name, unit=unit)
            n, P, temperature = [e.q(f(f'n_{i}__region')) for i in (1, 2)], e.q(f('P__region')), e.q(f('T__region'))
            laws = [e.author.relation(e.q(f(f'mu_{i}__region')), f'm{i}0+Rg*{temperature}*log({P}*{n[i - 1]}/(({n[0]}+{n[1]})*P0))', 'Ideal gas', kind='constitutive',
                                      family='thermodynamics') for i in (1, 2)]
            e.author.relation(P + '*' + e.q(f('V__region')), f'({n[0]}+{n[1]})*Rg*{temperature}', 'Ideal gas', kind='constitutive', family='thermodynamics')
            return laws
        values = {'Rg': 8.314, 'm10': -5200.0, 'm20': -3100.0, 'P0': 1e5, 'T__region': 410.0, 'P__region': 2.3e5, 'n_1__region': 0.7}
        K = math.exp(-(2 * values['m20'] - values['m10']) / (values['Rg'] * values['T__region']))
        # Mass action, written here: (y2 P/P0)^2 = K y1 P/P0, solved for y2.
        p = values['P__region'] / values['P0']
        y2 = (-K + math.sqrt(K ** 2 + 4 * p * K)) / (2 * p)
        values['n_2__region'] = values['n_1__region'] * y2 / (1 - y2)
        for case in ('rigid adiabatic', 'isobaric heated'):
            with self.subTest(case=case):
                d, out = region(case)
                e = fork(d, number(out['directions'][0]))
                laws = record(e)
                row = author.equilibrium(e, out)[1]
                for i, law in enumerate(laws, 1):
                    row = e.substitute(row, law, f(f'mu_{i}__region'))
                residual = e.equation(row).lhs - e.equation(row).rhs
                at = lambda shift: float(residual.xreplace({q: sp.Float(values[str(q).split('(')[0]] * (shift if 'n_2' in str(q) else 1), 30)
                                                            for q in residual.atoms(sp.core.function.AppliedUndef, sp.Symbol) if q != time}))
                self.assertLess(abs(at(1)), 1e-8 * values['Rg'] * values['T__region'])
                self.assertGreater(abs(at(1.01)), 10.0)
        # A constant temperature is a bath when heat may enter.
        e.add('declare_symbol', family='thermodynamics', name='Tb', unit='K')
        e.author.relation(e.q(author.local('T__region')), 'Tb', 'Bath', kind='constitutive', family='thermodynamics')
        author.equilibrium(e, out)

    def test_coupled_rates_give_only_the_condition_of_the_overall_reaction(self):
        d, out = region('two reactions')
        e = fork(d, d.author.definition['cursor'])
        relation = e.author.relation(e.q(f('reactionRate2')), '-1*' + e.q(f('reactionRate1')), 'Coupled steps', kind='constitutive', family='thermodynamics')
        for index in (0, 1):
            self.rejected('rate_restricted', lambda: author.equilibrium(e, out, index))
        row = e.substitute(out['production'], relation, f('reactionRate2'))
        condition = e.equation(self.condition(e, row, 'reactionRate1', [out['sign'], out['directions'][0]]))
        self.assertEqual(sp.simplify(condition.lhs * f('T__region') - f('mu_3__region') + 2 * f('mu_2__region')), 0)

    def test_an_alias_of_a_state_quantity_is_not_a_rate(self):
        e = fork(self.d, number(self.out['directions'][0]))
        e.add('declare_function', family='thermodynamics', name='affinity', unit='J/mol', dependencies=[e.q(time)])
        relation = e.author.relation(e.q(f('mu_1__region')), 'affinity+2*' + e.q(f('mu_2__region')), 'Define the affinity', kind='definition', family='thermodynamics')
        row = e.substitute(self.out['production'], relation, f('mu_1__region'))
        free = e.thermo('declare_domain', row, symbol=e.q(f('affinity')), domain='real', reason='Test')
        self.rejected('rate_restricted', lambda: self.condition(e, row, 'affinity', [self.out['sign'], free]))

    def test_a_constant_is_not_a_process_rate(self):
        # Review N2: a constant symbol for the rate, or for the affinity.
        cases = [('mol/s', 'reactionRate', 'rc'), ('J/mol', 'mu_1__region', 'rc+2*' + self.d.q(f('mu_2__region')))]
        for unit, quantity, right in cases:
            with self.subTest(quantity=quantity):
                e = fork(self.d, number(self.out['directions'][0]))
                e.add('declare_symbol', family='thermodynamics', name='rc', unit=unit)
                relation = e.author.relation(e.q(f(quantity)), right, 'Alias', kind='definition', family='thermodynamics')
                row = e.substitute(self.out['production'], relation, f(quantity))
                free = e.thermo('declare_domain', row, symbol='rc', domain='real', reason='Test')
                self.rejected('process_direction', lambda: e.thermo('equilibrium_condition', row, symbol='rc', domains=[self.out['sign'], free], reason='Test'))

    def test_sources_that_create_mass_give_no_condition(self):
        # Review N4: a component that appears from nothing; and A = 2 B without a relation between the molar masses.
        d, out = author.reacting_region(True, True, ((0, 1),), ('real',))
        self.assertIn('reactionRate', self.rejected('mass_not_conserved', lambda: author.equilibrium(d, out)))
        with mock.patch.object(author.Deduction, 'conserve_mass', lambda *_: None):
            d, out = author.reacting_region(True, True, (NU,), ('real',))
        self.rejected('mass_not_conserved', lambda: author.equilibrium(d, out))
        d.author.relation('molarMass1', '2*molarMass2', 'Mass conservation', kind='constraint')
        author.equilibrium(d, out)
        self.rejected('mass_not_conserved', lambda: d.author.relation('molarMass1', '3*molarMass2', 'Another ratio', kind='constraint'))

    def test_a_heat_flux_is_not_closed_as_material(self):
        d, out = region('isobaric heated')
        e = fork(d, number(out['closed']))
        self.rejected('boundary_field', lambda: e.thermo('close_boundary', out['closed'], symbol=e.q(author.local('heat_flux_energy__region')), reason='Closed'))

    def test_the_law_needs_a_closed_region_without_volumetric_source(self):
        for code, fields in (('volumetric_source', {'omit': ('no_volume_source',)}), ('open_region', {'feed': True})):
            with self.subTest(code=code):
                e = author.Deduction(author.region_source(('region',), 2, **fields))
                self.rejected(code, lambda: e.declare_law('region'))

    def test_only_the_recorded_law_gives_the_sign(self):
        e = fork(self.d, number(self.out['directions'][0]))
        inventory = 'matter.region.1.inventory'
        density = author.local('rho__region__1')
        premise = e.add('declare_domain', sources=[inventory], symbol=e.q(density), domain='nonnegative', reason='A density')
        self.rejected('inequality_premise', lambda: e.add('integrate_inequality', sources=[inventory], domains=[premise]))
        by_hand = e.thermo('declare_domain', self.out['production'], symbol=e.q(f('entropy_production_rate__region')), domain='nonnegative', reason='By hand')
        self.rejected('inequality_premise', lambda: e.thermo('apply_inequality', self.out['production'], domains=[by_hand]))

    def test_one_partition_per_flux(self):
        e = fork(self.d, number(self.out['closed']))
        for name, unit in (('R1', 'W'), ('R2', 'W'), ('Ta', 'K'), ('Tb', 'K')):
            e.add('declare_function', family='thermodynamics', name=name, unit=unit, dependencies=[e.q(time)])
        flux = e.q(author.local('heat_flux_energy__region'))

        def surfaces(*rows):
            return [{'rate': e.q(f(rate)), 'temperature': e.q(f(temperature))} for rate, temperature in rows]

        def energy(rows):
            return e.add('partition_boundary', family='energy', sources=['energy.region.adiabatic-boundary'], symbol=flux, surfaces=rows, reason='Test')
        e.thermo('partition_boundary', self.out['closed'], symbol=flux, surfaces=surfaces(('R1', 'Ta'), ('R2', 'Tb')), reason='Test')
        self.assertEqual({p.domain for p in e.author.result.graph.domains.values() if p.quantity in (f('Ta'), f('Tb'))}, {'positive'})
        self.rejected('partition_conflict', lambda: energy(surfaces(('R1', 'Tb'))))
        energy(surfaces(('R2', 'Tb'), ('R1', 'Ta')))
        # Review N3: the same flux recorded as uniform in space keeps its partition.
        row = e.add('change_dependencies', family='energy', sources=['energy.region.adiabatic-boundary'], symbol=flux, dependencies=[e.q(time)], reason='Uniform')
        self.rejected('partition_conflict', lambda: e.add('partition_boundary', family='energy', sources=[row], symbol=e.q(f('heat_flux_energy__region')),
                                                          surfaces=surfaces(('R1', 'Tb')), reason='Test'))

    def test_wall_surfaces_have_the_temperature_of_the_region_in_contact(self):
        self.rejected('contact_temperature', lambda: author.heat_through_wall(swapped=True))
        d, out = wall()
        cut = next(i for i, op in enumerate(d.author.definition['operations']) if op['kind'] == 'partition_boundary')

        def split(names, *aliases, record_late=False):
            e = fork(d, cut)

            def record():
                for alias, target in aliases:
                    e.author.relation(alias, e.q(f(target)), 'Surface temperature', family='thermodynamics')
            for alias, _ in aliases:
                e.add('declare_function', family='thermodynamics', name=alias, unit='K', dependencies=[e.q(time)])
            if not record_late:
                record()
            return e.thermo('partition_boundary', out['wall_open'], symbol=e.q(author.local('heat_flux_energy__wall')), reason='Test',
                            surfaces=[{'rate': e.q(f(rate)), 'temperature': e.q(f(name))} for rate, name in zip(('hotFace', 'coldFace'), names)])
        # Review N3: aliases do not hide the swap, and a correct alias is recognised.
        self.rejected('contact_temperature', lambda: split(('Tx', 'Ty'), ('Tx', 'T__cold'), ('Ty', 'T__hot')))
        self.rejected('contact_temperature', lambda: split(('Tx', 'Ty'), ('Tx', 'T__hot'), ('Ty', 'T__cold'), record_late=True))
        split(('Tx', 'Ty'), ('Tx', 'T__hot'), ('Ty', 'T__cold'))
        split(('T__wall', 'T__wall'))       # a lumped wall: the films belong to the neighbouring regions

    def test_a_contact_recorded_after_the_partition_is_checked(self):
        d, out = wall()
        cut = number(out['production']['wall'])
        e = fork(d, cut)
        first = number(out['contact']['hot'])
        e.author.definition['operations'] = d.author.definition['operations'][:cut]
        self.assertEqual(e.author.definition['operations'][first - 1]['kind'], 'declare_relation')
        # A second contact that sends the cold face into the hot region contradicts its temperature.
        self.rejected('contact_temperature', lambda: e.author.relation(e.q(f('energy_heat_rate__hot')), 'coldFace', 'Wrong contact', family='energy'))

    def test_a_uniform_vector_stays_inside_the_boundary_integral(self):
        e = fork(self.d, number(self.out['closed']))
        row = e.thermo('change_dependencies', self.out['closed'], symbol=e.q(author.local('heat_flux_energy__region')), dependencies=[e.q(time)], reason='Uniform flux')
        self.rejected('nothing_uniform', lambda: e.thermo('factor_uniform', row))

    def test_positive_temperature_and_premises_are_current_rows(self):
        result, law = self.d.author.result, self.out['law']
        for key, quantity in ((law + '.temperature', author.local('T__region')), (law + '.region-temperature', f('T__region'))):
            self.assertEqual((result.graph.domains[key].quantity, result.graph.domains[key].domain), (quantity, 'positive'))
        for suffix in ('', '.flux', '.inventory', '.production', '.second-law', '.temperature', '.region-temperature'):
            self.assertIn(law + suffix, result.selected)
        closing = next(k for k, n in result.graph.nodes.items() if n.title.startswith('Boundary premise'))
        self.assertIn(closing, result.selected)

    def test_an_inequality_is_not_an_equation(self):
        e = fork(self.d, number(self.out['directions'][0]))
        for key in (self.out['inequality'], self.out['sign'], self.out['law'] + '.second-law'):
            for kind, fields in (('multiply', {'right': '-1'}), ('expand', {}), ('isolate', {'symbol': e.q(f('T__region'))}), ('volume_integrate', {})):
                self.assertIn('not an equation to manipulate', self.rejected(None, lambda: e.thermo(kind, key, **fields)))
            message = self.rejected(None, lambda: e.substitute(self.out['entropy'], key, f('entropy_production_rate__region')))
            self.assertIn('not an equation to manipulate', message)

    def test_the_inequality_needs_its_own_premise(self):
        e = fork(self.d, number(self.out['directions'][0]))
        self.rejected('inequality_premise', lambda: e.thermo('integrate_inequality', self.out['law'] + '.production', domains=self.out['directions']))
        self.rejected('inequality_premise', lambda: e.thermo('integrate_inequality', self.out['law'] + '.inventory', domains=[self.out['law'] + '.second-law']))
        self.rejected('inequality_quantity', lambda: e.thermo('apply_inequality', self.out['entropy'], domains=[self.out['sign']]))

    def test_an_unreduced_production_gives_no_condition(self):
        e = fork(self.d, number(self.out['directions'][0]))
        row = e.thermo('isolate', self.out['entropy'], symbol=e.q(f('entropy_production_rate__region')))
        self.rejected('production_not_reduced', lambda: e.thermo('equilibrium_condition', row, symbol=e.q(f('reactionRate')),
                                                               domains=[self.out['sign'], *self.out['directions']], reason='Test'))

    def test_a_rate_proportional_to_its_affinity_is_fixed_by_the_state(self):
        e = fork(self.d, self.before_direction)
        e.add('declare_symbol', name='kinetic', unit='J*s/mol2')
        relation = e.author.relation(e.q(f('mu_1__region')), '2*' + e.q(f('mu_2__region')) + '+kinetic*' + e.q(f('reactionRate')), 'Affinity proportional to the rate',
                                     family='thermodynamics', kind='constitutive')
        row = e.substitute(self.out['production'], relation, f('mu_1__region'))
        direction = self.domain(e, domain='real')
        self.rejected('rate_restricted', lambda: e.thermo('equilibrium_condition', row, symbol=e.q(f('reactionRate')),
                                                              domains=[self.out['sign'], direction], reason='Test'))

    def test_the_law_is_declared_once_with_its_own_region(self):
        e = fork(self.d, number(self.out['law']))
        self.rejected('entropy_balance_repeated', lambda: e.declare_law('region'))
        e = fork(self.d, number(self.out['law']) - 1)
        fields = {'symbol': e.q(f('S__region')), 'reason': 'Test'}
        self.rejected('entropy_first_law', lambda: e.thermo('declare_entropy_balance', 'thermodynamics.region.fundamental', relation='matter.region.1.local', **fields))
        self.rejected('entropy_inventory', lambda: e.thermo('declare_entropy_balance', 'thermodynamics.region.fundamental', relation='energy.region.local',
                                                           symbol=e.q(f('U__region')), reason='Test'))
        w, out = wall()
        w = fork(w, number(out['law']['hot']) - 1)
        self.rejected('entropy_first_law', lambda: w.thermo('declare_entropy_balance', 'thermodynamics.hot.fundamental', relation='energy.cold.local',
                                                           symbol=w.q(f('S__hot')), reason='Test'))

    def test_boundary_steps_need_a_boundary_flux_and_uniformity(self):
        law = number(self.out['law'])
        e = fork(self.d, law)
        self.rejected('boundary_field_absent', lambda: e.thermo('close_boundary', self.out['law'], symbol=e.q(author.local('velocity_energy__region')), reason='Test'))
        # The temperature leaves the integral only after its uniformity is recorded.
        e = fork(self.d, number(self.out['closed']))
        self.rejected('nothing_uniform', lambda: e.thermo('factor_uniform', self.out['closed']))
        self.rejected('integral_absent', lambda: e.heat('region', self.out['closed'], True))

    def test_a_virtual_variation_is_not_a_process(self):
        e = fork(self.d, 0)
        virtual = e.thermo('state_variation', 'thermodynamics.region.fundamental', symbol=e.q(f('V__region')), right='0', reason='Virtual, fixed volume')
        self.rejected('virtual_variation', lambda: e.thermo('process_rate', virtual, symbol=e.q(time), reason='Test'))
        self.rejected('no_state_differential', lambda: e.thermo('process_rate', self.first_law_row(e), symbol=e.q(time), reason='Test'))

    @staticmethod
    def first_law_row(e):
        return next(k for k, n in e.author.source.nodes.items() if n.family == 'thermodynamics' and isinstance(n.equation, sp.Equality)
                    and not n.equation.has(author_differential()))

    def test_malformed_records(self):
        e = fork(self.d, number(self.out['law']))
        law = self.out['law']
        good = [{'rate': e.q(f('S__region')), 'temperature': e.q(f('T__region'))}]
        for kind, fields in (('close_boundary', {'symbol': 'x'}), ('substitute_integral', {}), ('integrate_inequality', {'domains': [law, law + '.flux']}),
                             ('factor_uniform', {'surfaces': good}), ('partition_boundary', {'symbol': 'x', 'reason': 'r', 'surfaces': []}),
                             ('partition_boundary', {'symbol': 'x', 'reason': 'r', 'surfaces': good * 2}),
                             ('partition_boundary', {'symbol': 'x', 'reason': 'r', 'surfaces': [{'rate': 'x'}]})):
            with self.subTest(kind=kind):
                self.rejected(None, lambda: e.thermo(kind, law, **fields))
        self.rejected('unknown_quantity', lambda: e.thermo('close_boundary', law, symbol='absent', reason='r'))


def author_differential():
    from core.mathematics.operators import StateDifferential
    return StateDifferential


class History(unittest.TestCase):
    def test_product_path_undo_redo_and_changed_source(self):
        d, out = region('rigid adiabatic')
        a = d.author
        model = copy.deepcopy(a.model)
        model['motores']['equationWorkbench'] = a.definition
        report = describe(model)
        rows = {row['id']: row for row in report['equations']}
        self.assertEqual(rows[out['normalized']]['family'], 'thermodynamics')
        self.assertIn('geq', rows[out['inequality']]['latex'].replace(r'\ge ', r'\geq '))
        self.assertFalse(report['execution']['supported'])
        with self.assertRaises(MathematicsError):
            ensure_executable(model)     # Solve never runs the earlier system in its place

        def step(definition, kind):
            return edit_history(a.source, a.selected, a.locations, a.units, definition, {'kind': kind}, require_same_family=True, unit_resolver=_known_unit)
        undone = step(a.definition, 'undo')
        self.assertEqual((undone['cursor'], undone['operations']), (a.definition['cursor'] - 1, a.definition['operations']))
        self.assertEqual(step(undone, 'redo'), a.definition)

        changed = copy.deepcopy(a.definition)
        position = number(out['directions'][0]) - 1
        changed['operations'][position]['domain'] = 'nonzero'
        model['motores']['equationWorkbench'] = changed
        with self.assertRaisesRegex(MathematicsError, 'changed'):
            describe(model)              # the pinned premise of the condition is a different one


if __name__ == '__main__':
    unittest.main()
