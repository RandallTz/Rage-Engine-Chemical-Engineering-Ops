"""F8b: a species whose pure data are literature records of this repository, and a non-volatile species that
lives in a liquid which still has a vapour phase (roadmap, fermenter gaps 1 and 2).

The species is D-glucose (CAS 50-99-7). It is in none of the four fixed tables of `chemicals`, so the ordinary
route cannot build its potential at all, and it has no vapour pressure in this engine, so it never enters a
vapour phase while the other species keep theirs.

Independent references, written here with their sources, never read from the code under test:

  1. Water activity of a water + D-glucose solution, from the excess-Gibbs parameters of Goldberg and Tewari,
     J. Phys. Chem. Ref. Data 18 (1989) 809, table 6 (a fit of the isopiestic data of Stokes and Robinson and
     others, valid to 10 mol/kg): G^E / w_1 = sum_i g_i m^(i+1) [J per kg of water], with
     g1..g4 = 63.102, 27.543, -4.084, 0.183 J kg^i mol^-(i+1). Differentiating at constant solute,
         RT ln gamma_w = d G^E / d n_1 = -M_w sum_i i g_i m^(i+1),
     so a_w = x_w gamma_w. This test derives that expression here and compares the measured activity with the
     IDEAL-solution activity the engine gives (gamma_w = 1, a_w = x_w). The difference is the declared size of
     the ideal-solution assumption of the fermenter scope, not a defect: 0.03 % at 10 % w/w, 0.16 % at 20 %,
     0.53 % at 30 %, and a liquor mash runs at 15 to 25 % w/w.

  2. The pure-liquid potential of the species, from its own literature record: h_L and s_L are built from the
     declared anchor and the tabulated liquid heat capacity, and the identities of one Gibbs function
     (g = h - T s, dh/dP = v_L, ds/dP = 0, dh/dT = cp_L) are checked by finite differences here.

What this test does NOT certify: that treating dissolved glucose as ideal in mole fraction is correct away from
the band checked here, that the heat capacity of the aqueous solute is the heat capacity of a pure glucose
liquid, or any reaction of the species (its formation data are carried in the record for core/reactions, which
still needs the package of gap 3).

Run from the repository root:
    python tests/test_literature_species.py
"""
import math
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import catalogo, mezclas as mz, mezclas_datos as md

WATER, GLUCOSE, ETHANOL = '7732-18-5', '50-99-7', '64-17-5'
M_WATER, M_GLUCOSE = 18.01528e-3, 180.15588e-3
R = 8.314462618
T0, P0 = 298.15, 1e5

# Goldberg and Tewari 1989, table 6, J kg^i mol^-(i+1). Their stated range is up to 10 mol/kg.
GE_PARAMETERS = (63.102, 27.543, -4.084, 0.183)
# Their water activities at the three concentrations, as the fermenter study recorded them from the same fit.
PUBLISHED_ACTIVITY = {10.0: 0.98876, 20.0: 0.97400, 30.0: 0.95361}
# The ideal-solution activity (= the solute-free mole fraction of water) at the same concentrations.
IDEAL_ACTIVITY = {10.0: 0.98901, 20.0: 0.97561, 30.0: 0.95891}


def amounts(mass_percent, total_mass=1.0):
    """mol of (water, glucose) in `total_mass` kg of a solution of that mass percent of sugar."""
    sugar = mass_percent / 100.0 * total_mass
    return np.array([(total_mass - sugar) / M_WATER, sugar / M_GLUCOSE])


def molality(mass_percent):
    return (mass_percent / 100.0) / (M_GLUCOSE * (1.0 - mass_percent / 100.0))


def measured_water_activity(mass_percent, T=T0):
    """a_w from the published excess-Gibbs parameters, derived here (see the module docstring)."""
    m = molality(mass_percent)
    excess = sum((i + 1) * g * m ** (i + 2) for i, g in enumerate(GE_PARAMETERS))
    ln_gamma = -M_WATER * excess / (R * T)
    n = amounts(mass_percent)
    return n[0] / n.sum() * math.exp(ln_gamma)


class LiteratureRecord(unittest.TestCase):
    """The pure data come out with their sources and their own temperature domains."""

    def test_every_datum_carries_its_source_and_domain(self):
        record = catalogo.REGISTRO_LITERATURA[GLUCOSE]
        self.assertEqual(record.nombre, 'D-glucose')
        for datum in (record.vL, record.cp_L) + tuple(d for _, d in record.otros_datos):
            self.assertTrue(datum.fuente.strip(), 'a literature datum without a source')
            low, high = datum.T
            self.assertTrue(0 < low <= high, (low, high))
            self.assertIn(datum.unidad, ('m3/mol', 'J/(mol K)', 'J/mol'))
        self.assertTrue(record.no_volatil.strip())
        self.assertTrue(record.anclaje.strip())
        sources = dict(md.fuentes_literatura(GLUCOSE))
        for key in ('volumen_liquido', 'cp_liquido', 'anclaje_liquido', 'no_volatilidad', 'masa_molar',
                    'entalpia_formacion', 'entropia_estandar'):
            self.assertIn(key, sources)
            self.assertTrue(sources[key].strip())

    def test_values_and_range(self):
        species = md.especie(GLUCOSE)
        self.assertAlmostEqual(species.M, M_GLUCOSE, places=9)
        self.assertAlmostEqual(species.vL, 112.0e-6, places=12)           # table 5, 112.0 cm3/mol
        self.assertAlmostEqual(species.cp_liquido(T0), 336.3, places=9)   # table 15, 336.3 J/(mol K)
        self.assertEqual(species.T_rango, (293.15, 313.15))               # the band of its own data
        # Independent checks of the fermenter study, from Tewari, Goldberg and Kishore 1993.
        self.assertAlmostEqual(species.vL * 1e6, 111.99, delta=0.1)
        self.assertLess(abs(species.cp_liquido(T0) - 345.0) / 345.0, 0.03)

    def test_admitted_or_refused_by_the_single_rule(self):
        self.assertEqual(catalogo.faltantes('ideal', GLUCOSE, 'mezcla-ideal'), [])
        refused = catalogo.faltantes('iapws95', GLUCOSE, 'iapws95-agua')
        self.assertEqual([f['codigo'] for f in refused], ['COMPONENTE_NO_SOPORTADO'])
        # Not in the published vapour-liquid catalog, nor among the liquid-only species: no existing catalog,
        # capability or fingerprint moves because this species exists.
        self.assertNotIn(GLUCOSE, md.especies_disponibles())
        self.assertNotIn(GLUCOSE, catalogo.REGISTRO)
        self.assertNotIn(GLUCOSE, catalogo.REGISTRO_SOLO_LIQUIDO)
        self.assertIn(GLUCOSE, md.especies_literatura())
        # An unregistered species is still refused by the same rule.
        unknown = catalogo.faltantes('ideal', '57-50-1', 'mezcla-ideal')       # sucrose, not registered
        self.assertEqual([f['codigo'] for f in unknown], ['COMPONENTE_NO_SOPORTADO'])

    def test_no_vapour_branch_exists(self):
        species = md.especie(GLUCOSE)
        for call in (lambda: species.Psat(305.0), lambda: species.cp_ig(305.0), lambda: species.h_ig(305.0),
                     lambda: species.s_ig0(305.0), lambda: species.g_ig0(305.0), lambda: species.Tc,
                     lambda: md.fuente_psat(species)):
            with self.assertRaises(md.SinFaseVapor):
                call()

    def test_one_gibbs_function(self):
        """h, s, v and g of the pure liquid come from one potential, checked by finite differences here."""
        species, T, P = md.especie(GLUCOSE), 305.0, 1.3e5
        self.assertAlmostEqual(species.g_L(T, P), species.h_L(T, P) - T * species.s_L(T, P), places=9)
        dP = 1.0
        dhdP = (species.h_L(T, P + dP) - species.h_L(T, P - dP)) / (2 * dP)
        self.assertAlmostEqual(dhdP, species.vL, places=12)
        self.assertEqual(species.s_L(T, P + dP), species.s_L(T, P - dP))      # incompressible: ds/dP = 0
        dT = 1e-4
        dhdT = (species.h_L(T + dT, P) - species.h_L(T - dT, P)) / (2 * dT)
        self.assertAlmostEqual(dhdT, species.cp_liquido(T), places=6)
        dsdT = (species.s_L(T + dT, P) - species.s_L(T - dT, P)) / (2 * dT)
        self.assertAlmostEqual(T * dsdT, species.cp_liquido(T), places=5)
        # The declared anchor: its own pure liquid is its reference at (T0, P0).
        self.assertEqual(species.h_L(T0, P0), 0.0)
        self.assertEqual(species.s_L(T0, P0), 0.0)


class WaterActivityAgainstPublishedData(unittest.TestCase):
    """The ideal solution against the measured water activity, with the error recorded, not tuned away."""

    def test_reference_reproduces_the_published_activities(self):
        """First the reference itself: the expression derived here must give the published numbers."""
        for percent, published in PUBLISHED_ACTIVITY.items():
            self.assertAlmostEqual(measured_water_activity(percent), published, places=5)

    def test_ideal_solution_against_the_measurement(self):
        system = mz.Sistema('mezcla-ideal', (WATER, GLUCOSE))
        tolerated = {10.0: 0.0005, 20.0: 0.002, 30.0: 0.006}     # the declared size of the assumption
        for percent in (10.0, 20.0, 30.0):
            n = amounts(percent)
            x = n / n.sum()
            ln_gamma = system._lngamma(T0, x, [0, 1])
            self.assertEqual(float(ln_gamma[0]), 0.0)            # ideal solution: gamma = 1 by construction
            engine = float(x[0] * math.exp(ln_gamma[0]))
            # IDEAL_ACTIVITY holds the study's printed five decimals, so the comparison is to that precision.
            self.assertAlmostEqual(engine, IDEAL_ACTIVITY[percent], delta=1e-5)
            error = abs(engine - measured_water_activity(percent)) / measured_water_activity(percent)
            self.assertLess(error, tolerated[percent], f'{percent} % w/w: relative error {error:.2e}')
            # and it is not better than the study said either: the error is real and is recorded.
            self.assertGreater(error, 0.0001 if percent >= 20 else 2e-5)

    def test_unifac_is_worse_than_the_ideal_solution_for_this_sugar(self):
        """Finding, not a repair: the DDBST group assignment of `chemicals` does carry D-glucose, so the existing
        rule ADMITS it in both UNIFAC packages; their predicted water activity is further from the measurement
        than the ideal solution. This is why the fermenter scope keeps the solute ideal (roadmap F8b, gap 3)."""
        n = amounts(20.0)
        x = n / n.sum()
        ideal_error = abs(IDEAL_ACTIVITY[20.0] - PUBLISHED_ACTIVITY[20.0]) / PUBLISHED_ACTIVITY[20.0]
        for package in ('unifac-dortmund-public', 'unifac-original-public'):
            system = mz.Sistema(package, (WATER, GLUCOSE))
            activity = float(x[0] * math.exp(system._lngamma(T0, x, [0, 1])[0]))
            error = abs(activity - PUBLISHED_ACTIVITY[20.0]) / PUBLISHED_ACTIVITY[20.0]
            self.assertGreater(error, ideal_error, f'{package} would be better than ideal: {error:.2e}')


class NonVolatileBesideVolatileSpecies(unittest.TestCase):
    """The species lives in a liquid whose system keeps its vapour phase."""

    def test_the_system_knows_which_species_have_no_vapour(self):
        system = mz.Sistema('mezcla-ideal', (ETHANOL, WATER, GLUCOSE))
        self.assertEqual(system.no_volatiles, frozenset({2}))
        self.assertEqual(system._idx_vapor([0, 1, 2]), [0, 1])
        self.assertFalse(system.solo_liquido)                 # it is NOT a liquid-only system
        self.assertEqual(system.T_rango, (293.15, 313.15))    # bounded by the species' own data

    def test_a_vapour_evaluation_that_includes_it_fails_closed(self):
        system = mz.Sistema('mezcla-ideal', (WATER, GLUCOSE))
        x = np.array([0.9, 0.1])
        for call in (lambda: system.mu('vapor', 305.0, 1e5, x, [0, 1]),
                     lambda: system.lv_ln_k(305.0, 1e5, x, [0, 1]),
                     lambda: system.P_saturacion(305.0, 1)):
            with self.assertRaises(mz.FaltaParametro) as raised:
                call()
            self.assertIn(raised.exception.codigo, ('ESPECIE_NO_VOLATIL', 'COMPONENTE_NO_SOPORTADO'))
        # The volatile species of the same system still has its vapour branch.
        self.assertGreater(system.P_saturacion(305.0, 0), 4000.0)

    def test_three_species_liquid_has_no_nan_and_no_log_of_zero(self):
        system = mz.Sistema('mezcla-ideal', (ETHANOL, WATER, GLUCOSE))
        n = np.array([0.5, 40.0, 0.12])
        with np.errstate(divide='raise', invalid='raise'):
            state = system.equilibrio_TP(305.0, 1e5, n)
        self.assertEqual(len(state.fases), 1)
        phase = state.fases[0]
        for value in (phase.h, phase.s, phase.v, phase.g, phase.M, *phase.x, *phase.mu):
            self.assertTrue(math.isfinite(float(value)), value)
        residual, tolerance, _ = state.verificaciones['estabilidad']
        self.assertLessEqual(residual, tolerance)

    def test_removing_the_solute_reduces_to_todays_two_species_result(self):
        three = mz.Sistema('mezcla-ideal', (ETHANOL, WATER, GLUCOSE))
        two = mz.Sistema('mezcla-ideal', (ETHANOL, WATER))
        n = np.array([0.5, 40.0])
        got = three.equilibrio_TP(305.0, 1e5, np.append(n, 0.0))
        expected = two.equilibrio_TP(305.0, 1e5, n)
        self.assertEqual(len(got.fases), len(expected.fases))
        for a, b in zip(got.fases, expected.fases):
            self.assertEqual((a.n, a.h, a.s, a.v, a.g, a.M), (b.n, b.h, b.s, b.v, b.g, b.M))
            self.assertTrue(np.array_equal(a.x[:2], b.x))
            self.assertEqual(a.x[2], 0.0)

    def test_mash_flash_at_fermentation_conditions_is_certified(self):
        """15 to 25 % w/w sugar in water at 305 K and 1 bar: the state of a liquor mash."""
        system = mz.Sistema('mezcla-ideal', (WATER, GLUCOSE))
        for percent in (15.0, 20.0, 25.0):
            n = amounts(percent, total_mass=1.0)
            state = system.equilibrio_TP(305.0, 1e5, n)
            self.assertEqual([f.tipo for f in state.fases], ['liquido'])
            residual, tolerance, _ = state.verificaciones['estabilidad']
            self.assertLessEqual(residual, tolerance, f'{percent} % w/w not certified')
            residual, tolerance, _ = state.verificaciones['reconstruccion_material']
            self.assertLessEqual(residual, tolerance)
            # The certification really tried a vapour phase, over the volatile species alone.
            self.assertIn('vapor', state.estabilidad['candidatas'])
            self.assertGreater(state.estabilidad['tm_nueva'], 0.0)
            x = state.fases[0].x
            self.assertAlmostEqual(float(x[0]), n[0] / n.sum(), places=12)

    def test_the_pure_limit_of_the_solute_is_its_liquid(self):
        system = mz.Sistema('mezcla-ideal', (WATER, GLUCOSE))
        state = system.equilibrio_TP(305.0, 1e5, np.array([0.0, 1.0]))
        self.assertEqual([f.tipo for f in state.fases], ['liquido'])
        self.assertEqual(state.estabilidad['candidatas'], ['liquido'])
        self.assertTrue(state.estabilidad['sin_vapor'].strip())

    def test_a_vapour_separates_with_an_exact_zero_of_the_solute(self):
        """Where a vapour really forms, it holds an exact zero of the non-volatile species, and the split obeys a
        two-phase relation written here independently of the solver: with y_w = 1 the equality of potentials of an
        ideal liquid and an ideal vapour reads x_w = P / (Psat_w(T) exp(v_L (P - Psat_w) / R T)) (Raoult with the
        Poynting factor). It is checked against the package's own Psat and, to its known accuracy, against the
        independent IAPWS-95 saturation pressure. The sugar's own pure-liquid potential does not enter: under an
        ideal solution the water equilibrium depends on x_w alone, which is part of the declared assumption."""
        from chemicals.iapws import iapws95_Psat
        system = mz.Sistema('mezcla-ideal', (WATER, GLUCOSE))
        n = amounts(20.0)
        for T, P in ((313.15, 4000.0), (313.15, 5000.0), (305.0, 3000.0)):
            state = system.equilibrio_TP(T, P, n)
            self.assertEqual(sorted(f.tipo for f in state.fases), ['liquido', 'vapor'])
            vapour = next(f for f in state.fases if f.tipo == 'vapor')
            liquid = next(f for f in state.fases if f.tipo == 'liquido')
            self.assertEqual(float(vapour.x[1]), 0.0)                 # not a trace: an exact zero
            self.assertEqual(float(vapour.x[0]), 1.0)
            self.assertTrue(math.isnan(float(vapour.mu[1])))          # it has no potential in that phase
            self.assertTrue(math.isfinite(float(vapour.mu[0])))
            # every mole of sugar stayed in the liquid
            self.assertAlmostEqual(float(liquid.n * liquid.x[1]), float(n[1]), places=12)
            for key in ('equilibrio', 'estabilidad', 'reconstruccion_material'):
                residual, tolerance, _ = state.verificaciones[key]
                self.assertLessEqual(residual, tolerance, key)
            vL = system.vL[0]
            for source, psat, tolerance in (('package Wagner', system.esp[0].Psat(T), 1e-7),
                                            ('IAPWS-95', iapws95_Psat(T), 2e-3)):
                poynting = math.exp(vL * (P - psat) / (R * T))
                reference = P / (psat * poynting)
                self.assertAlmostEqual(float(liquid.x[0]) / reference, 1.0, delta=tolerance, msg=source)

    def test_more_phases_than_that_are_refused_with_their_reason(self):
        """Declared limit: only one liquid with one vapour is solved beside a non-volatile species. A third phase
        is refused with its reason, never published with an invented trace of sugar in the vapour."""
        system = mz.Sistema('mezcla-ideal', (WATER, GLUCOSE))
        n = amounts(20.0)
        trial = np.array([1.0, 0.0])
        with self.assertRaises(mz.FueraDeAlcance) as raised:
            system._minimizar_G(313.15, 4000.0, [('liquido', n * 0.5), ('liquido', n * 0.5)],
                                ('vapor', trial), n, [0, 1])
        self.assertTrue(raised.exception.datos.get('vapor_con_no_volatil'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
