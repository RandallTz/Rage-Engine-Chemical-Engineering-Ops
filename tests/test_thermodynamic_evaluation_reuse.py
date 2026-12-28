"""F9: the values kept inside the thermodynamic models change the cost of an evaluation and never its result.

Every comparison is exact (same bits), against a new object or against the general expression that the faster
path replaces: one-composition UNIFAC against the batch, the fixed grid against the batch, the cubic roots
against numpy, a reused liquid stability search against a second search, and a reused package object of the
derived bridge against a new one, also after calls at other states and with other numeric types.
Run: python tests/test_thermodynamic_evaluation_reuse.py (seconds).
"""
from pathlib import Path
import sys
import threading
import unittest
from unittest import mock
import warnings

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import mezclas as mz, unifac
from core.termodinamica import cubic_eos, cubic_flash, derived_bridge as bridge, psrk

warnings.filterwarnings('ignore')
W, E, B, EA, CO2, BZ, TO = ('7732-18-5', '64-17-5', '71-36-3', '141-78-6', '124-38-9', '71-43-2',
                            '108-88-3')
ORIGINAL, DORTMUND = 'unifac-original-public', 'unifac-dortmund-public'
P = 101325.0


def bits(value):
    return np.asarray(value).tobytes()


class UnifacTest(unittest.TestCase):
    def test_one_composition_equals_the_batch(self):
        rng = np.random.default_rng(3)
        for variant in ('original', 'dortmund'):
            for species in ([E, W], [E, W, EA]):
                model = unifac.LiquidoUNIFAC(species, variant)
                for _ in range(40):
                    T, x = float(rng.uniform(290, 370)), rng.dirichlet(np.ones(len(species)))
                    for t in (T, complex(T, 1e-20)):
                        batch = unifac.LiquidoUNIFAC(species, variant).lngamma_lote(t, x[None, :])[0]
                        self.assertEqual(bits(model.lngamma(t, x)), bits(batch))
                        self.assertEqual(bits(model.lngamma(t, x)), bits(batch))       # the kept value

    def test_kept_values_follow_temperature_composition_and_model(self):
        model, other = unifac.LiquidoUNIFAC([E, W], 'original'), unifac.LiquidoUNIFAC([W, E], 'original')
        x, y = np.array([0.3, 0.7]), np.array([0.3, np.nextafter(0.7, 1.0)])
        new = lambda T, z: unifac.LiquidoUNIFAC([E, W], 'original').lngamma(T, z)
        for T in (330.0, np.nextafter(330.0, 331.0), 350.0, 330.0):
            for z in (x, y, x):
                self.assertEqual(bits(model.lngamma(T, z)), bits(new(T, z)))
        self.assertNotEqual(bits(model.lngamma(330.0, x)), bits(model.lngamma(350.0, x)))
        self.assertNotEqual(bits(model.lngamma(330.0, x)), bits(other.lngamma(330.0, x)))

    def test_a_caller_cannot_change_a_kept_value(self):
        model, x = unifac.LiquidoUNIFAC([E, W], 'original'), np.array([0.3, 0.7])
        first = model.lngamma(330.0, x)
        expected = bits(first)
        first[:] = 99.0
        second = model.lngamma(330.0, x)
        self.assertEqual(bits(second), expected)
        second[:] = 99.0
        self.assertEqual(bits(model.lngamma(330.0, x)), expected)
        with self.assertRaises(ValueError):
            model.lngamma_malla(330.0, mz._malla_binaria()[1])[0] = 0.0

    def test_memory_layout_of_a_composition_does_not_leak_between_calls(self):
        """BLAS can give another last bit for a strided view of the same numbers, and both have the same bytes."""
        species, rng, differ = [W, E, BZ, B], np.random.default_rng(0), 0
        new = lambda: unifac.LiquidoUNIFAC(species, 'original')
        for _ in range(200):
            x, table = rng.dirichlet(np.ones(4)), np.zeros((4, 2))
            table[:, 0] = x
            view, model = table[:, 0], new()
            batch = {layout: new().lngamma_lote(330.0, z[None, :])[0] for layout, z in (('own', x), ('view', view))}
            differ += bits(batch['own']) != bits(batch['view'])
            for layout, z in (('view', view), ('own', x), ('view', view), ('own', x)):
                self.assertEqual(bits(model.lngamma(330.0, z)), bits(batch[layout]))
        self.assertGreater(differ, 0, 'the case no longer distinguishes the two layouts')

    def test_a_complex_temperature_never_receives_a_kept_real_value(self):
        grid = mz._malla_binaria()[1]
        for build, evaluate in (
                (lambda: unifac.LiquidoUNIFAC([W, B], 'original'), lambda m, T: m.lngamma_malla(T, grid)),
                (lambda: cubic_eos.PengRobinsonMixture((E, W)), lambda m, T: np.array(m.a_matrix(T))),
                (lambda: psrk.PSRKMixture([CO2, E]), lambda m, T: m.alpha_pure(T))):
            for T in (complex(330.0, 0.0), complex(330.0, -0.0), np.complex128(330.0), complex(330.0, 1e-20)):
                kept = build()
                self.assertEqual(evaluate(kept, 330.0).dtype, float)
                result, expected = evaluate(kept, T), evaluate(build(), T)
                self.assertEqual((result.dtype, expected.dtype), (complex, complex))
                self.assertTrue(bits(result) == bits(expected), T)

    def test_grid_equals_the_batch(self):
        for variant in ('original', 'dortmund'):
            for species, grid in (([W, B], mz._malla_binaria()[1]), ([E, W, EA], mz._malla_ternaria()[1])):
                model = unifac.LiquidoUNIFAC(species, variant)
                for T in (310.0, 330.0, 310.0):
                    batch = unifac.LiquidoUNIFAC(species, variant).lngamma_lote(T, grid.W)
                    self.assertEqual(bits(model.lngamma_malla(T, grid)), bits(batch))


class StabilityTest(unittest.TestCase):
    def test_a_reused_liquid_search_equals_a_second_search(self):
        for species, x in (((W, B), [0.6, 0.4]), ((E, W, EA), [0.2, 0.5, 0.3])):
            system, idx = mz.Sistema(DORTMUND, list(species)), list(range(len(species)))
            mu = system.mu('liquido', 340.0, P, np.array(x), idx)
            full = system.prueba_estabilidad(340.0, P, mu, idx)
            hidden = system._minimos_sin_refinar
            again = system.prueba_estabilidad(340.0, P, mu, idx,
                                              liquidas=([p for p in full if p[0] == 'liquido'], hidden))
            row = lambda trials: [(kind, bits(w), float(tm).hex()) for kind, w, tm in trials]
            self.assertEqual(row(again), row(full))
            self.assertEqual(row(system._minimos_sin_refinar), row(hidden))


class CubicTest(unittest.TestCase):
    @staticmethod
    def numpy_roots(coef, lower):
        out = []
        for z in sorted(float(r.real) for r in np.roots(coef)
                        if abs(r.imag) <= 1e-9 * max(1.0, abs(r.real)) and r.real > lower):
            for _ in range(8):
                fz, dz = np.polyval(coef, z), np.polyval(np.polyder(coef), z)
                if dz == 0:
                    break
                step = fz / dz
                z -= step
                if abs(step) < 1e-15 * z:
                    break
            if z > lower and not any(abs(z - o) < 1e-10 * z for o in out):
                out.append(z)
        return out

    def test_roots_equal_numpy(self):
        rng, counts = np.random.default_rng(5), set()
        for _ in range(3000):
            B_ = 10 ** rng.uniform(-5, -0.5)
            A_ = B_ * rng.uniform(1.0, 12.0)
            coef = np.array([1.0, -1.0, A_ - B_ - B_ * B_, -A_ * B_])
            found = cubic_eos.polished_roots(coef, B_)
            counts.add(len(found))
            self.assertEqual(bits(found), bits(self.numpy_roots(coef, B_)))
        self.assertTrue({1, 2, 3} & counts and len(counts) > 1, counts)
        degenerate = np.array([1.0, -1.0, 0.1, 0.0])
        self.assertEqual(bits(cubic_eos.polished_roots(degenerate, 0.01)), bits(self.numpy_roots(degenerate, 0.01)))

    def test_kept_temperature_functions_and_scan(self):
        for build in (lambda: psrk.PSRKMixture([CO2, E]), lambda: cubic_eos.PengRobinsonMixture((E, W))):
            kept, z = build(), np.array([0.4, 0.6])
            for T, p in ((330.0, 2e6), (340.0, 2e6), (340.0, 3e6), (330.0, 2e6)):
                trials, d = cubic_flash.stability(kept, T, p, z)
                expected, d_new = cubic_flash.stability(build(), T, p, z)
                self.assertEqual([(bits(w), float(tm).hex()) for w, tm in trials],
                                 [(bits(w), float(tm).hex()) for w, tm in expected])
                self.assertEqual(bits(d), bits(d_new))

    def test_fugacity_gradient_is_the_full_gradient(self):
        eos, n = psrk.PSRKMixture([CO2, E]), np.array([0.4, 0.6])
        full = eos.gradient(330.0, 1e-3, n)
        self.assertEqual(bits(eos.composition_gradient(330.0, 1e-3, n)), bits(full[0]))
        self.assertTrue(np.isfinite(full[2]))


class BridgeSystemTest(unittest.TestCase):
    CASES = ((ORIGINAL, (E, W), False), (DORTMUND, (W, B), False), ('psrk-unifac', (CO2, E), False),
             ('peng-robinson-vdw1f', (BZ, TO), False))

    def setUp(self):
        bridge._KEPT.__dict__.clear()

    @staticmethod
    def states(package, species, T, new_objects):
        """Closures and indicators in sequence, each on a new package object or on the reused one."""
        def call(f, *a, **k):
            if new_objects:
                bridge._KEPT.__dict__.clear()
            return f(*a, **k)
        n, out, seed, rows = [1.2, 0.8], [], None, None
        p = 2e6 if package == 'psrk-unifac' else P
        base = call(bridge.phase_caloric, package, species, T, p, n)
        for heat in (1e3, 2e4, 4e4):
            seed = call(bridge.close_state, package, species, n, 'PH', p, base['H'] + heat, seed=seed)
            rows = call(bridge.phase_indicators, seed, rows)
            out.append((repr(seed.T), repr(seed.V), repr(seed.U), repr(seed.phases), seed.fingerprint, repr(rows)))
        return out

    def test_a_reused_package_object_gives_the_results_of_new_ones(self):
        for package, species, _ in self.CASES:
            with self.subTest(package=package, species=species):
                expected = self.states(package, species, 320.0, True)
                bridge._KEPT.__dict__.clear()
                # earlier calls, with numpy numbers, at the same and at other temperatures
                for T in (np.float64(320.0), np.float64(333.0)):
                    bridge.phase_caloric(package, species, T, P, [1.0, 1.0])
                self.states(package, species, 335.0, False)
                self.assertEqual(self.states(package, species, 320.0, False), expected)

    def test_numeric_type_of_the_temperature_does_not_leak_between_calls(self):
        """T**k of a Python and of a numpy float can differ in the last bit, and both are the same dictionary key."""
        idx, differ = [0, 1], 0
        for T in np.random.default_rng(1).uniform(300, 350, 40):
            def evaluate(system, t):
                gas, liquid = system._g_puros(t, P)
                return bits(gas), bits(liquid), repr(system._puros('liquido', t, P, idx)), repr(system._puros('vapor', t, P, idx))
            new = {kind: evaluate(mz.Sistema(ORIGINAL, [E, W]), kind(T)) for kind in (float, np.float64)}
            differ += new[float][:2] != new[np.float64][:2]
            for kind in (np.float64, float, np.float64):
                kept = evaluate(bridge._system(ORIGINAL, (E, W)), kind(T))
                self.assertEqual(kept[:2], new[kind][:2])
                self.assertEqual(kept[2:], new[kind][2:])
        self.assertGreater(differ, 0, 'the case no longer distinguishes the two types')

    def test_the_key_is_the_package_the_species_order_and_the_phase_policy(self):
        first = bridge._system(ORIGINAL, (E, W))
        self.assertIs(bridge._system('unifac-original', [E, W], False), first)
        others = [bridge._system(DORTMUND, (E, W)), bridge._system(ORIGINAL, (W, E)), bridge._system(ORIGINAL, (E, W), True),
                  bridge._system(ORIGINAL, (E,))]
        self.assertEqual(len({id(s) for s in [first, *others]}), 5)
        self.assertEqual(others[1].cas, (W, E))
        self.assertTrue(others[2].solo_liquido)

    def test_replaced_data_sources_and_rejections_are_not_served_from_a_kept_object(self):
        first = bridge._system(ORIGINAL, (E, W))

        def missing(cas, variant):
            raise unifac.FaltaDatoUNIFAC('No assignment', {'tipo': 'asignacion_ausente', 'cas': cas, 'variante': variant})
        with mock.patch.object(unifac, 'asignacion', missing):
            for _ in range(2):
                with self.assertRaises(bridge.DerivedThermoError) as raised:
                    bridge._system(ORIGINAL, (E, W))
                self.assertEqual(raised.exception.code, 'PARAMETER_MISSING')
        self.assertEqual(bridge._system(ORIGINAL, (E, W)).huella(), first.huella())

    def test_every_listed_data_source_is_seen_when_it_is_replaced(self):
        from chemicals import reaction as rx
        from core.termodinamica import eos_package, psrk_data
        PSRK_SPECIES = (CO2, E)
        for package, species, patch in (
                (ORIGINAL, (E, W), mock.patch.object(mz, 'P_MAX', 9e5)),
                (ORIGINAL, (E, W), mock.patch.dict(unifac.RANGO_T, {'original': (283.0, 313.0)})),
                ('psrk-unifac', PSRK_SPECIES, mock.patch.object(psrk_data, 'record', lambda c, f=psrk_data.record: f(c))),
                ('psrk-unifac', PSRK_SPECIES, mock.patch.object(psrk, 'psrk_groups', lambda c, f=psrk.psrk_groups: f(c))),
                ('peng-robinson-vdw1f', (BZ, TO), mock.patch.object(eos_package, 'T_BOUNDS', (400.0, 500.0)))):
            first = bridge._system(package, species)
            self.assertIs(bridge._system(package, species), first)
            with patch:
                self.assertIsNot(bridge._system(package, species), first)
            self.assertEqual(bridge._system(package, species).huella(), first.huella())
        system = bridge._system(ORIGINAL, (E, W))
        before = bridge._shift(system, 'gas')[0]
        with mock.patch.object(rx, 'Hfg', lambda c, method=None, f=rx.Hfg: f(c, method=method) + 1000.0):
            self.assertTrue(np.allclose(bridge._shift(system, 'gas')[0] - before, 1000.0, rtol=0, atol=1e-6))
        self.assertEqual(bits(bridge._shift(system, 'gas')[0]), bits(before))

    def test_forget_packages_covers_a_table_edited_in_place(self):
        first = bridge._system(ORIGINAL, (E, W))
        pair = tuple(int(k) for k in next(iter(first.liq.interacciones_usadas)).split('-'))
        with mock.patch.dict(unifac.tablas('original')['inter'], {pair: (999.0, 0.0, 0.0)}):
            bridge.forget_packages()
            self.assertNotEqual(bridge._system(ORIGINAL, (E, W)).huella(), first.huella())
        bridge.forget_packages()
        self.assertEqual(bridge._system(ORIGINAL, (E, W)).huella(), first.huella())

    def test_state_dependent_records_do_not_outlive_a_call(self):
        system, records = bridge._system(ORIGINAL, (E, W)), {'_gpuros', '_hs_puros', '_minimos_sin_refinar'}
        liquid = bridge.phase_caloric(ORIGINAL, (E, W), 330.0, P, [1.0, 1.0])
        bridge.close_state(ORIGINAL, (E, W), [1.0, 1.0], 'PH', P, liquid['H'])
        self.assertLessEqual(records, set(system.__dict__))
        self.assertIs(bridge._system(ORIGINAL, (E, W)), system)
        self.assertFalse(records & set(system.__dict__))

    def test_objects_are_bounded_and_belong_to_one_thread(self):
        first, found = bridge._system(ORIGINAL, (E, W)), []
        worker = threading.Thread(target=lambda: found.append(bridge._system(ORIGINAL, (E, W))))
        worker.start()
        worker.join()
        self.assertIsNot(found[0], first)
        with mock.patch.object(bridge, 'SYSTEMS_KEPT', 2):
            bridge._system(ORIGINAL, (W, E))
            bridge._system(ORIGINAL, (W, B))
            self.assertEqual(len(bridge._KEPT.systems), 2)
            self.assertIsNot(bridge._system(ORIGINAL, (E, W)), first)

    def test_formation_datum_and_fingerprint_are_kept_per_anchor_source_and_data(self):
        from core.reactions import chemical_equilibrium as ce
        from core.termodinamica import cubic_flash as flash
        for package, species, _ in self.CASES[:1] + self.CASES[3:]:
            new, expected = lambda: bridge._build_system(bridge._package_id(package), species, False), {}
            for anchor in (None, 'gas', 'liquid'):
                shift, formation = bridge._shift(new(), anchor)
                expected[anchor] = bits(shift), repr(formation), bridge._fingerprint(new(), anchor)
            self.assertEqual(len({row[0] for row in expected.values()}), 3)
            for _ in range(2):
                for anchor, row in expected.items():
                    system = bridge._system(package, species)
                    shift, formation = bridge._shift(system, anchor)
                    self.assertEqual((bits(shift), repr(formation), bridge._fingerprint(system, anchor)), row)
                    shift[:] = 0.0                                                      # the caller owns its copy
                    if formation:
                        formation.clear()
            system = bridge._system(package, species)
            mapping = {species[0]: 'CRC'}
            crc = bridge._shift(system, 'gas', mapping)[1]
            mapping.clear()
            self.assertNotEqual(repr(crc), repr(bridge._shift(system, 'gas', mapping)[1]))
            with self.assertRaises(bridge.DerivedThermoError):
                bridge._shift(system, 'gas', 'no such table')
            with mock.patch.object(ce, 'formation_reference', side_effect=ce.ChemicalEquilibriumError('REPLACED', 'x')):
                with self.assertRaises(bridge.DerivedThermoError):
                    bridge._shift(system, 'gas')
            module = flash if package not in bridge.UNIFAC_PACKAGES else mz
            with mock.patch.object(module, 'TOL_TM', 2 * module.TOL_TM):
                self.assertIsNot(bridge._system(package, species), system)

    def test_molar_masses_of_a_state_are_a_copy(self):
        liquid = bridge.phase_caloric(ORIGINAL, (E, W), 330.0, P, [1.0, 1.0])
        state = bridge.close_state(ORIGINAL, (E, W), [1.0, 1.0], 'PH', P, liquid['H'])
        expected = bridge.molar_masses(ORIGINAL, (E, W))
        bridge._molar_masses(state)[:] = 0.0
        self.assertEqual(bridge.molar_masses(ORIGINAL, (E, W)), expected)


if __name__ == '__main__':
    unittest.main()
