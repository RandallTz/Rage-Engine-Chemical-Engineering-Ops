"""Permanent gases dissolved in a condensable solvent (package `ideal-gas-henry`, milestone F4).

A permanent gas is above its critical temperature in the whole range of the package, so it has no vapour pressure and
no pure liquid to start from. Its liquid-phase potential is therefore written on the infinite-dilution (Henry)
reference of the pair (gas, solvent), and the vapour is the same ideal gas as in every mixture package:

    vapour:  mu_i = g_ig_i(T, P0) + R T ln(y_i P / P0)
    liquid:  mu_i = g_i*(T, P) + R T ln x_i,
             g_i*(T, P) = g_ig_i(T, P0) + R T ln(k_H,i(T) / P0) + v_i (P - p_s(T))

so that equal potentials give  y_i P = x_i k_H,i(T) exp[v_i (P - p_s)/(R T)]  (Henry's law with its pressure
correction). The solvent keeps the catalog's pure-liquid potential (Raoult's law with the Poynting correction).
s_i* = -dg_i*/dT and h_i* = g_i* + T s_i* are exact derivatives of that single function, so the heat of solution
-R T^2 d ln k_H/dT is in H and U without a separate datum. The gas is DISSOLVED: no insolubility is assumed.

Data (every record states its source and range; a pair without a record is rejected, never defaulted):

  k_H(T)  IAPWS G7-04, "Guideline on the Henry's Constant and Vapor-Liquid Distribution Constant for Gases in H2O and
          D2O at High Temperatures" (Kyoto, 2004), eq. 3 and tables 1-2:
              ln(k_H/p1*) = A/T_R + B tau^0.355/T_R + C T_R^-0.41 exp(tau),  tau = 1 - T_R,  T_R = T/647.096 K
          with p1* from eq. 4 (Wagner and Pruss). k_H is defined on the saturation boundary of the solvent, hence the
          reference pressure p_s = p1*(T) of the pressure correction. N2 278.12-636.46 K, O2 274.15-616.52 K; RMS
          deviation of ln k_H in the high-temperature data 0.044 (N2) and 0.043 (O2). The guideline states that it does
          not reproduce the most precise low-temperature data within their uncertainty: the package was compared with
          them in tests/test_permanent_gases.py.
  v_i     partial molar volume at infinite dilution in water: Harvey, Kaplan and Burnett, Int. J. Thermophys. 26
          (2005) 1495, eq. 10 and table IV, V/(cm3/mol) = b0 + b1 t(degC), fitted to Bignell (1984) and Zhou and
          Battino (2001) from 0 to 30 degC, uncertainty 1.5 cm3/mol (2 cm3/mol up to 50 degC). The package's liquids
          are incompressible with the volume of 298.15 K, so the value at 25 degC is used at every temperature: N2 33.75
          and O2 30.7 cm3/mol. At the package's 5e5 Pa limit the whole correction is below 0.8 % of the solubility.
  cp_ig   Poling, Prausnitz and O'Connell, The Properties of Gases and Liquids 5th ed., appendix A (chemicals
          Cp_data_Poling), 50-1000 K, the same table and reference state as the catalog species.
  M       chemicals.identifiers (IUPAC).

Domain. Ideal vapour (the common 1e2-5e5 Pa window), linear Henry law: the dissolved gas must stay below
DILUTE_LIMIT as a mole fraction, and a state without the solvent is rejected because Henry's law then has no solvent.

CARBON DIOXIDE (F8c, 31 December 2026) is a dissolved SOLUTE here, not a permanent gas. Its critical temperature
is 304.13 K, inside the 303-308 K window of the fermenter, so the premise of this module's first paragraph does
not hold for it: it has a pure liquid on one side of that window and none on the other, and a Raoult reference
would be discontinuous across it. The Henry reference is continuous through it, so CO2 gets exactly the same
g*, h*, s* functions as N2 and O2, from its own IAPWS G7-04 record. It is deliberately kept OUT of `GASES`, which
is what admits a species to the package `ideal-gas-henry`: that package states it holds permanent gases, and
adding a condensable species to it would widen a published package instead of building a new one. `SOLUTES` is
the wider mapping the solvent-plus-solute package of `core/mezclas.py` uses, and `GASES` is a subset of it.
"""

import math
from dataclasses import dataclass
from functools import lru_cache

from core import mezclas_datos as datos

R, T0, P0 = datos.R, datos.T0, datos.P0
WATER = "7732-18-5"
NITROGEN = "7727-37-9"
OXYGEN = "7782-44-7"
CARBON_DIOXIDE = "124-38-9"
DILUTE_LIMIT = 1e-3        # largest total mole fraction of dissolved gas for which the linear law is used

# IAPWS G7-04, eq. 4 and table 1 (H2O): ln(p1*/p_c) = T_R^-1 sum a_i tau^b_i
_TC, _PC = 647.096, 22.064e6
_SATURATION = ((-7.85951783, 1.0), (1.84408259, 1.5), (-11.7866497, 3.0), (22.6807411, 3.5), (-15.9618719, 4.0),
               (1.80122502, 7.5))

GASES = {NITROGEN: "nitrogen", OXYGEN: "oxygen"}          # permanent gases: the species of `ideal-gas-henry`
SOLUTES = {**GASES, CARBON_DIOXIDE: "carbon dioxide"}    # every species with a Henry record (see the docstring)
_HENRY_SOURCE = "IAPWS G7-04 (2004), eq. 3 and table 2"
_VOLUME_SOURCE = "Harvey, Kaplan and Burnett, Int. J. Thermophys. 26 (2005) 1495, eq. 10 and table IV at 25 degC"
_VOLUME_SOURCE_CO2 = ("Paulechka, Blokhin and Kazakov, J. Chem. Thermodyn. 160 (2021) 106499 (recommended value of "
                      "the partial molar volume of CO2(aq) at infinite dilution, 33.8 cm3/mol at 298.15 K); Moore, "
                      "Battino, Rettich, Handa and Wilhelm, J. Chem. Eng. Data 27 (1982) 22 give 33.9 cm3/mol")
# (gas, solvent) -> (A, B, C, T_min, T_max, v_inf [m3/mol])
PAIRS = {
    (NITROGEN, WATER): (-9.67578, 4.72162, 11.70585, 278.12, 636.46, 33.75e-6),
    (OXYGEN, WATER): (-9.44833, 4.43822, 11.42005, 274.15, 616.52, 30.7e-6),
    (CARBON_DIOXIDE, WATER): (-8.55445, 4.01195, 9.52345, 274.19, 642.66, 33.8e-6),
}
# Source of v_inf per pair; the default is the N2/O2 fit of Harvey, Kaplan and Burnett.
_VOLUME_SOURCES = {(CARBON_DIOXIDE, WATER): _VOLUME_SOURCE_CO2}
# Largest mole fraction of the solute for which the linear Henry law is used, per pair. The default DILUTE_LIMIT
# covers the permanent gases of `ideal-gas-henry`, whose partial pressures in that package stay near air's.
# CO2 in water: the point checked against published data here is 101.3 kPa, where the record gives x = 6.117e-4
# (0.0340 mol/kg, tests/test_solvent_solute_package.py). The fermenter runs to 2 bar, where 303 K gives
# x = 1.04e-3, so the law is used up to about 1.7 times the checked partial pressure. The limit below stops it at
# roughly 4 bar of CO2. DECLARED, NOT VERIFIED: no measurement of the curvature of the CO2-water line above
# 101.3 kPa was read here, so everything above that pressure is an extrapolation of the linear law (roadmap F8c).
DILUTE_LIMITS = {(CARBON_DIOXIDE, WATER): 2e-3}


def _ln_saturation(T):
    """(ln(p1*/P0), d/dT) of eq. 4."""
    tr = T / _TC
    tau = 1.0 - tr
    total = sum(a * tau ** b for a, b in _SATURATION)
    slope = sum(a * b * tau ** (b - 1.0) for a, b in _SATURATION)
    return math.log(_PC / P0) + total / tr, (-slope / tr - total / tr ** 2) / _TC


@dataclass(frozen=True)
class DissolvedGas:
    """One permanent gas in one solvent, with the interface of `mezclas_datos.Especie` that the packages use. `g_L`,
    `h_L`, `s_L` and `vL` are the infinite-dilution (Henry) quantities, not those of a pure liquid."""
    cas: str
    nombre: str
    solvent: str
    M: float                # kg/mol
    vL: float               # m3/mol, partial molar volume at infinite dilution
    fuente_vL: str
    henry: tuple            # (A, B, C) of IAPWS G7-04 eq. 3
    T_henry: tuple          # K
    fuente_henry: str
    cp: tuple               # (a0..a4), cp/R = sum a_k T^k
    T_cp: tuple             # K
    fuente_cp: str
    # Declared only where the pair has a limit of its own (CO2); None means the module's DILUTE_LIMIT. It stays
    # None for N2 and O2, and `dataclasses.asdict` drops None fields, so their package fingerprints are unchanged.
    dilute_limit: float = None

    @property
    def limite_dilucion(self):
        return DILUTE_LIMIT if self.dilute_limit is None else self.dilute_limit

    # the catalog's own ideal-gas integrals (they read only self.cp): one reference formula for every package
    cp_ig = datos.Especie.cp_ig
    h_ig = datos.Especie.h_ig
    s_ig0 = datos.Especie.s_ig0
    g_ig0 = datos.Especie.g_ig0

    @property
    def T_rango(self):
        return max(self.T_henry[0], self.T_cp[0]), min(self.T_henry[1], self.T_cp[1])

    def ln_henry(self, T):
        """(ln(k_H/P0), d/dT)."""
        A, B, C = self.henry
        ln_s, d_ln_s = _ln_saturation(T)
        tr = T / _TC
        tau = 1.0 - tr
        value = ln_s + (A + B * tau ** 0.355) / tr + C * tr ** -0.41 * math.exp(tau)
        slope = d_ln_s + (-(A + B * tau ** 0.355) / tr ** 2 - 0.355 * B * tau ** -0.645 / tr
                          - C * math.exp(tau) * tr ** -0.41 * (0.41 / tr + 1.0)) / _TC
        return value, slope

    def henry_constant(self, T):
        """k_H [Pa] on the saturation boundary of the solvent."""
        return P0 * math.exp(self.ln_henry(T)[0])

    def g_L(self, T, P):
        ps = P0 * math.exp(_ln_saturation(T)[0])
        return self.g_ig0(T) + R * T * self.ln_henry(T)[0] + self.vL * (P - ps)

    def s_L(self, T, P):
        ln_k, d_ln_k = self.ln_henry(T)
        ln_s, d_ln_s = _ln_saturation(T)
        return self.s_ig0(T) - R * ln_k - R * T * d_ln_k + self.vL * P0 * math.exp(ln_s) * d_ln_s

    def h_L(self, T, P):
        ln_s, d_ln_s = _ln_saturation(T)
        ps = P0 * math.exp(ln_s)
        return self.h_ig(T) - R * T * T * self.ln_henry(T)[1] + self.vL * (P - ps + T * ps * d_ln_s)


@lru_cache(maxsize=None)
def dissolved_gas(cas, solvent):
    """The record of a (gas, solvent) pair; KeyError when the pair has no Henry data."""
    A, B, C, low, high, volume = PAIRS[(cas, solvent)]
    from chemicals import heat_capacity, identifiers
    with datos.CARGA_DATOS:
        c = heat_capacity.Cp_data_Poling.loc[cas]
        molar_mass = identifiers.MW(cas) * 1e-3
    return DissolvedGas(cas, SOLUTES[cas], solvent, molar_mass, volume,
                        _VOLUME_SOURCES.get((cas, solvent), _VOLUME_SOURCE), (A, B, C), (low, high),
                        _HENRY_SOURCE, tuple(float(c[k]) for k in ("a0", "a1", "a2", "a3", "a4")),
                        (float(c.Tmin), float(c.Tmax)),
                        "Poling, Prausnitz and O'Connell 5th ed., appendix A (chemicals Cp_data_Poling)",
                        DILUTE_LIMITS.get((cas, solvent)))
