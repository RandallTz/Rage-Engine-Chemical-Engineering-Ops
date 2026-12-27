"""Seeded closures and analytic sensitivities of the cubic EOS packages for derived execution (F8b, Claude).

`derived_bridge` lowers the Thermodynamics nodes of a deduced model. For `peng-robinson-vdw1f` and `psrk-unifac` it
uses `EOSSystem`, which wraps `eos_package.PaqueteEOS`: the potentials, the certified flashes, the domain and the
fingerprint are the package's own. This module adds what an integrator needs and the package did not have:

1. The linearization of a state of fixed phase set. With F = A^r/RT(T, V, n) of each phase, the package gives
   (`PaqueteEOS._phase_derivatives`) V_T, V_P, vbar_i, c = (dH/dT)_P, d = (dH/dP)_T, hbar_i and
   G_ij = (d ln f_i/dn_j)_TP. The unknowns of a state are (T, P) and, with two phases, the liquid amounts n^L
   (n^V = n - n^L). Their equations and exact differentials are

       ln f_i^V = ln f_i^L:   -(G^V + G^L) dn^L + G^V dn - (hbar_i^V - hbar_i^L)/RT^2 dT + (vbar_i^V - vbar_i^L)/RT dP = 0
       H = sum_k H^k:         c dT + d dP + hbar^V.dn + (hbar^L - hbar^V).dn^L = dH
       V = sum_k V^k:         V_T dT + V_P dP + vbar^V.dn + (vbar^L - vbar^V).dn^L = dV
       U = H - P V:           dH - P dV - V dP = dU.

   (d ln f_i/dT)_P = -(hbar_i - h_i^ig)/RT^2 and (d ln f_i/dP)_T = vbar_i/RT. The ideal-gas term cancels.
2. A Newton closure on those equations. For the UV, PH specifications of a stable system the equilibrium state is
   unique (S is maximal at given U, V, n and at given H, P, n), so any state that meets the specification and passes the
   certificate is the state the package's bracketed flash finds. The iteration only locates it. What is published
   is a fresh `flash_TP` (one phase) or `certify_state` (two phases: equal fugacities and a new tangent-plane search);
   a one-phase root that its own flash splits restarts with that split, and a phase whose amount vanishes is removed.
   Without a certified result the package's bracketed flash runs, unchanged.
3. The start of an unseeded closure: Wilson K values, Rachford-Rice and one root in T (and in P for UV). It is an
   estimate and is never published. A UV closure also tries the homogeneous phase that fills the volume, and a nearly
   pure mixture the saturation plateau of its main species.
4. The saturation plateau of a pure species for UV (the package has it for PH): at T the Maxwell pressure gives both
   saturated phases, the volume fixes the vapour fraction q, and U(T) = n [u^L + q (u^V - u^L)] is solved for T.
5. The state at a given temperature and P or V (`at_temperature`), for the initial datum of a volume.
6. The potentials of one declared phase for chemical equilibrium (`EOSPhase`), from the same fugacities.

Rejections are located (`mezclas.FueraDeAlcance` with `cause`): a liquid-liquid split, a state outside the
temperature or pressure window, a species or group without data.
"""

import copy
import math
from types import SimpleNamespace

import numpy as np
from scipy.optimize import brentq

from core import mezclas as mz

from core.reactions import chemical_equilibrium as ce

from . import cubic_eos, cubic_flash
from .eos_package import P_BOUNDS, PaqueteEOS, _located

R = mz.R
MAX_NEWTON = 40
ABSENT = 1e-10           # a phase fraction driven below this is removed
STEP_TOL = 1e-9          # last relative step (quadratic convergence: the error left is its square)
STABLE_ROOT = 1e-8       # relative volume difference between a published phase and the least-G root
SAME_PHASE = 1e-6        # composition and volume distance below which a split is the trivial solution
PLATEAU_TR = (0.36, 0.9995)     # T/Tc between which the Maxwell solve of a pure species converges
NEARLY_PURE = 1e-4       # total share of the other species below which the pure plateau is a useful start
FAR_BELOW = 20.0         # RT per mole below the unmixed pure liquids at the lower temperature: no state of the window
_NUMERICAL_ERRORS = (np.linalg.LinAlgError, FloatingPointError, ZeroDivisionError)


def _last_call(function):
    """The function with its last real result kept (compared by the exact bits of the arguments). Key and value are read
    and replaced as one tuple, because threads of the server share a cached system."""
    kept = [(None, None)]

    def call(*args):
        if any(np.iscomplexobj(a) for a in args):
            return function(*args)
        key = tuple(np.asarray(a, dtype=float).tobytes() for a in args)
        last, value = kept[0]
        if last != key:
            value = function(*args)
            value.setflags(write=False)
            kept[0] = key, value
        return value
    return call


def _guarded(eos):
    """The same equation of state, whose volume-root search raises a located `not_converged` for a trial whose
    composition is not finite. At a cold trial point a split of an aqueous mixture can underflow the amount of a species
    to zero, and numpy then raises a raw LinAlgError. As a located cause it is what `cubic_flash` expects of a trial
    that cannot be evaluated: the split is started from the next tangent-plane minimum, or the bracket search passes by.

    The copy also skips repeated work, without changing a bit of any result (a certificate takes several hundred fugacity
    evaluations): the roots and the fugacities of one PSRK trial share its alpha_i(T) and ln gamma_i(T, x), and ln phi_i
    does not need F_T, which PSRK takes by a complex step."""
    out = copy.copy(eos)
    if hasattr(eos, "gE"):
        excess = copy.copy(eos.gE)
        object.__setattr__(excess, "lngamma", _last_call(excess.lngamma))
        object.__setattr__(out, "gE", excess)
        object.__setattr__(out, "alpha_pure", _last_call(out.alpha_pure))
        potentials = copy.copy(out)
        object.__setattr__(potentials, "F", lambda T, V, n: math.nan)      # F_T of the gradient, discarded by ln_phi_Z
        object.__setattr__(out, "ln_phi_Z", potentials.ln_phi_Z)
    plain = out.z_roots

    def z_roots(T, P, x):
        try:
            return plain(T, P, x)
        except np.linalg.LinAlgError as error:
            raise cubic_eos.CubicOutOfScope("The composition of a trial phase is not finite.", cause="not_converged",
                                            T=T, P=P) from error
    object.__setattr__(out, "z_roots", z_roots)
    return out


class _Package(PaqueteEOS):
    """`PaqueteEOS` over the guarded equation of state. The package itself, which the v2 path uses, is not changed."""

    def __init__(self, *args):
        self._guarded_cache = {}
        super().__init__(*args)

    def _eos(self, idx):
        key = tuple(idx)
        if key not in self._guarded_cache:
            self._guarded_cache[key] = _guarded(super()._eos(key))
        return self._guarded_cache[key]


def _liquid_like(eos, T, P, x, Z):
    return cubic_flash._label_single(eos, T, P, x, Z) == "liquido"


class _PureLiquidReference:
    """h_L and s_L of the package's own pure liquid, for the liquid formation anchor of `PackagePhase`."""

    def __init__(self, system, i):
        self.system, self.i = system, i

    def _props(self, T, P):
        pure = self.system.pure(self.i, T, P, "liquido")
        if pure is None:
            raise mz.FueraDeAlcance("no_soportado", f"{self.system.cas[self.i]} has no liquid root at T = {T:.6g} K, "
                                    f"P = {P:.6g} Pa in {self.system.paquete.id}: the liquid formation reference is "
                                    "not available.", cause="no_liquid_reference", species=[self.system.cas[self.i]])
        return pure

    def h_L(self, T, P):
        return self._props(T, P)["h"]

    def s_L(self, T, P):
        return self._props(T, P)["s"]


class EOSSystem:
    """One cubic EOS package over an ordered species list, with the interface that `derived_bridge` reads."""

    solo_liquido = False

    def __init__(self, package_id, species):
        self.package = _Package(package_id, tuple(species))
        self.paquete = SimpleNamespace(id=package_id)
        self.cas = self.package.especies
        self.M = self.package.M
        self.T_rango = self.package.T_rango
        self.full = self.package._eos(range(len(self.cas)))
        self.esp = [_PureLiquidReference(self, i) for i in range(len(self.cas))]
        self._windows = {}
        self.ideal = self.full.esp                       # ideal-gas records: h_ig, cp_ig

    def dominio(self, T, P):
        self.package._dominio(T, P)

    def huella(self):
        return self.package.huella()

    # --- one phase at (T, P, n) ----------------------------------------------------------------------------
    def root(self, kind, T, P, n):
        """(Z, matches): the volume root of the declared kind and whether that root is a phase of that kind (the
        smallest or largest of several roots, or the only root when its phase-identification label agrees)."""
        x = np.asarray(n, dtype=float) / float(np.sum(n))
        try:
            zs = self.full.z_roots(T, P, x)
        except cubic_eos.CubicOutOfScope as e:
            raise _located(e) from e
        Z = zs[-1] if kind == "vapor" else zs[0]
        return Z, len(zs) > 1 or _liquid_like(self.full, T, P, x, Z) == (kind == "liquido")

    def phase(self, kind, T, P, n):
        """H, V, their T and P derivatives, and partial molar h and v of one phase holding n, on its declared root."""
        N = float(n.sum())
        Z, matches = self.root(kind, T, P, n)
        try:
            self.package._check_T(self.full, T)
            h = self.full.molar_props(T, P, n / N, Z)["h"]
            d = self.package._phase_derivatives(self.full, T, P, n, Z * N * R * T / P)
        except cubic_eos.CubicOutOfScope as e:
            raise _located(e) from e
        return {"H": h * N, "V": Z * N * R * T / P, "hbar": d["hbar"], "vbar": d["vbar"], "dH_dT": d["c"],
                "dV_dT": d["V_T"], "matches": matches}

    def energy(self, quantity, kind, T, P, n):
        """U or H [J] of one phase holding n on its declared root."""
        N = float(n.sum())
        Z, _ = self.root(kind, T, P, n)
        try:
            p = self.full.molar_props(T, P, n / N, Z)
        except cubic_eos.CubicOutOfScope as e:
            raise _located(e) from e
        return N * p["u" if quantity == "U" else "h"]

    def mu(self, kind, T, P, n):
        """mu_i = g_i^ig(T, P0) + RT ln(f_i / P0) [J/mol], f_i = x_i phi_i P, of one phase holding n on its declared root
        (package reference). Every amount must be positive."""
        x = np.asarray(n, dtype=float) / float(np.sum(n))
        Z, _ = self.root(kind, T, P, x)
        try:
            self.package._check_T(self.full, T)
            lnphi = self.full.ln_phi_Z(T, P, x, Z)
        except cubic_eos.CubicOutOfScope as e:
            raise _located(e) from e
        return self.g_ideal(T) + R * T * (np.log(x) + lnphi + math.log(P / cubic_eos.P0))

    def g_ideal(self, T):
        """Molar Gibbs energies of the pure ideal gases at T and P0 (package reference)."""
        for e in self.ideal:
            span = getattr(e, "T_cp", None)
            if span is not None and not span[0] <= T <= span[1]:
                raise mz.FueraDeAlcance("no_soportado", f"T = {T:.6g} K is outside the ideal-gas cp record of {e.cas}.",
                                        cause="outside_ideal_gas_range", T=T, species=[e.cas])
        return np.array([e.g_ig0(T) for e in self.ideal])

    def pure(self, i, T, P, kind):
        """Molar properties and (dh/dT)_P, (dv/dT)_P of pure species i on the root of that kind, or None without it."""
        eos, one = self.package._eos((i,)), np.array([1.0])
        try:
            self.package._check_T(eos, T)
            zs = eos.z_roots(T, P, one)
            Z = zs[-1] if kind == "vapor" else zs[0]
            if len(zs) == 1 and _liquid_like(eos, T, P, one, Z) != (kind == "liquido"):
                return None
            p = eos.molar_props(T, P, one, Z)
            d = self.package._phase_derivatives(eos, T, P, one, p["v"])
        except cubic_eos.CubicOutOfScope as e:
            raise _located(e) from e
        return {**p, "dh_dT": d["c"], "dv_dT": d["V_T"]}

    def single_phase_stability(self, kind, T, P, n):
        """(least tm, label of that trial): the tangent-plane test of one declared phase. The other volume root of
        the same composition is a trial as well (its tm is the difference of g/RT)."""
        idx = self.package._active(n)
        eos, z = self.package._eos(idx), n[idx] / float(np.sum(n))
        Z, matches = self.root(kind, T, P, n)
        try:
            least = eos.phase(T, P, z)
            own = float(np.dot(z, eos.ln_phi_Z(T, P, z, Z)))
            other = least["gr_RT"] - own
            if not matches or other < -cubic_flash.TOL_TM:
                return float(min(other, -2 * cubic_flash.TOL_TM)), "vapor" if kind == "liquido" else "liquido"
            trials, _ = cubic_flash.stability(eos, T, P, z) if len(idx) > 1 else ([], None)
            if not trials:
                return math.inf, None
            w, tm = min(trials, key=lambda t: t[1])
            return float(tm), cubic_flash._label_single(eos, T, P, w, eos.phase(T, P, w)["Z"])
        except cubic_eos.CubicOutOfScope as e:
            raise _located(e) from e

    # --- linearization --------------------------------------------------------------------------------------
    def _matrix(self, spec, T, P, phases, idx):
        """(A, B, blocks) of A du = B dw for u = (dn^L over idx when two phases, dT, dP) and w = (dn over all
        species of the evaluated phases, dE, dmech), E = U (UV) or H (PH) and mech = V (UV) or P (PH)."""
        nc = len(phases[0]["vbar"])
        m = len(idx) if len(phases) == 2 else 0
        A, B = np.zeros((m + 2, m + 2)), np.zeros((m + 2, nc + 2))
        vap, liq = phases[0], phases[-1]
        c, d = sum(p["c"] for p in phases), sum(p["d"] for p in phases)
        VT, VP, V = (sum(p[k] for p in phases) for k in ("V_T", "V_P", "V"))
        rows_n = np.array([vap["hbar"], vap["vbar"]])
        if m:
            k = np.asarray(idx)
            A[:m, :m] = -(vap["G"][np.ix_(k, k)] + liq["G"][np.ix_(k, k)])
            A[:m, m] = -(vap["hbar"][k] - liq["hbar"][k]) / (R * T * T)
            A[:m, m + 1] = (vap["vbar"][k] - liq["vbar"][k]) / (R * T)
            B[:m, k] = -vap["G"][np.ix_(k, k)]
        dHL = liq["hbar"][idx] - vap["hbar"][idx] if m else np.zeros(0)
        dVL = liq["vbar"][idx] - vap["vbar"][idx] if m else np.zeros(0)
        if spec == "PH":
            A[m, :m], A[m, m], A[m, m + 1] = dHL, c, d
            B[m, :nc], B[m, nc] = -rows_n[0], 1.0
            A[m + 1, m + 1], B[m + 1, nc + 1] = 1.0, 1.0
        else:                                                                    # dU = dH - P dV - V dP
            A[m, :m], A[m, m], A[m, m + 1] = dHL - P * dVL, c - P * VT, d - P * VP - V
            B[m, :nc], B[m, nc] = -(rows_n[0] - P * rows_n[1]), 1.0
            A[m + 1, :m], A[m + 1, m], A[m + 1, m + 1] = dVL, VT, VP
            B[m + 1, :nc], B[m + 1, nc + 1] = -rows_n[1], 1.0
        return A, B, (VT, VP, rows_n[1], dVL)

    def sensitivities(self, spec, state):
        """Exact derivatives of (T, P or V, amount of each phase) with respect to (n, E, mech) on the phase set of
        the state; None when the linear system is singular or a phase set is not one or two phases.

        A species absent from a two-phase state enters both phases in the ratio of the limit of infinite dilution,
        dn_i^L / dn_i^V = (n^L / n^V) (phi_i^V / phi_i^L), so its column is the one-sided derivative dn_i > 0."""
        T, P = float(state.T), float(state.P)
        n = np.asarray(state.n, dtype=float)
        fases = sorted(state.fases, key=lambda f: f.tipo != "vapor")
        if len(fases) not in (1, 2):
            return None
        nc, idx = len(n), np.flatnonzero(n > 0)
        try:
            blocks = [dict(self.package._phase_derivatives(self.full, T, P, f.n * np.asarray(f.x, dtype=float), f.n * f.v),
                           V=f.n * f.v) for f in fases]
            A, B, (VT, VP, vV, dVL) = self._matrix(spec, T, P, blocks, idx)
            m = len(A) - 2
            absent = np.flatnonzero(n == 0) if m else []
            theta = {}
            for i in absent:
                vap, liq = blocks
                lnphi = [self.full.ln_phi_Z(T, P, np.asarray(f.x), P * f.v / (R * T))[i] for f in fases]
                ratio = fases[1].n / fases[0].n * math.exp(lnphi[0] - lnphi[1])
                theta[i] = ratio / (1.0 + ratio)
                hi = theta[i] * (liq["hbar"][i] - vap["hbar"][i])
                vi = theta[i] * (liq["vbar"][i] - vap["vbar"][i])
                B[:m, i] = -((1.0 - theta[i]) * vap["G"][idx, i] - theta[i] * liq["G"][idx, i])
                B[m, i] -= hi if spec == "PH" else hi - P * vi
                if spec == "UV":
                    B[m + 1, i] -= vi
            X = np.linalg.solve(A, B)
        except (cubic_eos.CubicOutOfScope, np.linalg.LinAlgError, FloatingPointError, ZeroDivisionError):
            return None
        if not np.all(np.isfinite(X)):
            return None
        J = np.zeros((2 + len(fases), nc + 2))
        J[0] = X[m]
        dn = np.hstack([np.eye(nc), np.zeros((nc, 2))])
        if spec == "UV":
            J[1] = X[m + 1]
        else:
            J[1] = VT * X[m] + VP * X[m + 1] + vV @ dn + (dVL @ X[:m] if m else 0.0)
            for i, share in theta.items():
                J[1, i] += share * (blocks[1]["vbar"][i] - blocks[0]["vbar"][i])
        if m:
            J[3] = X[:m].sum(axis=0)
            for i, share in theta.items():
                J[3, i] += share
            J[2] = dn.sum(axis=0) - J[3]
        else:
            J[2] = dn.sum(axis=0)
        ids = [f.id for f in fases]
        return J, ids

    # --- closure --------------------------------------------------------------------------------------------
    def _evaluate(self, eos, T, P, kind, n):
        """Values and derivatives of one phase over the active species; kind None is the least-G root."""
        N = float(n.sum())
        x = n / N
        ph = eos.phase(T, P, x, root={"vapor": "vapor", "liquido": "liquid", None: "stable"}[kind])
        V = ph["Z"] * N * R * T / P
        d = self.package._phase_derivatives(eos, T, P, n, V)
        hr, _, _ = eos.residual_TP(T, P, x, ph["Z"])
        d.update(V=V, H=N * (hr + float(np.dot(x, [e.h_ig(T) for e in eos.esp]))), lnf=np.log(x) + ph["lnphi"], Z=ph["Z"])
        return d

    def _newton(self, eos, spec, a, b, n, T, P, nL):
        """Newton on the equations of the module docstring from (T, P, n^L), n^L None for one phase. Returns
        ("ok", T, P, n^L), ("drop", T, P, None) when the amount of a phase vanishes, or None. The iterate may leave the temperature window by a
        margin so that a state outside it is recognized as such."""
        E, mech = (a, b) if spec == "UV" else (b, a)
        nc, N = len(n), float(n.sum())
        idx = np.arange(nc)
        m = nc if nL is not None else 0
        T_lo, T_hi = 0.7 * self.T_rango[0], 1.3 * self.T_rango[1]
        if spec == "PH":
            P = mech
        for _ in range(MAX_NEWTON):
            parts = [(None, n)] if not m else [("vapor", n - nL), ("liquido", nL)]
            blocks = [self._evaluate(eos, T, P, k, v) for k, v in parts]
            A, _, _ = self._matrix(spec, T, P, blocks, idx)
            H, V = sum(p["H"] for p in blocks), sum(p["V"] for p in blocks)
            r = np.zeros(m + 2)
            if m:
                r[:m] = -(blocks[0]["lnf"] - blocks[1]["lnf"])
            r[m] = E - (H if spec == "PH" else H - P * V)
            r[m + 1] = (mech - P) if spec == "PH" else (mech - V)
            # P enters as ln P, and each energy and volume row is scaled, so that the system is dimensionless
            A[:, m + 1] *= P
            row = np.concatenate([np.ones(m), [R * T * N], [P if spec == "PH" else mech]])
            du = np.linalg.solve(A / row[:, None], r / row)
            if not np.all(np.isfinite(du)):
                return None
            step = min(1.0, 0.15 * T / max(abs(du[m]), 1e-300), 1.0 / max(abs(du[m + 1]), 1e-300))
            moved = 0.0
            if m:
                before = nL
                grow, shrink = du[:m] > 0, du[:m] < 0
                room = min(np.min((n - nL)[grow] / du[:m][grow], initial=math.inf),
                           np.min(-nL[shrink] / du[:m][shrink], initial=math.inf))
                if 0.9 * room < step:
                    step = 0.9 * room
                nL = nL + step * du[:m]
                # composition of each phase and phase fraction: a trace phase is resolved as well as a large one
                moved = max(abs(float(nL.sum() - before.sum())) / N, *(float(np.max(np.abs(v / v.sum() - w / w.sum())))
                                                                      for v, w in ((nL, before), (n - nL, n - before))))
                beta = float(nL.sum()) / N
                if not ABSENT < beta < 1 - ABSENT:
                    return "drop", T, P, None
            T, P = T + step * du[m], P * math.exp(step * du[m + 1])
            if not T_lo < T < T_hi or not 1e-3 * P_BOUNDS[0] < P < 1e2 * P_BOUNDS[1]:
                return None
            if step == 1.0 and max(abs(du[m]) / T, abs(du[m + 1]), moved) < STEP_TOL:
                return "ok", T, P, nL
        return None

    def _certified_split(self, eos, spec, T, P, n, nL, idx):
        """Certified EstadoMezcla of the converged split, None when it is not certified; raises for a certified
        liquid-liquid split, which the package does not publish."""
        nV = n - nL
        y, x = nV / nV.sum(), nL / nL.sum()
        phases = [eos.phase(T, P, y, root="vapor"), eos.phase(T, P, x, root="liquid")]
        v = [p["Z"] * R * T / P for p in phases]
        if np.max(np.abs(x - y)) < SAME_PHASE and abs(v[0] / v[1] - 1.0) < SAME_PHASE or not v[0] > v[1]:
            return None
        if any(abs(eos.phase(T, P, w)["Z"] / p["Z"] - 1.0) > STABLE_ROOT for w, p in zip((y, x), phases)):
            return None
        full = np.zeros((2, len(self.cas)))
        full[0, idx], full[1, idx] = y, x
        amounts = np.zeros(len(self.cas))
        amounts[idx] = n
        draft = SimpleNamespace(T=T, P=P, n=amounts, especies=self.cas, especificacion=spec, fases=[
            SimpleNamespace(tipo="vapor", n=float(nV.sum()), x=full[0]),
            SimpleNamespace(tipo="liquido", n=float(nL.sum()), x=full[1])])
        try:
            e = self.package.certify_state(draft)
        except mz.FueraDeAlcance as error:
            if error.motivo == "fuera_de_dominio":
                raise
            return None
        pip = [cubic_flash._pip(eos, T, P, w, p["Z"]) for w, p in zip((y, x), phases)]
        kappa = [vk / float(np.dot(w, eos.b)) for vk, w in zip(v, (y, x))]
        if pip[0] > 1 and pip[1] > 1 and kappa[0] <= cubic_flash._kappa_ll():
            raise mz.FueraDeAlcance(
                "no_soportado", f"The equilibrium state at T = {T:.6g} K, P = {P:.6g} Pa is a liquid-liquid split (both "
                f"phases liquid-like, reduced volumes v/b = {kappa[0]:.4g} and {kappa[1]:.4g}): {self.paquete.id} "
                "publishes one vapour and one liquid.", cause="liquid_liquid_split", T=T, P=P, PIP=pip, kappa=kappa,
                compositions=[y.tolist(), x.tolist()])
        return e

    def _solve(self, eos, spec, a, b, n, idx, T, P, nL):
        """Newton, certification and phase-set changes from one start. None without a certified state."""
        traces = iter((1.0, 1e-6, 1e-9))
        for _ in range(8):
            try:
                out = self._newton(eos, spec, a, b, n, T, P, nL)
            except (cubic_eos.CubicOutOfScope, np.linalg.LinAlgError, FloatingPointError, ZeroDivisionError, ValueError,
                    OverflowError):
                return None
            if out is None:
                return None
            if out[0] == "drop":
                T, P, nL = out[1], out[2], None
                continue
            _, T, P, nL = out
            try:
                if nL is not None:
                    return self._certified_split(eos, spec, T, P, n, nL, idx)
                st = cubic_flash.flash_TP(eos, T, P, n)
            except (cubic_eos.CubicOutOfScope, *_NUMERICAL_ERRORS):
                return None
            if len(st["phases"]) == 1:
                self.package._dominio(T, P)      # the stable state is unique: outside the window it is a rejection
                full = np.zeros(len(self.cas))
                full[idx] = n
                e = self.package._build(spec, T, P, full, idx, st)
                if len(idx) == 1:
                    e.estabilidad["tm_nueva"] = self.package._pure_margin(eos, T, P, st)
                e.trials = st["trials"]          # the flash's own tangent-plane minima, read again by `trials`
                return e
            # Restart from the split of the one-phase root. Next to a phase boundary the new phase is a trace, which
            # a larger start overshoots: a further restart begins with a trace of the lesser phase, of the same
            # composition. The equal-fugacity rows do not depend on that amount, so Newton reaches the true one.
            vapour, liquid = (p["n"] * p["x"] for p in st["phases"])
            trace = next(traces, None)
            if trace is None:
                return None
            lesser = min(vapour.sum(), liquid.sum())
            share = min(1.0, trace * float(n.sum()) / lesser)
            nL = share * liquid if liquid.sum() < vapour.sum() else n - share * vapour
            nL = np.clip(nL, 1e-14 * n, (1 - 1e-14) * n)
        return None

    def _estimate(self, eos, spec, a, b, n):
        """Unseeded start (T, P, n^L or None) from Wilson K values; an estimate only."""
        E, mech = (a, b) if spec == "UV" else (b, a)
        N = float(n.sum())
        z = n / N
        vL = float(np.dot(z, eos.b)) * 1.3

        def split(T, P):
            K = np.exp(np.clip(cubic_flash.wilson_lnK(eos, T, P), -200, 200))
            if np.dot(z, K) <= 1:
                return 0.0, z, z
            if np.dot(z, 1 / K) <= 1:
                return 1.0, z, z
            beta = min(max(cubic_flash.rachford_rice(z, K), 1e-9), 1 - 1e-9)
            x = z / (1 + beta * (K - 1))
            return beta, K * x / np.sum(K * x), x / x.sum()

        def pressure(T):
            if spec == "PH":
                return mech
            g = lambda lp: math.log(N * ((lambda s: s[0] * R * T / math.exp(lp) + (1 - s[0]) * vL)(split(T, math.exp(lp)))) / mech)
            lo, hi = math.log(P_BOUNDS[0]), math.log(P_BOUNDS[1])
            if g(lo) <= 0:
                return P_BOUNDS[0]
            return P_BOUNDS[1] if g(hi) >= 0 else math.exp(brentq(g, lo, hi, xtol=1e-6))

        def energy(T):
            P = pressure(T)
            beta, y, x = split(T, P)
            total = 0.0
            for share, w, kind in ((beta, y, "vapor"), (1 - beta, x, "liquid")):
                if share > 0:
                    Z = eos.phase(T, P, w, root=kind)["Z"]
                    hr, _, _ = eos.residual_TP(T, P, w, Z)
                    h = hr + float(np.dot(w, [s.h_ig(T) for s in eos.esp]))
                    total += share * N * (h - (Z * R * T if spec == "UV" else 0.0))
            return total - E
        grid = np.linspace(self.T_rango[0], self.T_rango[1], 25)
        previous = None
        for T in grid:
            try:
                value = energy(float(T))
            except cubic_eos.CubicOutOfScope:
                continue
            if previous is not None and previous[1] <= 0 <= value:
                T = brentq(energy, previous[0], float(T), xtol=1e-3)
                break
            if previous is None and value > 0:           # below the window: start at its edge, Newton locates it
                break
            previous = (float(T), value)
        else:
            if previous is None:
                return None
            T = previous[0]                              # above the window
        P = pressure(T)
        beta, _, x = split(T, P)
        return float(T), P, (np.clip((1 - beta) * N * x, 1e-9 * n, (1 - 1e-9) * n) if 0 < beta < 1 else None)

    def _isochore(self, eos, U, V, n):
        """Start (T, P, None) of a UV closure from one homogeneous phase filling V: T is the root of
        U(T, V, n) = sum n_i u_i^ig - R T^2 F_T, which increases with T at fixed V, and P follows explicitly. None
        when that phase has no admissible pressure (it is then mechanically unstable and the volume holds a split)."""
        if V <= float(np.dot(n, eos.b)):
            return None

        def residual(T):
            _, _, FT = eos.gradient(T, V, n)
            return float(np.dot(n, [e.h_ig(T) - R * T for e in eos.esp]) - R * T * T * FT) - U
        lo, hi = 0.7 * self.T_rango[0], 1.3 * self.T_rango[1]
        if residual(lo) > 0 or residual(hi) < 0:
            return None
        T = brentq(residual, lo, hi, xtol=1e-9)
        P = float(eos.pressure(T, V, n))
        return (T, P, None) if P > P_BOUNDS[0] else None

    # --- pure plateau ---------------------------------------------------------------------------------------
    def _plateau(self, eos, spec, a, b, n):
        """Flash record of the pure species of `eos` on its saturation plateau at (P, H) or (U, V), or None outside the
        plateau. A two-phase state beyond the ends of the resolved plateau returns which one: "below" or "critical"."""
        lo, hi = self._plateau_window(eos)
        if spec == "PH":
            try:
                pressure = lambda T: math.log(self._saturation(eos, T)["P"] / a)
                if not lo < hi or pressure(lo) > 0:
                    return None
                if pressure(hi) < 0:
                    return "critical" if a < float(eos.Pc[0]) else None
                T = brentq(pressure, lo, hi, xtol=1e-12, rtol=1e-14)
                (vapour, liquid) = self._saturated(eos, T, 1.0, 1.0)["phases"]
            except cubic_eos.CubicOutOfScope:
                return None
            q = (b / n - liquid["h"]) / (vapour["h"] - liquid["h"])
            st = self._saturated(eos, T, liquid["v"] + q * (vapour["v"] - liquid["v"]), n)
            st["P"] = a
            return st if 1e-12 < q < 1 - 1e-12 else None
        u, v = a / n, b / n

        def excess(T):
            st = self._saturated(eos, T, v, 1.0)
            return st["q"] * st["phases"][0]["u"] + (1 - st["q"]) * st["phases"][1]["u"] - u
        try:
            if not lo < hi:
                return None
            for T, beyond, end in ((lo, excess(lo) > 0, "below"), (hi, excess(hi) < 0, "critical")):
                if beyond:
                    q = self._saturated(eos, T, v, 1.0)["q"]
                    if end == "below" and q >= 1:            # vapour thinner than the saturated one at the lower end
                        one = np.array([1.0])
                        homogeneous = float(eos.esp[0].h_ig(T) - R * T - R * T * T * eos.gradient(T, v, one)[2])
                        return end if homogeneous > u else None
                    return end if 0 < q < 1 else None
            st = self._saturated(eos, brentq(excess, lo, hi, xtol=1e-12, rtol=1e-14), v, n)
        except cubic_eos.CubicOutOfScope:
            return None
        return st if 1e-12 < st["q"] < 1 - 1e-12 else None

    def _plateau_window(self, eos):
        """Temperatures of the plateau: from the lower limits of the package in T and in pressure to PLATEAU_TR[1] Tc."""
        key = eos.cas
        if key not in self._windows:
            Tc = float(eos.Tc[0])
            lo, hi = max(self.T_rango[0], PLATEAU_TR[0] * Tc), min(self.T_rango[1], PLATEAU_TR[1] * Tc)
            pressure = lambda T: math.log(self._saturation(eos, T)["P"] / P_BOUNDS[0])
            if lo < hi and pressure(lo) < 0 < pressure(hi):
                lo = brentq(pressure, lo, hi, xtol=1e-10)
            self._windows[key] = (lo, hi)
        return self._windows[key]

    def _plateau_error(self, eos, spec, end):
        lo, hi = self._plateau_window(eos)
        if end == "below":
            return mz.FueraDeAlcance(
                "fuera_de_dominio", f"The {spec} state of pure {eos.cas[0]} lies below T = {lo:.6g} K, where its saturation pressure "
                f"reaches the lower end of the pressure window of {self.paquete.id} ({P_BOUNDS[0]:g} Pa) or T that of its "
                "temperature window.", cause="outside_package_window", T_limit=lo)
        return mz.FueraDeAlcance(
            "no_soportado", f"The {spec} state of pure {eos.cas[0]} lies between T = {hi:.6g} K ({PLATEAU_TR[1]:g} Tc) and its critical "
            f"temperature {float(eos.Tc[0]):.6g} K, where the saturation plateau is not resolved.",
            cause="near_critical_unresolved", T_limit=hi)

    @staticmethod
    def _saturation(eos, T):
        """`cubic_flash.pure_saturation`, continued where its last step stays above 1e-14 by rounding: at low reduced
        temperature ln phi carries that much noise. The residual of equal fugacities is certified with the state."""
        try:
            return cubic_flash.pure_saturation(eos, 0, T)
        except cubic_eos.CubicOutOfScope:
            one, P, last = np.array([1.0]), None, math.inf
            for dT in (1e-3, -1e-3, 3e-3, -3e-3, 1e-2, -1e-2):
                try:
                    P = cubic_flash.pure_saturation(eos, 0, T + dT)["P"]
                    break
                except cubic_eos.CubicOutOfScope:
                    continue
            if P is None:
                raise
            for _ in range(50):
                zs = eos.z_roots(T, P, one)
                if len(zs) < 2:
                    raise
                step = -float(eos.ln_phi_Z(T, P, one, zs[0])[0] - eos.ln_phi_Z(T, P, one, zs[-1])[0]) / (zs[0] - zs[-1])
                if abs(step) < 1e-11 and abs(step) >= last:
                    return {"P": P, "ZL": zs[0], "ZV": zs[-1]}
                P, last = P * math.exp(step), abs(step)
            raise

    def _saturated(self, eos, T, v, n):
        """The saturated phases of a pure species at T; q is the vapour fraction that gives the molar volume v."""
        sat, one = self._saturation(eos, T), np.array([1.0])
        P = sat["P"]
        liquid, vapour = (eos.molar_props(T, P, one, sat[k]) for k in ("ZL", "ZV"))
        gap = abs(float(eos.ln_phi_Z(T, P, one, sat["ZL"])[0] - eos.ln_phi_Z(T, P, one, sat["ZV"])[0]))
        q, x = (v - liquid["v"]) / (vapour["v"] - liquid["v"]), one
        return {"phases": [dict(kind="vapor", n=n * q, x=x, **vapour), dict(kind="liquido", n=n * (1 - q), x=x, **liquid)],
                "tm_min": None, "mu_residual": gap, "trials": [], "T": T, "P": P, "q": q}

    def _pure_state(self, spec, st, n, idx):
        if st is None:
            return None
        self.package._dominio(st["T"], st["P"])
        return self.package._build(spec, st["T"], st["P"], n, idx, st)

    def _nearly_pure(self, eos, spec, a, b, z, idx):
        """Start (T, P, n^L) of a nearly pure mixture: the plateau of its main species, with the traces distributed by
        their K values there."""
        main = int(np.argmax(z))
        st = self._plateau(self.package._eos((idx[main],)), spec, a, b, float(z.sum()))
        if not isinstance(st, dict):
            return None
        T, P, x = st["T"], st["P"], z / z.sum()
        q = st["phases"][0]["n"] / z.sum()
        K = np.exp(eos.phase(T, P, x, root="liquid")["lnphi"] - eos.phase(T, P, x, root="vapor")["lnphi"])
        return T, P, z * (1 - q) / (1 - q + q * K)

    # --- state at a temperature -----------------------------------------------------------------------------
    def at_temperature(self, spec, T, mech, n):
        """Certified state of the amounts n at T and P (spec PH) or at T and V (spec UV)."""
        if spec == "PH":
            return self.package.estado("TP", T, mech, n)
        if not mech > 0:
            raise mz.FueraDeAlcance("no_soportado", "The volume of a UV closure must be positive.", cause="invalid_volume")
        self.package._dominio(T, P_BOUNDS[0])
        idx = self.package._active(n)
        eos, z = self.package._eos(idx), n[idx]
        try:
            self.package._check_T(eos, T)
            if len(idx) == 1 and PLATEAU_TR[0] <= T / float(eos.Tc[0]) <= PLATEAU_TR[1]:
                st = self._saturated(eos, T, mech / float(z[0]), float(z[0]))
                if 0 < st["q"] < 1:
                    return self._pure_state("TV", st, n, idx)
            if len(idx) > 1 and 1.0 - z.max() / z.sum() < NEARLY_PURE:
                e = self._nearly_pure_at(T, mech, n, idx)
                if e is not None:
                    return e
            P = self._isotherm(eos, T, mech, z)
        except cubic_eos.CubicOutOfScope as error:
            raise _located(error) from error
        e = self.package.estado("TP", T, P, n)
        try:
            self.package._check_specification("TV", T, mech, e)
        except mz.FueraDeAlcance:
            if len(idx) == 1 and PLATEAU_TR[1] < T / float(eos.Tc[0]) < 1:
                raise self._plateau_error(eos, "TV", "critical") from None
            raise
        return e

    def _nearly_pure_at(self, T, V, n, idx):
        """State of a nearly pure mixture at T and V inside the plateau of its main species, or None. The pressure range
        of its two phases is too narrow for a search in P: the UV closure is solved for the energy that gives T, by
        Newton with the analytic dT/dU, from the energy of the pure plateau."""
        z = n[idx]
        pure = self.package._eos((idx[int(np.argmax(z))],))
        if not PLATEAU_TR[0] <= T / float(pure.Tc[0]) <= PLATEAU_TR[1]:
            return None
        st = self._saturated(pure, T, V / float(z.sum()), float(z.sum()))
        if not 0 < st["q"] < 1:
            return None
        U, e = sum(p["n"] * p["u"] for p in st["phases"]), None
        for _ in range(10):
            try:
                e = self.close("UV", U, V, n, seed=e)
            except mz.FueraDeAlcance:
                return None
            if abs(e.T - T) < 1e-9:
                return e
            linear = self.sensitivities("UV", e)
            if linear is None or not linear[0][0, len(n)] > 0:
                return None
            U += (T - e.T) / linear[0][0, len(n)]
        return None

    def _isotherm(self, eos, T, V, z):
        """Pressure at which the certified state at T fills V. V decreases with P. Next to pressures without a
        publishable state (a second liquid) the evaluable side is followed up to its edge."""
        known = {}

        def excess(x):
            if x not in known:
                st, cause = cubic_flash._probe(lambda: cubic_flash.flash_TP(eos, T, math.exp(x), z))
                known[x] = (None if st is None else math.log(sum(p["n"] * p["v"] for p in st["phases"]) / V), cause)
            return known[x][0]
        root = lambda lo, hi: math.exp(brentq(excess, lo, hi, xtol=1e-14, rtol=1e-14))
        covolume = float(np.dot(z, eos.b))
        if V <= covolume:
            raise cubic_eos.CubicOutOfScope(f"The volume {V:.6g} m3 is not above the co-volume {covolume:.6g} m3 of the contents.",
                                            cause="outside_bracket", T=T, V=V)
        grid = np.linspace(math.log(P_BOUNDS[0]), math.log(P_BOUNDS[1]), 25)
        values = [excess(float(x)) for x in grid]
        above = [i for i, g in enumerate(values) if g is not None and g > 0]
        below = [i for i, g in enumerate(values) if g is not None and g <= 0]
        if above and below and below[0] == above[-1] + 1:
            return root(grid[above[-1]], grid[below[0]])
        # The root lies after the last larger volume and before the first smaller one: only what borders that interval
        # is a cause.
        causes = [known[float(x)][1] for x in grid] if not above and not below else []
        for ends, step in ((above[-1:], 1), (below[:1], -1)):
            for i in ends:
                if not 0 <= i + step < len(grid) or values[i + step] is not None:
                    continue
                good, bad, sign = float(grid[i]), float(grid[i + step]), values[i] > 0
                for _ in range(40):
                    middle = 0.5 * (good + bad)
                    g = excess(middle)
                    if g is None:
                        bad = middle
                    elif (g > 0) != sign:
                        return root(min(good, middle), max(good, middle))
                    else:
                        good = middle
                causes.append(known[bad][1])
        cause = causes[0] if causes else "outside_bracket"
        raise cubic_eos.CubicOutOfScope(f"No pressure in [{P_BOUNDS[0]:g}, {P_BOUNDS[1]:g}] Pa gives a publishable state "
                                        f"of volume {V:.6g} m3 at T = {T:.6g} K.", cause=cause, T=T, V=V)

    def _reachable_enthalpy(self, P, H, n, idx):
        """Reject at once an enthalpy far below every state of the window, which the bracketed flash needs half a minute to
        reject. H increases with T at fixed P and n, and at the lower end of the window it is the sum of the pure species
        on their densest root plus mixing and solution enthalpies. These are of the order of RT per mole (a dissolved gas: its
        condensation enthalpy), so FAR_BELOW RT per mole of allowance keeps every reachable state."""
        T, one = self.T_rango[0], np.array([1.0])
        try:
            floor = 0.0
            for i, amount in zip(idx, n):
                eos = self.package._eos((i,))
                floor += amount * eos.molar_props(T, P, one, eos.z_roots(T, P, one)[0])["h"]
        except cubic_eos.CubicOutOfScope:
            return
        floor -= FAR_BELOW * R * T * float(n.sum())
        if H < floor:
            raise mz.FueraDeAlcance("fuera_de_dominio", f"H = {H:.6g} J at P = {P:.6g} Pa lies below every state of {self.paquete.id} in its "
                                    f"temperature window, which starts at {T:.6g} K (all reachable states have H > {floor:.6g} J).",
                                    cause="outside_package_window", T_limit=T)

    def close(self, spec, a, b, n, seed=None):
        """Certified UV (a, b = U, V) or PH (a, b = P, H) state of the amounts n (package energy reference)."""
        idx = self.package._active(n)
        eos, z = self.package._eos(idx), n[idx]
        if spec == "PH":
            self.package._dominio(self.T_rango[0], a)
            self._reachable_enthalpy(a, b, z, idx)
        elif not b > 0:
            raise mz.FueraDeAlcance("no_soportado", "The volume of a UV closure must be positive.", cause="invalid_volume")
        if len(idx) == 1:
            plateau = self._plateau(eos, spec, a, b, float(z[0]))
            if plateau == "below":
                raise self._plateau_error(eos, spec, plateau)
            e = self._pure_state(spec, plateau, n, idx) if isinstance(plateau, dict) else None
            if e is not None and self._meets(spec, a, b, e):
                return e
        starts = []
        if seed is not None:
            liquid = [f for f in seed.fases if f.tipo != "vapor"]
            nL = None
            if len(seed.fases) == 2 and len(liquid) == 1:
                was, held = np.asarray(seed.n, dtype=float)[idx], liquid[0].n * np.asarray(liquid[0].x)[idx]
                share = np.where(was > 0, held / np.where(was > 0, was, 1.0), liquid[0].n / float(np.sum(seed.n)))
                nL = np.clip(share, 1e-12, 1 - 1e-12) * z
            starts.append(lambda: (seed.T, seed.P, nL))
        if len(idx) > 1 and 1.0 - z.max() / z.sum() < NEARLY_PURE:
            starts.append(lambda: self._nearly_pure(eos, spec, a, b, z, idx))
        starts.append(lambda: self._estimate(eos, spec, a, b, z))
        if spec == "UV":
            starts.append(lambda: self._isochore(eos, a, b, z))
        for start in starts:
            try:
                guess = start()
            except (cubic_eos.CubicOutOfScope, ValueError, OverflowError, *_NUMERICAL_ERRORS):
                guess = None
            e = self._solve(eos, spec, a, b, z, idx, *guess) if guess is not None else None
            if e is not None and self._meets(spec, a, b, e):
                return e
        if len(idx) == 1 and plateau == "critical":
            homogeneous = self._isochore(eos, a, b, z) if spec == "UV" else None
            if homogeneous is None or homogeneous[0] < float(eos.Tc[0]):
                raise self._plateau_error(eos, spec, plateau)
        try:
            return self.package.estado(spec, a, b, n, semilla=seed)
        except _NUMERICAL_ERRORS as error:
            raise mz.FueraDeAlcance("no_convergente", f"The {spec} closure did not converge: the bracketed flash of "
                                    f"{self.paquete.id} failed numerically ({error}).", cause="not_converged") from error

    def _meets(self, spec, a, b, e):
        try:
            self.package._check_specification(spec, a, b, e)
        except mz.FueraDeAlcance:
            return False
        return True

    # --- candidate phases -----------------------------------------------------------------------------------
    def trials(self, state):
        """Tangent-plane minima of the state distinct from its present phases, as (kind, x over all species, tm).
        A one-phase pure state has the other volume root as its only trial, tm being the difference of g/RT. With both
        candidates present there is no absent candidate, and its certificate has already excluded a third phase."""
        n = np.asarray(state.n, dtype=float)
        idx = self.package._active(n)
        eos, T, P = self.package._eos(idx), float(state.T), float(state.P)
        present = [(f.tipo, np.asarray(f.x, dtype=float)[idx]) for f in state.fases]
        out = []
        if len(present) > 1:
            return out
        try:
            if len(idx) == 1:
                one = np.array([1.0])
                zs = eos.z_roots(T, P, one)
                if len(present) == 1 and len(zs) > 1:
                    g = [float(eos.ln_phi_Z(T, P, one, Z)[0]) for Z in (zs[0], zs[-1])]
                    own = present[0][0] == "vapor"
                    out.append(("liquido" if own else "vapor", one, abs(g[1] - g[0])))
            else:
                found = getattr(state, "trials", None)
                if found is None:
                    found, _ = cubic_flash.stability(eos, T, P, present[0][1])
                for w, tm in found:
                    if all(np.max(np.abs(w - x)) > cubic_flash.TOL_SAME for _, x in present):
                        out.append((cubic_flash._label_single(eos, T, P, w, eos.phase(T, P, w)["Z"]), w, float(tm)))
        except cubic_eos.CubicOutOfScope as e:
            raise _located(e) from e
        rows = []
        for kind, w, tm in sorted(out, key=lambda t: t[2]):
            x = np.zeros(len(n))
            x[idx] = w
            rows.append((kind, x, tm))
        return rows


class EOSPhase(ce.PackagePhase):
    """One declared phase of a cubic EOS package for `core.reactions.chemical_equilibrium`:

        mu_i(T, P, n) = g_i^ig(T, P0) + RT ln(f_i / P0) + Hf_i - T S0_i

    (Hf_i, S0_i) is the constant formation shift of `PackagePhase`, the one that `derived_bridge` adds to the enthalpies
    of the same package and anchor, so h_i = mu_i - T dmu_i/dT is the partial molar enthalpy of the energy balance and
    d ln K/dT = Delta_r H / RT^2 holds with one reference. The standard state is the pure ideal gas at T and P0 for the
    liquid as well as for the vapour (a_i = f_i / P0), because a supercritical species has no pure liquid."""

    STANDARD_STATE = "ideal_gas_P0"

    def __init__(self, system, kind, source=None, anchor="gas"):
        super().__init__(system, kind, source=source, anchor=anchor)
        self.provenance.update(potentials=f"core.termodinamica.eos_closure.EOSSystem('{system.paquete.id}').mu('{kind}')",
                               standard_state="pure ideal gas at T and P0")

    def mu(self, T, P, n):
        self.sistema.dominio(T, P)
        return self.sistema.mu(self.tipo, T, P, n) + self.Hf - T * self.S0

    def mu_standard(self, T, P):
        return self.sistema.g_ideal(T) + self.Hf - T * self.S0

    def stability(self, T, P, n):
        """Tangent-plane test of the declared root, the other root of the same composition included."""
        tm, label = self.sistema.single_phase_stability(self.tipo, T, P, np.asarray(n, dtype=float))
        return {"stable": bool(tm >= -mz.TOL_TM), "vapour_assessed": True, "min_tm": tm if math.isfinite(tm) else None,
                "trial_phase": label, "trial_composition": None}
