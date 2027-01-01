"""F8c: one liquid with solvents described by an activity model, a dissolved gas and an ideal non-volatile
solute (roadmap, fermenter gap 3).

The package is `unifac-dortmund-solutes`: ethanol and water by UNIFAC Dortmund on the solute-free composition,
carbon dioxide by Henry's law on the IAPWS G7-04 record of the (CO2, water) pair, and D-glucose as an ideal
non-volatile solute of its literature record. The excess Gibbs energy of the whole liquid is

    G^E(T, n) = n_S g^E(T, x'),   n_S = sum of the solvents,   x'_j = n_j / n_S

so the solvents keep exactly their UNIFAC coefficients and every solute has ln gamma = 0.

Independent references, written here with their sources, never read from the code under test:

  1. The check value of IAPWS G7-04 (2004) itself, table 4: ln(k_H/GPa) = -1.7508 for CO2 in H2O at 300 K. The
     test evaluates eq. 3 and eq. 4 from coefficients written out here and compares both with the package.

  2. The recommended mole-fraction solubility of CO2 in PURE ETHANOL at a partial pressure of 101.3 kPa,
     IUPAC-NIST Solubility Data Series vol. 50 (P.G.T. Fogg, 1992, "Carbon Dioxide in Non-aqueous Solvents at
     Pressures Less Than 200 kPa"), critical evaluation of carbon dioxide in alcohols:
         ln x_CO2 = -22.278 + 2027.1/(T/K) + 1.8521 ln(T/K),   277.9-333.4 K,   sd(x) = 1.56e-5
     whose value at 298.15 K, 0.007251, is the same volume's table 1 entry (0.007251 +- 0.000016). It is used
     here only to MEASURE the size of the package's declared assumption (the pure-water Henry constant is used
     for the whole solvent mixture), never to fit a mixed constant.

  3. The Wagner vapour-pressure form, written out here from the coefficients of the fixed table, and the
     two-phase relations of the flash (Raoult with the Poynting factor for each solvent, Henry with its own
     pressure correction for CO2, an exact zero for the non-volatile solute), solved by an independently
     written Newton iteration in `independent_flash` below. The activity coefficients of that independent
     solution come from the PUBLISHED package `unifac-dortmund-public` applied to the solute-free composition,
     which is a different code path from the one under test.

  4. The formation data of the two solutes: the aqueous record of D-glucose (Goldberg and Tewari 1989, table
     15) converted here, independently, from the molality standard state to the mole-fraction one, and the
     ideal-gas table of `chemicals` for CO2. The heat of fermentation that follows is compared with the
     -101.28 kJ/mol published by Gonzalez-Hernandez et al. 2024 for anaerobic fermentation, which the package
     MISSES by about 15 % because UNIFAC Dortmund gives only a third of the measured heat of dissolving ethanol
     in water. That is a recorded property limit of the package, not a defect to tune away.

What this test does NOT certify: that the linear Henry law holds above the 101.3 kPa where it is checked here
(everything above it is a declared extrapolation), that the pure-water Henry constant is right for a solvent
that holds ethanol (its error is measured here and declared, not corrected), that the ideal solute is right
outside the 15 to 25 % w/w band of a mash, or any kinetics (gap 4).

Run from the repository root:
    python tests/test_solvent_solute_package.py
"""
import math
from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import catalogo, mezclas as mz, mezclas_datos as md
from core.reactions import chemical_equilibrium as ce
from core.termodinamica import permanent_gases as pg

ETHANOL, WATER, GLUCOSE, CO2, NITROGEN = '64-17-5', '7732-18-5', '50-99-7', '124-38-9', '7727-37-9'
SPECIES = (ETHANOL, WATER, GLUCOSE, CO2)
PACKAGE = 'unifac-dortmund-solutes'
M = {ETHANOL: 46.06844e-3, WATER: 18.01528e-3, GLUCOSE: 180.15588e-3, CO2: 44.0095e-3}
R = 8.314462618
T0, P0 = 298.15, 1e5
ATM = 101325.0

# --- reference 1: IAPWS G7-04, written out here -------------------------------------------------------------
TC_WATER, PC_WATER = 647.096, 22.064e6
IAPWS_SATURATION = ((-7.85951783, 1.0), (1.84408259, 1.5), (-11.7866497, 3.0), (22.6807411, 3.5),
                    (-15.9618719, 4.0), (1.80122502, 7.5))
IAPWS_CO2 = (-8.55445, 4.01195, 9.52345)            # A, B, C of table 2 for CO2 in H2O
IAPWS_CO2_RANGE = (274.19, 642.66)
IAPWS_CHECK_300K = -1.7508                          # ln(k_H/GPa) at 300 K, table 4


def iapws_water_saturation(T):
    """p1*(T) [Pa] from IAPWS G7-04 eq. 4, written out here."""
    tr = T / TC_WATER
    tau = 1.0 - tr
    return PC_WATER * math.exp(sum(a * tau ** b for a, b in IAPWS_SATURATION) / tr)


def iapws_henry(T, coefficients=IAPWS_CO2):
    """k_H(T) [Pa] from IAPWS G7-04 eq. 3, written out here."""
    A, B, C = coefficients
    tr = T / TC_WATER
    tau = 1.0 - tr
    ln_ratio = (A + B * tau ** 0.355) / tr + C * tr ** -0.41 * math.exp(tau)
    return iapws_water_saturation(T) * math.exp(ln_ratio)


# --- reference 2: IUPAC-NIST SDS vol. 50, CO2 in ethanol ----------------------------------------------------
def sds50_ethanol_solubility(T):
    """Mole fraction of CO2 in pure ethanol at a partial pressure of 101.3 kPa (Fogg 1992)."""
    return math.exp(-22.278 + 2027.1 / T + 1.8521 * math.log(T))


SDS50_RANGE = (277.9, 333.4)
SDS50_TABLE1_298 = 0.007251          # table 1 of the same critical evaluation, +- 0.000016


# --- reference 3: the Wagner form and an independent two-phase solution --------------------------------------
def wagner_psat(cas, T):
    """Psat [Pa] from the fixed Wagner tables, with both forms written out here instead of read from the code.

    Ethanol is in the Poling table (exponents 1, 1.5, 2.5, 5) and water in the McGarry table (1, 1.5, 3, 6)."""
    from chemicals import vapor_pressure as vp
    with md.CARGA_DATOS:
        poling = cas in vp.Psat_data_WagnerPoling.index
        row = vp.Psat_data_WagnerPoling.loc[cas] if poling else vp.Psat_data_WagnerMcGarry.loc[cas]
    A, B, C, D = (float(row.A), float(row.B), float(row.C), float(row.D))
    Tc, Pc = float(row.Tc), float(row.Pc)
    tau = 1.0 - T / Tc
    if poling:
        numerator = A * tau + B * tau ** 1.5 + C * tau ** 2.5 + D * tau ** 5
    else:
        numerator = A * tau + B * tau ** 1.5 + C * tau ** 3 + D * tau ** 6
    return Pc * math.exp(numerator * Tc / T)


def independent_flash(T, P, z, v_liquid, seed=0.05):
    """An isothermal flash of (ethanol, water, D-glucose, CO2) written from the equations here.

    For each solvent j:   y_j P = x_j gamma_j(x') Psat_j exp(v_j (P - Psat_j) / R T)
    for CO2:              y_c P = x_c k_H(T) exp(v_c (P - p1*(T)) / R T)
    for D-glucose:        y_g = 0
    with gamma from the published package `unifac-dortmund-public` on the solute-free composition x'. Solved for
    the vapour fraction and the liquid composition by a damped Newton on the Rachford-Rice function, with the
    K values refreshed from x' at every step. Returns (beta, x, y) or None if no vapour is consistent."""
    published = mz.Sistema('unifac-dortmund-public', [ETHANOL, WATER])
    glucose, carbon = 2, 3
    kH = iapws_henry(T)
    ps_water = iapws_water_saturation(T)
    z = np.asarray(z, dtype=float) / np.sum(z)
    beta = seed
    x = z.copy()
    for _ in range(400):
        xs = x[:2] / x[:2].sum()
        gamma = np.exp(published._lngamma(T, xs, [0, 1]))
        K = np.zeros(4)
        for j in (0, 1):
            psat = wagner_psat(SPECIES[j], T)
            K[j] = gamma[j] * psat * math.exp(v_liquid[j] * (P - psat) / (R * T)) / P
        K[carbon] = kH * math.exp(v_liquid[carbon] * (P - ps_water) / (R * T)) / P
        K[glucose] = 0.0
        f = float(np.sum(z * (K - 1.0) / (1.0 + beta * (K - 1.0))))
        df = float(-np.sum(z * (K - 1.0) ** 2 / (1.0 + beta * (K - 1.0)) ** 2))
        step = -f / df
        beta = min(max(beta + step, 1e-14), 1.0 - 1e-14)
        x_new = z / (1.0 + beta * (K - 1.0))
        x_new = x_new / x_new.sum()
        if np.max(np.abs(x_new - x)) < 1e-15 and abs(f) < 1e-14:
            x = x_new
            break
        x = x_new
    y = K * x
    y = y / y.sum()
    if not 0.0 < beta < 1.0:
        return None
    return beta, x, y


def amounts(mass_percent_ethanol, mass_percent_sugar, co2_per_mole, basis=100.0):
    """Moles of (ethanol, water, D-glucose, CO2) for a mash given as mass percentages, plus CO2 as a mole
    fraction of the sugar-bearing liquid."""
    water = basis - mass_percent_ethanol - mass_percent_sugar
    n = np.array([mass_percent_ethanol / M[ETHANOL], water / M[WATER], mass_percent_sugar / M[GLUCOSE], 0.0])
    n[3] = co2_per_mole * n[:3].sum()
    return n


class HenryRecordOfCarbonDioxide(unittest.TestCase):
    """The CO2 record: its own check value, its published solubility, its range and its declared assumption."""

    def setUp(self):
        self.record = pg.dissolved_gas(CO2, WATER)

    def test_the_record_carries_its_source_and_its_range(self):
        self.assertEqual(self.record.T_henry, IAPWS_CO2_RANGE)
        self.assertEqual(self.record.henry, IAPWS_CO2)
        self.assertIn('IAPWS G7-04', self.record.fuente_henry)
        self.assertIn('Paulechka', self.record.fuente_vL)
        self.assertIn('Moore', self.record.fuente_vL)                 # the independent check of the volume
        self.assertAlmostEqual(self.record.vL, 33.8e-6, places=12)
        self.assertIn('Poling', self.record.fuente_cp)

    def test_the_guidelines_own_check_value_at_300_K(self):
        """IAPWS G7-04 table 4: ln(k_H/GPa) = -1.7508 for CO2 in H2O at 300 K."""
        reference = math.log(iapws_henry(300.0) / 1e9)
        self.assertAlmostEqual(reference, IAPWS_CHECK_300K, places=4)
        package = math.log(self.record.henry_constant(300.0) / 1e9)
        self.assertAlmostEqual(package, IAPWS_CHECK_300K, places=4)
        self.assertAlmostEqual(package, reference, places=12)

    def test_the_solubility_at_298_15_K_and_one_atmosphere(self):
        """0.0340 mol per kg of water, the number the fermenter study recorded."""
        kH = self.record.henry_constant(T0)
        x = ATM / kH
        self.assertAlmostEqual(x, 6.117e-4, delta=1e-7)
        molality = x / (1.0 - x) / M[WATER]
        self.assertAlmostEqual(molality, 0.0340, delta=5e-5)

    def test_the_slope_of_the_henry_constant_is_the_derivative_of_its_own_expression(self):
        for T in (280.0, 298.15, 305.0, 400.0):
            h = T * 1e-6
            numeric = (math.log(iapws_henry(T + h)) - math.log(iapws_henry(T - h))) / (2.0 * h)
            self.assertAlmostEqual(self.record.ln_henry(T)[1], numeric, delta=1e-8)

    def test_carbon_dioxide_is_not_admitted_to_the_permanent_gas_package(self):
        """Its critical temperature is inside the fermenter window, so `ideal-gas-henry` keeps its premise."""
        self.assertNotIn(CO2, pg.GASES)
        self.assertIn(CO2, pg.SOLUTES)
        self.assertLessEqual(set(pg.GASES), set(pg.SOLUTES))
        with self.assertRaises(mz.FaltaParametro):
            mz.Sistema('ideal-gas-henry', [WATER, CO2])

    def test_the_declared_ethanol_assumption_and_its_measured_size(self):
        """The package uses the pure-water constant for the whole solvent; this is how wrong that is."""
        self.assertAlmostEqual(sds50_ethanol_solubility(T0), SDS50_TABLE1_298, delta=2e-5)
        self.assertLessEqual(SDS50_RANGE[0], T0)
        self.assertLessEqual(T0, SDS50_RANGE[1])
        in_water = ATM / self.record.henry_constant(T0)
        in_ethanol = sds50_ethanol_solubility(T0)
        ratio = in_ethanol / in_water
        self.assertAlmostEqual(ratio, 11.85, delta=0.05)
        # a finished mash at 10 % w/w ethanol
        x_ethanol = (10.0 / M[ETHANOL]) / (10.0 / M[ETHANOL] + 90.0 / M[WATER])
        self.assertAlmostEqual(x_ethanol, 0.041641, delta=1e-5)
        linear = (1.0 - x_ethanol) * in_water + x_ethanol * in_ethanol
        logarithmic = in_water * ratio ** x_ethanol
        self.assertAlmostEqual(linear / in_water - 1.0, 0.452, delta=0.01)
        self.assertAlmostEqual(logarithmic / in_water - 1.0, 0.108, delta=0.01)
        # the package reports the pure-water value: the gap above is declared, not corrected
        system = mz.Sistema(PACKAGE, SPECIES)
        self.assertAlmostEqual(system.esp[3].henry_constant(T0), self.record.henry_constant(T0), places=12)

    def test_the_declared_limit_of_the_linear_law(self):
        self.assertEqual(pg.DILUTE_LIMITS[(CO2, WATER)], 2e-3)
        self.assertEqual(self.record.limite_dilucion, 2e-3)
        self.assertIsNone(pg.dissolved_gas(NITROGEN, WATER).dilute_limit)
        self.assertEqual(pg.dissolved_gas(NITROGEN, WATER).limite_dilucion, pg.DILUTE_LIMIT)


class ExcessGibbsOfSolventsAndSolutes(unittest.TestCase):
    """G^E = n_S g^E(x'): the solvents' own coefficients, zero for the solutes, and the derivative identities."""

    def setUp(self):
        self.system = mz.Sistema(PACKAGE, SPECIES)
        self.published = mz.Sistema('unifac-dortmund-public', [ETHANOL, WATER])
        self.idx = [0, 1, 2, 3]

    def compositions(self):
        return [np.array([0.030, 0.944, 0.0255, 5.0e-4]),
                np.array([0.100, 0.860, 0.0396, 4.0e-4]),
                np.array([0.005, 0.980, 0.0147, 2.0e-4]),
                np.array([0.250, 0.700, 0.0495, 5.0e-4])]

    def test_the_solutes_have_exactly_no_activity_coefficient(self):
        for x in self.compositions():
            lg = self.system._lngamma(305.0, x, self.idx)
            self.assertEqual(lg[2], 0.0)
            self.assertEqual(lg[3], 0.0)

    def test_the_solvents_keep_their_unifac_coefficients_on_the_solute_free_composition(self):
        for x in self.compositions():
            xs = x[:2] / x[:2].sum()
            reference = self.published._lngamma(305.0, xs, [0, 1])
            lg = self.system._lngamma(305.0, x, self.idx)
            self.assertEqual(list(lg[:2]), list(reference))      # bit-identical, not merely close

    def test_the_molar_excess_gibbs_energy_is_the_sum_over_the_solvents(self):
        for x in self.compositions():
            lg = self.system._lngamma(305.0, x, self.idx)
            model = self.system._modelo_sub(self.idx)
            self.assertAlmostEqual(model.gE_RT(305.0, x), float(np.sum(x * lg)), delta=1e-12)

    def test_gibbs_duhem_along_a_path_at_constant_temperature_and_pressure(self):
        """sum_i x_i d(ln gamma_i) = 0 at constant T and P, for a path inside the simplex."""
        model = self.system._modelo_sub(self.idx)
        a = np.array([0.030, 0.944, 0.0255, 5.0e-4])
        b = np.array([0.150, 0.800, 0.0495, 5.0e-4])
        a, b = a / a.sum(), b / b.sum()
        for t in (0.2, 0.5, 0.8):
            h = 1e-6
            x = a + t * (b - a)
            lo = model.lngamma(305.0, a + (t - h) * (b - a))
            hi = model.lngamma(305.0, a + (t + h) * (b - a))
            derivative = (hi - lo) / (2.0 * h)
            self.assertAlmostEqual(float(np.sum(x * derivative)), 0.0, delta=1e-6)

    def test_the_chemical_potentials_are_derivatives_of_the_total_gibbs_energy(self):
        T, P = 305.0, 1.5e5
        n = amounts(5.0, 20.0, 5.0e-4)
        mu = self.system.mu('liquido', T, P, n / n.sum(), self.idx)

        def total_G(amount):
            phase = self.system.fase('l', 'liquido', T, P, amount, self.idx)
            return phase.n * phase.g

        for i in range(4):
            # a relative step of 1e-4: smaller steps are round-off bound on the trace of CO2 (n = 2e-3 mol)
            h = n[i] * 1e-4
            up, down = n.copy(), n.copy()
            up[i] += h
            down[i] -= h
            numeric = (total_G(up) - total_G(down)) / (2.0 * h)
            self.assertAlmostEqual(numeric / mu[i] - 1.0, 0.0, delta=1e-6, msg=SPECIES[i])

    def test_the_enthalpy_follows_gibbs_helmholtz(self):
        """h = -T^2 d(g/T)/dT at constant P and composition, for the liquid and for the vapour."""
        P = 1.2e5
        n = amounts(5.0, 20.0, 5.0e-4)
        for tipo, idx, amount in (('liquido', self.idx, n), ('vapor', [0, 1, 3], n[[0, 1, 3]])):
            for T in (300.0, 305.0, 310.0):
                h = 1e-3

                def g_over_T(temperature):
                    phase = self.system.fase('p', tipo, temperature, P, amount, idx)
                    return phase.g / temperature

                numeric = (g_over_T(T + h) - g_over_T(T - h)) / (2.0 * h)
                phase = self.system.fase('p', tipo, T, P, amount, idx)
                self.assertAlmostEqual(-T * T * numeric / phase.h - 1.0, 0.0, delta=1e-7)

    def test_the_fingerprint_records_the_form_and_the_two_routes(self):
        identity = self.system.liq.identidad()
        self.assertIn("G^E = n_S g^E(x')", identity['forma'])
        self.assertEqual(identity['solventes'], [0, 1])
        self.assertEqual(identity['solutos'], [2, 3])
        self.assertEqual(identity['unifac']['variante'], 'dortmund')
        self.assertTrue(self.system.huella().startswith('sha256:'))
        for text in ('IAPWS G7-04', 'Goldberg and Tewari', 'UNIFAC dortmund', 'ln gamma = 0'):
            self.assertIn(text, self.system.procedencia)


class ReductionToThePublishedPackages(unittest.TestCase):
    """With the solutes taken out, the package IS the published one it was built from."""

    def test_ethanol_and_water_alone_are_bit_identical_to_unifac_dortmund_public(self):
        new = mz.Sistema(PACKAGE, [ETHANOL, WATER])
        old = mz.Sistema('unifac-dortmund-public', [ETHANOL, WATER])
        self.assertEqual(new.T_rango, old.T_rango)
        n = np.array([0.3, 0.7])
        for T, P in ((300.0, 1e5), (305.0, 1.5e5), (310.0, 1e5)):
            for tipo in ('liquido', 'vapor'):
                a = new.fase('p', tipo, T, P, n, [0, 1])
                b = old.fase('p', tipo, T, P, n, [0, 1])
                for field in ('h', 's', 'g', 'v', 'M'):
                    self.assertEqual(getattr(a, field), getattr(b, field), f'{tipo}.{field}')
                self.assertEqual(list(a.mu), list(b.mu))
            ea, eb = new.equilibrio_TP(T, P, n), old.equilibrio_TP(T, P, n)
            self.assertEqual([f.id for f in ea.fases], [f.id for f in eb.fases])
            for fa, fb in zip(ea.fases, eb.fases):
                self.assertEqual(fa.n, fb.n)
                self.assertEqual(list(fa.x), list(fb.x))

    def test_water_with_nitrogen_is_bit_identical_to_ideal_gas_henry(self):
        """The reduction the brief asks for: one solvent, so g^E is identically zero."""
        new = mz.Sistema(PACKAGE, [WATER, NITROGEN])
        old = mz.Sistema('ideal-gas-henry', [WATER, NITROGEN])
        self.assertEqual(new.T_rango, old.T_rango)
        self.assertEqual(new.gases.keys(), old.gases.keys())
        self.assertEqual(new.esp[1], old.esp[1])
        n = np.array([1.0, 2.0e-4])
        for T, P in ((300.0, 1e5), (305.0, 2e5)):
            for tipo in ('liquido', 'vapor'):
                a = new.fase('p', tipo, T, P, n, [0, 1])
                b = old.fase('p', tipo, T, P, n, [0, 1])
                self.assertEqual(list(a.mu), list(b.mu))
                self.assertEqual((a.h, a.s, a.g, a.v), (b.h, b.s, b.g, b.v))
            ea, eb = new.equilibrio_TP(T, P, n), old.equilibrio_TP(T, P, n)
            self.assertEqual([(f.id, f.n, tuple(f.x)) for f in ea.fases],
                             [(f.id, f.n, tuple(f.x)) for f in eb.fases])

    def test_water_with_sugar_reproduces_the_published_water_activities(self):
        """The ideal solute of gaps 1 and 2, now inside this package: the same numbers."""
        system = mz.Sistema(PACKAGE, [WATER, GLUCOSE])
        published = {10.0: 0.98876, 20.0: 0.97400, 30.0: 0.95361}    # Goldberg and Tewari 1989, table 6
        ideal = {10.0: 0.98901, 20.0: 0.97561, 30.0: 0.95891}
        error = {10.0: 0.00026, 20.0: 0.00165, 30.0: 0.00556}
        for percent, expected in ideal.items():
            n = np.array([(100.0 - percent) / M[WATER], percent / M[GLUCOSE]])
            x = n / n.sum()
            activity = float(x[0] * math.exp(system._lngamma(T0, x, [0, 1])[0]))
            self.assertAlmostEqual(activity, expected, delta=1e-5)
            self.assertAlmostEqual(activity / published[percent] - 1.0, error[percent], delta=1e-4)

    def test_the_existing_packages_keep_their_fingerprints(self):
        """Nothing in the published packages moved: their data fingerprints are recorded here."""
        fingerprints = {}
        for package, species in (('unifac-dortmund-public', [ETHANOL, WATER]),
                                 ('ideal-gas-henry', [WATER, NITROGEN]),
                                 ('mezcla-ideal', [ETHANOL, WATER])):
            fingerprints[package] = mz.Sistema(package, species).huella()
        # the same systems built again must agree, and none of them may equal the new package's
        for package, species in (('unifac-dortmund-public', [ETHANOL, WATER]),
                                 ('ideal-gas-henry', [WATER, NITROGEN]),
                                 ('mezcla-ideal', [ETHANOL, WATER])):
            self.assertEqual(mz.Sistema(package, species).huella(), fingerprints[package])
        self.assertNotIn(mz.Sistema(PACKAGE, [ETHANOL, WATER]).huella(), set(fingerprints.values()))


class FermenterFlash(unittest.TestCase):
    """The four species at the fermenter's conditions, against the independent solution written above."""

    def setUp(self):
        self.system = mz.Sistema(PACKAGE, SPECIES)
        self.v_liquid = np.array([e.vL for e in self.system.esp])

    def conditions(self):
        return [(303.15, 1e5), (305.0, 1e5), (305.0, 1.5e5), (308.0, 2e5), (303.15, 2e5)]

    def test_a_realistic_mash_splits_and_agrees_with_the_independent_solution(self):
        n = amounts(5.0, 20.0, 2.0e-3)
        z = n / n.sum()
        for T, P in self.conditions():
            state = self.system.equilibrio_TP(T, P, n)
            self.assertEqual(len(state.fases), 2, f'{T} K, {P} Pa')
            vapour = next(f for f in state.fases if f.tipo == 'vapor')
            liquid = next(f for f in state.fases if f.tipo == 'liquido')
            self.assertLessEqual(state.verificaciones['equilibrio'][0], mz.TOL_MU)
            reference = independent_flash(T, P, z, self.v_liquid)
            self.assertIsNotNone(reference, f'{T} K, {P} Pa')
            beta, x, y = reference
            self.assertAlmostEqual(vapour.n / n.sum(), beta, delta=1e-7)
            for i in range(4):
                self.assertAlmostEqual(liquid.x[i], x[i], delta=max(1e-9, 1e-6 * abs(x[i])), msg=f'x[{i}]')
            # the vapour is built over the volatile species only, so the sugar is an exact zero there
            self.assertEqual(vapour.x[2], 0.0)
            for i in (0, 1, 3):
                self.assertAlmostEqual(vapour.x[i], y[i], delta=max(1e-9, 1e-6 * abs(y[i])), msg=f'y[{i}]')

    def test_all_of_the_sugar_stays_in_the_liquid(self):
        n = amounts(5.0, 20.0, 2.0e-3)
        state = self.system.equilibrio_TP(305.0, 1e5, n)
        liquid = next(f for f in state.fases if f.tipo == 'liquido')
        self.assertAlmostEqual(liquid.n * liquid.x[2], n[2], delta=1e-12 * n[2])

    def test_without_carbon_dioxide_it_is_the_three_species_liquid(self):
        n = amounts(5.0, 20.0, 0.0)
        state = self.system.equilibrio_TP(305.0, 1e5, n)
        self.assertEqual([f.tipo for f in state.fases], ['liquido'])
        with np.errstate(divide='raise', invalid='raise'):
            mu = self.system.mu('liquido', 305.0, 1e5, state.fases[0].x[:3], [0, 1, 2])
        self.assertTrue(np.all(np.isfinite(mu)))

    def test_without_sugar_it_reduces_to_the_three_species_result(self):
        """Take the sugar out and the package must give what it gives without the species at all."""
        n = amounts(5.0, 20.0, 2.0e-3)
        n[2] = 0.0
        full = self.system.equilibrio_TP(305.0, 1e5, n)
        three = mz.Sistema(PACKAGE, [ETHANOL, WATER, CO2])
        other = three.equilibrio_TP(305.0, 1e5, n[[0, 1, 3]])
        self.assertEqual([f.id for f in full.fases], [f.id for f in other.fases])
        for a, b in zip(full.fases, other.fases):
            self.assertEqual(a.n, b.n)
            self.assertEqual(list(a.x[[0, 1, 3]]), list(b.x))

    def test_without_ethanol_it_is_water_sugar_and_carbon_dioxide(self):
        n = amounts(0.0, 20.0, 2.0e-3)
        state = self.system.equilibrio_TP(305.0, 1e5, n)
        self.assertEqual(len(state.fases), 2)
        vapour = next(f for f in state.fases if f.tipo == 'vapor')
        self.assertEqual(vapour.x[0], 0.0)
        self.assertEqual(vapour.x[2], 0.0)
        liquid = next(f for f in state.fases if f.tipo == 'liquido')
        # with one solvent there is no excess Gibbs energy at all
        self.assertEqual(list(self.system._lngamma(305.0, liquid.x[[1, 2, 3]], [1, 2, 3])), [0.0, 0.0, 0.0])

    def test_the_vapour_disappears_when_the_pressure_rises(self):
        """Above the bubble pressure every mole is in the liquid, and the sugar never blocks the search."""
        n = amounts(5.0, 20.0, 2.0e-3)
        split = self.system.equilibrio_TP(305.0, 1e5, n)
        self.assertEqual(len(split.fases), 2)
        single = self.system.equilibrio_TP(305.0, 4e5, n)
        self.assertEqual([f.tipo for f in single.fases], ['liquido'])
        self.assertAlmostEqual(single.fases[0].n, n.sum(), delta=1e-12 * n.sum())
        self.assertLessEqual(single.estabilidad['tm_min'], mz.TOL_TM)

    def test_the_whole_liquid_is_reconstructed_and_certified(self):
        n = amounts(5.0, 20.0, 2.0e-3)
        for T, P in self.conditions():
            state = self.system.equilibrio_TP(T, P, n)
            self.assertLessEqual(state.verificaciones['reconstruccion_material'][0], 1e-12)
            self.assertLessEqual(state.estabilidad['tm_min'], mz.TOL_TM)


class DeclaredLimits(unittest.TestCase):
    """What the package refuses, and why, located instead of silently widened."""

    def test_a_liquid_of_solutes_alone_is_refused(self):
        with self.assertRaises(mz.FaltaParametro) as raised:
            mz.Sistema(PACKAGE, [GLUCOSE, CO2])
        self.assertEqual(raised.exception.detalle['tipo'], 'solvente')

    def test_a_dissolved_solute_without_water_is_refused(self):
        with self.assertRaises(mz.FaltaParametro) as raised:
            mz.Sistema(PACKAGE, [ETHANOL, CO2])
        self.assertEqual(raised.exception.detalle['tipo'], 'solvente')

    def test_a_solvent_without_unifac_groups_is_refused_by_the_single_rule(self):
        missing = catalogo.faltantes('solvent_solute', '7664-41-7', PACKAGE)
        self.assertTrue(missing)
        solute = catalogo.faltantes('solvent_solute', GLUCOSE, PACKAGE)
        self.assertEqual(solute, [])
        gas = catalogo.faltantes('solvent_solute', CO2, PACKAGE)
        self.assertEqual(gas, [])
        for cas in (ETHANOL, WATER):
            self.assertEqual(catalogo.faltantes('solvent_solute', cas, PACKAGE), [])

    def test_above_the_declared_dilution_limit_the_liquid_is_refused(self):
        system = mz.Sistema(PACKAGE, SPECIES)
        limit = system.gases[3].limite_dilucion
        n = amounts(5.0, 20.0, 0.0)
        n[3] = limit * 0.5 * n[:3].sum()
        # 4.5 bar, inside the package's own pressure window: the solute saturates near x = 2.3e-3 there
        system.equilibrio_TP(305.0, 4.5e5, n)               # below the limit: a certified liquid
        n[3] = limit * 2.0 * n[:3].sum()
        with self.assertRaises(mz.FueraDeAlcance) as raised:
            system.equilibrio_TP(305.0, 4.5e5, n)
        self.assertTrue(raised.exception.datos.get('limite_dilucion'))

    def test_a_liquid_only_system_is_refused_while_a_solute_is_dissolved(self):
        with self.assertRaises(mz.FaltaParametro) as raised:
            mz.Sistema(PACKAGE, [WATER, CO2], solo_liquido=True)
        self.assertEqual(raised.exception.codigo, 'ESPECIE_SOLO_LIQUIDO')

    def test_every_vapour_quantity_of_the_non_volatile_solute_is_refused(self):
        system = mz.Sistema(PACKAGE, SPECIES)
        x = np.array([0.03, 0.944, 0.0255, 5e-4])
        for call in (lambda: system.mu('vapor', 305.0, 1e5, x, [0, 1, 2, 3]),
                     lambda: system.lv_ln_k(305.0, 1e5, x, [0, 1, 2, 3]),
                     lambda: system.P_saturacion(305.0, 2)):
            with self.assertRaises(mz.FaltaParametro) as raised:
                call()
            self.assertEqual(raised.exception.codigo, 'ESPECIE_NO_VOLATIL')

    def test_a_pure_dissolved_solute_has_no_saturation_pressure(self):
        system = mz.Sistema(PACKAGE, SPECIES)
        with self.assertRaises(mz.FueraDeAlcance) as raised:
            system.P_saturacion(305.0, 3)
        self.assertTrue(raised.exception.datos.get('falta_solvente'))

    def test_the_temperature_range_is_the_intersection_of_the_records(self):
        """The sugar's literature band is the narrowest, and it covers the fermenter."""
        system = mz.Sistema(PACKAGE, SPECIES)
        self.assertEqual(system.T_rango, (293.15, 313.15))
        self.assertLessEqual(system.T_rango[0], 303.0)
        self.assertGreaterEqual(system.T_rango[1], 308.0)
        with self.assertRaises(mz.FueraDeAlcance):
            system.dominio(320.0, 1e5)


class FormationReferencesOfBothSolutes(unittest.TestCase):
    """The reaction anchor of each solute, and the heat of fermentation it gives."""

    def setUp(self):
        self.system = mz.Sistema(PACKAGE, SPECIES)
        self.phase = ce.PackagePhase(self.system, 'liquido')

    def test_the_aqueous_record_is_converted_to_the_mole_fraction_standard_state(self):
        """mu^0_x = mu^0_m - R T ln(M_w m0): the enthalpy is kept and the entropy drops by R ln(1/(M_w m0))."""
        Hf, S0, provenance = catalogo.formacion_acuosa(GLUCOSE)
        self.assertAlmostEqual(Hf, -1262.194e3, places=3)
        shift = R * math.log(1.0 / (18.01528e-3 * 1.0))
        self.assertAlmostEqual(shift, 33.39533, places=5)
        self.assertAlmostEqual(S0, 271.525 - shift, places=6)
        self.assertAlmostEqual(provenance['tabulated']['S0'], 271.525, places=6)
        self.assertIn('Goldberg and Tewari', provenance['Hf'])
        self.assertIn('Goldberg and Tewari', provenance['S0'])
        self.assertIn('(ao)', provenance['state'])
        self.assertIsNone(catalogo.formacion_acuosa(WATER))

    def test_the_phase_uses_the_aqueous_record_for_the_sugar_and_the_gas_table_for_carbon_dioxide(self):
        from chemicals import reaction as rx
        self.assertAlmostEqual(self.phase.Hf[2], -1262.194e3, places=3)
        self.assertAlmostEqual(self.phase.S0[2], 271.525 - R * math.log(1.0 / 18.01528e-3), places=6)
        self.assertAlmostEqual(self.phase.Hf[3], float(rx.Hfg(CO2)), places=6)
        self.assertAlmostEqual(self.phase.S0[3], float(rx.S0g(CO2)), places=6)
        self.assertEqual(self.phase.provenance['formation'][GLUCOSE]['anchor'], 'aqueous-solute')
        self.assertEqual(self.phase.provenance['formation'][CO2]['state'], 'ideal gas, 298.15 K, 1 bar')

    def test_a_vapour_phase_over_the_non_volatile_solute_is_refused(self):
        with self.assertRaises(ce.ChemicalEquilibriumError) as raised:
            ce.PackagePhase(self.system, 'vapor')
        self.assertEqual(raised.exception.code, 'SPECIES_NOT_VOLATILE')

    def test_the_liquid_anchor_is_refused_for_an_aqueous_solute(self):
        with self.assertRaises(ce.ChemicalEquilibriumError) as raised:
            ce.PackagePhase(self.system, 'liquido', anchor='liquid')
        self.assertEqual(raised.exception.code, 'AQUEOUS_ANCHOR_REQUIRED')

    def test_the_heat_of_fermentation_and_the_packages_declared_gap(self):
        """glucose(aq) -> 2 ethanol + 2 CO2, against the published -101.28 kJ/mol."""
        Hf = self.phase.Hf
        h_liquid = np.array([e.h_L(T0, P0) for e in self.system.esp])
        h_co2_gas = Hf[3] + self.system.esp[3].h_ig(T0)
        # (a) pure liquid ethanol and CO2 as a gas: the study's -78.8 kJ/mol from the raw tables
        pure = 2.0 * (Hf[0] + h_liquid[0]) + 2.0 * h_co2_gas - (Hf[2] + h_liquid[2])
        self.assertAlmostEqual(pure / 1e3, -79.5, delta=0.8)
        # (b) ethanol at infinite dilution in water: the partial molar enthalpy of the package
        n = np.array([1e-6, 1.0])
        step = 1e-10
        up, down = n.copy(), n.copy()
        up[0] += step
        down[0] -= step
        partial = ((self.system.fase('p', 'liquido', T0, P0, up, [0, 1]).h * up.sum()
                    - self.system.fase('p', 'liquido', T0, P0, down, [0, 1]).h * down.sum()) / (2.0 * step))
        excess = partial - h_liquid[0]
        self.assertAlmostEqual(excess, -3716.0, delta=60.0)         # UNIFAC Dortmund, about a third of -11.3 kJ
        dissolved = 2.0 * (Hf[0] + partial) + 2.0 * h_co2_gas - (Hf[2] + h_liquid[2])
        self.assertAlmostEqual(dissolved / 1e3, -86.9, delta=0.8)
        published = -101.28e3            # Gonzalez-Hernandez et al. 2024, anaerobic fermentation
        self.assertAlmostEqual(dissolved / published - 1.0, -0.142, delta=0.02)

    def test_the_standard_potential_is_the_anchored_package_potential(self):
        T, P = 305.0, 1e5
        mu_standard = self.phase.mu_standard(T, P)
        gL = np.array([e.g_L(T, P) for e in self.system.esp])
        for i in range(4):
            self.assertAlmostEqual(mu_standard[i], gL[i] + self.phase.Hf[i] - T * self.phase.S0[i], delta=1e-6)

    def test_the_reaction_conserves_the_elements(self):
        A, elements = ce.element_matrix(list(SPECIES))
        nu = np.array([2.0, 0.0, -1.0, 2.0])               # C6H12O6 -> 2 C2H5OH + 2 CO2
        self.assertEqual(list(np.abs(A @ nu)), [0.0] * len(elements))


if __name__ == '__main__':
    unittest.main(verbosity=2)
