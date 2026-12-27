"""F8b: cubic EOS packages in `core.termodinamica.derived_bridge` (closures, sensitivities, indicators, rejections).

References: a 40-digit Peng-Robinson and PSRK that share only parameters with the package (`eos_reference.py`), and the
package's certified TP flash. The Newton closure must find these states itself: `PaqueteEOS.estado`, its bracketed
fallback, is disabled for UV and PH while they are checked.
"""

import os
import sys
import unittest
from unittest import mock

import numpy as np

sys.path[:0] = [os.path.abspath(os.path.join(os.path.dirname(__file__), '..')), os.path.dirname(os.path.abspath(__file__))]

from core.termodinamica import derived_bridge as b                                # noqa: E402
from core.termodinamica.eos_closure import EOSSystem                               # noqa: E402
from core.termodinamica.eos_package import PaqueteEOS                              # noqa: E402
from eos_reference import Reference                                                # noqa: E402

PR, PSRK = 'peng-robinson-vdw1f', 'psrk-unifac'
BZ, TO, ME, CO2, ET, WA = '71-43-2', '108-88-3', '67-56-1', '124-38-9', '64-17-5', '7732-18-5'
N3 = (1.0, 2.0, 1.0)
# package, species, T, P, phases of the certified TP flash
STATES = [(PR, (BZ, TO), 300.0, 1e5, 1), (PR, (BZ, TO), 372.0, 1e5, 2), (PR, (BZ, TO), 450.0, 2e5, 1),
          (PR, (BZ, TO), 550.0, 3e6, 1), (PR, (BZ, TO), 620.0, 6e6, 1), (PR, (BZ, TO, ET), 362.0, 1e5, 2),
          (PR, (BZ,), 320.0, 1e5, 1), (PSRK, (ME, TO), 350.0, 1e5, 2), (PSRK, (ME, TO), 480.0, 2.9e6, 1),
          (PSRK, (CO2, ET), 330.0, 3e6, 2), (PSRK, (CO2, ET), 313.15, 7e6, 1)]
_estado = PaqueteEOS.estado


def only_tp(self, spec, *args, **kwargs):
    if spec != 'TP':
        raise AssertionError(f'the bracketed {spec} flash was called')
    return _estado(self, spec, *args, **kwargs)


def flash(package, species, T, P):
    n = np.array(N3[:len(species)])
    system = EOSSystem(package, species)
    return system.package, n, _estado(system.package, 'TP', T, P, n)


class Closures(unittest.TestCase):
    def test_uv_and_ph_recover_certified_states_and_reference(self):
        for package, species, T, P, count in STATES:
            pk, n, e = flash(package, species, T, P)
            self.assertEqual(len(e.fases), count)
            reference = Reference(pk)
            for spec, a, c in (('PH', P, e.H), ('UV', e.U, e.V)):
                with self.subTest(package=package, species=species, T=T, spec=spec), mock.patch.object(PaqueteEOS, 'estado', only_tp):
                    st = b.close_state(package, species, n, spec, a, c)
                    self.assertTrue(st.certificate['certified'])
                    self.assertEqual(st.phase_set, tuple(sorted(f.id for f in e.fases)))
                    self.assertLess(abs(st.T / T - 1), 1e-10)
                    self.assertLess(abs(st.P / P - 1), 1e-9)
                    exact = reference.solve(spec, a, c, n, e)
                    self.assertLess(abs(float(st.T / exact['T'] - 1)), 1e-11)
                    self.assertLess(abs(float(st.P / exact['P'] - 1)), 1e-9)       # a dense liquid: P is stiff in V
                    self.assertLess(abs(float(st.V / exact['V'] - 1)), 1e-10)
                    for f, amount in zip(st.native.fases, exact['amounts']):
                        self.assertLess(abs(float(f.n - amount)) / n.sum(), 1e-10)

    def test_seed_changes_the_cost_only(self):
        for species, T, P in (((BZ, TO), 372.0, 1e5), ((BZ, TO), 366.0, 1e5), ((BZ, TO), 450.0, 2e5)):
            _, n, e = flash(PR, species, T, P)
            for start in (330.0, 372.0, 420.0):
                _, _, other = flash(PR, species, start, 1.3e5)
                for spec, a, c, a0, c0 in (('UV', e.U, e.V, other.U, other.V), ('PH', P, e.H, 1.3e5, other.H)):
                    with self.subTest(T=T, start=start, spec=spec), mock.patch.object(PaqueteEOS, 'estado', only_tp):
                        seed = b.close_state(PR, species, n, spec, a0, c0)
                        st = b.close_state(PR, species, n, spec, a, c, seed=seed)
                        self.assertLess(abs(st.T - T), 1e-8)
                        self.assertEqual(len(st.phases), len(e.fases))

    def test_trace_phase_next_to_the_dew_point(self):
        """The event locator closes states arbitrarily near a boundary: the lesser phase shrinks to zero smoothly."""
        n = np.array([12.8, 10.85])
        V = 0.15
        amounts = []
        with mock.patch.object(PaqueteEOS, 'estado', only_tp):
            lo, hi = 2.4e5, 2.9e5                       # two phases, one phase
            for _ in range(22):
                mid = 0.5 * (lo + hi)
                st = b.close_state(PR, (BZ, TO), n, 'UV', mid, V)
                lo, hi = (mid, hi) if len(st.phases) == 2 else (lo, mid)
            for gap in (1e3, 1e2, 1e1):
                st = b.close_state(PR, (BZ, TO), n, 'UV', hi - gap, V)
                amounts.append(st.liquid_amount / gap)
        self.assertLess(max(amounts) / min(amounts) - 1, 0.03)       # proportional to the distance

    def test_anchor_shifts_energies_only(self):
        _, n, e = flash(PR, (BZ, TO), 372.0, 1e5)
        shift = float(n @ np.array(b.species_caloric(PR, (BZ, TO), 372.0, 1e5, anchor='gas')['shift']))
        self.assertGreater(abs(shift), 1e4)
        st = b.close_state(PR, (BZ, TO), n, 'UV', e.U + shift, e.V, anchor='gas')
        self.assertLess(abs(st.T - 372.0), 1e-8)
        self.assertLess(abs(st.H - e.H - shift), 1e-6 * abs(shift))

    def test_unifac_dispatch_is_unchanged(self):
        from core import mezclas
        system = mezclas.Sistema('unifac-dortmund-public', [ET, WA])
        direct = system.equilibrio_PH(101325.0, -7e4, np.array([1.0, 1.0]))
        st = b.close_state('unifac-dortmund-public', (ET, WA), (1.0, 1.0), 'PH', 101325.0, -7e4)
        self.assertEqual((st.T, st.V, len(st.phases)), (direct.T, direct.V, len(direct.fases)))


class Sensitivities(unittest.TestCase):
    def test_jacobian_against_40_digit_differences(self):
        for package, species, T, P, _ in STATES:
            if len(species) == 1:
                continue
            pk, n, e = flash(package, species, T, P)
            reference = Reference(pk)
            for spec, a, c in (('PH', P, e.H), ('UV', e.U, e.V)):
                with self.subTest(package=package, species=species, T=T, spec=spec):
                    out = b.closure_sensitivities(package, species, n, spec, a, c)
                    self.assertEqual(out['method'], b.EOS_DERIVATIVE_METHOD)
                    J, exact = np.array(out['jacobian']), np.array(reference.jacobian(spec, a, c, n, e))
                    order = ['T', 'P' if spec == 'UV' else 'V'] + [f'amount[{f.id}]' for f in e.fases]
                    self.assertEqual(out['outputs'], order)
                    scale = np.maximum(abs(exact), 1e-9 * np.max(abs(exact), axis=0))
                    self.assertLess(np.max(abs(J - exact) / scale), 1e-8)

    def test_anchored_energy_columns(self):
        _, n, e = flash(PR, (BZ, TO), 372.0, 1e5)
        plain = np.array(b.closure_sensitivities(PR, (BZ, TO), n, 'PH', 1e5, e.H)['jacobian'])
        shift = np.array(b.species_caloric(PR, (BZ, TO), 372.0, 1e5, anchor='gas')['shift'])
        J = np.array(b.closure_sensitivities(PR, (BZ, TO), n, 'PH', 1e5, e.H + n @ shift, anchor='gas')['jacobian'])
        np.testing.assert_allclose(J[:, :2] + np.outer(J[:, 3], shift), plain[:, :2], rtol=1e-6)
        np.testing.assert_allclose(J[:, 2:], plain[:, 2:], rtol=1e-8)

    def test_absent_species_enters_both_phases(self):
        """One-sided derivative of a species absent from a two-phase state, against closures with a small amount."""
        _, _, e = flash(PR, (BZ, TO), 372.0, 1e5)
        n = np.array([1.0, 2.0, 0.0])
        species = (BZ, TO, ET)
        for spec, a, c in (('PH', 1e5, e.H), ('UV', e.U, e.V)):
            J = np.array(b.closure_sensitivities(PR, species, n, spec, a, c)['jacobian'])[:, 2]
            y = []
            for amount in (0.0, 1e-5, 2e-5):
                st = b.close_state(PR, species, n + [0, 0, amount], spec, a, c)
                y.append(np.array([st.T, st.P if spec == 'UV' else st.V] + [f.n for f in st.native.fases]))
            np.testing.assert_allclose(J, (-3 * y[0] + 4 * y[1] - y[2]) / 2e-5, rtol=1e-5)


class SinglePhase(unittest.TestCase):
    def test_caloric_against_reference_and_temperature_round_trip(self):
        import mpmath as mp
        for package, species, T, P, phase in ((PR, (BZ, TO), 320.0, 2e5, 'liquid'), (PR, (BZ, TO), 450.0, 2e5, 'vapor'),
                                              (PSRK, (ME, TO), 330.0, 2e5, 'liquid')):
            with self.subTest(package=package, phase=phase):
                n = np.array([1.0, 2.0])
                r = b.phase_caloric(package, species, T, P, n, phase=phase)
                self.assertTrue(r['phase_exists'])
                reference = Reference(EOSSystem(package, species).package)

                def H_V(t, amounts):
                    V = r['V'] * mp.findroot(lambda q: reference.phase(t, q * r['V'], amounts)[0] / P - 1,
                                             (mp.mpf(1), mp.mpf(1) + mp.mpf(10) ** -4), tol=mp.mpf(10) ** -60)
                    return reference.phase(t, V, amounts)[2], V
                m, t = [mp.mpf(1), mp.mpf(2)], mp.mpf(T)
                H, V = H_V(t, m)
                self.assertLess(abs(float(r['H'] / H - 1)), 1e-11)
                self.assertLess(abs(float(r['U'] / (H - P * V) - 1)), 1e-11)
                h = mp.mpf(10) ** -12
                (Hp, Vp), (Hm, Vm) = H_V(t * (1 + h), m), H_V(t * (1 - h), m)
                self.assertLess(abs(float(r['dH_dT'] / ((Hp - Hm) / (2 * h * t)) - 1)), 1e-8)
                self.assertLess(abs(float(r['dU_dT'] / ((Hp - Hm - P * (Vp - Vm)) / (2 * h * t)) - 1)), 1e-8)
                for i in range(2):
                    up, down = list(m), list(m)
                    up[i] += h
                    down[i] -= h
                    (Hp, Vp), (Hm, Vm) = H_V(t, up), H_V(t, down)
                    self.assertLess(abs(float(r['h_partial'][i] / ((Hp - Hm) / (2 * h)) - 1)), 1e-8)
                    self.assertLess(abs(float(r['v_partial'][i] / ((Vp - Vm) / (2 * h)) - 1)), 1e-8)
                for quantity in ('U', 'H'):
                    back = b.phase_temperature(package, species, n, P, r[quantity], quantity=quantity, phase=phase)
                    self.assertLess(abs(back['T'] - T), 1e-9)
                    self.assertTrue(back['single_phase_stable'])

    def test_metastable_absent_and_missing_phase(self):
        n = np.array([1.0, 2.0])
        hot = b.phase_caloric(PR, (BZ, TO), 385.0, 1e5, n)                 # superheated liquid: the root exists
        self.assertTrue(hot['phase_exists'])
        self.assertFalse(b.phase_temperature(PR, (BZ, TO), n, 1e5, hot['H'], quantity='H')['single_phase_stable'])
        gas = b.phase_caloric(PR, (BZ, TO), 600.0, 1e5, n)                 # only the vapour root is left
        self.assertFalse(gas['phase_exists'])
        self.assertFalse(b.phase_temperature(PR, (BZ, TO), n, 1e5, gas['H'], quantity='H')['single_phase_stable'])
        with self.assertRaises(b.DerivedThermoError) as caught:
            b.phase_temperature(PR, (BZ, TO), n, 1e5, gas['H'], quantity='H', check_stability=False)
        self.assertEqual((caught.exception.code, caught.exception.detail['cause']), ('UNSUPPORTED_STATE', 'declared_phase_absent'))


class IndicatorsAndDraws(unittest.TestCase):
    def test_vapour_indicator_vanishes_at_the_bubble_point(self):
        """g changes sign at the bubble pressure, with the slope d tm/d ln P = (P/RT) (v^V - sum_i w_i vbar_i^L)."""
        from core.termodinamica import cubic_flash
        eos = EOSSystem(PR, (BZ, TO)).package._eos((0, 1))
        n = np.array([1.0, 2.0])
        point = cubic_flash.saturation(eos, n / 3, T=372.0, kind='bubble')
        bubble, w = point['P'], point['w']
        values = []
        for factor in (1.001, 0.999):
            _, _, e = flash(PR, (BZ, TO), 372.0, bubble * factor)
            st = b.close_state(PR, (BZ, TO), n, 'PH', bubble * factor, e.H)
            out = b.phase_indicators(st)
            self.assertEqual([r['phase'] for r in out['phases']], ['vapor-1', 'liquido-1'])
            self.assertLess(out['complementarity'], 1e-9)
            values.append(out['phases'][0]['event'])
        self.assertLess(values[0], 0)
        self.assertGreater(values[1], 0)
        vapour = b.phase_caloric(PR, (BZ, TO), 372.0, bubble, w, phase='vapor')['V']
        liquid = np.dot(w, b.phase_caloric(PR, (BZ, TO), 372.0, bubble, n)['v_partial'])
        slope = bubble / (b.R * 372.0) * (vapour - liquid)
        self.assertAlmostEqual(values[0], -slope * np.log(1.001), delta=2e-6)

    def test_pure_species_margin_and_liquid_draw(self):
        _, n, e = flash(PR, (BZ,), 320.0, 1e5)
        rows = b.phase_indicators(b.close_state(PR, (BZ,), n, 'PH', 1e5, e.H))['phases']
        self.assertLess(rows[0]['event'], 0)
        _, n, e = flash(PR, (BZ, TO), 372.0, 1e5)
        st = b.close_state(PR, (BZ, TO), n, 'PH', 1e5, e.H)
        out = b.phase_draw(st, 'liquid', 2.0)
        np.testing.assert_allclose(out['component_molar_flows'], 2.0 * np.asarray(e.fases[1].x), rtol=1e-9)
        self.assertAlmostEqual(out['enthalpy_flow'], 2.0 * e.fases[1].h, delta=1e-5)


class ReviewedStates(unittest.TestCase):
    """States of the independent review (27 December 2026) that the first version rejected although they are valid."""

    # Peng-Robinson two-phase states whose bracketed PH flash meets cold trial points where a phase amount underflows
    AQUEOUS = [((ME, TO, WA), 346.955622253684, 58869.29077069031, (0.10109231890687127, 0.2223843009740043, 0.6765233801191244)),
               ((BZ, WA), 364.0851682130175, 90159.82582304522, (0.19149888257019523, 0.8085011174298048)),
               # was rejected with the false cause liquid_liquid_split
               ((BZ, WA), 300.26337232247084, 15459.735647672069, (0.05597701768388959, 0.9440229823161104))]

    def test_aqueous_ph_states(self):
        for species, T, P, n in self.AQUEOUS:
            with self.subTest(species=species, T=T):
                pk, n = EOSSystem(PR, species).package, np.array(n)
                e = pk.estado('TP', T, P, n)
                self.assertEqual(len(e.fases), 2)
                st = b.close_state(PR, species, n, 'PH', P, e.H)
                self.assertTrue(st.certificate['certified'])
                self.assertLess(abs(st.T - T), 1e-9)
                self.assertEqual(st.phase_set, tuple(sorted(f.id for f in e.fases)))

    def test_no_raw_numerical_error_leaves_the_bridge(self):
        species, _, P, n = self.AQUEOUS[1]
        H = EOSSystem(PR, species).energy('H', 'liquido', 150.0, P, np.array(n))
        with self.assertRaises(b.DerivedThermoError) as caught:
            b.close_state(PR, species, n, 'PH', P, H)
        self.assertIn('cause', caught.exception.detail)

    def test_pure_plateau_in_a_rigid_volume(self):
        # 300 K: the saturation solve of the package alone does not reach its step tolerance at every low temperature
        for package, cas, T in ((PR, TO, 380.0), (PR, TO, 300.0), (PR, WA, 330.0), (PR, WA, 304.25), (PR, WA, 284.0),
                                 (PR, TO, 591.4), (PSRK, ME, 350.0)):
            system = EOSSystem(package, (cas,))
            eos, reference = system.package._eos((0,)), Reference(system.package) if package == PR else None    # the PSRK reference is binary
            for q in (1e-9, 0.3, 0.9, 1 - 1e-7):
                with self.subTest(package=package, T=T, q=q):
                    record = system._saturated(eos, T, 1.0, 1.0)
                    vapour, liquid = record['phases']
                    u, v, h = (2 * (q * vapour[k] + (1 - q) * liquid[k]) for k in ('u', 'v', 'h'))
                    states = [b.close_state(package, (cas,), (2.0,), 'UV', u, v),
                              b.close_state(package, (cas,), (2.0,), 'PH', record['P'], h),
                              b.state_at_temperature(package, (cas,), (2.0,), 'UV', v, T)]
                    for st in states:
                        self.assertTrue(st.certificate['certified'])
                        self.assertLess(abs(st.T - T), 1e-9)
                        self.assertAlmostEqual(st.phases[0].beta, q, delta=1e-9 if T < 500 else 1e-7)
                    if reference is None:
                        continue
                    exact = reference.solve('UV', u, v, (2.0,), states[0].native)
                    self.assertLess(abs(float(states[0].T / exact['T'] - 1)), 1e-11)
                    self.assertLess(abs(float(states[0].P / exact['P'] - 1)), 1e-9)
                    self.assertLess(abs(states[0].liquid_amount - float(exact['amounts'][1])), 1e-8)

    def test_nearly_pure_mixtures(self):
        from core.termodinamica import cubic_flash
        system, T = EOSSystem(PR, (BZ, TO)), 380.0
        eos = system.package._eos((0, 1))
        for trace in (1e-4, 1e-6, 1e-8, 1e-10):
            z = np.array([trace, 1.0]) / (1 + trace)
            bubble = cubic_flash.saturation(eos, z, T=T, kind='bubble')
            P, liquid, vapour = bubble['P'], 0.6 * z, 0.4 * bubble['w']
            phases = [system.phase('vapor', T, P, vapour), system.phase('liquido', T, P, liquid)]
            H, V = sum(p['H'] for p in phases), sum(p['V'] for p in phases)
            for spec, a, c in (('UV', H - P * V, V), ('PH', P, H)):
                with self.subTest(trace=trace, spec=spec), mock.patch.object(PaqueteEOS, 'estado', only_tp):
                    st = b.close_state(PR, (BZ, TO), liquid + vapour, spec, a, c)
                    self.assertLess(abs(st.T - T), 1e-9)
                    self.assertAlmostEqual(st.phases[0].beta, 0.4, delta=1e-6)

    def test_ends_of_the_pure_plateau_are_named(self):
        def rejected(cause, call):
            with self.assertRaises(b.DerivedThermoError) as caught:
                call()
            self.assertEqual(caught.exception.detail.get('cause'), cause)
            self.assertNotIn('needs a PH specification', str(caught.exception))
            return caught.exception
        # water under 1 kPa, the lower end of the pressure window: 283.11 K
        system = EOSSystem(PR, (WA,))
        eos = system.package._eos((0,))
        with mock.patch.object(PaqueteEOS, 'estado', only_tp):                 # early: no bracketed flash
            for q in (0.1, 0.4):
                vapour, liquid = system._saturated(eos, 270.0, 1.0, 1.0)['phases']
                u, v = (q * vapour[k] + (1 - q) * liquid[k] for k in ('u', 'v'))
                error = rejected('outside_package_window', lambda: b.close_state(PR, (WA,), (1.0,), 'UV', u, v))
                self.assertEqual(error.code, 'OUT_OF_DOMAIN')
                self.assertAlmostEqual(error.detail['T_limit'], 283.1106, delta=1e-3)
            # toluene between 0.9995 Tc and Tc
            system = EOSSystem(PR, (TO,))
            eos = system.package._eos((0,))
            Tc = float(eos.Tc[0])
            vapour, liquid = system._saturated(eos, 0.9995 * Tc, 1.0, 1.0)['phases']
            u, v, h = (0.5 * (vapour[k] + liquid[k]) for k in ('u', 'v', 'h'))
            rejected('near_critical_unresolved', lambda: b.close_state(PR, (TO,), (1.0,), 'UV', u + 20.0, v))
            rejected('near_critical_unresolved', lambda: b.close_state(PR, (TO,), (1.0,), 'PH', 0.9998 * float(eos.Pc[0]), h))
            rejected('near_critical_unresolved', lambda: b.state_at_temperature(PR, (TO,), (1.0,), 'UV', v, 0.9998 * Tc))
            self.assertGreater(b.close_state(PR, (TO,), (1.0,), 'UV', u + 1000.0, v).T, Tc)

    def test_isotherm_names_only_an_adjacent_cause(self):
        for V in (1e4, 1e-5):           # beyond the ideal gas at the lowest pressure, and below the co-volume
            with self.subTest(V=V), self.assertRaises(b.DerivedThermoError) as caught:
                b.state_at_temperature(PR, (BZ, WA), (0.5, 0.5), 'UV', V, 320.0)
            self.assertEqual(caught.exception.detail['cause'], 'outside_bracket')

    def test_nearly_pure_state_at_a_temperature(self):
        for species, n in (((BZ, TO), (5e-5, 1.0)), ((BZ, TO), (1e-7, 1.0)), ((BZ, TO), (1e-9, 1.0)), ((ME, ET, WA), (1e-6, 1e-6, 1.0))):
            with self.subTest(species=species, n=n):
                st = b.state_at_temperature(PR, species, n, 'UV', 0.01, 380.0)
                self.assertTrue(st.certificate['certified'])
                self.assertEqual(len(st.phases), 2)
                self.assertLess(abs(st.T - 380.0), 1e-8)
                self.assertLess(abs(st.V / 0.01 - 1), 1e-8)

    def test_state_at_a_temperature(self):
        for package, species, T, amounts in ((PR, (BZ, TO), 372.0, (1.0, 2.0)), (PR, (BZ, WA), 346.0, (0.81, 0.19)),
                                             (PSRK, (ME, TO), 480.0, (1.0, 1.0))):
            n = np.array(amounts)
            for spec, mech in (('PH', 101325.0), ('UV', 0.02)):
                with self.subTest(package=package, T=T, spec=spec):
                    st = b.state_at_temperature(package, species, n, spec, mech, T)
                    self.assertTrue(st.certificate['certified'])
                    self.assertEqual(st.T, T)
                    self.assertLess(abs((st.P if spec == 'PH' else st.V) / mech - 1), 1e-9)
                    back = b.close_state(package, species, n, spec, *((mech, st.H) if spec == 'PH' else (st.U, mech)), seed=st)
                    self.assertLess(abs(back.T - T), 1e-8)


class LocatedRejections(unittest.TestCase):
    def rejected(self, code, cause, call):
        with self.assertRaises(b.DerivedThermoError) as caught:
            call()
        self.assertEqual(caught.exception.code, code)
        if cause:
            self.assertEqual(caught.exception.detail.get('cause'), cause)
        return caught.exception

    def test_configuration(self):
        self.rejected('PARAMETER_MISSING', None, lambda: b.close_state(PR, (BZ, CO2), (1, 1), 'UV', 0.0, 1.0))
        self.rejected('UNSUPPORTED_PACKAGE', 'liquid_only', lambda: b.phase_caloric(PSRK, (ME, TO), 330.0, 1e5, (1, 1), liquid_only=True))
        self.rejected('UNSUPPORTED_PACKAGE', None, lambda: b.close_state('nrtl-public', (ME, TO), (1, 1), 'UV', 0.0, 1.0))
        self.rejected('FORMATION_DATA_MISSING', None, lambda: b.species_caloric(PSRK, (CO2, ET), 320.0, 1e6, anchor='liquid'))
        self.rejected('UNSUPPORTED_STATE', 'no_pure_liquid', lambda: b.reaction_enthalpy(PSRK, (CO2, ET), [[0, 0]], 320.0, 1e6))

    def test_states(self):
        n = np.array([1.0, 1.0])
        # benzene + water at 320 K and 1 bar separates into two liquids
        liquid = b.phase_caloric(PR, (BZ, WA), 320.0, 1e5, n)
        error = self.rejected('UNSUPPORTED_STATE', 'liquid_liquid_split', lambda: b.close_state(PR, (BZ, WA), n, 'PH', 1e5, liquid['H']))
        self.assertEqual(error.detail['P'], 1e5)
        # PSRK below the Mathias-Copeman regression range, Peng-Robinson above the pressure window
        eos = EOSSystem(PSRK, (ME, ET))
        self.rejected('OUT_OF_DOMAIN', 'outside_package_window', lambda: b.phase_caloric(PSRK, (ME, ET), eos.T_rango[0] - 1, 1e5, n))
        cold = b.phase_caloric(PSRK, (ME, ET), eos.T_rango[0] + 0.5, 1e5, n)
        self.rejected('OUT_OF_DOMAIN', 'outside_package_window',
                      lambda: b.close_state(PSRK, (ME, ET), n, 'PH', 1e5, cold['H'] - 5 * cold['dH_dT']))
        self.rejected('OUT_OF_DOMAIN', 'outside_package_window', lambda: b.close_state(PR, (BZ, TO), n, 'PH', 6e7, 0.0))

    def test_enthalpy_far_below_the_window_is_rejected_without_a_search(self):
        with mock.patch.object(PaqueteEOS, 'estado', side_effect=AssertionError('the bracketed flash was called')):
            for package, species in ((PSRK, (ME, TO)), (PR, (BZ, TO)), (PSRK, (CO2, TO))):
                error = self.rejected('OUT_OF_DOMAIN', 'outside_package_window',
                                      lambda: b.close_state(package, species, (30.0, 60.0), 'PH', 1e5, -3e7))
                self.assertEqual(error.detail['T_limit'], EOSSystem(package, species).T_rango[0])

    def test_no_state_of_the_window_is_below_the_quick_rejection(self):
        for package, species in ((PR, (BZ, TO)), (PR, (BZ, WA)), (PSRK, (ME, TO)), (PSRK, (ME, ET)), (PSRK, (CO2, ET)), (PSRK, (CO2, TO))):
            system = EOSSystem(package, species)
            low = system.T_rango[0]
            for x in (1e-3, 0.1, 0.5, 0.9, 0.999):
                n = np.array([x, 1 - x])
                for P in (1e3, 1e5, 5e6, 4e7):
                    # the densest homogeneous phase at the cold end, with half the allowance to spare
                    H = system.energy('H', 'liquido', low, P, n)
                    system._reachable_enthalpy(P, H - 10 * 8.314462618 * low, n, (0, 1))


if __name__ == '__main__':
    unittest.main()
