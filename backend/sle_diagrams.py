"""
Binary solid-liquid equilibrium diagrams (own protocol, revision 1; F8, 27 December 2026).

One operation, `binary_liquidus`: both liquidus branches of a binary liquid with two pure crystalline solids, from
each pure melting point to the simple eutectic, at a given pressure. The service adds no physics. It validates the
request (every known rejection of a parsed JSON body is a structured response with a path), builds the SAME system the core
builds (`core/termodinamica/solid_liquid.SolidLiquidSystem`) and evaluates the temperatures of
`SolidLiquidSystem.liquidus_curve` one by one, so that one point outside the scope is a located rejection of that
point instead of the loss of the whole curve. Where every point certifies, the publication equals `liquidus_curve`.

Honesty rules:
  - a published point passes `SolidLiquidSystem.certify` (saturation of its solid, no other solid supersaturated,
    stable liquid); a point where the other solid's record does not apply is rejected, because the absence of that
    solid cannot be checked there;
  - without a certified eutectic the branches run to the lower end of each record and the points beyond the crossing
    are rejected as metastable, never joined or completed;
  - two neighbouring certified points are joined unless the liquidus jumps between them across a liquid-liquid gap (at
    the uncomputed monotectic), which is published as a `break`. A gap that lies wholly below the liquidus is not a
    jump: the interval is bisected in T until the two cases separate; undecided continuity is also a `break`;
  - a phase-region label is published only at a state whose phases were verified; otherwise its omission is reported;
  - melting data are published with their sources; a species without a solid record is rejected, never estimated.

Every temperature is published in K (`T`) and in the requested display unit (`TDisplay`), both from the shared units
service, so the view converts nothing. Contract: frontend/app/motor/sleDiagrams.ts; description:
docs/contracts/thermodynamic-layer.md (section "Solid-liquid diagrams").
"""

import hashlib
import json
import math
import re
import time

import numpy as np

from backend import motor_termodinamica as mt
from core import mezclas as mz, unidades as un, unifac
from core.termodinamica import solid_data, solid_liquid as sl

REVISION = 1
OPERATION = "binary_liquidus"
MODELS = {"ideal-solution": "Ideal solution (activity coefficients equal to 1)",
          "unifac-original": "UNIFAC (original, DDBST public parameters)",
          "unifac-dortmund": "UNIFAC (Dortmund, DDBST public parameters)"}
MODEL_VERSION = "1"
T_UNITS = ("K", "degC", "degF")
P_UNITS = ("Pa", "kPa", "MPa", "bar", "atm")
MIN_POINTS, MAX_POINTS = 2, 60          # per branch
BUDGET_SECONDS = 60.0                   # cooperative: checked before every point and region, not inside one
CROSSING_SAMPLES = 41                   # liquids tested between two saturated liquids
CROSSING_DT = 1e-6                      # K: width at which a jump of the liquidus is accepted as located
CAS = re.compile(r"[0-9]{2,7}-[0-9]{2}-[0-9]")     # ASCII digits only, whole string (used with fullmatch)
FIELDS = ("revision", "requestId", "operation", "liquidModel", "components", "condition", "temperatureUnit", "points")
STATUS_ORDER = ("invalid", "unsupported", "incomplete")


class _Budget(Exception):
    pass


def capabilities():
    return {"revision": REVISION, "operations": [{"id": OPERATION, "minPoints": MIN_POINTS, "maxPoints": MAX_POINTS}],
            "liquidModels": [{"id": k, "version": MODEL_VERSION, "label": v} for k, v in MODELS.items()],
            "solids": [{"cas": s.cas, "name": s.name, "polymorph": s.polymorph} for s in solid_data.REGISTRY.values()],
            "temperatureUnits": list(T_UNITS), "pressureUnits": list(P_UNITS), "budgetSeconds": BUDGET_SECONDS,
            "unsupported": [
                {"element": "solid solutions, compounds and hydrates", "reason": "each solid is one pure species"},
                {"element": "solid-liquid-liquid (monotectic) line", "reason": "located and rejected, not computed"},
                {"element": "melting data supplied by the request", "reason": "only registered, cited records are used"}]}


class _Reader:
    def __init__(self):
        self.diagnostics = []

    def add(self, status, code, path, message, ids=()):
        self.diagnostics.append({"code": code, "status": status, "path": path, "message": message,
                                 "componentIds": list(ids)})

    def invalid(self, path, message, ids=()):
        self.add("invalid", "SLE_DIAG_INVALID_DATA", path, message, ids)

    def fields(self, value, expected, path):
        """Exact fields of a nested object; False when it is not usable."""
        if not isinstance(value, dict) or set(value) != set(expected):
            self.invalid(path, f"Expected exactly {{{', '.join(expected)}}}.")
            return False
        return True


def _encodable(s):
    """False for a string with a lone surrogate, which no UTF-8 response can carry."""
    try:
        s.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _integer(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _read_components(rd, comps):
    ids, cas = [], []
    if not isinstance(comps, list):
        rd.invalid("components", "Expected a list.")
        return ids, cas
    for k, c in enumerate(comps):
        path = f"components.{k}"
        if not rd.fields(c, ("id", "identidadQuimica"), path) \
                or not rd.fields(c["identidadQuimica"], ("cas",), path + ".identidadQuimica"):
            continue
        cid, ca = c["id"], c["identidadQuimica"]["cas"]
        if not _integer(cid) or cid < 1:
            rd.invalid(path + ".id", "A positive integer ID is required.")
        elif not isinstance(ca, str) or not CAS.fullmatch(ca) or not mt._cas_valido(ca):
            rd.invalid(path + ".identidadQuimica.cas",
                       "Chemical identity without a valid CAS: a name does not identify a model.", [cid])
        else:
            ids.append(cid)
            cas.append(ca)
    if len(set(ids)) != len(ids) or len(set(cas)) != len(cas):
        rd.invalid("components", "Repeated component IDs or substances.")
    if len(comps) != 2:
        rd.add("unsupported", "SLE_DIAG_COMPONENTS", "components", "A binary solid-liquid diagram needs exactly 2 "
               f"components; {len(comps)} were declared. No component is removed.")
    return ids, cas


def _read_pressure(rd, cond):
    if not rd.fields(cond, ("P",), "condition") or not rd.fields(cond["P"], ("valor", "unidad"), "condition.P"):
        return None
    v, unit = cond["P"]["valor"], cond["P"]["unidad"]
    if v is None:
        rd.add("incomplete", "SLE_DIAG_INVALID_DATA", "condition.P.valor", "Unspecified value (null is not zero).")
        return None
    if unit not in P_UNITS:
        rd.add("invalid", "SLE_DIAG_UNIT", "condition.P.unidad",
               f"Unit {unit!r} is not an accepted pressure unit; use {', '.join(P_UNITS)}.")
        return None
    try:
        P = float(un.a_SI(float(v), unit)) if un.servicio.finito(v) else math.nan
    except OverflowError:
        P = math.nan
    if not (math.isfinite(P) and P > 0.0):
        rd.invalid("condition.P.valor", "A finite positive absolute pressure is required.")
        return None
    return P


def _read(body, rd):
    if not isinstance(body, dict):
        rd.invalid("", "The body must be an object.")
        return "", None
    rid = body.get("requestId")
    rid = rid if isinstance(rid, str) and _encodable(rid) else ""
    for k in body:
        if k not in FIELDS:
            shown = k.encode("utf-8", "backslashreplace").decode("utf-8")
            rd.invalid(shown, f"Field not accepted: {shown}.")
    for k in FIELDS:
        if k not in body:
            rd.add("incomplete", "SLE_DIAG_INVALID_DATA", k, f"Missing {k}.")
    q = {"model": None, "ids": [], "cas": [], "P": None, "unit": None, "points": None}
    if "revision" in body and not (_integer(body["revision"]) and body["revision"] == REVISION):
        rd.add("invalid", "SLE_DIAG_REVISION", "revision", f"Revision {body['revision']!r} is not accepted; this is {REVISION}.")
    if "requestId" in body and not rid:
        rd.invalid("requestId", "A non-empty request identifier of valid Unicode text is required.")
    if "operation" in body and body["operation"] != OPERATION:
        rd.invalid("operation", f"The only operation is {OPERATION}.")
    if "liquidModel" in body and rd.fields(body["liquidModel"], ("id", "version"), "liquidModel"):
        m = body["liquidModel"]
        if not isinstance(m["id"], str) or m["id"] not in MODELS or m["version"] != MODEL_VERSION:
            rd.add("unsupported", "SLE_DIAG_MODEL", "liquidModel", f"Liquid model {m['id']!r} version {m['version']!r} is not "
                   f"available ({', '.join(MODELS)}, version {MODEL_VERSION}); it is not replaced by another.")
        else:
            q["model"] = m["id"]
    if "components" in body:
        q["ids"], q["cas"] = _read_components(rd, body["components"])
    if "condition" in body:
        q["P"] = _read_pressure(rd, body["condition"])
    if "temperatureUnit" in body:
        if body["temperatureUnit"] not in T_UNITS:
            rd.add("invalid", "SLE_DIAG_UNIT", "temperatureUnit", f"Use one of {', '.join(T_UNITS)}.")
        else:
            q["unit"] = body["temperatureUnit"]
    if "points" in body:
        if not _integer(body["points"]) or not MIN_POINTS <= body["points"] <= MAX_POINTS:
            rd.invalid("points", f"An integer between {MIN_POINTS} and {MAX_POINTS} (points per liquidus branch).")
        else:
            q["points"] = body["points"]
    return rid, q


def build_system(model, cas):
    """The core system of one liquid model; the solid records are the core registry's."""
    if model == "ideal-solution":
        return sl.SolidLiquidSystem(cas, mz.LiquidoIdeal(len(cas)), source="ideal solution")
    return sl.SolidLiquidSystem.from_unifac(cas, model.removeprefix("unifac-"))


def _located(e):
    if isinstance(e, mz.FueraDeAlcance):
        return e.datos.get("cause") or "outside_scope", str(e.mensaje)[:400]
    return "not_converged", f"{type(e).__name__}: {e}"[:400]


NUMERICAL = (mz.FueraDeAlcance, ValueError, ArithmeticError, np.linalg.LinAlgError, RuntimeError)


class _Tracer:
    def __init__(self, sle, q, deadline):
        self.sle, self.q, self.P, self.deadline = sle, q, q["P"], deadline
        self.windows = [sle.window(i, self.P) for i in (0, 1)]

    def show(self, T):
        return float(T) if self.q["unit"] == "K" else float(un.desde_SI(float(T), self.q["unit"]))

    def temperature(self, T):
        return {"T": float(T), "TDisplay": self.show(T)}

    def check_time(self):
        if time.monotonic() > self.deadline:
            raise _Budget()

    def by_id(self, values):
        """Per component ID. null: a solid whose record does not apply at T, or whose species is absent (tm = +inf)."""
        return {str(i): (None if v is None or math.isinf(v) else float(v)) for i, v in zip(self.q["ids"], values)}

    def failure(self, c):
        """(cause, message) of a point the core certificate does not accept, or that it could not fully check."""
        declared, tm = set(c["solids"]), c["tm_solid"]
        for j in (0, 1):
            name, cas = self.sle.solids[j].name, self.sle.cas[j]
            if j in declared:
                continue
            if tm[cas] is not None and tm[cas] < -sl.TOL_TM:
                return "metastable_other_solid", (f"The liquid is supersaturated in {name} (tm = {tm[cas]:.3g}): {name} "
                                                  "crystallizes first, so this saturated liquid is metastable.")
            if tm[cas] is None and c["T"] < self.windows[j][0]:
                return "other_solid_not_checked", (f"The {name} record does not apply below {self.windows[j][0]:.6g} K, so "
                                                   f"the absence of solid {name} cannot be certified here.")
        if not c["liquid_stability"]["stable"]:
            return "liquid_liquid_instability", ("The saturated liquid is unstable against liquid-liquid splitting "
                                                 f"(tangent-plane distance {c['liquid_stability']['tpd_min']:.3g}).")
        if c["certificate"] != "cumple":
            return "not_certified", "The state failed its fresh equilibrium certificate."
        return None

    def publish(self, c):
        return {**self.temperature(c["T"]), "liquid": self.by_id(c["x"]),
                "latentHeat": {str(self.q["ids"][i]): float(c["latent_heat"][self.sle.cas[i]]) for i in c["solids"]},
                "certificate": {"status": "pass", "tmSolid": self.by_id([c["tm_solid"][k] for k in self.sle.cas]),
                                "tpdMin": float(c["liquid_stability"]["tpd_min"]),
                                "normalization": abs(float(np.sum(c["x"])) - 1.0),
                                "tolerance": sl.TOL_TM}}

    def eutectic(self):
        """(publication, T in K, rejection): exactly one of publication and rejection."""
        try:
            self.check_time()
            e = self.sle.eutectic(self.P)
            bad = self.failure(e)
        except _Budget:
            bad = ("budget_exhausted", "The time budget ended before the eutectic.")
        except NUMERICAL as err:
            bad = _located(err)
        if bad:
            return None, None, {"cause": bad[0], "message": bad[1]}
        return self.publish(e), e, None

    def saturated(self, i, T):
        """Certified liquid saturated with solid i at T, as in `liquidus_curve`: x_i = 1 at the melting point."""
        pure = T == self.windows[i][1] and T == self.sle.solids[i].melting_T(self.P)
        xi = 1.0 if pure else self.sle.solubility(i, T, self.P)
        c = self.sle.certify({"T": float(T), "P": self.P, "x": self.sle._x(i, xi), "solids": [i]})
        return c, self.failure(c)

    def branch(self, i, T_end):
        points, rejected = [], []
        for k, T in enumerate(np.linspace(self.windows[i][1], T_end, self.q["points"])):
            try:
                self.check_time()
                c, bad = self.saturated(i, T)
            except _Budget:
                bad = ("budget_exhausted", "The time budget ended before this point.")
            except NUMERICAL as err:
                bad = _located(err)
            if bad:
                rejected.append({"index": k, **self.temperature(T), "cause": bad[0], "message": bad[1]})
            else:
                points.append({"index": k, **self.publish(c)})
        breaks = []
        for a, b in zip(points, points[1:]):
            if b["index"] == a["index"] + 1:
                bad = self.crossing(i, a, b)
                if bad:
                    breaks.append({"after": a["index"], "cause": bad[0], "message": bad[1]})
        return {"componentId": self.q["ids"][i], "requested": self.q["points"], "points": points, "rejected": rejected,
                "breaks": breaks}

    def gap_between(self, i, T, xa, xb):
        """Whether ln a_i decreases with x_i somewhere between two liquids at T: a binary liquid-liquid gap always
        contains such a spinodal interval. A gap narrower than the sampling step is not seen."""
        if xa == xb:
            return False
        lna = [math.log(x) + self.sle.lngamma(T, self.sle._x(i, x))[i]
               for x in np.linspace(min(xa, xb), max(xa, xb), CROSSING_SAMPLES)]
        return bool(np.min(np.diff(lna)) < 0.0)

    def crossing(self, i, a, b):
        """(cause, message) when the liquidus is not known to be continuous between two neighbouring points; None when
        it is. An interval without a gap between its end compositions, at either end temperature, is continuous. A gap
        there does not prove a jump, because it may lie below the liquidus: the interval is bisected with saturated
        liquids. A continuous liquidus leaves only cleared intervals. A jump is proved by two distinct stable liquids
        saturated at one temperature (to the certificate's tolerance), or by a gap at both ends of an interval of
        CROSSING_DT. The search continues on both sides of a jump, so every jump of the interval is named."""
        jumps = []                              # (T, x_i above, x_i below)

        def verdict(cause=None, message=None):
            if not jumps:
                return cause and (cause, message[:400])
            where = "; ".join(f"at {T:.6g} K, from {xa:.4g} to {xb:.4g}" for T, xa, xb in sorted(jumps, reverse=True))
            return "liquid_liquid_gap", (
                f"The liquidus jumps across {'a liquid-liquid gap' if len(jumps) == 1 else f'{len(jumps)} liquid-liquid gaps'} "
                f"{where} mole fraction of {self.sle.solids[i].name} (solid-liquid-liquid equilibrium, not computed); the "
                f"points are not joined.{' The rest of the interval was not checked for further jumps.' if cause else ''}")
        key = str(self.q["ids"][i])
        pending = [(a["T"], a["liquid"][key], b["T"], b["liquid"][key])]
        try:
            while pending:
                Ta, xa, Tb, xb = pending.pop()
                self.check_time()
                at_ends = [self.gap_between(i, T, xa, xb) for T in (Ta, Tb)]
                if not any(at_ends):
                    continue
                if Ta - Tb <= CROSSING_DT:
                    if all(at_ends):
                        jumps.append((Tb, xa, xb))
                        continue
                    return verdict("continuity_not_verified", (
                        f"A liquid-liquid gap opens or closes at the liquidus near {Tb:.6g} K; its continuity between these "
                        "points could not be decided, so they are not joined."))
                Tm, xs = self.between(i, Ta, Tb)
                above, below = (xs[-1], xs[0]) if xa >= xb else (xs[0], xs[-1])
                if len(xs) > 1:
                    jumps.append((Tm, above, below))
                pending += [(Ta, xa, Tm, above), (Tm, below, Tb, xb)]
        except _Budget:
            return verdict("budget_exhausted", "The time budget ended before the liquidus between these points was checked.")
        except NUMERICAL as err:
            return verdict("continuity_not_verified", "The liquidus between these points could not be followed, so they are "
                           f"not joined. {_located(err)[1]}")
        return verdict()

    def between(self, i, Ta, Tb):
        """(T, stable liquids saturated with solid i, ascending) at a temperature inside (Tb, Ta). Where no stable root
        is resolved, another fraction of the interval is tried before giving up."""
        for f in (0.5, 0.4, 0.6):
            T = Ta + f * (Tb - Ta)
            xs = [float(r["x"]) for r in self.sle.solubility_roots(i, T, self.P) if r["stable"]]
            if xs:
                return T, xs
        raise mz.FueraDeAlcance("fuera_de_dominio", f"No stable saturated liquid was resolved near {T:.6g} K.",
                                T_fuera=True, cause="liquid_liquid_instability")

    def regions(self, e):
        """One verified state per phase region of the simple-eutectic diagram; `omitted` names those not verified."""
        ids = self.q["ids"]
        Te, xe = e["T"], e["x"]
        found, omitted = [], []

        def liquid():
            T = Te + 0.6 * (min(self.windows[0][1], self.windows[1][1]) - Te)
            c = self.sle.certify({"T": T, "P": self.P, "x": xe, "solids": []})
            bad = self.failure(c)
            return (T, xe[0], "Certified stable liquid; neither solid is supersaturated."), bad

        def with_solid(i):
            def f():
                T = Te + 0.2 * (self.windows[i][1] - Te)          # low, where the region is wide
                c, bad = self.saturated(i, T)
                z = 0.5 * (c["x"][i] + 1.0)
                return (T, z if i == 0 else 1.0 - z,
                        f"On the tie line between solid {self.sle.solids[i].name} and its certified saturated liquid."), bad
            return f

        def solids():
            lo = max(self.windows[0][0], self.windows[1][0])
            T = 0.5 * (lo + Te)
            s = self.sle.solubility(0, T, self.P) + self.sle.solubility(1, T, self.P)
            bad = None if s < 1.0 else ("not_certified", f"The two solubilities sum to {s:.6g}, not below 1.")
            return (T, 0.5, "The two solubilities sum to less than 1: every liquid is supersaturated in a solid."), bad

        for rid, phases, f in (("liquid", ["liquid"], liquid), ("solid-0-liquid", [f"solid:{ids[0]}", "liquid"], with_solid(0)),
                               ("solid-1-liquid", [f"solid:{ids[1]}", "liquid"], with_solid(1)),
                               ("solid-solid", [f"solid:{ids[0]}", f"solid:{ids[1]}"], solids)):
            try:
                self.check_time()
                (T, x0, why), bad = f()
            except _Budget:
                bad = ("budget_exhausted", "The time budget ended before this region was verified.")
            except NUMERICAL as err:
                bad = _located(err)
            if bad:
                omitted.append({"id": rid, "cause": bad[0], "message": bad[1]})
            else:
                found.append({"id": rid, "phases": phases, "anchor": {**self.temperature(T), "x": float(x0)}, "evidence": why})
        return found, omitted

    def solid(self, i):
        s, (lo, hi) = self.sle.solids[i], self.windows[i]
        Tm = s.melting_T(self.P)
        d = s.describe()
        return {"componentId": self.q["ids"][i], "cas": s.cas, "name": s.name, "polymorph": s.polymorph,
                "data": {k: float(d[k]) for k in ("T_m", "P_m", "dh_m", "dcp", "dv", "T_min")},
                "sources": {str(k): str(v) for k, v in s.sources.items()},
                "meltingPoint": self.temperature(Tm),
                "lowerLimit": {**self.temperature(lo), "kind": "solid_record" if lo == s.T_min else "activity_model",
                               "reason": str(s.sources.get("T_min", "declared lower end of the solid record"))
                               if lo == s.T_min else "lower end of the activity model's temperature range"},
                "upperLimit": {**self.temperature(hi), "kind": "melting_point" if hi == Tm else "activity_model"}}


def _empty(rid, status, diagnostics, q):
    model = {"id": q["model"], "version": MODEL_VERSION} if q and q["model"] else None
    return {"revision": REVISION, "requestId": rid, "operation": OPERATION, "status": status,
            "identity": {"liquidModel": model, "querySignature": None, "components": []},
            "branches": [], "eutectic": None, "regions": [], "diagnostics": diagnostics}


def _signature(q, sle):
    data = {"operation": OPERATION, "model": q["model"], "cas": q["cas"], "P": q["P"], "points": q["points"],
            "solids": [sle.solids[i].describe() for i in (0, 1)]}
    return "sha256:" + hashlib.sha256(json.dumps(data, sort_keys=True, default=float).encode()).hexdigest()


def compute(body):
    rd = _Reader()
    rid, q = _read(body, rd)

    def rejection():
        statuses = {d["status"] for d in rd.diagnostics}
        return _empty(rid, next(s for s in STATUS_ORDER if s in statuses), rd.diagnostics, q)

    if rd.diagnostics:
        return rejection()
    for k, (cid, cas) in enumerate(zip(q["ids"], q["cas"])):
        if cas not in solid_data.REGISTRY:
            have = ", ".join(f"{s.name} ({c})" for c, s in solid_data.REGISTRY.items())
            rd.add("unsupported", "SLE_DIAG_NO_SOLID_DATA", f"components.{k}", f"No melting data are registered for {cas}: "
                   "its melting temperature, enthalpy of fusion and polymorph range are not known here and are not "
                   f"estimated. Registered solids: {have}.", [cid])
    if rd.diagnostics:
        return rejection()
    t0 = time.monotonic()
    try:
        sle = build_system(q["model"], q["cas"])
    except unifac.FaltaDatoUNIFAC as e:
        d = e.detalle
        missing = {d.get("cas"), *d.get("especies", [])}
        rd.add("unsupported", "SLE_DIAG_NO_LIQUID_DATA", "liquidModel", f"{MODELS[q['model']]} has no published "
               f"{'group interaction' if d.get('tipo') == 'interaccion_ausente' else 'group assignment'} for this pair. "
               "The model is not replaced.", [i for i, c in zip(q["ids"], q["cas"]) if c in missing])
        return rejection()
    try:
        tr = _Tracer(sle, q, t0 + BUDGET_SECONDS)
        solids = [tr.solid(i) for i in (0, 1)]
    except mz.FueraDeAlcance as e:              # e.g. no melting temperature at this pressure
        cause, message = _located(e)
        rd.add("unsupported", "SLE_DIAG_OUT_OF_DOMAIN", "condition.P", f"{cause}: {message}",
               [i for i, c in zip(q["ids"], q["cas"]) if c == e.datos.get("solid")])
        return rejection()
    empty = [i for i in (0, 1) if not tr.windows[i][0] < tr.windows[i][1]]
    if empty:
        rd.add("unsupported", "SLE_DIAG_OUT_OF_DOMAIN", "liquidModel", "The solid record and the liquid model share no "
               "temperature range.", [q["ids"][i] for i in empty])
        return rejection()
    eutectic, e, eutectic_rejection = tr.eutectic()
    branches = [tr.branch(i, e["T"] if e else tr.windows[i][0]) for i in (0, 1)]
    regions, omitted = tr.regions(e) if e else ([], [])
    n_pts, n_rej = sum(len(b["points"]) for b in branches), sum(len(b["rejected"]) for b in branches)
    if eutectic_rejection:
        rd.add("incomplete", "SLE_DIAG_NO_EUTECTIC", "eutectic", "No certified eutectic, so no phase region is labelled: "
               f"{eutectic_rejection['cause']}. {eutectic_rejection['message']}")
    if n_rej:
        rd.add("incomplete" if n_pts else "unsupported", "SLE_DIAG_REJECTED_POINTS", "branches",
               f"{n_rej} requested point(s) are located rejections with their cause (see `rejected`) and are drawn as gaps.")
    n_breaks = sum(len(b["breaks"]) for b in branches)
    if n_breaks:
        rd.add("incomplete", "SLE_DIAG_BREAK", "branches", f"{n_breaks} pair(s) of neighbouring points are not joined (see "
               "`breaks`). The liquid-liquid region and its monotectic are not computed.")
    if omitted:
        rd.add("incomplete", "SLE_DIAG_REGION_OMITTED", "regions", f"{len(omitted)} phase region(s) could not be verified "
               "and are not labelled (see `regionsOmitted`).")
    notes = ["Each solid is one pure species: no solid solution, compound or hydrate is considered."]
    fixed = [s.name for s in (sle.solids[0], sle.solids[1]) if s.dv == 0.0]
    if fixed:
        notes.append(f"The volume change on melting is declared 0 for {' and '.join(fixed)}: the effect of pressure on the "
                     "melting point is not modelled.")
    return {"revision": REVISION, "requestId": rid, "operation": OPERATION,
            "status": "no_points" if not n_pts else ("partial" if rd.diagnostics else "ok"),
            "identity": {"liquidModel": {"id": q["model"], "version": MODEL_VERSION}, "querySignature": _signature(q, sle),
                         "components": [{"id": i, "cas": c, "name": sle.solids[k].name}
                                        for k, (i, c) in enumerate(zip(q["ids"], q["cas"]))]},
            "units": {"T": "K", "TDisplay": q["unit"], "P": "Pa", "x": "mol/mol", "latentHeat": "J/mol", "dh_m": "J/mol",
                      "dcp": "J/(mol*K)", "dv": "m3/mol"},
            "condition": {"P": q["P"]}, "solids": solids, "branches": branches, "eutectic": eutectic,
            "eutecticRejection": eutectic_rejection, "regions": regions, "regionsOmitted": omitted, "notes": notes,
            "budget": {"seconds": round(time.monotonic() - t0, 3), "limitSeconds": BUDGET_SECONDS},
            "diagnostics": rd.diagnostics}
