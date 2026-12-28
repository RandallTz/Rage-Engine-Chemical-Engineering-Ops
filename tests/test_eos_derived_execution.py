"""F8b: volumes deduced through the shared recorded operations, closed and run with the cubic EOS packages.

The authors are those of the UNIFAC package closures (`derived_closure_inputs.py`): the same journals and Model
operations, with another selected package and species. References never call the package: the states are solved from
the 40-digit equations of `eos_reference.py` (the published state is only the start of that solve), the closed vessel is exact
in time (dU/dt = Q), its dew point is solved directly, and the open drum is integrated by DOP853 over those equations.
"""

import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path[:0] = [os.path.abspath(os.path.join(os.path.dirname(__file__), '..')), os.path.dirname(os.path.abspath(__file__))]

import derived_closure_inputs as inputs                                            # noqa: E402
from core.compilador.derived import DerivedSystem, LoweringError, resolve_system   # noqa: E402
from core.termodinamica import derivation, derived_bridge as bridge                # noqa: E402
from core.termodinamica.eos_closure import EOSSystem                               # noqa: E402
from eos_reaction_reference import (FIXED, ISOBARIC, NEGLECTED, UNIFORM_PRESSURE, deduction_premises, energy_premises,
                                    matter_premises)                               # noqa: E402
from eos_reference import Reference                                                # noqa: E402

PR, PSRK = 'peng-robinson-vdw1f', 'psrk-unifac'
BZ, TO, ME, WA, CO2 = '71-43-2', '108-88-3', '67-56-1', '7732-18-5', '124-38-9'
VESSEL = {'V': 0.15, 'm0': (1.0, 1.0), 'T0': 340.0, 'Q': 2.0e4}
INVENTORY = {f'thermodynamics.drum.component-{k}-{i}' for k in ('amount', 'mass') for i in (1, 2)}
FURTHER = {'vessel': INVENTORY, 'drum': INVENTORY | {
    'matter.drum.total-definition', 'Eq(level(t), liquid_volume__drum(t)/drumArea)', 'Eq(vapourMolarOutflow(t), ventCoefficient*phase_amount__drum__V(t))',
    'Eq(liquidMolarOutflow(t), sqrt(2)*dischargeCoefficient*orificeArea*sqrt(gravity*level(t))/phase_v__drum__L(t))',
    *(f'Contains({q}, Interval.open(0, oo))' for q in ('drumArea', 'orificeArea', 'dischargeCoefficient', 'gravity', 'level(t)'))}}
DRUM = dict(inputs.DRUM, T0=367.4, m0=(40.0, 60.0), zF=(0.5, 0.5), TF=350.0, tf=30.0)


def author(kind, package, species, data, **source):
    with mock.patch.multiple(inputs, PACKAGE_ID=package, ETHANOL=species[0], WATER=species[1]):
        return (inputs.author_vessel if kind == 'vessel' else inputs.author_drum)(data, **source)


def select(kind, authored, data, method, samples=11, rtol=1e-8):
    model = (inputs.select_vessel if kind == 'vessel' else inputs.select_drum)(*authored, data, method=method)
    model['estudio'].update(muestras=samples, rtol=rtol)
    return model


def series(result):
    return {row['id']: np.array(row['valores']) for row in result['series']}


def closure_row(system, result, key):
    closure = system.closures[0]
    q = next(q for q, k in closure.output_map if k == key)
    return series(result)[f'closure.{inputs.OWNER}.{system.ids[q]}']


class HeatedVessel:
    """Closed rigid two-phase vessel at constant duty until its liquid has evaporated."""

    data = {}

    def test_states_and_dew_event_against_reference(self):
        data = dict(VESSEL, **self.data, tf=self.tf)
        model = select('vessel', author('vessel', self.package, self.species, data), data, self.method)
        system = DerivedSystem(model)
        self.assertEqual((system.closures[0].spec, system.closures[0].describe()['mode']), ('UV', 'equilibrium'))
        result = resolve_system(system)
        self.assertEqual(result['estado'], 'resuelto')
        package = EOSSystem(self.package, self.species).package
        reference = Reference(package)
        n = np.asarray(data['m0']) / package.M
        times = np.array(result['ejes'][0]['valores'])
        ids = [row['quantityId'] for row in model['motores']['derivedExecution']['states']]
        U = series(result)['campo.' + ids[2]]
        self.assertLess(np.max(abs(U - U[0] - data['Q'] * times)), 1e-7 * data['Q'] * data['tf'])
        T, P, nL = (closure_row(system, result, k) for k in (('T',), ('P',), ('amount', 'L')))
        self.assertAlmostEqual(T[0], data['T0'], delta=1e-6)
        last = None
        for k, u in enumerate(U):
            start = bridge.close_state(self.package, self.species, n, 'UV', u, data['V'], seed=last)
            exact = reference.solve('UV', u, data['V'], n, start.native)
            self.assertLess(abs(T[k] / float(exact['T']) - 1), 1e-10)
            self.assertLess(abs(P[k] / float(exact['P']) - 1), 1e-9)
            self.assertLess(abs(nL[k] - (float(exact['amounts'][1]) if exact['nL'] else 0.0)), 1e-9 * n.sum())
            last = start if len(start.phases) == 2 else last
        # The liquid disappears when U reaches the dew state of this inventory in this volume.
        liquid = last.native.fases[1]
        dew = reference.dew(data['V'], n, last.T, liquid.v, liquid.x)
        events = [e for e in result['eventos'] if e['codigo'] == 'desaparicion_fase']
        self.assertEqual(len(events), 1)
        self.assertLess(abs(events[0]['valor'] - (float(dew['U']) - U[0]) / data['Q']), 1e-4)
        self.assertGreater(nL[0], 0)
        self.assertEqual(nL[-1], 0)
        check = next(v for v in result['verificaciones'] if v['id'] == 'thermodynamics.closure.' + inputs.OWNER)
        self.assertLessEqual(check['valor'], check['tolerancia'])


class PengRobinsonVessel(HeatedVessel, unittest.TestCase):
    package, species, method, tf = PR, (BZ, TO), 'rk45', 60.0


class PSRKVessel(HeatedVessel, unittest.TestCase):
    package, species, method, tf = PSRK, (ME, TO), 'bdf', 90.0


class CarbonDioxideVessel(HeatedVessel, unittest.TestCase):
    """CO2 is a PSRK record and not a catalog species: its molar mass comes from the package."""
    package, species, method, tf, data = PSRK, (CO2, TO), 'rk45', 60.0, {'m0': (4.0, 1.0)}


def drum_equations(package_id, species, data):
    """(rates(y), closure(y), start) of the drum over the high-precision two-phase equations; the donors, level and
    energy flows are written out here."""
    package = EOSSystem(package_id, species).package
    reference, M = Reference(package, digits=25), np.asarray(package.M)
    z = np.asarray(data['zF'])
    h_feed = float(reference.liquid(data['TF'], data['PF'], z)) / float(z @ M)
    w_feed = z * M / float(z @ M)
    n0 = np.asarray(data['m0']) / M
    start = package.estado('TP', data['T0'], data['P'], n0)
    assert len(start.fases) == 2
    last = {}

    def closure(y):
        """(T, [(amount, x, h, v)]) of vapour and liquid; the vapour is a small part of n, so that the start of the
        40-digit solve is the package state at these inputs. The solution itself uses the reference equations only."""
        n = np.asarray(y[:2]) / M
        guess = last['seed'] = bridge.close_state(package_id, species, n, 'PH', data['P'], y[2], seed=last.get('seed'))
        s = reference.solve('PH', data['P'], y[2], n, guess.native)
        nL = np.array([float(v) for v in s['nL']])
        nV = np.array([float(a - b) for a, b in zip(n, s['nL'])])
        return float(s['T']), [(m.sum(), m / m.sum(), float(H) / m.sum(), float(V) / m.sum())
                               for m, (V, H) in zip((nV, nL), s['phases'])]

    def rhs(t, y):
        _, ((amount, x, h, _), (NL, xL, hL, vL)) = closure(y)
        level = NL * vL / data['area']
        vent, drain = data['vent'] * amount, data['Cd'] * data['orifice'] * np.sqrt(2 * data['g'] * level) / vL
        dm = data['feed'] * w_feed - vent * x * M - drain * xL * M
        return [*dm, data['feed'] * h_feed - vent * h - drain * hL + data['Q']]

    return rhs, closure, start


def reference_drum(package_id, species, data, times, rtol):
    """DOP853 over `drum_equations`."""
    from scipy.integrate import solve_ivp
    rhs, closure, start = drum_equations(package_id, species, data)
    sol = solve_ivp(rhs, (0, times[-1]), [*data['m0'], start.H], method='DOP853', rtol=rtol, first_step=0.5, atol=[1e-9, 1e-9, 1e-2], t_eval=times)
    return sol.y, np.array([closure(y)[0] for y in sol.y.T])


class OpenDrum:
    """Feed, vent and orifice drum at prescribed pressure with both phases present."""

    def test_trajectory_against_reference_integration(self):
        data = dict(DRUM, **self.data)
        model = select('drum', author('drum', self.package, self.species, data), data, 'rk45', samples=7)
        system = DerivedSystem(model)
        self.assertEqual(system.closures[0].spec, 'PH')
        self.assertEqual(system.closures[0].inlets['feed']['phase'], 'liquid')
        result = resolve_system(system)
        self.assertEqual(result['estado'], 'resuelto')
        times = np.array(result['ejes'][0]['valores'])
        y, T = reference_drum(self.package, self.species, data, times, 1e-9)
        values = series(result)
        ids = [row['quantityId'] for row in model['motores']['derivedExecution']['states']]
        for k, bound in ((0, 1e-5), (1, 1e-5), (2, 1e-6 * abs(y[2]).max())):
            self.assertLess(np.max(abs(values['campo.' + ids[k]] - y[k])), bound)
        self.assertGreater(abs(y[0][-1] - y[0][0]), 0.1)                    # the inventory really moves
        self.assertLess(np.max(abs(closure_row(system, result, ('T',)) - T)), 2e-5)
        checks = {row['id']: row for row in result['verificaciones']}
        self.assertLess(checks['conservation.matter.' + inputs.OWNER + '.total']['valor'], 1e-8)


class PengRobinsonDrum(OpenDrum, unittest.TestCase):
    package, species, data = PR, (BZ, TO), {}


class PSRKDrum(OpenDrum, unittest.TestCase):
    package, species, data = PSRK, (ME, TO), {'T0': 337.8, 'TF': 320.0, 'tf': 5.0}


class PureVessel(unittest.TestCase):
    """The rigid heated vessel holding one species only: its saturation plateau and the end of its liquid."""

    def test_pure_toluene_boils_dry(self):
        data = dict(VESSEL, m0=(0.0, 1.0), tf=30.0)
        model = select('vessel', author('vessel', PR, (BZ, TO), data), data, 'rk45')
        system = DerivedSystem(model)
        result = resolve_system(system)
        self.assertEqual(result['estado'], 'resuelto')
        package = EOSSystem(PR, (TO,)).package
        reference, n = Reference(package), np.array([1.0]) / package.M
        ids = [row['quantityId'] for row in model['motores']['derivedExecution']['states']]
        U = series(result)['campo.' + ids[2]]
        T, nL = closure_row(system, result, ('T',)), closure_row(system, result, ('amount', 'L'))
        for t, u, liquid in zip(T, U, nL):
            start = bridge.close_state(PR, (TO,), n, 'UV', u, data['V'])
            exact = reference.solve('UV', u, data['V'], n, start.native)
            self.assertLess(abs(t / float(exact['T']) - 1), 1e-10)
            self.assertLess(abs(liquid - (float(exact['amounts'][1]) if exact['nL'] else 0.0)), 1e-8 * n[0])
        self.assertGreater(nL[0], 0)
        self.assertEqual(nL[-1], 0)
        self.assertEqual([e['codigo'] for e in result['eventos']].count('desaparicion_fase'), 1)


    def test_trace_and_cold_initial_states(self):
        """1e-7 kg of a second species, and pure water below half its critical temperature."""
        for species, m0, T0 in (((BZ, TO), (1e-7, 1.0), 360.0), ((BZ, WA), (0.0, 1.0), 300.0)):
            with self.subTest(species=species):
                data = dict(VESSEL, m0=m0, T0=T0, tf=2.0)
                system = DerivedSystem(select('vessel', author('vessel', PR, species, data), data, 'rk45', samples=3))
                self.assertEqual(sorted(system.closures[0].initial_signature), ['liquido-1', 'vapor-1'])
                result = resolve_system(system)
                self.assertEqual(result['estado'], 'resuelto')
                T = closure_row(system, result, ('T',))
                self.assertAlmostEqual(T[0], T0, delta=1e-6)
                self.assertGreater(T[-1], T0 + 1)


class SteadyDrum:
    """The same deduced drum rows at zero rate (steady Transform) with an EOS package."""

    def test_steady_root_has_zero_reference_rates(self):
        from core.compilador.steady import SteadySystem
        from test_steady_package_closure import steady_selection
        data = dict(DRUM, **self.data)
        dynamic = select('drum', author('drum', self.package, self.species, data), data, 'rk45')
        ids = [row['quantityId'] for row in dynamic['motores']['derivedExecution']['states']]
        seeds = dict(zip(ids, self.seeds))
        system = SteadySystem(steady_selection(dynamic, seeds, [(0.01, 'kg/s'), (0.01, 'kg/s'), (1000.0, 'W')]))
        result = system.solve()
        self.assertEqual(result['estado'], 'resuelto')
        values = {row['id']: row['valores'] for row in result['series']}
        root = np.array([float(values['steady.' + qid]) for qid in ids])
        rates, closure, _ = drum_equations(self.package, self.species, data)
        error = np.abs(rates(0.0, root))
        self.assertLess(max(error[:2]), 1e-9)                       # feed 0.5 kg/s
        self.assertLess(error[2], 1e-3)                             # duty 2e5 W
        q = system.closures.closures[0].T
        temperature = values['closure.' + next(k for k, v in system.quantities.items() if v == q)]
        self.assertAlmostEqual(float(temperature), closure(root)[0], delta=1e-7)


class PengRobinsonSteadyDrum(SteadyDrum, unittest.TestCase):
    package, species, data = PR, (BZ, TO), {}
    seeds = ((5.0, 0.0, 200.0, 10.0, 'kg'), (15.0, 0.1, 2000.0, 10.0, 'kg'), (-6e6, -5e9, 5e8, 1e7, 'J'))


class PSRKSteadyDrum(SteadyDrum, unittest.TestCase):
    package, species, data = PSRK, (ME, TO), PSRKDrum.data
    seeds = ((0.5, 0.02, 4.0, 1.0, 'kg'), (4.0, 0.2, 16.0, 1.0, 'kg'), (-1.2e6, -4e6, 4e5, 1e6, 'J'))


class PolicyAndRejections(unittest.TestCase):
    def test_partially_miscible_initial_states(self):
        """The initial energy comes from the certified flash at the datum, not from the metastable liquid."""
        data = dict(DRUM, T0=346.0, TF=300.0, zF=(1.0, 0.0), m0=(95.0, 5.0))
        system = DerivedSystem(select('drum', author('drum', PR, (BZ, WA), data), data, 'rk45'))
        closure = system.closures[0]
        self.assertEqual(sorted(closure.initial_signature), ['liquido-1', 'vapor-1'])
        self.assertAlmostEqual(closure.seed.T, 346.0, delta=1e-8)
        # All vapour at 350 K: the closure admits it (this drum itself needs a liquid level)
        n = np.array(data['m0']) / np.array(closure.molar_masses)
        energy = closure.initial_energy(n, data['P'], 350.0)
        self.assertEqual(closure.seed.phase_set, ('vapor-1',))
        self.assertAlmostEqual(bridge.close_state(PR, (BZ, WA), n, 'PH', data['P'], energy).T, 350.0, delta=1e-8)

    def test_single_liquid_policy_stops_when_vapour_would_form(self):
        policy = {'cantidad': 'monofasico', 'cambioInterno': 'prohibido', 'evaluacion': 'equilibrio_estable', 'tiposPermitidos': ['liquido']}
        data = dict(DRUM, T0=355.0, Q=4e5, tf=120.0)
        authored = author('drum', PR, (BZ, TO), data, vapour=False, policy=policy)
        system = DerivedSystem(select('drum', authored, data, 'rk45', rtol=1e-7))
        self.assertEqual(system.closures[0].describe()['mode'], 'single_phase')
        result = resolve_system(system)
        self.assertEqual(result['estado'], 'parcial')
        self.assertEqual([e['codigo'] for e in result['eventos'] if e['codigo'] == 'politica_incumplida'], ['politica_incumplida'])

    def test_two_phase_state_is_not_admitted_by_a_single_liquid_policy(self):
        policy = {'cantidad': 'monofasico', 'cambioInterno': 'prohibido', 'evaluacion': 'equilibrio_estable', 'tiposPermitidos': ['liquido']}
        with self.assertRaises(LoweringError) as caught:
            DerivedSystem(select('drum', author('drum', PR, (BZ, TO), DRUM, vapour=False, policy=policy), DRUM, 'rk45'))
        self.assertEqual(caught.exception.diagnostics[0]['code'], 'invalid_initial_domain')

    def test_liquid_liquid_initial_state(self):
        data = dict(DRUM, T0=320.0, TF=300.0, zF=(0.0, 1.0))
        with self.assertRaises(LoweringError) as caught:
            DerivedSystem(select('drum', author('drum', PR, (BZ, WA), data), data, 'rk45'))
        self.assertEqual(caught.exception.diagnostics[0]['code'], 'closure_unsupported_state')
        self.assertIn('liquid-liquid', str(caught.exception))

    def test_light_gas_takes_its_molar_mass_from_the_package(self):
        data = dict(VESSEL, m0=(4.0, 1.0), tf=1.0)
        system = DerivedSystem(select('vessel', author('vessel', PSRK, (CO2, TO), data), data, 'rk45'))
        self.assertEqual(tuple(system.closures[0].molar_masses), bridge.molar_masses(PSRK, (CO2, TO)))
        self.assertAlmostEqual(system.closures[0].molar_masses[0], 0.0440095, delta=1e-6)
        with self.assertRaises(LoweringError) as caught:                      # Peng-Robinson has no record of it
            DerivedSystem(select('vessel', author('vessel', PR, (CO2, TO), data), data, 'rk45'))
        self.assertEqual(caught.exception.diagnostics[0]['code'], 'unsupported_package')

    def test_leaving_the_temperature_window_is_a_structured_stop(self):
        data = dict(VESSEL, T0=960.0, Q=4e5, tf=60.0)
        result = resolve_system(DerivedSystem(select('vessel', author('vessel', PR, (BZ, TO), data), data, 'rk45', rtol=1e-6)))
        self.assertEqual(result['estado'], 'parcial')
        self.assertTrue(any(e['codigo'] == 'closure_out_of_domain' for e in result['eventos']))

    def test_premises_are_exactly_the_declared_ones(self):
        o = inputs.OWNER
        flows = lambda c: {f'Eq(q__feed__{c}(t), feedRate*inlet_mass_fraction_{c}__feed(t))',
                           f'Eq(q__liquid__{c}(t), molar_mass_{c}__drum*liquidMolarOutflow(t)*phase_present__drum__L(t)*phase_x_{c}__drum__L(t))',
                           f'Eq(q__vapour__{c}(t), molar_mass_{c}__drum*phase_present__drum__V(t)*phase_x_{c}__drum__V(t)*vapourMolarOutflow(t))'}
        heat = {'Eq(energy_heat_rate__drum(t), heatDuty)'}
        enthalpies = {'Eq(energy_average_0__feed(t), inlet_specific_enthalpy__feed(t))',
                      *(f'Eq(energy_average_0__{s}(t), phase_h__drum__{k}(t)/phase_M__drum__{k}(t))' for s, k in (('liquid', 'L'), ('vapour', 'V')))}
        uniform = NEGLECTED | {'presionUniforme'}
        for kind, data, matter, flow, energy, laws, flags in (
                ('vessel', dict(VESSEL, tf=1.0), ('terms', 'fixed', 'fixed-volume'), lambda c: set(), (*FIXED, *UNIFORM_PRESSURE), heat,
                 {'material': {'fija', 'restoImpermeable'}, 'energy': uniform, 'thermodynamic': set()}),
                ('drum', DRUM, ('terms',), flows, ISOBARIC, heat | enthalpies | flows(1) | flows(2),
                 {'material': {'restoImpermeable'}, 'energy': uniform | {'entalpia', 'presionPrescrita'}, 'thermodynamic': set()})):
            with self.subTest(kind=kind):
                rows, further, journals = deduction_premises(select(kind, author(kind, PSRK, (ME, TO), data), data, 'rk45'))
                for c in (1, 2):
                    self.assertEqual(rows[c - 1], matter_premises(o, c, *matter) | flow(c))
                self.assertEqual(rows[2], energy_premises(o, *energy) | laws)
                self.assertEqual(further, FURTHER[kind])
                self.assertEqual(journals, flags)

    def test_recorded_development_names_the_equation_of_state(self):
        for package, name in ((PR, 'Peng–Robinson'), (PSRK, 'PSRK')):
            model = author('vessel', package, (BZ, TO), dict(VESSEL, tf=1.0))[0].model
            steps = derivation.describe_volume(model['motores']['thermodynamicDerivation'], inputs.OWNER, True)['steps']
            cubic = [s for s in steps if s['id'].endswith('.cubic')]
            self.assertEqual(len(cubic), 1)
            self.assertIn(name, cubic[0]['title'])
            self.assertFalse(any(s['id'].endswith('.activity-potential') for s in steps))
            endings = {s['id'].rsplit('.', 1)[-1] for s in steps}
            self.assertLessEqual({'pure-attraction', 'binary-interaction' if package == PR else 'excess-gibbs'}, endings)


if __name__ == '__main__':
    unittest.main()
