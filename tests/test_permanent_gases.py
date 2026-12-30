"""Package `ideal-gas-henry`: water with dissolved nitrogen and oxygen under an ideal vapour (F4).

References, none of them used to build the package except the check table of its own Henry correlation:
  - IAPWS G7-04 (2004), table 6: values of ln(k_H/GPa) given for checking an implementation;
  - ASHRAE Handbook of Fundamentals (SI, 2001), chapter 6, table 2: saturated moist air at 101.325 kPa (Hyland-Wexler);
  - Harvey, Kaplan and Burnett, Int. J. Thermophys. 26 (2005) 1495, table III: gases dissolved from air at 101.325 kPa;
  - Benson and Krause (1984), as printed in USGS Technical Memorandum 2011.03, eq. 7: dissolved oxygen in mg/L;
  - Hamme and Emerson, Deep-Sea Res. I 51 (2004) 1517, eq. 1 and table 4: dissolved nitrogen in umol/kg.
"""
import math
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import catalogo, mezclas as mz
from core.termodinamica import derived_bridge as bridge
from core.termodinamica import permanent_gases as pg
from core.termodinamica.descripcion import _modelo_estado

W, N, O = pg.WATER, pg.NITROGEN, pg.OXYGEN
PACKAGE = "ideal-gas-henry"
ATM = 101325.0

# t [degC]: humidity ratio W_s, volume v_s [m3/kg dry air], enthalpies h_a, h_s [kJ/kg dry air], water h_w [kJ/kg]
ASHRAE = {10: (.007661, .8116, 10.059, 29.352, 42.11), 20: (.014758, .8498, 20.121, 57.555, 84.00),
          30: (.027329, .8962, 30.185, 100.006, 125.81), 40: (.049141, .9568, 40.253, 166.683, 167.61),
          50: (.086858, 1.0425, 50.326, 275.345, 209.42), 60: (.15354, 1.1752, 60.405, 460.863, 251.25),
          70: (.27916, 1.4049, 70.489, 803.448, 293.13), 80: (.55295, 1.8810, 80.581, 1541.781, 335.06),
          90: (1.42031, 3.3488, 90.681, 3867.599, 377.06)}
M_AIR, M_WATER = 28.9645, 18.01528      # g/mol, of the table


def phases(state):
    return {f.tipo: f for f in state.fases}


class PackageCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.system = mz.Sistema(PACKAGE, [W, N, O])

    def saturated_air(self, T, P=ATM, oxygen=.2095):
        y = self.system.esp[0].Psat(T) / P
        return phases(self.system.equilibrio_TP(T, P, [y / (1 - y) + 5., 1 - oxygen, oxygen]))


class HenryPotential(PackageCase):
    def test_iapws_check_values(self):
        for cas, values in ((N, (2.1716, 2.3509, 1.4842, .1647)), (O, (1.5024, 1.8832, 1.1630, -.0276))):
            gas = pg.dissolved_gas(cas, W)
            for T, expected in zip((300., 400., 500., 600.), values):
                self.assertAlmostEqual(math.log(gas.henry_constant(T) / 1e9), expected, delta=5.1e-5)

    def test_one_potential_gives_entropy_enthalpy_and_volume(self):
        for cas in (N, O):
            gas = pg.dissolved_gas(cas, W)
            for T in (280., 320., 372., 450.):
                h = 1e-2
                slope = (-gas.g_L(T + 2 * h, 3e5) + 8 * gas.g_L(T + h, 3e5) - 8 * gas.g_L(T - h, 3e5)
                         + gas.g_L(T - 2 * h, 3e5)) / (12 * h)
                self.assertAlmostEqual(-slope, gas.s_L(T, 3e5), delta=1e-7)
                self.assertAlmostEqual(gas.g_L(T, 3e5), gas.h_L(T, 3e5) - T * gas.s_L(T, 3e5), delta=1e-9)
                self.assertAlmostEqual((gas.g_L(T, 4e5) - gas.g_L(T, 2e5)) / 2e5, gas.vL, delta=1e-12)

    def test_equal_potentials_are_henry_law_with_its_pressure_correction(self):
        state = self.system.equilibrio_TP(320., 4e5, [50., .8, .2])
        p = phases(state)
        for i, cas in ((1, N), (2, O)):
            gas = pg.dissolved_gas(cas, W)
            ps = pg.P0 * math.exp(pg._ln_saturation(320.)[0])
            expected = p["liquido"].x[i] * gas.henry_constant(320.) * math.exp(gas.vL * (4e5 - ps) / (mz.R * 320.))
            self.assertAlmostEqual(p["vapor"].x[i] * 4e5 / expected, 1., delta=1e-9)


class PublishedReferences(PackageCase):
    def test_saturated_moist_air(self):
        water = self.system.esp[0]
        for t, (ratio, volume, h_dry, h_sat, h_water) in ASHRAE.items():
            T = t + 273.15
            vapour = self.saturated_air(T)["vapor"]
            r = vapour.x[0] / (1 - vapour.x[0])
            with self.subTest(t=t):
                error = r * M_WATER / M_AIR / ratio - 1
                # an ideal vapour omits the enhancement factor: always low, and larger where the ratio diverges
                self.assertLess(error, 0.)
                self.assertGreater(error, -.0175 if t == 90 else -.013)
                fraction = ratio / M_WATER / (ratio / M_WATER + 1 / M_AIR)
                self.assertLess(abs(vapour.x[0] / fraction - 1), .0071)
                self.assertLess(abs(vapour.v / (1 - vapour.x[0]) / M_AIR * 1e3 / volume - 1), .0035)
                latent = (water.h_ig(T) - water.h_L(T, ATM)) / M_WATER
                self.assertLess(abs(latent / ((h_sat - h_dry) / ratio - h_water) - 1), .015)
                dry = sum(z * (self.system.esp[i].h_ig(T) - self.system.esp[i].h_ig(283.15))
                          for z, i in ((.7905, 1), (.2095, 2))) / M_AIR
                self.assertLess(abs(dry - (h_dry - 10.059)), .12)

    def test_liquid_water_sensible_heat_is_a_recorded_limit(self):
        """The shared water record derives h_L from the ideal vapour and Psat: 5 % low from 10 to 90 degC."""
        water = self.system.esp[0]
        ratio = (water.h_L(363.15, ATM) - water.h_L(283.15, ATM)) / M_WATER / (377.06 - 42.11)
        self.assertAlmostEqual(ratio, .950, delta=.002)

    def test_gases_dissolved_from_air(self):
        for t, nitrogen, oxygen in ((5, 13.20, 7.19), (10, 11.78, 6.36), (25, 8.91, 4.67), (50, 6.29, 3.13)):
            T = t + 273.15
            p = self.saturated_air(T)
            pw = self.system.esp[0].Psat(T)
            for i, y, expected in ((1, .78103, nitrogen), (2, .20940, oxygen)):
                # Henry's law is linear: scale to the partial pressure of the table's air, which also holds Ar and CO2
                x = p["liquido"].x[i] * y * (ATM - pw) / (p["vapor"].x[i] * ATM) * 1e6
                self.assertLess(abs(x / expected - 1), .023, (t, i))

    def test_dissolved_oxygen_and_nitrogen_measurements(self):
        density = {10: .99970, 20: .99821, 30: .99565, 40: .99222}       # kg/L, water
        for t in density:
            T = t + 273.15
            p = self.saturated_air(T)
            dry = ATM - self.system.esp[0].Psat(T)
            molal = lambda i, y: p["liquido"].x[i] * y * dry / (p["vapor"].x[i] * ATM) / (M_WATER * 1e-3)
            benson = math.exp(-139.34411 + 1.575701e5 / T - 6.642308e7 / T ** 2 + 1.243800e10 / T ** 3
                              - 8.621949e11 / T ** 4)
            self.assertLess(abs(molal(2, .20946) * 31.9988e3 * density[t] / benson - 1), .011)
            if t <= 30:         # range of the measurements
                ts = math.log((298.15 - t) / (273.15 + t))
                hamme = math.exp(6.42931 + 2.92704 * ts + 4.32531 * ts ** 2 + 4.69149 * ts ** 3)
                self.assertLess(abs(molal(1, .78084) * 1e6 / hamme - 1), .012)


class Traces(PackageCase):
    """A vented vessel loses its air by boiling: UV must hold down to the last trace, and without any gas."""

    def test_rigid_volume_is_continuous_down_to_pure_solvent(self):
        for system, n in ((self.system, [100., 0., 0.]), (mz.Sistema("mezcla-ideal", [W]), [100.])):
            pure = system.equilibrio_UV(-3.75e6, 3e-3, n)
            self.assertAlmostEqual(pure.P / system.P_saturacion(pure.T, 0), 1, delta=1e-12)
            self.assertAlmostEqual(pure.U / -3.75e6, 1, delta=1e-12)
            self.assertAlmostEqual(pure.V / 3e-3, 1, delta=1e-10)
        for gas in (1e-13, 1e-11, 1e-10, 1e-9, 1e-7, 9e-5, 2e-4):      # both sides of the limit between the two routes
            e = self.system.equilibrio_UV(-3.75e6, 3e-3, [100., .8 * gas, .2 * gas])
            gas_phase = phases(e)["vapor"]
            self.assertAlmostEqual(e.U / -3.75e6, 1, delta=1e-10)
            # added pressure = partial pressure of the gas in the vapour (ideal gas); almost all of it is there
            added = e.P - self.system.P_saturacion(e.T, 0)
            self.assertAlmostEqual(added, sum(gas_phase.x[1:]) * 8.314462618 * e.T / gas_phase.v, delta=2e-3 * added + 1e-5)
            self.assertLessEqual(max(v[0] - v[1] for v in e.verificaciones.values()), 0)


class Closures(PackageCase):
    n = np.array([100., .1, .02])

    def test_uv_and_ph_return_the_tp_state(self):
        for T, P in ((290., 1.2e5), (340., 1.6e5), (385., 4e5)):
            state = self.system.equilibrio_TP(T, P, self.n)
            for other in (self.system.equilibrio_UV(state.U, state.V, self.n), self.system.equilibrio_PH(P, state.H, self.n)):
                self.assertAlmostEqual(other.T, T, delta=1e-7)
                self.assertAlmostEqual(other.P / P, 1., delta=1e-7)
                for residual, tolerance, _ in other.verificaciones.values():
                    self.assertLessEqual(residual, tolerance)

    def test_analytic_liquid_trial_is_the_minimum_of_the_distance(self):
        T, P = 330., 3e5
        mu = self.system.mu("vapor", T, P, np.array([.02, .78, .2]), [0, 1, 2])
        kind, w, tm = self.system.prueba_estabilidad(T, P, mu, [0, 1, 2], incluir_vapor=False)[0]
        self.assertEqual(kind, "liquido")
        self.assertAlmostEqual(self.system._tm_liquido(T, P, w, mu, [0, 1, 2]), tm, delta=1e-12)
        rng = np.random.default_rng(4)
        for q in rng.dirichlet((1., 1., 1.), 200):
            self.assertGreaterEqual(self.system._tm_liquido(T, P, q, mu, [0, 1, 2]), tm - 1e-12)

    def test_water_alone_is_the_catalog_water(self):
        ideal = mz.Sistema("mezcla-ideal", [W])
        a = mz.Sistema(PACKAGE, [W]).equilibrio_PH(ATM, -4.2e4, [1.])
        b = ideal.equilibrio_PH(ATM, -4.2e4, [1.])
        self.assertEqual((a.T, a.H, a.V), (b.T, b.H, b.V))

    def test_derived_bridge_closes_and_reports_two_candidates(self):
        ref = self.system.equilibrio_TP(330., 1.5e5, self.n)
        state = bridge.close_state(PACKAGE, [W, N, O], self.n, "UV", ref.U, ref.V)
        self.assertAlmostEqual(state.T, 330., delta=1e-7)
        self.assertEqual(state.phase_set, ("liquido-1", "vapor-1"))
        self.assertEqual(len(bridge.phase_indicators(state)["phases"]), 2)
        liquid = next(p for p in state.phases if p.kind == "liquid")
        caloric = bridge.phase_caloric(PACKAGE, [W, N, O], state.T, state.P, [liquid.amount * x for x in liquid.x],
                                       phase="liquid")
        self.assertAlmostEqual(caloric["H"] / (liquid.amount * liquid.h), 1., delta=1e-10)


class Rejections(unittest.TestCase):
    def missing(self, *args, **kwargs):
        with self.assertRaises(mz.FaltaParametro) as caught:
            mz.Sistema(*args, **kwargs)
        return caught.exception

    def test_missing_solvent_pair_or_vapour(self):
        self.missing(PACKAGE, [N, O])
        self.missing(PACKAGE, [W, "64-17-5", N])
        self.assertEqual(self.missing(PACKAGE, ["64-17-5", N]).detalle["tipo"], "henry")
        self.missing(PACKAGE, [W, N], solo_liquido=True)
        self.missing(PACKAGE, [W, N], sustituciones={N: {"volumen_liquido": {}}})
        self.missing("mezcla-ideal", [W, N])            # the gases stay outside every other package
        self.assertNotIn(N, catalogo.REGISTRO)

    def test_gas_without_solvent_and_outside_domain(self):
        system = mz.Sistema(PACKAGE, [W, N, O])
        for amounts in ([0., 1., 0.], [0., 1., .2]):
            with self.assertRaises(mz.FueraDeAlcance) as caught:
                system.equilibrio_TP(300., 1e5, amounts)
            self.assertTrue(caught.exception.datos["falta_solvente"])
        for T, P in ((275., 1e5), (300., 6e5)):
            with self.assertRaises(mz.FueraDeAlcance):
                system.equilibrio_TP(T, P, [1., 1., .2])

    def test_dilution_limit(self):
        system = mz.Sistema(PACKAGE, [W, N, O])
        with self.assertRaises(mz.FueraDeAlcance) as caught:
            system._empaquetar("TP", 300., 1e5, [1., .01, 0.], [0, 1], [("liquido", np.array([1., .01]))])
        self.assertTrue(caught.exception.datos["limite_dilucion"])

    def test_published_description(self):
        self.assertEqual(_modelo_estado(PACKAGE)["familia"], "dissolved_gas")
        self.assertEqual(catalogo.requisitos("henry")["porPar"],
                         ["henry_constant", "partial_molar_volume_infinite_dilution"])


if __name__ == "__main__":
    unittest.main()
