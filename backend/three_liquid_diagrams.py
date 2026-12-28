"""
Ternary diagram with its three-liquid regions at fixed T and P (own contract, revision 1; F8b, 27 December 2026).

The request is the one of the ternary liquid-liquid diagram (backend/multicomponent_diagrams.py), and so is its reading,
package and publication of two-liquid branches. core/termodinamica/three_liquid.region adds every certified
liquid-liquid-liquid triangle, solved from the package's own chemical potentials. A two-liquid branch that stops because
a third liquid appears names the triangle side it stops on. A triangle that solves the equal-mu equations and is not
stable is published apart with its competitor, never as equilibrium. The service adds no physics.
Contract: frontend/app/motor/threeLiquidDiagrams.ts; description: docs/engine/equilibrium-diagrams.md section 6f.
"""

import numpy as np

from backend import multicomponent_diagrams as mc
from core import diagramas_equilibrio as dg
from core import mezclas as mz
from core import ternary_liquid_liquid as tl
from core.termodinamica import three_liquid

OP = "ternary_three_liquid"
SIDE_TOLERANCE = 1e-4             # largest mole-fraction distance between a branch end and the side it stops on
PAIRS = ((0, 1), (0, 2), (1, 2))
METHOD = ("Three-liquid regions: seeds are the package's certified TP flashes that publish three liquids on a ternary "
          "lattice and the ends of two-liquid branches where a third liquid appears. Each triangle solves the six "
          "equalities of mu between the three liquids and is certified against vapor and liquid trials. At fixed T and P "
          "a ternary with three liquids has no degree of freedom, so the region is exactly this triangle. A region that "
          "no seed reaches is not found: absence is not a proof. ")


def _triangle(ids, tri, tid):
    return {"id": tid, "phases": [{"id": f"liquid-{k + 1}", "kind": "liquid", "composition": mc._composition(ids, x)}
                                  for k, x in enumerate(tri["liquids"])],
            "certificate": mc._certificate(tri["certificate"], ids),
            "origin": "flash_seed" if tri["origin"] == "tp_flash" else "branch_end"}


def _side(tri, xa, xb):
    """(distance, pair) of the triangle side nearest to the tie line (xa, xb), in either order of its liquids."""
    def gap(i, j):
        x = tri["liquids"]
        return max(float(np.max(np.abs(xa - x[i]))), float(np.max(np.abs(xb - x[j]))))
    return min((min(gap(i, j), gap(j, i)), [i, j]) for i, j in PAIRS)


def publish(sis, ids, T, P, profile, mid):
    """The operation on `sis` (the route's package; tests also pass an analytic liquid)."""
    budget = dg._Presupuesto(dg.PERFILES[profile])
    work = dict(spend=budget.gastar, exhausted=lambda: budget.agotado)
    traced = tl.trace(sis, T, P, tl.PROFILES[profile], **work)
    # Published before the region search, so that its incidences speak of the two-liquid work only.
    out = mc._publish_ternary(sis, ids, T, P, traced, budget, mid)
    region = three_liquid.region(sis, T, P, branches=traced, **work)
    triangles = []
    for k, tri in enumerate(region["triangles"], 1):
        triangles.append(dict(_triangle(ids, tri, f"lll-{k}"), sides=[
            {"liquids": [f"liquid-{i + 1}", f"liquid-{j + 1}"], "branchEnds": []} for i, j in PAIRS]))
    closed = set()
    for b, core in zip(out["branches"], traced):
        for k, end in enumerate(b["ends"]):
            incidence = next((i for i in out["incidences"] if i["id"] == end.get("incidenceId")), None)
            if incidence is None or incidence["kind"] != "competing_phase" or not triangles:
                continue
            last = core.points[0 if end["side"] == "start" else -1]
            distance, pair, t = min((*_side(tri, last["xa"], last["xb"]), t) for t, tri in enumerate(region["triangles"]))
            if distance <= SIDE_TOLERANCE:
                b["ends"][k] = {"side": end["side"], "triangleId": triangles[t]["id"]}
                triangles[t]["sides"][PAIRS.index(tuple(pair))]["branchEnds"].append(
                    {"branchId": b["id"], "side": end["side"], "distance": distance})
                closed.add(incidence["id"])
    out["incidences"] = [i for i in out["incidences"] if i["id"] not in closed]
    if region["failures"] and not region["triangles"]:
        out["incidences"].append({"id": "lll-i001", "branchId": None, "side": None, "kind": "no_convergence",
                                  "cause": f"{len(region['failures'])} three-liquid seed(s) did not converge: "
                                           + region["failures"][0]["message"][:300],
                                  "action": "no three-liquid region is published"})
    if budget.agotado:
        out["incidences"].append({"id": "lll-i002", "branchId": None, "side": None, "kind": "budget",
                                  "cause": "evaluation or time budget exhausted before the three-liquid search was complete",
                                  "action": "what was computed is published; a three-liquid region may be missing"})
    out["_status"] = "partial" if out["incidences"] else (
        "complete" if out["branches"] or triangles else "no_coexistence")
    out.update(triangles=triangles, seeds=region["seeds"], failedSeeds=len(region["failures"]), budget=mc._budget(budget),
               uncertifiedTriangles=[_triangle(ids, t, f"lll-u{k}") for k, t in enumerate(region["uncertified"], 1)],
               method=METHOD + out["method"])
    return out


def compute(body):
    rd = mc._Reader()
    rid, q = mc._read_common(OP, body, rd)
    if q is None or rd.statuses() & set(mc.STATUS_ORDER):
        status = next(s for s in mc.STATUS_ORDER if s in rd.statuses())
        return mc._empty(OP, rid, status, rd.diagnostics, {"id": q["mid"], "version": q["ver"]} if q and q["mid"] else None)
    sis, rejected = mc._system(OP, body, rid, q, rd)
    if rejected:
        return rejected
    fp = sis.huella()
    out = mc._head(OP, rid, body, q, fp, mc._signature(OP, q, fp, {}), rd)
    try:
        out.update(publish(sis, q["ids"], q["T"], q["P"], q["profile"], q["mid"]))
    except mz.FueraDeAlcance as x:
        rd.add("unsupported", "MOTOR_DIAG_FUERA_DE_DOMINIO", "condition", x.mensaje, q["ids"])
        return mc._empty(OP, rid, "unsupported", rd.diagnostics, {"id": q["mid"], "version": q["ver"]}, fp)
    out["status"] = out.pop("_status")
    return out
