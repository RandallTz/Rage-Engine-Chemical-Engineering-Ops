"""F8: HTTP route of the binary solid-liquid diagrams (backend/sle_diagrams.py, routes in backend/api_modelo.py:
GET /modelo/sle-diagrams/capabilities, POST /modelo/sle-diagrams).

The route adds no physics, so its numbers are compared with the core operation and with references that use neither:
1. Every published point equals SolidLiquidSystem.liquidus_curve (ideal, UNIFAC original and Dortmund).
2. Ideal system: the liquidus and eutectic against the closed form of ideal solubility, written here.
3. Benzene + cyclohexane: UNIFAC Dortmund eutectic against Tsuji et al. 2007 (0.2709, 232.11 K).
4. Gaps: a Margules liquid with a liquid-liquid gap, a polymorph limit above the eutectic, an exhausted budget and a
   liquid model range that ends inside the diagram. Rejected points carry their cause and are never published.
5. Structured rejections (HTTP 200, code, status and path), missing species data, units and strict JSON.
Run: python tests/test_sle_diagram_route.py (about 20 s).
"""
import asyncio
import dataclasses
import json
import math
import re
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import httpx
import numpy as np
from fastapi import FastAPI
from scipy.optimize import brentq

from backend import sle_diagrams as service
from backend.api_modelo import router
from core import mezclas as mz
from core.termodinamica import solid_data as sd
from core.termodinamica.solid_liquid import SolidLiquidSystem
from test_solid_liquid_reliability import Bumps, Margules2

R = mz.R
BZ, CY, TOL, ETOH = "71-43-2", "110-82-7", "108-88-3", "64-17-5"
app = FastAPI()
app.include_router(router)


def call(method, path, body=None):
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            return await c.request(method, path, timeout=600, headers={"Content-Type": "application/json"},
                                   content=None if body is None else json.dumps(body))       # ASCII: keeps \\ud800
    r = asyncio.run(run())
    assert r.status_code == 200, r.text

    def reject(constant):
        raise ValueError(constant)
    return json.loads(r.text, parse_constant=reject)


def req(model="ideal-solution", cas=(BZ, CY), points=9, P=(101325.0, "Pa"), unit="K", **extra):
    return {"revision": 1, "requestId": "t", "operation": "binary_liquidus", "liquidModel": {"id": model, "version": "1"},
            "components": [{"id": k + 1, "identidadQuimica": {"cas": c}} for k, c in enumerate(cas)],
            "condition": {"P": {"valor": P[0], "unidad": P[1]}}, "temperatureUnit": unit, "points": points, **extra}


def post(body):
    return call("POST", "/modelo/sle-diagrams", body)


def with_system(liquid, solids=None):
    """The service on a test-owned liquid model and solid records."""
    return mock.patch.object(service, "build_system", lambda model, cas: SolidLiquidSystem(cas, liquid, solids))


class Regular:
    """Regular solution g^E = W x1 x2 with upper critical temperature Tc = W/(2R): ln gamma_i = (2 Tc/T) (1 - x_i)^2."""
    def __init__(self, Tc):
        self.Tc = Tc

    def lngamma(self, T, x):
        return np.array([2 * self.Tc / T * x[1] ** 2, 2 * self.Tc / T * x[0] ** 2])


def dg_RT(s, T):
    """Closed form dh (1 - T/Tm) - dcp [Tm - T - T ln(Tm/T)] over RT (dv = 0), written independently."""
    return (s.dh_m * (1 - T / s.T_m) - s.dcp * (s.T_m - T - T * math.log(s.T_m / T))) / (R * T)


class EqualsCore(unittest.TestCase):
    def compare(self, model, cas=(BZ, CY)):
        out = post(req(model, cas))
        self.assertEqual(out["status"], "ok", out["diagnostics"])
        ref = service.build_system(model, list(cas)).liquidus_curve(101325.0, 9)
        self.assertEqual(out["eutectic"]["T"], ref["eutectic"]["T"])
        self.assertEqual(out["eutectic"]["liquid"], {"1": ref["eutectic"]["x"][0], "2": ref["eutectic"]["x"][1]})
        for i, (b, rb) in enumerate(zip(out["branches"], ref["branches"])):
            self.assertEqual((b["componentId"], b["rejected"], b["breaks"], len(b["points"])), (i + 1, [], [], 9))
            for p, rp in zip(b["points"], rb["points"]):
                self.assertEqual((p["T"], p["liquid"]["1"], p["liquid"]["2"]), (rp["T"], rp["x"][0], rp["x"][1]))
                self.assertEqual(p["latentHeat"][str(i + 1)], rp["latent_heat"][cas[i]])
                self.assertEqual(p["certificate"]["tmSolid"],
                                 {str(k + 1): None if rp["tm_solid"][c] in (None, math.inf) else rp["tm_solid"][c]
                                  for k, c in enumerate(cas)})
        return out

    def test_ideal_equals_core_and_closed_form(self):
        out = self.compare("ideal-solution")
        for i, cas in enumerate((BZ, CY)):
            for p in out["branches"][i]["points"]:
                self.assertAlmostEqual(math.log(p["liquid"][str(i + 1)]), -dg_RT(sd.REGISTRY[cas], p["T"]), delta=1e-10)
        Te = out["eutectic"]["T"]
        self.assertAlmostEqual(sum(math.exp(-dg_RT(sd.REGISTRY[c], Te)) for c in (BZ, CY)), 1.0, delta=1e-10)

    def test_unifac_equals_core_and_published_eutectic(self):
        self.compare("unifac-original")
        out = self.compare("unifac-dortmund")
        self.assertAlmostEqual(out["eutectic"]["T"], 232.11, delta=2.0)               # Tsuji et al. 2007
        self.assertAlmostEqual(out["eutectic"]["liquid"]["1"], 0.2709, delta=0.03)

    def test_component_order_only_mirrors(self):
        a, b = self.compare("unifac-dortmund"), self.compare("unifac-dortmund", (CY, BZ))
        self.assertAlmostEqual(a["eutectic"]["T"], b["eutectic"]["T"], delta=1e-8)
        self.assertAlmostEqual(a["eutectic"]["liquid"]["1"], b["eutectic"]["liquid"]["2"], delta=1e-9)

    def test_melting_points_sources_and_regions(self):
        out = post(req("unifac-dortmund"))
        for s, b, cas in zip(out["solids"], out["branches"], (BZ, CY)):
            rec = sd.REGISTRY[cas]
            self.assertEqual(s["meltingPoint"]["T"], rec.T_m)
            self.assertEqual((b["points"][0]["T"], b["points"][0]["liquid"][str(b["componentId"])]), (rec.T_m, 1.0))
            self.assertEqual(s["sources"], rec.sources)
            self.assertTrue(s["sources"]["T_m, dh_m"])
            self.assertEqual((s["lowerLimit"]["T"], s["lowerLimit"]["kind"]), (rec.T_min, "solid_record"))
        self.assertEqual([r["id"] for r in out["regions"]], ["liquid", "solid-0-liquid", "solid-1-liquid", "solid-solid"])
        # each label against the core directly: which phases exist at (T, x)
        sle, P = service.build_system("unifac-dortmund", [BZ, CY]), 101325.0
        for r in out["regions"]:
            T, x = r["anchor"]["T"], r["anchor"]["x"]
            s0, s1 = sle.solubility(0, T, P), sle.solubility(1, T, P)
            inside = {"liquid": 1 - s1 < x < s0, "solid-0-liquid": 1 - s1 < s0 < x, "solid-1-liquid": x < 1 - s1 < s0,
                      "solid-solid": s0 < 1 - s1}[r["id"]]
            self.assertTrue(inside, r)

    def test_units(self):
        k, c, f = (post(req(points=3, unit=u)) for u in ("K", "degC", "degF"))
        for a, b, d in zip(k["branches"][0]["points"], c["branches"][0]["points"], f["branches"][0]["points"]):
            self.assertEqual((a["T"], a["TDisplay"]), (b["T"], a["T"]))
            self.assertAlmostEqual(b["TDisplay"], a["T"] - 273.15, delta=1e-10)
            self.assertAlmostEqual(d["TDisplay"], (a["T"] - 273.15) * 1.8 + 32, delta=1e-10)
        self.assertAlmostEqual(post(req(points=2, P=(1.0, "atm")))["condition"]["P"], 101325.0, delta=1e-6)
        self.assertAlmostEqual(post(req(points=2, P=(0.2, "MPa")))["condition"]["P"], 2e5, delta=1e-6)


class Gaps(unittest.TestCase):
    def check(self, out, points):
        for b in out["branches"]:
            idx = sorted([p["index"] for p in b["points"]] + [r["index"] for r in b["rejected"]])
            self.assertEqual(idx, list(range(points)))
            self.assertTrue(all(p["certificate"]["status"] == "pass" for p in b["points"]))
            self.assertTrue(all(r["cause"] and r["message"] for r in b["rejected"]))
        return {r["cause"] for b in out["branches"] for r in b["rejected"]}

    def test_liquid_liquid_gap(self):
        """Margules A = 2.5: each liquidus jumps across the closed-form binodal x' = 0.1447941 (F9-R11). The points on
        both sides certify, so the jump must be published as a break and no liquid inside the gap may appear."""
        with with_system(Margules2(2.5)):
            out = post(req(points=21))
        self.check(out, 21)
        self.assertEqual(out["status"], "partial")
        self.assertIn("SLE_DIAG_BREAK", [d["code"] for d in out["diagnostics"]])
        jumps = 0
        for b in out["branches"]:
            key, by_index = str(b["componentId"]), {p["index"]: p for p in b["points"]}
            self.assertFalse(any(0.14480 < p["liquid"]["1"] < 0.85520 for p in b["points"]))
            for k in range(20):
                if k in by_index and k + 1 in by_index:
                    a, c = by_index[k]["liquid"][key], by_index[k + 1]["liquid"][key]
                    crosses = c < 0.14480 and a > 0.85520
                    jumps += crosses
                    self.assertEqual(crosses, k in [x["after"] for x in b["breaks"]], (key, k, a, c))
        self.assertGreaterEqual(jumps, 1)

    def test_no_break_without_a_gap(self):
        """Margules A = 1.9 (below the critical value 2): steep but continuous liquidus, no break."""
        with with_system(Margules2(1.9)):
            out = post(req(points=21))
        self.assertEqual([b["breaks"] for b in out["branches"]], [[], []])

    # Regular solution: the liquidus of benzene meets the gap only if it passes below the critical point (x = 1/2, Tc),
    # that is, if ln(1/2) + 1/2 + dg_RT(Tc) < 0. The limit is a root of the closed form above, not an Engine number.
    def touching(self):
        return brentq(lambda T: math.log(0.5) + 0.5 + dg_RT(sd.REGISTRY[BZ], T), 240.0, 278.0, xtol=1e-12)

    def test_submerged_gap_is_not_a_break(self):
        """A gap wholly below the liquidus: ln a_i is not monotonic at the colder point, but nothing jumps (review F1)."""
        limit = self.touching()
        self.assertGreater(limit, 266.5)
        for Tc, n in ((258.0, 2), (262.0, 5), (266.0, 25), (limit - 0.02, 25)):
            with with_system(Regular(Tc)):
                out = post(req(points=n))
            self.assertEqual((out["status"], [b["breaks"] for b in out["branches"]]), ("ok", [[], []]), (Tc, n))

    def test_jump_is_located_at_the_monotectic(self):
        """Just above the limit there is one break, and its two points enclose the closed-form three-phase temperature:
        the binodal ln(x/(1-x)) = (2 Tc/T)(2x - 1) meets the solid condition of benzene."""
        limit = self.touching()
        for Tc, n in ((limit + 0.05, 9), (267.0, 25), (285.0, 2), (285.0, 25)):
            def solid(T):
                f = lambda x: math.log(x / (1 - x)) - 2 * Tc / T * (2 * x - 1)
                x = brentq(f, 0.5 + 1e-6, 1 - 1e-12, xtol=1e-15)
                return math.log(x) + 2 * Tc / T * (1 - x) ** 2 + dg_RT(sd.REGISTRY[BZ], T)
            T3 = brentq(solid, 255.0, min(Tc, 278.0) - 1e-4, xtol=1e-10)
            with with_system(Regular(Tc)):
                out = post(req(points=n))
            b0, b1 = out["branches"]
            self.assertEqual((len(b0["breaks"]), b1["breaks"], b0["rejected"]), (1, [], []), (Tc, n))
            x, by_index = b0["breaks"][0], {p["index"]: p["T"] for p in b0["points"]}
            self.assertEqual(x["cause"], "liquid_liquid_gap")
            self.assertTrue(by_index[x["after"]] > T3 > by_index[x["after"] + 1])
            self.assertAlmostEqual(float(re.search(r"at ([\d.]+) K", x["message"])[1]), T3, delta=2e-3)

    def test_two_jumps_in_one_interval_are_both_named(self):
        with with_system(Bumps((0.75, 0.08, 300.0), (0.35, 0.08, 280.0))):
            fine, coarse = (post(req(points=n))["branches"][0]["breaks"] for n in (25, 2))
        found = lambda breaks: [float(t) for x in breaks for t in re.findall(r"at ([\d.]+) K", x["message"])]
        self.assertEqual((len(fine), len(coarse), len(found(coarse))), (2, 1, 2), (fine, coarse))
        for a, b in zip(found(fine), found(coarse)):                   # the same jumps, whatever the grid
            self.assertAlmostEqual(a, b, delta=2e-3)
        self.assertIn("jumps across 2 liquid-liquid gaps", coarse[0]["message"])

    def test_undecided_continuity_is_not_joined(self):
        with with_system(Regular(267.0)), mock.patch.object(service._Tracer, "between", side_effect=ValueError("probe")):
            out = post(req(points=9))
        self.assertEqual([x["cause"] for x in out["branches"][0]["breaks"]], ["continuity_not_verified"])

    def test_polymorph_limit_above_the_eutectic(self):
        """Cyclohexane record ending at 240 K (ideal eutectic 214.4 K): no eutectic is invented below the limit."""
        solids = {BZ: sd.REGISTRY[BZ], CY: dataclasses.replace(sd.REGISTRY[CY], T_min=240.0)}
        with with_system(mz.LiquidoIdeal(2), solids):
            out = post(req(points=17))
        causes = self.check(out, 17)
        self.assertIsNone(out["eutectic"])
        self.assertEqual(out["solids"][1]["lowerLimit"]["T"], 240.0)
        self.assertEqual(causes, {"other_solid_not_checked"})
        self.assertTrue(all(p["T"] >= 240.0 for b in out["branches"] for p in b["points"]))

    def test_metastable_extension_is_rejected(self):
        """Both records valid but the eutectic withheld: beyond the crossing the liquid is metastable."""
        boom = mock.patch.object(SolidLiquidSystem, "eutectic", side_effect=mz.FueraDeAlcance("x", "withheld", cause="test"))
        with boom:
            out = post(req(points=17))
        self.assertEqual(out["eutecticRejection"]["cause"], "test")
        self.assertIn("metastable_other_solid", self.check(out, 17))
        self.assertTrue(all(p["T"] > 214.42 for b in out["branches"] for p in b["points"]))

    def test_activity_range_ends_inside_the_diagram(self):
        liquid = mz.LiquidoIdeal(2)
        liquid.rango_T = (230.0, 270.0)
        with with_system(liquid):
            out = post(req(points=5))
        self.assertEqual([s["upperLimit"]["kind"] for s in out["solids"]], ["activity_model"] * 2)
        self.assertEqual([s["lowerLimit"]["kind"] for s in out["solids"]], ["activity_model"] * 2)
        self.assertIsNone(out["eutectic"])
        for b in out["branches"]:
            self.assertEqual(b["points"][0]["T"], 270.0)
            self.assertLess(b["points"][0]["liquid"][str(b["componentId"])], 1.0)

    def test_exhausted_budget(self):
        with mock.patch.object(service, "BUDGET_SECONDS", -1.0):
            out = post(req(points=4))
        self.assertEqual(out["status"], "no_points")
        self.assertEqual(self.check(out, 4), {"budget_exhausted"})
        self.assertEqual(out["eutecticRejection"]["cause"], "budget_exhausted")


class Protocol(unittest.TestCase):
    def test_capabilities(self):
        cap = call("GET", "/modelo/sle-diagrams/capabilities")
        self.assertEqual([m["id"] for m in cap["liquidModels"]], list(service.MODELS))
        self.assertEqual({s["cas"] for s in cap["solids"]}, set(sd.REGISTRY))

    def test_missing_species_data(self):
        out = post(req(cas=(BZ, ETOH)))
        self.assertEqual((out["status"], out["branches"], out["eutectic"]), ("unsupported", [], None))
        d, = out["diagnostics"]
        self.assertEqual((d["code"], d["path"], d["componentIds"]), ("SLE_DIAG_NO_SOLID_DATA", "components.1", [2]))
        self.assertIn(ETOH, d["message"])
        self.assertEqual(len(post(req(cas=(TOL, ETOH)))["diagnostics"]), 2)

    def test_missing_liquid_groups(self):
        fake = "1234-56-6"                          # valid check digit, no registered substance
        record = dataclasses.replace(sd.REGISTRY[CY], cas=fake)
        with mock.patch.dict(sd.REGISTRY, {fake: record}):
            out = post(req("unifac-original", (BZ, fake)))
        self.assertEqual((out["status"], out["diagnostics"][0]["code"], out["diagnostics"][0]["componentIds"]),
                         ("unsupported", "SLE_DIAG_NO_LIQUID_DATA", [2]))

    def test_no_melting_point_at_this_pressure(self):
        solids = {BZ: dataclasses.replace(sd.REGISTRY[BZ], dv=-1e-5), CY: sd.REGISTRY[CY]}
        with with_system(mz.LiquidoIdeal(2), solids):
            out = post(req(P=(1e5, "bar")))
        self.assertEqual((out["status"], out["diagnostics"][0]["code"], out["diagnostics"][0]["path"]),
                         ("unsupported", "SLE_DIAG_OUT_OF_DOMAIN", "condition.P"))

    def test_rejections_are_responses_with_paths(self):
        base = req()
        P = lambda v, u="Pa": {"condition": {"P": {"valor": v, "unidad": u}}}
        cases = [({"extra": 1}, "invalid", "extra"), ({"revision": 2}, "invalid", "revision"), ({"revision": True}, "invalid", "revision"),
                 ({"requestId": ""}, "invalid", "requestId"), ({"requestId": "\ud800"}, "invalid", "requestId"),
                 ({"\udfff": 1}, "invalid", "\\udfff"), ({"operation": "ternary"}, "invalid", "operation"),
                 ({"liquidModel": {"id": "nrtl", "version": "1"}}, "unsupported", "liquidModel"),
                 ({"liquidModel": {"id": "ideal-solution"}}, "invalid", "liquidModel"),
                 (P(None), "incomplete", "condition.P.valor"), (P(-1.0), "invalid", "condition.P.valor"), (P(0), "invalid", "condition.P.valor"),
                 (P(True), "invalid", "condition.P.valor"), (P(10 ** 400), "invalid", "condition.P.valor"),
                 (P(1.0, "K"), "invalid", "condition.P.unidad"), ({"condition": {}}, "invalid", "condition"),
                 ({"temperatureUnit": "F"}, "invalid", "temperatureUnit"), ({"points": 1}, "invalid", "points"),
                 ({"points": 61}, "invalid", "points"), ({"points": 5.0}, "invalid", "points"),
                 ({"components": base["components"][:1]}, "unsupported", "components"), ({"components": 3}, "invalid", "components"),
                 ({"components": req(cas=(BZ, BZ))["components"]}, "invalid", "components"),
                 ({"components": req(cas=(BZ, "71-43-3"))["components"]}, "invalid", "components.1.identidadQuimica.cas"),
                 ({"components": req(cas=(BZ, CY + "\n"))["components"]}, "invalid", "components.1.identidadQuimica.cas"),
                 ({"components": req(cas=("\u0667\u0661-43-2", CY))["components"]}, "invalid", "components.0.identidadQuimica.cas")]
        for change, status, path in cases:
            out = post({**base, **change})
            self.assertEqual((out["status"], out["branches"], out["eutectic"]), (status, [], None), change if path != "condition.P.valor" else path)
            self.assertIn((status, path), [(d["status"], d["path"]) for d in out["diagnostics"]])
        for k in base:
            out = post({a: b for a, b in base.items() if a != k})
            self.assertEqual(out["status"], "incomplete", k)
            self.assertEqual([d["path"] for d in out["diagnostics"]], [k])
        self.assertEqual(post([1])["status"], "invalid")


if __name__ == "__main__":
    unittest.main(verbosity=2)
