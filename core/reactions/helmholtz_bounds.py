"""Certified enclosures of the Peng-Robinson Helmholtz energy over a box of (T, V, n) (F5, Claude, 29 December 2026).

    helmholtz_bounds(provider, nu, box, *, phase_id) -> dict

At given T, V and n the Helmholtz energy of a cubic equation of state is explicit, so no volume root enters. With
B = sum b_i n_i, beta = B/V, D = sum_ij (1 - k_ij) sqrt(a_i a_j) n_i n_j (core/termodinamica/cubic_eos.py), N = sum n_i:

    A_res = R T F,     F = -N ln(1 - beta) - D phi(beta) / (R T V),
    phi(beta) = ln((1 + d1 beta)/(1 + d2 beta)) / (beta (d1 - d2)),   d1 = 1 + sqrt 2, d2 = 1 - sqrt 2.

The potentials carry the gas formation reference, mu_i0(T) = g_i^ig(T, P0) + Hf_i - T S0_i:

    mu_i = mu_i0(T) + R T ln(n_i R T/(V P0)) + dA_res/dn_i,          P = N R T/V - dA_res/dV,
    g_j  = sum_i nu_ji mu_i/(R T),   dg_j/dT|_{V,n} = -sum_i nu_ji u_i/(R T^2),  u_i = dU/dn_i|_{T,V},
    A_nn = R T (diag(1/n_i) + F_nn),   C_v = sum_i n_i (cp_i^ig - R) + T D_TT phi/V.

The certificate of a box is C_v > 0, dP/dV < 0 and A_nn positive definite at every point of it. A_nn positive
definite is the condition of local (intrinsic) stability: small splits of the phase raise A, so the box holds no
spinodal state. It does not exclude a metastable phase; the global tangent-plane test of the package does, and
it runs at the states of a simulation, not here.

Enclosure method. phi and its derivatives: 1/((1 + d1 u)(1 + d2 u)) = (d1/(1 + d1 u) - d2/(1 + d2 u))/(d1 - d2) has a
k-th derivative of the sign (-1)^k for 0 <= u < 1, because 1/(sqrt 2 - 1 + u) > 1/(sqrt 2 + 1 - u) there, and
phi(beta) = int_0^1 ds/((1 + d1 beta s)(1 + d2 beta s)). So phi^(k) is monotone and its exact range is given by the two
ends. Every quantity is then written with sums that share no hidden cancellation, evaluated with first-order interval
automatic differentiation in (T, V, n), and the natural extension is intersected with the mean-value form at the
midpoint. The tests of definiteness use C M C^T, with C an approximate inverse Cholesky factor of the midpoint matrix:
if that interval matrix is strictly diagonally dominant with a positive diagonal, every M of the box is positive
definite (Gershgorin, and congruence by a matrix that is then necessarily regular). A box that fails is reported as
not certified; no value is ever sampled in its place.

Rounding, precision, box checks and the outward binary64 endpoints are those of core/reactions/jacobian_bounds.py. Only
the Peng-Robinson package with its van der Waals mixing rule is enclosed (PSRK is not: PROVIDER_UNSUPPORTED).
"""

import math

import numpy as np
from mpmath import iv

from core import mezclas_datos as _md
from core.reactions import chemical_equilibrium as _ce
from core.reactions import jacobian_bounds as _jb
from core.termodinamica import cubic_eos
from core.termodinamica import interval_ad as ad

FORMAT = "rage.helmholtz-bounds"
VERSION = 1
_I = _jb._I

METHOD = (
    "mpmath interval arithmetic with first-order interval automatic differentiation in (T, V, n) of the explicit "
    "Peng-Robinson residual Helmholtz derivatives: natural extension intersected with the mean-value form at the "
    "binary64 midpoint; exact monotone ranges of the attractive function phi(B/V) and its derivatives; positive "
    "definiteness by strict diagonal dominance after congruence with an approximate inverse Cholesky factor.")
ASSUMPTIONS = (
    "Provider function: one phase of the Peng-Robinson package (van der Waals one-fluid mixing) at given T, V and n; "
    "mu carries the gas formation reference (Hf - T S0) once and no reaction heat is added.",
    "Provider data (a_c, b, m, T_c, k_ij, Poling cp/R, Hf, S0, R, T0, P0) are taken as exact binary64 values.",
    "A positive definite A_nn proves local stability of the phase, not that it is the global minimum: the tangent-plane "
    "test of the package decides that at the states of a run.",
    "Absolute entropies stand in for formation entropies only for exactly element-balanced rows (checked).",
)


def supported(provider):
    """True for a phase of the Peng-Robinson package with the gas formation reference."""
    full = getattr(getattr(provider, "sistema", None), "full", None)
    return type(full) is cubic_eos.PengRobinsonMixture and getattr(provider, "anchor", None) == "gas"


# --- the attractive function ----------------------------------------------------------------------------------
def _phi_point(k, u):
    """phi^(k)(u) at an interval u, from phi = L/u with L' = 1/((1 + d1 u)(1 + d2 u)) and L(0) = 0."""
    s2 = iv.sqrt(_I(2))
    d1, d2 = 1 + s2, 1 - s2
    p1, p2 = d1 / (1 + d1 * u), d2 / (1 + d2 * u)
    # u phi = L gives u phi^(k) + k phi^(k-1) = L^(k)
    value = iv.log((1 + d1 * u) / (1 + d2 * u)) / (d1 - d2) / u
    for j in range(1, k + 1):
        derivative = (-1) ** (j - 1) * math.factorial(j - 1) * (p1 ** j - p2 ** j) / (d1 - d2)
        value = (derivative - j * value) / u
    return value


def _phi(k, beta):
    """AD of phi^(k)(beta), 0 < beta < 1, first order; the range is taken from the two ends (monotone)."""
    lo, hi = _jb._lo(beta.v), _jb._hi(beta.v)
    if not (lo > 0 and hi < 1):
        raise ValueError("B/V is not inside (0, 1): the volume does not exceed the co-volume on the whole box")
    ends = [[_phi_point(j, _I(v)) for v in (lo, hi)] for j in (k, k + 1)]
    f0, f1 = (_jb._join(*pair) for pair in ends)
    return beta._unary(f0, f1, _I(0))          # order 1: the second-derivative argument is not used


class _Mixture:
    """Order-1 AD forms of the residual derivatives at AD arguments T, V, n."""

    def __init__(self, eos, T, V, n):
        self.eos, self.T, self.V, self.n = eos, T, V, n
        nc = len(n)
        c = lambda a: [_I(float(v)) for v in a]
        self.b, ac, m, Tc = c(eos.b), c(eos.ac), c(eos.m), c(eos.Tc)
        self.R = _I(cubic_eos.R)
        self.k = [[_I(1) - _I(float(eos.kij[i, j])) for j in range(nc)] for i in range(nc)]
        self.plain = not np.any(eos.kij)
        root = ad.power(T, 0.5, "T")
        cube = ad.power(T, 1.5, "T")
        # r_i = sqrt(a_i(T)), linear and decreasing in sqrt(T) while alpha^(1/2) > 0
        self.r = [(-root.scale(m[i] / iv.sqrt(Tc[i])) + (1 + m[i])).scale(iv.sqrt(ac[i])) for i in range(nc)]
        for i, r in enumerate(self.r):
            ad.require_positive(r.v, f"alpha^(1/2) of species {i}")
        slope = [m[i] * iv.sqrt(ac[i] / Tc[i]) for i in range(nc)]
        self.r1 = [root.reciprocal().scale(-s / 2) for s in slope]
        self.r2 = [cube.reciprocal().scale(s / 4) for s in slope]
        self.N = self._sum(n)
        self.B = self._sum([v.scale(b) for v, b in zip(n, self.b)])
        self.beta = self.B / V
        self.phi = [_phi(j, self.beta) for j in range(3)]
        self.free = 1 / (1 - self.beta)                      # 1/(1 - B/V) = V/(V - B)
        self.W = [self._weighted(i, self.r) for i in range(nc)]
        self.W1 = [self._weighted(i, self.r1) for i in range(nc)]
        self.D, self.DT, self.DTT = self._attraction()

    @staticmethod
    def _sum(terms):
        total = terms[0]
        for term in terms[1:]:
            total = total + term
        return total

    def _weighted(self, i, r):
        """sum_j (1 - k_ij) n_j r_j"""
        return self._sum([(nj * rj).scale(self.k[i][j]) for j, (nj, rj) in enumerate(zip(self.n, r))])

    def _attraction(self):
        """D and its first two temperature derivatives; with k_ij = 0, D = (sum n_i r_i)^2 has no repeated sums."""
        sums = lambda r, W: self._sum([(n * x) * w for n, x, w in zip(self.n, r, W)])
        if self.plain:
            S, S1 = self.W[0], self.W1[0]
            S2 = self._weighted(0, self.r2)
            return S * S, (S * S1).scale(2), (S * S2).scale(2) + (S1 * S1).scale(2)
        return (sums(self.r, self.W), sums(self.r1, self.W).scale(2),
                sums(self.r2, self.W).scale(2) + sums(self.r1, self.W1).scale(2))

    # Every derivative of F = A_res/(R T); D_i = 2 r_i W_i, D_ij = 2 (1 - k_ij) r_i r_j.
    def Di(self, i):
        return (self.r[i] * self.W[i]).scale(2)

    def DiT(self, i):
        return (self.r1[i] * self.W[i] + self.r[i] * self.W1[i]).scale(2)

    def residual_energy(self):
        """A_res [J]"""
        return (self.N * self.T * ad.log(1 - self.beta, "1 - B/V")).scale(-self.R) - self.D * self.phi[0] / self.V

    def F_n(self, i):
        repulsion = (self.N * self.free / self.V).scale(self.b[i]) - ad.log(1 - self.beta, "1 - B/V")
        attraction = self.Di(i) * self.phi[0] + (self.D * self.phi[1] / self.V).scale(self.b[i])
        return repulsion - attraction / (self.T * self.V).scale(self.R)

    def F_nn(self, i, j):
        bi, bj, x = self.b[i], self.b[j], self.free / self.V
        repulsion = x.scale(bi + bj) + (self.N * x * x).scale(bi * bj)
        attraction = ((self.r[i] * self.r[j] * self.phi[0]).scale(2 * self.k[i][j])
                      + (self.Di(j).scale(bi) + self.Di(i).scale(bj)) * self.phi[1] / self.V
                      + (self.D * self.phi[2] / (self.V * self.V)).scale(bi * bj))
        return repulsion - attraction / (self.T * self.V).scale(self.R)

    def F_nT(self, i):
        psi_i = self.DiT(i) - self.Di(i) / self.T
        psi = self.DT - self.D / self.T
        return -(psi_i * self.phi[0] + (psi * self.phi[1] / self.V).scale(self.b[i])) / (self.T * self.V).scale(self.R)

    def A_TT(self):
        """d2 A_res/dT2 = -D_TT phi/V [J/K2]"""
        return -(self.DTT * self.phi[0] / self.V)

    def _q(self):
        return 1 + self.beta.scale(2) - self.beta * self.beta

    def pressure(self):
        return (self.N * self.T * self.free / self.V).scale(self.R) - self.D / (self.V * self.V * self._q())

    def dP_dV(self):
        x, q = self.free / self.V, self._q()
        return ((self.D * (1 + self.beta) / (self.V * self.V * self.V * q * q)).scale(2)
                - (self.N * self.T * x * x).scale(self.R))

    def heat_capacity(self):
        """C_v = R sum n_i (cp_i/R - 1) - T d2A_res/dT2 [J/K]"""
        ideal = []
        for n, e in zip(self.n, self.eos.esp):
            cp = ad.const(-1.0, 1)
            for k, a in enumerate(e.cp):
                cp = cp + ad.power(self.T, k).scale(_I(float(a)))
            ideal.append(n * cp)
        return self._sum(ideal).scale(self.R) - self.T * self.A_TT()


# --- enclosures over a box ------------------------------------------------------------------------------------
def _variables(lower, upper):
    T, V, *n = [ad.var(a, b, k, order=1) for k, (a, b) in enumerate(zip(lower, upper))]
    return T, V, n


def _quantities(provider, NU, mixture):
    """Flat {key: AD} of every published quantity; keys are tuples (name, indices...)."""
    nc = len(mixture.n)
    out = {("A_res",): mixture.residual_energy(), ("P",): mixture.pressure(), ("dP_dV",): mixture.dP_dV(),
           ("Cv",): mixture.heat_capacity(), ("A_res_TT",): mixture.A_TT()}
    RT = mixture.T.scale(mixture.R)
    Fn, FnT = [mixture.F_n(i) for i in range(nc)], [mixture.F_nT(i) for i in range(nc)]
    for i in range(nc):
        out["A_res_n", i] = RT * Fn[i]
        out["A_res_nT", i] = Fn[i].scale(mixture.R) + RT * FnT[i]
        for j in range(i, nc):
            F = mixture.F_nn(i, j)
            out["A_res_nn", i, j] = RT * F
            # G_ij = (d mu_i/dn_j)/(R T)
            out["G", i, j] = F + mixture.n[i].reciprocal() if i == j else F
    for r, row in enumerate(NU):
        used = [i for i in range(nc) if row[i] != 0]
        nu = {i: _I(float(row[i])) for i in used}
        change = sum((nu[i] for i in used), _I(0))
        terms = [(ad.log(mixture.n[i], "amount") + Fn[i]).scale(nu[i]) for i in used]
        out["g_mixture", r] = mixture._sum(terms) + ad.log(RT / mixture.V.scale(_I(_ce.P0)), "R T/(V P0)").scale(change)
        out["dg_dT_mixture", r] = mixture._sum([FnT[i].scale(nu[i]) for i in used]) + mixture.T.reciprocal().scale(change)
    return out


class _Gas:
    """The attribute names that the ideal-gas reaction forms of jacobian_bounds read."""

    def __init__(self, provider):
        self.especies, self.Hf, self.S0 = provider.sistema.full.esp, provider.Hf, provider.S0


def _midpoint(lo, hi):
    return min(max(lo / 2 + hi / 2, lo), hi)


def _enclose(provider, NU, box):
    """{key: interval} over the box: the natural extension met with the mean-value form."""
    eos = provider.sistema.full
    lower, upper = [p[0] for p in box], [p[1] for p in box]
    middle = [_midpoint(*p) for p in box]
    wide = _quantities(provider, NU, _Mixture(eos, *_variables(lower, upper)))
    point = lower == upper
    centre = wide if point else _quantities(provider, NU, _Mixture(eos, *_variables(middle, middle)))
    shift = [_I(a, b) - _I(m) for a, b, m in zip(lower, upper, middle)]
    out = {}
    for key, value in wide.items():
        if point:
            out[key] = value.v
            continue
        mean = centre[key].v
        for k, slope in value.g.items():
            mean = mean + slope * shift[k]
        out[key] = _jb._meet(value.v, mean)
    gas = _Gas(provider)
    for r, row in enumerate(NU):
        reaction, A, dA = _jb._Reaction(gas, row), None, None
        for a, b in _jb._T_pieces(*box[0]):
            Ap, dAp = _jb._mean_value(reaction.A, reaction.dA, a, b), _jb._mean_value(reaction.dA, reaction.d2A, a, b)
            A, dA = (Ap, dAp) if A is None else (_jb._join(A, Ap), _jb._join(dA, dAp))
        out["g", r] = A + out.pop(("g_mixture", r))
        out["dg_dT", r] = dA + out.pop(("dg_dT_mixture", r))
    return out, centre


def positive_definite(matrix):
    """True when every symmetric matrix in the interval matrix is proved positive definite. False proves nothing."""
    size = len(matrix)
    middle = np.array([[float((_jb._lo(v) + _jb._hi(v)) / 2) for v in row] for row in matrix])
    try:
        C = np.linalg.inv(np.linalg.cholesky((middle + middle.T) / 2))
    except np.linalg.LinAlgError:
        return False
    if not np.all(np.isfinite(C)):
        return False
    C = [[_I(float(v)) for v in row] for row in C]
    left = [[sum((C[i][k] * matrix[k][j] for k in range(size)), _I(0)) for j in range(size)] for i in range(size)]
    for i in range(size):
        row = [sum((left[i][k] * C[j][k] for k in range(size)), _I(0)) for j in range(size)]
        # The radius is summed with outward rounding too, so its upper end bounds every matrix of the box.
        if not _jb._lo(row[i] - sum((abs(v) for j, v in enumerate(row) if j != i), _I(0))) > 0:
            return False
    return True


def _symmetric(values, name, size):
    return [[values[(name, min(i, j), max(i, j))] for j in range(size)] for i in range(size)]


def _failures(values, size):
    """Located conditions of one stable phase that the enclosure does not prove."""
    out = []
    if not _jb._lo(values[("Cv",)]) > 0:
        out.append(("HEAT_CAPACITY_NOT_POSITIVE", "bounds.Cv", "C_v is not proved positive"))
    if not _jb._hi(values[("dP_dV",)]) < 0:
        out.append(("MECHANICAL_STABILITY_NOT_PROVED", "bounds.dP_dV", "dP/dV < 0 is not proved"))
    if not positive_definite(_symmetric(values, "G", size)):
        out.append(("PHASE_STABILITY_NOT_PROVED", "bounds.A_nn", "A_nn is not proved positive definite"))
    return out


def _box(box, size):
    if not isinstance(box, dict) or set(box) != {"T", "V", "n"}:
        keys = sorted(box) if isinstance(box, dict) else type(box).__name__
        raise _jb._err("BOX_KEYS", f"box must have exactly the keys T, V, n; got {keys}.", "box")
    T, V, n = _jb._check_box({"T": box["T"], "P": box["V"], "n": box["n"]}, size)
    return [T, V, *n]


def _published(values, NU, size):
    pair = _jb._to_pair
    matrix = lambda name: [[pair(v) for v in row] for row in _symmetric(values, name, size)]
    RT = values["RT"]
    G = _symmetric(values, "G", size)
    out = {name: pair(values[(name,)]) for name in ("A_res", "P", "dP_dV", "Cv", "A_res_TT")}
    out.update(A_res_n=[pair(values["A_res_n", i]) for i in range(size)],
               A_res_nT=[pair(values["A_res_nT", i]) for i in range(size)], A_res_nn=matrix("A_res_nn"),
               A_nn=[[pair(RT * v) for v in row] for row in G],
               g=[pair(values["g", r]) for r in range(len(NU))], dg_dT=[pair(values["dg_dT", r]) for r in range(len(NU))],
               dg_dn=[[pair(sum((_I(float(row[i])) * G[i][k] for i in range(size) if row[i] != 0), _I(0)))
                       for k in range(size)] for row in NU])
    return out


def _with_precision(call):
    """Run at the shared interval precision, restored afterwards; None when other code changed it meanwhile."""
    with _jb._PRECISION_LOCK:
        old = iv.prec
        iv.prec = _jb.PRECISION_BITS
        try:
            result = call()
            return result if iv.prec == _jb.PRECISION_BITS else None
        finally:
            iv.prec = old


def helmholtz_bounds(provider, nu, box, *, phase_id):
    """Outward-rounded enclosures over the whole box {"T": [K], "V": [m3], "n": [[mol], ...]} and the proof that every
    state in it is one locally stable phase (module docstring).

    nu: reaction rows x provider species, products positive. Returned bounds, SI: A_res, A_res_n, A_res_nn, A_res_nT,
    A_res_TT, P, dP_dV, Cv, A_nn = d mu_i/dn_j|_{T,V}, and per reaction g, dg_dn and dg_dT at fixed V. A box outside the
    model's domain, or whose stability is not proved, returns certified False with located diagnostics; then `bounds`
    holds the enclosures, when they exist, and `refuted` tells whether the midpoint itself violates a condition, so
    that no subdivision can help. Malformed input raises ChemicalEquilibriumError."""
    if phase_id != getattr(provider, "tipo", None):
        raise _jb._err("PHASE_MISMATCH", f"Provider phase is {getattr(provider, 'tipo', None)}, not {phase_id}.", "phase_id")
    result = {"format": FORMAT, "version": VERSION, "certified": False, "refuted": False, "phase_id": phase_id, "bounds": None,
              "proof": None, "diagnostics": []}
    report = lambda code, path, message: result["diagnostics"].append({"code": code, "path": path, "message": message})
    if not supported(provider):
        result["refuted"] = True
        report("PROVIDER_UNSUPPORTED", "provider", "Certified Helmholtz bounds exist for the Peng-Robinson package (van der "
               "Waals mixing) with the gas formation reference only.")
        return result
    eos, size = provider.sistema.full, len(provider.cas)
    NU = _jb._check_nu(nu, size)
    for r, row in enumerate(NU):
        if not np.any(row):
            raise _jb._err("NU_ZERO_ROW", f"Reaction row {r} has no nonzero coefficient, so it is not a reaction.", f"nu[{r}]")
    intervals = _box(box, size)
    lo, hi = provider.sistema.T_rango
    proof = {"temperature": {"box": list(intervals[0]), "package_range": [float(lo), float(hi)]}}
    result.update(species=list(provider.cas), nu=NU.tolist(), fingerprints=fingerprints(provider),
                  box={"T": list(intervals[0]), "V": list(intervals[1]), "n": [list(p) for p in intervals[2:]]})
    if not (lo <= intervals[0][0] and intervals[0][1] <= hi):
        result["refuted"] = True
        report("OUT_OF_DOMAIN", "box.T", f"T box [{intervals[0][0]:g}, {intervals[0][1]:g}] K leaves the package domain "
               f"[{lo:g}, {hi:g}] K.")
        return result
    _jb._element_validity(provider, NU, result["diagnostics"], proof)
    if result["diagnostics"]:
        result["refuted"] = True
        return result

    def evaluate():
        try:
            values, centre = _enclose(provider, NU, intervals)
        except ValueError as exc:                           # V > B or alpha^(1/2) > 0 not proved on the box
            try:
                middle = [_midpoint(*p) for p in intervals]
                _Mixture(eos, *_variables(middle, middle))
                refuted = False
            except ValueError:
                refuted = True
            return None, [("ENCLOSURE_DOMAIN", "box", str(exc))], refuted
        values["RT"] = _I(*intervals[0]) * _I(cubic_eos.R)
        failures = _failures(values, size)
        # At a point the enclosures are sharp, so a condition that fails there is false, not only unproved.
        refuted = bool(failures) and bool(_failures({k: v.v for k, v in centre.items()}, size))
        return _published(values, NU, size), failures, refuted
    outcome = _with_precision(evaluate)
    if outcome is None:
        report("PRECISION_CHANGED", "proof.precision_bits", "mpmath iv.prec was changed by other code during the evaluation.")
        return result
    result["bounds"], failures, result["refuted"] = outcome
    for code, path, message in failures:
        report(code, path, message + " over the box, so its states are not proved to be one stable phase.")
    if result["bounds"] is not None:
        flat = [v for value in result["bounds"].values() for v in np.ravel(value)]
        if not all(math.isfinite(v) for v in flat):
            report("NONFINITE_BOUND", "bounds", "An enclosure is not finite in binary64.")
    if not result["diagnostics"]:
        result.update(certified=True, proof={"method": METHOD, "rounding": _jb.ROUNDING, "assumptions": list(ASSUMPTIONS),
                                             "validity": proof, "precision_bits": _jb.PRECISION_BITS})
    return result


def fingerprints(provider):
    """Hashes of the package data, the ideal-gas records and the formation reference that the bounds enclose."""
    eos = provider.sistema.full
    package = {"provider": "EOSPhase", "package": provider.sistema.paquete.id, "tipo": provider.tipo, "species": list(provider.cas),
               "R": cubic_eos.R, "P0": _ce.P0, "T0": _md.T0, "T_range": [float(v) for v in provider.sistema.T_rango],
               **{k: np.asarray(getattr(eos, k)).tolist() for k in ("ac", "b", "m", "Tc", "kij")}}
    pure = [{"cas": e.cas, "cp_over_R": list(e.cp), "T_cp": list(e.T_cp)} for e in eos.esp]
    formation = {"Hf": [float(v) for v in provider.Hf], "S0": [float(v) for v in provider.S0], "species": list(provider.cas),
                 "provenance": provider.provenance.get("formation"), "anchor": provider.anchor}
    return {"package": _jb._digest(package), "pureData": _jb._digest(pure), "formationReference": _jb._digest(formation)}


# --- the executed state ---------------------------------------------------------------------------------------
def state_at_volume(provider, nu, T, V, n):
    """g, dg/dn and dg/dT at fixed V, P, U and C_v of the phase at (T, V, n) in binary64, from the package's own
    Helmholtz function (`cubic_eos`), with the formation reference of the provider. `affinity_RT`, `T`, `P` and `n`
    have the meaning of `evaluate_reactions`, so `certify_reactions` can recompute the state from (T, P, n)."""
    eos, NU = provider.sistema.full, np.atleast_2d(np.asarray(nu, dtype=float))
    n, R, T, V = np.asarray(n, dtype=float), cubic_eos.R, float(T), float(V)
    state = {"valid": False, "T": T, "V": V, "n": n.tolist(), "nu": NU.tolist(), "_provider": provider,
             "validity": {"positive_amounts": bool(np.all(n > 0)), "domain": True, "message": ""}}
    if not np.all(n > 0):
        state["validity"]["message"] = "An amount is zero or negative: ln a_i is not finite; nothing is clipped."
        return state
    lo, hi = provider.sistema.T_rango
    if not (lo <= T <= hi and V > float(n @ eos.b)):
        state["validity"].update(domain=False, message=f"T = {T:.6g} K and V = {V:.6g} m3 are outside the package domain.")
        return state
    U, Cv = internal_energy(eos, provider.Hf, T, V, n)
    Fn, FV, _ = eos.gradient(T, V, n)
    Fij, _, _ = eos.hessian_TV(T, V, n)
    FnT = eos.gradient(T + 1j * cubic_eos.CS_H * T, V, n)[0].imag / (cubic_eos.CS_H * T)
    P = R * T * (n.sum() / V - FV)
    mu = provider.mu_standard(T, P) + R * T * (np.log(n * R * T / (V * _ce.P0)) + Fn)
    # u_i = dU/dn_i at fixed T and V
    u = np.array([e.h_ig(T) for e in eos.esp]) + provider.Hf - R * T - R * T * T * FnT
    state.update(valid=True, P=float(P), mu=mu.tolist(), affinity_RT=(NU @ mu / (R * T)).tolist(), U=U, Cv=Cv,
                 u_partial=u.tolist(), dg_dn=(NU @ (np.diag(1 / n) + Fij)).tolist(), dg_dT=(-(NU @ u) / (R * T * T)).tolist())
    return state


def internal_energy(eos, shift, T, V, n):
    """(U, C_v) [J, J/K] of the phase at (T, V, n): U = sum n_i (h_i^ig - R T + shift_i) - R T^2 F_T, with the constant
    molar enthalpy shift of the reference. With k_ij = 0 the attraction is convex in T, so C_v > 0 and U is increasing."""
    R = cubic_eos.R
    n = np.asarray(n, dtype=float)
    ideal = float(n @ (np.array([e.h_ig(T) for e in eos.esp]) + np.asarray(shift) - R * T))
    FT = eos.gradient(T, V, n)[2]
    a, da = eos.a_pure(T)
    r, r1 = np.sqrt(a), da / (2 * np.sqrt(a))
    r2 = eos.m * np.sqrt(eos.ac / eos.Tc) / (4 * T ** 1.5)
    k = 1 - eos.kij
    DTT = 2 * ((n * r2) @ k @ (n * r) + (n * r1) @ k @ (n * r1))
    B = float(n @ eos.b)
    f = math.log((V + cubic_eos.D1 * B) / (V + cubic_eos.D2 * B)) / (B * (cubic_eos.D1 - cubic_eos.D2))
    return (float(ideal - R * T * T * FT), float(n @ np.array([e.cp_ig(T) for e in eos.esp]) - R * n.sum() + T * DTT * f))
