"""F8b: HTTP route of the ternary diagram with three-liquid regions (backend/three_liquid_diagrams.py, route
POST /motor/termodinamica/diagramas/ternary-three-liquid in backend/routes_engine.py).

The catalog has no ternary with three liquids, so the published region is checked on a test liquid (ternary Margules,
g^E/RT = sum a_ij x_i x_j / T) through the same route:
1. Symmetric a_ij: the triangle is (p, q, q) and permutations with ln(p/q) = (a/T)(p - q) (scalar root).
2. Asymmetric a_ij: equal activities x_i gamma_i written here from the Margules ln gamma, and the package's TP flash
   at a feed inside the triangle.
3. Every branch that stops at a third liquid is attached to the side it stops on; the vapor case is not equilibrium.
4. A real package without three liquids equals the ternary-liquid-liquid route; budget and structured rejections.
Run: python tests/test_three_liquid_route.py (about 1 min).
"""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import warnings

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from backend import multicomponent_diagrams as mc
from backend import three_liquid_diagrams as service
from core import diagramas_equilibrio as dg
from core.termodinamica import three_liquid
from test_multicomponent_diagram_route import BZ, E, TO, W, client, post, ternary_body
from test_three_liquid_ternary import Margules3, match, liquids_of, symmetric_vertex

warnings.filterwarnings('ignore')
IDEAL = {'id': 'mezcla-ideal', 'version': '1'}
LLE = {'id': 'unifac-original-lle-public', 'version': '1'}
REAL_SYSTEM = mc._system
systems = []


def margules(a01, a02, a12):
    """The route's package with its liquid replaced by the analytic one."""
    def system(*args):
        sis, rejected = REAL_SYSTEM(*args)
        if sis is not None:
            sis.liq = Margules3([[0, a01, a02], [a01, 0, a12], [a02, a12, 0]])
            sis.__dict__.pop('_subs', None)
            systems.append(sis)
        return sis, rejected
    return patch.object(mc, '_system', system)


def analytic(a, T=300.0):
    with margules(*a):
        return post('ternary-three-liquid', ternary_body(T=T, cas=(BZ, TO, E), model=IDEAL))


def vertices(t):
    return [np.array([p['composition'][k] for k in '123']) for p in t['phases']]


class Region(unittest.TestCase):
    def test_symmetric_triangle(self):
        a = 2.8 * 300.0
        r = analytic((a, a, a))
        self.assertEqual((r['status'], r['incidences']), ('complete', []))
        t, = r['triangles']
        p = symmetric_vertex(2.8)
        q = (1 - p) / 2
        self.assertLess(match(vertices(t), [np.array(v) for v in ((p, q, q), (q, p, q), (q, q, p))]), 1e-10)
        self.assertEqual(t['certificate']['status'], 'pass')
        # the three two-liquid regions start on its three sides
        self.assertEqual([len(s['branchEnds']) for s in t['sides']], [1, 1, 1])
        ends = [(b['id'], e['side']) for b in r['branches'] for e in b['ends'] if 'triangleId' in e]
        self.assertEqual(sorted(ends), sorted((e['branchId'], e['side']) for s in t['sides'] for e in s['branchEnds']))
        self.assertTrue(all(e['distance'] < 1e-5 for s in t['sides'] for e in s['branchEnds']))

    def test_asymmetric_triangle_activities_and_flash(self):
        a = np.array([3.2, 2.9, 3.0])
        r = analytic(tuple(a * 300.0))
        t, = r['triangles']
        A = np.array([[0, a[0], a[1]], [a[0], 0, a[2]], [a[1], a[2], 0]])
        xs = vertices(t)
        ln_a = [np.log(x) + A @ x - 0.5 * x @ A @ x for x in xs]
        self.assertLess(max(float(np.max(np.abs(v - ln_a[0]))) for v in ln_a[1:]), 1e-9)
        liquids, _ = liquids_of(systems[-1].equilibrio_TP(300.0, 101325.0, np.array([0.3, 0.3, 0.4]) @ np.array(xs)))
        self.assertEqual(len(liquids), 3)
        self.assertLess(match(liquids, xs), 1e-7)

    def test_uncertified_triangle_is_not_equilibrium(self):
        a = 3.6 * 300.0
        region = three_liquid.region

        def hot(sis, T, P, **kw):              # above the L-L-L-V point the three-liquid root still solves
            out = region(sis, T, P, **kw)
            p = symmetric_vertex(a / T)
            q = (1 - p) / 2
            tri = three_liquid.triangle(sis, T, P, *[np.array(v) for v in ((p, q, q), (q, p, q), (q, q, p))])
            self.assertEqual(tri['certificate']['estado'], 'no_cumple')
            out['uncertified'] = [dict(tri, origin='tp_flash')]
            return out
        with patch.object(three_liquid, 'region', hot):
            r = analytic((a, a, a), T=345.0)
        self.assertEqual(r['triangles'], [])
        u, = r['uncertifiedTriangles']
        self.assertEqual(u['certificate']['status'], 'fail')
        self.assertEqual(u['certificate']['stability']['competitor']['kind'], 'vapor')


class RealPackage(unittest.TestCase):
    def test_equals_the_two_liquid_route_without_a_region(self):
        body = ternary_body(T=298.15, cas=(W, BZ, TO), model=LLE)
        with patch.dict(dg.PERFILES['exploratoria'], limiteSegundos=3600):     # the comparison must not depend on load
            a, b = post('ternary-three-liquid', body), post('ternary-liquid-liquid', body)
        self.assertEqual((a['triangles'], a['uncertifiedTriangles']), ([], []))
        for k in ('status', 'branches', 'tieLines', 'specialPoints', 'incidences'):
            self.assertEqual(a[k], b[k])
        self.assertNotEqual(a['identity']['querySignature'], b['identity']['querySignature'])

    def test_budget(self):
        with patch.dict(dg.PERFILES['exploratoria'], limiteEvaluaciones=150):
            r = post('ternary-three-liquid', ternary_body(T=298.15, cas=(W, BZ, TO), model=LLE))
        self.assertEqual(r['status'], 'partial')
        self.assertIn('budget', [i['kind'] for i in r['incidences']])

    def test_budget_spent_in_the_region_search_says_so(self):
        """The two-liquid diagram is complete (1672 evaluations) and the region search is not."""
        with patch.dict(dg.PERFILES['exploratoria'], limiteEvaluaciones=1732, limiteSegundos=3600):
            r = post('ternary-three-liquid', ternary_body(T=298.15, cas=(W, BZ, TO), model=LLE))
        self.assertEqual(r['status'], 'partial')
        self.assertEqual([i['id'] for i in r['incidences']], ['lll-i002'])
        self.assertIn('a three-liquid region may be missing', r['incidences'][0]['action'])

    def test_rejections_and_capabilities(self):
        good = ternary_body(cas=(BZ, TO, E), model=IDEAL)
        for change, status, path in (
                ({'components': good['components'][:2]}, 'unsupported', 'components'), ({'revision': 2}, 'invalid', 'revision'),
                ({'extra': 1}, 'invalid', 'extra'), ({'model': {'id': 'x', 'version': '1'}}, 'unsupported', 'model'),
                ({'condition': {'T': {'valor': 900, 'unidad': 'K'}, 'P': {'valor': 1, 'unidad': 'bar'}}}, 'unsupported', 'condition.T'),
                ({'condition': {'T': {'valor': None, 'unidad': 'K'}, 'P': {'valor': 1, 'unidad': 'bar'}}}, 'incomplete', 'condition.T.valor'),
                ({'expectedModelFingerprint': 'x'}, 'invalid', 'expectedModelFingerprint')):
            r = post('ternary-three-liquid', {**good, **change})
            self.assertEqual((r['status'], r['operation']), (status, 'ternary_three_liquid'))
            self.assertIn(path, [d['path'] for d in r['diagnostics']])
            self.assertNotIn('triangles', r)
        c = client.get('/motor/termodinamica/diagramas/multicomponent/capabilities').json()
        self.assertIn('ternary_three_liquid', [o['id'] for o in c['operations']])

    def test_malformed_bodies_are_structured_rejections(self):
        """Values that JSON admits and the reader once echoed or converted without a guard (HTTP 500)."""
        nan, big, lone = float('nan'), 10 ** 400, '\ud800'
        good = ternary_body(cas=(BZ, TO, E), model=IDEAL)
        quantity = lambda T: {'condition': {'T': T, 'P': {'valor': 1, 'unidad': 'bar'}}}
        component = lambda c: {'components': [c, *good['components'][1:]]}
        cases = [(component({'id': 1, 'identidadQuimica': 'x'}), 'components.0.identidadQuimica.cas'),
                 (component({'id': 1, 'identidadQuimica': ['a']}), 'components.0.identidadQuimica.cas'),
                 *((quantity({'valor': v, 'unidad': u}), 'condition.T.valor') for v, u in ((big, 'K'), (nan, 'K'), (1e308 * 10, 'K'))),
                 *((quantity({'valor': 300, 'unidad': u}), 'condition.T.unidad') for u in ([], {}, lone)),
                 (quantity({'valor': 300, 'unidad': 'K', lone: 1}), 'condition.T'),
                 *(({'resolution': v}, 'resolution') for v in ([], {}, lone)),
                 *(({'model': {'id': v, 'version': '1'}}, 'model') for v in (nan, float('inf'), lone, [], 'x' + lone)),
                 *(({'model': {'id': IDEAL['id'], 'version': v}}, 'model') for v in (nan, float('-inf'), lone, {}, big)),
                 ({'requestId': lone}, 'requestId'), ({lone: 1}, '\\ud800'),
                 ({'expectedModelFingerprint': lone}, 'expectedModelFingerprint'), ({'pureData': {lone: 1}}, 'pureData/\\ud800')]
        for operation in ('ternary-three-liquid', 'ternary-liquid-liquid'):
            for change, path in cases:
                answer = client._request('POST', '/motor/termodinamica/diagramas/' + operation, content=json.dumps({**good, **change}),
                                     headers={'Content-Type': 'application/json'})
                self.assertEqual(answer.status_code, 200, (operation, path))
                r = answer.json()
                self.assertIn(r['status'], ('invalid', 'unsupported'), (operation, path))
                self.assertIn(path, [d['path'] for d in r['diagnostics']], (operation, change.keys()))


if __name__ == '__main__':
    unittest.main()
