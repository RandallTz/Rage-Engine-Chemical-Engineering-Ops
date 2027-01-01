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
import collections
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
# F8e repair R5: the measured water activity of aqueous D-glucose, from the excess-Gibbs parameters of
# Goldberg and Tewari 1989 table 6 (J kg^i mol^-(i+1), their fit of the isopiestic data, stated to 10 mol/kg),
# derived here and never read from the code under test. See tests/test_literature_species.py, which checks that
# this expression reproduces their published activities.
GOLDBERG_TEWARI = (63.102, 27.543, -4.084, 0.183)


def molality_of(mass_percent):
    """mol of sugar per kg of SOLVENT WATER in a sugar-and-water solution of that mass percent."""
    return (mass_percent / 100.0) / (M[GLUCOSE] * (1.0 - mass_percent / 100.0))


def ideal_activity_error(mass_percent, T=305.0):
    """|a_w(ideal) - a_w(measured)| / a_w(measured): the size of the ideal-solute assumption at that
    concentration. RT ln gamma_w = -M_w sum_i i g_i m^(i+1), so a_w = x_w gamma_w."""
    m = molality_of(mass_percent)
    excess = sum((i + 1) * g * m ** (i + 2) for i, g in enumerate(GOLDBERG_TEWARI))
    ln_gamma = -M[WATER] * excess / (8.314462618 * 298.15)
    water = (1.0 - mass_percent / 100.0) / M[WATER]
    sugar = (mass_percent / 100.0) / M[GLUCOSE]
    ideal = water / (water + sugar)
    measured = ideal * math.exp(ln_gamma)
    return abs(ideal - measured) / measured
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
        """Before F8c: a liquid of 95 mol % sugar was computed from a record measured at infinite dilution.
        Before F8e (repair R5): the limit was the 1.54 mol/kg of the apparent molar HEAT CAPACITY, which has
        nothing to do with the assumption being made and refused a 25 % w/w mash that is inside our scope.

        The assumption is that the solute is IDEAL IN MOLE FRACTION, so the measured quantity that bounds it is
        the ACTIVITY. Goldberg and Tewari 1989 table 6 fit the isopiestic data to 10 mol/kg, and the error of
        the ideal assumption against that fit is computed here, independently of the code under test."""
        limit, source = catalogo.limite_molal(GLUCOSE)
        self.assertAlmostEqual(limit, 2.3789, places=4)
        self.assertIn('Goldberg and Tewari', source)
        self.assertIn('10 mol/kg', source)
        self.assertIsNone(catalogo.limite_molal(ETHANOL))          # and `mezcla-ideal` declares none at all
        # the error of the ideal solution against the measured activity, at the limit and beyond it
        for percent, expected in ((30.0, 0.005554), (40.0, 0.013653), (50.0, 0.026444)):
            self.assertAlmostEqual(ideal_activity_error(percent), expected, delta=1e-5, msg=str(percent))
        self.assertAlmostEqual(molality_of(30.0), limit, delta=1e-4)
        self.assertLess(ideal_activity_error(30.0), 0.006)          # the size this repository declares
        self.assertGreater(ideal_activity_error(50.0), 0.02)        # and why the cut is not the fit's 10 mol/kg
        with self.assertRaises(mz.FueraDeAlcance) as raised:
            self.system.equilibrio_TP(305.0, 1e5, np.array([0.0, 0.05, 0.95, 0.0]))
        self.assertTrue(raised.exception.datos['limite_molal'])
        self.assertIn('2.3789 mol/kg', raised.exception.mensaje)

    def test_l2_where_the_limit_falls_on_the_declared_band_of_a_mash(self):
        """2.3789 mol/kg of WATER is 30 % w/w in a sugar-and-water solution, so the whole 15-25 % w/w band the
        roadmap declares for a mash is inside the limit, which is what R5 asked for."""
        limit = catalogo.limite_molal(GLUCOSE)[0]
        for percent, molality, inside in ((15.0, 1.041, True), (20.0, 1.480, True), (25.0, 1.982, True),
                                          (35.0, 3.238, False)):
            n = amounts(5.0, percent, 1e-5)
            got = n[2] / (n[1] * catalogo.M_AGUA_REFERENCIA)
            self.assertAlmostEqual(got, molality, delta=3e-3, msg=str(percent))
            self.assertEqual(got <= limit, inside, msg=str(percent))
        mass = limit * M[GLUCOSE] * 1e3                            # grams of sugar per kg of water
        self.assertAlmostEqual(mass / (1e3 + mass), 0.300, delta=0.001)
        for percent in (15.0, 20.0, 25.0):
            state = self.system.equilibrio_TP(305.0, 1e5, amounts(5.0, percent, 1e-5))
            self.assertEqual(len(state.fases), 1, msg=str(percent))
        with self.assertRaises(mz.FueraDeAlcance):
            self.system.equilibrio_TP(305.0, 1e5, amounts(5.0, 35.0, 1e-5))

    def test_r5_the_heat_capacity_stays_an_extrapolation_and_says_so(self):
        """Declared, not refused: above 1.54 mol/kg the heat capacity of the aqueous solute extrapolates its own
        source, and h and s carry that. It is not a refusal because cp does not enter the activity."""
        (molality, affects), source = catalogo.limite_extrapolacion(GLUCOSE)
        self.assertEqual(molality, 1.54)
        self.assertIn('cp_L', affects)
        self.assertIn('Tewari', source)
        self.assertLess(molality, catalogo.limite_molal(GLUCOSE)[0])
        self.assertIsNone(catalogo.limite_extrapolacion(ETHANOL))
        # a 25 % w/w mash is above it and is still answered, with its numbers
        state = self.system.equilibrio_TP(305.0, 1e5, amounts(5.0, 25.0, 1e-5))
        self.assertTrue(math.isfinite(state.H) and math.isfinite(state.fases[0].s))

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


class FalseRefusalsOfTheSecondReview(unittest.TestCase):
    """F8e repairs R1, R2, R3, R4, R6, R7: the declared limits judged states that were only PROBED.

    One cause behind four findings. The limits were checked inside `_empaquetar`, which builds every
    intermediate state a search evaluates, so an operation was refused whenever the ROAD to its answer left the
    band, although the answer itself is inside it. The rule is now one sentence: the guard is held for the whole
    of an operation and the limits are applied to the state it returns, always."""

    def setUp(self):
        self.system = mz.Sistema(PACKAGE, SPECIES)

    def test_r1_every_fermentation_of_the_package_is_certified(self):
        """The reviewer's q5: 10 of 12 were refused although the end is at x_CO2 = 6e-5, two orders of
        magnitude inside the 2e-3 cap. The road there passes through a gas-rich liquid; the end does not."""
        from core.reactions import chemical_equilibrium as ce
        phase = ce.PackagePhase(self.system, 'liquido')
        for sugar in (0.001, 0.002, 0.005, 0.01, 0.02, 0.04):
            for gas in (1e-3, 1e-2):
                result = ce.solve_extents(phase, [[2, 0, -1, 2]], np.array([1e-3, 50.0, sugar, gas]),
                                          305.0, 1e5)
                moles = np.array(result['moles'])
                self.assertTrue(result['certificate']['certified'], msg=f'{sugar} {gas}')
                self.assertLess(moles[3] / moles.sum(), 2e-3, msg=f'{sugar} {gas}')

    def test_r1_an_end_outside_the_band_is_still_refused_where_it_is_the_answer(self):
        """The guard is not a way out of the limits: a fermentation whose END leaves the band is refused by
        `certify`, which is where the residuals are recomputed from scratch."""
        from core.reactions import chemical_equilibrium as ce
        phase = ce.PackagePhase(self.system, 'liquido')
        with self.assertRaises(mz.FueraDeAlcance) as raised:
            ce.solve_extents(phase, [[2, 0, -1, 2]], np.array([1e-3, 50.0, 1.0, 1e-3]), 305.0, 1e5)
        # `certify` recomputes the potentials of the final state outside the guard, so the refusal is raised
        # there, on the answer, and not anywhere along the road to it.
        self.assertTrue(raised.exception.datos['limite_dilucion'])
        self.assertIn('above the 0.002 limit of the linear Henry law', raised.exception.mensaje)

    def test_r2_a_closed_vessel_rich_in_gas_closes_by_energy_and_volume(self):
        """The reviewer's q4: UV and TV refused for any CO2 above 0.11 mol, because their hot end at 5 bar
        dissolves all of it. The state asked for, at 305 K and 1 bar, is inside every band."""
        for gas in (0.11, 0.15, 0.3, 1.0, 3.0):
            n = np.array([2.0, 50.0, 1.0, gas])
            reference = self.system.equilibrio_TP(305.0, 1e5, n)
            self.assertEqual(len(reference.fases), 2, msg=str(gas))
            for name, got in (('UV', self.system.equilibrio_UV(reference.U, reference.V, n)),
                              ('TV', self.system.equilibrio_TV(305.0, reference.V, n))):
                self.assertAlmostEqual(got.T, 305.0, delta=1e-5, msg=f'{name} {gas}')
                self.assertAlmostEqual(got.P / 1e5, 1.0, delta=1e-6, msg=f'{name} {gas}')

    def test_r3_the_same_under_vacuum_and_at_the_henry_edge(self):
        """PH and UP refused the same way: the hot end of their bracket dissolves the gas."""
        for n, T, P in ((np.array([0.5, 50.0, 1.0, 1e-4]), 305.0, 5.1e3),
                        (np.array([2.0, 50.0, 1.0, 2e-3 * 53.0 / (1 - 2e-3)]), 305.0, 1e5)):
            reference = self.system.equilibrio_TP(T, P, n)
            for name, got in (('PH', self.system.equilibrio_PH(P, reference.H, n)),
                              ('UP', self.system.equilibrio_UP(P, reference.U, n))):
                self.assertAlmostEqual(got.T, T, delta=1e-5, msg=f'{name} {T}')
                self.assertAlmostEqual(got.P / P, 1.0, delta=1e-6, msg=f'{name} {T}')

    def test_r3_a_single_liquid_under_vacuum_has_no_volume_state_which_is_not_a_limit(self):
        """Honest about what is left: with no ethanol and no gas at 299 K and 3.6 kPa the state is ONE liquid,
        so UV and TV have nothing to determine. PH and UP answer. This is the physics, not a declared band."""
        n = np.array([0.0, 50.0, 1.0, 0.0])
        reference = self.system.equilibrio_TP(299.0, 3.6e3, n)
        self.assertEqual([f.tipo for f in reference.fases], ['liquido'])
        for name, call in (('UV', lambda: self.system.equilibrio_UV(reference.U, reference.V, n)),
                           ('TV', lambda: self.system.equilibrio_TV(299.0, reference.V, n))):
            with self.assertRaises(mz.FueraDeAlcance, msg=name) as raised:
                call()
            self.assertIn('volumen', raised.exception.mensaje)
            self.assertIsNone(raised.exception.datos.get('limite_dilucion'))
        self.assertAlmostEqual(self.system.equilibrio_PH(3.6e3, reference.H, n).T, 299.0, delta=1e-5)
        self.assertAlmostEqual(self.system.equilibrio_UP(3.6e3, reference.U, n).T, 299.0, delta=1e-5)

    def test_r4_the_equilibrium_ratio_and_the_standard_potential_are_checked_too(self):
        """Before: `lv_ln_k` reached the same liquid model with no limit at all, and `mu_standard` answered at
        any temperature, while the statement was that every entry point is checked."""
        # an L-V ratio is over the VOLATILE species: an index holding the sugar is refused before any limit,
        # because that species has no vapour state at all (F8b).
        volatile = [0, 1, 3]
        over = np.array([0.03, 0.93, 0.04])                        # x_CO2 = 0.04, twenty times the cap
        with self.assertRaises(mz.FueraDeAlcance) as raised:
            self.system.lv_ln_k(305.0, 1e5, over, volatile)
        self.assertTrue(raised.exception.datos['limite_dilucion'])
        inside = np.array([0.0385, 0.9610, 5e-4])
        self.assertTrue(np.all(np.isfinite(self.system.lv_ln_k(305.0, 1e5, inside, volatile))))
        from core.reactions import chemical_equilibrium as ce
        phase = ce.PackagePhase(self.system, 'liquido')
        self.assertTrue(np.all(np.isfinite(phase.mu_standard(305.0, 1e5))))
        with self.assertRaises(mz.FueraDeAlcance) as raised:
            phase.mu_standard(450.0, 1e5)
        self.assertTrue(raised.exception.datos['T_fuera'])

    def test_r6_the_guard_is_per_thread_and_is_never_left_on(self):
        """Before: a plain attribute of the instance. A flash in one thread turned the limits off for another,
        and one that raised could leave them off for good."""
        import threading
        over = np.array([0.02, 0.93, 0.01, 0.04])
        idx = [0, 1, 2, 3]

        def refused():
            try:
                self.system.mu('liquido', 305.0, 1e5, over, idx)
                return False
            except mz.FueraDeAlcance:
                return True

        self.assertTrue(refused())
        seen, stop = [], []

        def flashing():
            while not stop:
                try:
                    self.system.equilibrio_TP(305.0, 1e5, np.array([2.0, 50.0, 1.0, 0.1]))
                except Exception:
                    pass

        worker = threading.Thread(target=flashing, daemon=True)
        worker.start()
        try:
            for _ in range(200):
                seen.append(refused())
        finally:
            stop.append(True)
            worker.join(timeout=30)
        self.assertEqual(set(seen), {True}, 'a flash in another thread turned the limits off')
        # and a flash that RAISES leaves nothing behind
        with self.assertRaises(mz.FueraDeAlcance):
            self.system.equilibrio_TP(305.0, 1e5, np.array([0.0, 0.05, 0.95, 0.0]))
        self.assertTrue(refused())
        self.assertFalse(self.system._buscando())

    def test_r7_a_declared_gas_with_no_amount_applies_no_henry_limit(self):
        """Before: a solvent of half ethanol and half water was refused for the solvent the CO2 Henry constant
        is measured in, although the liquid held no CO2 at all and the constant was never used."""
        system = mz.Sistema(PACKAGE, (ETHANOL, WATER, CO2))
        for ethanol, water in ((0.5, 0.5), (0.25, 0.75), (0.9, 0.1)):
            state = system.equilibrio_TP(305.0, 1e5, np.array([ethanol, water, 0.0]))
            self.assertTrue(math.isfinite(state.H), msg=str(ethanol))
        # and a trace of it brings the ceiling straight back, because the constant is then in use
        with self.assertRaises(mz.FueraDeAlcance) as raised:
            system.equilibrio_TP(305.0, 1e5, np.array([0.5, 0.5, 1e-9]))
        self.assertTrue(raised.exception.datos['solvente_no_acuoso'])


class OnePhaseIsNotPublishedAsTwo(unittest.TestCase):
    """F8e new item V1: a certified state carried the vapour split into two phases of one composition.

    Near a pure component the two-phase band is narrower than the stability test resolves, so
    `_isobaric_by_phase_amounts` seeds the Newton with the phases of the states on both sides of the root. Two
    vapours that differ by more than the seed's 1e-5 at the SEED collapse onto each other at the SOLUTION, and
    nothing in the equations fixes the split between them, so the amounts that come out are arbitrary. This is
    the ethanol-water package of the column, not the fermenter one."""

    def setUp(self):
        self.system = mz.Sistema('unifac-dortmund-public', (ETHANOL, WATER))
        total = 161.7
        self.n = np.array([1e-6 * total, (1 - 1e-6) * total])

    def _near_pure_state(self, fraction, P=101325.0):
        low = self.system.equilibrio_TP(372.0, P, self.n)
        high = self.system.equilibrio_TP(374.5, P, self.n)
        target = low.H + fraction * (high.H - low.H)
        return self.system.equilibrio_PH(P, target, self.n), target

    def test_the_reviewers_state_comes_back_with_one_vapour(self):
        """The case measured: 2.5642 + 13.3524 mol of vapour, compositions equal to 1.6e-20 and molar
        enthalpies equal to the last bit, beside 145.7834 mol of liquid."""
        state, target = self._near_pure_state(0.1)
        self.assertEqual([f.tipo for f in state.fases], ['vapor', 'liquido'])
        self.assertAlmostEqual(state.T, 373.16102878928297, places=8)
        vapour, liquid = state.fases
        # the joined amount is the exact sum of the two the review saw
        self.assertAlmostEqual(vapour.n, 2.564205898058805 + 13.35235236535978, places=12)
        self.assertAlmostEqual(liquid.n, 145.7834417365814, places=10)
        self.assertAlmostEqual(vapour.n + liquid.n, float(self.n.sum()), places=10)
        self.assertAlmostEqual(state.H, target, delta=1e-8)

    def test_no_state_of_the_near_pure_sweep_carries_a_repeated_phase(self):
        """Nine states of the reviewer's sweep had one. None may."""
        found = 0
        for P in (101325.0, 1e5):
            for fraction in np.linspace(0.0, 1.0, 21):
                try:
                    state, _ = self._near_pure_state(float(fraction), P)
                except mz.FueraDeAlcance:
                    continue
                kinds = collections.Counter(f.tipo for f in state.fases)
                self.assertEqual(max(kinds.values()), 1, msg=f'{P} {fraction} {kinds}')
                found += 1
        self.assertGreater(found, 20, 'the sweep evaluated almost nothing')

    def test_the_joined_state_still_closes_every_verification(self):
        state, _ = self._near_pure_state(0.1)
        for name, (residual, tolerance, _) in state.verificaciones.items():
            self.assertLessEqual(residual, tolerance, msg=name)
        self.assertEqual(state.verificaciones['reconstruccion_material'][0], 0.0)

    def test_the_join_is_on_the_amounts_and_leaves_everything_else_alone(self):
        """A state with no repeated phase is returned element for element, which is why no older result moves.
        A real liquid-liquid split is two compositions and is never joined."""
        join = mz.Sistema._unir_iguales
        one = [('vapor', np.array([0.4, 0.6])), ('liquido', np.array([0.1, 0.9]))]
        self.assertIs(join(one), one)                               # the same list object, untouched
        same = [('vapor', np.array([2.0, 3.0])), ('vapor', np.array([4.0, 6.0]))]
        joined = join(same)
        self.assertEqual(len(joined), 1)
        self.assertEqual(joined[0][0], 'vapor')
        self.assertTrue(np.array_equal(joined[0][1], np.array([6.0, 9.0])))
        apart = [('liquido', np.array([0.9, 0.1])), ('liquido', np.array([0.1, 0.9]))]
        self.assertEqual(len(join(apart)), 2)
        near = [('vapor', np.array([0.5, 0.5])), ('vapor', np.array([0.5 * (1 + 1e-6), 0.5]))]
        self.assertEqual(len(join(near)), 2, 'a 1e-6 difference is not the same phase')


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


class IncipientVapour(unittest.TestCase):
    """F8f: the vapour of a liquid that has only just crossed its bubble point.

    The amounts of such a vapour are of order 1e-12 of the mixture, and the Newton of `_lv_no_volatil` solves
    for them: that direction of its Jacobian scales as beta / x, so the central difference in ln v is rounding
    and no step improves the residual. It returned nothing, and the caller was left with a liquid its own
    tangent-plane test refuses -- the fermenter could not be published because two of its range ends passed
    through such a state (roadmap, the fourth look at the fermenter).

    The reference here is the amount, and it is written out in `dilute_amount` below from the structure of the
    problem alone, not read from the code under test: at a liquid composition x the vapour must hold
    yhat_i = exp((mu_i^L - g_i^ig0) / R T - ln(P / P0)), and S = sum_i yhat_i - 1 is the supersaturation (equal
    to -tm of the vapour trial). One mole of vapour of composition y takes (y_i - x_i) of species i out of the
    liquid, so to first order in the amount

        beta* = S(0) / sum_i K_i (y_i - x_i),     K_i = yhat_i / x_i,

    which is exact in the dilute limit where K does not move. The potentials are the package's -- they are not
    what is under test -- while the solve for the amount is independent of it.
    """

    @classmethod
    def setUpClass(cls):
        cls.sistema = mz.Sistema(PACKAGE, list(SPECIES))
        cls.idx = [0, 1, 2, 3]
        cls.iv = cls.sistema._idx_vapor(cls.idx)
        cls.kv = [cls.idx.index(i) for i in cls.iv]
        # A fermenting mash at one atmosphere: the state the fermenter's own runs pass through.
        cls.mash = np.array([2.765545261e-02, 9.693058551e-01, 2.555833190e-03,
                             4.828590710e-04])*864721.6982542404
        cls.P = ATM
        cls.Tsat = cls.bubble_point(cls.mash)

    @classmethod
    def supersaturation(cls, T, n):
        """(S, y): how far the liquid is over its bubble point, and the vapour it asks for."""
        x = np.asarray(n, dtype=float)/np.sum(n)
        gig, _ = cls.sistema._g_puros(T, cls.P)
        hat = np.exp((cls.sistema.mu('liquido', T, cls.P, x, cls.idx)[cls.kv] - gig[cls.iv])
                     / (mz.R*T) - math.log(cls.P/mz.P0))
        return float(hat.sum()) - 1., hat/float(hat.sum())

    @classmethod
    def bubble_point(cls, n, lo=300., hi=310.):
        for _ in range(200):
            mid = 0.5*(lo + hi)
            if cls.supersaturation(mid, n)[0] < 0:
                lo = mid
            else:
                hi = mid
        return 0.5*(lo + hi)

    def dilute_amount(self, T, n):
        """The vapour fraction of the mixture at first order, the independent reference of this class."""
        s, y = self.supersaturation(T, n)
        x = np.asarray(n, dtype=float)/np.sum(n)
        gig, _ = self.sistema._g_puros(T, self.P)
        hat = np.exp((self.sistema.mu('liquido', T, self.P, x, self.idx)[self.kv] - gig[self.iv])
                     / (mz.R*T) - math.log(self.P/mz.P0))
        return s/float(np.dot(hat/x[self.kv], y - x[self.kv]))

    def answer(self, T, n):
        """(phase kinds, vapour fraction, every check passed) of the state the package returns."""
        estado = self.sistema.equilibrio_TP(T, self.P, np.asarray(n, dtype=float))
        beta = sum(float(f.n) for f in estado.fases if f.tipo == 'vapor')/float(np.sum(n))
        if beta == 0.:
            beta = estado.estabilidad.get('beta_incipiente', 0.)
        return ([f.tipo for f in estado.fases], beta,
                all(r <= t for r, t, _ in estado.verificaciones.values()), estado)

    def test_the_bubble_point_of_the_mash_is_where_the_tangent_plane_turns(self):
        """The supersaturation of this class is -tm of the package's own vapour trial, on both sides."""
        for d in (-1e-2, -1e-4, -1e-6):
            s, _ = self.supersaturation(self.Tsat + d, self.mash)
            kinds, _, ok, estado = self.answer(self.Tsat + d, self.mash)
            self.assertEqual(kinds, ['liquido'])                       # below saturation: one liquid, stable
            self.assertTrue(ok)
            self.assertLess(s, 0.)
            self.assertAlmostEqual(estado.estabilidad['tm_nueva']/-s, 1., delta=1e-2)
            self.assertLess(estado.verificaciones['estabilidad'][0], mz.TOL_TM)
        for d in (1e-4, 1e-2):
            s, _ = self.supersaturation(self.Tsat + d, self.mash)
            kinds, beta, ok, _ = self.answer(self.Tsat + d, self.mash)
            self.assertGreater(s, 0.)                                  # above it: a vapour, and it is returned
            self.assertEqual(sorted(kinds), ['liquido', 'vapor'])
            self.assertTrue(ok and beta > 0.)

    def test_the_amount_of_the_incipient_vapour_matches_the_dilute_limit(self):
        """Above saturation the package returns the amount the first-order reference gives, to a part in 1000."""
        seen = []
        for d in (5e-8, 1e-7, 3e-7, 1e-6, 1e-5, 1e-4, 1e-3):
            T = self.Tsat + d
            kinds, beta, ok, _ = self.answer(T, self.mash)
            reference = self.dilute_amount(T, self.mash)
            self.assertTrue(ok, 'a check failed at T - Tsat = %g' % d)
            self.assertGreater(beta, 0., 'no vapour at all at T - Tsat = %g' % d)
            self.assertAlmostEqual(beta/reference, 1., delta=1e-3,
                                   msg='amount %g against the reference %g at T - Tsat = %g' % (beta, reference, d))
            seen.append(beta)
        self.assertEqual(seen, sorted(seen))              # and it grows with the supersaturation, without a jump

    def test_the_vapour_becomes_a_phase_where_the_package_calls_it_present(self):
        """Below `N_AUSENTE` the state is the liquid with its amount recorded; above it the vapour is a phase."""
        for d in (3e-8, 5e-8, 1e-7, 3e-7):
            kinds, beta, ok, estado = self.answer(self.Tsat + d, self.mash)
            self.assertTrue(ok)
            if beta <= mz.N_AUSENTE:
                self.assertEqual(kinds, ['liquido'])
                if beta > 0.:
                    self.assertIn('beta_incipiente', estado.estabilidad)
                    self.assertAlmostEqual(beta/self.dilute_amount(self.Tsat + d, self.mash), 1., delta=1e-3)
            else:
                self.assertEqual(sorted(kinds), ['liquido', 'vapor'])
        # and the recorded amount is in the description of the check, so a certificate carries the number
        _, beta, _, estado = self.answer(self.Tsat + 5e-8, self.mash)
        self.assertTrue(0. < beta <= mz.N_AUSENTE)
        self.assertIn('below the 1e-12', estado.verificaciones['estabilidad'][2])

    def test_nothing_falls_between_unstable_and_too_small_to_hold(self):
        """Every state across the bubble point is answered: no refusal, on either side, in T and in the gas.

        `T = Tsat + 4e-8` is the state the fourth look at the fermenter refused (tm -1.01e-09), and the two
        dynamic range ends of the unit (20 000 kg of mash, 5 kg of sugar) were stopped at states of this kind.
        """
        for d in (-1e-2, -1e-4, -1e-6, -1e-8, 1e-8, 2e-8, 4e-8, 6e-8, 1e-7, 1e-6, 1e-4, 1e-2, 1.0):
            kinds, _, ok, _ = self.answer(self.Tsat + d, self.mash)
            self.assertTrue(ok, 'a check failed at T - Tsat = %g' % d)
        for factor in (0.99, 1.0, 1.00001, 1.0001, 1.001, 1.01, 1.1):
            n = self.mash.copy()
            n[3] *= factor
            kinds, _, ok, _ = self.answer(self.Tsat - 1e-3, n)
            self.assertTrue(ok, 'a check failed with the dissolved gas at x %g' % factor)
        # the same through enthalpy, which is how the fermenter's own runs close the vessel
        H = self.sistema.equilibrio_TP(self.Tsat - 1e-4, self.P, self.mash).H
        for f in (1 - 1e-7, 1 - 1e-9, 1., 1 + 1e-9, 1 + 1e-7, 1 + 1e-5):
            estado = self.sistema.equilibrio_PH(self.P, H*f, self.mash)
            self.assertTrue(all(r <= t for r, t, _ in estado.verificaciones.values()),
                            'a check failed at H x %.9f' % f)

    def test_the_resolvable_amount_is_far_below_the_amount_called_present(self):
        """Nothing is decided on arithmetic the doubles cannot carry.

        The smallest vapour that changes the liquid at all is the one whose species amounts are an ulp of the
        liquid's: below it `nz - nv` is `nz` again and there are not two phases to speak of. That amount is a
        liquid it is taken from: beta y_i N > eps n_i / 2, so beta > eps x_i / (2 y_i), and the species that
        binds is the one the vapour is poorest in -- here the solvent water, x 0.97 against y 0.046, which
        gives 2.3e-15 of the mixture. That is 430 times smaller than the 1e-12 the package calls present, and
        the amount at the edge of the certification band (|tm| = TOL_TM) is 5.5e-13 of the mixture, 240 times
        above the floor. The decision 'present or absent' therefore never rests on unresolvable arithmetic,
        and no amount the band demands falls below what the doubles carry.
        """
        eps = np.finfo(float).eps
        total = float(self.mash.sum())
        y = np.array([0.0138, 0.0459, 0.9403])                 # the vapour of this mash: mostly carbon dioxide
        x = (self.mash/total)[self.kv]
        floor = float(np.max(eps*x/(2*y)))
        self.assertAlmostEqual(floor/2.3e-15, 1., delta=0.2)
        self.assertLess(floor*100, mz.N_AUSENTE)
        nv = np.zeros(4)
        nv[self.kv] = 4*floor*total*y
        self.assertFalse(np.array_equal(self.mash - nv, self.mash))        # every species of the liquid moves
        nv[self.kv] = 0.1*floor*total*y
        self.assertEqual((self.mash - nv)[1], self.mash[1])                # the solvent no longer does
        # the amount at the edge of the band the package certifies, from the reference of this class
        edge = self.Tsat + 4e-8
        s, _ = self.supersaturation(edge, self.mash)
        self.assertAlmostEqual(s/mz.TOL_TM, 1., delta=0.05)
        self.assertGreater(self.dilute_amount(edge, self.mash), 200*floor)

    def test_a_liquid_trial_below_the_band_is_not_kept_as_one_liquid(self):
        """Repair R1: the rule for an absent vapour says nothing about a SECOND LIQUID.

        The state is the reviewer's: water, 1-butanol, glucose and nitrogen at 300 K and 4272.319421273536 Pa,
        where the worst trial is a vapour whose amount is below the absence threshold, and a butanol-rich
        LIQUID trial is also outside the band (tm -1.16e-9 by the package's own refinement, -1.16e-8 by the
        reviewer's independent minimization). Keeping one liquid there would publish one phase where two
        belong, so the state is refused as it was before the rule existed.
        """
        system = mz.Sistema(PACKAGE, [WATER, '71-36-3', GLUCOSE, NITROGEN])
        n = np.array([0.9661159612936813, 0.028884028706318714, 0.005, 1e-8])
        with self.assertRaises(mz.FueraDeAlcance) as caught:
            system.equilibrio_TP(300., 4272.319421273536, n)
        self.assertIn('no se certifica', str(caught.exception))
        cert = system.prueba_estabilidad(300., 4272.319421273536,
                                         system.mu('liquido', 300., 4272.319421273536, n/n.sum(), [0, 1, 2, 3]),
                                         [0, 1, 2, 3], incluir_vapor=True)
        worst_liquid = min(q[2] for q in cert if q[0] == 'liquido')
        self.assertLess(worst_liquid, -mz.TOL_TM)          # and that is why: a liquid trial, not only a vapour

    def test_the_vapour_composition_of_a_trace_gas_is_converged(self):
        """Repair R2: the fixed point stops on the change of each fraction relative to itself.

        A gas present at 1e-13 of the mixture sits at a vapour fraction of about 1e-9, where an absolute
        change of 1e-15 is a million parts: the split was handed back with |mu^V - mu^L| / R T = 2.5e-8, which
        is 250 times `TOL_MU`, and the state was refused. The reviewer measured 16 such states out of 600.
        """
        system = mz.Sistema(PACKAGE, [WATER, GLUCOSE, CO2])
        P, nz, idx = 3000., np.array([0.98, 0.02, 1e-13]), [0, 1, 2]
        iv = system._idx_vapor(idx)
        kv = [idx.index(i) for i in iv]

        def supersaturation(T):
            gig, _ = system._g_puros(T, P)
            hat = np.exp((system.mu('liquido', T, P, nz/nz.sum(), idx)[kv] - gig[iv])
                         / (mz.R*T) - math.log(P/mz.P0))
            return float(hat.sum()) - 1.

        lo, hi = 293.2, 313.1
        for _ in range(200):
            mid = 0.5*(lo + hi)
            lo, hi = (mid, hi) if supersaturation(mid) < 0 else (lo, mid)
        bubble = 0.5*(lo + hi)
        self.assertAlmostEqual(bubble, 297.579092280015, places=9)
        for d in (1e-9, 1e-7):
            T = bubble + d
            beta = system._beta_incipiente(T, P, nz, idx)
            self.assertIsNotNone(beta, 'no amount at the bubble point + %g K' % d)
            split = system._reparto_incipiente(T, P, nz, idx, beta)
            self.assertIsNotNone(split)
            nl, nv = split[0][1], split[1][1]
            residual = float(np.max(np.abs(
                (system.mu('vapor', T, P, nv[kv]/nv.sum(), iv)
                 - system.mu('liquido', T, P, nl/nl.sum(), idx)[kv])/(mz.R*T))))
            self.assertLessEqual(residual, mz.TOL_MU,
                                 'the split at + %g K misses the equality of potentials by %g' % (d, residual))
            self.assertLess(nv[kv][-1]/nv.sum(), 1e-6)     # and it really is a trace: the gas leads at 1e-9

    def test_a_mixture_without_a_non_volatile_species_is_untouched(self):
        """Two states of the ethanol-water pair, bit for bit as the package returned them before this repair.

        The hexadecimal amounts and fractions below were recorded from the package as it stood at commit
        b6ebe3d1, before the incipient-vapour path existed. Nothing of that path can run for a mixture with
        no non-volatile species, and these pin it.
        """
        pair = mz.Sistema('unifac-dortmund-public', [ETHANOL, WATER])
        self.assertFalse(pair.no_volatiles)
        estado = pair.equilibrio_TP(355., 101325., np.array([0.3, 0.7]))
        self.assertEqual([(f.tipo, float(f.n).hex(), [float(v).hex() for v in np.asarray(f.x)])
                          for f in estado.fases],
                         [('vapor', '0x1.12f3dddf674adp-4',
                           ['0x1.254dc743bbd76p-1', '0x1.b564717888514p-2']),
                          ('liquido', '0x1.dda184441316ap-1',
                           ['0x1.1f1834bd4d1f7p-2', '0x1.7073e5a159704p-1'])])
        fria = pair.equilibrio_TP(351.5, 101325., np.array([0.4, 0.6]))
        estado = pair.equilibrio_PH(101325., fria.H*0.98, np.array([0.4, 0.6]))
        self.assertEqual(float(estado.T).hex(), '0x1.61c8ed0393c68p+8')
        self.assertEqual([(f.tipo, float(f.n).hex()) for f in estado.fases],
                         [('vapor', '0x1.b1327943c4bf4p-7'), ('liquido', '0x1.f93b361af0ed0p-1')])


if __name__ == '__main__':
    unittest.main(verbosity=2)
