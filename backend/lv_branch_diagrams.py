"""
Liquid-vapour branches by arc length over HTTP (own protocol, revision 1; F8b, 27 December 2026).

Operations, all on the mixture packages the volumes use (core/mezclas.Sistema, the package of the selected sample):

  - isobaric:   binary T-xy at a fixed pressure, from pure end to pure end, past azeotropes;
  - isothermal: binary P-xy at a fixed temperature;
  - envelope:   bubble and dew curves of a fixed overall composition in (T, P), two or more components.

The service adds no physics. It validates the request (a known rejection is a structured response with a path, never
a 422), calls core/termodinamica/lv_continuation.trace and publishes its points, turning points, stability changes and
ends. Every point carries its certificate. Points are grouped in segments of one certificate state; nothing joins two
segments. A turning point says whether it was located on the branch, only bracketed between two points, or is a sign
change below the resolution of the solver (a flat branch), which is not an extremum. Display values come from the
shared unit table, so the interface converts nothing.
Contract: frontend/app/motor/lvBranches.ts; description: docs/engine/equilibrium-diagrams.md section 6e.
"""

import hashlib
import json
import math
import time

import numpy as np

from backend import motor_mezclas
from backend import motor_termodinamica as mt
from backend import request_guards as guard
from core import mezclas as mz
from core.termodinamica import lv_continuation as lc

REVISION = 1
OPERATIONS = {"isobaric": (2, 2), "isothermal": (2, 2), "envelope": (2, None)}
BUDGET = {"seconds": 60.0, "pointsPerBranch": 600}
FIELDS = {"revision", "requestId", "operation", "components", "model", "expectedModelFingerprint", "pureData",
          "displayUnits"}
REQUIRED = ("revision", "requestId", "operation", "components", "model", "displayUnits")
OP_FIELDS = {"isobaric": ("condition",), "isothermal": ("condition",), "envelope": ("composition",)}
OP_OPTIONAL = {"isobaric": (), "isothermal": (), "envelope": ("startTemperature",)}
FIXED = {"isobaric": "P", "isothermal": "T"}
STATUS_ORDER = ("invalid", "unsupported", "incomplete")
# A turning point is an extremum only when T (or P) moves away from it by more than the solver resolves:
# ten times the corrector tolerance on the scaled unknown W ln(variable).
RESOLUTION = {"temperature": 10 * lc.TOL_U / lc.W_T, "pressure": 10 * lc.TOL_U / lc.W_P}
LOCATED_SLOPE = 1e-8              # max |W d ln(variable)/ds| at a point published as a located extremum
AZEOTROPE_GAP = 1e-6              # max |x - y| at which a certified extremum of a binary slice is an azeotrope
SOLVER_ERRORS = (lc.ContinuationError, mz.FueraDeAlcance, ValueError, FloatingPointError, OverflowError,
                 ZeroDivisionError, np.linalg.LinAlgError)
METHOD = ("Pseudo-arclength continuation of the package's own equal-mu equations in (x, ln K, ln T, ln P). Every point "
          "is certified: equal mu, normalization, distinct phases and the tangent plane against vapor and liquid "
          "trials (a grid with refinement, not a proof of the global minimum). Lines join consecutive points of one "
          "segment and are visual interpolation; segments are never joined.")


def capabilities():
    return {"revision": REVISION,
            "operations": [{"id": k, "components": {"min": lo, "max": hi}} for k, (lo, hi) in OPERATIONS.items()],
            "packages": [{"model": {"id": c["id"], "version": c["version"]}, "componentsCAS": list(c["componentesCAS"]),
                          "domain": dict(c["dominio"])} for c in motor_mezclas.capacidades_mezcla()],
            "tracer": dict(lc.CONTINUATION), "budget": dict(BUDGET),
            "displayUnits": {"T": list(mt.UNIDADES["T"]), "P": list(mt.UNIDADES["P"])},
            "unsupported": [
                {"element": "three-phase lines", "reason": "a branch only brackets where another liquid appears; the "
                 "T-xy/P-xy diagram and the ternary diagram solve three-phase states"},
                {"element": "elevated-pressure packages", "reason": "they have their own route, /modelo/eos-diagrams"},
                {"element": "solid phases", "reason": "the mixture packages have no solid phase"}]}


class _Reader:
    def __init__(self):
        self.diagnostics = []

    def add(self, status, code, path, message, ids=()):
        self.diagnostics.append({"code": "LV_BRANCH_" + code, "status": status, "path": guard.printable(path),
                                 "message": guard.printable(message),
                                 "componentIds": list(ids)})

    def quantity(self, v, path, mag):
        units = mt.UNIDADES[mag]
        if not isinstance(v, dict) or set(v) != {"valor", "unidad"}:
            return self.add("invalid", "INVALID_DATA", path, "Expected {valor, unidad}.")
        val, unit = v["valor"], v["unidad"]
        if val is None:
            return self.add("incomplete", "INVALID_DATA", path + ".valor", "Unspecified value (null is not zero).")
        if not guard.number(val):
            return self.add("invalid", "INVALID_DATA", path + ".valor", "Non-numeric or non-finite value.")
        if not isinstance(unit, str) or unit not in units:
            return self.add("invalid", "UNIT", path + ".unidad",
                            f"Unit {unit!r} is not a {mag} unit; use {', '.join(units)}.")
        factor, shift = units[unit]
        si = val * factor + shift
        if not (si > 0 and math.isfinite(si)):
            return self.add("invalid", "INVALID_DATA", path + ".valor", f"{mag} must be positive (absolute).")
        return float(si)

    def rejection(self):
        found = {d["status"] for d in self.diagnostics}
        return next((s for s in STATUS_ORDER if s in found), None)


def _components(rd, comps, op):
    ids, cas = [], []
    if not isinstance(comps, list):
        rd.add("invalid", "INVALID_DATA", "components", "Expected a list.")
        return ids, cas
    lo, hi = OPERATIONS[op]
    if len(comps) < lo or (hi is not None and len(comps) > hi):
        rd.add("unsupported", "COMPONENTS", "components",
               f"{op} needs {'exactly' if lo == hi else 'at least'} {lo} components; {len(comps)} were declared. "
               "No component is removed or renormalized.")
    for k, c in enumerate(comps):
        cid = c.get("id") if isinstance(c, dict) else None
        identity = c.get("identidadQuimica") if isinstance(c, dict) else None
        ca = identity.get("cas") if isinstance(identity, dict) else None
        if isinstance(cid, bool) or not isinstance(cid, int) or cid < 1:
            rd.add("invalid", "INVALID_DATA", f"components.{k}.id", "A positive integer ID is required.")
        elif not isinstance(ca, str) or not mt._cas_valido(ca):
            rd.add("invalid", "INVALID_DATA", f"components.{k}.identidadQuimica.cas",
                   "Chemical identity without a valid CAS: a name does not identify a model.", [cid])
        else:
            ids.append(cid)
            cas.append(ca)
    if len(set(ids)) != len(ids) or len(set(cas)) != len(cas):
        rd.add("invalid", "INVALID_DATA", "components", "Repeated component IDs or substances.")
    return ids, cas


def _read(body, rd):
    """(request id, operation, query). The query is complete only when `rd` holds no rejection."""
    if not isinstance(body, dict):
        rd.add("invalid", "INVALID_DATA", "", "The body must be an object.")
        return "", "", None
    rid = body["requestId"] if guard.text(body.get("requestId")) else ""
    op = body.get("operation")
    if not isinstance(op, str) or op not in OPERATIONS:
        rd.add("invalid", "INVALID_DATA", "operation", f"Operation must be one of {', '.join(OPERATIONS)}.")
        return rid, "", None
    for k in body:
        if k not in FIELDS | set(OP_FIELDS[op]) | set(OP_OPTIONAL[op]):
            rd.add("invalid", "INVALID_DATA", str(k), f"Field not accepted: {k}.")
    for k in REQUIRED + OP_FIELDS[op]:
        if k not in body:
            rd.add("incomplete", "INVALID_DATA", k, f"Missing {k}.")
    if "revision" in body and (isinstance(body["revision"], bool) or body["revision"] != REVISION):
        rd.add("invalid", "REVISION", "revision", f"Revision {body['revision']!r} is not accepted; this is {REVISION}.")
    if "requestId" in body and not rid:
        rd.add("invalid", "INVALID_DATA", "requestId", "A non-empty UTF-8 text identifier is required.")
    q = {"op": op, "ids": [], "cas": [], "model": None, "fixed": None, "z": None, "start": None}
    if "components" in body:
        q["ids"], q["cas"] = _components(rd, body["components"], op)
    if "model" in body:
        m = body["model"]
        if not isinstance(m, dict) or set(m) != {"id", "version"}:
            rd.add("invalid", "INVALID_DATA", "model", "Expected {id, version}.")
        elif not isinstance(m["id"], str) or motor_mezclas.MODELOS.get(m["id"]) != m["version"]:
            rd.add("unsupported", "PACKAGE", "model",
                   f"Package {m['id']!r} version {m['version']!r} does not publish liquid-vapour branches; it is not "
                   "replaced by another.")
        else:
            q["model"] = {"id": m["id"], "version": m["version"]}
    if "displayUnits" in body:
        u = body["displayUnits"]
        if not isinstance(u, dict) or set(u) != {"T", "P"}:
            rd.add("invalid", "INVALID_DATA", "displayUnits", "Expected exactly {T, P}.")
        else:
            for mag in ("T", "P"):
                if not isinstance(u[mag], str) or u[mag] not in mt.UNIDADES[mag]:
                    rd.add("invalid", "UNIT", f"displayUnits.{mag}",
                           f"Unit {u[mag]!r} is not a {mag} unit; use {', '.join(mt.UNIDADES[mag])}.")
            q["display"] = u
    if op in FIXED and "condition" in body:
        mag, cond = FIXED[op], body["condition"]
        if not isinstance(cond, dict) or set(cond) != {mag}:
            rd.add("invalid", "INVALID_DATA", "condition", f"Expected exactly {{{mag}}}.")
        else:
            q["fixed"] = rd.quantity(cond[mag], f"condition.{mag}", mag)
    if op == "envelope":
        if "composition" in body:
            q["z"] = _feed(rd, body["composition"], q["ids"])
        if body.get("startTemperature") is not None:
            q["start"] = rd.quantity(body["startTemperature"], "startTemperature", "T")
    expected = body.get("expectedModelFingerprint")
    if expected is not None and not isinstance(expected, str):
        rd.add("invalid", "INVALID_DATA", "expectedModelFingerprint", "Expected text.")
    q["expected"] = expected
    return rid, op, q


def _feed(rd, comp, ids):
    if not isinstance(comp, dict) or set(comp) != {str(i) for i in ids} or not all(guard.number(v) for v in comp.values()):
        return rd.add("invalid", "INVALID_DATA", "composition", "One finite mole fraction per declared component ID.")
    z = [float(comp[str(i)]) for i in ids]
    absent = [i for i, v in zip(ids, z) if v == 0]
    if absent:
        return rd.add("unsupported", "COMPONENT_ABSENT", "composition", "A component has mole fraction zero. It is not "
                      "dropped silently: declare the envelope of the other components instead.", absent)
    if min(z) < 0 or abs(sum(z) - 1.0) > 1e-12:
        return rd.add("invalid", "INVALID_DATA", "composition",
                      "Mole fractions must be positive and sum to 1 within 1e-12 (no renormalization).")
    return z


def _system(body, q, rd):
    from core import catalogo
    model = q["model"]["id"]
    cap = next(c for c in motor_mezclas.capacidades_mezcla() if c["id"] == model)
    groups = mz.PAQUETES[model].liquido.startswith("unifac_")
    for cid, ca in zip(q["ids"], q["cas"]):
        # a catalog species missing from a group-contribution list is left to the Sistema, which names the missing group
        if ca not in cap["componentesCAS"] and not (groups and ca in motor_mezclas.md.especies_disponibles()):
            rd.add("unsupported", "NO_DATA", "components", f"Package {model} has no pure-component data for {ca}.", [cid])
    if rd.rejection():
        return None
    try:
        sis = mz.Sistema(model, q["cas"], catalogo.leer_sustituciones(body.get("pureData"), "pureData", q["cas"]))
    except catalogo.SustitucionRechazada as x:
        rd.add("invalid" if x.codigo == "SUSTITUCION_INVALIDA" else "unsupported", "PURE_DATA", x.ruta, x.mensaje, q["ids"])
        return None
    except mz.FaltaParametro as x:
        rd.add("unsupported", "NO_DATA", "components", str(x), q["ids"])
        return None
    fp = sis.huella()
    q["fingerprint"] = fp
    if q["expected"] is not None and q["expected"] != fp:
        rd.add("invalid", "FINGERPRINT", "expectedModelFingerprint",
               f"The expected fingerprint does not match the current package ({fp}): its data or parameters changed; "
               "solve again before comparing.")
        return None
    T_lo, T_hi = sis.T_rango
    where = (f"T from {T_lo:.6g} to {T_hi:.6g} K and P from {mz.P_MIN:g} to {mz.P_MAX:g} Pa, the limits themselves "
             f"excluded (the solver keeps a relative margin of {lc.DOMAIN_MARGIN:g}); nothing is extrapolated.")

    def inside(v, lo, hi):                # the bounds lv_continuation keeps, so a limit is refused here with its cause
        return lo * (1 + lc.DOMAIN_MARGIN) <= v <= hi * (1 - lc.DOMAIN_MARGIN)
    if q["op"] == "isobaric" and not inside(q["fixed"], mz.P_MIN, mz.P_MAX):
        rd.add("unsupported", "OUTSIDE_DOMAIN", "condition.P", "Outside the package's domain: " + where, q["ids"])
    if q["op"] == "isothermal" and not inside(q["fixed"], T_lo, T_hi):
        rd.add("unsupported", "OUTSIDE_DOMAIN", "condition.T", "Outside the package's domain: " + where, q["ids"])
    if q["start"] is not None and not inside(q["start"], T_lo, T_hi):
        rd.add("unsupported", "OUTSIDE_DOMAIN", "startTemperature", "Outside the package's domain: " + where, q["ids"])
    return None if rd.rejection() else sis


def _head(rid, op, status, q, diagnostics):
    return {"revision": REVISION, "requestId": rid, "operation": op, "status": status,
            "identity": {"model": q and q["model"], "modelFingerprint": q and q.get("fingerprint"),
                         "querySignature": None, "tracer": dict(lc.CONTINUATION)},
            "diagnostics": diagnostics}


# --- publication ---------------------------------------------------------------------------------------------
def _comp(ids, x):
    return {str(i): float(v) for i, v in zip(ids, x)}


def _finite(v):
    return float(v) if math.isfinite(v) else None


def _certificate(ids, c):
    st = c["stability"]
    out = {"state": c["state"],
           "residuals": [{"id": r["id"], "value": float(r["value"]), "tolerance": float(r["tolerance"]),
                          "scale": r["scale"], "passes": bool(r["passes"])} for r in c["residuals"]],
           "stability": {"state": st["state"]}}
    if st["state"] != "not_tested":
        out["stability"].update(tmMinimum=_finite(st["tmMinimum"]), tolerance=float(st["tolerance"]),
                                trials=int(st["trials"]))
    if "competitor" in st:
        k = st["competitor"]
        out["stability"]["competitor"] = {"kind": "liquid" if k["kind"] == "liquido" else "vapor",
                                          "composition": _comp(ids, k["composition"]), "tm": _finite(k["tm"])}
    return out


def _display(units, T, P):
    out = {}
    for mag, v in (("T", T), ("P", P)):
        factor, shift = mt.UNIDADES[mag][units[mag]]
        out[mag] = (v - shift) / factor
    return out


def _rise(steps, s, value, sign, key, resolution):
    """How far ln(key) rises (sign 1) or falls (sign -1) from an extremum at arc length `s` on each side: the smaller
    of the two. Each side is followed outward while the curve does not turn back, until the change is resolved, so
    neither a traced point next to the extremum nor a flat stretch of a monotone curve decides alone."""
    def side(points):
        best = 0.0
        for p in points:
            d = sign * (math.log(p[key]) - value)
            if d < best - resolution:
                break
            best = max(best, d)
            if best > resolution:
                break
        return best
    return min(side([p for p in reversed(steps) if p["s"] < s]), side([p for p in steps if p["s"] > s]))


def _publish_branch(bid, kind, r, ids, units):
    """One traced branch -> its points in arc-length order, segments of one certificate state, marks and end."""
    main = [p for p in r["points"] if p["origin"] != "turning_point_bracket"]
    ordered = {}
    for p in main + [c[side] for c in r["stabilityChanges"] for side in ("certifiedSide", "uncertifiedSide")]:
        ordered.setdefault(p["s"], p)            # an unmoved bisection end is the traced point itself
    pts = [ordered[s] for s in sorted(ordered)]
    pid = {p["s"]: f"{bid}-p{k + 1:04d}" for k, p in enumerate(pts)}
    points = [{"id": pid[p["s"]], "s": float(p["s"]), "T": float(p["T"]), "P": float(p["P"]),
               "display": _display(units, p["T"], p["P"]), "liquid": _comp(ids, p["x"]), "vapor": _comp(ids, p["y"]),
               "origin": p["origin"], "certificate": _certificate(ids, p["certificate"])} for p in pts]
    segments = []
    for p in points:
        state = p["certificate"]["state"]
        if not segments or segments[-1]["state"] != state:
            segments.append({"id": f"{bid}-g{len(segments) + 1:02d}", "state": state, "pointIds": []})
        segments[-1]["pointIds"].append(p["id"])

    marks = []

    def mark(kind_, point_ids, description, **extra):
        marks.append({"id": f"{bid}-m{len(marks) + 1:03d}", "branchId": bid, "kind": kind_, "pointIds": point_ids,
                      "description": description, **extra})

    def pure(p):
        return ids[int(np.argmax(p["x"]))]
    first, last = pts[0], pts[-1]
    if first["origin"] == "pure_end":
        mark("pure_end", [pid[first["s"]]], "saturation of the pure component in the same package", componentId=pure(first))
    else:
        mark("start", [pid[first["s"]]], "temperature where the trace starts; not a physical limit of the envelope")
    steps = [p for p in main if p["origin"] not in ("turning_point",)]
    for t in r["turningPoints"]:
        tp = t["turningPoint"]
        key = "T" if tp["variable"] == "temperature" else "P"
        weight, slope = (lc.W_T, "dlnT_ds") if key == "T" else (lc.W_P, "dlnP_ds")
        # The step whose slope changes sign. At round-off slopes the core's secant can leave its step slightly: the
        # nearest step of this kind is named, and the position outside it is not a located one.
        falls = tp["kind"] == "minimum"
        before, after = min(((a, b) for a, b in zip(steps, steps[1:])
                             if a["tangent"][slope] * b["tangent"][slope] < 0 and (a["tangent"][slope] < 0) == falls),
                            key=lambda q: max(q[0]["s"] - t["s"], t["s"] - q[1]["s"], 0.0) if tp["located"] else
                            abs(q[0]["s"] - tp["bracket"][0]))
        slopes = [float(p["tangent"][slope]) for p in (before, after)]
        located = (tp["located"] and abs(weight * t["tangent"][slope]) <= LOCATED_SLOPE
                   and before["s"] < t["s"] < after["s"])
        resolution = RESOLUTION[tp["variable"]]
        if located:
            excursion = _rise(steps, t["s"], math.log(t[key]), 1 if tp["kind"] == "minimum" else -1, key, resolution)
        else:                            # the most that the weaker of the two end slopes allows across the interval
            excursion = min(map(abs, slopes)) * (after["s"] - before["s"])
        status = "below_resolution" if excursion <= resolution else ("located" if located else "bracketed")
        shown = (t,) if status == "located" else (before, after)
        gap = max(float(np.max(np.abs(np.asarray(p["x"]) - np.asarray(p["y"])))) for p in shown)
        state = t["certificate"]["state"]
        azeotrope = kind in FIXED and status == "located" and state == "certified" and gap <= AZEOTROPE_GAP
        mark("azeotrope" if azeotrope else "turning_point",
             [pid[p["s"]] for p in shown],
             {"located": f"{tp['kind']} of {tp['variable']} solved on the branch"
                         + ("; liquid and vapor have the same composition" if azeotrope else ""),
              "bracketed": f"a {tp['kind']} of {tp['variable']} lies between these two points; its position was not solved",
              "below_resolution": f"the direction of {tp['variable']} changes sign by less than the solver resolves: "
                                  "the branch is flat here and this is not an extremum"}[status],
             turningPoint={"variable": tp["variable"], "extremum": tp["kind"], "status": status,
                           "located": status == "located", "slopes": slopes, "excursion": float(excursion),
                           "resolution": resolution,
                           "compositionGap": gap})
    for c in r["stabilityChanges"]:
        good, bad = c["certifiedSide"], c["uncertifiedSide"]
        mark("stability_boundary", [pid[good["s"]], pid[bad["s"]]],
             "the certificate changes between these two points; the equilibrium stretch ends at the first",
             stabilityBoundary={"bracketArcLength": float(c["bracketArcLength"]),
                                "competitor": _certificate(ids, bad["certificate"])["stability"].get("competitor")})
    end = r["end"]
    if end["kind"] == "pure_component":
        mark("pure_end", [pid[last["s"]]], "saturation of the pure component in the same package", componentId=pure(last))
    elif end["kind"] == "domain_limit":
        mark("domain_limit", [pid[last["s"]]], end["message"] + "; nothing is extrapolated", bound=end["bound"])
    else:
        mark("interruption", [pid[last["s"]]], end["message"] + "; the branch is published up to this point")
    return {"id": bid, "kind": kind, "points": points, "segments": segments,
            "end": {"kind": end["kind"], "message": end["message"]}}, marks


def _trace_all(sis, q, deadline):
    """[(kind, trace)], [failure]. A binary slice that does not reach the other pure end is also traced from it."""
    traced, failures, evaluations = [], [], 0

    def run(kind, label, **kw):
        nonlocal evaluations
        left = deadline - time.monotonic()
        if left <= 0:
            failures.append({"branch": label, "cause": "budget_exhausted",
                             "message": "The time budget ended before this branch."})
            return None
        try:
            r = lc.trace(sis, kind, limits={"maximumPoints": BUDGET["pointsPerBranch"], "timeLimitSeconds": left}, **kw)
        except SOLVER_ERRORS as x:
            failures.append({"branch": label, "cause": "no_start" if isinstance(x, lc.ContinuationError) else "not_evaluable",
                             "message": str(x)[:300] or type(x).__name__})
            return None
        evaluations += r["budget"]["evaluations"]
        traced.append((kind, r))
        return r
    if q["op"] == "envelope":
        for kind in ("bubble", "dew"):
            run(kind, kind, z=q["z"], start=q["start"])
    else:
        r = run(q["op"], f"from pure component {q['ids'][0]}", fixed=q["fixed"], start=0)
        if r is None or r["end"]["kind"] in ("domain_limit", "no_convergence"):
            run(q["op"], f"from pure component {q['ids'][1]}", fixed=q["fixed"], start=1)
    return traced, failures, evaluations


def _signature(q):
    data = {"op": q["op"], "model": [q["model"]["id"], q["model"]["version"]], "fingerprint": q["fingerprint"],
            "cas": q["cas"], "fixed": q["fixed"], "z": q["z"], "start": q["start"], "tracer": lc.CONTINUATION}
    return "sha256:" + hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def publish(sis, q, rid, diagnostics=()):
    """The response of a valid query on `sis` (the route's; tests also pass an analytic system)."""
    t0 = time.monotonic()
    traced, failures, evaluations = _trace_all(sis, q, t0 + BUDGET["seconds"])
    branches, marks = [], []
    for k, (kind, r) in enumerate(traced, 1):
        b, m = _publish_branch(f"b{k}", kind, r, q["ids"], q["display"])
        branches.append(b)
        marks += m
    broken = failures or any(b["end"]["kind"] in ("budget", "no_convergence") for b in branches)
    status = "no_branch" if not branches else ("partial" if broken else "complete")
    out = _head(rid, q["op"], status, q, list(diagnostics))
    out["identity"]["querySignature"] = _signature(q)
    condition = {"components": [{"id": i, "cas": c} for i, c in zip(q["ids"], q["cas"])]}
    if q["op"] in FIXED:
        mag = FIXED[q["op"]]
        shown = _display(q["display"], q["fixed"], q["fixed"])[mag]
        condition["fixed"] = {"variable": mag, "value": q["fixed"], "display": shown}
    else:
        condition["composition"] = _comp(q["ids"], q["z"])
        condition["startTemperature"] = q["start"]
    out.update(condition=condition, units={"T": "K", "P": "Pa", "display": dict(q["display"])}, branches=branches,
               marks=marks, failures=failures, method=METHOD,
               budget={"evaluations": int(evaluations), "seconds": round(time.monotonic() - t0, 3),
                       "limitSeconds": BUDGET["seconds"], "limitPointsPerBranch": BUDGET["pointsPerBranch"]})
    return out


def compute(body):
    rd = _Reader()
    rid, op, q = _read(body, rd)
    sis = None if rd.rejection() else _system(body, q, rd)
    if sis is None:
        return _head(rid, op, rd.rejection(), q, rd.diagnostics)
    return publish(sis, q, rid, rd.diagnostics)
