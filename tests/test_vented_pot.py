"""Vented pot against a sealed vessel (F4): the same heated water and air, with and without a gas outlet.

Both runs are compared with the independent integration of gas_outlet_inputs.Reference (own equations and SciPy), and
their balances are closed again from the published series alone.
"""
import unittest

import numpy as np

from gas_outlet_inputs import COMPONENTS, OWNER, POT, Reference, author_pot, select_pot
from core.compilador.derived import DerivedSystem, resolve_system

CASES = {'open': dict(POT, samples=601), 'sealed': dict(POT, tf=300., samples=31)}


class VentedPot(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.models, cls.runs, cls.references = {}, {}, {}
        for name, data in CASES.items():
            cls.models[name] = select_pot(*author_pot(data, outlet=name == 'open'))
            result = resolve_system(DerivedSystem(cls.models[name]))
            cls.runs[name] = {'result': result, 't': np.array(result['ejes'][0]['valores'], dtype=float),
                              **{row['nombre'].split('(')[0]: np.array(row['valores'], dtype=float) for row in result['series']}}
            cls.references[name] = Reference(data, name == 'open')

    def value(self, case, name):
        return self.runs[case][f'{name}__{OWNER}']

    def test_only_the_boundary_and_its_equations_differ(self):
        one, two = self.models['open'], self.models['sealed']
        self.assertEqual(one['termodinamica'], two['termodinamica'])
        for key in ('componenteIds', 'frontera', 'inicial', 'termodinamica'):
            self.assertEqual(one['volumenes'][0][key], two['volumenes'][0][key])
        shared = set(one['datos']) & set(two['datos'])
        self.assertEqual({k for k in shared if one['datos'][k]['declaracion'] != two['datos'][k]['declaracion']}, {'solve.tf'})
        self.assertEqual(set(one['datos']) ^ set(two['datos']), {'solve.Cd', 'solve.A', 'solve.Pext', 'solve.kappa'})
        self.assertEqual((len(one['corrientes']), len(two['corrientes'])), (1, 0))

    def test_both_runs_complete(self):
        for name, run in self.runs.items():
            self.assertEqual(run['result']['estado'], 'resuelto', name)
            self.assertEqual(run['t'][-1], CASES[name]['tf'])

    def test_states_match_the_independent_integration(self):
        for name, times in (('open', [0., 5., 100., 250., 300., 350., 400., 500., 600.]), ('sealed', [0., 100., 200., 300.])):
            y, T, P, _ = self.references[name].integrate(np.array(times))
            at = [int(np.argmin(abs(self.runs[name]['t'] - t))) for t in times]
            self.assertLess(np.max(abs(self.runs[name]['t'][at] - times)), 1e-9)
            with self.subTest(case=name):
                self.assertLess(np.max(abs(self.value(name, 'T')[at] - T)), 1e-5)
                self.assertLess(np.max(abs(self.value(name, 'P')[at] / P - 1)), 1e-7)
                self.assertLess(np.max(abs(self.runs[name][f'm__{OWNER}__1'][at] - y[0])), 1e-7)
                for i in (2, 3):
                    self.assertLess(np.max(abs(self.runs[name][f'm__{OWNER}__{i}'][at] - y[i - 1])), 1e-10)
                self.assertLess(np.max(abs(self.value(name, 'U')[at] - y[3])), 1e-2)

    def test_the_pressures_separate_only_through_the_boundary(self):
        both = [int(np.argmin(abs(self.runs[n]['t'] - 300.))) for n in ('open', 'sealed')]
        self.assertEqual(self.value('open', 'P')[0], self.value('sealed', 'P')[0])
        self.assertLess(self.value('open', 'P')[both[0]] - POT['Pext'], 10.)
        self.assertGreater(self.value('sealed', 'P')[both[1]], 1.8e5)

    def test_boiling_water_without_air_follows_its_saturation_pressure(self):
        run, reference = self.runs['open'], self.references['open']
        late = run['t'] >= 550.
        self.assertLess(np.max(abs(run[f'm__{OWNER}__2'][late])), 1e-12)
        T, P = self.value('open', 'T')[late], self.value('open', 'P')[late]
        water = reference.records[0]
        self.assertLess(np.max(abs(P / (water.psat[5] * np.exp([reference._wagner(t) for t in T])) - 1)), 1e-6)
        # The opening needs a pressure difference to pass the vapour, so the water boils above its normal boiling point.
        self.assertGreater(P[-1], 1.2 * POT['Pext'])
        self.assertLess(np.ptp(T), .1)

    def test_mass_and_energy_close_from_the_published_series(self):
        run = self.runs['open']
        t, W = run['t'], run['outletMassFlow']
        # The first pressure relief lasts milliseconds, below the output interval: the sums start at the second point.
        t, W = t[1:], W[1:]
        cumulative = lambda f: np.concatenate([[0.], np.cumsum((f[1:] + f[:-1]) / 2 * np.diff(t))])  # noqa: E731
        mass = sum(run[f'm__{OWNER}__{i}'] for i in COMPONENTS)[1:]
        lost = cumulative(W)
        self.assertGreater(lost[-1], .15)
        self.assertLess(np.max(abs(mass + lost - mass[0])), 1e-4 * lost[-1])
        h = (run[f'phase_h__{OWNER}__V'] / run[f'phase_M__{OWNER}__V'])[1:]
        U = self.value('open', 'U')[1:]
        self.assertLess(np.max(abs(U + cumulative(W * h) - U[0] - POT['Q'] * (t - t[0]))), 5e-6 * POT['Q'] * t[-1])
        sealed = self.runs['sealed']
        for i in COMPONENTS:
            self.assertLess(np.ptp(sealed[f'm__{OWNER}__{i}']), 1e-12)
        gain = self.value('sealed', 'U') - self.value('sealed', 'U')[0]
        self.assertLess(np.max(abs(gain - POT['Q'] * sealed['t'])), 1e-5)


if __name__ == '__main__':
    unittest.main()
