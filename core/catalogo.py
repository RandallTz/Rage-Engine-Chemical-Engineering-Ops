"""
Registro unico de sustancias del motor y regla unica de admision por paquete (F2.1, docs/engine/multiphysics-roadmap.md).

Separa tres cosas que antes estaban mezcladas en una lista fija:
  1. IDENTIDAD de la sustancia (CAS, nombre, masa molar con su fuente): `REGISTRO`, inmutable.
  2. DATOS PUROS que necesita un paquete de mezcla (Psat, cp de gas ideal, v_L): se cargan de las tablas
     fijadas de `chemicals` en core/mezclas_datos.especie(); aqui solo se declara de donde salen.
  3. REQUISITOS de cada paquete: por especie (datos puros, asignacion de grupos UNIFAC, pertenencia al par
     ajustado NRTL-LLE, formulacion IAPWS-95) y por par o grupo (NRTL, interacciones UNIFAC), que siguen
     comprobandose al construir el modelo de liquido.

Una sustancia registrada NO queda admitida en todos los paquetes: `faltantes(liquido, cas)` lista lo que le falta
a esa especie para un paquete, y es la MISMA regla para el limite puro y para las mezclas (cierra F9-R3: con la
tabla ELL el metanol puro se evaluaba aunque las capacidades lo excluian). Incorporar una sustancia es anadir un
RegistroSustancia con sus fuentes; si alguna tabla no la tiene, `faltantes` lo dice por propiedad.
"""

from dataclasses import dataclass
from types import MappingProxyType

REVISION = 1


@dataclass(frozen=True)
class RegistroSustancia:
    cas: str
    nombre: str
    M: float                # kg/mol
    fuente_M: str
    psat_tabla: str         # 'WagnerPoling' | 'WagnerMcGarry' (tablas de chemicals.vapor_pressure)
    vL: float               # m3/mol a 298.15 K
    metodo_vL: str          # metodo de thermo.VolumeLiquid con que se obtuvo v_L


_M = "thermo (IUPAC)"
_REGISTROS = (
    RegistroSustancia("7732-18-5", "agua", 18.01528e-3, _M, "WagnerMcGarry", 1.8068323953085667e-05, "HEOS_FIT"),
    RegistroSustancia("64-17-5", "etanol", 46.06844e-3, _M, "WagnerPoling", 5.8673800832977466e-05, "HEOS_FIT"),
    RegistroSustancia("71-43-2", "benceno", 78.11184e-3, _M, "WagnerPoling", 8.939778918663944e-05, "HEOS_FIT"),
    RegistroSustancia("108-88-3", "tolueno", 92.13842e-3, _M, "WagnerPoling", 1.0684707573950031e-04, "HEOS_FIT"),
    RegistroSustancia("71-36-3", "1-butanol", 74.1216e-3, _M, "WagnerPoling", 9.218214721157879e-05, "DIPPR_PERRY_8E"),
    RegistroSustancia("141-78-6", "acetato de etilo", 88.10512e-3, _M, "WagnerMcGarry", 9.858272672498358e-05,
                      "DIPPR_PERRY_8E"),
    RegistroSustancia("67-56-1", "metanol", 32.04186e-3, _M, "WagnerPoling", 4.0747926182915573e-05, "HEOS_FIT"),
    # F2.6 (16/10/2026): incorporada solo por registro, con las mismas tablas (chemicals 1.5.2, thermo 0.6.1) y el
    # mismo metodo de v_L que la mayoria; contraste en docs/engine/property-catalog.md
    RegistroSustancia("67-64-1", "acetona", 58.07914e-3, _M, "WagnerPoling", 7.401429647338668e-05, "HEOS_FIT"),
)
# Los v_L son valores FIJADOS al registrar (no se recalculan al arrancar): una nueva version de thermo puede dar
# otro decimal (agua HEOS_FIT hoy 1.80686e-5 frente a 1.80683e-5 registrado) y cambiarlo alteraria las huellas.
REGISTRO = MappingProxyType({r.cas: r for r in _REGISTROS})

# Liquid-only species (user decision dec-f5-acetic-liquid-only, 30 October 2026). Their pure liquid data are sourced
# like the rest, but the packages' ideal vapour is invalid for them (acetic acid dimerises in the vapour), so they are
# NOT part of REGISTRO, the published catalog or any vapour-liquid route. Only a system built explicitly as
# liquid-only (`core.mezclas.Sistema(..., solo_liquido=True)`) admits them, and it rejects every vapour evaluation.
# Acetic acid, checked on 30 October 2026 (chemicals 1.5.2, thermo 0.6.1): Psat (Wagner, Poling) 298.15 K 2076 Pa vs
# NIST Antoine 2114 Pa and 391.1 K 101516 vs 101609 Pa; cp_ig(298) 63.35 vs CRC 63.4 J/(mol K); v_L DIPPR (Perry 8th
# ed.) gives 1.042 vs 1.0446 g/cm3 at 298.15 K; UNIFAC groups CH3 + COOH (DDBST) in the original and Dortmund tables.
# Liquid formation data for the liquid anchor of core/reactions/chemical_equilibrium.py come from chemicals.reaction:
# Hfl -483.58 kJ/mol (ATcT; CRC -484.3) and S0l 159.8 J/(mol K) (CRC).
SOLO_LIQUIDO_MOTIVO = {
    "64-19-7": "Acetic acid dimerises in the vapour; the packages' ideal vapour misplaces its pure-liquid Gibbs "
               "energy by about 4.9 kJ/mol (F5-T1), so it is admitted only in liquid-only systems.",
}
REGISTRO_SOLO_LIQUIDO = MappingProxyType({r.cas: r for r in (
    RegistroSustancia("64-19-7", "acetic acid", 60.05196e-3, _M, "WagnerPoling", 5.763136122033062e-05,
                      "DIPPR_PERRY_8E"),
)})

# ------------------------------------------------------------------------------------------------------------------
# F8b (31 December 2026) - Literature-record species: pure data written HERE, not read from the `chemicals` tables.
#
# A sugar, an acid or a biomolecule is absent from the Wagner and Poling tables, so the route of REGISTRO cannot
# build its potential at all: without an ideal-gas cp polynomial there is no g_ig0, and without g_ig0 there is no
# pure liquid through Psat. `mezclas_datos.datos_puros_faltantes` therefore rejects it property by property. This
# second route carries the pure data as LITERATURE RECORDS of this repository, each datum with its own source
# string and its own temperature domain, and declares the species NON-VOLATILE: it has no vapour pressure in this
# engine, so it never enters a vapour phase, while the system KEEPS its vapour for the other species (the
# structural exclusion of core/mezclas.py). Admission stays the SAME single rule, `faltantes`, which reports per
# property what a package misses; a literature species is in neither REGISTRO (the published vapour-liquid
# catalog) nor REGISTRO_SOLO_LIQUIDO, so no existing catalog, capability or fingerprint changes.
#
# Which data a literature species declares, instead of Psat and the ideal-gas cp: DATOS_PUROS_LITERATURA.
# ------------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class DatoLiteratura:
    """One pure datum taken from the literature: its coefficients in SI, its own temperature domain and its source.

    `coeficientes` are those of sum_k c_k T^k, so a single measured value is the one-element tuple (value,). The
    domain is the datum's OWN range of validity, not the package's: the system's temperature range is the
    intersection of the domains of every datum it uses (core/mezclas_datos.Especie.T_rango)."""
    coeficientes: tuple
    unidad: str
    T: tuple                    # (Tmin, Tmax) in K, the range the datum itself holds in
    fuente: str
    nota: str = ""

    def valor(self, T):
        return sum(c * T ** k for k, c in enumerate(self.coeficientes))


@dataclass(frozen=True)
class RegistroLiteratura:
    """A species whose pure data are literature records. `no_volatil` is the declared reason it has no vapour
    pressure (non-empty: the declaration is what admits it beside volatile species), and `anclaje` is the declared
    h and s reference of its pure liquid, which cannot be the pure ideal gas at (T0, P0) because the species has
    no ideal-gas state in these tables. `otros_datos` are literature data the phase model does NOT use, kept here
    with their sources for the consumers that need them (formation data for core/reactions)."""
    cas: str
    nombre: str
    M: float                    # kg/mol
    fuente_M: str
    vL: DatoLiteratura          # m3/mol
    cp_L: DatoLiteratura        # J/(mol K)
    no_volatil: str
    anclaje: str
    otros_datos: tuple = ()     # ((id, DatoLiteratura), ...)


_ANCLAJE_LIQUIDO_PROPIO = (
    "The pure liquid of this species is its own reference: h_L = 0 and s_L = 0 at T0 = 298.15 K, P0 = 1e5 Pa. The "
    "reference of the other species, the pure ideal gas at (T0, P0), does not exist for it (no ideal-gas cp), and "
    "the engine's h and s are already per species, so this changes no mixture property that is a difference within "
    "one species. It does NOT give an absolute enthalpy: a reaction that consumes or produces the species needs the "
    "formation data of `otros_datos`, which core/reactions anchors separately.")

_GOLDBERG = ("Goldberg and Tewari, J. Phys. Chem. Ref. Data 18 (1989) 809")
_REGISTROS_LITERATURA = (
    RegistroLiteratura(
        cas="50-99-7", nombre="D-glucose", M=180.15588e-3, fuente_M=_M,
        vL=DatoLiteratura(
            coeficientes=(112.0e-6,), unidad="m3/mol", T=(293.15, 313.15),
            fuente=f"{_GOLDBERG}, table 5: partial molar volume of D-glucose(aq) at infinite dilution, "
                   "112.0 +- 0.1 cm3/mol at 298.15 K",
            nota="Of the AQUEOUS species at infinite dilution, used here as the molar volume of the pure liquid: "
                 "it is the volume the solute actually adds to the solution, which is what the incompressible "
                 "liquid of this package needs. Independent check: 111.99 +- 0.10 cm3/mol (Tewari, Goldberg and "
                 "Kishore 1993). The domain is a band around the single measured temperature, not a correlation."),
        cp_L=DatoLiteratura(
            coeficientes=(336.3,), unidad="J/(mol K)", T=(293.15, 313.15),
            fuente=f"{_GOLDBERG}, table 15: C0p of D-glucose(ao), 336.3 +- 6.5 J/(mol K) at 298.15 K",
            nota="Standard-state partial molar heat capacity of the aqueous species, taken as constant over the "
                 "band around 298.15 K. Independent check: apparent molar C0p 345 +- 4 J/(mol K) over 0.20 to "
                 "1.54 mol/kg (Tewari, Goldberg and Kishore 1993), 2.6 % higher."),
        no_volatil=(
            "D-glucose has no vapour pressure in this engine. It is in none of the four fixed tables (Wagner "
            "Poling, Wagner McGarry, Poling ideal-gas cp, Perry liquid cp), so there is no ideal-gas state to "
            "build a Psat route on; it decomposes near 420 K instead of boiling, so it has no critical point for "
            "the Wagner form; and its measured sublimation line (Oja and Suuberg 1999, about 395 to 406 K) would "
            "have to be extrapolated some 90 K below its data to reach fermentation temperature, where it gives a "
            "mole fraction of order 1e-17. The decision and its evidence are in the roadmap, F8b."),
        anclaje=_ANCLAJE_LIQUIDO_PROPIO,
        otros_datos=(
            ("entalpia_formacion", DatoLiteratura(
                coeficientes=(-1262.194e3,), unidad="J/mol", T=(298.15, 298.15),
                fuente=f"{_GOLDBERG}, table 15: standard formation enthalpy of D-glucose(ao), "
                       "-1262.194 +- 0.88 kJ/mol at 298.15 K",
                nota="Not used by the phase model: it is the reaction anchor of core/reactions, which reads it "
                     "through catalogo.formacion_acuosa. Tabulated on the aqueous (ao) standard state of "
                     "ESTADO_REFERENCIA_ACUOSO, converted there to the mole-fraction standard state of the "
                     "packages (roadmap F8c).")),
            ("entropia_estandar", DatoLiteratura(
                coeficientes=(271.525,), unidad="J/(mol K)", T=(298.15, 298.15),
                fuente=f"{_GOLDBERG}, table 15: S0 of D-glucose(ao), 271.525 +- 5.6 J/(mol K) at 298.15 K",
                nota="Not used by the phase model; see entalpia_formacion. The conversion to the mole-fraction "
                     "standard state changes this entropy and not that enthalpy.")),
        )),
)
REGISTRO_LITERATURA = MappingProxyType({r.cas: r for r in _REGISTROS_LITERATURA})

# What a literature-record species declares INSTEAD of presion_vapor and cp_gas_ideal (which it does not have).
DATOS_PUROS_LITERATURA = (
    ("masa_molar", "masa molar", "kg/mol"),
    ("volumen_liquido", "volumen molar del liquido (incompresible)", "m3/mol"),
    ("cp_liquido", "capacidad calorifica del liquido", "J/(mol K)"),
    ("anclaje_liquido", "referencia declarada de h y s del liquido puro", "-"),
    ("no_volatilidad", "motivo declarado de que no tenga presion de vapor", "-"),
)


def no_volatil(cas):
    """The declared reason species `cas` has no vapour pressure, or None if it has one."""
    r = REGISTRO_LITERATURA.get(cas)
    return r.no_volatil if r is not None else None


# F8c (31 December 2026) - FORMATION REFERENCE OF AN AQUEOUS SOLUTE.
#
# The formation data of an aqueous species are tabulated on the standard state `(ao)`: the hypothetical solution
# of molality m0 = 1 mol/kg of SOLVENT WATER in which the solute behaves as at infinite dilution. The packages of
# this engine write every potential on mole fractions, mu_i = mu_i^0(T, P) + R T ln(x_i gamma_i), so a tabulated
# (ao) datum cannot be used as it stands: the two standard states differ by the conversion between molality and
# mole fraction. At infinite dilution in water, x = m M_w / (1 + m M_w) -> m M_w, so
#
#     mu^0_x = mu^0_m - R T ln(M_w m0),   M_w m0 = 0.01801528,   ln(M_w m0) = -4.0165350
#
# which is a pure Gibbs-energy shift of +R T * 4.0165350: the ENTHALPY is unchanged and the ENTROPY drops by
# R * 4.0165350 = 33.39533 J/(mol K). That is the whole content of `referencia_molal_a_fraccion` below.
#
# DECLARED LIMIT. m0 is a molality in kilograms of WATER, while the mole fraction of the package is over the whole
# liquid, water and ethanol together. The conversion above is therefore exact for the solute at infinite dilution
# in pure water and approximate for a solvent that also holds ethanol: at the 10 % w/w ethanol of a finished mash
# the mean molar mass of the solvent is 19.183 g/mol, 1.0648 times water's 18.01528, so the shift is in error by
# R T ln(1.0648) = 0.06279 R T, 0.1592 kJ/mol at 305 K. (An earlier revision of this note said 1.15 and
# 0.35 kJ/mol; that ratio was not computed from the two molar masses. The repair is recorded in the roadmap,
# F8c finding L1.) The roadmap (F8c) records this with the reaction it affects.
ESTADO_REFERENCIA_ACUOSO = (
    "Tabulated on the aqueous standard state (ao): m0 = 1 mol/kg of solvent water, solute behaving as at infinite "
    "dilution. Converted to the mole-fraction standard state of this engine by mu^0_x = mu^0_m - R T ln(M_w m0), "
    "which keeps the formation enthalpy and lowers the standard entropy by R ln(1/(M_w m0)) = 33.39533 J/(mol K). "
    "Exact for pure water; at 10 % w/w ethanol the solvent's mean molar mass is 19.183 g/mol, 1.0648 times "
    "water's, so the shift is 0.1592 kJ/mol out at 305 K (roadmap F8c).")
MOLALIDAD_REFERENCIA = 1.0          # mol/kg of solvent water, the (ao) standard state
M_AGUA_REFERENCIA = 18.01528e-3     # kg/mol (chemicals.identifiers.MW), the solvent of that standard state


def referencia_molal_a_fraccion(Hf, S0):
    """(Hf, S0) of an aqueous (ao) datum on the mole-fraction standard state of the mixture packages.

    The enthalpy is unchanged; the entropy loses R ln(1/(M_w m0)). See ESTADO_REFERENCIA_ACUOSO."""
    import math
    from core.mezclas_datos import R
    return float(Hf), float(S0) + R * math.log(M_AGUA_REFERENCIA * MOLALIDAD_REFERENCIA)


def formacion_acuosa(cas):
    """(Hf [J/mol], S0 [J/(mol K)], provenance) of a literature-record species on the MOLE-FRACTION standard
    state, or None when the record carries no formation data. The tabulated (ao) values and their sources are in
    the provenance, beside the conversion that was applied."""
    r = REGISTRO_LITERATURA.get(cas)
    if r is None:
        return None
    otros = dict(r.otros_datos)
    if "entalpia_formacion" not in otros or "entropia_estandar" not in otros:
        return None
    h, s = otros["entalpia_formacion"], otros["entropia_estandar"]
    Hf, S0 = referencia_molal_a_fraccion(h.valor(T0_REFERENCIA), s.valor(T0_REFERENCIA))
    return Hf, S0, {"Hf": h.fuente, "S0": s.fuente, "state": ESTADO_REFERENCIA_ACUOSO,
                    "tabulated": {"Hf": h.valor(T0_REFERENCIA), "S0": s.valor(T0_REFERENCIA),
                                  "m0": MOLALIDAD_REFERENCIA, "solvent": "water"},
                    "anchor": "aqueous-solute"}


T0_REFERENCIA = 298.15          # K, the temperature the formation data above are tabulated at


# F8e repair R5 (1 January 2027) - HOW CONCENTRATED THE IDEAL SOLUTE MAY BE, AND WHY.
#
# WHAT THE LIMIT IS FOR. The package treats a dissolved non-volatile solute as IDEAL in mole fraction, so the
# quantity that decides how far it may be trusted is the ACTIVITY, not whichever datum happens to have the
# narrowest measured range. The F8c version got this wrong: it took the 1.54 mol/kg of the apparent molar heat
# capacity (Tewari, Goldberg and Kishore 1993) as the limit of the whole record, which refused a 25 % w/w mash
# - inside the fermenter scope - and gave a reason that has nothing to do with the assumption being made. The
# second independent review said so, and it is right.
#
# THE MEASURED ACTIVITY. Goldberg and Tewari 1989, table 6, fit the isopiestic data of Stokes and Robinson and
# others to 10 mol/kg; `tests/test_literature_species.py` derives the water activity from those parameters,
# independently of this code, and compares it with the ideal-solution activity this package gives. The relative
# error of the ideal assumption, derived here from that fit and verified against it:
#
#     % w/w    mol/kg     measured a_w    ideal a_w    relative error
#       10     0.6167       0.988758       0.989011       0.0256 %
#       15     0.9795       0.981933       0.982659       0.0739 %
#       20     1.3877       0.974002       0.975610       0.1651 %
#       25     1.8502       0.964672       0.967742       0.3183 %
#       30     2.3789       0.953609       0.958905       0.5554 %
#       35     2.9889       0.940452       0.948906       0.8989 %
#       40     3.7005       0.924874       0.937501       1.3653 %
#       50     5.5507       0.885672       0.909092       2.6444 %
#
# THE LIMIT IS 30 % w/w = 2.3789 mol/kg OF SOLVENT WATER, where the ideal assumption is still good to 0.56 %
# against the measurement, which is the size this repository already declares for it. The fit reaches 10 mol/kg
# (64.3 % w/w) and the error there is not measured by anything here, so the cut is where the declared size
# stops being small, not where the source stops: at 50 % w/w the ideal activity is 2.6 % out, which no part of
# this engine's scope tolerates. The whole 15-25 % w/w band of the fermenter is inside the limit, as it was
# meant to be.
#
# WHAT IS AN EXTRAPOLATION INSIDE THE LIMIT, AND RECORDED RATHER THAN REFUSED. Above 1.54 mol/kg (21.7 % w/w)
# the apparent molar heat capacity is an extrapolation of its own source's range, so h and s of the solute carry
# that extrapolation between 1.54 and 2.3789 mol/kg. It is declared in LIMITE_EXTRAPOLACION and is not refused,
# because cp enters the enthalpy and the entropy and not the activity, which is the assumption this package
# rests on. The partial molar volume and the formation data are at infinite dilution with no upper
# concentration at all.
#
# The limit is a molality in water, not a mole fraction, because that is the variable both sources report; the
# package computes m = x_solute / (x_water * M_w) from the liquid it is given.
LIMITE_MOLAL = MappingProxyType({
    "50-99-7": (2.3789, "Goldberg and Tewari, J. Phys. Chem. Ref. Data 18 (1989) 809, table 6: their excess-"
                        "Gibbs fit of the isopiestic data reaches 10 mol/kg, and against it the ideal-solution "
                        "water activity this package gives is 0.56 % out at 2.3789 mol/kg (30 % w/w), 1.37 % at "
                        "3.70 and 2.64 % at 5.55. 2.3789 mol/kg is where the declared size of the ideal "
                        "assumption stops being small."),
})
# Declared, not refused: a datum of the record whose own source was measured over a narrower range than
# LIMITE_MOLAL, with the quantities it affects.
LIMITE_EXTRAPOLACION = MappingProxyType({
    "50-99-7": ((1.54, "cp_L, and through it h_L and s_L"),
                ("Tewari, Goldberg and Kishore 1993, apparent molar C0p of D-glucose(aq) over 0.20 to "
                 "1.54 mol/kg. Above that molality the heat capacity of the aqueous solute is an "
                 "extrapolation; the activity, which is what the ideal-solute assumption is about, is bounded "
                 "by LIMITE_MOLAL instead.")),
})


def limite_extrapolacion(cas):
    """((molality, what it affects), source) above which a datum of the record is an extrapolation but the
    species is still accepted, or None. See LIMITE_EXTRAPOLACION."""
    return LIMITE_EXTRAPOLACION.get(cas)


def limite_molal(cas):
    """(molality [mol/kg of water], source) above which the literature record of `cas` is an extrapolation, or
    None when the species declares no such limit. See LIMITE_MOLAL."""
    return LIMITE_MOLAL.get(cas)


# Datos puros que necesita un paquete de mezcla, por especie (id, magnitud, unidad SI)
DATOS_PUROS_MEZCLA = (
    ("masa_molar", "masa molar", "kg/mol"),
    ("presion_vapor", "presion de vapor (correlacion de Wagner)", "Pa"),
    ("cp_gas_ideal", "capacidad calorifica del gas ideal (polinomio de Poling)", "J/(mol K)"),
    ("volumen_liquido", "volumen molar del liquido a 298.15 K (incompresible)", "m3/mol"),
)
CAS_AGUA = "7732-18-5"


def registrada(cas):
    return cas in REGISTRO


def sustancias():
    return list(REGISTRO)


def _falta(cas, dato, codigo, mensaje):
    return {"cas": cas, "dato": dato, "codigo": codigo, "mensaje": mensaje}


def faltantes(liquido, cas, paquete_id=None, solo_liquido=False):
    """Lo que le falta a la especie `cas` para un paquete cuyo liquido es `liquido` ('ideal', 'nrtl', 'nrtl_lle',
    'unifac_<variante>' o 'iapws95'). Lista vacia = admitida. Solo requisitos POR ESPECIE: los de pares o grupos
    (NRTL, interacciones UNIFAC) dependen del conjunto y se comprueban al construir el modelo.
    solo_liquido: the caller builds a liquid-only system (no vapour phase); only then are the species of
    REGISTRO_SOLO_LIQUIDO admitted. Otherwise they are reported as ESPECIE_SOLO_LIQUIDO.
    A species of REGISTRO_LITERATURA passes through this same rule: its per-species data are the literature
    records of DATOS_PUROS_LITERATURA instead of Psat and the ideal-gas cp (mezclas_datos.datos_puros_faltantes
    checks the record), and the per-package requirements below (UNIFAC group assignment, the NRTL-LLE pair)
    still apply unchanged. D-glucose therefore passes BOTH the ideal liquid and UNIFAC: the Dortmund and original
    tables do assign its groups (repair M1 of the F8c review, 1 January 2027 - an earlier revision of this
    docstring said UNIFAC refused it for want of groups, which `faltantes('unifac_dortmund', '50-99-7')` does
    not do). What a UNIFAC package does NOT give it is an activity coefficient of one, so its AQUEOUS formation
    record is not valid there; `core.reactions.chemical_equilibrium` refuses that combination, not this rule."""
    nombre = paquete_id or liquido
    if liquido == "iapws95":
        if cas != CAS_AGUA:
            return [_falta(cas, "formulacion_iapws95", "COMPONENTE_NO_SOPORTADO",
                           f"El paquete {nombre} solo describe el agua ({CAS_AGUA}).")]
        return []
    if liquido == "henry":
        from core.termodinamica.permanent_gases import GASES
        if cas in GASES:
            return []           # not a catalog species: its record is complete per (gas, solvent) pair
    if liquido == "solvent_solute":
        # F8c: solvents by an activity model, solutes by their own route. A species is a SOLUTE when it has a
        # Henry record (the dissolved gases) or a literature record (the non-volatile solutes); it is a SOLVENT
        # otherwise, and then it must meet the solvent model's own requirements, here UNIFAC Dortmund. The
        # ideal solute uses no group assignment, so it is admitted by the ideal-liquid requirements.
        from core.termodinamica.permanent_gases import SOLUTES
        if cas in SOLUTES:
            return []           # its record is complete per (solute, solvent) pair
        liquido = "ideal" if cas in REGISTRO_LITERATURA else "unifac_dortmund"
    if cas in REGISTRO_SOLO_LIQUIDO and not solo_liquido:
        return [_falta(cas, "fase_vapor", "ESPECIE_SOLO_LIQUIDO",
                       f"{cas} is admitted only in liquid-only systems of package {nombre}: "
                       f"{SOLO_LIQUIDO_MOTIVO[cas]} Vapour-liquid packages, flashes and L-V paths reject it.")]
    if cas not in REGISTRO and cas not in REGISTRO_SOLO_LIQUIDO and cas not in REGISTRO_LITERATURA:
        return [_falta(cas, "registro", "COMPONENTE_NO_SOPORTADO",
                       f"{cas} no esta en el registro de sustancias del motor: no hay datos de componente puro.")]
    from core import mezclas_datos
    sal = [_falta(cas, d, "DATO_PURO_AUSENTE", f"Falta {d} de {cas}: {m}")
           for d, m in mezclas_datos.datos_puros_faltantes(cas)]
    if liquido == "nrtl_lle":
        from core.mezclas import NRTL_LLE_AGUA_BUTANOL
        if cas not in NRTL_LLE_AGUA_BUTANOL["cas"]:
            sal.append(_falta(cas, "parametros_nrtl_lle", "PARAMETRO_AUSENTE",
                              f"El paquete {nombre} solo tiene parametros para agua y 1-butanol."))
    elif liquido.startswith("unifac_"):
        from core import unifac
        variante = liquido.split("_", 1)[1]
        try:
            unifac.asignacion(cas, variante)
        except unifac.FaltaDatoUNIFAC as x:
            sal.append(_falta(cas, f"asignacion_grupos_{variante}",
                              {"asignacion_ausente": "UNIFAC_ASIGNACION_AUSENTE",
                               "grupo_desconocido": "UNIFAC_GRUPO_DESCONOCIDO"}[x.detalle["tipo"]], x.mensaje))
    return sal


def requisitos(liquido):
    """Requisitos declarados de un paquete: por especie, por par y por grupo (semantica publicada)."""
    if liquido == "iapws95":
        return {"porEspecie": ["formulacion_iapws95"], "porPar": [], "porGrupo": []}
    especie = [d for d, _, _ in DATOS_PUROS_MEZCLA]
    par, grupo = [], []
    if liquido == "henry":
        par = ["henry_constant", "partial_molar_volume_infinite_dilution"]
    elif liquido == "solvent_solute":
        # the union of both routes: a solvent needs its UNIFAC assignment, a dissolved gas its Henry pair, and a
        # non-volatile solute the literature record of DATOS_PUROS_LITERATURA
        especie = especie + ["asignacion_grupos_dortmund", "anclaje_liquido", "no_volatilidad"]
        par = ["henry_constant", "partial_molar_volume_infinite_dilution"]
        grupo = ["interaccion_grupos_principales"]
    elif liquido == "nrtl":
        par = ["nrtl_bij_alphaij"]
    elif liquido == "nrtl_lle":
        especie.append("parametros_nrtl_lle")
    elif liquido.startswith("unifac_"):
        especie.append(f"asignacion_grupos_{liquido.split('_', 1)[1]}")
        grupo = ["interaccion_grupos_principales"]
    return {"porEspecie": especie, "porPar": par, "porGrupo": grupo}


# ----------------------------------------------------------------------------------------------------------------
# F2.4 · Sustitucion de datos puros (overrides)
#
# Solo se sustituyen ENTRADAS del potencial de cada especie en los paquetes de mezcla: v_L, los coeficientes de
# cp del gas ideal y los de Psat, cada uno con su fuente y su dominio. h, s, mu, cp del liquido y densidades se
# DERIVAN de esas entradas (core/mezclas_datos.Especie), asi que una sustitucion cambia el mismo potencial con
# todas sus derivadas, sin parchear una propiedad aislada de un estado. No se sustituyen: la masa molar
# (identidad de la sustancia: cambiarla altera los inventarios), las propiedades del estado ni nada de IAPWS-95.
# ----------------------------------------------------------------------------------------------------------------
SUSTITUIBLES = ("volumen_liquido", "cp_gas_ideal", "presion_vapor")
_UNIDADES_VL = {"m3/mol": 1.0, "cm3/mol": 1e-6, "L/mol": 1e-3}
_MOTIVO_NO = {
    "masa_molar": "la masa molar es identidad de la sustancia (convierte masa en cantidad): no se sustituye",
}


class SustitucionRechazada(Exception):
    def __init__(self, codigo, ruta, mensaje):
        super().__init__(mensaje)
        self.codigo, self.ruta, self.mensaje = codigo, ruta, mensaje


def _num(v, ruta, nombre):
    import math
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise SustitucionRechazada("SUSTITUCION_INVALIDA", ruta, f"{nombre}: se espera un numero finito.")
    return float(v)


def _fuente(d, ruta):
    f = d.get("fuente")
    if not isinstance(f, str) or not f.strip():
        raise SustitucionRechazada("SUSTITUCION_INVALIDA", f"{ruta}/fuente",
                                   "Toda sustitucion declara su fuente (texto no vacio).")
    return f.strip()


def _dominio(d, ruta):
    dom = d.get("dominio")
    if not isinstance(dom, dict) or not isinstance(dom.get("T"), list) or len(dom["T"]) != 2:
        raise SustitucionRechazada("SUSTITUCION_INVALIDA", f"{ruta}/dominio", "dominio: {T: [Tmin, Tmax]} en K.")
    lo, hi = (_num(x, f"{ruta}/dominio/T", "T") for x in dom["T"])
    if not 0 < lo < hi:
        raise SustitucionRechazada("SUSTITUCION_INVALIDA", f"{ruta}/dominio/T", "Se requiere 0 < Tmin < Tmax.")
    return lo, hi


def _campos(d, ruta, admitidos):
    if not isinstance(d, dict):
        raise SustitucionRechazada("SUSTITUCION_INVALIDA", ruta, "Se espera un objeto.")
    extra = sorted(set(d) - set(admitidos))
    if extra:
        raise SustitucionRechazada("SUSTITUCION_INVALIDA", f"{ruta}/{extra[0]}", f"Campo «{extra[0]}» no admitido.")


def leer_sustituciones(obj, ruta, cas_validos):
    """Valida `datosPuros` de una peticion: {cas: {propiedad: {...}}}. Devuelve el diccionario canonico (SI) o
    lanza SustitucionRechazada con codigo, ruta y motivo. La comprobacion fisica (cp > 0, Psat creciente y por
    debajo de Pc en su dominio) se hace aqui; la coherencia con el potencial la da la construccion de Especie."""
    import math
    if obj is None:
        return {}
    if not isinstance(obj, dict):
        raise SustitucionRechazada("SUSTITUCION_INVALIDA", ruta, "datosPuros: objeto {cas: {propiedad: dato}}.")
    sal = {}
    for cas, props in obj.items():
        r = f"{ruta}/{cas}"
        if cas not in cas_validos:
            raise SustitucionRechazada("SUSTITUCION_INVALIDA", r,
                                       f"{cas} no es un componente de esta peticion con este paquete.")
        if not isinstance(props, dict) or not props:
            raise SustitucionRechazada("SUSTITUCION_INVALIDA", r, "Se espera {propiedad: dato} no vacio.")
        canon = {}
        for prop, d in props.items():
            rp = f"{r}/{prop}"
            if prop not in SUSTITUIBLES:
                raise SustitucionRechazada(
                    "SUSTITUCION_NO_ADMITIDA", rp,
                    _MOTIVO_NO.get(prop, f"«{prop}» no es un dato de entrada sustituible: las propiedades del estado "
                                         "(h, s, mu, cp del liquido, densidad) se derivan del potencial. "
                                         f"Sustituibles: {', '.join(SUSTITUIBLES)}."))
            if prop == "volumen_liquido":
                _campos(d, rp, ("valor", "unidad", "fuente"))
                if d.get("unidad") not in _UNIDADES_VL:
                    raise SustitucionRechazada("SUSTITUCION_INVALIDA", f"{rp}/unidad",
                                               f"Unidad de v_L: {', '.join(_UNIDADES_VL)}.")
                v = _num(d.get("valor"), f"{rp}/valor", "valor") * _UNIDADES_VL[d["unidad"]]
                if v <= 0:
                    raise SustitucionRechazada("SUSTITUCION_INVALIDA", f"{rp}/valor", "v_L debe ser positivo.")
                canon[prop] = {"valor": v, "unidad": "m3/mol", "fuente": _fuente(d, rp)}
            elif prop == "cp_gas_ideal":
                _campos(d, rp, ("coeficientes", "dominio", "fuente"))
                c = d.get("coeficientes")
                if not isinstance(c, dict) or set(c) != {"a0", "a1", "a2", "a3", "a4"}:
                    raise SustitucionRechazada("SUSTITUCION_INVALIDA", f"{rp}/coeficientes",
                                               "coeficientes {a0..a4} de cp/R = sum a_k T^k.")
                a = tuple(_num(c[f"a{k}"], f"{rp}/coeficientes/a{k}", f"a{k}") for k in range(5))
                lo, hi = _dominio(d, rp)
                for k in range(201):
                    T = lo + (hi - lo) * k / 200
                    if not sum(ak * T ** j for j, ak in enumerate(a)) > 0:
                        raise SustitucionRechazada("SUSTITUCION_INVALIDA", f"{rp}/coeficientes",
                                                   f"cp del gas ideal no positivo a {T:.6g} K dentro del dominio.")
                canon[prop] = {"coeficientes": a, "dominio": (lo, hi), "fuente": _fuente(d, rp)}
            else:
                _campos(d, rp, ("forma", "coeficientes", "dominio", "fuente"))
                if d.get("forma") not in ("WagnerPoling", "WagnerMcGarry"):
                    raise SustitucionRechazada("SUSTITUCION_INVALIDA", f"{rp}/forma",
                                               "forma: WagnerPoling o WagnerMcGarry.")
                c = d.get("coeficientes")
                if not isinstance(c, dict) or set(c) != {"A", "B", "C", "D", "Tc", "Pc"}:
                    raise SustitucionRechazada("SUSTITUCION_INVALIDA", f"{rp}/coeficientes",
                                               "coeficientes {A, B, C, D, Tc [K], Pc [Pa]}.")
                p = tuple(_num(c[k], f"{rp}/coeficientes/{k}", k) for k in ("A", "B", "C", "D", "Tc", "Pc"))
                lo, hi = _dominio(d, rp)
                if not (p[4] > 0 and p[5] > 0 and hi <= p[4]):
                    raise SustitucionRechazada("SUSTITUCION_INVALIDA", f"{rp}/coeficientes",
                                               "Se requiere Tc > 0, Pc > 0 y Tmax del dominio <= Tc.")
                ex = (2.5, 5) if d["forma"] == "WagnerPoling" else (3, 6)
                previo = -math.inf
                for k in range(201):
                    T = lo + (hi - lo) * k / 200
                    tau = 1 - T / p[4]
                    try:
                        lnP = (p[0] * tau + p[1] * tau ** 1.5 + p[2] * tau ** ex[0] + p[3] * tau ** ex[1]) * p[4] / T
                    except (OverflowError, ValueError):
                        lnP = math.nan
                    if not math.isfinite(lnP) or lnP <= previo or lnP > 1e-9:
                        raise SustitucionRechazada("SUSTITUCION_INVALIDA", f"{rp}/coeficientes",
                                                   f"Psat no finita, no creciente o por encima de Pc a {T:.6g} K.")
                    previo = lnP
                canon[prop] = {"forma": d["forma"], "coeficientes": p, "dominio": (lo, hi), "fuente": _fuente(d, rp)}
        sal[cas] = canon
    return sal


def aplicar_sustituciones(especie, sust):
    """Especie con sus entradas sustituidas (dataclass nueva; el registro y la cache no cambian)."""
    import dataclasses
    cambios = {}
    if "volumen_liquido" in sust:
        cambios.update(vL=sust["volumen_liquido"]["valor"],
                       fuente_vL=f"sustituido: {sust['volumen_liquido']['fuente']}")
    if "cp_gas_ideal" in sust:
        cambios.update(cp=tuple(sust["cp_gas_ideal"]["coeficientes"]), T_cp=tuple(sust["cp_gas_ideal"]["dominio"]))
    if "presion_vapor" in sust:
        cambios.update(psat_forma=sust["presion_vapor"]["forma"], psat=tuple(sust["presion_vapor"]["coeficientes"]),
                       T_psat=tuple(sust["presion_vapor"]["dominio"]))
    return dataclasses.replace(especie, **cambios)
