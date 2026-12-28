"""F8b: HTTP route of the liquid-vapour branches by arc length (backend/lv_branch_diagrams.py, routes in
backend/api_modelo.py: GET /modelo/lv-branches/capabilities, POST /modelo/lv-branches).

The route adds no physics, so its numbers are compared with the core trace and with references reached another way:
1. UNIFAC ethanol-water T-xy and P-xy: every point equals lv_continuation.trace; the azeotrope equals the x = y solver.
2. UNIFAC water-1-butanol: unstable stretch in its own segment, boundaries at the L-L-V temperature of the binary
   diagram's three-phase solver, and no azeotrope claimed on the unstable stretch.
3. Ternary envelope: equal to the core, and the package's TP flash changes phase set across the published pressures.
4. The open finding F8b-V1, on prescribed T(x) curves: an extremum next to a pure end is published as a bracket that
   contains it, and the round-off sign changes of a flat branch are published as below the solver's resolution.
5. Domain limits, budget, structured rejections with their path, display units, strict JSON.
Run: python tests/test_lv_branch_route.py (about 40 s).
"""
import asyncio
import copy
import json
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import warnings

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx
from fastapi import FastAPI

from backend import lv_branch_diagrams as service
from backend.api_modelo import router
from core import coexistencia_ll as ll
from core import coexistencia_lv as co
from core import mezclas as mz
from core.termodinamica import lv_continuation as lc

warnings.filterwarnings('ignore')
E, W, BU, AC, ME, BZ = '64-17-5', '7732-18-5', '71-36-3', '67-64-1', '67-56-1', '71-43-2'
UNIFAC, P_ATM = 'unifac-original-public', 101325.0
app = FastAPI()
app.include_router(router)


def call(method, path, body=None):
    async def run():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as c:
            return await c.request(method, path, content=json.dumps(body), timeout=600,
                                   headers={'Content-Type': 'application/json'})
    r = asyncio.run(run())
    assert r.status_code == 200, r.text
    return json.loads(r.text, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))   # strict JSON


def post(body):
    return call('POST', '/modelo/lv-branches', body)


def request(op, cas, model=UNIFAC, **kw):
    return {'revision': 1, 'requestId': 't', 'operation': op, 'model': {'id': model, 'version': '1'},
            'components': [{'id': k + 1, 'identidadQuimica': {'cas': c}} for k, c in enumerate(cas)],
            'displayUnits': {'T': 'degC', 'P': 'bar'}, **kw}


def isobaric(cas, P=P_ATM, **kw):
    return request('isobaric', cas, condition={'P': {'valor': P, 'unidad': 'Pa'}}, **kw)


def marks(r, kind):
    return [m for m in r['marks'] if m['kind'] == kind]


def by_id(r):
    return {p['id']: p for b in r['branches'] for p in b['points']}


class Structure:
    def consistent(self, r):
        """What the reader relies on: ordered points, segments that partition them, marks on existing points."""
        for b in r['branches']:
            ids = [p['id'] for p in b['points']]
            self.assertEqual([i for g in b['segments'] for i in g['pointIds']], ids)
            self.assertTrue(all(x['s'] < y['s'] for x, y in zip(b['points'], b['points'][1:])))
            points = {p['id']: p for p in b['points']}
            for g in b['segments']:
                self.assertEqual({points[i]['certificate']['state'] for i in g['pointIds']}, {g['state']})
            self.assertTrue(all(x['state'] != y['state'] for x, y in zip(b['segments'], b['segments'][1:])))
        points = by_id(r)
        for m in r['marks']:
            self.assertTrue(all(i in points for i in m['pointIds']))

    def equals_core(self, branch, r, ids):
        core = {p['s']: p for p in r['points'] if p['origin'] != 'turning_point_bracket'}
        published = {p['s']: p for p in branch['points'] if p['origin'] != 'stability_boundary'}
        self.assertEqual(set(core), set(published))
        for s, p in published.items():
            self.assertEqual((p['T'], p['P']), (core[s]['T'], core[s]['P']))
            self.assertEqual([p['liquid'][str(i)] for i in ids], core[s]['x'])
            self.assertEqual([p['vapor'][str(i)] for i in ids], core[s]['y'])
            self.assertEqual(p['certificate']['state'], core[s]['certificate']['state'])


class Binary(Structure, unittest.TestCase):
    def test_ethanol_water_azeotrope(self):
        sis = mz.Sistema(UNIFAC, [E, W])
        r = post(isobaric([E, W]))
        self.assertEqual(r['status'], 'complete')
        self.consistent(r)
        self.equals_core(r['branches'][0], lc.trace(sis, 'isobaric', P_ATM), (1, 2))
        self.assertEqual([m['componentId'] for m in marks(r, 'pure_end')], [1, 2])
        az, = marks(r, 'azeotrope')
        self.assertTrue(az['turningPoint']['located'])
        T_az, x_az = co.resolver_azeotropo(sis, 'Txy', P_ATM, (351.3, 0.894))
        p = by_id(r)[az['pointIds'][0]]
        self.assertLess(abs(p['T'] - T_az), 1e-8)
        self.assertLess(abs(p['liquid']['1'] - x_az), 1e-6)
        self.assertEqual(r['identity']['modelFingerprint'], sis.huella())

    def test_isothermal_and_units(self):
        body = request('isothermal', [E, W], condition={'T': {'valor': 76.85, 'unidad': 'degC'}})
        r = post(body)
        self.equals_core(r['branches'][0], lc.trace(mz.Sistema(UNIFAC, [E, W]), 'isothermal', 76.85 + 273.15), (1, 2))
        az, = marks(r, 'azeotrope')
        self.assertEqual((az['turningPoint']['variable'], az['turningPoint']['extremum']), ('pressure', 'maximum'))
        for p in r['branches'][0]['points']:
            self.assertAlmostEqual(p['display']['T'], p['T'] - 273.15, delta=1e-10)
            self.assertAlmostEqual(p['display']['P'], p['P'] / 1e5, delta=1e-12)
        self.assertAlmostEqual(r['condition']['fixed']['display'], 76.85, delta=1e-10)
        body['displayUnits'] = {'T': 'degF', 'P': 'kPa'}
        f = post(body)['branches'][0]['points'][0]['display']
        self.assertAlmostEqual(f['T'], 76.85 * 1.8 + 32, delta=1e-9)

    def test_unstable_stretch_is_its_own_segment(self):
        sis = mz.Sistema(UNIFAC, [W, BU])
        r = post(isobaric([W, BU]))
        self.consistent(r)
        self.assertEqual([g['state'] for g in r['branches'][0]['segments']], ['certified', 'unstable', 'certified'])
        self.assertEqual(marks(r, 'azeotrope'), [])            # x = y on the unstable stretch is not an azeotrope
        self.assertEqual(len(marks(r, 'turning_point')), 3)
        edges = marks(r, 'stability_boundary')
        self.assertEqual(len(edges), 2)
        points = by_id(r)
        good = [points[m['pointIds'][0]] for m in edges]
        xb, xa = (g['liquid']['1'] for g in good)
        q, *_ = ll.three_phase_point(sis, 'Txy', P_ATM, ll.q_of('Txy', good[0]['T'], P_ATM), xb, xa, good[0]['vapor']['1'])
        T3 = ll.TP('Txy', P_ATM, q)[0]
        for m, g in zip(edges, good):
            self.assertLess(abs(g['T'] - T3), 1e-5)
            self.assertEqual(m['stabilityBoundary']['competitor']['kind'], 'liquid')
            self.assertEqual(points[m['pointIds'][1]]['certificate']['state'], 'unstable')

    def test_slice_without_one_pure_end(self):
        # at 700 Pa water saturates inside the package domain and ethanol does not: traced from water only
        r = post(isobaric([E, W], P=700.0))
        self.consistent(r)
        self.assertEqual(r['status'], 'partial')
        self.assertEqual([f['cause'] for f in r['failures']], ['no_start'])
        self.assertEqual(len(marks(r, 'domain_limit')), 1)
        self.assertEqual([m['componentId'] for m in marks(r, 'pure_end')], [2])


    def test_saturation_pressures_outside_the_domain_are_named(self):
        # 430 K is inside the temperature domain; both pure saturation pressures exceed 500 kPa
        r = post(request('isothermal', [E, W], condition={'T': {'valor': 430.0, 'unidad': 'K'}}))
        self.consistent(r)
        self.assertEqual((r['status'], [f['cause'] for f in r['failures']]), ('no_branch', ['no_start'] * 2))
        sis = mz.Sistema(UNIFAC, [E, W])
        for i, f in enumerate(r['failures']):
            P = sis.P_saturacion(430.0, i)
            self.assertGreater(P, mz.P_MAX)
            self.assertIn(f'at T = 430 K is {P:.6g} Pa, outside the package pressure domain [100, 500000] Pa', f['message'])


class Envelope(Structure, unittest.TestCase):
    def test_ternary_against_core_and_flash(self):
        cas, z = [AC, ME, W], np.array([0.3, 0.3, 0.4])
        r = post(request('envelope', cas, composition={'1': 0.3, '2': 0.3, '3': 0.4},
                         startTemperature={'valor': 330.0, 'unidad': 'K'}))
        self.assertEqual(r['status'], 'complete')
        self.consistent(r)
        sis = mz.Sistema(UNIFAC, cas)
        self.assertEqual([b['kind'] for b in r['branches']], ['bubble', 'dew'])
        for b in r['branches']:
            self.equals_core(b, lc.trace(sis, b['kind'], z=z, start=330.0), (1, 2, 3))
            p = b['points'][len(b['points']) // 2]
            sets = [sorted(f.tipo for f in sis.equilibrio_TP(p['T'], p['P'] * k, z).fases) for k in (1 + 1e-4, 1 - 1e-4)]
            both = ['liquido', 'vapor']
            self.assertEqual(sets, [['liquido'], both] if b['kind'] == 'bubble' else [both, ['vapor']])
        self.assertEqual([m['kind'] for m in r['marks']], ['start', 'domain_limit'] * 2)

    def test_budget_is_published(self):
        with patch.dict(service.BUDGET, pointsPerBranch=5):
            r = post(request('envelope', [E, W], composition={'1': 0.5, '2': 0.5}))
        self.assertEqual(r['status'], 'partial')
        self.assertEqual([b['end']['kind'] for b in r['branches']], ['budget', 'budget'])
        self.assertEqual([len(b['points']) for b in r['branches']], [5, 5])
        self.assertEqual(len(marks(r, 'interruption')), 2)
        with patch.dict(service.BUDGET, seconds=0.0):
            r = post(request('envelope', [E, W], composition={'1': 0.5, '2': 0.5}))
        self.assertEqual((r['status'], r['branches']), ('no_branch', []))
        self.assertEqual({f['cause'] for f in r['failures']}, {'budget_exhausted'})


class Prescribed:
    """ln K from a prescribed T(x) curve (algorithm-only adapter of the F3 review): y = x exp(...) with sum K x = 1
    exactly at T = curve(x_0)."""
    esp, cas, T_rango = [0, 1], ['a', 'b'], (300.0, 400.0)

    def __init__(self, curve):
        self.curve = curve

    def dominio(self, T, P):
        if not 300 <= T <= 400:
            raise mz.FueraDeAlcance('domain')

    def T_saturacion(self, P, i):
        return self.curve(1.0 if i == 0 else 0.0)

    def lv_ln_k(self, T, P, x, idx):
        d = (T - self.curve(x[0])) / 10
        r = 0.2 if abs(x[1]) < 1e-14 else math.expm1(0.2 * x[1]) / x[1]
        return np.array([d + 0.2 * x[1], d + math.log(1 - x[0] * r)])


class LocatedOrNot(Structure, unittest.TestCase):
    def publish(self, curve):
        good = {'state': 'certified', 'residuals': [], 'stability': {'state': 'stable', 'tmMinimum': 0.0,
                                                                     'tolerance': 1e-9, 'trials': 1}}
        q = {'op': 'isobaric', 'ids': [1, 2], 'cas': ['a', 'b'], 'model': {'id': 'm', 'version': '1'}, 'fixed': P_ATM,
             'z': None, 'start': None, 'fingerprint': 'f', 'display': {'T': 'K', 'P': 'Pa'}}
        with patch.object(lc, 'certify', return_value=good):
            r = service.publish(Prescribed(curve), q, 't')
        self.consistent(r)
        return r

    def test_extremum_next_to_a_pure_end(self):
        seen = set()
        for x0 in (1e-2, 1e-3, 1e-4):
            r = self.publish(lambda x: 350 + 20 * (x - x0) ** 2)
            m, = marks(r, 'azeotrope') + marks(r, 'turning_point')
            t = m['turningPoint']
            seen.add(t['status'])
            xs = [by_id(r)[i]['liquid']['1'] for i in m['pointIds']]
            if t['located']:
                self.assertLess(abs(xs[0] - x0), 1e-6)
            else:
                self.assertEqual((m['kind'], t['status'], len(xs)), ('turning_point', 'bracketed', 2))
                self.assertLessEqual(min(xs), x0)
                self.assertGreaterEqual(max(xs), x0)
        print('\nstatus next to a pure end:', seen)

    def test_flat_branch_has_no_extremum(self):
        r = self.publish(lambda x: 350.0)
        self.assertEqual(marks(r, 'azeotrope'), [])
        found = marks(r, 'turning_point')
        self.assertGreater(len(found), 0)            # the core still reports them (F8b-V1)
        self.assertEqual({m['turningPoint']['status'] for m in found}, {'below_resolution'})
        self.assertFalse(any(m['turningPoint']['located'] for m in found))

    def test_a_shallow_extremum_is_kept(self):
        r = self.publish(lambda x: 350 + 1e-3 * (x - 0.4) ** 2)
        m, = marks(r, 'azeotrope') + marks(r, 'turning_point')
        self.assertEqual(m['turningPoint']['status'], 'located')
        self.assertLess(abs(by_id(r)[m['pointIds'][0]]['liquid']['1'] - 0.4), 1e-4)


    def test_a_flat_stretch_of_a_monotone_curve_is_not_an_extremum(self):
        found = []
        for c in np.linspace(0.2, 0.8, 13):
            for curve in (lambda x: 350 + 20 * max(0.0, x - c) ** 2, lambda x: 350 - 20 * max(0.0, x - c) ** 3):
                r = self.publish(curve)
                self.assertEqual(marks(r, 'azeotrope'), [])
                found += [m['turningPoint']['status'] for m in marks(r, 'turning_point')]
        self.assertGreater(len(found), 0)
        self.assertEqual(set(found), {'below_resolution'})

    def test_the_rise_does_not_depend_on_the_nearest_traced_point(self):
        """A traced point that happens to lie 1e-9 from the extremum does not hide it; a plateau does not make one."""
        def rise(values):
            steps = [{'s': s, 'T': T} for s, T in values]
            return service._rise(steps, 1.0, math.log(350.0), 1, 'T', service.RESOLUTION['temperature'])
        near = [(0.9, 350.1), (1 - 1e-9, 350.0), (1.1, 350.1)]
        self.assertGreater(rise(near), service.RESOLUTION['temperature'])
        for monotone in ([(0.8, 349.0), (0.9, 350.0), (1.1, 350.1)], [(0.8, 350.0), (0.9, 350.0), (1.1, 350.1)]):
            self.assertLessEqual(rise(monotone), service.RESOLUTION['temperature'])


class Rejections(unittest.TestCase):
    def test_the_edges_of_the_domain_are_refused_with_their_cause(self):
        lo, hi = mz.Sistema(UNIFAC, [E, W]).T_rango
        half = {'composition': {'1': 0.5, '2': 0.5}}
        K = lambda v: {'valor': v, 'unidad': 'K'}
        cases = [(isobaric([E, W], P=P), 'condition.P') for P in (mz.P_MIN, mz.P_MAX)]
        cases += [(request('isothermal', [E, W], condition={'T': K(T)}), 'condition.T') for T in (lo, hi)]
        cases += [(request('envelope', [E, W], startTemperature=K(T), **half), 'startTemperature') for T in (lo, hi)]
        for body, path in cases:
            r = post(body)
            self.assertEqual((r['status'], [d['path'] for d in r['diagnostics']]), ('unsupported', [path]))
            self.assertIn('limits themselves excluded', r['diagnostics'][0]['message'])
        # just inside the margin the branch is traced
        self.assertEqual(post(isobaric([E, W], P=mz.P_MAX * (1 - 1.1e-6)))['status'], 'complete')
        self.assertEqual(post(request('isothermal', [E, W], condition={'T': K(lo * (1 + 1.1e-6))}))['status'], 'complete')

    def test_structured_rejections(self):
        good = isobaric([E, W])
        env = request('envelope', [E, W], composition={'1': 0.5, '2': 0.5})

        def change(base, **kw):
            b = copy.deepcopy(base)
            b.update(kw)
            return b
        cases = [
            ([], 'invalid', 'INVALID_DATA', ''),
            ({}, 'invalid', 'INVALID_DATA', 'operation'),
            (change(good, operation='other'), 'invalid', 'INVALID_DATA', 'operation'),
            (change(good, operation=['isobaric']), 'invalid', 'INVALID_DATA', 'operation'),
            (change(good, revision=2), 'invalid', 'REVISION', 'revision'),
            (change(good, revision=True), 'invalid', 'REVISION', 'revision'),
            (change(good, requestId=''), 'invalid', 'INVALID_DATA', 'requestId'),
            (change(good, requestId='\ud800'), 'invalid', 'INVALID_DATA', 'requestId'),
            (change(good, model={'id': '\ud800', 'version': float('nan')}), 'unsupported', 'PACKAGE', 'model'),
            (change(good, extra=1), 'invalid', 'INVALID_DATA', 'extra'),
            (change(good, composition={'1': 0.5, '2': 0.5}), 'invalid', 'INVALID_DATA', 'composition'),
            ({k: v for k, v in good.items() if k != 'condition'}, 'incomplete', 'INVALID_DATA', 'condition'),
            (change(good, condition={'T': {'valor': 350, 'unidad': 'K'}}), 'invalid', 'INVALID_DATA', 'condition'),
            (change(good, condition={'P': {'valor': None, 'unidad': 'Pa'}}), 'incomplete', 'INVALID_DATA', 'condition.P.valor'),
            (change(good, condition={'P': {'valor': True, 'unidad': 'Pa'}}), 'invalid', 'INVALID_DATA', 'condition.P.valor'),
            (change(good, condition={'P': {'valor': 10 ** 400, 'unidad': 'Pa'}}), 'invalid', 'INVALID_DATA', 'condition.P.valor'),
            (change(good, condition={'P': {'valor': 1, 'unidad': 'atm'}}), 'invalid', 'UNIT', 'condition.P.unidad'),
            (change(good, condition={'P': {'valor': 1, 'unidad': ['bar']}}), 'invalid', 'UNIT', 'condition.P.unidad'),
            (change(good, condition={'P': {'valor': 9, 'unidad': 'bar'}}), 'unsupported', 'OUTSIDE_DOMAIN', 'condition.P'),
            (change(good, displayUnits={'T': 'K', 'P': 'psi'}), 'invalid', 'UNIT', 'displayUnits.P'),
            (change(good, model={'id': 'psrk-unifac', 'version': '1'}), 'unsupported', 'PACKAGE', 'model'),
            (change(good, model={'id': UNIFAC, 'version': '2'}), 'unsupported', 'PACKAGE', 'model'),
            (change(good, components=good['components'][:1]), 'unsupported', 'COMPONENTS', 'components'),
            (isobaric([E, W, BZ]), 'unsupported', 'COMPONENTS', 'components'),
            (isobaric([E, E]), 'invalid', 'INVALID_DATA', 'components'),
            (change(good, components=[{'id': 1, 'identidadQuimica': 'x'}, good['components'][1]]), 'invalid',
             'INVALID_DATA', 'components.0.identidadQuimica.cas'),
            (isobaric([E, '124-38-9']), 'unsupported', 'NO_DATA', 'components'),
            (change(good, expectedModelFingerprint='sha256:0'), 'invalid', 'FINGERPRINT', 'expectedModelFingerprint'),
            (change(good, pureData={'x': 1}), 'invalid', 'PURE_DATA', 'pureData/x'),
            (change(env, composition={'1': 1.0, '2': 0.0}), 'unsupported', 'COMPONENT_ABSENT', 'composition'),
            (change(env, composition={'1': 0.5, '2': 0.4}), 'invalid', 'INVALID_DATA', 'composition'),
            (change(env, composition={'1': 0.5}), 'invalid', 'INVALID_DATA', 'composition'),
            (change(env, startTemperature={'valor': 900, 'unidad': 'K'}), 'unsupported', 'OUTSIDE_DOMAIN', 'startTemperature'),
        ]
        for body, status, code, path in cases:
            r = post(body)
            self.assertEqual(r['status'], status, body)
            self.assertIn(('LV_BRANCH_' + code, path), [(d['code'], d['path']) for d in r['diagnostics']], body)
            self.assertNotIn('branches', r)

    def test_capabilities(self):
        c = call('GET', '/modelo/lv-branches/capabilities')
        self.assertEqual([o['id'] for o in c['operations']], ['isobaric', 'isothermal', 'envelope'])
        self.assertIn(UNIFAC, [p['model']['id'] for p in c['packages']])
        self.assertGreater(c['budget']['seconds'], 0)


if __name__ == '__main__':
    unittest.main()
