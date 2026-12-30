"""Gas outlet deduced from the momentum balance (F4): recorded steps, flow law, validity limits.

The flow is compared with quadrature of the axial balance and with the Saint-Venant-Wantzel nozzle formula, both
written here. The run limits are compared with the critical pressure ratio of a perfect gas.
"""
import json
import math
import unittest

import numpy as np
import sympy as sp

from gas_outlet_inputs import _datum, OWNER, POT, T, author_pot, select_pot
from core.balances import momentum_derivation as momentum
from core.compilador.derived import DerivedSystem, LoweringError, resolve_system
from core.mathematics.graph import solve_unique
from core.modelo.operation_journal import JournalError

FLUX = f'momentum.{OWNER}.expansion.mass-flux'
STEPS = ('steady', 'axis', 'force', 'isentrope', 'gas', 'density', 'momentum', 'gradient', 'integral', 'reference', 'reference-value',
         'reference-collected', 'constant', 'energy', 'outlet-pressure', 'outlet-temperature', 'outlet-density', 'outlet-energy',
         'outlet-speed', 'sound-speed', 'flux-definition', 'mass-flux')


def series(result, name):
    return next(np.array(row['valores'], dtype=float) for row in result['series'] if row['nombre'].startswith(name + '('))


class ExponentialIsolation(unittest.TestCase):
    x, k, b, d = sp.symbols('x k b d', real=True)

    def test_one_real_exponential_is_solved_with_its_conditions(self):
        solution, conditions = solve_unique(sp.Eq(self.d, self.k * sp.exp(self.b * self.x)), self.x)
        values = {self.d: 7., self.k: 2., self.b: -3.}
        self.assertAlmostEqual(float(solution.subs(values)), math.log(3.5) / -3, places=14)
        self.assertEqual(set(conditions), {sp.Ne(self.k, 0), sp.Ne(self.b, 0), sp.Gt(self.d / self.k, 0)})

    def test_other_transcendental_forms_stay_refused(self):
        x = self.x
        for left in (sp.exp(x) + x, sp.exp(x) + sp.exp(2 * x + self.b), sp.exp(x**2), sp.sin(x)):
            with self.subTest(left=left), self.assertRaises(JournalError):
                solve_unique(sp.Eq(left, self.d), x)


class OutletAssumptions(unittest.TestCase):
    ORDER = ('pressureStress', 'massContinuity', 'negligibleViscousStress', 'negligibleBodyForce', 'zeroVelocityY', 'zeroVelocityZ',
             'zeroLocalAccumulation', 'isentropicExpansion', 'stagnantInterior', 'subsonicOutlet')

    def journal(self, flags):
        value = momentum.edit_journal({'format': momentum.FORMAT, 'version': 1, 'volumes': {}}, OWNER, {'kind': 'start'})
        for flag in flags:
            value = momentum.edit_journal(value, OWNER, {'kind': 'set_assumption', 'name': flag, 'value': True})
        return value

    def test_each_assumption_needs_the_earlier_ones(self):
        for missing in self.ORDER[:-1]:
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                self.journal(f for f in self.ORDER if f != missing)

    def test_an_expanding_stream_keeps_its_convection_and_density(self):
        for flag in ('negligibleConvection', 'referenceDensity'):
            with self.subTest(flag=flag), self.assertRaises(ValueError):
                self.journal((*self.ORDER, flag))


class GasOutlet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.author, cls.out = author_pot()

    def run_case(self, **changes):
        data = dict(POT, **changes)
        return data, resolve_system(DerivedSystem(select_pot(self.author, dict(self.out, data=data))))

    def refused(self, model):
        with self.assertRaises(LoweringError) as caught:
            DerivedSystem(model)
        return caught.exception.diagnostics[0]

    # --- deduction ---------------------------------------------------------------------------------------------
    def test_every_step_starts_from_the_local_balance(self):
        nodes = self.author.source.nodes
        prefix = f'momentum.{OWNER}.'
        self.assertEqual([s for s in STEPS if prefix + 'expansion.' + s not in nodes], [])
        seen, pending = set(), [FLUX]
        while pending:
            key = pending.pop()
            if key not in seen:
                seen.add(key)
                pending.extend(nodes[key].inputs)
        self.assertIn(prefix + 'local.x', seen)
        self.assertIn(prefix + 'expansion.steady', seen)
        roots = {k for k in seen if 'expansion.' in k and not nodes[k].inputs}
        self.assertEqual(roots, {prefix + 'expansion.' + s for s in ('isentrope', 'gas', 'flux-definition')})

    def test_flux_equals_the_integrated_balance_and_the_nozzle_formula(self):
        from scipy.integrate import quad
        f = lambda name: sp.Function(name + '__' + OWNER)(T)  # noqa: E731
        kappa = next(s for s in self.author.source.nodes[FLUX].equation.rhs.free_symbols if s.name.startswith('kappa'))
        p_r, rho_r, p_e = f('p_r'), f('rho_r'), f('p_exterior')
        law = sp.lambdify((p_r, rho_r, p_e, kappa), self.author.source.nodes[FLUX].equation.rhs, 'math')
        for k in (1.1, 1.33, 1.4, 1.66):
            critical = (2 / (k + 1))**(k / (k - 1))
            for ratio in (critical, .75, .95, .9999):
                P, density = 1.8e5, 1.1
                rho = lambda p: density * (p / P)**(1 / k)  # noqa: E731, B023
                kinetic = quad(lambda p: 1 / rho(p), ratio * P, P, epsabs=0, epsrel=1e-12)[0]
                formula = math.sqrt(2 * k / (k - 1) * P * density * (ratio**(2 / k) - ratio**((k + 1) / k)))
                value = law(P, density, ratio * P, k)
                self.assertAlmostEqual(value / (rho(ratio * P) * math.sqrt(2 * kinetic)), 1, delta=1e-9)
                self.assertAlmostEqual(value / formula, 1, delta=1e-10)

    # --- admission ---------------------------------------------------------------------------------------------
    def test_a_prescribed_flow_is_refused(self):
        model = select_pot(self.author, self.out)
        selection = model['motores']['derivedExecution']
        flux = next(r for r in selection['reconstructions'] if r['equationId'] == FLUX)
        selection['reconstructions'].remove(flux)
        selection['parameters'][flux['quantityId']] = _datum(model, 'solve.G', 1., 'kg/(m2*s)')
        found = self.refused(model)
        self.assertEqual((found['code'], found['equationId']), ('unsupported_momentum_regime', FLUX))

    def test_a_published_flux_beside_a_prescribed_flow_is_refused(self):
        found = self.refused(select_pot(*author_pot(prescribed=('matter', 'energy'))))
        self.assertEqual((found['code'], found['equationId']), ('unsupported_momentum_regime', FLUX))

    def test_matter_and_energy_cannot_leave_with_different_flows(self):
        for family in ('matter', 'energy'):
            with self.subTest(prescribed=family):
                self.assertEqual(self.refused(select_pot(*author_pot(prescribed=(family,))))['code'], 'stream_law_conflict')

    def test_laws_that_do_not_describe_this_vessel_are_refused(self):
        both = ('matter', 'energy')
        cases = {
            'interior pressure of another state': (dict(wrong={'p_r': '1.2*{}'}), 'p_r__drum'),
            'twice the vapour density': (dict(wrong={'rho_r': '2*{}'}), 'rho_r__drum'),
            'negative discharge coefficient': (dict(wrong={'W': '-{}'}), 'opposite'),
            'liquid through the gas outlet': (dict(wrong={'phase': 'L'}), 'rho_r__drum'),
            'flux only in a heat law': (dict(prescribed=both, wrong={'heat': 'heatDuty+outletMassFlow*heatDuty/declaredFlow/1000000000'}), 'No stream'),
            'declared flow plus a trace of the flux': (dict(prescribed=both, wrong={'declared': '(declaredFlow+outletMassFlow/1000000000)'}), 'another flow'),
            'exterior pressure from the masses of the vessel': (dict(wrong={'p_exterior': '{}*<m1>/<m>'}), 'exterior pressure'),
            'exterior pressure from the energy of the vessel': (dict(wrong={'p_exterior': '<U>/<V>'}), 'exterior pressure'),
            'factor with a threshold outside the sampled states': (dict(wrong={'W': '{}*min(100000000*<x3>,1)'}), 'its factor depends on phase_x'),
        }
        for name, (options, text) in cases.items():
            with self.subTest(case=name):
                found = self.refused(select_pot(*author_pot(**options)))
                self.assertEqual(found['code'], 'unsupported_momentum_regime', found)
                self.assertIn(text, found['message'])

    def test_a_wrong_enthalpy_or_composition_is_refused(self):
        for changes, code in (({'h': '3*{}/2'}, 'stream_enthalpy_mismatch'), ({'h': '0*{}'}, 'stream_enthalpy_mismatch'),
                              ({'x': '{}*{}'}, 'stream_composition_mismatch')):
            with self.subTest(changes=changes):
                self.assertEqual(self.refused(select_pot(*author_pot(wrong=changes)))['code'], code)

    def test_a_correct_law_in_another_form_is_admitted(self):
        for changes in ({'rho_r': '<sum x M>/<v>'}, {'W': '({})/2+({})/2'}, {'W': '{}*<G>/<G>'},
                        {'W': '{}*heatDuty/abs(heatDuty)'}, {'h': '2*{}/2'}):
            with self.subTest(changes=changes):
                DerivedSystem(select_pot(*author_pot(wrong=changes)))

    def test_the_flux_substituted_in_the_balances_is_the_same_law(self):
        DerivedSystem(select_pot(*author_pot(substituted=True)))
        found = self.refused(select_pot(*author_pot(substituted=True, wrong={'W': '{}*min(100000000*<x3>,1)'})))
        self.assertEqual((found['code'], 'its factor depends on' in found['message']), ('unsupported_momentum_regime', True), found)

    def test_a_liquid_drain_beside_the_gas_outlet_closes_the_mass(self):
        data = dict(POT, T0=368., W=1e-3, tf=20., samples=321)
        result = resolve_system(DerivedSystem(select_pot(*author_pot(data, drain=True))))
        self.assertEqual(result['estado'], 'resuelto')
        mass, W, t = sum(series(result, f'm__drum__{i}') for i in (1, 2, 3)), series(result, 'outletMassFlow'), np.linspace(0, 20, 321)
        self.assertGreater(W[-1], W[0])
        # The trapezoidal sum of the published flow differs by 2.2e-6 kg with 41 samples and 8.6e-8 kg with 321.
        gas = np.sum((W[1:] + W[:-1]) / 2 * np.diff(t))
        self.assertAlmostEqual(mass[0] - mass[-1], gas + data['W'] * 20, delta=1e-4 * gas)

    def test_a_saved_journal_without_the_outlet_assumption_still_runs(self):
        from derived_momentum_inputs import author_outlet, select_outlet
        model = select_outlet(*author_outlet())
        self.assertNotIn('subsonicOutlet', json.dumps(model['motores']['momentumDerivation']))
        model['datos'][model['estudio']['tiempoId']]['declaracion']['texto'] = '0.01'
        self.assertEqual(resolve_system(DerivedSystem(model))['estado'], 'resuelto')

    def test_the_coefficient_keeps_its_range(self):
        found = self.refused(select_pot(self.author, dict(self.out, data=dict(POT, Cd=.6))))
        self.assertEqual(found['code'], 'invalid_initial_domain')
        self.assertIn('dischargeCoefficient', found['message'])

    def test_an_initial_reversed_or_choked_outlet_is_refused(self):
        for P0 in (101300., 2.2e5):
            with self.subTest(P0=P0), self.assertRaises(LoweringError) as caught:
                self.run_case(P0=P0)
            found = caught.exception.diagnostics[0]
            self.assertEqual((found['code'], found['equationId']), ('invalid_initial_domain', FLUX))

    # --- located stops -----------------------------------------------------------------------------------------
    def test_a_cooled_vessel_stops_when_the_flow_would_reverse(self):
        data, result = self.run_case(T0=300., Q=-2000., tf=20., samples=5)
        self.assertEqual((result['estado'], result['eventos'][-1]['codigo']), ('parcial', 'derived_validity'))
        self.assertAlmostEqual(series(result, 'P__drum')[-1], data['Pext'], delta=1e-3)
        self.assertLess(series(result, 'outletMassFlow')[-1], 1e-7)

    def test_a_small_opening_stops_at_the_speed_of_sound(self):
        data, result = self.run_case(T0=368., area=1e-6, tf=400., samples=41)
        self.assertEqual((result['estado'], result['eventos'][-1]['codigo']), ('parcial', 'derived_validity'))
        k = data['kappa']
        critical = data['Pext'] * ((k + 1) / 2)**(k / (k - 1))
        self.assertAlmostEqual(series(result, 'P__drum')[-1] / critical, 1, delta=1e-6)
        self.assertGreater(result['eventos'][-1]['valor'], 0)


if __name__ == '__main__':
    unittest.main()
