"""
Paquetes de mezcla del motor independiente: equilibrio multifasico (V, L,
LL, LV, LLV) por minimizacion de la energia de Gibbs, certificado con la
distancia al plano tangente, y operaciones TP, PH, UP, UV y TV.

Modelo fundamental (por fase; especies de core/mezclas_datos.py):

    vapor:   mu_i = g_ig_i(T, P0) + R T ln(y_i P / P0)             (gas ideal)
    liquido: mu_i = g_L_i(T, P) + R T ln(x_i gamma_i(T, x))         (actividad)
             g^E/RT del modelo de liquido; gamma_i = exp(d(n g^E/RT)/dn_i)
             h^E = g^E - T dg^E/dT,  s^E = -dg^E/dT,  v^E = 0 (g^E no depende de P)

con la referencia comun a todos los paquetes de mezcla: gas ideal puro a
298.15 K y 1e5 Pa con h = s = 0 por especie. Cada fase tiene u, h, s, v y g
molares coherentes con esas mu (g = sum x_i mu_i).

Modelos de liquido:
    'ideal' : g^E = 0 (solucion ideal; con vapor ideal, ley de Raoult con
              correccion de Poynting por v_L)
    'henry' : one catalog solvent as in 'ideal' and permanent gases dissolved by Henry's law on the
              infinite-dilution reference (core/termodinamica/permanent_gases.py); gamma* = 1
    'nrtl'  : NRTL multicomponente, tau_ij = b_ij / T, G_ij = exp(-alpha_ij tau_ij),
              parametros de la base ChemSep incluida en thermo (IPDB 'ChemSep NRTL').
              Un par sin parametros no se completa con cero: el sistema no se publica.

Equilibrio a (T, P, n): se parte de la fase unica de menor G; se busca la
fase de prueba de menor tm (vapor: minimo analitico; liquido: malla en el
simplex y refinamiento local, hasta 3 componentes); si tm < -TOL_TM se anade
esa fase y se minimiza G sobre el reparto (SLSQP) y se pule la igualdad de
potenciales con Newton; se repite hasta 3 fases. El resultado se certifica
con la prueba de estabilidad completa sobre la mu comun. Las especies
ausentes (n_i = 0) no entran: no se evalua log(0).
"""

import contextlib
import contextvars
import math
from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np
from scipy.optimize import brentq, minimize

from core import mezclas_datos as datos
from core.mezclas_datos import SinFaseVapor
from core.cancellation import check as check_cancelled
from core.unifac import MallaFija

R = datos.R
P0 = datos.P0
TOL_TM = 1e-9           # -min tm (adimensional, por mol de fase de prueba): tolerancia de CERTIFICACION
# Se intenta separar una fase en cuanto tm < -TM_INTENTO, y una fase cuenta como ausente por debajo de
# N_AUSENTE * n. Si se intentara solo con tm < -TOL_TM habria una banda de histeresis: estados con una
# traza de vapor de equilibrio declarados monofasicos, y H_eq(T) daria saltos de ~0.1 J en el punto de
# burbuja (confundidos con una meseta por la busqueda PH).
TM_INTENTO = 1e-14
_BETA_RESOLUBLE = 8*np.finfo(float).eps   # 1.8e-15: below this, nz - nv is nz again (F8f)
_TOL_FRACCION = 1e-13                     # agreement of each vapour fraction with itself (F8f repair R2)


def _punto_fijo(fracciones, nz, idx, kv, N, beta, y0):
    """(y, sum yhat) of the vapour at the amount `beta`, or None off the domain or unconverged (F8f).

    The vapour of these packages is ideal, so at a given liquid composition the unnormalised fractions do not
    depend on the vapour's own composition: the iteration is a fixed point in which species LEAVE the liquid,
    and two or three passes reach it. It stops on the change of EACH fraction relative to itself, not on an
    absolute change: a trace gas sits at y ~ 1e-9, where an absolute 1e-15 is a million parts away and the
    equality of potentials then misses `TOL_MU` by 2.5e-8 (repair R2, measured on 600 states of which 16 were
    refused for exactly that reason)."""
    y, total = y0, None
    for _ in range(40):
        nv = np.zeros(len(idx))
        nv[kv] = beta * N * y
        nl = nz - nv
        if nl.min() <= 0:
            return None
        try:
            hat = fracciones(nl / nl.sum())
        except (FloatingPointError, ValueError, OverflowError):
            return None
        total = float(hat.sum())
        if not math.isfinite(total) or total <= 0:
            return None
        nueva = hat / total
        if np.max(np.abs(nueva - y) / np.where(nueva > 0, nueva, 1.0)) <= _TOL_FRACCION:
            return nueva, total
        y = nueva
    return None
N_AUSENTE = 1e-12
TOL_MU = 1e-10          # |mu_i^a - mu_i^b| / (R T)
P_MAX = 5e5             # vapor ideal: alcance declarado
P_MIN = 100.0
MAX_FASES = 3


@lru_cache(maxsize=None)
def _malla_binaria():
    """(u, grid) of the binary stability search: w1 = 1 / (1 + exp(-u)), u in [-34, 34] with step 0.05."""
    u = np.linspace(-34, 34, 1361)
    u.setflags(write=False)
    w1 = 1 / (1 + np.exp(-u))
    return u, MallaFija("binaria", np.column_stack([w1, 1 - w1]))


@lru_cache(maxsize=None)
def _malla_ternaria():
    """(points, grid) of the ternary stability search: the simplex lattice with 60 divisions, off the faces."""
    N = 60
    puntos = []
    for i in range(N + 1):
        for j in range(N + 1 - i):
            w = np.array([i, j, N - i - j], dtype=float) + 1e-6
            w = w / w.sum()
            w.setflags(write=False)
            puntos.append(w)
    return puntos, MallaFija("ternaria", np.array(puntos))


# F8e repair R6: per thread and per task, never an attribute of a shared `Sistema`. Holds the ids of the
# systems whose search is running in this context; `Sistema._sin_limites` sets and resets it with a token.
_EN_BUSQUEDA = contextvars.ContextVar("mezclas_en_busqueda", default=())


def _trial_phase_amounts_parciales(log_amounts, totals, columnas):
    """`_trial_phase_amounts` when the phases do not all hold the same species (F8d, 1 January 2027).

    `columnas[q]` are the positions, within the common index, that independent phase q can hold. Every other
    species has an EXACT ZERO there and is not an unknown: a vapour cannot hold a non-volatile species at all,
    so its amount is not a small number to be solved for. The returned amounts are over the WHOLE index, with
    those exact zeros in place, which is what `_empaquetar` and `_semilla_de` already expect.

    The dependent phase takes the remainder and therefore has to hold every species, so the caller puts a
    liquid last. With `columnas` covering every position this reduces to `_trial_phase_amounts`, and the
    caller uses that one then, so no existing trial is decoded through here."""
    totals = np.asarray(totals, dtype=float)
    logs = np.asarray(log_amounts, dtype=float)
    if not np.all(np.isfinite(totals)) or np.any(totals <= 0) or not np.all(np.isfinite(logs)):
        return None
    if logs.size != sum(len(c) for c in columnas):
        return None
    fases, j, remaining = [], 0, totals.copy()
    for c in columnas:
        trozo = logs[j:j + len(c)]
        j += len(c)
        if np.any(trozo > np.log(totals[c])):
            return None
        try:
            with np.errstate(over="raise", under="raise", invalid="raise"):
                v = np.exp(trozo)
        except FloatingPointError:
            return None
        if np.any(v <= 0):
            return None
        fase = np.zeros_like(totals)
        fase[c] = v
        remaining = remaining - fase
        fases.append(fase)
    if np.any(remaining <= 0) or not np.all(np.isfinite(remaining)):
        return None
    return fases + [remaining]


def _trial_phase_amounts(log_amounts, totals):
    """Decode a Newton trial only inside the positive material-balance domain.

    Each independent phase amount is bounded by its total component inventory.
    Checking this in log space prevents overflow without changing any amount.
    The dependent phase must also remain strictly positive. Invalid trials are
    rejected so the caller can backtrack; they are never clipped or certified.
    """
    totals = np.asarray(totals, dtype=float)
    logs = np.asarray(log_amounts, dtype=float)
    if not np.all(np.isfinite(totals)) or np.any(totals <= 0) or not np.all(np.isfinite(logs)):
        return None
    if logs.size == 0:
        return [totals.copy()]
    if logs.size % totals.size:
        return None
    logs = logs.reshape(-1, totals.size)
    if np.any(logs > np.log(totals)[None, :]):
        return None
    try:
        with np.errstate(over="raise", under="raise", invalid="raise"):
            independent = np.exp(logs)
            remaining = totals - independent.sum(axis=0)
    except FloatingPointError:
        return None
    if np.any(independent <= 0) or np.any(remaining <= 0) or not np.all(np.isfinite(remaining)):
        return None
    return [*independent, remaining]


class FueraDeAlcance(Exception):
    def __init__(self, motivo, mensaje, **datos_):
        super().__init__(mensaje)
        self.motivo, self.mensaje, self.datos = motivo, mensaje, datos_


# ----------------------------------------------------------------------
# Modelos de liquido (energia de Gibbs de exceso)
# ----------------------------------------------------------------------
def _catalogo():
    """core.catalogo, imported on use: core.catalogo imports core.mezclas for the NRTL-LLE table."""
    from core import catalogo
    return catalogo


class LiquidoIdeal:
    nombre = "solución ideal (g^E = 0)"

    def __init__(self, n):
        self.n = n

    def gE_RT(self, T, x):
        return 0.0 * T

    def lngamma(self, T, x):
        return np.zeros(len(x))

    def lngamma_lote(self, T, X):
        return np.zeros_like(X, dtype=float)


class LiquidoHenry(LiquidoIdeal):
    """Ideal-dilute liquid: activity coefficients 1, Raoult reference for the solvent and Henry reference for the gases.
    A subset without the solvent has no liquid reference and is rejected."""
    nombre = "ideal-dilute solution (Raoult solvent, Henry gases)"

    def __init__(self, n, solvente):
        super().__init__(n)
        self.solvente = solvente

    def subconjunto(self, idx):
        if self.solvente not in idx:
            raise FueraDeAlcance("no_soportado", "The dissolved-gas package needs its solvent: Henry's law has no liquid "
                                 "reference for a state of permanent gases alone.", falta_solvente=True)
        return LiquidoHenry(len(idx), list(idx).index(self.solvente))


# F8c repairs H1 and L3 (1 January 2027) - HOW FAR THE PURE-WATER HENRY CONSTANT MAY BE USED.
#
# Every Henry record of this engine is measured in PURE WATER (IAPWS G7-04). The solvent-plus-solute package
# lets the solvent hold more than one species, so the constant is an approximation the moment a second solvent
# appears. The review of 31 December 2026 found that the first version declared that gap with two estimates
# (logarithmic and linear mixing of the pure-solvent solubilities, "11 % to 45 %") and enforced nothing: a
# liquid of pure ethanol, with no water at all, still certified.
#
# MEASURED SIZE. Dalmolin, Skovroinski, Biasi, Corazza, Dariva and Oliveira, "Solubility of carbon dioxide in
# binary and ternary mixtures with ethanol and water", Fluid Phase Equilibria 245 (2006) 193-200,
# doi 10.1016/j.fluid.2006.04.017 (the data as NIST ThermoML), measure x_CO2 in ethanol-water solvents at 298
# and 308 K from about 93 to 474 kPa. Against this package, with the solvent's bubble pressure removed from the
# measured total pressure, the ratio measured/package is
#
#     x'_ethanol   0      0.1      0.25     0.5      0.75   0.9    1.0
#     298 K        1.00-1.02   1.04-1.09   1.57-1.72   3.66-3.75   5.61   8.06   11.12
#     308 K        1.01-1.06   1.15-1.17
#
# (x' on the solute-free solvent basis). The pure-water column is the check of the record itself: the linear
# Henry law holds to 1-2 % at 298 K and to 6 % at 308 K up to 466-473 kPa, that is up to x_CO2 = 2.8e-3, which
# is ABOVE the 2e-3 dilution cap this package declares, so the cap is inside measured territory. The pure-
# ethanol column, 11.12, agrees with the 11.85 the IUPAC-NIST Solubility Data Series vol. 50 gives, so the two
# independent sources are consistent; neither of the two mixing estimates of the first version reproduced the
# 0.1 column (they predicted 1.28 and 2.08 against a measured 1.04-1.17) and both are withdrawn.
#
# DECLARED LIMIT, NOW ENFORCED. The package refuses a liquid whose solvents other than water exceed a mole
# fraction of 0.1 on the solute-free basis, the highest composition Dalmolin measures with the shortfall still
# under 20 %, and refuses outright a liquid that holds no water, where the constant has no meaning at all. At
# the 10 % w/w ethanol of a finished mash (x' = 0.0416) the liquid is well inside the ceiling and the shortfall
# is below the 4-17 % measured at x' = 0.1. No mixed constant is fitted here.
LIMITE_SOLVENTE_NO_ACUOSO = 0.1
FUENTE_LIMITE_SOLVENTE = (
    "Dalmolin et al., Fluid Phase Equilib. 245 (2006) 193-200 (doi 10.1016/j.fluid.2006.04.017): measured/"
    "package ratio of dissolved CO2 is 1.00-1.06 in pure water, 1.04-1.09 at 298 K and 1.15-1.17 at 308 K for "
    "a solvent of mole fraction 0.1 ethanol, 1.57-1.72 at 0.25 and 11.12 in pure ethanol")


class LiquidoSolventeSoluto:
    """One liquid with SOLVENTS described by an activity model and SOLUTES that are ideal in mole fraction (F8c).

    The excess Gibbs energy of the whole liquid is written on the solute-free composition:

        G^E(T, n) = n_S g^E(T, x'),   n_S = sum_{j in S} n_j,   x'_j = n_j / n_S

    with S the solvents. G^E is homogeneous of degree one in n, so mu_i^E = (dG^E/dn_i)_{T,P,n_k} gives

        solute k:   R T ln gamma_k = dG^E/dn_k = 0                      (G^E does not depend on n_k)
        solvent j:  R T ln gamma_j = g^E(x') + sum_m (dg^E/dx'_m)(delta_mj - x'_m) = R T ln gamma_j^model(x')

    that is, EXACTLY the solvents' own activity coefficients evaluated on the solute-free composition, and exactly
    one for the solutes. Gibbs-Duhem holds because a degree-one G^E has it by construction; it is checked
    numerically in tests/test_solvent_solute_package.py, together with mu as a derivative of the total G and h by
    Gibbs-Helmholtz. For a single solvent g^E is identically zero, so the package then reduces, term by term, to
    the ideal-dilute liquid of `ideal-gas-henry` (also a test).

    REFERENCES. Each species keeps its own, and they never have to be reconciled, because ln gamma = 0 for every
    solute makes each solute's activity its mole fraction on ITS OWN reference: a dissolved gas on the Henry
    reference of its (solute, solvent) pair (gamma* = 1 at infinite dilution, core/termodinamica/permanent_gases),
    a non-volatile solute on the declared hypothetical pure liquid of its literature record (gamma = 1 at every
    composition, so the symmetric reference is consistent up to x = 1), and each solvent on its pure liquid with
    the Poynting correction. The pressure correction likewise stays inside each species' own g_L: the Poynting
    factor v_L (P - Psat) for a solvent, v_inf (P - p_s) on the solvent's saturation line for a dissolved gas, and
    v_L (P - P0) for the non-volatile solute. MIXING ANY OF THESE WOULD BE AN EXTRA ASSUMPTION AND THERE IS NONE.

    `solventes` and `solutos` are positions in this model's own species order. When every solvent is absent from a
    composition (a pure-solute vertex of a stability trial), x' is indeterminate; the solvent coefficients are
    then reported on a uniform x', which is finite and never read, because each is multiplied by its own
    w_j = 0 in the tangent-plane distance."""

    def __init__(self, solventes, solutos, modelo):
        self.solventes, self.solutos, self.modelo = tuple(solventes), tuple(solutos), modelo
        self.n = len(self.solventes) + len(self.solutos)
        self._uno = len(self.solventes) == 1        # g^E of one component is identically zero
        self.nombre = ("solventes " + ("ideales (un solo solvente)" if self._uno else getattr(modelo, "nombre", "?"))
                       + " sobre la composicion sin solutos; solutos ideales (ln gamma = 0)")

    def _xprima(self, X):
        """(x' as a K x |S| batch, n_S as a K vector) of a K x n batch of compositions."""
        Xs = X[:, list(self.solventes)]
        ns = Xs.sum(axis=1)
        seguro = np.where(ns > 0.0, ns, 1.0)
        Xp = np.where((ns > 0.0)[:, None], Xs / seguro[:, None], 1.0 / len(self.solventes))
        return Xp, ns

    def gE_RT(self, T, x):
        """g^E/RT of the whole liquid = (n_S/n) g^E(x')/RT. Admits complex T (complex-step derivative)."""
        if self._uno:
            return 0.0 * T
        x = np.asarray(x)
        xs = x[list(self.solventes)]
        ns = xs.sum()
        if not ns > 0:
            return 0.0 * T
        return ns * self.modelo.gE_RT(T, xs / ns)

    def lngamma(self, T, x):
        return self.lngamma_lote(T, np.asarray(x, dtype=float)[None, :])[0]

    def lngamma_lote(self, T, X):
        X = np.asarray(X, dtype=float)
        lg = np.zeros_like(X)
        if self._uno:
            return lg
        Xp, _ = self._xprima(X)
        lg[:, list(self.solventes)] = self.modelo.lngamma_lote(T, Xp)
        return lg

    def subconjunto(self, idx):
        """The same model for the species `idx` of this one, in that order."""
        idx = list(idx)
        sv = [k for k, i in enumerate(idx) if i in self.solventes]
        su = [k for k, i in enumerate(idx) if i in self.solutos]
        if not sv:
            raise FueraDeAlcance("no_soportado", "The solvent-plus-solute package needs at least one solvent: a "
                                 "Henry reference and a solute-free composition both need one.", falta_solvente=True)
        if len(sv) == 1:
            # one solvent: g^E = 0 for the whole liquid, so the liquid is ideal-dilute term by term
            return LiquidoIdeal(len(idx))
        sub = self.modelo.subconjunto([self.solventes.index(idx[k]) for k in sv])
        if not su:
            return sub              # the solvents alone: the solvent model itself, with no renormalization
        return LiquidoSolventeSoluto(sv, su, sub)

    def identidad(self):
        d = {"forma": "G^E = n_S g^E(x'), x' la composicion sin solutos (F8c)",
             "solventes": list(self.solventes), "solutos": list(self.solutos),
             "modelo_solventes": "ideal (un solvente)" if self._uno else type(self.modelo).__name__}
        if not self._uno and hasattr(self.modelo, "identidad"):
            d["unifac"] = self.modelo.identidad()
        return d


class LiquidoNRTL:
    nombre = "NRTL (tau_ij = a_ij + b_ij/T)"

    def __init__(self, b, alpha, a=None):
        self.b = np.array(b, dtype=float)
        self.alpha = np.array(alpha, dtype=float)
        self.a = np.zeros_like(self.b) if a is None else np.array(a, dtype=float)

    def _tauG(self, T):
        tau = self.a + self.b / T
        return tau, np.exp(-self.alpha * tau)

    def gE_RT(self, T, x):
        """g^E/RT; admite T complejo (derivada por paso complejo)."""
        tau, G = self._tauG(T)
        x = np.asarray(x)
        num = (tau * G).T @ x            # sum_j tau_ji G_ji x_j  (indice i)
        den = G.T @ x                    # sum_k G_ki x_k
        return np.sum(x * num / den)

    def lngamma(self, T, x):
        return self.lngamma_lote(T, np.asarray(x, dtype=float)[None, :])[0]

    def lngamma_lote(self, T, X):
        """ln gamma para un lote de composiciones X (K x n)."""
        tau, G = self._tauG(T)
        den = X @ G                      # den[k, i] = sum_m x_m G_mi
        num = X @ (tau * G)              # num[k, i] = sum_j x_j tau_ji G_ji
        termino = num / den
        # sum_j x_j G_ij/den_j (tau_ij - termino_j)
        A = X / den                      # A[k, j] = x_j / den_j
        corr = (A @ (G * tau).T) - (A * termino) @ G.T
        return termino + corr


def dgE_dT(modelo, T, x):
    """d(g^E)/dT [J/(mol K)] por paso complejo (exacto a precision de maquina)."""
    h = 1e-20 * T
    gE_RT = modelo.gE_RT(T + 1j * h, x)
    return R * (gE_RT.imag / h * T + gE_RT.real) if np.iscomplexobj(gE_RT) else R * float(gE_RT)


# ----------------------------------------------------------------------
# Paquetes
# ----------------------------------------------------------------------
@dataclass(frozen=True)
class DescripcionPaquete:
    id: str
    version: str
    nombre: str
    liquido: str            # 'ideal' | 'henry' | 'nrtl' | ...


PAQUETES = {
    "mezcla-ideal": DescripcionPaquete("mezcla-ideal", "1", "Vapor ideal + solución líquida ideal (Raoult con Poynting)",
                                       "ideal"),
    "ideal-gas-henry": DescripcionPaquete("ideal-gas-henry", "1",
                                          "Ideal vapour + water with permanent gases dissolved by Henry's law", "henry"),
    "nrtl-chemsep": DescripcionPaquete("nrtl-chemsep", "1",
                                       "Vapor ideal + líquido NRTL con parámetros binarios ChemSep", "nrtl"),
    "nrtl-lle-agua-butanol": DescripcionPaquete(
        "nrtl-lle-agua-butanol", "1",
        "Vapor ideal + líquido NRTL ajustado a la solubilidad mutua agua/1-butanol (IUPAC SDS-15)", "nrtl_lle"),
    "unifac-original-public": DescripcionPaquete(
        "unifac-original-public", "1",
        "Vapor ideal + líquido UNIFAC original (parámetros DDBST publicados, asignaciones DDBST)", "unifac_original"),
    "unifac-dortmund-public": DescripcionPaquete(
        "unifac-dortmund-public", "1",
        "Vapor ideal + líquido UNIFAC modificado (Dortmund; parámetros DDBST publicados 2016, asignaciones DDBST)",
        "unifac_dortmund"),
    "unifac-dortmund-solutes": DescripcionPaquete(
        "unifac-dortmund-solutes", "1",
        "Vapor ideal + un liquido con solventes por UNIFAC Dortmund sobre la composicion sin solutos, gases "
        "disueltos por la ley de Henry y solutos no volatiles ideales", "solvent_solute"),
    "unifac-original-lle-public": DescripcionPaquete(
        "unifac-original-lle-public", "1",
        "Vapor ideal + líquido UNIFAC con la tabla dedicada a ELL (Magnussen et al. 1981; 10-40 °C)", "unifac_lle"),
}

# Parametros NRTL de LLE agua (1) / 1-butanol (2): tau_ij = a_ij + b_ij/T, alpha comun. Ajuste de las
# composiciones predichas a los valores recomendados (R) de IUPAC-NIST Solubility Data Series vol. 15
# (Hefter, evaluador; 1984), 293, 313, 333, 353 y 373 K (max 0.60 g/100 g); validados en 298, 323, 343 y
# 363 K (max 0.49 g/100 g)
# (tests/ajuste_nrtl_lle_agua_butanol.py). Solo para T en [293, 373] K: fuera, no hay datos.
NRTL_LLE_AGUA_BUTANOL = {"cas": ("7732-18-5", "71-36-3"),
                         "a12": 3.8570349104336255, "b12": -88.43625001079681,
                         "a21": -5.846789240856945, "b21": 2245.810529274629,
                         "alpha": 0.4447718379999113, "T": (293.0, 373.0),
                         "procedencia": "ajuste propio a IUPAC-NIST SDS vol. 15 (Hefter 1984), valores (R) de "
                                        "solubilidad mutua 293-373 K; tests/ajuste_nrtl_lle_agua_butanol.py"}
REFERENCIA = {"id": "gas-ideal-298.15K-1bar-h0-s0",
              "descripcion": "Por especie: gas ideal puro a 298.15 K y 1e5 Pa con h = 0 y s = 0. Compartida por "
                             "todos los paquetes de mezcla; distinta de la referencia IAPWS-95 del agua."}


class FaltaParametro(Exception):
    """Falta un dato del paquete. `codigo` es el sufijo del diagnostico publicado (PARAMETRO_AUSENTE para pares
    NRTL; UNIFAC_ASIGNACION_AUSENTE, UNIFAC_GRUPO_DESCONOCIDO o UNIFAC_INTERACCION_AUSENTE para UNIFAC) y
    `detalle` identifica especie, grupo o par."""

    def __init__(self, mensaje, par, codigo="PARAMETRO_AUSENTE", detalle=None):
        super().__init__(mensaje)
        self.mensaje, self.par, self.codigo, self.detalle = mensaje, par, codigo, detalle or {}


def parametros_nrtl(cas):
    """(b, alpha, procedencia) para el orden dado; FaltaParametro si un par no esta."""
    with datos.CARGA_DATOS:
        return _parametros_nrtl(cas)


def _parametros_nrtl(cas):
    from thermo.interaction_parameters import IPDB
    n = len(cas)
    b, a = np.zeros((n, n)), np.zeros((n, n))
    for i in range(n):
        for j in range(i + 1, n):
            par = [cas[i], cas[j]]
            if not IPDB.has_ip_specific("ChemSep NRTL", par, "bij"):
                raise FaltaParametro(f"No hay parámetros NRTL ChemSep para el par {cas[i]} / {cas[j]}; no se "
                                     "completan con cero.", (cas[i], cas[j]))
            m = IPDB.get_ip_asymmetric_matrix("ChemSep NRTL", par, "bij")
            al = IPDB.get_ip_asymmetric_matrix("ChemSep NRTL", par, "alphaij")
            b[i, j], b[j, i] = m[0][1], m[1][0]
            a[i, j] = a[j, i] = al[0][1]
    return b, a, "ChemSep (thermo.interaction_parameters.IPDB, tabla 'ChemSep NRTL')"


# ----------------------------------------------------------------------
# Estado
# ----------------------------------------------------------------------
@dataclass
class FaseMezcla:
    id: str
    tipo: str               # 'liquido' | 'vapor'
    n: float                # mol
    x: np.ndarray           # fracciones molares (orden del sistema)
    h: float                # J/mol
    s: float                # J/(mol K)
    v: float                # m3/mol
    g: float                # J/mol
    mu: np.ndarray          # J/mol (nan en especies ausentes de la fase/sistema)
    M: float                # kg/mol

    @property
    def u(self):
        return self.h - self._P * self.v


@dataclass
class EstadoMezcla:
    especificacion: str
    T: float
    P: float
    especies: tuple
    n: np.ndarray
    fases: list
    verificaciones: dict = field(default_factory=dict)    # id -> (residuo, tolerancia, motivo)
    estabilidad: dict = field(default_factory=dict)

    def total(self, k):
        return sum(f.n * getattr(f, k) for f in self.fases)

    @property
    def H(self):
        return self.total("h")

    @property
    def V(self):
        return self.total("v")

    @property
    def U(self):
        return self.H - self.P * self.V

    @property
    def S(self):
        return self.total("s")

    @property
    def G(self):
        return self.total("g")

    @property
    def masa(self):
        return sum(f.n * f.M for f in self.fases)


class Sistema:
    """Un paquete aplicado a un conjunto ordenado de especies."""

    def __init__(self, paquete_id, cas, sustituciones=None, solo_liquido=False):
        """sustituciones: {cas: {propiedad: dato}} ya validado por core/catalogo.leer_sustituciones (F2.4).
        solo_liquido: a liquid-only system. It also admits the liquid-only species of core/catalogo and rejects
        every vapour evaluation (vapour potential, L-V K values, vapour stability trials, saturation and every
        phase-equilibrium flash) with FaltaParametro code ESPECIE_SOLO_LIQUIDO."""
        if paquete_id not in PAQUETES:
            raise KeyError(paquete_id)
        self.paquete = PAQUETES[paquete_id]
        self.cas = tuple(cas)
        self.solo_liquido = bool(solo_liquido)
        from core import catalogo
        self.gases = {}         # index -> DissolvedGas record of the 'henry' packages
        if self.paquete.liquido == "henry":
            self.gases = self._dissolved_gases(self.cas, self.solo_liquido, sustituciones)
        elif self.paquete.liquido == "solvent_solute":
            self.gases = self._dissolved_solutes(self.cas, self.solo_liquido, sustituciones)
        faltan = [c for i, c in enumerate(cas) if i not in self.gases and c not in datos.especies_disponibles()
                  and c not in catalogo.REGISTRO_SOLO_LIQUIDO and c not in catalogo.REGISTRO_LITERATURA]
        if faltan:
            raise FaltaParametro(f"Sin datos de componente puro para {', '.join(faltan)}.", tuple(faltan),
                                 codigo="COMPONENTE_NO_SOPORTADO",
                                 detalle={"tipo": "registro", "especies": list(faltan)})
        # Regla UNICA de admision por especie (core/catalogo.py): la misma para el limite puro y para las mezclas
        # (F9-R3). Los requisitos por par o grupo se comprueban despues, al construir el modelo de liquido.
        for c in cas:
            f = catalogo.faltantes(self.paquete.liquido, c, self.paquete.id, solo_liquido=self.solo_liquido)
            if f:
                raise FaltaParametro(f[0]["mensaje"], (c,), codigo=f[0]["codigo"],
                                     detalle={"tipo": f[0]["dato"], "cas": c, "faltantes": f})
        self.esp = [self.gases[i] if i in self.gases else datos.especie(c) for i, c in enumerate(cas)]
        # F2.4: entradas sustituidas del potencial de cada especie (v_L, cp del gas ideal, Psat); h, s y mu se
        # derivan de ellas. Solo las de especies presentes; entran en la huella (sin sustitucion, la huella no cambia).
        self.sustituciones = {c: dict(v) for c, v in sorted((sustituciones or {}).items()) if c in cas}
        if self.sustituciones:
            from core import catalogo as _cat
            self.esp = [_cat.aplicar_sustituciones(e, self.sustituciones[c]) if c in self.sustituciones else e
                        for c, e in zip(cas, self.esp)]
        # F8b (31 December 2026) - NON-VOLATILE species (core/catalogo.REGISTRO_LITERATURA, e.g. D-glucose):
        # positions of the species that have no vapour pressure in this engine. The system KEEPS its vapour phase
        # for the others; what is excluded is the species, not the phase. Every vapour evaluation runs on
        # `_idx_vapor(idx)`, the volatile part of the index, so the vapour's mole fraction of a non-volatile
        # species is exactly zero, never an extrapolated sublimation pressure put through a logarithm. The reason
        # each species declares is in its record; the evidence for the decision is in the roadmap, F8b.
        self.no_volatiles = frozenset(i for i, e in enumerate(self.esp)
                                      if getattr(e, "no_volatil", None) is not None)   # a DissolvedGas has none
        self.M = np.array([e.M for e in self.esp])
        self.vL = np.array([e.vL for e in self.esp])
        if self.paquete.liquido == "nrtl_lle":
            d = NRTL_LLE_AGUA_BUTANOL
            if not set(cas) <= set(d["cas"]):
                raise FaltaParametro("El paquete nrtl-lle-agua-butanol solo tiene parámetros para agua y 1-butanol.",
                                     tuple(c for c in cas if c not in d["cas"]))
            pos = {c: k for k, c in enumerate(d["cas"])}
            A, B = np.zeros((2, 2)), np.zeros((2, 2))
            A[0, 1], B[0, 1], A[1, 0], B[1, 0] = d["a12"], d["b12"], d["a21"], d["b21"]
            orden = [pos[c] for c in cas]
            self.liq = LiquidoNRTL(B[np.ix_(orden, orden)], np.full((len(cas), len(cas)), d["alpha"]),
                                   A[np.ix_(orden, orden)])
            self.procedencia = d["procedencia"]
        elif self.paquete.liquido == "nrtl" and len(cas) > 1:
            b, a, self.procedencia = parametros_nrtl(list(cas))
            self.liq = LiquidoNRTL(b, a)
        elif self.paquete.liquido == "solvent_solute":
            # F8c: positions of the three kinds. A dissolved gas is in self.gases; a non-volatile solute has a
            # literature record; everything else is a solvent and is described by UNIFAC Dortmund.
            solutos = sorted(set(self.gases) | {i for i, c in enumerate(cas) if c in catalogo.REGISTRO_LITERATURA})
            solventes = [i for i in range(len(cas)) if i not in solutos]
            if not solventes:
                raise FaltaParametro("The solvent-plus-solute package needs at least one solvent: every declared "
                                     "species is a solute.", tuple(cas), codigo="COMPONENTE_NO_SOPORTADO",
                                     detalle={"tipo": "solvente", "especies": list(cas)})
            fuentes = ["ideal solution for every solute (ln gamma = 0) on its own reference"]
            if len(solventes) > 1:
                from core import unifac
                try:
                    modelo = unifac.LiquidoUNIFAC([cas[i] for i in solventes], "dortmund")
                except unifac.FaltaDatoUNIFAC as x:
                    codigo = {"asignacion_ausente": "UNIFAC_ASIGNACION_AUSENTE", "grupo_desconocido":
                              "UNIFAC_GRUPO_DESCONOCIDO", "interaccion_ausente": "UNIFAC_INTERACCION_AUSENTE"}[
                        x.detalle["tipo"]]
                    raise FaltaParametro(x.mensaje, tuple(x.detalle.get("especies") or [x.detalle.get("cas")]),
                                         codigo=codigo, detalle=x.detalle)
                t = unifac.tablas("dortmund")
                fuentes.append(f"UNIFAC dortmund on the solute-free composition: {t['ident']['fuente_interacciones']}; "
                               f"{t['ident']['fuente_asignaciones']}")
            else:
                modelo = LiquidoIdeal(1)
                fuentes.append("a single solvent: g^E = 0")
            self.liq = LiquidoSolventeSoluto(solventes, solutos, modelo)
            fuentes += sorted({g.fuente_henry for g in self.gases.values()}
                              | {g.fuente_vL for g in self.gases.values()})
            fuentes += [f"{cas[i]}: {catalogo.REGISTRO_LITERATURA[cas[i]].vL.fuente}"
                        for i in solutos if cas[i] in catalogo.REGISTRO_LITERATURA]
            self.procedencia = "; ".join(fuentes)
        elif self.paquete.liquido.startswith("unifac_") and len(cas) > 1:
            from core import unifac
            variante = self.paquete.liquido.split("_", 1)[1]
            try:
                self.liq = unifac.LiquidoUNIFAC(list(cas), variante)
            except unifac.FaltaDatoUNIFAC as x:
                codigo = {"asignacion_ausente": "UNIFAC_ASIGNACION_AUSENTE", "grupo_desconocido":
                          "UNIFAC_GRUPO_DESCONOCIDO", "interaccion_ausente": "UNIFAC_INTERACCION_AUSENTE"}[x.detalle["tipo"]]
                raise FaltaParametro(x.mensaje, tuple(x.detalle.get("especies") or [x.detalle.get("cas")]),
                                     codigo=codigo, detalle=x.detalle)
            self.procedencia = (f"UNIFAC {variante}: {unifac.tablas(variante)['ident']['fuente_interacciones']}; "
                                f"{unifac.tablas(variante)['ident']['fuente_asignaciones']}")
        elif self.gases:
            self.liq = LiquidoHenry(len(cas), next(i for i in range(len(cas)) if i not in self.gases))
            self.procedencia = "; ".join(sorted({g.fuente_henry for g in self.gases.values()}
                                                | {g.fuente_vL for g in self.gases.values()}))
        else:
            self.liq = LiquidoIdeal(len(cas))
            self.procedencia = "sin parámetros binarios (g^E = 0)" if self.paquete.liquido == "ideal" else \
                "un componente: g^E = 0"
        self.T_rango = (max(e.T_rango[0] for e in self.esp), min(e.T_rango[1] for e in self.esp))
        if self.paquete.liquido == "nrtl_lle":
            self.T_rango = (max(self.T_rango[0], NRTL_LLE_AGUA_BUTANOL["T"][0]),
                            min(self.T_rango[1], NRTL_LLE_AGUA_BUTANOL["T"][1]))
        if self.paquete.liquido.startswith("unifac_"):
            from core import unifac
            rango = unifac.RANGO_T.get(self.paquete.liquido.split("_", 1)[1])
            if rango is not None:           # tabla acotada por sus datos de ajuste (tambien para una especie)
                self.T_rango = (max(self.T_rango[0], rango[0]), min(self.T_rango[1], rango[1]))

    @staticmethod
    def _dissolved_gases(cas, solo_liquido, sustituciones):
        """{index: record} of the permanent gases of a 'henry' package. It needs exactly one solvent, and each
        (gas, solvent) pair needs its Henry record."""
        from core.termodinamica import permanent_gases as pg
        gases = {i: c for i, c in enumerate(cas) if c in pg.GASES}
        solventes = [c for c in cas if c not in pg.GASES]
        if len(solventes) != 1:
            raise FaltaParametro("The dissolved-gas package needs exactly one solvent; the declared species have "
                                 f"{len(solventes)}.", tuple(cas), detalle={"tipo": "solvente", "especies": list(cas)})
        for c in gases.values():
            if (c, solventes[0]) not in pg.PAIRS:
                raise FaltaParametro(f"No Henry constant for {c} in {solventes[0]}; it is not replaced by a default.",
                                     (c, solventes[0]), detalle={"tipo": "henry", "par": [c, solventes[0]]})
            if c in (sustituciones or {}):
                raise FaltaParametro(f"The data of the dissolved gas {c} belong to its Henry record and cannot be "
                                     "substituted one by one.", (c,), detalle={"tipo": "sustitucion", "cas": c})
        if solo_liquido and gases:
            raise FaltaParametro("Permanent gases need the vapour phase: a liquid-only system cannot limit the amount "
                                 "dissolved.", tuple(gases.values()), codigo="ESPECIE_SOLO_LIQUIDO",
                                 detalle={"tipo": "fase_vapor", "especies": list(gases.values())})
        return {i: pg.dissolved_gas(c, solventes[0]) for i, c in gases.items()}

    @staticmethod
    def _dissolved_solutes(cas, solo_liquido, sustituciones):
        """{index: record} of the species dissolved by Henry's law in the solvent-plus-solute package (F8c).

        Unlike `_dissolved_gases`, the solvent mixture may hold more than one species, so the Henry record of each
        solute is read for ONE declared solvent: water, which is the solvent every IAPWS G7-04 record is measured
        in. THE ASSUMPTION, declared here and recorded in the roadmap (F8c): the Henry constant of the (solute,
        water) pair is used for the whole solvent mixture, as if the other solvents did not change it.

        ITS MEASURED SIZE, and the ceiling that now bounds it, are LIMITE_SOLVENTE_NO_ACUOSO and the note above
        it: against Dalmolin et al. 2006 the package is 4 to 9 % low at 298 K and 15 to 17 % at 308 K for a
        solvent of mole fraction 0.1 ethanol, and the liquid is refused above that composition and refused
        outright with no water in it (F8c repairs H1 and M4 of the review of 31 December 2026, which withdrew
        the two mixing estimates, "11 % to 45 %", that the first version declared in their place). An
        independent anchor at the far end: the recommended mole-fraction solubility of CO2 in PURE ethanol at
        298.15 K and 101.3 kPa, 0.007251 (IUPAC-NIST Solubility Data Series vol. 50, Fogg 1992, critical
        evaluation of CO2 in alcohols, table 1 and its equation ln x = -22.278 + 2027.1/T + 1.8521 ln T over
        277.9-333.4 K), is 11.85 times the 6.117e-4 this record gives for pure water, and Dalmolin's own pure-
        ethanol point gives 11.12 against this package: two sources, measured 17 years apart, agree within 7 %.
        No mixed constant is fitted here: the package reports the pure-water value and refuses outside the
        composition where that value was checked."""
        from core.termodinamica import permanent_gases as pg
        solutos = {i: c for i, c in enumerate(cas) if c in pg.SOLUTES}
        if not solutos:
            return {}
        if pg.WATER not in cas:
            raise FaltaParametro("A dissolved solute of this package needs water among the solvents: its Henry "
                                 "constant is measured in water and no mixed constant is fitted.",
                                 tuple(solutos.values()), detalle={"tipo": "solvente", "especies": list(cas)})
        for c in solutos.values():
            if (c, pg.WATER) not in pg.PAIRS:
                raise FaltaParametro(f"No Henry constant for {c} in water; it is not replaced by a default.",
                                     (c, pg.WATER), detalle={"tipo": "henry", "par": [c, pg.WATER]})
            if c in (sustituciones or {}):
                raise FaltaParametro(f"The data of the dissolved solute {c} belong to its Henry record and cannot "
                                     "be substituted one by one.", (c,), detalle={"tipo": "sustitucion", "cas": c})
        if solo_liquido:
            raise FaltaParametro("A dissolved solute of this package needs the vapour phase: a liquid-only system "
                                 "cannot limit the amount dissolved.", tuple(solutos.values()),
                                 codigo="ESPECIE_SOLO_LIQUIDO",
                                 detalle={"tipo": "fase_vapor", "especies": list(solutos.values())})
        return {i: pg.dissolved_gas(c, pg.WATER) for i, c in solutos.items()}

    # --- F8c repair M3: the declared limits of the solvent-plus-solute package ---------------------
    #
    # The first version checked the dilution cap in ONE place, `_empaquetar`, so it only ever saw the liquids a
    # flash produced. `mu`, `fase`, `PackagePhase` and `solve_extents` reached the same model directly and
    # returned numbers far outside it (the review measured x_CO2 = 0.04 certified, and a liquid at 320 K with
    # the system's domain ending at 313.15 K). `_limites_liquido` is the single checker and every one of those
    # entry points now calls it.
    #
    # WHY ONLY THIS PACKAGE. `ideal-gas-henry` has the same hole for nitrogen and oxygen. Closing it there
    # would change what that published package answers for compositions it answers today, and nine published
    # units rest on it, so it is left exactly as it is and reported instead (roadmap F8c, "Not repaired here").
    # `_limites_liquido` returns at once for every other package, so no existing result moves by one bit.
    #
    # WHY A SEARCH IS EXEMPT, AND WHAT EXACTLY IS CHECKED (F8e repairs R1, R2, R3, 1 January 2027).
    #
    # A tangent-plane search evaluates trial compositions all over the simplex, a TV search sweeps the pressure
    # from one end of the domain to the other, a bracket walks to both ends of the temperature domain, and a
    # Newton step may overshoot before it comes back. The first version held the guard during a flash but
    # checked the limits inside `_empaquetar`, which builds EVERY intermediate state a search evaluates, not
    # only the one it returns. The second independent review measured what that costs: `solve_extents` refused
    # 10 of 12 fermentations whose END is at x_CO2 = 6e-5, because the path there passes through states that are
    # not; unseeded UV and TV refused a closed vessel at 305 K and 1 bar for any CO2 above 0.11 mol, because
    # their hot end at 5 bar dissolves all of it; PH and UP refused the same way under vacuum. Each refusal was
    # a false one: the state asked for is inside every declared band.
    #
    # THE RULE IS NOW ONE SENTENCE: the guard is held for the whole of an operation, and the limits are applied
    # to the state that operation RETURNS, always. `_limites_estado` does that at the boundary, so an
    # intermediate state is never judged and an answer never escapes unjudged. `mu`, `fase` and `lv_ln_k` check
    # their own argument when they are themselves the outermost call, which is how a direct evaluation is
    # caught.
    #
    # WHY A CONTEXTVAR (R6). The guard used to be a plain attribute of the instance, so two threads sharing one
    # `Sistema` saw each other's: a flash in one thread turned the limits off for the other, and a flash that
    # raised inside `finally` could leave them off for good. A ContextVar is per thread and per task, and the
    # token restores exactly the value this frame found.

    def soluto_ideal(self, i):
        """True when the liquid model of this package gives species `i` an activity coefficient of exactly one at
        every composition, so a standard state defined at infinite dilution (an aqueous formation record) is its
        standard state here as well. Used by core.reactions (F8c repair M1)."""
        if isinstance(self.liq, (LiquidoIdeal, LiquidoHenry)):
            return True
        if isinstance(self.liq, LiquidoSolventeSoluto):
            return i in self.liq.solutos
        return False

    @contextlib.contextmanager
    def _sin_limites(self):
        """Hold the guard for the whole of an operation that iterates over states of its own."""
        ficha = _EN_BUSQUEDA.set(_EN_BUSQUEDA.get() + (id(self),))
        try:
            yield
        finally:
            _EN_BUSQUEDA.reset(ficha)

    def _buscando(self):
        return id(self) in _EN_BUSQUEDA.get()

    def _limites_estado(self, e):
        """The declared limits applied to the state an operation RETURNS: every liquid phase it holds, at the
        state's own temperature. Called at the boundary, with the guard already released, so an intermediate
        state is never judged and an answer is never published unjudged (F8e, R1-R3)."""
        if self.paquete.liquido != "solvent_solute" or not hasattr(e, "fases"):
            return
        todas = list(range(len(self.cas)))
        for f in e.fases:
            if f.tipo != "vapor":
                self._limites_liquido("The liquid of the state returned", e.T, f.x, todas)

    def _limites_liquido(self, operacion, T, x, idx):
        """Fail closed when a LIQUID composition or temperature lies outside what the data of the solvent-plus-
        solute package were measured over. `x` is over the species of `idx`, in that order."""
        if self.paquete.liquido != "solvent_solute" or self._buscando():
            return
        if not self.T_rango[0] <= T <= self.T_rango[1]:
            raise FueraDeAlcance("fuera_de_dominio", f"{operacion}: T = {T:.6g} K fuera del dominio del sistema "
                                 f"[{self.T_rango[0]:.6g}, {self.T_rango[1]:.6g}] K.", T_fuera=True)
        x = np.asarray(x, dtype=float)
        # F8e repair R7: only the gases this liquid ACTUALLY HOLDS. A declared gas whose amount is exactly zero
        # contributes nothing to the dilution sum, and its Henry constant is not used, so the solvent that
        # constant was measured in cannot bound this liquid either. Before this repair a system that merely
        # DECLARED CO2 refused a solvent of half ethanol and half water holding none of it.
        presentes = [i for k, i in enumerate(idx) if i in self.gases and x[k] > 0]
        # 1. the linear Henry law, per pair
        disuelto = float(sum(x[k] for k, i in enumerate(idx) if i in presentes))
        limite = min((self.gases[i].limite_dilucion for i in presentes), default=math.inf)
        if disuelto > limite:
            raise FueraDeAlcance("no_soportado", f"{operacion}: the liquid holds a mole fraction {disuelto:.3g} of "
                                 f"dissolved gas, above the {limite:g} limit of the linear Henry law.",
                                 limite_dilucion=True)
        # 2. the solvent the Henry constant is measured in (H1)
        from core.termodinamica import permanent_gases as pg
        if presentes:
            pos = {i: k for k, i in enumerate(idx)}
            solvente = float(sum(x[k] for k, i in enumerate(idx) if i not in self.liq.solutos))
            iw = self.cas.index(pg.WATER) if pg.WATER in self.cas else None
            agua = float(x[pos[iw]]) if iw is not None and iw in pos else 0.0
            if solvente > 0 and not agua > 0:
                raise FueraDeAlcance("no_soportado", f"{operacion}: the liquid holds no water, and the Henry "
                                     f"constant of {', '.join(self.cas[i] for i in presentes)} is "
                                     "measured in water. " + FUENTE_LIMITE_SOLVENTE, sin_agua=True)
            if solvente > 0:
                otro = (solvente - agua) / solvente
                if otro > LIMITE_SOLVENTE_NO_ACUOSO:
                    raise FueraDeAlcance(
                        "no_soportado", f"{operacion}: the solvents other than water are a mole fraction "
                        f"{otro:.3g} of the solvent, above the {LIMITE_SOLVENTE_NO_ACUOSO:g} this package "
                        "declares for the pure-water Henry constant. " + FUENTE_LIMITE_SOLVENTE,
                        solvente_no_acuoso=True)
        # 3. how concentrated an ideal solute of a literature record may be (L2)
        if self.no_volatiles:
            pos = {i: k for k, i in enumerate(idx)}
            iw = self.cas.index(pg.WATER) if pg.WATER in self.cas else None
            agua = float(x[pos[iw]]) if iw is not None and iw in pos else 0.0
            for i in idx:
                if i not in self.no_volatiles:
                    continue
                lim = _catalogo().limite_molal(self.cas[i])
                if lim is None or not x[pos[i]] > 0:
                    continue
                if not agua > 0:
                    raise FueraDeAlcance("no_soportado", f"{operacion}: the molality of {self.cas[i]} is defined "
                                         "in solvent water and the liquid holds none.", sin_agua=True)
                m = float(x[pos[i]]) / (agua * _catalogo().M_AGUA_REFERENCIA)
                if m > lim[0]:
                    raise FueraDeAlcance("no_soportado", f"{operacion}: {self.cas[i]} is at {m:.4g} mol/kg of "
                                         f"solvent water, above the {lim[0]:g} mol/kg its record was measured "
                                         f"over. {lim[1]}", limite_molal=True)

    def _idx_vapor(self, idx):
        """The part of `idx` a vapour phase can hold: a non-volatile species is structurally absent from it."""
        if not self.no_volatiles:
            return list(idx)
        return [i for i in idx if i not in self.no_volatiles]

    def _exigir_volatil(self, operacion, idx):
        """Fail closed when a vapour evaluation is asked for over an index that holds a non-volatile species. The
        caller must reduce the index with `_idx_vapor`; this never invents a vapour pressure."""
        if not self.no_volatiles:               # the ordinary path pays nothing for this check
            return
        nv = [i for i in idx if i in self.no_volatiles]
        if nv:
            raise FaltaParametro(
                f"{operacion} cannot include {', '.join(self.cas[i] for i in nv)}: "
                + self.esp[nv[0]].no_volatil, tuple(self.cas[i] for i in nv), codigo="ESPECIE_NO_VOLATIL",
                detalle={"tipo": "especie_no_volatil", "operacion": operacion,
                         "especies": [self.cas[i] for i in nv]})

    def _exigir_vapor(self, operacion):
        """A liquid-only system has no vapour phase: fail closed instead of using the ideal vapour."""
        if self.solo_liquido:
            raise FaltaParametro(f"{operacion} needs a vapour phase, but this is a liquid-only system of package "
                                 f"{self.paquete.id}; its liquid-only species have no valid vapour model.",
                                 self.cas, codigo="ESPECIE_SOLO_LIQUIDO",
                                 detalle={"tipo": "fase_vapor", "operacion": operacion, "especies": list(self.cas)})

    # --- dominio -------------------------------------------------------------
    def dominio(self, T, P):
        if not self.T_rango[0] <= T <= self.T_rango[1]:
            raise FueraDeAlcance("fuera_de_dominio", f"T = {T:.6g} K fuera del dominio del sistema "
                                 f"[{self.T_rango[0]:.6g}, {self.T_rango[1]:.6g}] K (rangos de Psat y cp, "
                                 "T < 0.9 Tc).", T_fuera=True)
        if not P_MIN <= P <= P_MAX:
            raise FueraDeAlcance("fuera_de_dominio", f"P = {P:.6g} Pa fuera del dominio [{P_MIN:g}, {P_MAX:g}] Pa "
                                 "(vapor ideal).", P_fuera=True)

    # --- potenciales y propiedades por fase (sobre las especies del indice idx) ----
    def _g_puros(self, T, P):
        """(g_ig0, g_L) de todas las especies a (T, P), cacheados (funciones puras)."""
        cache = self.__dict__.setdefault("_gpuros", {})
        clave = (T, P)
        if clave not in cache:
            if len(cache) > 20000:
                cache.clear()
            # g_ig0 of a non-volatile species does not exist (no ideal-gas state): nan marks it, and every
            # vapour evaluation runs on the volatile index, so the nan is never read.
            gig = (np.array([e.g_ig0(T) for e in self.esp]) if not self.no_volatiles else
                   np.array([math.nan if getattr(e, "no_volatil", None) is not None else e.g_ig0(T)
                             for e in self.esp]))
            cache[clave] = (gig, np.array([e.g_L(T, P) for e in self.esp]))
        return cache[clave]

    def mu(self, tipo, T, P, x, idx):
        x = np.asarray(x, dtype=float)
        gig, gL = self._g_puros(T, P)
        with np.errstate(divide="raise"):
            if tipo == "vapor":
                self._exigir_vapor("The vapour chemical potential")
                self._exigir_volatil("The vapour chemical potential", idx)
                return gig[idx] + R * T * np.log(x * P / P0)
            self._limites_liquido("The liquid chemical potential", T, x, idx)
            lg = self._lngamma(T, x, idx)
            return gL[idx] + R * T * (np.log(x) + lg)

    def lv_ln_k(self, T, P, x, idx):
        """ln K_i = ln(y_i / x_i) of an L-V pair in equilibrium, from the same potentials as `mu`:
        (g_L,i - g_ig0,i) / RT + ln gamma_i(x) - ln(P / P0). Finite at x_i = 0 (infinite dilution), so a
        continuation can reach the pure-component ends; mu(liquid, x) = mu(vapor, K x) wherever x_i > 0."""
        self._exigir_vapor("An L-V equilibrium ratio")
        self._exigir_volatil("An L-V equilibrium ratio", idx)
        x = np.asarray(x, dtype=float)
        self._limites_liquido("An L-V equilibrium ratio", T, x, idx)        # F8e repair R4
        gig, gL = self._g_puros(T, P)
        return (gL[idx] - gig[idx]) / (R * T) + self._lngamma(T, x, idx) - math.log(P / P0)

    def _lngamma(self, T, x, idx):
        return self._modelo_sub(idx).lngamma(T, x)

    def _modelo_sub(self, idx):
        clave = tuple(idx)
        cache = self.__dict__.setdefault("_subs", {})
        if clave not in cache:
            if self.gases:
                cache[clave] = self.liq.subconjunto(idx)
            elif isinstance(self.liq, LiquidoIdeal) or len(idx) == 1:
                cache[clave] = LiquidoIdeal(len(idx))
            elif hasattr(self.liq, "subconjunto"):
                cache[clave] = self.liq.subconjunto(idx)          # UNIFAC: mismas tablas y asignaciones
            else:
                cache[clave] = LiquidoNRTL(self.liq.b[np.ix_(idx, idx)], self.liq.alpha[np.ix_(idx, idx)],
                                           self.liq.a[np.ix_(idx, idx)])
        return cache[clave]

    def _tm_malla(self, T, P, malla, mu_ref, idx):
        """`_tm_liquido_lote` on a fixed grid: the parts that do not depend on T or mu_ref are kept."""
        modelo = self._modelo_sub(idx)
        lg = modelo.lngamma_malla(T, malla) if hasattr(modelo, "lngamma_malla") else modelo.lngamma_lote(T, malla.W)
        gL = self._g_puros(T, P)[1][idx]
        return np.sum(malla.W * ((gL - mu_ref) / (R * T) + malla.lnW + lg), axis=1)

    def _puros(self, tipo, T, P, idx):
        """[(h, s)] of the pure species idx at (T, P), kept per exact argument: the types of T and P are in the
        key because T**k of a Python and of a numpy float can differ in the last bit. For a vapour s is the
        ideal-gas value at P0."""
        cache = self.__dict__.setdefault("_hs_puros", {})
        clave = (tipo, T, P, type(T), type(P), tuple(idx))
        if clave not in cache:
            if len(cache) >= 2000:
                cache.clear()
            if tipo == "vapor":
                cache[clave] = [(self.esp[i].h_ig(T), self.esp[i].s_ig0(T)) for i in idx]
            else:
                cache[clave] = [(self.esp[i].h_L(T, P), self.esp[i].s_L(T, P)) for i in idx]
        return cache[clave]

    def _tm_liquido_lote(self, T, P, W, mu_ref, idx):
        """tm para un lote de composiciones de prueba liquidas W (K x n)."""
        RT = R * T
        gL = self._g_puros(T, P)[1][idx]
        lg = self._modelo_sub(idx).lngamma_lote(T, W)
        return np.sum(W * ((gL - mu_ref) / RT + np.log(W) + lg), axis=1)

    def fase(self, fid, tipo, T, P, nfase, idx):
        """FaseMezcla con x sobre todas las especies del sistema (0 en las ausentes)."""
        nfase = np.asarray(nfase, dtype=float)
        ntot = nfase.sum()
        xs = nfase / ntot
        mu = self.mu(tipo, T, P, xs, idx)
        x_full = np.zeros(len(self.cas))
        x_full[idx] = xs
        mu_full = np.full(len(self.cas), np.nan)
        mu_full[idx] = mu
        puros = self._puros("vapor" if tipo == "vapor" else "liquido", T, P, idx)
        if tipo == "vapor":
            h = sum(xs[k] * hs[0] for k, hs in enumerate(puros))
            s = sum(xs[k] * (hs[1] - R * math.log(xs[k] * P / P0)) for k, hs in enumerate(puros))
            v = R * T / P
        else:
            self._limites_liquido("A liquid phase", T, xs, idx)
            m = self._modelo_sub(idx)
            gE = R * T * float(np.real(m.gE_RT(T, xs)))
            dgE = dgE_dT(m, T, xs)
            h = sum(xs[k] * hs[0] for k, hs in enumerate(puros)) + gE - T * dgE
            s = sum(xs[k] * (hs[1] - R * math.log(xs[k])) for k, hs in enumerate(puros)) - dgE
            v = float(sum(xs[k] * self.vL[i] for k, i in enumerate(idx)))
        g = float(np.sum(xs * mu))
        f = FaseMezcla(id=fid, tipo=tipo, n=float(ntot), x=x_full, h=float(h), s=float(s), v=float(v), g=g,
                       mu=mu_full, M=float(np.sum(x_full * self.M)))
        f._P = P
        return f

    # --- estabilidad -----------------------------------------------------------
    def _tm_liquido(self, T, P, w, mu_ref, idx):
        w = np.asarray(w, dtype=float)
        return float(np.sum(w * (self.mu("liquido", T, P, w, idx) - mu_ref)) / (R * T))

    def prueba_estabilidad(self, T, P, mu_ref, idx, incluir_vapor=True, liquidas=None):
        """[(tipo, w, tm)] minimos locales de la distancia al plano tangente.
        liquidas: (trials, unrefined minima) of the liquid search already done by the caller with exactly the same
        T, P, mu_ref and idx; only the vapour trial is then evaluated. The liquid search is deterministic and does
        not depend on `incluir_vapor`, so repeating it returns the same numbers."""
        check_cancelled()
        RT = R * T
        sal = []
        # Binary grid minima left unrefined (tm >= 1e-4): not trials, but the appearance margin (_tm_nueva) reads
        # them so that a liquid candidate stays visible far from its boundary (F0-5).
        sin_refinar = []
        self.__dict__["_minimos_sin_refinar"] = sin_refinar
        if incluir_vapor:
            self._exigir_vapor("A vapour stability trial")
            # The trial minimises tm over the compositions the vapour can hold. With a non-volatile species that
            # is the face y_nv = 0 of the simplex, which is where the vapour really lives: no invented Psat, and
            # the composition is published over the whole index with an exact zero there.
            iv = idx if not self.no_volatiles else self._idx_vapor(idx)
            if not iv:
                raise FaltaParametro("A vapour stability trial needs at least one volatile species; every species "
                                     "present is non-volatile.", tuple(self.cas[i] for i in idx),
                                     codigo="ESPECIE_NO_VOLATIL",
                                     detalle={"tipo": "especie_no_volatil", "operacion": "A vapour stability trial",
                                              "especies": [self.cas[i] for i in idx]})
            if iv is idx:
                c = (np.array([self.esp[i].g_ig0(T) for i in idx]) + RT * math.log(P / P0) - mu_ref) / RT
                e = np.exp(-(c - c.min()))
                w = e / e.sum()
            else:
                pos = {i: k for k, i in enumerate(idx)}
                mu_v = np.array([mu_ref[pos[i]] for i in iv])
                c = (np.array([self.esp[i].g_ig0(T) for i in iv]) + RT * math.log(P / P0) - mu_v) / RT
                e = np.exp(-(c - c.min()))
                w = np.zeros(len(idx))
                w[[pos[i] for i in iv]] = e / e.sum()
            sal.append(("vapor", w, float(-(np.log(e.sum()) - c.min()))))
        n = len(idx)
        if liquidas is not None:
            sin_refinar.extend(liquidas[1])
            return sal + liquidas[0]
        if self.gases and self.paquete.liquido == "henry":
            # gamma = 1 for every species: tm(w) = sum w_i (c_i + ln w_i) has one minimum, analytic like the vapour's
            self._modelo_sub(idx)
            c = (self._g_puros(T, P)[1][idx] - mu_ref) / RT
            e = np.exp(-(c - c.min()))
            return sal + [("liquido", e / e.sum(), float(-(np.log(e.sum()) - c.min())))]
        if n == 1:
            sal.append(("liquido", np.array([1.0]), self._tm_liquido(T, P, [1.0], mu_ref, idx)))
            return sal
        if n == 2:
            # malla en logit de w1 y refinamiento acotado de cada minimo local
            u, malla = _malla_binaria()
            w1 = malla.W[:, 0]
            tm = self._tm_malla(T, P, malla, mu_ref, idx)
            kmin = int(np.argmin(tm))
            from scipy.optimize import minimize_scalar
            for k in (np.flatnonzero((tm[1:-1] <= tm[:-2]) & (tm[1:-1] <= tm[2:])) + 1).tolist():
                # Un minimo local de la malla (paso 0.05 en logit) con tm > 1e-4 no baja de -TOL_TM
                # dentro de su celda para estas funciones suaves; se refinan los cercanos a 0 y el global.
                if tm[k] < 1e-4 or k == kmin:
                    f = lambda uu: self._tm_liquido(T, P, [1 / (1 + math.exp(-uu)), 1 - 1 / (1 + math.exp(-uu))],
                                                    mu_ref, idx)
                    r = minimize_scalar(f, bounds=(u[k - 1], u[k + 1]), method="bounded",
                                        options={"xatol": 1e-12})
                    a = 1 / (1 + math.exp(-r.x))
                    sal.append(("liquido", np.array([a, 1 - a]), float(min(r.fun, tm[k]))))
                else:
                    sin_refinar.append(("liquido", np.array([w1[k], 1 - w1[k]]), float(tm[k])))
            # A minimum at the grid edge (|u| = 34, fraction < 2e-15: a near-pure phase with a trace) is
            # refined beyond the edge. Both fractions are evaluated without cancellation, so neither rounds to
            # 0, which is outside the logarithm's domain; |u| <= 690 keeps exp(|u|) finite.
            for k, neighbor, limit in ((0, 1, -690.0), (len(u) - 1, len(u) - 2, 690.0)):
                if tm[k] <= tm[neighbor] and (tm[k] < 1e-4 or k == kmin):
                    pair = lambda uu: [1 / (1 + math.exp(-uu)), 1 / (1 + math.exp(uu))]
                    f = lambda uu: self._tm_liquido(T, P, pair(uu), mu_ref, idx)
                    r = minimize_scalar(f, bounds=tuple(sorted((limit, u[neighbor]))), method="bounded",
                                        options={"xatol": 1e-12})
                    sal.append(("liquido", np.array(pair(r.x)), float(min(r.fun, tm[k]))))
            return sal
        if n == 3:
            puntos, malla = _malla_ternaria()
            tml = self._tm_malla(T, P, malla, mu_ref, idx)
            tms = sorted(zip(tml.tolist(), puntos), key=lambda z: z[0])
            semillas = tms[:12]
            def f(zz):
                # A trial whose composition underflows to an exact zero is outside the representable simplex
                # (the binary search bounds |u| for the same reason); reject it instead of evaluating log(0).
                w = _softmax3(zz)
                if not np.all(w > 0):
                    return math.inf
                return self._tm_liquido(T, P, w, mu_ref, idx)
            # Each of the 12 lowest lattice points is refined to its local minimum (F9-R6): gradient descent on
            # Michelsen's tm*, then a Newton polish of the stationarity conditions in log amounts. Seeds that
            # descend to an already polished minimum reuse it, so the published trial list keeps one entry per
            # seed. A seed whose refinement does not end in a valid, lower point falls back to Nelder-Mead.
            pulidos = []
            for tm0, w0 in semillas:
                ref = _refinar_ternario(self, T, P, mu_ref, idx, np.asarray(w0, dtype=float), tm0, pulidos)
                if ref is None:
                    z0 = np.log(w0[:2] / w0[2])
                    r = minimize(f, z0, method="Nelder-Mead",
                                 options={"xatol": 1e-11, "fatol": 1e-15, "maxiter": 4000})
                    ref = (_softmax3(r.x), float(r.fun))
                sal.append(("liquido", ref[0], ref[1]))
            return sal
        return sal + self._estabilidad_general(T, P, mu_ref, idx)

    # --- equilibrio TP -----------------------------------------------------------
    def equilibrio_TP(self, T, P, n, especificacion="TP"):
        self._exigir_vapor("A TP phase-equilibrium flash")
        n = np.asarray(n, dtype=float)
        self.dominio(T, P)
        if np.any(n < 0) or not n.sum() > 0:
            raise FueraDeAlcance("invalido", "Cantidades negativas o total nulo.")
        idx = [i for i in range(len(n)) if n[i] > 0]
        nz = n[idx]
        z = nz / nz.sum()
        RT = R * T
        if len(idx) == 1:
            return self._puro_TP(T, P, n, idx, especificacion)
        # fase unica de menor G. A system holding a non-volatile species has no single-vapour candidate: that
        # phase cannot hold the species at all, so it is not a state of this inventory (F8b).
        tipos_unicos = ("liquido",) if any(i in self.no_volatiles for i in idx) else ("liquido", "vapor")
        cand = []
        for tipo in tipos_unicos:
            cand.append((float(np.sum(z * self.mu(tipo, T, P, z, idx))), tipo))
        cand.sort()

        def secuencia(fases):
            exploradas = []
            for _ in range(MAX_FASES):
                liquidas = None
                mu_ref = self._mu_comun(T, P, fases, idx)
                tipos_presentes = {t for t, _ in fases}
                pruebas = self.prueba_estabilidad(T, P, mu_ref, idx, incluir_vapor="vapor" not in tipos_presentes)
                exploradas.extend(pruebas)
                liquidas = ([p for p in pruebas if p[0] == "liquido"], self.__dict__.get("_minimos_sin_refinar", []))
                nuevas_pr = _candidatas_nuevas(pruebas, [(t, nf / nf.sum()) for t, nf in fases])
                peor = min(nuevas_pr, key=lambda p: p[2]) if nuevas_pr else (None, None, 0.0)
                if peor[2] >= -TM_INTENTO or len(fases) >= MAX_FASES:
                    break
                nuevas = self._minimizar_G(T, P, fases, (peor[0], peor[1]), nz, idx)
                if nuevas is None:
                    break
                fases, liquidas = nuevas, None
            # certificacion final: with an unchanged phase set its liquid search is the one just done
            mu_ref = self._mu_comun(T, P, fases, idx)
            cert = self.prueba_estabilidad(T, P, mu_ref, idx, incluir_vapor=True, liquidas=liquidas)
            tm_min = min(p[2] for p in cert)
            estado = self._empaquetar(especificacion, T, P, n, idx, fases)
            estado.estabilidad = {"tm_nueva": _tm_nueva(cert + self.__dict__.get("_minimos_sin_refinar", []), fases)}
            return fases, exploradas, cert, tm_min, estado, self._residuo_mu(estado, idx)

        fases, exploradas, cert, tm_min, estado, res_mu = secuencia([(cand[0][1], nz.copy())])
        if max(0.0, -tm_min) > TOL_TM or res_mu > TOL_MU:
            # Junto a un punto invariante (p. ej. a 1e-6 K de un heteroazeotropo) la fase de prueba competidora tiene
            # tm del orden de 1e-8 y la adicion desde la fase unica de menor G puede quedarse en el conjunto vecino.
            # Se repite la secuencia desde las demas fases unicas; se acepta solo un estado certificado. El camino
            # normal (certificado al primer intento) no cambia.
            for _, tipo in cand[1:]:
                alt = secuencia([(tipo, nz.copy())])
                if max(0.0, -alt[3]) <= TOL_TM and alt[5] <= TOL_MU:
                    fases, exploradas, cert, tm_min, estado, res_mu = alt
                    break
        estado.verificaciones["equilibrio"] = (res_mu, TOL_MU,
                                               "max |mu_i^a - mu_i^b|/(R T) entre fases presentes")
        estado.verificaciones["estabilidad"] = (max(0.0, -tm_min), TOL_TM,
                                                "-min tm sobre fases de prueba vapor (minimo analitico) y liquido "
                                                "(malla en el simplex y refinamiento local)")
        estado.estabilidad = {"tm_min": tm_min, "pruebas": len(cert) + len(exploradas),
                              "candidatas": sorted({p[0] for p in cert}),
                              "tm_nueva": estado.estabilidad.get("tm_nueva", math.inf)}
        if (max(0.0, -tm_min) > TOL_TM and res_mu <= TOL_MU and self.no_volatiles and len(fases) == 1
                and fases[0][0] == "liquido" and min(cert, key=lambda q: q[2])[0] == "vapor"
                and all(q[2] >= -TOL_TM for q in cert if q[0] == "liquido")):
            # F8f: the trial vapour lowers the tangent plane, so the liquid is supersaturated -- but by how
            # much of a vapour? Where the answer is smaller than the amount this package calls present
            # (N_AUSENTE), the state IS the liquid alone by its own rule, and refusing it would leave a band
            # of states between 'unstable' and 'too small to hold' with no answer at all. The two numbers are
            # recorded, so nothing is hidden; above that amount `_lv_no_volatil` returns the phase itself.
            # Only the VAPOUR may be the trial outside the band (repair R1): a liquid trial below -TOL_TM is a
            # second liquid of its own size, which this rule says nothing about, and one liquid would then be
            # certified where two belong.
            beta = self._beta_incipiente(T, P, nz, idx)
            if beta is not None and beta <= N_AUSENTE:
                estado.estabilidad["beta_incipiente"] = beta
                estado.verificaciones["estabilidad"] = (
                    0.0, TOL_TM,
                    "-min tm over vapour and liquid trial phases, of which every LIQUID trial is inside the "
                    "band (F8f repair R1) and the vapour trial lowers the tangent plane by %.3g; the vapour "
                    "that implies weighs %.3g of the mixture, at or below the %.3g this package calls present, "
                    "so the phase set is the liquid alone"
                    % (max(0.0, -tm_min), beta, N_AUSENTE))
                return estado
        if max(0.0, -tm_min) > TOL_TM and len(fases) >= MAX_FASES and res_mu <= TOL_MU:
            competidora = min(cert, key=lambda q: q[2])
            raise FueraDeAlcance("no_soportado",
                                 f"A T = {T:.6g} K, P = {P:.6g} Pa el estado con {len(fases)} fases (tope MAX_FASES = "
                                 f"{MAX_FASES}) no es estable: una fase de prueba {competidora[0]} baja el plano tangente "
                                 f"(tm = {competidora[2]:.3g}). Haría falta otra fase; no se publica como estable.",
                                 tope_fases=True)
        if max(0.0, -tm_min) > TOL_TM or res_mu > TOL_MU:
            raise FueraDeAlcance("no_convergente",
                                 f"El equilibrio a T = {T:.6g} K, P = {P:.6g} Pa no se certifica (tm {tm_min:.3g}, "
                                 f"mu {res_mu:.3g}).")
        return estado

    def _mu_comun(self, T, P, fases, idx):
        tipo, nf = fases[0]
        return self.mu(tipo, T, P, nf / nf.sum(), idx)

    def _minimizar_G(self, T, P, fases, nueva, nz, idx):
        """Minimiza G sobre el reparto entre las fases actuales mas la nueva."""
        RT = R * T
        tipos = [t for t, _ in fases] + [nueva[0]]
        if "vapor" in tipos and any(i in self.no_volatiles for i in idx):
            # The generic partition solvers (Gibbs minimization, the equal-potential Newton and its Jacobian)
            # carry one amount per species in EVERY phase, which a vapour that cannot hold the non-volatile
            # species does not. One liquid and one vapour are solved by `_lv_no_volatil` instead, over the
            # volatile species alone; more phases than that are refused with their reason rather than split
            # with an invented trace of the species in the vapour (F8b).
            if tipos == ["liquido", "vapor"]:
                return self._lv_no_volatil(T, P, nueva[1], nz, idx)
            raise FueraDeAlcance(
                "no_soportado",
                f"A T = {T:.6g} K, P = {P:.6g} Pa {len(tipos)} phases separate beside the non-volatile species "
                f"{', '.join(self.cas[i] for i in idx if i in self.no_volatiles)}, one of them a vapour. Only one "
                "liquid with one vapour is solved for such a system; this split is not published (roadmap F8b).",
                vapor_con_no_volatil=True)
        k = len(tipos)
        m = len(idx)
        # semilla: la nueva fase con 10 % de cada especie segun su composicion de prueba
        w = nueva[1]
        add0 = np.minimum(0.1 * nz * w / np.maximum(w, 1e-300) * w / np.max(w), 0.5 * fases[0][1])
        add0 = np.maximum(add0, 1e-9 * nz)

        def separar(vec):
            partes = [vec[a * m:(a + 1) * m] for a in range(k - 1)]
            ultima = nz - np.sum(partes, axis=0)
            return partes + [ultima]

        def G(vec):
            ps = separar(vec)
            tot = 0.0
            for t, nf in zip(tipos, ps):
                nf = np.maximum(nf, 1e-300)
                tot += float(np.sum(nf * self.mu(t, T, P, nf / nf.sum(), idx)))
            return tot / (RT * nz.sum())

        def grad(vec):
            ps = separar(vec)
            mus = [self.mu(t, T, P, np.maximum(nf, 1e-300) / np.maximum(nf, 1e-300).sum(), idx)
                   for t, nf in zip(tipos, ps)]
            return np.concatenate([(mus[a] - mus[-1]) / (RT * nz.sum()) for a in range(k - 1)])
        lo = 1e-14 * np.tile(nz, k - 1)
        cons = [{"type": "ineq", "fun": lambda v: separar(v)[-1] - 1e-14 * nz}]

        def intento(add):
            sem = [nf.copy() for _, nf in fases]
            sem[0] = sem[0] - add
            sem.append(add)
            x0 = np.concatenate(sem[:-1])
            try:
                r = minimize(G, x0, jac=grad, method="SLSQP", bounds=list(zip(lo, np.tile(nz, k - 1))),
                             constraints=cons, options={"ftol": 1e-15, "maxiter": 1000})
            except (FloatingPointError, ValueError):
                return []
            partes = separar(r.x)
            # Las fases que la minimizacion agota se retiran ANTES de pulir: el Newton en ln n no puede
            # tratar una fase de cantidad nula, y el conjunto correcto es el de las fases que quedan.
            quedan = []
            for t, nf in zip(tipos, partes):
                if nf.sum() <= 1e-9 * nz.sum():
                    continue
                # Una fase que la minimizacion lleva a la composicion de otra del mismo tipo es la MISMA fase
                # (solucion trivial: la minimizacion la vacia por ese camino); se funden y el conjunto sigue.
                for k2, (t2, nf2) in enumerate(quedan):
                    if t == t2 and np.max(np.abs(nf / nf.sum() - nf2 / nf2.sum())) < 1e-3:
                        quedan[k2] = (t2, nf2 + nf)
                        break
                else:
                    quedan.append((t, nf))
            return quedan
        quedan = intento(add0)
        if len(quedan) < 2:
            # La semilla pequena puede caer en la cuenca de la solucion trivial (la fase nueva se funde con la
            # existente) aunque la prueba de estabilidad haya encontrado tm < 0: p. ej. 6 especies con una fase
            # de prueba casi pura y diluida, donde la fase nueva en equilibrio es ~0.1 % del inventario y la
            # semilla del 10 % la sobredimensiona. Se reintenta con la fase nueva ya formada (fraccion beta del
            # inventario con la composicion de prueba, sin superar el 90 % de la fase donante). El camino
            # normal (separa al primer intento) no cambia.
            # A newly stable phase can have a very small lever-rule amount.
            # Try smaller *initial guesses* as well; accepted amounts still come
            # from Gibbs minimization, equality polishing and stability checks.
            for beta in (1e-3, 1e-4, 1e-5, 1e-6, 0.05, 0.2, 0.5):
                add = np.maximum(np.minimum(beta * nz.sum() * w, 0.9 * fases[0][1]), 1e-9 * nz)
                quedan = intento(add)
                if len(quedan) >= 2:
                    break
        def directo():
            """Next to a phase boundary the new phase can be ~1e-8 mol: its G gain (~ amount x tm, of order 1e-17 RT n)
            is below the minimizer's resolution, which leaves it at ~0 (dropped) or at a poor composition from which
            the polish collapses to the trivial split, so the state was published as one phase within the TOL_TM band
            (F9-R9). The equal-potential Newton resolves such amounts when seeded with the trial composition at small
            amounts. The caller still certifies the result by the tangent-plane test; a trivial or non-converged split
            is rejected below as before."""
            if len(fases) != 1:
                return None
            for beta in (1e-6, 1e-8, 1e-10):
                add = np.minimum(beta * nz.sum() * w, 0.5 * fases[0][1])
                if not np.all(add > 0):
                    continue
                ps = self._pulir(T, P, tipos, [fases[0][1] - add, add], nz, idx)
                if ps is not None and all(p.min() > 0 for p in ps) and \
                        self._res_partes(T, P, tipos, ps, idx) <= TOL_MU:
                    return list(zip(tipos, ps))
            return None
        if len(quedan) < 2:
            quedan = directo() or quedan
        if len(quedan) < 2:
            return None
        tipos_q = [t for t, _ in quedan]
        partes = self._pulir(T, P, tipos_q, [nf for _, nf in quedan], nz, idx)
        if (partes is None or self._res_partes(T, P, tipos_q, partes, idx) > TOL_MU) and len(quedan) > 2:
            # Sin solucion con todas las fases (p. ej. tres fases de un binario fuera de su T invariante:
            # la minimizacion deja una fase diminuta que el Newton no puede igualar). Se prueba cada
            # subconjunto sin una de ellas y se queda el de menor G que converge.
            mejor = None
            for quitar in range(len(quedan)):
                sub = [q for k2, q in enumerate(quedan) if k2 != quitar]
                tipos_s = [t for t, _ in sub]
                ps = self._pulir(T, P, tipos_s, [nf for _, nf in sub], nz, idx)
                if ps is None or self._res_partes(T, P, tipos_s, ps, idx) > TOL_MU:
                    continue
                g = sum(float(np.sum(nf * self.mu(t, T, P, nf / nf.sum(), idx))) for t, nf in zip(tipos_s, ps))
                if mejor is None or g < mejor[0]:
                    mejor = (g, tipos_s, ps)
            if mejor is not None:
                _, tipos_q, partes = mejor
        if partes is None or self._res_partes(T, P, tipos_q, partes, idx) > TOL_MU:
            alternativa = directo()
            if alternativa is not None:
                tipos_q, partes = [t for t, _ in alternativa], [nf for _, nf in alternativa]
        if partes is None or self._res_partes(T, P, tipos_q, partes, idx) > TOL_MU:
            # El reparto no converge: tipicamente la fase nueva quiere anularse (a ~1e-12 K de una
            # frontera, cantidad ~1e-9 mol y ln n -> -inf). Se descarta y el conjunto previo se certifica
            # por la prueba de plano tangente (tm >= -TOL_TM), sin publicar un reparto no convergido.
            return None
        # descartar fases agotadas o duplicadas (solucion trivial)
        sal = []
        for t, nf in zip(tipos_q, partes):
            if nf.sum() <= 1e-12 * nz.sum():
                continue
            x = nf / nf.sum()
            if any(t == t2 and np.max(np.abs(x - nf2 / nf2.sum())) < 1e-6 for t2, nf2 in sal):
                return None
            sal.append((t, nf))
        if len(sal) < 2:
            return None
        return sal

    def _pulir(self, T, P, tipos, partes, nz, idx):
        """Newton sobre mu_i^a = mu_i^resto (en ln n para mantener positividad). La fase que se obtiene
        por diferencia (n - sum de las demas) es la MAS abundante: si fuera una fase diminuta, restar
        cantidades grandes destruiria su precision (fracciones de fase de 1e-7 junto a una frontera)."""
        orden = sorted(range(len(tipos)), key=lambda a: float(np.sum(partes[a])))
        if orden != list(range(len(tipos))):
            res = self._pulir(T, P, [tipos[a] for a in orden], [partes[a] for a in orden], nz, idx)
            if res is None:
                return None
            sal = [None] * len(tipos)
            for pos, a in enumerate(orden):
                sal[a] = res[pos]
            return sal
        RT = R * T
        k, m = len(tipos), len(idx)
        if any(p.min() <= 0 for p in partes):
            partes = [np.maximum(p, 1e-14 * nz) for p in partes[:-1]] + [None]
            partes[-1] = nz - np.sum(partes[:-1], axis=0)
            # A non-positive dependent phase left by an exact-zero trace is handled by the fallback below.
        z = np.log(np.concatenate(partes[:-1]))
        if _trial_phase_amounts(z, nz) is None:
            # The seed itself must be decodable. A trace left at the minimization's bound (0 or 1e-14 n,
            # subnormal for n ~ 1e-300) gives a phase share that underflows, or puts almost all of the species in
            # the independent phases so that the log/exp round trip (relative error ~ |ln n| eps ~ 1e-13) decodes
            # the dependent phase as negative; a tiny share also makes the Jacobian singular in practice. Species
            # with a share below 1e-6 in a phase restart with the same composition in every phase; Newton then
            # solves their partition. Only the initial guess changes; the solved state is still accepted only by
            # the equality and stability checks.
            independientes = np.sum(partes[:-1], axis=0)
            totales = np.array([p.sum() for p in partes[:-1]] + [float(np.sum(nz - independientes))])
            if totales.min() <= 0:
                return None
            reparto = totales / totales.sum()
            sin_reparto = (independientes > (1.0 - 1e-6) * nz) | np.any(
                [p < 1e-6 * nz for p in partes[:-1]], axis=0)
            partes = [np.where(sin_reparto, reparto[a] * nz, p) for a, p in enumerate(partes[:-1])] + [None]
            z = np.log(np.concatenate(partes[:-1]))
            if _trial_phase_amounts(z, nz) is None:
                return None

        def F(zv):
            phases = _trial_phase_amounts(zv, nz)
            if phases is None:
                return None
            try:
                with np.errstate(over="raise", invalid="raise", divide="raise"):
                    mus = [self.mu(t, T, P, p / p.sum(), idx) for t, p in zip(tipos, phases)]
                    residual = np.concatenate([(mus[a] - mus[-1]) / RT for a in range(k - 1)])
            except (FloatingPointError, ValueError, OverflowError):
                return None
            return residual if np.all(np.isfinite(residual)) else None
        f = F(z)
        if f is None:
            return None
        for _ in range(60):
            if np.max(np.abs(f)) < 1e-14:
                break
            J = self._jacobiano_reparto(T, P, tipos, z, nz, idx, m, k)
            if J is None:
                return None
            try:
                paso = np.linalg.solve(J, -f)
            except np.linalg.LinAlgError:
                break
            a = 1.0
            mejorado = False
            for _ in range(30):
                zn = z + a * paso
                fn = F(zn)
                if fn is not None and np.max(np.abs(fn)) < np.max(np.abs(f)):
                    z, f, mejorado = zn, fn, True
                    break
                a *= 0.5
            if not mejorado:
                break
        ps = [np.exp(z[a * m:(a + 1) * m]) for a in range(k - 1)]
        return ps + [nz - np.sum(ps, axis=0)]

    def _lv_no_volatil(self, T, P, w_vapor, nz, idx):
        """One liquid and one vapour when a non-volatile species is present (F8b).

        The species has no vapour pressure, so its amount in the vapour is not a small number to be solved for:
        it is exactly zero, and the equilibrium conditions mu_i^V = mu_i^L exist only for the volatile species.
        The unknowns are therefore ln v_k of the volatile species alone, and the liquid takes the rest, the whole
        of the non-volatile species included. Newton on those conditions with a central-difference Jacobian; the
        system is small (one unknown per volatile species) and its residual is the same one the caller certifies.
        Returns [(tipo, amounts over idx)] with an exact zero in the vapour, or None, which leaves the caller's
        tangent-plane certification to reject or accept the single liquid as before."""
        iv = self._idx_vapor(idx)
        if not iv:
            return None
        pos = {i: k for k, i in enumerate(idx)}
        kv = [pos[i] for i in iv]                 # positions, within idx, of the species the vapour can hold
        RT = R * T
        m = len(idx)

        def fases_de(v):
            """(liquid, vapour) amounts over idx from the vapour's volatile amounts v."""
            nv = np.zeros(m)
            nv[kv] = v
            return nz - nv, nv

        def residuo(v):
            nl, nv = fases_de(v)
            if nl.min() <= 0 or v.min() <= 0:
                return None
            try:
                with np.errstate(over="raise", invalid="raise", divide="raise"):
                    mu_l = self.mu("liquido", T, P, nl / nl.sum(), idx)
                    mu_v = self.mu("vapor", T, P, v / v.sum(), iv)
                    r = (mu_v - mu_l[kv]) / RT
            except (FloatingPointError, ValueError, OverflowError):
                return None
            return r if np.all(np.isfinite(r)) else None

        semillas = []
        for beta in (0.1, 1e-3, 1e-5, 0.5, 1e-7):
            w = np.asarray(w_vapor, dtype=float)[kv]
            if not np.all(w >= 0) or not w.sum() > 0:
                continue
            v0 = beta * float(np.sum(nz[kv])) * w / w.sum()
            v0 = np.minimum(np.maximum(v0, 1e-12 * nz[kv]), 0.999 * nz[kv])
            semillas.append(v0)
        for v0 in semillas:
            v, f = v0.copy(), residuo(v0)
            if f is None:
                continue
            for _ in range(80):
                if np.max(np.abs(f)) < 1e-14:
                    break
                z = np.log(v)
                J = np.empty((len(v), len(v)))
                ok = True
                for j in range(len(v)):
                    d = 1e-6
                    zp, zm = z.copy(), z.copy()
                    zp[j] += d
                    zm[j] -= d
                    rp, rm = residuo(np.exp(zp)), residuo(np.exp(zm))
                    if rp is None or rm is None:
                        ok = False
                        break
                    J[:, j] = (rp - rm) / (2 * d)
                if not ok:
                    break
                try:
                    paso = np.linalg.solve(J, -f)
                except np.linalg.LinAlgError:
                    break
                a, mejorado = 1.0, False
                for _ in range(40):
                    vn = v * np.exp(a * paso)
                    fn = residuo(vn)
                    if fn is not None and np.max(np.abs(fn)) < np.max(np.abs(f)):
                        v, f, mejorado = vn, fn, True
                        break
                    a *= 0.5
                if not mejorado:
                    break
            if np.max(np.abs(f)) > TOL_MU:
                continue
            nl, nv = fases_de(v)
            if nl.min() <= 0 or nv[kv].min() <= 0:
                continue
            if nv.sum() <= N_AUSENTE * nz.sum() or nl.sum() <= N_AUSENTE * nz.sum():
                continue
            return [("liquido", nl), ("vapor", nv)]
        # Nothing above reached a vapour: either there is none, or it is so small that its species amounts
        # cannot be solved for. `_beta_incipiente` decides which, from the amount alone (F8f).
        beta = self._beta_incipiente(T, P, nz, idx)
        if beta is None or beta <= N_AUSENTE:
            return None
        return self._reparto_incipiente(T, P, nz, idx, beta)

    def _beta_incipiente(self, T, P, nz, idx):
        """Moles of vapour per mole of mixture at a liquid that is only just supersaturated, or None (F8f).

        `_lv_no_volatil` solves for the AMOUNTS of the vapour, which is the right unknown while the vapour is a
        phase of its own. At a bubble point it is not: the answer there is a vapour of about
        |tm| x_g / (y_g (y_g - x_g)) of the mixture -- 9e-13 for a mash just over the carbon dioxide saturation
        of the fermenter, under a millionth of a mole in 865 000 -- and that direction of the Newton's
        Jacobian scales as beta/x, so a central difference of 1e-6 in ln v is pure rounding there and no step
        improves the residual. Below about 1e-6 mol it returned nothing at all and the caller was left with a
        liquid its own tangent-plane test refuses.

        The amount and the composition are separated instead. The vapour of this package is ideal, so the
        liquid alone fixes the unnormalised fraction of every volatile species from the equality of
        potentials,

            ln yhat_i = (mu_i^L(x) - g_i^ig0(T, P)) / (R T) - ln(P / P0),

        and S(beta) = sum_i yhat_i - 1 is a function of the amount alone (the composition is yhat / sum yhat,
        a fixed point reached in one step, because yhat does not depend on it). S(0) is exactly -tm of the
        vapour trial of `prueba_estabilidad`, so S(0) > 0 is the supersaturated liquid and nothing else, and
        the amount of vapour is the root of S, bracketed from zero upwards and solved in ln beta, where the
        problem is well conditioned. At the measured state the split it returns satisfies
        mu_i^V = mu_i^L to 7e-16 of R T, which is four orders inside TOL_MU.

        The root is returned whatever its size; the caller decides. Above `N_AUSENTE` the vapour is a phase
        this package calls present and `_lv_no_volatil` returns the split; at or below it the same package
        calls such a phase absent, so the state is the liquid alone and `equilibrio_TP` certifies it with both
        numbers recorded. The smallest root double precision resolves is a few ulps of the liquid amounts,
        about 1.8e-15 of the mixture (below that `nz - nv` is `nz` again), and that is 560 times smaller than
        `N_AUSENTE`, so the present/absent decision is never made on unresolvable arithmetic.
        """
        iv = self._idx_vapor(idx)
        if not iv:
            return None
        nz = np.asarray(nz, dtype=float)
        if nz.min() <= 0 or not nz.sum() > 0:
            return None
        pos = {i: k for k, i in enumerate(idx)}
        kv = [pos[i] for i in iv]
        N = float(nz.sum())
        gig, _ = self._g_puros(T, P)
        lnP = math.log(P / P0)

        def fracciones(x):
            """yhat_i of every volatile species: what the vapour must hold to share the liquid's potentials."""
            mu_l = self.mu("liquido", T, P, x, idx)
            with np.errstate(over="raise", invalid="raise", divide="raise"):
                return np.exp((mu_l[kv] - gig[iv]) / (R * T) - lnP)

        try:
            hat = fracciones(nz / N)
        except (FloatingPointError, ValueError, OverflowError):
            return None
        total = float(hat.sum())
        if not math.isfinite(total) or not total > 1.0:
            return None                      # the liquid alone is stable at this T and P: no vapour to add
        y0 = hat / total

        def exceso(beta):
            """S(beta), or None off the domain. Deterministic: the composition starts from the liquid's own
            trial every time, so the bracket and the root solver see exactly the same function."""
            punto = _punto_fijo(fracciones, nz, idx, kv, N, beta, y0)
            return None if punto is None else punto[1] - 1.0

        lo, hi = _BETA_RESOLUBLE, None
        beta = lo
        while beta < 0.5:
            valor = exceso(beta)
            if valor is None:
                break
            if valor < 0.0:
                hi = beta
                break
            lo = beta
            beta *= 4.0
        s_lo, s_hi = (exceso(lo), exceso(hi)) if hi is not None else (None, None)
        if s_lo is None or s_hi is None or not s_lo > 0.0 > s_hi:
            return None                      # no amount of this vapour balances the liquid: not this structure
        try:
            raiz = brentq(lambda z: exceso(math.exp(z)), math.log(lo), math.log(hi), xtol=1e-13, rtol=8.9e-16)
        except (ValueError, FloatingPointError, OverflowError):
            return None
        beta = math.exp(raiz)
        return beta if _BETA_RESOLUBLE <= beta < 1.0 else None

    def _reparto_incipiente(self, T, P, nz, idx, beta):
        """The two phases at a known vapour fraction `beta` (F8f), or None when they are not resolvable."""
        iv = self._idx_vapor(idx)
        pos = {i: k for k, i in enumerate(idx)}
        kv = [pos[i] for i in iv]
        nz = np.asarray(nz, dtype=float)
        N = float(nz.sum())
        gig, _ = self._g_puros(T, P)
        lnP = math.log(P / P0)

        def fracciones(x):
            mu_l = self.mu("liquido", T, P, x, idx)
            with np.errstate(over="raise", invalid="raise", divide="raise"):
                return np.exp((mu_l[kv] - gig[iv]) / (R * T) - lnP)

        try:
            hat = fracciones(nz / N)
        except (FloatingPointError, ValueError, OverflowError):
            return None
        total = float(hat.sum())
        if not math.isfinite(total) or total <= 0:
            return None
        punto = _punto_fijo(fracciones, nz, idx, kv, N, beta, hat / total)
        if punto is None:
            return None
        y = punto[0]
        nv = np.zeros(len(idx))
        nv[kv] = beta * N * y
        nl = nz - nv
        if nl.min() <= 0 or nv[kv].min() <= 0 or np.array_equal(nl, nz):
            return None                      # the vapour does not change the liquid by one ulp: one phase
        return [("liquido", nl), ("vapor", nv)]

    def _res_partes(self, T, P, tipos, partes, idx):
        """max |mu_i^a - mu_i^b|/(R T) entre las fases dadas como cantidades (inf si alguna no es positiva)."""
        if any(p.min() <= 0 for p in partes):
            return math.inf
        mus = [self.mu(t, T, P, p / p.sum(), idx) for t, p in zip(tipos, partes)]
        return float(max(np.max(np.abs(m - mus[0])) for m in mus[1:]) / (R * T))

    def _residuo_mu(self, estado, idx):
        if len(estado.fases) < 2:
            return 0.0
        RT = R * estado.T
        # The equality of potentials is a condition only for species present in BOTH phases. A non-volatile
        # species is absent from the vapour, so it has no such condition and its mu there is nan: the comparison
        # runs over the common support (F8b). Without a vapour phase, or without such a species, idx is unchanged.
        comun = idx
        if self.no_volatiles and any(f.tipo == "vapor" for f in estado.fases):
            comun = self._idx_vapor(idx)
        ref = estado.fases[0].mu[comun]
        return float(max(np.max(np.abs(f.mu[comun] - ref)) for f in estado.fases[1:]) / RT)

    def _empaquetar(self, espec, T, P, n, idx, fases):
        fases = self._unir_iguales(fases)
        objs = []
        nliq = sum(1 for t, _ in fases if t == "liquido")
        orden = sorted(fases, key=lambda tf: (tf[0] != "vapor", 0))
        # IDs: vapor-1; liquidos por densidad masica decreciente: liquido-1 el mas denso (convencion estatica)
        liqs = [nf for t, nf in fases if t == "liquido"]
        dens = []
        for nf in liqs:
            x = nf / nf.sum()
            if self.gases and self.paquete.liquido != "solvent_solute":
                # the limit of the linear law, the smallest of those the present solutes declare (F8c: a pair may
                # carry one of its own, as CO2 in water does; the others use the module's DILUTE_LIMIT)
                dissolved = sum(x[k] for k, i in enumerate(idx) if i in self.gases)
                limite = min((self.gases[i].limite_dilucion for i in idx if i in self.gases), default=math.inf)
                if dissolved > limite:
                    raise FueraDeAlcance("no_soportado", f"The liquid holds a mole fraction {dissolved:.3g} of dissolved "
                                         f"gas, above the {limite:g} limit of the linear Henry law.",
                                         limite_dilucion=True)
            # F8e repairs R2 and R3: the declared limits are NOT applied here. `_empaquetar` builds every
            # intermediate state a search evaluates, so judging them here refused answers that are themselves
            # inside every band, only because the road to them is not. `_limites_estado` judges the state the
            # operation returns, at the boundary.
            dens.append(float(np.sum(x * self.M[idx]) / np.sum(x * self.vL[idx])))
        orden_l = sorted(range(len(liqs)), key=lambda k: -dens[k])
        for t, nf in fases:
            if t == "vapor":
                # A vapour that holds a non-volatile species is impossible: its amount vector carries an exact
                # zero there and the phase is built over the volatile part of the index, so x is published as a
                # true zero instead of a logarithm of an invented trace (F8b).
                iv = self._idx_vapor(idx)
                if len(iv) != len(idx):
                    pos = {i: k for k, i in enumerate(idx)}
                    objs.append(self.fase("vapor-1", "vapor", T, P, np.asarray(nf)[[pos[i] for i in iv]], iv))
                else:
                    objs.append(self.fase("vapor-1", "vapor", T, P, nf, idx))
        for pos, k in enumerate(orden_l):
            objs.append(self.fase(f"liquido-{pos + 1}", "liquido", T, P, liqs[k], idx))
        e = EstadoMezcla(especificacion=espec, T=T, P=P, especies=self.cas, n=np.asarray(n, dtype=float),
                         fases=objs)
        res = float(np.max(np.abs(sum(f.n * f.x for f in objs) - n)) / n.sum())
        e.verificaciones["reconstruccion_material"] = (res, 1e-12, "max |sum_a n^a x_i^a - n_i| / n")
        return e

    @staticmethod
    def _unir_iguales(fases, tol=1e-10):
        """Join phases of the same kind whose compositions are the same phase (F8e, new item V1).

        Near a pure component the two-phase band is narrower than the stability test can resolve, so
        `_isobaric_by_phase_amounts` seeds the Newton with the phases of the states on both sides of the root.
        Those two vapours differ by more than the seed's own 1e-5 at the SEED and collapse onto each other at
        the SOLUTION: the reviewer found a state of 12.9 + 148.8 mol carrying two vapours whose compositions
        agreed to 1.6e-20 and whose molar enthalpies were equal to the last bit. Two phases of one kind and one
        composition are one phase, and the Newton has no equation that fixes the split between them, so which
        amounts come out is arbitrary: a consumer that keeps one of them (as the derived closure does) reads an
        amount that is simply wrong.

        The join is on the AMOUNT VECTORS, before any phase object exists, so the state is built exactly as if
        the flash had produced the joined phase: the material balance is a vector sum and stays exact, the ids
        are assigned once, and h, s, v, g and mu are computed once from the joined amounts rather than averaged.
        `tol` is far below the 1e-5 that tells two seeds apart and far above the 1e-20 observed, so a real
        liquid-liquid split is never joined. A state with no such pair is returned unchanged, element for
        element, which is why no older result moves by one bit."""
        if len(fases) < 2:
            return fases
        salida = []
        for tipo, nf in fases:
            nf = np.asarray(nf, dtype=float)
            x = nf / nf.sum() if nf.sum() > 0 else nf
            for q, (t0, n0) in enumerate(salida):
                x0 = n0 / n0.sum() if n0.sum() > 0 else n0
                if t0 == tipo and float(np.max(np.abs(x - x0))) <= tol:
                    salida[q] = (t0, n0 + nf)
                    break
            else:
                salida.append((tipo, nf))
        return salida if len(salida) != len(fases) else fases

    # --- componente puro -----------------------------------------------------------
    def P_saturacion(self, T, i):
        """P de coexistencia del componente puro i a T en este modelo (con Poynting)."""
        self._exigir_vapor("A pure-component saturation pressure")
        self._exigir_volatil("A pure-component saturation pressure", [i])
        if i in self.gases:
            self._modelo_sub([i])      # a permanent gas alone has no saturation: rejected with its reason
        e = self.esp[i]
        f = lambda P: e.g_L(T, P) - (e.g_ig0(T) + R * T * math.log(P / P0))
        Ps = e.Psat(T)
        return brentq(f, Ps * 0.5, Ps * 2.0, xtol=1e-300, rtol=1e-15)

    def _puro_TP(self, T, P, n, idx, espec, lado=None):
        """lado: fase ya conocida por quien llama (busqueda isobara a un lado de Tsat(P)). Sin el, dentro de la
        banda |P/Pe - 1| <= 1e-6 el TP es ambiguo y se rechaza; con el, se evalua esa fase (bien definida)."""
        i = idx[0]
        if i in self.no_volatiles:
            # A non-volatile species alone: the liquid is the only phase it has in this engine, so there is no
            # saturation pressure to place T against and no vapour to compare its tangent plane with. The same
            # single admission rule let it in (F9-R3), and its pure limit is that liquid, declared as such.
            e = self._empaquetar(espec, T, P, n, idx, [("liquido", n[idx])])
            e.verificaciones["equilibrio"] = (0.0, TOL_MU, "una fase")
            e.estabilidad = {"tm_min": math.inf, "pruebas": 0, "candidatas": ["liquido"], "tm_nueva": math.inf,
                             "sin_vapor": self.esp[i].no_volatil}
            return e
        Pe = self.P_saturacion(T, i)
        if lado is None and abs(P / Pe - 1.0) <= 1e-6:
            raise FueraDeAlcance("saturacion", f"Componente puro en saturación a {T:.6g} K (Psat = {Pe:.9g} Pa): T y "
                                 "P no determinan el reparto.")
        tipo = lado or ("liquido" if P > Pe else "vapor")
        e = self._empaquetar(espec, T, P, n, idx, [(tipo, n[idx])])
        RT = R * T
        g_otra = (self.mu("vapor" if tipo == "liquido" else "liquido", T, P, [1.0], idx)[0] - e.fases[0].mu[i]) / RT
        e.verificaciones["equilibrio"] = (0.0, TOL_MU, "una fase")
        e.verificaciones["estabilidad"] = (max(0.0, -g_otra), TOL_TM, "g de la otra fase pura frente a la presente")
        e.estabilidad = {"tm_min": g_otra, "pruebas": 1, "candidatas": ["liquido", "vapor"], "tm_nueva": g_otra}
        return e

    # --- operaciones energeticas -------------------------------------------------------
    def _mesetas(self, T, P, n, y_nombre, objetivo):
        """Estado en una meseta (componente puro o azeotropo exacto): las fases
        coexistentes tienen la composicion global y la fraccion sale de la palanca."""
        idx = [i for i in range(len(n)) if n[i] > 0]
        nz = n[idx]
        fL = self.fase("liquido-1", "liquido", T, P, nz, idx)
        fV = self.fase("vapor-1", "vapor", T, P, nz, idx)
        yL = fL.h if y_nombre == "h" else fL.h - P * fL.v
        yV = fV.h if y_nombre == "h" else fV.h - P * fV.v
        N = nz.sum()
        beta = (objetivo / N - yL) / (yV - yL)
        if not -1e-12 <= beta <= 1 + 1e-12:
            return None
        beta = min(max(beta, 0.0), 1.0)
        fases = [t for t in (("liquido", (1 - beta) * nz), ("vapor", beta * nz)) if t[1].sum() > 0]
        e = self._empaquetar("meseta", T, P, n, idx, fases)
        # certificacion: igualdad de mu entre liquido y vapor de la misma composicion y prueba de plano
        # tangente con esa mu comun (como cualquier otro estado)
        RT = R * T
        res_mu = float(np.max(np.abs(fL.mu[idx] - fV.mu[idx])) / RT)
        pr = self.prueba_estabilidad(T, P, fL.mu[idx], idx, incluir_vapor=True)
        tm_min = min(q[2] for q in pr)
        e.verificaciones["equilibrio"] = (res_mu, max(TOL_MU, 1e-9),
                                          "meseta: max |mu_i^L - mu_i^V|/(R T) con la composicion global en ambas fases")
        e.verificaciones["estabilidad"] = (max(0.0, -tm_min), TOL_TM,
                                           "-min tm sobre fases de prueba vapor y liquido con la mu de la meseta")
        e.estabilidad = {"tm_min": tm_min, "pruebas": len(pr), "candidatas": ["liquido", "vapor"]}
        if res_mu > 1e-7 or tm_min < -TOL_TM:
            return None          # no es una meseta (componente puro o azeotropo exacto)
        return e

    def equilibrio_isobaro(self, P, n, y_nombre, objetivo, espec, semilla=None):
        """PH (y = H total, J) o UP (y = U total, J) a P dada. Con `semilla` (estado cercano, p. ej. el de la
        etapa anterior del integrador) la busqueda en T empieza en un intervalo alrededor de su T que se
        ensancha hasta encerrar la raiz, y cada TP de la busqueda parte de la evaluacion previa (flash con
        semilla y prueba de estabilidad, con caida al TP completo). La raiz, la certificacion y las mesetas
        son las mismas que sin semilla; solo cambia el coste."""
        self._exigir_vapor("An isobaric phase-equilibrium flash")
        n = np.asarray(n, dtype=float)
        T_lo, T_hi = self.T_rango
        self.dominio(T_lo, P)
        idx = [i for i in range(len(n)) if n[i] > 0]
        Ts_puro = [None]
        lado_puro = None
        if len(idx) == 1:
            # Componente puro: meseta explicita en Tsat(P) (palanca); fuera de ella, una fase
            # con T a un lado u otro de Tsat (TP alli esta bien determinado).
            Ts = self.T_saturacion(P, idx[0])
            Ts_puro[0] = Ts
            if Ts is not None:
                e = self._mesetas(Ts, P, n, y_nombre, objetivo)
                if e is not None:
                    return self._recalificar(e, espec)
                f = self.fase("x", "liquido", Ts, P, n[idx], idx)
                yL = f.n * (f.h if y_nombre == "h" else f.h - P * f.v)
                # el intervalo termina en Ts mismo, evaluado con la fase de su lado: un extremo Ts(1 -+ 1e-9)
                # dejaba fuera los estados de una fase entre el y Ts (H a menos de ~1e-9 |H| de la meseta)
                if objetivo < yL:
                    T_hi, lado_puro = Ts, "liquido"
                else:
                    T_lo, lado_puro = Ts, "vapor"

        ult = {}
        previa = [semilla if semilla is not None and len(idx) > 1 else None]

        def Y(T):
            if lado_puro is not None:
                # componente puro a un lado conocido de Tsat(P): dentro de la banda de saturacion del TP
                # (|P/Pe-1| <= 1e-6, ~1e-7 relativo en T), y en Ts mismo, el lado no es ambiguo
                lado = "liquido" if T < Ts_puro[0] else "vapor" if T > Ts_puro[0] else lado_puro
                e = self._puro_TP(T, P, n, idx, "TP", lado=lado)
                ult[T] = e
                return (e.H if y_nombre == "h" else e.U) - objetivo
            if previa[0] is not None:
                try:
                    e = self.flash_rapido("TP", T, P, n, previa[0])
                except FueraDeAlcance as x:
                    if x.motivo != "saturacion":
                        raise
                    e = self._TP_seguro(T, P, n)
                previa[0] = e
            else:
                e = self._TP_seguro(T, P, n)
            ult[T] = e
            return (e.H if y_nombre == "h" else e.U) - objetivo
        if previa[0] is not None and T_lo < semilla.T < T_hi:
            # intervalo local alrededor de la semilla, ensanchado x4 hasta encerrar la raiz o tocar el dominio
            d = 0.25
            while True:
                a_, b_ = max(T_lo, semilla.T - d), min(T_hi, semilla.T + d)
                previa[0] = semilla
                fa = Y(a_)
                previa[0] = semilla
                fb = Y(b_)
                if (fa <= 0 <= fb) or (a_ == T_lo and b_ == T_hi):
                    break
                d *= 4
            T_lo, T_hi, f_lo, f_hi = a_, b_, fa, fb
        else:
            f_lo, f_hi = Y(T_lo), Y(T_hi)
        if f_lo > 0 or f_hi < 0:
            raise FueraDeAlcance("fuera_de_dominio", f"Ningún estado con {y_nombre.upper()} = {objetivo:.9g} J a "
                                 f"P = {P:.6g} Pa tiene T en el dominio [{T_lo:.6g}, {T_hi:.6g}] K.", T_fuera=True)
        if f_lo == 0:
            return self._recalificar(ult[T_lo], espec)
        if f_hi == 0:
            return self._recalificar(ult[T_hi], espec)
        # Brent: la propiedad de equilibrio es creciente y continua en T salvo en una meseta (componente
        # puro o azeotropo exacto), donde salta; ahi Brent converge al salto y se aplica la palanca.
        try:
            T = brentq(Y, T_lo, T_hi, xtol=1e-300, rtol=4.5e-16 * 4, maxiter=500)
        except FueraDeAlcance as x:
            # A two-phase band narrower than the stability-test resolution (near-pure mixture) can prevent
            # certifying an intermediate TP state; the target state is then sought in phase amounts.
            if x.motivo != "no_convergente":
                raise
            e = self._isobaric_by_phase_amounts(P, n, y_nombre, objetivo, espec, ult)
            if e is None:
                raise
            return self._recalificar(e, espec)
        e = ult.get(T) or self._TP_seguro(T, P, n)
        tolerancia = 1e-10 * max(abs(objetivo), R * T * n.sum())
        if abs((e.H if y_nombre == "h" else e.U) - objetivo) <= tolerancia:
            return self._recalificar(e, espec)
        e = self._mesetas(T, P, n, "h" if y_nombre == "h" else "u", objetivo)
        if e is None:
            e = self._meseta_general(T, P, n, "T", y_nombre, objetivo)
        if e is None:
            e = self._isobaric_by_phase_amounts(P, n, y_nombre, objetivo, espec, ult)
        if e is None:
            raise FueraDeAlcance("no_convergente", f"{espec}: la búsqueda en T no converge ni es una meseta.")
        return self._recalificar(e, espec)

    def _isobaric_by_phase_amounts(self, P, n, y_name, target, spec, evaluated):
        """PH/UP when T is ill-conditioned. For a near-pure mixture the two-phase band is about trace x K wide
        and dY/dT grows without bound: two adjacent floating-point temperatures bracket the root while neither
        meets the tolerance. With T and the phase amounts as unknowns (the flash_rapido Newton: equal chemical
        potentials plus the energy constraint) the problem is well conditioned. The seed uses the phases of
        the evaluated states on both sides of the root. Only a state that passes all of its verifications and
        meets the target with the T-search tolerance is accepted; otherwise None, and the caller keeps its
        diagnostic."""
        idx = [i for i in range(len(n)) if n[i] > 0]
        if len(idx) < 2:
            return None
        offset = lambda e: (e.H if y_name == "h" else e.U) - target
        below = [T for T, e in evaluated.items() if offset(e) < 0]
        above = [T for T, e in evaluated.items() if offset(e) > 0]
        if not below or not above:
            return None
        sides = (evaluated[max(below)], evaluated[min(above)])
        phases = []
        for e in sides:
            for f in e.fases:
                x = f.x[idx]
                if not any(t == f.tipo and np.max(np.abs(x - x0)) < 1e-5 for t, x0 in phases):
                    phases.append((f.tipo, x))
        if len(phases) < 2 or len(phases) > MAX_FASES:
            return None
        nz = n[idx]
        T0 = 0.5 * (sides[0].T + sides[1].T)
        # A side state that already holds every phase is the closest seed (e.g. just past a bubble point, a vapor
        # of order 1e-10 mol; an equal split would start the Newton about 0.5 mol away). The equal split remains
        # the fallback.
        # F8d (1 January 2027): the fallback seed is built LAZILY. It used to be constructed here, before the
        # loop, so that a failure building it escaped even when a side state was a usable seed - which is what
        # happened with a non-volatile species, because `_semilla_de` asked for the vapour potential of a
        # species that has none. `_semilla_de` no longer does that, and the seed is still built only when it is
        # reached, so nothing this function does not use can make it fail.
        seeds = [(lambda s=s: s) for s in sides if len(s.fases) == len(phases)]
        seeds.append(lambda: self._semilla_de(T0, P, n, idx,
                                              [(t, x * nz.sum() / len(phases)) for t, x in phases]))
        for construir in seeds:
            try:
                seed = construir()
            except (FaltaParametro, FueraDeAlcance, FloatingPointError, ValueError):
                continue
            e = None
            for _ in range(3):
                try:
                    e = self._newton(spec, P, target, n, seed, escala_objetivo=True)
                    break
                except _NuevaSemilla as retry:
                    seed = retry.semilla
                except (_Completo, FueraDeAlcance, np.linalg.LinAlgError, FloatingPointError, OverflowError,
                        ValueError):
                    e = None
                    break
            if e is None or abs(offset(e)) > 1e-10 * max(abs(target), R * e.T * n.sum()):
                continue
            if any(not (residual <= tolerance) for residual, tolerance, _ in e.verificaciones.values()):
                continue
            return e
        return None

    def _recalificar(self, e, espec):
        e.especificacion = espec
        return e

    def _TP_seguro(self, T, P, n):
        try:
            return self.equilibrio_TP(T, P, n)
        except FueraDeAlcance as x:
            if x.motivo == "saturacion":     # T exactamente en la meseta: cualquier lado sirve para buscar
                return self.equilibrio_TP(T * (1 + 1e-12), P, n)
            raise

    def equilibrio_PH(self, P, H, n, semilla=None):
        return self.equilibrio_isobaro(P, n, "h", H, "PH", semilla=semilla)

    def equilibrio_UP(self, P, U, n, semilla=None):
        return self.equilibrio_isobaro(P, n, "u", U, "UP", semilla=semilla)

    def equilibrio_TV(self, T, V, n, semilla=None, rtol=1e-15):
        """P con V(T, P) = V. V es decreciente en P (vapor ideal, liquido
        incompresible). Si el liquido ocupa todo V a cualquier P, la presion
        queda indeterminada en este modelo: no se inventa."""
        self._exigir_vapor("A TV phase-equilibrium flash")
        n = np.asarray(n, dtype=float)
        idx = [i for i in range(len(n)) if n[i] > 0]
        VL = float(np.sum(n[idx] * self.vL[idx]))
        if V <= VL * (1 + 1e-12):
            raise FueraDeAlcance("no_soportado", f"El líquido incompresible ocupa todo el volumen ({VL:.6g} m3 >= V "
                                 f"{V:.6g} m3): la presión no está determinada en este paquete.")
        sem = [semilla]

        def tp(P):
            # TP con semilla de la evaluacion anterior: Newton sobre el conjunto de fases previo y prueba
            # de estabilidad completa del resultado (flash_rapido); cae al TP completo si cambia el conjunto.
            try:
                e = self.flash_rapido("TP", T, P, n, sem[0]) if sem[0] is not None else self._TP_seguro(T, P, n)
            except FueraDeAlcance as x:
                if x.motivo != "saturacion":
                    raise
                e = self._TP_seguro(T, P, n)
            sem[0] = e
            return e
        f = lambda P: tp(P).V - V
        P_lo, P_hi = P_MIN, P_MAX
        # F8c repair M2: P_MIN is 100 Pa, and a mixture need not HAVE an equilibrium state there: the review
        # found the four-species mash at 1 bar failing because the bracket insisted on evaluating it at the
        # bottom of the domain, where the flash does not certify. The lowest evaluable pressure is found the way
        # `equilibrio_UV` finds the highest evaluable temperature, by walking in from the end; the bracket then
        # starts there. A pressure refused for being OUT OF THE DOMAIN still ends the search, because that is a
        # statement about the state and not about this flash.
        try:
            f(P_lo)
        except FueraDeAlcance as x_lo:
            if x_lo.motivo == "fuera_de_dominio":
                raise
            encontrado = False
            for Pm in np.geomspace(P_MIN, P_MAX, 60)[1:]:
                try:
                    f(Pm)
                except FueraDeAlcance as x_m:
                    if x_m.motivo == "fuera_de_dominio":
                        raise
                    continue
                P_lo, encontrado = float(Pm), True
                break
            if not encontrado:
                raise x_lo
        if f(P_lo) < 0:
            raise FueraDeAlcance("fuera_de_dominio", "La presión del estado queda bajo el dominio.", P_fuera=True)
        if f(P_hi) > 0:
            raise FueraDeAlcance("fuera_de_dominio", "La presión del estado queda sobre el dominio (5e5 Pa).",
                                 P_fuera=True)
        lnP = brentq(lambda q: f(math.exp(q)), math.log(P_lo), math.log(P_hi), xtol=rtol, rtol=max(rtol, 1e-15),
                     maxiter=300)
        e = tp(math.exp(lnP))
        if abs(e.V - V) > max(1e-9, 100 * rtol) * V and rtol > 1e-15:
            # V(P) puede ser muy empinada sin salto (cerca de un punto de burbuja, con poco vapor): el error en V que
            # deja la tolerancia holgada en ln P no es entonces una coexistencia. Se estrecha el intervalo que la
            # busqueda ya encerro antes de probar la meseta
            d = 2 * rtol * (1 + abs(lnP))
            a_, b_ = lnP - d, lnP + d
            if math.log(P_lo) <= a_ and b_ <= math.log(P_hi) and f(math.exp(a_)) >= 0 >= f(math.exp(b_)):
                lnP = brentq(lambda q: f(math.exp(q)), a_, b_, xtol=1e-300, rtol=1e-15, maxiter=300)
                e = tp(math.exp(lnP))
        if abs(e.V - V) > max(1e-9, 100 * rtol) * V:
            # salto en P: coexistencia invariante a esta T (p. ej. LLV de un binario o la curva de un puro)
            # los lados del salto deben abarcar la tolerancia de la busqueda (holgada en la semilla de UV)
            e2 = self._meseta_general(T, e.P, n, "P", "v", V, delta=max(1e-9, 4 * rtol * (1 + abs(lnP))))
            if e2 is None:
                raise FueraDeAlcance("no_convergente", "TV: la búsqueda en P no converge ni es una coexistencia "
                                     "invariante.")
            e = e2
        e.especificacion = "TV"
        return e

    def _uv_trazas(self, U, V, n):
        """UV of a solvent with a small amount of dissolved-gas species, or None (the general route follows).

        The start is the saturated solvent alone, with each gas split by Henry's law at that T and P. The Newton UV
        solves and certifies the complete equations from there. The TP searches cannot start here: with a trace of
        gas, P changes by less than their tolerance between the first bubble and the last drop."""
        s = next(i for i in range(len(n)) if i not in self.gases)
        if not n[s] > 0 or n.sum() - n[s] > 1e-6 * n[s]:
            return None
        pure = np.zeros(len(n))
        pure[s] = n[s]
        base = self._uv_saturado(U, V, pure, s)
        if base is None or len(base.fases) != 2:
            return None
        idx = [i for i in range(len(n)) if n[i] > 0]
        T, P = base.T, base.P
        gas, liquid = (next(f.n for f in base.fases if (f.tipo == "vapor") == vapor) for vapor in (True, False))
        ratio = {i: math.exp((self.esp[i].g_L(T, P) - self.esp[i].g_ig0(T)) / (R * T)) * P0 / P for i in idx if i != s}   # y/x
        up = np.array([gas if i == s else n[i] * gas * ratio[i] / (gas * ratio[i] + liquid) for i in idx])
        try:
            seed = self._empaquetar("UV", T, P, n, idx, [("vapor", up), ("liquido", n[idx] - up)])
            e = self._newton("UV", U, V, n, seed)
        except (FueraDeAlcance, _Completo, np.linalg.LinAlgError, FloatingPointError, OverflowError, ValueError):
            return None
        e.especificacion = "UV"
        return e

    def _uv_saturado(self, U, V, n, i):
        """UV of one species with liquid and vapor, or None when one phase alone fills V.

        T and P do not determine the split of a pure species, so the TP searches of the general route have no state
        there. At each T the pressure is the saturation pressure and V gives the vapor amount (lever rule); U grows
        with T along these states, and its root is the state. The result is certified as a plateau state."""
        N = float(n[i])
        lo, hi = self.T_rango

        def lever(T):
            P = self.P_saturacion(T, i)
            vapor = (V - N * self.vL[i]) / (R * T / P - self.vL[i])
            return P, vapor

        def excess(T):
            P, vapor = lever(T)
            gas, liquid = self.fase("vapor-1", "vapor", T, P, [1.0], [i]), self.fase("liquido-1", "liquido", T, P, [1.0], [i])
            return vapor * (gas.h - P * gas.v) + (N - vapor) * (liquid.h - P * liquid.v) - U
        if V <= N * self.vL[i]:
            return None
        # highest T of the domain: P <= P_MAX, lowest: P >= P_MIN
        for bound, limit in ((lo, P_MIN), (hi, P_MAX)):
            if (self.P_saturacion(bound, i) < limit) == (limit == P_MIN):
                inside = brentq(lambda T: self.P_saturacion(T, i) - limit, lo, hi, xtol=1e-12)
                lo, hi = (inside, hi) if limit == P_MIN else (lo, inside)
        if not excess(lo) <= 0 <= excess(hi):
            return None
        T = brentq(excess, lo, hi, xtol=1e-300, rtol=1e-15)
        P, vapor = lever(T)
        if not 0 < vapor < N:
            return None
        e = self._mesetas(T, P, n, "u", U)
        return None if e is None else self._recalificar(e, "UV")

    def equilibrio_UV(self, U, V, n):
        self._exigir_vapor("A UV phase-equilibrium flash")
        n = np.asarray(n, dtype=float)
        idx = [i for i in range(len(n)) if n[i] > 0]
        if len(idx) == 1:
            e = self._uv_saturado(U, V, n, idx[0])
            if e is not None:
                return e
        if self.gases and self.paquete.liquido == "henry":
            # the trace start assumes ONE solvent (core/mezclas.py, _uv_trazas); the solvent-plus-solute package
            # may hold several, so it takes the general route
            e = self._uv_trazas(U, V, n)
            if e is not None:
                return e
        e = _uv_acotado(self, U, V, n)
        if e is not None:
            e.especificacion = "UV"
            return e
        T_lo, T_hi = self.T_rango

        ult = [None]

        def F(T):
            e = self.equilibrio_TV(T, V, n, semilla=ult[0], rtol=1e-7)     # busqueda holgada: solo semilla
            ult[0] = e
            return e.U - U
        try:
            f_lo = F(T_lo)
        except FueraDeAlcance:
            f_lo = None
        try:
            f_hi = F(T_hi)
        except FueraDeAlcance as x_hi:
            if x_hi.motivo != "fuera_de_dominio":
                raise
            # El extremo caliente no es evaluable (a V fijo la presion supera el dominio): se busca la T mas alta
            # evaluable. Si alli U todavia es menor que la pedida, el estado esta fuera del dominio.
            f_hi = None
            for Tm in np.linspace(T_hi, T_lo, 60)[1:]:
                try:
                    f_hi = F(Tm)
                    T_hi = Tm
                    break
                except FueraDeAlcance as x_m:
                    if x_m.motivo != "fuera_de_dominio":
                        raise
                    continue
            if f_hi is None:
                raise FueraDeAlcance("fuera_de_dominio", "Sin estado evaluable en el dominio con ese V.", T_fuera=True)
            if f_hi < 0:
                raise FueraDeAlcance("fuera_de_dominio", f"U = {U:.9g} J con V = {V:.6g} m3 exige una presion por "
                                     f"encima del dominio ({P_MAX:g} Pa).", P_fuera=True)
        if f_lo is not None and f_lo > 0 or f_hi < 0:
            raise FueraDeAlcance("fuera_de_dominio", f"U = {U:.9g} J con V = {V:.6g} m3 exige T fuera del dominio.",
                                 T_fuera=True)
        if f_lo is None:
            # el extremo frio no es evaluable (P bajo dominio); se busca el primer T valido
            Ts = np.linspace(T_lo, T_hi, 60)
            for Tm in Ts:
                try:
                    f_lo = F(Tm)
                    T_lo = Tm
                    break
                except FueraDeAlcance:
                    continue
            if f_lo is None or f_lo > 0:
                raise FueraDeAlcance("fuera_de_dominio", "Sin estado evaluable en el dominio.", T_fuera=True)
        T = brentq(F, T_lo, T_hi, xtol=1e-3, maxiter=300)
        try:
            # Newton exacto en (T, P, repartos) desde el estado aproximado; certifica estabilidad
            e = self._newton("UV", U, V, n, ult[0])
        except FaltaParametro as x_nv:
            # F8c repair M2, superseded by F8d: the Newton solves these itself now. Kept as the net, with the
            # certified TV closure as the refinement.
            if x_nv.codigo != "ESPECIE_NO_VOLATIL":
                raise
            T = brentq(F, max(T_lo, T - 0.01), min(T_hi, T + 0.01), xtol=1e-300, rtol=1e-14, maxiter=300)
            e = self.equilibrio_TV(T, V, n, semilla=ult[0])
        except (_Completo, np.linalg.LinAlgError, FloatingPointError, OverflowError, ValueError):
            T = brentq(F, max(T_lo, T - 0.01), min(T_hi, T + 0.01), xtol=1e-300, rtol=1e-14, maxiter=300)
            e = self.equilibrio_TV(T, V, n, semilla=ult[0])
        e.especificacion = "UV"
        return e


def _uv_acotado(self, U, V, n, iteraciones=6):
    """Certified UV state from the seeded Newton UV path, or None (the caller runs the nested search).

    With vaporization energy positive, U_eq(T) at fixed V lies between the all-liquid and the ideal all-vapor
    energies, so U = U_vapor(T_v) = U_liquid(T_l) gives a bracket hint [T_v, T_l] (liquid at P0, clamped to the
    package range; it is not assumed to contain the root). Regula falsi (Illinois) on U_TV(T) - U uses loose
    TV closures (rtol 1e-6), each seeded with the previous one; from each TV state the Newton UV in (T, ln P,
    phase amounts) is attempted, following its phase-set corrections. The first Newton that converges returns,
    with the same verifications as every Newton UV state: phase equality and the full stability test at its
    (T, P). A TP-stable state with the requested U and V is the UV equilibrium, so the seed decides only the
    cost. Any rejection or numerical failure returns None, never a different answer.
    """
    idx = [i for i in range(len(n)) if n[i] > 0]
    if not idx or np.any(n < 0):
        return None
    lo, hi = self.T_rango

    def raiz(fun):
        if fun(lo) >= 0:
            return lo
        if fun(hi) <= 0:
            return hi
        return brentq(fun, lo, hi, xtol=1e-3)

    def newton_uv(semilla):
        for _ in range(8):
            try:
                return self._newton("UV", U, V, n, semilla)
            except _NuevaSemilla as x:
                semilla = x.semilla
            except FaltaParametro as x:
                if x.codigo != "ESPECIE_NO_VOLATIL":       # see flash_rapido: no exact zero in this Newton
                    raise
                return None
            except (_Completo, np.linalg.LinAlgError, FloatingPointError, OverflowError, ValueError):
                return None
        return None

    # F8c repair M2: the hot bracket is the state of highest enthalpy the inventory can reach. With every
    # species volatile that is the whole inventory as an ideal gas. A NON-VOLATILE species has no ideal-gas
    # state at all (h_ig raises SinFaseVapor, which is what the review found escaping this function), and it
    # cannot leave the liquid, so the bound is the volatile part as an ideal gas with the non-volatile part
    # still in its liquid. That is a true upper bound of U and a looser bracket, never a different answer: the
    # regula falsi below only uses it to start.
    nv = self.no_volatiles

    def h_max(i, T):
        return self.esp[i].h_L(T, P0) - P0 * self.vL[i] if i in nv else self.esp[i].h_ig(T) - R * T

    try:
        a = raiz(lambda T: sum(n[i] * h_max(i, T) for i in idx) - U)
        b = raiz(lambda T: sum(n[i] * self.esp[i].h_L(T, P0) for i in idx)
                 - P0 * float(np.sum(n[idx] * self.vL[idx])) - U)
        if b < a:
            a, b = b, a
        Fa = Fb = None
        lado = 0
        T = 0.5 * (a + b)
        semilla = None
        for _ in range(iteraciones):
            estado = self.equilibrio_TV(T, V, n, semilla=semilla, rtol=1e-6)
            semilla = estado
            e = newton_uv(estado)
            if e is not None:
                return e
            F = estado.U - U
            if F > 0:
                b, Fb = T, F
                if lado == 1 and Fa is not None:
                    Fa *= 0.5
                lado = 1
            else:
                a, Fa = T, F
                if lado == -1 and Fb is not None:
                    Fb *= 0.5
                lado = -1
            T = (a * Fb - b * Fa) / (Fb - Fa) if Fa is not None and Fb is not None else 0.5 * (a + b)
    except (FueraDeAlcance, _Completo, np.linalg.LinAlgError, FloatingPointError, OverflowError, ValueError,
            ZeroDivisionError, SinFaseVapor):
        return None
    return None


def _softmax3(zz):
    e = np.exp(np.array([zz[0], zz[1], 0.0]) - max(zz[0], zz[1], 0.0))
    return e / e.sum()


def _refinar_ternario(self, T, P, mu_ref, idx, w0, tm0, pulidos):
    """(w, tm) at the local minimum of tm(w) reached from a ternary lattice seed, or None (Nelder-Mead fallback).

    tm*(y) = 1 + sum W_i (r_i - 1), with W = exp(y), w = W / sum W, d = (mu_ref - g_L) / RT and
    r = y + ln gamma(w) - d, has the stationary compositions of tm(w) (r = 0 there, tm*(y) = 1 - exp(-tm)), and
    its gradient W_i r_i needs no derivative of ln gamma (Gibbs-Duhem). Descent starts at y0 = ln w0 - tm(w0), the
    optimal amount on the seed's ray. Each step takes the Newton direction of r = 0 (Jacobian I + d ln gamma / dy
    by central differences) when it descends tm*, otherwise -r, the successive-substitution direction, which
    always descends (gradient . (-r) = -sum W r^2). A step is accepted by the Armijo rule on tm*, or, once tm*
    no longer changes beyond rounding, when it lowers |r| without raising tm*; it is also shortened until no
    mole fraction moves by more than 0.05, so the descent stays in the seed's basin, while trace components,
    whose fractions barely change, move freely in y and are resolved exactly. The result is accepted only at a stationary point (|r| <= 1e-9) not above the seed.
    `pulidos` holds the minima of earlier seeds: a descent that comes within 1e-6 of one reuses it.
    """
    RT = R * T
    gL = self._g_puros(T, P)[1][idx]
    d = (np.asarray(mu_ref, dtype=float) - gL) / RT
    modelo = self._modelo_sub(idx)

    def evaluar(y):
        """(w, r, tm*) at y, or None outside the representable simplex."""
        if not np.all(np.isfinite(y)) or np.max(y) > 700.0:
            return None
        W = np.exp(y)
        w = W / W.sum()
        if not (np.all(w > 0) and np.all(np.isfinite(w))):
            return None
        r = y + modelo.lngamma(T, w) - d
        f = 1.0 + float(np.sum(W * (r - 1.0)))
        return (w, r, f) if np.all(np.isfinite(r)) and math.isfinite(f) else None

    h = 1e-5
    try:
        y = np.log(w0) - tm0
        actual = evaluar(y)
        if actual is None:
            return None
        for _ in range(60):
            w, r, f = actual
            if np.max(np.abs(r)) < 1e-13:
                break
            for wp, tmp in pulidos:
                if np.max(np.abs(w - wp)) < 1e-6:
                    return wp.copy(), tmp
            gradiente = np.exp(y) * r
            Y = np.vstack([y + h * np.eye(3), y - h * np.eye(3)])
            Wl = np.exp(Y - Y.max(axis=1, keepdims=True))
            Wl /= Wl.sum(axis=1, keepdims=True)
            if not np.all(Wl > 0):
                paso = -r
            else:
                lg = modelo.lngamma_lote(T, Wl)
                J = np.eye(3) + (lg[:3] - lg[3:]).T / (2 * h)
                try:
                    paso = np.linalg.solve(J, -r)
                except np.linalg.LinAlgError:
                    paso = -r
                if not np.all(np.isfinite(paso)) or float(gradiente @ paso) >= 0:
                    paso = -r
            largo = float(np.max(np.abs(paso)))
            al = min(1.0, 700.0 / largo) if largo > 0 else 1.0       # within exp's range; Armijo decides
            pendiente = float(gradiente @ paso)
            for _ in range(40):
                nuevo = evaluar(y + al * paso)
                # |dw| <= 0.05 keeps the descent in the seed's basin; trace components move freely in y
                if nuevo is not None and np.max(np.abs(nuevo[0] - w)) <= 0.05 and (
                        nuevo[2] <= f + 1e-4 * al * pendiente
                        or (np.max(np.abs(nuevo[1])) < np.max(np.abs(r))
                            and nuevo[2] <= f + 1e-14 * (1.0 + abs(f)))):
                    y, actual = y + al * paso, nuevo
                    break
                al *= 0.5
            else:
                break
    except (ValueError, FloatingPointError, OverflowError):
        return None
    w, r, _ = actual
    if not np.max(np.abs(r)) <= 1e-9:
        return None
    tm = self._tm_liquido(T, P, w, mu_ref, idx)
    if not math.isfinite(tm) or tm > tm0:
        return None
    pulidos.append((w.copy(), tm))
    return w, tm


def _T_saturacion(self, P, i):
    """T de coexistencia del componente puro i a P en este modelo, o None."""
    e = self.esp[i]
    lo, hi = max(self.T_rango[0], e.T_rango[0]), min(self.T_rango[1], e.T_rango[1])
    f = lambda T: self.P_saturacion(T, i) - P
    if f(lo) > 0 or f(hi) < 0:
        return None
    return brentq(f, lo, hi, xtol=1e-300, rtol=1e-15)


Sistema.T_saturacion = _T_saturacion


# ----------------------------------------------------------------------
# Flash rapido con semilla (evaluaciones internas del coordinador dinamico)
# ----------------------------------------------------------------------
def flash_rapido(self, espec, a, b, n, semilla):
    """Estado de equilibrio para espec in {'TP','PH','UP','UV'} con (a, b) =
    (T, P), (P, H), (P, U) o (U, V) y cantidades n, partiendo del conjunto de
    fases y composiciones de `semilla` (un EstadoMezcla previo).

    Newton sobre [T, ln P (solo UV), ln n_i^a de todas las fases menos la
    ultima] con residuos (mu_i^a - mu_i^ultima)/RT y la(s) restriccion(es)
    energetica/volumetrica escaladas. Despues: todas las fases con cantidad
    positiva y prueba de estabilidad (vapor analitica + liquido en malla).
    Si algo falla se usa la operacion completa certificada (equilibrio_*).
    La semilla solo es el punto de partida: no fija ninguna propiedad."""
    self._exigir_vapor("A seeded phase-equilibrium flash")
    sem = semilla
    for _ in range(3):
        try:
            return self._newton(espec, a, b, n, sem)
        except _NuevaSemilla as x:
            sem = x.semilla                  # conjunto de fases corregido: se repite el Newton
        except FaltaParametro as x:
            # F8c repair M2, superseded by F8d: the Newton now gives each phase its own index and solves
            # these systems itself, so this is no longer the path a non-volatile species takes. It stays as
            # the net for whatever else may still ask a vapour for a species that has none - the certified
            # full route below builds the vapour over the volatile index. Any other missing parameter is a
            # real one and still propagates.
            if x.codigo != "ESPECIE_NO_VOLATIL":
                raise
            break
        except (_Completo, np.linalg.LinAlgError, FloatingPointError, OverflowError, ValueError):
            break
    try:
        raise _Completo()
    except _Completo:
        if espec == "TP":
            return self.equilibrio_TP(a, b, n)
        if espec == "PH":
            return self.equilibrio_PH(a, b, n, semilla=semilla)
        if espec == "UP":
            return self.equilibrio_UP(a, b, n, semilla=semilla)
        return self.equilibrio_UV(a, b, n)


def _newton(self, espec, a, b, n, semilla, escala_objetivo=False):
    """Newton con semilla (ver flash_rapido); _Completo si no converge o cambia el conjunto de fases.
    escala_objetivo: the energy residual is scaled by max(RT n, |target|), the scale of the PH/UP acceptance
    tolerance, instead of RT n. Only the isobaric phase-amount fallback uses it, where the RT n scale lies
    below the rounding of H for some mixtures; certification tolerances are unchanged."""
    n = np.asarray(n, dtype=float)
    idx = [i for i in range(len(n)) if n[i] > 0]
    if True:
        if semilla is None or len(idx) == 1:
            raise _Completo()
        # la fase mas abundante al final: es la que se obtiene por diferencia (ver _pulir)
        fs_sem = sorted(semilla.fases, key=lambda f: f.n)
        # F8d (1 January 2027) - A VAPOUR THAT CANNOT HOLD EVERY SPECIES.
        #
        # A non-volatile species has no vapour state, so its amount in a vapour is an EXACT ZERO and not an
        # unknown: `ln n` does not exist for it. The first version carried one amount per species in every
        # phase, asked `mu('vapor', ..., idx)` for the whole index and was refused by `_exigir_volatil`,
        # whatever the amounts were. The publication path had its own solver for this (`_lv_no_volatil`) and
        # reduced the vapour where it built one (`_empaquetar`, `_residuo_mu`); the SEEDED path did not, which
        # is why every seeded closure, and the by-phase-amounts fallback, refused a liquid holding sugar.
        #
        # The repair is the structure `_lv_no_volatil` already uses, for any number of phases: each phase
        # carries ITS OWN index, the vapour's unknown amounts are packed over the volatile species alone, and
        # the equal-potential residual is taken on the support the two phases share, which is exactly the
        # condition that exists. The phase obtained BY DIFFERENCE must hold every species, so it has to be a
        # liquid; among the liquids the most abundant is still the one chosen, for the precision reason in
        # `_pulir`, even when a vapour is larger than all of them.
        #
        # More than one liquid beside a vapour and a non-volatile species is refused here as well, with
        # `_Completo`, so that the seeded path and the publication path (`_minimizar_G`) agree on the declared
        # limit instead of the seeded one seeming to solve what the other refuses.
        reducido = (bool(self.no_volatiles.intersection(idx))
                    and any(f.tipo == "vapor" for f in fs_sem)
                    and len(self._idx_vapor(idx)) != len(idx))
        if reducido:
            liquidas = [q for q, f in enumerate(fs_sem) if f.tipo != "vapor"]
            if not liquidas or len(liquidas) > 1:
                raise _Completo()
            fs_sem = [f for q, f in enumerate(fs_sem) if q != liquidas[-1]] + [fs_sem[liquidas[-1]]]
        tipos = [f.tipo for f in fs_sem]
        nz = n[idx]
        k = len(tipos)
        # composiciones de la semilla escaladas a las cantidades actuales
        part = [np.maximum(f.n * f.x[idx], 1e-300) for f in fs_sem]
        tot = np.sum(part, axis=0)
        part = [p * (nz / tot) for p in part]          # ratio ~1: p * nz underflows for traces (1e-200 * 1e-200)
        T = semilla.T
        P = semilla.P if espec in ("TP", "UV") else a
        if espec == "TP":
            T, P = a, b
        x0 = [] if espec == "TP" else [T]
        if espec == "UV":
            x0.append(math.log(P))
        m = len(idx)
        # the positions, within idx, that each phase can hold (every position but for a reduced vapour)
        pos_idx = {i: q for q, i in enumerate(idx)}
        cols = [[pos_idx[i] for i in self._idx_vapor(idx)] if (reducido and t == "vapor") else list(range(m))
                for t in tipos]
        if k > 1:
            x0 += list(np.log(np.concatenate(part[:-1] if not reducido
                                             else [part[q][cols[q]] for q in range(k - 1)])))
        x0 = np.array(x0, dtype=float)

        def desempaquetar(v):
            if not np.all(np.isfinite(v)):
                return None
            j = 0
            Tv, Pv = T, P
            if espec != "TP":
                Tv = v[0]
                j = 1
            if espec == "UV":
                if not math.log(P_MIN) <= v[1] <= math.log(P_MAX):
                    return None
                Pv = math.exp(v[1])
                j = 2
            elif espec in ("PH", "UP"):
                Pv = a
            if not self.T_rango[0] <= Tv <= self.T_rango[1] or not P_MIN <= Pv <= P_MAX:
                return None
            phases = (_trial_phase_amounts(v[j:], nz) if not reducido
                      else _trial_phase_amounts_parciales(v[j:], nz, cols[:-1]))
            return (Tv, Pv, phases) if phases is not None else None

        def F(v):
            trial = desempaquetar(v)
            if trial is None:
                return None
            Tv, Pv, ps = trial
            RT = R * Tv
            res = []
            if k > 1 and not reducido:
                mus = [self.mu(t, Tv, Pv, p / p.sum(), idx) for t, p in zip(tipos, ps)]
                for q in range(k - 1):
                    res.extend((mus[q] - mus[-1]) / RT)
            elif k > 1:
                # each phase's potentials over its own index, compared on the support the pair shares. The
                # dependent phase is a liquid and holds every species, so that support is the other phase's
                # own index and the count of equations matches the count of unknowns exactly.
                mus = [self.mu(t, Tv, Pv, p[c] / p[c].sum(), [idx[q] for q in c])
                       for t, p, c in zip(tipos, ps, cols)]
                for q in range(k - 1):
                    res.extend((mus[q] - mus[-1][cols[q]]) / RT)
            if espec != "TP":
                fs = [self.fase("x", t, Tv, Pv, p[c], [idx[q] for q in c])
                      for t, p, c in zip(tipos, ps, cols)] if reducido else \
                     [self.fase("x", t, Tv, Pv, p, idx) for t, p in zip(tipos, ps)]
                Hs = sum(f.n * f.h for f in fs)
                Vs = sum(f.n * f.v for f in fs)
                escala = max(RT * nz.sum(), abs(b)) if escala_objetivo else RT * nz.sum()
                if espec == "PH":
                    res.append((Hs - b) / escala)
                elif espec == "UP":
                    res.append((Hs - Pv * Vs - b) / escala)
                else:
                    res.append((Hs - Pv * Vs - a) / escala)
                    res.append((Vs - b) / b)
            residual = np.array(res)
            return residual if np.all(np.isfinite(residual)) else None
        v = x0.copy()
        f = F(v)
        if f is None:
            raise _Completo()
        for _ in range(40):
            if np.max(np.abs(f)) < 1e-13:
                break
            J = np.empty((len(v), len(v)))
            for j in range(len(v)):
                d = np.zeros_like(v)
                d[j] = 1e-7 * max(1.0, abs(v[j]))
                fp, fm_ = F(v + d), F(v - d)
                if fp is None or fm_ is None:
                    raise _Completo()
                J[:, j] = (fp - fm_) / (2 * d[j])
            paso = np.linalg.solve(J, -f)
            al = 1.0
            for _ in range(25):
                fn = F(v + al * paso)
                if fn is not None and np.max(np.abs(fn)) < np.max(np.abs(f)):
                    v, f = v + al * paso, fn
                    break
                al *= 0.5
            else:
                break
        if np.max(np.abs(f)) > 1e-10:
            raise _Completo()
        Tv, Pv, ps = desempaquetar(v)
        self.dominio(Tv, Pv)
        if any(p.sum() <= N_AUSENTE * nz.sum() for p in ps):
            # una fase se agota: se repite sin ella (si queda alguna); si no, operacion completa
            restantes = [(t, p) for t, p in zip(tipos, ps) if p.sum() > N_AUSENTE * nz.sum()]
            if not restantes or len(restantes) == len(tipos):
                raise _Completo()
            raise _NuevaSemilla(self._semilla_de(Tv, Pv, n, idx, restantes))
        fases = list(zip(tipos, ps))
        # The tangent plane of the reference phase must be defined for every species, so with a reduced vapour
        # the reference is the dependent LIQUID, which holds them all. At a converged equilibrium every phase
        # shares that plane on the common support, so the choice changes no tm; without such a vapour the
        # reference is the first phase, exactly as before.
        q_ref = -1 if reducido else 0
        mu_ref = self.mu(tipos[q_ref], Tv, Pv, ps[q_ref] / ps[q_ref].sum(), idx)
        pr = self.prueba_estabilidad(Tv, Pv, mu_ref, idx, incluir_vapor="vapor" not in tipos)
        nuevas_pr = _candidatas_nuevas(pr, [(t, p / p.sum()) for t, p in fases])
        peor = min(nuevas_pr, key=lambda q: q[2]) if nuevas_pr else (None, None, 0.0)
        if peor[2] < -TM_INTENTO:
            # fase inestable: se anade la de prueba con una cantidad pequena y se repite el Newton
            if len(tipos) >= MAX_FASES:
                raise _Completo()
            nueva = 1e-3 * nz.sum() * peor[1]
            ps2 = [p.copy() for p in ps]
            ps2[0] = ps2[0] - np.minimum(nueva, 0.5 * ps2[0])
            raise _NuevaSemilla(self._semilla_de(Tv, Pv, n, idx, list(zip(tipos, ps2)) + [(peor[0], np.minimum(nueva, 0.5 * ps[0]))]))
        e = self._empaquetar(espec, Tv, Pv, n, idx, fases)
        tm_min = min(p[2] for p in pr)
        e.verificaciones["equilibrio"] = (self._residuo_mu(e, idx), TOL_MU,
                                          "max |mu_i^a - mu_i^b|/(R T) entre fases presentes (Newton con semilla)")
        e.verificaciones["estabilidad"] = (max(0.0, -tm_min), TOL_TM,
                                           "-min tm sobre fases de prueba vapor (minimo analitico) y liquido "
                                           "(malla en el simplex y refinamiento local)")
        e.estabilidad = {"tm_min": tm_min, "pruebas": len(pr), "candidatas": sorted({p[0] for p in pr} | set(tipos)),
                         "tm_nueva": _tm_nueva(pr + self.__dict__.get("_minimos_sin_refinar", []), fases)}
        return e


class _Completo(Exception):
    pass


Sistema.flash_rapido = flash_rapido
Sistema._newton = _newton


class _NuevaSemilla(Exception):
    def __init__(self, semilla):
        super().__init__("nueva semilla")
        self.semilla = semilla


def _semilla_de(self, T, P, n, idx, fases):
    """EstadoMezcla minimo para sembrar el Newton con un conjunto de fases dado.

    F8d (1 January 2027): a VAPOUR is built over the volatile part of the index, exactly as `_empaquetar`
    builds it, because a non-volatile species has no vapour state and the amount handed in for it is an exact
    zero, whose logarithm does not exist. Before this repair the seed was built over the whole index and
    `mu('vapor', ..., idx)` refused it, which is what kept every seeded closure from answering with the sugar
    in the liquid. Without a non-volatile species every phase is built over the whole index, as before."""
    objs = []
    for k, (t, nf) in enumerate(fases):
        ci, cantidades = idx, np.asarray(nf, dtype=float)
        if t == "vapor" and self.no_volatiles:
            iv = self._idx_vapor(idx)
            if len(iv) != len(idx):
                pos = {i: q for q, i in enumerate(idx)}
                ci, cantidades = iv, cantidades[[pos[i] for i in iv]]
        objs.append(self.fase(f"s{k}", t, T, P, cantidades, ci))
    return EstadoMezcla(especificacion="semilla", T=T, P=P, especies=self.cas, n=np.asarray(n, dtype=float),
                        fases=objs)


Sistema._semilla_de = _semilla_de


def _candidatas_nuevas(pruebas, presentes, tol=1e-5):
    """Fases de prueba que NO son una fase ya presente (mismo tipo y composicion a tol). La prueba de
    estabilidad sobre un equilibrio encuentra tm ~ 0 en las propias fases coexistentes; con ruido de
    malla ese valor puede salir -1e-10 y no debe tomarse como una fase nueva."""
    return [p for p in pruebas if not any(p[0] == t and np.max(np.abs(np.asarray(p[1]) - x)) < tol
                                          for t, x in presentes)]


def _tm_nueva(pruebas, fases):
    """Appearance margin: the smallest tm among trial phases that are not a present phase.
    It approaches zero before a new phase appears; math.inf when no such local minimum was refined.
    Only the network integrator uses it, to limit its step; certification still uses tm_min."""
    nuevas = _candidatas_nuevas(pruebas, [(t, nf / nf.sum()) for t, nf in fases])
    return float(min(p[2] for p in nuevas)) if nuevas else math.inf


def _meseta_general(self, T, P, n, eje, y_nombre, objetivo, delta=1e-9):
    """Estado sobre un salto de la propiedad de equilibrio (coexistencia invariante a esta T, P): las
    fases de ambos lados del salto (por TP a T, P desplazados `delta` relativo en `eje`) coexisten con
    composiciones fijas; sus cantidades salen de los balances de materia por componente mas la
    restriccion `y_nombre` ('h', 'u' o 'v') = objetivo, con cantidades no negativas (NNLS). Certificado
    con la igualdad de potenciales entre esas fases y la prueba de plano tangente. None si no es una
    coexistencia invariante (residuos grandes)."""
    from scipy.optimize import nnls
    n = np.asarray(n, dtype=float)
    idx = [i for i in range(len(n)) if n[i] > 0]
    lados = []
    for f in (1 - delta, 1 + delta):
        try:
            lados.append(self.equilibrio_TP(T * f, P, n) if eje == "T" else self.equilibrio_TP(T, P * f, n))
        except FueraDeAlcance:
            return None
    cand = []
    for e in lados:
        for f in e.fases:
            if not any(t == f.tipo and np.max(np.abs(x - f.x)) < max(1e-5, 1e3 * delta) for t, x in cand):
                cand.append((f.tipo, f.x.copy()))
    if len(cand) < 2:
        return None
    tol_mu = 1e-7
    if len(cand) == len(idx) + 1:
        # Punto invariante (regla de las fases: C + 1 fases a P o T fija): se resuelve EXACTAMENTE con
        # Newton en (ln T o ln P, composiciones de cada fase): (k-1) m ecuaciones mu_i^a = mu_i^0 y
        # 1 + k (m-1) incognitas, cuadrado para k = m + 1. Las composiciones de los lados del salto
        # (a 1e-9 relativo) son la semilla; sin pulir, la tangente comun queda a ~1e-8.
        # The root search can deliberately use a coarse log-pressure tolerance
        # while constructing a UV seed. Its actual straddling neighborhood is
        # `delta`, not an unrelated fixed 1e-6 relative distance. Equality and
        # stability certification below retain their original tolerances.
        pul = _pulir_invariante(self, T, P, eje, cand, idx, relative_window=delta)
        if pul is not None:
            T, P, cand = pul
            tol_mu = TOL_MU
    objs = [self.fase("c", t, T, P, np.maximum(x[idx], 1e-300), idx) for t, x in cand]
    y = [(o.h if y_nombre == "h" else o.h - P * o.v if y_nombre == "u" else o.v) for o in objs]
    A = np.vstack([np.array([o.x[i] for o in objs]) for i in idx] + [np.array(y)])
    b = np.concatenate([n[idx], [objetivo]])
    escala = np.concatenate([np.full(len(idx), 1.0 / n.sum()), [1.0 / max(abs(objetivo), 1e-300)]])
    amounts, res = nnls(A * escala[:, None], b * escala)
    if res > 1e-9:
        return None
    fases = [(t, amounts[k] * x[idx]) for k, (t, x) in enumerate(cand) if amounts[k] > N_AUSENTE * n.sum()]
    e = self._empaquetar("meseta", T, P, n, idx, fases)
    RT = R * T
    ref = e.fases[0].mu[idx]
    res_mu = max(float(np.max(np.abs(f.mu[idx] - ref))) for f in e.fases) / RT
    pr = self.prueba_estabilidad(T, P, ref, idx, incluir_vapor=True)
    tm_min = min(q[2] for q in pr)
    e.verificaciones["equilibrio"] = (res_mu, tol_mu, "coexistencia invariante: max |mu_i^a - mu_i^b|/(R T) entre "
                                      "las fases de ambos lados del salto (punto invariante resuelto por Newton "
                                      "cuando hay C + 1 fases)")
    e.verificaciones["estabilidad"] = (max(0.0, -tm_min), TOL_TM, "-min tm con la mu de la coexistencia")
    e.estabilidad = {"tm_min": tm_min, "pruebas": len(pr), "candidatas": ["liquido", "vapor"]}
    if res_mu > tol_mu or tm_min < -TOL_TM:
        return None
    return e


def _pulir_invariante(self, T, P, eje, cand, idx, relative_window=1e-6):
    """Newton para el punto invariante con las fases `cand` (k = m + 1). Composiciones en coordenadas
    softmax respecto de la ultima especie (positivas y normalizadas). Devuelve (T, P, cand) o None."""
    m = len(idx)
    k = len(cand)
    tipos = [t for t, _ in cand]
    # A Newton trial is decoded only where every exponential is a positive normal float: the logits, their
    # sum and ln T or ln P stay inside the float range. Other trials are rejected (the line search backtracks)
    # instead of producing inf/nan compositions; accepted values are computed exactly as before.
    log_max = math.log(np.finfo(float).max) - math.log(m)
    log_min = math.log(np.finfo(float).tiny)

    def a_x(zs):
        e = np.exp(np.concatenate([zs, [0.0]]))
        return e / e.sum()

    def desempaquetar(v):
        zs = v[1:]
        if not np.all(np.isfinite(v)) or not log_min < v[0] < log_max or (
                zs.size and (zs.max() > log_max or zs.min() < log_min)):
            return None
        Tv, Pv = (math.exp(v[0]), P) if eje == "T" else (T, math.exp(v[0]))
        xs = [a_x(v[1 + a * (m - 1):1 + (a + 1) * (m - 1)]) for a in range(k)]
        return Tv, Pv, xs

    def F(v):
        decoded = desempaquetar(v)
        if decoded is None:
            return None
        Tv, Pv, xs = decoded
        mus = [self.mu(t, Tv, Pv, x, idx) for t, x in zip(tipos, xs)]
        return np.concatenate([(mus[a] - mus[0]) / (R * Tv) for a in range(1, k)])
    v = [math.log(T if eje == "T" else P)]
    for _, x in cand:
        xx = np.maximum(x[idx], 1e-300)
        v.extend(np.log(xx[:-1] / xx[-1]))
    v = np.array(v)
    try:
        f = F(v)
        if f is None or not np.all(np.isfinite(f)):
            return None
        for _ in range(40):
            if np.max(np.abs(f)) < 1e-14:
                break
            J = np.empty((len(v), len(v)))
            for j in range(len(v)):
                d = np.zeros_like(v)
                d[j] = 1e-7
                fp, fm = F(v + d), F(v - d)
                if fp is None or fm is None:
                    return None
                J[:, j] = (fp - fm) / 2e-7
            if not np.all(np.isfinite(J)):
                return None
            paso = np.linalg.solve(J, -f)
            a = 1.0
            for _ in range(30):
                fn = F(v + a * paso)
                if fn is not None and np.all(np.isfinite(fn)) and np.max(np.abs(fn)) < np.max(np.abs(f)):
                    v, f = v + a * paso, fn
                    break
                a *= 0.5
            else:
                break
    except (np.linalg.LinAlgError, FloatingPointError, ValueError, FueraDeAlcance):
        return None
    if not np.max(np.abs(f)) < 1e-12:
        return None
    Tv, Pv, xs = desempaquetar(v)
    if abs(Tv / T - 1) > relative_window or abs(Pv / P - 1) > relative_window:
        return None          # el Newton se fue a otro punto: no es el salto encontrado
    sal = []
    for (t, x0), xr in zip(cand, xs):
        x = np.zeros_like(x0)
        x[idx] = xr
        sal.append((t, x))
    return Tv, Pv, sal


Sistema._meseta_general = _meseta_general


def _huella(self):
    """Huella de los DATOS y PARAMETROS del paquete configurado (no de una consulta): identidad y version del
    paquete, CAS en orden, datos de cada especie (Psat, cp, v_L, M, rangos y fuentes), modelo de liquido con
    sus parametros binarios, procedencia, referencia y dominio. Cambia si cambia cualquier dato aunque el
    `modelo.id` siga igual. Independiente del orden en que se declaren los componentes."""
    import dataclasses
    import hashlib
    import json
    orden = sorted(range(len(self.cas)), key=lambda k: self.cas[k])
    liq = {"modelo": type(self.liq).__name__}
    if hasattr(self.liq, "identidad"):
        liq["unifac"] = self.liq.identidad()     # variante, asignaciones, R/Q, interacciones usadas y sha256 de tablas
    for nombre in ("a", "b", "alpha"):
        if hasattr(self.liq, nombre):
            m = np.asarray(getattr(self.liq, nombre), dtype=float)[np.ix_(orden, orden)]
            liq[nombre] = [[float(repr_ := v) for v in fila] for fila in m.tolist()]
    datos = {
        "paquete": [self.paquete.id, self.paquete.version, self.paquete.liquido],
        "cas": [self.cas[k] for k in orden],
        # the optional liquid cp fields are left out while None, so vapour-liquid fingerprints are unchanged
        "especies": [{c: v for c, v in dataclasses.asdict(self.esp[k]).items() if v is not None} for k in orden],
        "liquido": liq,
        "procedencia": self.procedencia,
        "referencia": REFERENCIA,
        "dominio": {"T": list(self.T_rango), "P": [P_MIN, P_MAX]},
        "tolerancias": {"TOL_TM": TOL_TM, "TOL_MU": TOL_MU},
    }
    if getattr(self, "sustituciones", None):
        datos["sustituciones"] = self.sustituciones          # datos y FUENTES sustituidos (F2.4)
    if getattr(self, "solo_liquido", False):
        datos["soloLiquido"] = True                          # absent for vapour-liquid systems: fingerprints unchanged
    texto = json.dumps(datos, sort_keys=True, separators=(",", ":"), default=repr)
    return "sha256:" + hashlib.sha256(texto.encode("utf-8")).hexdigest()


Sistema.huella = _huella


# ----------------------------------------------------------------------
# Estabilidad de dimension general (N >= 2 especies activas; usada para N >= 4)
# ----------------------------------------------------------------------
SEMILLA_ESTABILIDAD = 12345
METODO_ESTABILIDAD_GENERAL = (
    "distancia al plano tangente de Michelsen sobre la mu de referencia del paquete: sustitucion sucesiva "
    "(ln W_i = d_i - ln gamma_i(w)) desde los N vertices puros, la estimacion ideal (gamma = 1) y 2^ceil(log2(8N)) "
    "puntos Sobol del simplex (scipy.stats.qmc, aleatorizacion con semilla fija 12345), pulida con L-BFGS-B en "
    "beta_i = 2 sqrt(W_i) >= 0 (las caras y vertices del simplex, W_i = 0, pertenecen al dominio). Una busqueda "
    "finita multisemilla NO demuestra el minimo global.")


def _estabilidad_general(self, T, P, mu_ref, idx):
    """[('liquido', w, tm)] minimos locales distintos de tm(w) = sum w_i (mu_i^L(w) - mu_ref_i)/RT."""
    from scipy.optimize import minimize as _min
    from scipy.stats import qmc
    n = len(idx)
    RT = R * T
    gL = self._g_puros(T, P)[1][idx]
    d = (np.asarray(mu_ref, dtype=float) - gL) / RT
    modelo = self._modelo_sub(idx)

    def lng(w):
        return modelo.lngamma(T, w)

    def tm_norm(w):
        w = np.asarray(w, dtype=float)
        m = w > 0
        return float(np.sum(w[m] * (np.log(w[m]) + lng(w)[m] - d[m])))

    def tm_estrella(beta):
        W = (beta / 2.0) ** 2
        S = W.sum()
        if not S > 0:
            return 1.0, np.zeros_like(beta)
        w = W / S
        lg = lng(w)
        m = W > 0
        lnW = np.where(m, np.log(np.where(m, W, 1.0)), 0.0)
        f = 1.0 + float(np.sum(np.where(m, W * (lnW + lg - d - 1.0), 0.0)))
        g = np.where(m, np.sqrt(W) * (lnW + lg - d), 0.0)
        return f, g

    # semillas deterministas
    arranques = [np.eye(n)[k] for k in range(n)]
    w_id = np.exp(d - d.max())
    arranques.append(w_id / w_id.sum())
    m_sob = int(2 ** math.ceil(math.log2(8 * n)))
    U = qmc.Sobol(d=n - 1, scramble=True, seed=SEMILLA_ESTABILIDAD).random(m_sob)
    for u in U:
        c = np.sort(np.concatenate([[0.0], u, [1.0]]))
        arranques.append(np.diff(c))
    # sustitucion sucesiva de TODOS los arranques a la vez (ln gamma por lotes); se pulen solo los distintos
    Wm = np.array(arranques, dtype=float)
    for _ in range(60):
        lnW = d[None, :] - modelo.lngamma_lote(T, Wm)
        Wn = np.exp(lnW - lnW.max(axis=1, keepdims=True))
        Wn /= Wn.sum(axis=1, keepdims=True)
        cambio = np.max(np.abs(Wn - Wm))
        Wm = Wn
        if cambio < 1e-12:
            break
    candidatos = []
    for w in Wm:
        if not any(np.max(np.abs(w - c)) < 1e-6 for c in candidatos):
            candidatos.append(w)
    minimos = []
    for w in candidatos:
        # pulido en beta, con escala del total de la iteracion
        lnW = d - lng(w)
        W0 = np.exp(np.minimum(lnW, 50.0))
        beta0 = 2.0 * np.sqrt(W0)
        try:
            r = _min(lambda b: tm_estrella(b), beta0, jac=True, method="L-BFGS-B",
                     bounds=[(0.0, None)] * n, options={"ftol": 1e-15, "gtol": 1e-12, "maxiter": 500})
            W = (r.x / 2.0) ** 2
            if W.sum() > 0:
                w = W / W.sum()
        except (ValueError, FloatingPointError, OverflowError):
            pass
        tm = tm_norm(w)
        if not math.isfinite(tm):
            continue
        if not any(np.max(np.abs(w - w2)) < 1e-6 for w2, _ in minimos):
            minimos.append((w, tm))
    self.__dict__["_ultima_estabilidad_general"] = {"arranques": len(arranques), "candidatos": len(candidatos),
                                                    "minimos": len(minimos), "semilla": SEMILLA_ESTABILIDAD}
    return [("liquido", w, float(tm)) for w, tm in minimos]


Sistema._estabilidad_general = _estabilidad_general



def _jacobiano_reparto(self, T, P, tipos, z, nz, idx, m, k):
    """Jacobiano de F_a = (mu^a - mu^resto)/RT respecto de ln n^b_j (b < k-1), desacoplado por fase.

    Cada mu^a depende solo de las cantidades de su fase; la fase resto es n - sum de las demas. Con una
    diferencia finita global en ln n, una fase diminuta (p. ej. 1e-9 mol junto a una frontera) mueve el resto
    menos que el ruido de redondeo de su mu y la direccion de su cantidad total queda dominada por ruido: el
    Newton se estanca. Aqui: dmu^a/d ln n^a_j por diferencia en la propia fase a, y dmu^resto/dn^resto_j por
    diferencia con paso proporcional a la cantidad del resto, combinados por la regla de la cadena:
        dF_a/d ln n^b_j = delta_ab dmu^a/d ln n^a_j / RT + n^b_j dmu^resto/dn^resto_j / RT."""
    RT = R * T
    ps = [np.exp(z[a * m:(a + 1) * m]) for a in range(k - 1)]
    ult = nz - np.sum(ps, axis=0)
    if ult.min() <= 0:
        return None

    def mu_de(tipo, cant):
        return self.mu(tipo, T, P, cant / cant.sum(), idx)
    try:
        # derivada del resto respecto de sus propias cantidades
        D_ult = np.empty((m, m))
        for j in range(m):
            h = 1e-6 * ult[j]
            up, um = ult.copy(), ult.copy()
            up[j] += h
            um[j] -= h
            D_ult[:, j] = (mu_de(tipos[-1], up) - mu_de(tipos[-1], um)) / (2 * h)
        # mu of a phase depends only on its composition (homogeneous of degree zero in its amounts), so exactly
        # sum_j n_j dmu_i/dn_j = 0. The differences above carry rounding noise of order eps |mu| / step along that
        # direction; for a phase of 1e-10 mol at a bubble or dew point that noise exceeds the true coupling through
        # the other phase (proportional to its amount), and the Newton stalled with amount errors of 1e-10 mol
        # (H errors of 1e-5 J, F9-R9). The identity is imposed by projecting out that component.
        D_ult = D_ult - np.outer(D_ult @ ult, ult) / float(ult @ ult)
        J = np.zeros(((k - 1) * m, (k - 1) * m))
        for a in range(k - 1):
            B = np.empty((m, m))
            for j in range(m):
                d = 1e-6
                pp, pm = ps[a].copy(), ps[a].copy()
                pp[j] *= math.exp(d)
                pm[j] *= math.exp(-d)
                B[:, j] = (mu_de(tipos[a], pp) - mu_de(tipos[a], pm)) / (2 * d) / RT
            # in ln n the same identity reads sum_j dmu_i/d ln n_j = 0: every row of the own-phase block sums to zero
            B -= B.sum(axis=1, keepdims=True) / m
            J[a * m:(a + 1) * m, a * m:(a + 1) * m] += B
            for b in range(k - 1):
                for j in range(m):
                    J[a * m:(a + 1) * m, b * m + j] += ps[b][j] * D_ult[:, j] / RT
    except (FloatingPointError, ValueError, OverflowError):
        return None
    return J


Sistema._jacobiano_reparto = _jacobiano_reparto


# ------------------------------------------------------------------------------------------------------------
# F8e repairs R1, R2, R3 and R6 (1 January 2027): the boundary where the declared limits are applied.
#
# Every operation below iterates over states of its own, so none of them can be judged state by state (the
# reasons, and the false refusals the first version produced, are beside `_sin_limites`). Each of them holds the
# guard for the whole of its run and, WHEN IT IS THE OUTERMOST SUCH CALL on this system, applies the declared
# limits to the state it returns. A nested call checks nothing: the outermost one judges the answer, once.
#
# The list is explicit rather than a blanket rule, but the safe default now runs the other way round from the
# first version's: an operation that is added later and is not here keeps the limits on for its own iteration,
# which refuses too much rather than too little, and is visible at once instead of silently certifying a liquid
# outside the band. `mu`, `fase` and `lv_ln_k` are deliberately NOT here: they are the entry points whose
# argument IS the state, and they check it whenever they are not inside one of these.
# ------------------------------------------------------------------------------------------------------------
def _limitado_al_devolver(f):
    import functools

    @functools.wraps(f)
    def envoltura(self, *a, **k):
        if self._buscando():                       # nested: the outermost call judges what comes back
            return f(self, *a, **k)
        with self._sin_limites():
            salida = f(self, *a, **k)
        self._limites_estado(salida)
        return salida
    return envoltura


for _nombre_iterativo in ("equilibrio_TP", "equilibrio_isobaro", "equilibrio_PH", "equilibrio_UP",
                          "equilibrio_TV", "equilibrio_UV", "prueba_estabilidad", "flash_rapido", "_newton",
                          "_uv_saturado", "_uv_trazas", "_isobaric_by_phase_amounts", "_TP_seguro"):
    setattr(Sistema, _nombre_iterativo, _limitado_al_devolver(getattr(Sistema, _nombre_iterativo)))
del _nombre_iterativo
