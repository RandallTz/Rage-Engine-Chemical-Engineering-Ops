"""
Datos de componente puro para los paquetes de mezcla del motor (M1, M2, M4).

Cada especie se describe por UNA funcion de Gibbs molar por fase, de la que
salen h, s, v y mu por derivacion; no se mezclan h, Cp, densidad y Psat de
fuentes independientes sin esa construccion.

    Gas ideal (referencia de energia y entropia de TODOS los paquetes de
    mezcla: h = 0 y s = 0 del gas ideal puro a T0 = 298.15 K, P0 = 1e5 Pa):
        h_ig(T)    = int_T0^T cp_ig dT
        s_ig(T,P)  = int_T0^T cp_ig/T dT - R ln(P/P0)
        g_ig(T,P)  = h_ig - T s_ig(T,P0) + R T ln(P/P0)

    Liquido puro, definido para que coexista con su gas ideal en Psat(T) y sea
    incompresible de volumen molar v_L constante:
        g_L(T,P)   = g_ig(T,P0) + R T ln(Psat/P0) + v_L (P - Psat)
        s_L        = -dg_L/dT = s_ig(T,P0) - R ln(Psat/P0) - R T Psat'/Psat + v_L Psat'
        h_L        = g_L + T s_L = h_ig - R T^2 Psat'/Psat + v_L (P - Psat) + T v_L Psat'

    de modo que h_ig - h_L en Psat es T (R T/Psat - v_L) Psat': la ecuacion de
    Clapeyron con vapor ideal. El calor de vaporizacion no es un dato aparte.

    Liquid-only species (core/catalogo.REGISTRO_SOLO_LIQUIDO, e.g. acetic acid, whose real vapour is
    associated): the route above is kept only at the anchor (T0, P0); away from it the pure liquid follows
    a tabulated liquid heat capacity cp_L(T), because the monomer ideal gas through Psat gives a cp_L that
    is 13-20 % low and falls with T (review R3, 30 October 2026):
        h_L(T,P)   = h_L*(T0,P0) + int_T0^T cp_L dT + v_L (P - P0)
        s_L(T)     = s_L*(T0,P0) + int_T0^T cp_L/T dT
        g_L        = h_L - T s_L
    with * the Psat route. It is still one Gibbs function (incompressible: ds/dP = 0, dh/dP = v_L), and at
    (T0, P0) it equals the Psat route, so formation anchors and 298.15 K equilibria are unchanged. Its
    temperature range is that of the cp_L correlation. These species never coexist with a vapour.

    Literature-record species (core/catalogo.REGISTRO_LITERATURA, e.g. D-glucose), which the fixed tables do
    not carry at all and which are declared NON-VOLATILE: there is no Psat and no ideal-gas state, so the pure
    liquid is built from its own declared anchor and its tabulated liquid heat capacity,
        h_L(T,P)   = h_L0 + int_T0^T cp_L dT + v_L (P - P0)
        s_L(T)     = s_L0 + int_T0^T cp_L/T dT
        g_L        = h_L - T s_L
    with (h_L0, s_L0) = (0, 0) at (T0, P0) by the declared convention of the record (`anclaje`), because the
    reference of every other species, the pure ideal gas at (T0, P0), does not exist for this one. It is still
    one Gibbs function, incompressible, and every datum carries its own source and its own temperature domain,
    which bound the species' range. Such a species HAS no vapour branch: Psat, cp_ig, h_ig, s_ig0 and g_ig0
    raise SinFaseVapor, and core/mezclas.py keeps it out of every vapour phase while the system keeps its
    vapour for the other species.

Limitaciones declaradas: vapor ideal (la capacidad publica P <= 5e5 Pa),
liquido incompresible con v_L de 298.15 K, Psat solo dentro del rango de su
correlacion y por debajo de 0.9 T_c.

Fuentes (todas incluidas en `chemicals`/`thermo`, version auditada en
core/agua_iapws95.VERSION_CHEMICALS_AUDITADA):
  Psat  Wagner (Poling, The Properties of Gases and Liquids 5a ed., tabla A)
        o Wagner (McGarry, Ind. Eng. Chem. Process Des. Dev. 22 (1983) 313)
  cp_ig polinomio de Poling 5a ed., apendice A (50-1000 K)
  v_L   thermo VolumeLiquid a 298.15 K (metodo indicado por especie)
  M     masas molares de thermo (IUPAC)
  cp_L  liquid-only species: DIPPR equation 100 of Perry's Chemical Engineers' Handbook 8th ed.,
        table 2-153 (chemicals Cp_data_Perry_Table_153_100), within its own temperature range.
        Acetic acid: 123.9 J/(mol K) at 298.15 K (CRC 123.3, Poling 123.1). Near the top of the range it runs
        2.4-4.3 % above the VDI table (151.5 against 145.3 J/(mol K) at 391 K; review RD-4). The range
        289.81-391.05 K (melting point to about the normal boiling point) bounds every liquid-only acetic acid
        system, so a pressurised liquid above 391 K is outside the package (review RD-5).
"""

import math
from dataclasses import dataclass
from functools import lru_cache

import chemicals.heat_capacity as _hc
import chemicals.vapor_pressure as _vp

R = 8.314462618         # J/(mol K), CODATA 2018
T0 = 298.15
P0 = 1e5

# Identidad y procedencia de cada especie: registro unico en core/catalogo.py (F2.1). Aqui solo la vista
# CAS -> (nombre, tabla de Psat, v_L [m3/mol] a 298.15 K, metodo de v_L, M [kg/mol]) que usa _especie().
from core import catalogo as _catalogo

_ESPECIES = {c: (r.nombre, r.psat_tabla, r.vL, r.metodo_vL, r.M) for c, r in _catalogo.REGISTRO.items()}
# Liquid-only species: same pure data view, kept apart so that especies_disponibles() (the published, vapour-liquid
# set) does not change. Admission is decided by core/catalogo.faltantes(..., solo_liquido=True).
_ESPECIES_SOLO_LIQUIDO = {c: (r.nombre, r.psat_tabla, r.vL, r.metodo_vL, r.M)
                          for c, r in _catalogo.REGISTRO_SOLO_LIQUIDO.items()}


# Literature-record species (F8b): their pure data are the records of core/catalogo, not the fixed tables. Kept
# apart for the same reason, so especies_disponibles() and every published catalog are unchanged.
_ESPECIES_LITERATURA = dict(_catalogo.REGISTRO_LITERATURA)


def _vista(cas):
    if cas in _ESPECIES_LITERATURA:
        r = _ESPECIES_LITERATURA[cas]
        return (r.nombre, None, r.vL.coeficientes[0], "literatura", r.M)
    return _ESPECIES[cas] if cas in _ESPECIES else _ESPECIES_SOLO_LIQUIDO.get(cas)


class SinFaseVapor(Exception):
    """A non-volatile literature species has no vapour branch at all: asking for one is a programming error of the
    caller, which must exclude it from the vapour phase (core/mezclas.py) instead of evaluating an invented Psat."""


@dataclass(frozen=True)
class Especie:
    cas: str
    nombre: str
    M: float                # kg/mol
    vL: float               # m3/mol
    fuente_vL: str
    psat_forma: str         # 'WagnerPoling' | 'WagnerMcGarry'
    psat: tuple             # (A, B, C, D, Tc, Pc)
    T_psat: tuple           # (Tmin, Tmax) de la correlacion
    cp: tuple               # (a0..a4) con cp/R = sum a_k T^k
    T_cp: tuple
    # Liquid-only species only (None otherwise, and then absent from the fingerprint):
    cp_L: tuple = None      # (c0..c4) with cp_L [J/(mol K)] = sum c_k T^k
    T_cp_L: tuple = None
    fuente_cp_L: str = None
    # Literature-record, non-volatile species only (None otherwise, and then absent from the fingerprint):
    no_volatil: str = None  # the declared reason it has no vapour pressure
    anclaje: str = None     # the declared h, s reference of its pure liquid
    h_L0: float = None      # J/mol at (T0, P0), from that reference
    s_L0: float = None      # J/(mol K) at (T0, P0), from that reference
    T_vL: tuple = None      # domain of the v_L record
    fuente_registro: tuple = None   # ((id, fuente), ...) of every literature datum, including those not used here

    @property
    def Tc(self):
        if self.no_volatil is not None:
            raise SinFaseVapor(f"{self.cas} ({self.nombre}) has no critical point in this engine: {self.no_volatil}")
        return self.psat[4]

    @property
    def T_rango(self):
        """Rango donde el liquido puro esta definido en este paquete."""
        if self.no_volatil is not None:
            # Intersection of the domains of the literature data actually used: cp_L and v_L. There is no Psat and
            # no 0.9 Tc to bound, and the band of each datum is the band of the species.
            return max(self.T_cp_L[0], self.T_vL[0]), min(self.T_cp_L[1], self.T_vL[1])
        lo, hi = max(self.T_psat[0], self.T_cp[0]), min(self.T_psat[1], self.T_cp[1], 0.9 * self.Tc)
        if self.cp_L is not None:
            lo, hi = max(lo, self.T_cp_L[0]), min(hi, self.T_cp_L[1])
        return lo, hi

    def _sin_vapor(self, que):
        raise SinFaseVapor(f"{que} of {self.cas} ({self.nombre}) does not exist in this engine: {self.no_volatil}")

    # --- presion de vapor ---------------------------------------------------
    def _lnPr(self, T):
        A, B, C, D, Tc, Pc = self.psat
        tau = 1.0 - T / Tc
        if self.psat_forma == "WagnerPoling":
            num = A * tau + B * tau ** 1.5 + C * tau ** 2.5 + D * tau ** 5
            dnum = -(A + 1.5 * B * tau ** 0.5 + 2.5 * C * tau ** 1.5 + 5 * D * tau ** 4) / Tc
        else:
            num = A * tau + B * tau ** 1.5 + C * tau ** 3 + D * tau ** 6
            dnum = -(A + 1.5 * B * tau ** 0.5 + 3 * C * tau ** 2 + 6 * D * tau ** 5) / Tc
        # ln(P/Pc) = num * Tc / T
        return num * Tc / T, dnum * Tc / T - num * Tc / T ** 2

    def Psat(self, T):
        if self.no_volatil is not None:
            self._sin_vapor("The vapour pressure")
        return self.psat[5] * math.exp(self._lnPr(T)[0])

    def dlnPsat_dT(self, T):
        if self.no_volatil is not None:
            self._sin_vapor("The slope of the vapour pressure")
        return self._lnPr(T)[1]

    # --- gas ideal ---------------------------------------------------------
    def cp_ig(self, T):
        if getattr(self, "no_volatil", None) is not None:   # borrowed by DissolvedGas
            self._sin_vapor("The ideal-gas heat capacity")
        return R * sum(a * T ** k for k, a in enumerate(self.cp))

    def h_ig(self, T):
        if getattr(self, "no_volatil", None) is not None:   # borrowed by DissolvedGas
            self._sin_vapor("The ideal-gas enthalpy")
        return R * sum(a * (T ** (k + 1) - T0 ** (k + 1)) / (k + 1) for k, a in enumerate(self.cp))

    def s_ig0(self, T):
        """s del gas ideal puro a (T, P0)."""
        if getattr(self, "no_volatil", None) is not None:   # borrowed by DissolvedGas
            self._sin_vapor("The ideal-gas entropy")
        a = self.cp
        return R * (a[0] * math.log(T / T0) + sum(a[k] * (T ** k - T0 ** k) / k for k in range(1, len(a))))

    def g_ig0(self, T):
        return self.h_ig(T) - T * self.s_ig0(T)

    # --- liquido puro --------------------------------------------------------
    def g_L(self, T, P):
        if self.cp_L is not None:
            return self.h_L(T, P) - T * self.s_L(T, P)
        Ps = self.Psat(T)
        return self.g_ig0(T) + R * T * math.log(Ps / P0) + self.vL * (P - Ps)

    def s_L(self, T, P):
        if self.cp_L is not None:
            c = self.cp_L
            s0 = self.s_L0 if self.no_volatil is not None else self._s_L_psat(T0, P0)
            return s0 + c[0] * math.log(T / T0) + sum(c[k] * (T ** k - T0 ** k) / k for k in range(1, len(c)))
        return self._s_L_psat(T, P)

    def h_L(self, T, P):
        if self.cp_L is not None:
            c = self.cp_L
            h0 = self.h_L0 if self.no_volatil is not None else self._h_L_psat(T0, P0)
            return h0 + sum(c[k] * (T ** (k + 1) - T0 ** (k + 1)) / (k + 1) for k in range(len(c))) + self.vL * (P - P0)
        return self._h_L_psat(T, P)

    def cp_liquido(self, T):
        """Tabulated liquid cp [J/(mol K)] of a liquid-only species; None for the Psat route."""
        return None if self.cp_L is None else sum(c * T ** k for k, c in enumerate(self.cp_L))

    def _s_L_psat(self, T, P):
        Ps, dl = self.Psat(T), self.dlnPsat_dT(T)
        return self.s_ig0(T) - R * math.log(Ps / P0) - R * T * dl + self.vL * Ps * dl

    def _h_L_psat(self, T, P):
        Ps, dl = self.Psat(T), self.dlnPsat_dT(T)
        return self.h_ig(T) - R * T * T * dl + self.vL * (P - Ps) + T * self.vL * Ps * dl


# F0 (arranque concurrente): las tablas de chemicals/thermo se cargan perezosamente en variables globales y
# sus cargadores NO son seguros entre hilos (dos peticiones simultaneas en frio dejaban tablas a medio construir:
# "PiecewiseHeatCapacity ... append", "KeyError: 'ChemSep NRTL'"). Todo acceso de este proyecto a datos
# externos con carga perezosa pasa por este cerrojo reentrante. No cambia ningun valor.
import threading

CARGA_DATOS = threading.RLock()


@lru_cache(maxsize=None)
def especie(cas):
    with CARGA_DATOS:
        return _especie(cas)


def _especie(cas):
    if _vista(cas) is None:
        raise KeyError(cas)
    if cas in _ESPECIES_LITERATURA:
        return _especie_literatura(_ESPECIES_LITERATURA[cas])
    nombre, tabla, vL, metodo, M = _vista(cas)
    if tabla == "WagnerPoling":
        r = _vp.Psat_data_WagnerPoling.loc[cas]
        T_psat = (float(r.Tmin), float(r.Tmax))
    else:
        r = _vp.Psat_data_WagnerMcGarry.loc[cas]
        T_psat = (float(r.Tmin), float(r.Tc))
    c = _hc.Cp_data_Poling.loc[cas]
    liquido = {}
    if cas in _ESPECIES_SOLO_LIQUIDO:
        p = _hc.Cp_data_Perry_Table_153_100.loc[cas]       # DIPPR 100, J/(kmol K)
        liquido = dict(cp_L=tuple(float(p[k]) * 1e-3 for k in ("A", "B", "C", "D", "E")), T_cp_L=(float(p.Tmin), float(p.Tmax)),
                       fuente_cp_L="Perry 8th ed. table 2-153, DIPPR equation 100 (chemicals Cp_data_Perry_Table_153_100)")
    return Especie(cas=cas, nombre=nombre, M=M, vL=vL, fuente_vL=f"thermo VolumeLiquid {metodo} a 298.15 K",
                   psat_forma=tabla, psat=(float(r.A), float(r.B), float(r.C), float(r.D), float(r.Tc), float(r.Pc)),
                   T_psat=T_psat, cp=tuple(float(c[k]) for k in ("a0", "a1", "a2", "a3", "a4")),
                   T_cp=(float(c.Tmin), float(c.Tmax)), **liquido)


def _especie_literatura(r):
    """Especie built from the literature records of core/catalogo (F8b). Every datum keeps its source and its own
    temperature domain; the pure liquid is anchored where the record declares, because the species has no
    ideal-gas state in these tables and therefore no Psat route."""
    h0, s0 = 0.0, 0.0                   # the declared convention of RegistroLiteratura.anclaje
    fuentes = ((("volumen_liquido", r.vL.fuente), ("cp_liquido", r.cp_L.fuente), ("anclaje_liquido", r.anclaje),
                ("no_volatilidad", r.no_volatil), ("masa_molar", r.fuente_M))
               + tuple((k, d.fuente) for k, d in r.otros_datos))
    return Especie(cas=r.cas, nombre=r.nombre, M=r.M, vL=r.vL.coeficientes[0],
                   fuente_vL=r.vL.fuente, psat_forma=None, psat=None, T_psat=None, cp=None, T_cp=None,
                   cp_L=tuple(r.cp_L.coeficientes), T_cp_L=tuple(r.cp_L.T), fuente_cp_L=r.cp_L.fuente,
                   no_volatil=r.no_volatil, anclaje=r.anclaje, h_L0=h0, s_L0=s0, T_vL=tuple(r.vL.T),
                   fuente_registro=fuentes)


def especies_literatura():
    return list(_ESPECIES_LITERATURA)


def especies_disponibles():
    return list(_ESPECIES)


def especies_solo_liquido():
    return list(_ESPECIES_SOLO_LIQUIDO)


@lru_cache(maxsize=None)
def _faltantes_puros(cas):
    if _vista(cas) is None:
        return (("registro", "sustancia no registrada"),)
    if cas in _ESPECIES_LITERATURA:
        return _faltantes_literatura(_ESPECIES_LITERATURA[cas])
    nombre, tabla, vL, metodo, M = _vista(cas)
    sal = []
    if not (M > 0):
        sal.append(("masa_molar", "masa molar no positiva en el registro"))
    if not (vL > 0):
        sal.append(("volumen_liquido", "v_L no positivo en el registro"))
    with CARGA_DATOS:
        t = _vp.Psat_data_WagnerPoling if tabla == "WagnerPoling" else _vp.Psat_data_WagnerMcGarry
        if cas not in t.index:
            sal.append(("presion_vapor", f"sin coeficientes en la tabla {tabla} de chemicals"))
        if cas not in _hc.Cp_data_Poling.index:
            sal.append(("cp_gas_ideal", "sin polinomio en la tabla de Poling (chemicals)"))
    return tuple(sal)


def _faltantes_literatura(r):
    """What a literature-record species is missing, by the SAME rule and in the same shape: the data it declares
    instead of Psat and the ideal-gas cp (core/catalogo.DATOS_PUROS_LITERATURA), each with its source and its own
    temperature domain, plus the declared reason it has no vapour pressure."""
    sal = []
    if not (r.M > 0):
        sal.append(("masa_molar", "masa molar no positiva en el registro"))
    for dato, d, positivo in (("volumen_liquido", r.vL, True), ("cp_liquido", r.cp_L, True)):
        if not d.coeficientes or not isinstance(d.fuente, str) or not d.fuente.strip():
            sal.append((dato, "registro de literatura sin coeficientes o sin fuente"))
            continue
        lo, hi = d.T
        if not 0 < lo <= hi:
            sal.append((dato, f"dominio de temperatura invalido [{lo}, {hi}] K"))
            continue
        if positivo and min(d.valor(lo + (hi - lo) * k / 20) for k in range(21)) <= 0:
            sal.append((dato, f"no positivo dentro de su dominio [{lo}, {hi}] K"))
    if not isinstance(r.anclaje, str) or not r.anclaje.strip():
        sal.append(("anclaje_liquido", "sin referencia declarada de h y s del liquido puro"))
    if not isinstance(r.no_volatil, str) or not r.no_volatil.strip():
        sal.append(("no_volatilidad", "sin motivo declarado de que no tenga presion de vapor"))
    return tuple(sal)


def datos_puros_faltantes(cas):
    """[(dato, motivo)] de los datos puros que faltan para construir Especie(cas); vacio si estan todos."""
    return list(_faltantes_puros(cas))


def fuentes_literatura(cas):
    """((dato, fuente), ...) of every literature record of a non-volatile species, the ones the phase model does
    not use included. Empty for a species of the fixed tables."""
    e = especie(cas)
    return list(e.fuente_registro or ())


def fuente_psat(e):
    if e.no_volatil is not None:
        raise SinFaseVapor(f"{e.cas} ({e.nombre}) has no vapour pressure: {e.no_volatil}")
    return ("Wagner, Poling et al., The Properties of Gases and Liquids, 5a ed." if e.psat_forma == "WagnerPoling"
            else "Wagner, McGarry, Ind. Eng. Chem. Process Des. Dev. 22 (1983) 313")
