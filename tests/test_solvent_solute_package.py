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

  2. The measured solubility of CO2 in ETHANOL-WATER SOLVENTS: I. Dalmolin, E. Skovroinski, A. Biasi,
     M.L. Corazza, C. Dariva and J.V. Oliveira, "Solubility of carbon dioxide in binary and ternary mixtures
     with ethanol and water", Fluid Phase Equilibria 245 (2006) 193-200, doi 10.1016/j.fluid.2006.04.017, as
     published in NIST ThermoML. The points used here are written out in DALMOLIN below with the solvent
     composition, the temperature, the total pressure and the measured x_CO2, exactly as tabulated. They are
     what MEASURES the package's declared assumption (repairs H1, M4 and L3 of the review of 31 December
     2026); no constant is fitted to them.

  2b. The recommended mole-fraction solubility of CO2 in PURE ETHANOL at a partial pressure of 101.3 kPa,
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

WHICH EXPECTED VALUES ARE THE PACKAGE'S OWN OUTPUT. Most assertions here compare the package with one of the
four references above or with an identity (a derivative, a homogeneity, an exact reduction), and those are the
tests that can fail for a reason. A few record a number this package itself produced, because nothing
independent exists to compare it with; each of those is marked `own output` on its own line, and a change in
it means the package changed, not that it is wrong. They are: the reduced mash compositions of
`FermenterFlash` beyond the independent flash's own residual, the liquid's h, s and v in
`test_the_whole_liquid_is_reconstructed_and_certified`, the partial excess enthalpy of ethanol
(-3716 J/mol, the number that explains the gap in the heat of fermentation), and the three data fingerprints
of `test_the_existing_packages_keep_their_fingerprints`, which are literal sha256 digests recorded on
31 December 2026 so that the test compares the code with that day and not with itself.

What this test does NOT certify: that the linear Henry law holds above the 466 kPa and x_CO2 = 2.8e-3 where
Dalmolin checks it, that the pure-water Henry constant is right for a solvent that holds ethanol (its error is
measured here and the liquid is refused above mole fraction 0.1 of non-aqueous solvent, not corrected), that
the ideal solute is right above the 1.54 mol/kg its record was measured over, or any kinetics (gap 4).

IGNORED AND NOT MEASURED: the effect of the DISSOLVED SUGAR on the solubility of CO2. A salting-out of CO2 by
glucose is a real effect and this package has none of it: the Henry constant depends on temperature alone, so
a 20 % w/w mash and pure water dissolve the same CO2 at the same partial pressure. Dalmolin's ternary system
is ethanol-water-CO2 with no sugar, so nothing here measures the size of that omission, and no test below
should be read as bounding it.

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


# Dalmolin et al. 2006 (reference 2): (x'_ethanol on the CO2-free solvent basis, T/K, total P/kPa, measured
# x_CO2). Transcribed from the NIST ThermoML record of the paper; the solvent's own bubble pressure is removed
# from the total pressure by this test before the Henry law is applied, so each row is a partial pressure.
DALMOLIN = (
    (0.00, 298.0, 100.920, 0.00059), (0.00, 298.0, 303.570, 0.00185), (0.00, 298.0, 465.994, 0.00284),
    (0.00, 308.0, 108.519, 0.00052), (0.00, 308.0, 473.390, 0.00226),
    (0.10, 298.0, 127.467, 0.00079), (0.10, 298.0, 217.038, 0.00134), (0.10, 298.0, 412.393, 0.00268),
    (0.10, 308.0, 123.819, 0.00064), (0.10, 308.0, 407.934, 0.00218),
    (0.25, 298.0, 121.894, 0.00110), (0.25, 298.0, 389.493, 0.00400),
    (0.50, 298.0, 110.039, 0.00228), (0.50, 298.0, 353.523, 0.00787),
    (0.75, 298.0, 96.157, 0.00301), (0.90, 298.0, 118.753, 0.00542), (1.00, 298.0, 93.118, 0.00575),
)


def dalmolin_ratio(row):
    """measured x_CO2 / the x_CO2 this package gives at the same partial pressure of CO2.

    The partial pressure is the measured total minus the solvent's own bubble pressure, which is computed from
    the package's activity coefficients of the ethanol-water pair and the Wagner form written out above: the
    pressure is a measured datum, the split between solvent vapour and CO2 is not."""
    x_ethanol, T, P_kPa, measured = row
    solvent = np.array([x_ethanol, 1.0 - x_ethanol])
    if x_ethanol in (0.0, 1.0):
        gamma = np.array([1.0, 1.0])
    else:
        gamma = np.exp(mz.Sistema(PACKAGE, [ETHANOL, WATER])._lngamma(T, solvent, [0, 1]))
    bubble = sum(solvent[k] * gamma[k] * wagner_psat(c, T) for k, c in enumerate((ETHANOL, WATER)))
    partial = P_kPa * 1e3 - bubble
    return measured / (partial / pg.dissolved_gas(CO2, WATER).henry_constant(T))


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

    def test_the_declared_ethanol_assumption_measured_against_dalmolin(self):
        """How wrong the pure-water constant is in an ethanol-water solvent, MEASURED, not estimated.

        Repair M4: the first version of this test declared the size of the assumption from two guesses, a
        logarithmic and a linear mixing of the two pure-solvent solubilities. Neither reproduces the measured
        value (at x' = 0.1 they predict 1.28 and 2.08 against a measured 1.04 to 1.17), so both are withdrawn
        and every number below is a ratio of Dalmolin's own data to this package."""
        by_solvent = {}
        for row in DALMOLIN:
            by_solvent.setdefault((row[0], row[1]), []).append(dalmolin_ratio(row))
        observed = {k: (min(v), max(v)) for k, v in by_solvent.items()}
        # pure water, the record itself: the linear law to 1-2 % at 298 K and to 6 % at 308 K (repair L3)
        self.assertAlmostEqual(observed[(0.00, 298.0)][0], 1.00, delta=0.02)
        self.assertAlmostEqual(observed[(0.00, 298.0)][1], 1.02, delta=0.02)
        self.assertLessEqual(observed[(0.00, 308.0)][1], 1.07)
        # mole fraction 0.1 of ethanol, the declared ceiling: 4 to 9 % low at 298 K, 15 to 17 % at 308 K
        self.assertAlmostEqual(observed[(0.10, 298.0)][0], 1.04, delta=0.02)
        self.assertAlmostEqual(observed[(0.10, 298.0)][1], 1.09, delta=0.02)
        self.assertAlmostEqual(observed[(0.10, 308.0)][0], 1.15, delta=0.03)
        self.assertAlmostEqual(observed[(0.10, 308.0)][1], 1.17, delta=0.03)
        # and how fast it grows above the ceiling, which is why the ceiling is there
        self.assertAlmostEqual(observed[(0.25, 298.0)][0], 1.57, delta=0.05)
        self.assertAlmostEqual(observed[(0.50, 298.0)][0], 3.66, delta=0.10)
        self.assertAlmostEqual(observed[(1.00, 298.0)][0], 11.12, delta=0.20)
        # two independent sources agree at the far end: Dalmolin's pure ethanol and SDS vol. 50's 11.85
        self.assertAlmostEqual(sds50_ethanol_solubility(T0), SDS50_TABLE1_298, delta=2e-5)
        self.assertLessEqual(SDS50_RANGE[0], T0)
        self.assertLessEqual(T0, SDS50_RANGE[1])
        ratio = sds50_ethanol_solubility(T0) / (ATM / self.record.henry_constant(T0))
        self.assertAlmostEqual(ratio, 11.85, delta=0.05)
        self.assertLess(abs(ratio / observed[(1.00, 298.0)][0] - 1.0), 0.08)
        # the package reports the pure-water value: the gap above is declared and bounded, not corrected
        system = mz.Sistema(PACKAGE, SPECIES)
        self.assertAlmostEqual(system.esp[3].henry_constant(T0), self.record.henry_constant(T0), places=12)
        # a finished mash at 10 % w/w ethanol sits well inside the ceiling
        x_ethanol = (10.0 / M[ETHANOL]) / (10.0 / M[ETHANOL] + 90.0 / M[WATER])
        self.assertAlmostEqual(x_ethanol, 0.041641, delta=1e-5)
        self.assertLess(x_ethanol, mz.LIMITE_SOLVENTE_NO_ACUOSO)

    def test_the_declared_limit_of_the_linear_law(self):
        self.assertEqual(pg.DILUTE_LIMITS[(CO2, WATER)], 2e-3)
        self.assertEqual(self.record.limite_dilucion, 2e-3)
        self.assertIsNone(pg.dissolved_gas(NITROGEN, WATER).dilute_limit)
        self.assertEqual(pg.dissolved_gas(NITROGEN, WATER).limite_dilucion, pg.DILUTE_LIMIT)
        # repair L3: the cap is inside measured territory. Dalmolin reaches x_CO2 = 2.84e-3 at 466 kPa and the
        # linear law is still within 2 % there, so 2e-3 is not an extrapolation at either end.
        highest = max(row[3] for row in DALMOLIN if row[0] == 0.0)
        self.assertGreater(highest, self.record.limite_dilucion)
        self.assertAlmostEqual(highest, 2.84e-3, delta=1e-5)

    def test_the_effect_of_the_sugar_on_the_gas_is_ignored_and_unmeasured(self):
        """Declared omission: the Henry constant does not see the dissolved sugar at all.

        A salting-out of CO2 by glucose is real and this package has none of it. Nothing here measures the
        size of that omission: Dalmolin's system carries no sugar, and no other source in this test does."""
        system = mz.Sistema(PACKAGE, SPECIES)
        record = system.esp[3]
        self.assertEqual(record.henry_constant(305.0), pg.dissolved_gas(CO2, WATER).henry_constant(305.0))
        # the same partial pressure over a 20 % w/w mash and over pure water gives the same dissolved amount
        mash = system.equilibrio_TP(305.0, 1e5, amounts(5.0, 20.0, 2e-3))
        liquid = next(f for f in mash.fases if f.tipo == 'liquido')
        vapour = next(f for f in mash.fases if f.tipo == 'vapor')
        partial = mash.P * vapour.x[3]
        self.assertAlmostEqual(liquid.x[3] * record.henry_constant(mash.T) / partial, 1.0, delta=3e-3)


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
        """Nothing in the published packages moved: these digests are LITERAL, recorded 31 December 2026.

        Repair: the first version computed every fingerprint from the code and then compared the code with
        itself, which cannot fail. The four digests below were taken from the working tree of 31 December 2026
        and are written out here, so the test compares the code with that day. They are `own output` in the
        sense of the module docstring: a change means a package's DATA changed, which for the three published
        ones is a regression and for the fourth is a new version of this package."""
        recorded = {
            ('unifac-dortmund-public', (ETHANOL, WATER)):
                'sha256:586bd55cc460051db53494c297bbbdfcee660e4998bec025167e890e7cc3c02d',
            ('ideal-gas-henry', (WATER, NITROGEN)):
                'sha256:c4eafcee9b3ea61ba7f06701eb995578da69d9eb43c62dadd08b5cd560e44f45',
            ('mezcla-ideal', (ETHANOL, WATER)):
                'sha256:5ab6eca704bb40f3c9f8103b815ffdf60ea2435f1c40047f3f9674dda5123e16',
            (PACKAGE, (ETHANOL, WATER)):
                'sha256:795e7ad0db7c23e6b4586e26c69c0b7008d15a435217a44243af91774931a201',
        }
        for (package, species), digest in recorded.items():
            self.assertEqual(mz.Sistema(package, list(species)).huella(), digest, package)
        self.assertEqual(len(set(recorded.values())), len(recorded))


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


class RepairsOfTheIndependentReview(unittest.TestCase):
    """The findings of the review of 31 December 2026, each with the behaviour that replaced it.

    Every test here states what the package DID before the repair, so that the test is a record of the defect
    and not only of the fix. The findings are H1 (the pure-water constant at any ethanol content), M1 (the
    aqueous anchor in a package that is not ideal for the solute), M2 (the UV, seeded PH and TV routes with a
    non-volatile species), M3 (limits checked only in the flash) and L2 (no limit on the sugar)."""

    def setUp(self):
        self.system = mz.Sistema(PACKAGE, SPECIES)
        self.mash = amounts(5.0, 20.0, 2e-3)

    # --- H1 ----------------------------------------------------------------------------------------------
    def test_h1_a_liquid_with_no_water_at_all_is_refused(self):
        """Before: a flash of ethanol and CO2 alone certified, with water's Henry constant and no water."""
        with self.assertRaises(mz.FueraDeAlcance) as raised:
            self.system.equilibrio_TP(305.0, 1e5, np.array([1.0, 0.0, 0.0, 0.05]))
        self.assertTrue(raised.exception.datos.get('sin_agua') or
                        raised.exception.datos.get('limite_dilucion'))
        with self.assertRaises(mz.FueraDeAlcance) as raised:
            self.system.mu('liquido', 305.0, 1e5, np.array([0.9995, 0.0, 0.0, 5e-4]), [0, 1, 2, 3])
        self.assertTrue(raised.exception.datos['sin_agua'])

    def test_h1_the_solvent_ceiling_is_located_and_carries_its_source(self):
        """Before: a solvent of 80 % ethanol was computed with the pure-water constant, silently."""
        self.assertEqual(mz.LIMITE_SOLVENTE_NO_ACUOSO, 0.1)
        self.assertIn('Dalmolin', mz.FUENTE_LIMITE_SOLVENTE)
        with self.assertRaises(mz.FueraDeAlcance) as raised:
            self.system.equilibrio_TP(305.0, 1e5, np.array([0.8, 0.2, 0.0, 1e-4]))
        self.assertTrue(raised.exception.datos['solvente_no_acuoso'])
        self.assertIn('Dalmolin', raised.exception.mensaje)

    def test_h1_the_ceiling_is_on_the_solute_free_basis_and_admits_a_finished_mash(self):
        """A 10 % w/w mash is x' = 0.0416 of ethanol: inside. A 25 mol % solvent is outside."""
        inside = self.system.equilibrio_TP(305.0, 1e5, amounts(10.0, 18.0, 1e-4))
        liquid = next(f for f in inside.fases if f.tipo == 'liquido')
        solvent = liquid.x[0] + liquid.x[1]
        self.assertLess(liquid.x[0] / solvent, mz.LIMITE_SOLVENTE_NO_ACUOSO)
        with self.assertRaises(mz.FueraDeAlcance):
            self.system.fase('l', 'liquido', 305.0, 1e5, np.array([0.25, 0.745, 0.004, 0.001]), [0, 1, 2, 3])

    # --- M1 ----------------------------------------------------------------------------------------------
    def test_m1_the_aqueous_anchor_is_refused_where_the_solute_is_not_ideal(self):
        """Before: `unifac-dortmund-public` took the aqueous record of the sugar and gave a potential
        9.5 kJ/mol away from this package's, with no flag. Its ln gamma at infinite dilution is 5.47."""
        unifac_system = mz.Sistema('unifac-dortmund-public', [ETHANOL, WATER, GLUCOSE])
        lngamma = unifac_system._lngamma(T0, np.array([1e-9, 1.0 - 1e-9, 1e-12]), [0, 1, 2])
        self.assertGreater(lngamma[2], 1.0)
        with self.assertRaises(ce.ChemicalEquilibriumError) as raised:
            ce.PackagePhase(unifac_system, 'liquido')
        self.assertEqual(raised.exception.code, 'AQUEOUS_SOLUTE_NOT_IDEAL')
        self.assertIn(GLUCOSE, raised.exception.detail['cas'])

    def test_m1_every_package_that_is_ideal_for_the_solute_keeps_the_record(self):
        """And they all give the SAME anchored potential, because the record is their standard state."""
        n = np.array([2.0, 50.0, 1.25])
        potentials = []
        for package in (PACKAGE, 'mezcla-ideal'):
            system = mz.Sistema(package, [ETHANOL, WATER, GLUCOSE])
            self.assertTrue(system.soluto_ideal(2))
            potentials.append(ce.PackagePhase(system, 'liquido').mu(305.0, 1e5, n)[2])
        self.assertAlmostEqual(potentials[0] / potentials[1] - 1.0, 0.0, places=12)
        self.assertFalse(mz.Sistema('unifac-dortmund-public', [ETHANOL, WATER]).soluto_ideal(0))
        self.assertTrue(self.system.soluto_ideal(3))             # the dissolved gas is a solute too
        self.assertFalse(self.system.soluto_ideal(0))            # ethanol is a solvent

    def test_m1_unifac_does_assign_the_groups_of_the_sugar(self):
        """The docstring of `catalogo.faltantes` said UNIFAC refused it for want of groups. It does not."""
        self.assertEqual(catalogo.faltantes('unifac_dortmund', GLUCOSE), [])
        self.assertEqual(catalogo.faltantes('unifac_original', GLUCOSE), [])
        self.assertNotIn('refused by UNIFAC for want of groups', catalogo.faltantes.__doc__)

    # --- M2 ----------------------------------------------------------------------------------------------
    def test_m2_the_energy_and_volume_routes_answer_with_the_sugar_in_the_liquid(self):
        """Before: UV raised a raw SinFaseVapor from its bracket, the seeded PH and UV raised
        FaltaParametro instead of taking the certified route, and TV failed on the mash at 1 bar because its
        search insisted on evaluating the state at 100 Pa."""
        n = amounts(5.0, 18.0, 2e-3)
        state = self.system.equilibrio_TP(305.0, 1e5, n)
        self.assertEqual(len(state.fases), 2)
        for closure, args in (('PH', (1e5, state.H)), ('UP', (1e5, state.U)),
                              ('TV', (305.0, state.V)), ('UV', (state.U, state.V))):
            got = getattr(self.system, 'equilibrio_' + closure)(*args, n)
            self.assertAlmostEqual(got.T, 305.0, delta=1e-6, msg=closure)
            self.assertAlmostEqual(got.P / 1e5, 1.0, delta=1e-6, msg=closure)
            seeded = self.system.flash_rapido(closure if closure != 'TV' else 'TP',
                                              *(args if closure != 'TV' else (305.0, 1e5)), n, state)
            self.assertAlmostEqual(seeded.T, 305.0, delta=1e-6, msg='seeded ' + closure)

    def test_m2_the_hot_bracket_of_uv_keeps_the_non_volatile_species_in_its_liquid(self):
        """There is no all-vapour state, so the bound is the volatile part as a gas and the rest as liquid.
        The same repair answers UV for `mezcla-ideal` with the sugar, which failed the same way."""
        ideal = mz.Sistema('mezcla-ideal', [ETHANOL, WATER, GLUCOSE])
        n = np.array([2.0, 50.0, 1.5])
        state = ideal.equilibrio_TP(305.0, 4e3, n)
        self.assertAlmostEqual(ideal.equilibrio_UV(state.U, state.V, n).T, 305.0, delta=1e-5)

    def test_m2_a_single_liquid_still_has_no_determined_pressure(self):
        """Not a repair: with one liquid phase, V is the liquid's own volume and an incompressible model
        does not determine P. The refusal is located and was already declared."""
        n = amounts(5.0, 18.0, 1e-5)
        state = self.system.equilibrio_TP(305.0, 1e5, n)
        self.assertEqual(len(state.fases), 1)
        with self.assertRaises(mz.FueraDeAlcance) as raised:
            self.system.equilibrio_TV(305.0, state.V, n)
        self.assertEqual(raised.exception.motivo, 'no_soportado')

    # --- M3 ----------------------------------------------------------------------------------------------
    def test_m3_the_limits_hold_outside_the_flash_as_well(self):
        """Before: `mu`, `fase`, `PackagePhase` and `solve_extents` answered far outside every declared band,
        because the only check lived in `_empaquetar`. The review measured x_CO2 = 0.04 certified."""
        far = np.array([1.0, 5.0, 1.0, 3.0])                       # x_CO2 = 0.3, 150 times the cap
        x = far / far.sum()
        with self.assertRaises(mz.FueraDeAlcance) as raised:
            self.system.mu('liquido', 305.0, 1e5, x, [0, 1, 2, 3])
        self.assertTrue(raised.exception.datos['limite_dilucion'])
        with self.assertRaises(mz.FueraDeAlcance):
            self.system.fase('l', 'liquido', 305.0, 1e5, far, [0, 1, 2, 3])
        with self.assertRaises(mz.FueraDeAlcance):
            ce.PackagePhase(self.system, 'liquido').mu(305.0, 1e5, far)
        with self.assertRaises(mz.FueraDeAlcance):
            ce.solve_extents(ce.PackagePhase(self.system, 'liquido'), [[2, 0, -1, 2]], far, 305.0, 1e5)

    def test_m3_the_temperature_domain_holds_outside_the_flash_as_well(self):
        """Before: `mu` and `fase` answered at 320 K with the system's domain ending at 313.15 K."""
        x = self.mash / self.mash.sum()
        for call in (lambda: self.system.mu('liquido', 320.0, 1e5, x, [0, 1, 2, 3]),
                     lambda: self.system.fase('l', 'liquido', 320.0, 1e5, self.mash, [0, 1, 2, 3])):
            with self.assertRaises(mz.FueraDeAlcance) as raised:
                call()
            self.assertTrue(raised.exception.datos['T_fuera'])
        self.system.mu('liquido', 313.0, 1e5, x, [0, 1, 2, 3])     # inside: answered

    def test_m3_the_flash_still_searches_freely_and_its_answer_is_checked(self):
        """The guard is held during the iteration and cleared for the result, so a tangent-plane search may
        visit a composition the package would refuse while the state it returns may not be one."""
        state = self.system.equilibrio_TP(305.0, 1e5, self.mash)
        liquid = next(f for f in state.fases if f.tipo == 'liquido')
        self.assertLessEqual(liquid.x[3], pg.DILUTE_LIMITS[(CO2, WATER)])
        self.assertFalse(self.system.__dict__.get('_omitir_limites', False))
        with self.system._sin_limites():
            self.system.mu('liquido', 320.0, 1e5, np.array([0.5, 0.2, 0.2, 0.1]), [0, 1, 2, 3])
        self.assertFalse(self.system.__dict__.get('_omitir_limites', False))

    def test_m3_the_published_dissolved_gas_package_is_left_exactly_as_it_was(self):
        """Nitrogen and oxygen have the same hole. Closing it would change what `ideal-gas-henry` answers for
        compositions it answers today, and nine published units rest on it, so it is reported, not repaired."""
        henry = mz.Sistema('ideal-gas-henry', [WATER, NITROGEN])
        outside = np.array([0.9, 0.1])                             # 50 times the module's dilute limit
        self.assertGreater(outside[1], pg.DILUTE_LIMIT)
        self.assertTrue(np.all(np.isfinite(henry.mu('liquido', 330.0, 1e5, outside, [0, 1]))))
        self.assertTrue(math.isfinite(henry.fase('l', 'liquido', 330.0, 1e5, outside, [0, 1]).g))

    # --- L2 ----------------------------------------------------------------------------------------------
    def test_l2_the_sugar_has_a_limit_its_own_source_supports(self):
        """Before: a liquid of 95 mol % sugar was computed from a record measured at infinite dilution.

        The only concentration range in the record is the independent check of its heat capacity, 0.20 to
        1.54 mol/kg (Tewari, Goldberg and Kishore 1993), so 1.54 mol/kg of solvent water is the limit."""
        limit, source = catalogo.limite_molal(GLUCOSE)
        self.assertEqual(limit, 1.54)
        self.assertIn('Tewari', source)
        self.assertIsNone(catalogo.limite_molal(ETHANOL))
        with self.assertRaises(mz.FueraDeAlcance) as raised:
            self.system.equilibrio_TP(305.0, 1e5, np.array([0.0, 0.05, 0.95, 0.0]))
        self.assertTrue(raised.exception.datos['limite_molal'])
        self.assertIn('1.54 mol/kg', raised.exception.mensaje)

    def test_l2_where_the_limit_falls_on_the_declared_band_of_a_mash(self):
        """1.54 mol/kg of WATER is 21.7 % w/w in a sugar-and-water solution and 20.6 % w/w beside 5 % w/w of
        ethanol, so the roadmap's declared 15-25 % w/w band narrows to 15-20.6 % at that ethanol content."""
        limit = catalogo.limite_molal(GLUCOSE)[0]
        for percent, molality, inside in ((15.0, 1.041, True), (20.0, 1.480, True), (25.0, 1.982, False)):
            n = amounts(5.0, percent, 1e-5)
            got = n[2] / (n[1] * catalogo.M_AGUA_REFERENCIA)
            self.assertAlmostEqual(got, molality, delta=2e-3, msg=str(percent))
            self.assertEqual(got <= limit, inside, msg=str(percent))
        mass = limit * M[GLUCOSE] * 1e3                            # grams of sugar per kg of water
        self.assertAlmostEqual(mass / (1e3 + mass), 0.217, delta=0.001)
        ceiling = 1e3 * limit * M[GLUCOSE] * 95.0 / (1e3 + limit * M[GLUCOSE] * 1e3)
        self.assertAlmostEqual(ceiling, 20.63, delta=0.02)
        inside_state = self.system.equilibrio_TP(305.0, 1e5, amounts(5.0, 20.0, 1e-5))
        self.assertEqual(len(inside_state.fases), 1)
        with self.assertRaises(mz.FueraDeAlcance):
            self.system.equilibrio_TP(305.0, 1e5, amounts(5.0, 25.0, 1e-5))

    def test_l1_the_molar_mass_ratio_of_the_solvent_is_computed_not_guessed(self):
        """Before: the provenance said 1.15 and 0.35 kJ/mol. Neither follows from the two molar masses."""
        mean = 1.0 / (0.10 / M[ETHANOL] + 0.90 / M[WATER])
        self.assertAlmostEqual(mean, 19.183e-3, delta=1e-6)
        ratio = mean / M[WATER]
        self.assertAlmostEqual(ratio, 1.0648, delta=1e-4)
        self.assertAlmostEqual(md.R * 305.0 * math.log(ratio), 159.2, delta=1.0)
        self.assertIn('1.0648', catalogo.ESTADO_REFERENCIA_ACUOSO)
        self.assertNotIn('1.15 times', catalogo.ESTADO_REFERENCIA_ACUOSO)


class TheSeededNewtonWithANonVolatileSpecies(unittest.TestCase):
    """F8d: each phase carries its own index, so the seeded path solves what the publication path solves.

    The defect the fermenter session found: `Sistema.fase` asks `mu('vapor', ..., idx)` and `_exigir_volatil`
    refuses a vapour evaluated over an index that holds D-glucose, whatever the amount. The publication path
    already reduced the vapour (`_empaquetar`, `_residuo_mu`, `_lv_no_volatil`); the solving path did not, so
    `_semilla_de`, the residual of `_newton` and the by-phase-amounts fallback all refused. That is why the
    fermenter unit could not be published. Every test here drives the SEEDED path and compares it with the
    unseeded route, which was never in doubt."""

    def setUp(self):
        self.system = mz.Sistema(PACKAGE, SPECIES)
        self.n = amounts(5.0, 18.0, 2e-3)
        self.state = self.system.equilibrio_TP(305.0, 1e5, self.n)
        self.assertEqual(len(self.state.fases), 2)          # the defect needs a vapour to be there at all

    def test_the_seed_is_built_with_the_vapour_over_the_volatile_species(self):
        """`_semilla_de` used to ask for the vapour potential of a species that has none."""
        idx = [i for i, v in enumerate(self.n) if v > 0]
        phases = [(f.tipo, f.n * f.x[idx]) for f in self.state.fases]
        seed = self.system._semilla_de(305.0, 1e5, self.n, idx, phases)
        vapour = next(f for f in seed.fases if f.tipo == 'vapor')
        self.assertEqual(vapour.x[2], 0.0)
        self.assertTrue(math.isfinite(vapour.h) and math.isfinite(vapour.g))
        self.assertTrue(math.isnan(vapour.mu[2]))           # no potential is invented for it

    def test_the_newton_itself_converges_from_a_perturbed_seed(self):
        """Not the fallback to the certified route: the Newton, with the equal-potential residual on the
        common support and the sugar's vapour amount an exact zero."""
        away = self.system.equilibrio_TP(306.0, 1.1e5, self.n)
        for spec, args in (('TP', (305.0, 1e5)), ('PH', (1e5, self.state.H)),
                           ('UP', (1e5, self.state.U)), ('UV', (self.state.U, self.state.V))):
            got = self.system._newton(spec, *args, self.n, away)
            self.assertAlmostEqual(got.T, 305.0, delta=1e-7, msg=spec)
            self.assertAlmostEqual(got.P / 1e5, 1.0, delta=1e-7, msg=spec)
            self.assertLess(got.verificaciones['equilibrio'][0], 1e-12, msg=spec)
            vapour = next(f for f in got.fases if f.tipo == 'vapor')
            self.assertEqual(vapour.x[2], 0.0, msg=spec)
            self.assertEqual(float(got.n[2] * got.fases[0].x[2] * 0.0), 0.0)

    def test_every_seeded_closure_agrees_with_the_unseeded_route(self):
        for spec, args, reference in (
                ('TP', (305.0, 1e5), lambda: self.system.equilibrio_TP(305.0, 1e5, self.n)),
                ('PH', (1e5, self.state.H), lambda: self.system.equilibrio_PH(1e5, self.state.H, self.n)),
                ('UP', (1e5, self.state.U), lambda: self.system.equilibrio_UP(1e5, self.state.U, self.n)),
                ('UV', (self.state.U, self.state.V),
                 lambda: self.system.equilibrio_UV(self.state.U, self.state.V, self.n))):
            seeded = self.system.flash_rapido(spec, *args, self.n, self.state)
            unseeded = reference()
            self.assertAlmostEqual(seeded.T, unseeded.T, delta=1e-6, msg=spec)
            self.assertAlmostEqual(seeded.P / unseeded.P, 1.0, delta=1e-9, msg=spec)
            self.assertEqual([f.tipo for f in seeded.fases], [f.tipo for f in unseeded.fases], spec)
            for a, b in zip(seeded.fases, unseeded.fases):
                self.assertAlmostEqual(a.n / b.n, 1.0, delta=1e-6, msg=spec)
                for k in range(len(SPECIES)):
                    self.assertAlmostEqual(a.x[k], b.x[k], delta=1e-8, msg=f'{spec} x{k}')

    def test_the_by_phase_amounts_fallback_solves_instead_of_refusing(self):
        """Its fallback seed was built eagerly, so its refusal escaped even with a usable seed at hand."""
        low = self.system.equilibrio_TP(305.0, 1e5, self.n)
        high = self.system.equilibrio_TP(305.0005, 1e5, self.n)
        target = 0.5 * (low.H + high.H)
        got = self.system._isobaric_by_phase_amounts(1e5, self.n, 'h', target, 'PH',
                                                     {305.0: low, 305.0005: high})
        self.assertIsNotNone(got)
        reference = self.system.equilibrio_PH(1e5, target, self.n)
        self.assertAlmostEqual(got.T, reference.T, delta=1e-7)
        self.assertEqual(next(f for f in got.fases if f.tipo == 'vapor').x[2], 0.0)
        self.assertLess(got.verificaciones['equilibrio'][0], 1e-12)

    def test_the_seeded_path_keeps_the_declared_three_phase_limit(self):
        """`_minimizar_G` refuses more than one liquid beside a vapour and a non-volatile species. The Newton
        now refuses the same set with _Completo, so the seeded path cannot publish what the other refuses."""
        idx = [i for i, v in enumerate(self.n) if v > 0]
        liquid = next(f for f in self.state.fases if f.tipo == 'liquido')
        vapour = next(f for f in self.state.fases if f.tipo == 'vapor')
        three = [('vapor', vapour.n * vapour.x[idx]),
                 ('liquido', 0.5 * liquid.n * liquid.x[idx]),
                 ('liquido', 0.5 * liquid.n * liquid.x[idx])]
        seed = self.system._semilla_de(305.0, 1e5, self.n, idx, three)
        with self.assertRaises(mz._Completo):
            self.system._newton('TP', 305.0, 1e5, self.n, seed)

    def test_a_partial_trial_reduces_to_the_whole_one_when_no_index_is_reduced(self):
        """The new decoder is only used where a phase holds fewer species; over full columns it agrees with
        the decoder every other package uses, amount for amount."""
        totals = np.array([2.0, 50.0, 1.25, 0.1])
        logs = np.log(np.array([0.5, 10.0, 0.25, 0.02]))
        whole = mz._trial_phase_amounts(logs, totals)
        partial = mz._trial_phase_amounts_parciales(logs, totals, [list(range(4))])
        self.assertEqual(len(whole), len(partial))
        for a, b in zip(whole, partial):
            self.assertTrue(np.array_equal(a, b))
        # and a reduced column leaves an exact zero that the remainder carries in full
        reduced = mz._trial_phase_amounts_parciales(np.log(np.array([0.5, 10.0, 0.02])), totals,
                                                    [[0, 1, 3]])
        self.assertEqual(reduced[0][2], 0.0)
        self.assertEqual(reduced[1][2], totals[2])
        self.assertIsNone(mz._trial_phase_amounts_parciales(np.log(np.array([3.0])), totals, [[0]]))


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
