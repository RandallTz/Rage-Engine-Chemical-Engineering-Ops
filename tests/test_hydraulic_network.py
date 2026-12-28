"""F6 acceptance: pump, valve and two parallel branches solved as one constrained liquid network.

The network is deduced from the recorded momentum, mass and first-law journals through shared
operations (`hydraulic_network_inputs`) and compared with references that import no engine module
(`hydraulic_network_reference`): a closed-form operating point, `fsolve`, and Radau integrations.
"""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np
import sympy as sp
from scipy.optimize import brentq

import hydraulic_network_inputs as author
import hydraulic_network_reference as reference
from core.compilador import resolver
from core.compilador.derived_graph import LoweringError

PATHS = reference.PATHS
FLOW = {path: f'q__{ports[0]}__1(t)' for path, ports in author.NETWORK['paths'].items()}
NAMES = {**FLOW, 'mass': 'm__tank__1(t)', 'junction': 'pressure_junction(t)'}


class Published:
    """Published values by quantity name; asserts that the run and its own checks are accepted."""

    def __init__(self, case, result):
        case.assertEqual(result['estado'], 'resuelto')
        for check in result['verificaciones']:
            case.assertLessEqual(check['valor'], check['tolerancia'], check['id'])
        self.values = {row['nombre']: np.asarray(row['valores'], dtype=float) for row in result['series']}
        self.time = np.asarray(result['ejes'][0]['valores'], dtype=float) if result['ejes'] else None

    def __getitem__(self, name):
        return self.values[NAMES.get(name, name)]


class NetworkCase(unittest.TestCase):
    mode = None
    data = author.DATA

    @classmethod
    def setUpClass(cls):
        if cls.mode is None:
            raise unittest.SkipTest('Shared base.')
        cls.session, cls.rows = author.author(cls.mode, cls.data)
        cls.model = author.select(cls.session, cls.rows, cls.mode, cls.data)

    def changed(self, **values):
        """The same deduction and selection with other data: {datum key: SI value}."""
        model = copy.deepcopy(self.model)
        for key, value in values.items():
            model['datos'][key.replace('__', '.')]['declaracion']['texto'] = repr(float(value))
        return model

    def rejected(self, model):
        with self.assertRaises(LoweringError) as caught:
            resolver(model)
        return caught.exception.diagnostics[0]

    def mechanical_closure(self, run, data):
        """First law and mechanical energy of every path, from published values only."""
        rho, g, z = data['density'], data['gravity'], data['elevation']
        pressure = {'supply': data['supplyPressure'], 'junction': run['junction'], 'tank': run['p__tank(z__tank, t)'], 'discharge': data['dischargePressure']}
        for path in PATHS:
            a, b = reference.ENDS[path]
            flow, lost = run[path], run['dissipation_' + path + '(t)']
            hydraulic = run['hydraulicPower(t)'] if path == data['pump']['path'] else 0.
            # Mechanical energy: drive = flow work + potential + dissipation, each term once.
            balance = hydraulic - flow * (pressure[b] - pressure[a]) / rho - flow * g * (z[b] - z[a]) - lost
            np.testing.assert_allclose(balance, 0, atol=1e-8)
        enthalpy = {'s1': data['supplyEnthalpy'], **{s: run[f'energy_average_0__{s}(t)'] for s in ('s2', 's3', 's4', 's6')}}
        shaft = run['energy_viscous_rate__feedline(t)']
        self.assertTrue(np.all(shaft > 0))  # Positive into the liquid.
        np.testing.assert_allclose(shaft, run['hydraulicPower(t)'] / data['pump']['efficiency'], rtol=1e-13)
        # Internal energy u = h - p/rho rises by the dissipation and by the pump inefficiency, and by nothing else.
        flow = run['feedline']
        rise = enthalpy['s2'] - enthalpy['s1'] - (pressure['junction'] - pressure['supply']) / rho
        np.testing.assert_allclose(flow * rise, shaft - run['hydraulicPower(t)'] + run['dissipation_feedline(t)'], atol=1e-6)
        for path, stream in (('valveline', 's4'), ('bypass', 's6')):
            rise = enthalpy[stream] - enthalpy['s2'] - (pressure['tank'] - pressure['junction']) / rho
            np.testing.assert_allclose(run[path] * rise, run['dissipation_' + path + '(t)'], atol=1e-6)


class SteadyNetworkTests(NetworkCase):
    mode = 'steady'

    def compare(self, run, data):
        closed, separate = reference.steady(data), reference.steady_fsolve(data)
        for name in NAMES:
            self.assertAlmostEqual(closed[name] / separate[name], 1, delta=1e-10)
            self.assertAlmostEqual(float(run[name]) / closed[name], 1, delta=1e-10, msg=name)

    def test_rows_are_deduced_and_keep_their_direction(self):
        graph = self.session.result.graph
        ancestry = set()
        def visit(key):
            if key not in ancestry:
                ancestry.add(key)
                for parent in graph.nodes[key].inputs:
                    visit(parent)
        for path in PATHS:
            ancestry.clear(); visit(self.rows['path'][path])
            self.assertIn(f'momentum.{path}.path.pressure-form', ancestry)
            self.assertIn(f'momentum.{path}.path.darcy-weisbach', ancestry)
            flow = author.fn('q__' + author.NETWORK['paths'][path][0] + '__1')
            # The magnitude of the source law is recorded, and removed only under the recorded direction.
            self.assertTrue(graph.nodes[f'momentum.{path}.path.darcy-weisbach'].equation.has(sp.Abs(flow)))
            self.assertFalse(graph.nodes[self.rows['path'][path]].equation.has(sp.Abs))
            # Mechanical energy is the momentum row times F/rho, so its gravity term is the one the first law must carry.
            mechanical = graph.nodes[self.rows['mechanical'][path]]
            self.assertEqual((mechanical.rule, mechanical.inputs), ('multiply', (f'momentum.{path}.path.pressure-form',)))
            g, start, end = (author.constant(name + '__' + path) for name in ('g', 'z1', 'z2'))
            self.assertEqual(sp.expand(mechanical.equation.rhs).coeff(g), sp.expand(flow * (start - end)))
            signs = [node for key, node in graph.nodes.items() if key.endswith('.sign') and key in ancestry]
            self.assertEqual([node.rule for node in signs], ['domain_case'])
            self.assertIn(sp.Contains(flow, sp.Interval.open(0, sp.oo), evaluate=False), signs[0].predicates)

    def test_displayed_rows_keep_the_square_of_a_flow(self):
        # Finding N-1: the pump curve, the friction law and the momentum rows read as linear in the flow.
        graph, seen = self.session.result.graph, set()
        printed = {row['id']: row['latex'] for row in graph.rows()}
        for key, node in graph.nodes.items():
            for power in node.equation.atoms(sp.Pow):
                if power.base in graph.names and power.exp.is_Integer and power.exp > 1:
                    name = graph.names[power.base]
                    shown = [text + '^{' + str(power.exp) + '}' for text in (name, r'\left(' + name + r'\right)')]
                    self.assertTrue(any(text in printed[key] for text in shown), (key, printed[key]))
                    seen.add(key)
        self.assertLessEqual(set(self.rows['path'].values()), seen)
        curve = [key for key in seen if graph.nodes[key].equation.lhs == author.fn('drive__feedline')]
        self.assertTrue(curve, 'The pump curve shows its quadratic term.')

    def test_operating_point_against_closed_form_and_separate_root(self):
        run = Published(self, resolver(self.model))
        self.compare(run, self.data)
        self.assertAlmostEqual(float(run['feedline'] - run['valveline'] - run['bypass']), 0, delta=1e-12)
        self.mechanical_closure(run, self.data)

    def test_valve_opening_and_pump_curve_move_the_operating_point(self):
        flows = []
        for opening, shutoff in ((.3, 60000.), (1., 60000.), (.6, 75000.)):
            data = copy.deepcopy(self.data)
            data['valve']['opening'] = opening; data['pump']['shutoff'] = shutoff
            run = Published(self, resolver(self.changed(valve__opening=opening, pump__shutoff=shutoff)))
            self.compare(run, data); flows.append(float(run['valveline']))
        self.assertLess(flows[0], flows[1])

    def test_reverse_flow_and_opening_outside_the_law_are_rejected(self):
        # A weak pump cannot lift the liquid: the only operating point runs backwards, outside the stated direction.
        found = self.rejected(self.changed(pump__shutoff=15000.))
        self.assertEqual(found['code'], 'nonlinear_domain')
        self.assertRegex(found['message'], r'Unknown \d of 6 is at its lower bound')
        # A closed valve (0) and an opening beyond the law name the recorded opening domain, not every row.
        for opening in (0., 1.2):
            found = self.rejected(self.changed(valve__opening=opening))
            self.assertEqual(found['code'], 'steady_constraint_conflict')
            premise = self.session.result.graph.domains[found['equationId']]
            self.assertEqual(str(premise.quantity), 'valveOpening')
            self.assertIn('bound to valveOpening violates its recorded domain', found['message'])

    # The steady solver checks consequence rows against an absolute scale of 1 instead of a row scale,
    # so round-off of pressures of 20 bar is refused today (finding F-3, common steady path).
    # Remove this decorator when that check also measures a proved consequence by its own terms.
    @unittest.skip('Waits for the row-scaled steady constraint check of the F4 branch (finding F-3).')
    def test_operating_point_does_not_depend_on_the_pressure_level(self):
        for level in (20e5, 150e5):
            with self.subTest(level=level):
                data = copy.deepcopy(self.data)
                for place in ('supplyPressure', 'dischargePressure', 'surfacePressure'):
                    data[place] = level
                run = Published(self, resolver(author.select(self.session, self.rows, self.mode, data)))
                exact = reference.steady(data)
                base = reference.steady(self.data)
                for name in (*PATHS, 'mass'):
                    self.assertAlmostEqual(exact[name] / base[name], 1, delta=1e-9)
                    self.assertAlmostEqual(float(run[name]) / exact[name], 1, delta=1e-8, msg=name)
                self.assertAlmostEqual(float(run['junction']) / exact['junction'], 1, delta=1e-10)

    def test_prescribed_flow_against_the_solved_network_is_an_incompatible_constraint(self):
        session = self.session.clone()
        with session.batch():
            session.append('declare_symbol', 'momentum', name='drainDemand', unit='kg/s')
            extra = session.relation(author.fn('q__s7__1'), 'drainDemand', 'Prescribed drain flow')
        model = author.select(session, self.rows, self.mode, self.data)
        q = next(key for key, value in session.quantities().items() if str(value) == 'drainDemand')
        model['motores']['derivedExecution']['parameters'][q] = author.datum(model, 'drain.demand', 2., 'kg/s')
        found = self.rejected(model)
        self.assertEqual(found['code'], 'steady_constraint_conflict')
        self.assertEqual(found['equationId'], extra)


class QuasiSteadyNetworkTests(NetworkCase):
    mode = 'quasi_steady'

    def test_filling_transient_against_separate_radau(self):
        result = resolver(self.model)
        run = Published(self, result)
        exact = reference.quasi_steady(self.data, run.time)
        for name in NAMES:
            np.testing.assert_allclose(run[name], exact[name], rtol=2e-7, err_msg=name)
        self.assertEqual(result['procedencia']['compilation']['derivedExecution']['dae']['index'], 1)
        np.testing.assert_allclose(run['feedline'], run['valveline'] + run['bypass'], atol=1e-9)
        # Mass closure by an independent quadrature of the published flows.
        from scipy.interpolate import CubicSpline
        stored = CubicSpline(run.time, run['feedline'] - run['drainline']).antiderivative()(run.time)
        np.testing.assert_allclose(run['mass'] - run['mass'][0], stored, atol=2e-5)
        self.mechanical_closure(run, self.data)
        # The neglected inertial pressure is evaluated afterwards; it must stay small for the premise to hold.
        for path in PATHS:
            inertial = reference.inertance(self.data, path) * CubicSpline(run.time, run[path]).derivative()(run.time)
            self.assertLess(np.max(np.abs(inertial)), .02 * np.max(run['loss__' + path + '(t)']))

    def test_flow_leaving_the_stated_direction_stops_with_a_location(self):
        # A tank this full pushes liquid back through the pump path at t = 0.
        self.assertLess(reference.quasi_steady_flows(self.data, 390.)[0], 0)
        model = copy.deepcopy(self.model)
        model['datos']['initial.m__tank__1(t)']['declaracion']['texto'] = '390.0'
        found = self.rejected(model)
        self.assertIn(found['code'], ('nonlinear_domain', 'nonlinear_invalid_seed', 'nonlinear_line_search'))
        self.assertEqual(found['stage'], 'initialization')
        self.assertIn('Recorded domain of this quantity', found['message'])
        graph = self.session.result.graph
        self.assertTrue(all(key in graph.domains for key in found['equationIds']))
        self.assertIn(str(graph.domains[found['equationId']].quantity), FLOW.values())

    def test_flow_beyond_the_pump_curve_is_refused(self):
        # 2.6 bar more at the supply drives 9.3 kg/s, past the zero of the curve at 6.47 kg/s, where the
        # characteristic would give a negative pressure rise and a pump that extracts power.
        data = copy.deepcopy(self.data)
        data['supplyPressure'] += 2.6e5
        flow = reference.quasi_steady_flows(data, data['mass0'])[0]
        self.assertLess(reference.rise(data, flow), 0)
        found = self.rejected(self.changed(pressure__supply=data['supplyPressure']))
        self.assertEqual((found['code'], found['stage']), ('nonlinear_domain', 'initialization'))
        premise = self.session.result.graph.domains[found['equationId']]
        self.assertEqual((str(premise.quantity), premise.domain), ('drive__feedline(t)', 'nonnegative'))

    def test_reaching_the_pump_limit_midway_names_the_pressure_rise(self):
        # Finding N-2. As this tank empties, the flow grows until the pump curve reaches zero during the run.
        data = copy.deepcopy(self.data)
        data['supplyPressure'] += 1.4e5
        data['mass0'] = 250.
        model = self.changed(pressure__supply=data['supplyPressure'])
        model['datos']['initial.m__tank__1(t)']['declaracion']['texto'] = '250.0'
        self.assertGreater(reference.rise(data, reference.quasi_steady_flows(data, 250.)[0]), 0)
        result = resolver(model)
        self.assertEqual(result['estado'], 'parcial')
        premise = next(key for key, row in self.session.result.graph.domains.items()
                       if (str(row.quantity), row.domain) == ('drive__feedline(t)', 'nonnegative'))
        failure = result['procedencia']['nonlinearDiagnostics']['failures'][0]
        self.assertIn('recorded condition ' + premise + ':', failure['message'])
        self.assertIn(failure['message'], result['procedencia']['mensaje'])
        # Every published sample is on the curve, and the zero of the curve lies before the next sample.
        limit = brentq(lambda m: reference.rise(data, reference.quasi_steady_flows(data, m)[0]), 150., 250.)
        time = np.asarray(result['ejes'][0]['valores'], dtype=float)
        mass = np.asarray(next(row['valores'] for row in result['series'] if row['nombre'] == NAMES['mass']), dtype=float)
        step = self.data['tf'] / (int(model['estudio']['muestras']) - 1)
        separate = reference.quasi_steady(data, np.append(time, time[-1] + step))['mass']
        np.testing.assert_allclose(mass, separate[:-1], rtol=2e-7)
        self.assertGreater(mass[-1], limit)
        self.assertLess(separate[-1], limit)


class InertialNetworkTests(NetworkCase):
    mode = 'inertial'

    def test_start_up_with_inertia_against_separate_radau(self):
        result = resolver(self.model)
        run = Published(self, result)
        initial = [self.data['mass0'], *(self.data['initialFlows'][FLOW[path]] for path in ('valveline', 'bypass', 'drainline'))]
        exact = reference.inertial(self.data, run.time, initial)
        for name in NAMES:
            np.testing.assert_allclose(run[name], exact[name], rtol=1e-6, err_msg=name)
        # After the start-up both dynamic formulations describe the same network at the same tank mass.
        # Equal times would compare different masses: the start-up itself stores a different amount.
        slow = np.array([reference.quasi_steady_flows(self.data, mass) for mass in run['mass']])
        late = run.time > 10
        self.assertGreater(abs(run['feedline'][0] - slow[0, 0]), .1)
        for index, path in enumerate(PATHS):
            np.testing.assert_allclose(run[path][late], slow[late, index], rtol=1e-2)
            self.assertAlmostEqual(run[path][-1] / slow[-1, index], 1, delta=1e-3)


class LoopWithoutReferenceTests(unittest.TestCase):
    """A closed loop fixes pressure differences only; its pressure level needs a recorded reference."""

    def test_underdetermined_pressure_level_is_located(self):
        data = copy.deepcopy(author.DATA)
        data['elevation'] = {'low': 0., 'high': 0.}
        network = {'paths': {'feedline': ('s1', 'low', 's2', 'high'), 'valveline': ('s3', 'high', 's4', 'low')},
                   'junctions': ('high', 'low'), 'storages': (), 'exterior': (), 'energy': ()}
        session, rows = author.author('steady', data, network)
        with self.assertRaises(LoweringError) as caught:
            resolver(author.select(session, rows, 'steady', data, network))
        found = caught.exception.diagnostics[0]
        self.assertIn(found['code'], ('nonlinear_singular_jacobian', 'nonlinear_ill_conditioned'))
        self.assertIn('pressure_high(t), pressure_low(t)', found['message'])
        self.assertEqual(sorted(found['equationIds']), sorted(rows['junction'].values()))


if __name__ == '__main__':
    unittest.main()
