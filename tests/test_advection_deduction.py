"""D1: deduction of advection, directional flux laws and conditions on a named flux.

Every model starts from the local laws of the kernel and uses recorded operations only. The references are outside the
kernel: ``sympy.vector`` in the three charts, reductions written by hand, exact solutions evaluated on the published
trees with numerical derivatives (mpmath), and the dimensional analysis of the nondimensionalization core. Mutants with
a wrong sign must fail the same checks.
"""
import copy
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import mpmath as mp
import sympy as sp
from sympy.vector import CoordSys3D, divergence, gradient

from core.adimensionalizacion.dimensional import analizar_modelo
from core.mathematics.domains import DomainPremise, SpatialDomain, chart_axes
from core.mathematics.errors import MathematicsError
from core.mathematics.expansion import expand_spatial_operators
from core.mathematics.graph import EquationGraph
from core.mathematics.operators import Advection, ChartTensor, ChartVector, Contraction, Divergence, Gradient, NormalComponent
from core.modelo.equation_workbench import fundamental_report
from core.spatial import prepare, resolve
from core.spatial.errors import SpatialError
from spatial_models import Deduction, blank_draft, recipe
from test_spatial_publication import by_id, evaluate, residual

P = '(x, y, z, t)'
LAW, FICK = 'matter.dominio.generic.local', 'matter.dominio.generic.fick-apply'
RHO, RHO_I, D_I = 'rho_mixture__dominio' + P, 'rho__dominio__None' + P, 'D__dominio__None' + P
V, V_E, J, Q = 'v__dominio', 'velocity_energy__dominio' + P, 'j__dominio__None' + P, 'heat_flux_energy__dominio' + P
H, U_S, PRESSURE, T = 'h_specific__dominio' + P, 'u_specific__dominio' + P, 'p__dominio' + P, 'T' + P
CHARTS = {'cartesian': 'x y z', 'cylindrical': 'r phi z', 'spherical': 'r theta phi'}


class Flow(Deduction):
    """Recorded steps shared by the models of this file."""

    def __init__(self, *symbols, material=('fick',), energy=('enthalpy', 'no_volume_source')):
        self.draft = blank_draft(*energy, material=material)
        self.report = fundamental_report(self.draft)
        self.family = 'matter'
        for name, unit in symbols:
            self.op('declare_symbol', name=name, unit=unit)

    def on(self, family):
        self.family = family
        return self

    def depend(self, row, name, *on):
        return self.op('change_dependencies', sources=[row], symbol=self.q(name), dependencies=[self.q(a) for a in on], reason='Declared')

    def zero(self, row, name):
        return self.op('apply_zero', sources=[row], symbol=self.q(name), reason='None')

    def substitute(self, row, relation, name):
        return self.op('substitute', sources=[row], relation=relation, symbol=self.q(name))

    def total(self):
        return self.op('sum_components', sources=[LAW], symbol=self.q(RHO), reason='Every component of the region')

    def velocity(self, source, name, components, chart='cartesian'):
        return self.op('declare_velocity', sources=[source], symbol=self.q(name), chart=chart, components=[self.text(c) for c in components], reason='Given flow')

    def body(self, row, axes, chart='cartesian', uppers=None, lowers=None, named=True):
        lowers = lowers or ['0'] * len(axes)
        parts = [{'name': a + '_' + end, 'coordinate': self.q(a), 'end': end} for a, low in zip(axes, lowers) for end in ('lower', 'upper')
                 if not (a == 'r' and low == '0' and end == 'lower')] if named else []
        self.domain = self.op('declare_spatial_domain', sources=[row], chart=chart, coordinates=[self.q(a) for a in axes],
                              intervals=[{'lower': low, 'upper': up, 'lowerOpen': a == 'r' and low == '0', 'upperOpen': False, 'endpointUnit': 'm'}
                                         for a, low, up in zip(axes, lowers, uppers or ['2'] * len(axes))], parts=parts, reason='Region of the flow')
        return self.domain

    def expand(self, row):
        return self.op('expand_spatial_operators', sources=[row], domains=[self.domain])

    def close(self, source, closes, side, **fields):
        return self.op('declare_flux_condition', sources=[source], domains=[self.domain], boundary=side, closes=closes, reason='Declared', **fields)

    def flux_law(self, row, flux, potential, *components, chart=None):
        return self.op('declare_flux_law', sources=[row], symbol=self.q(flux), potential=potential, components=[self.text(c) for c in components],
                       reason='Measured property', **({'chart': chart} if chart else {}))

    def row(self, key):
        return by_id(self.report['equations'], key)

    @property
    def model(self):
        block = self.report['spatial']
        if block['matematico'] is None:
            raise AssertionError(block['adapterFindings'])
        return block['matematico']

    def equation(self, key):
        return by_id(self.model['ecuaciones'], key)

    def condition(self, key):
        return by_id(self.model['condiciones'], key + '.condition')['ecuacion']


def species(velocity=('U', '0', '0'), symbols=(('U', 'm/s'),), axes=('x',), chart='cartesian', steady=True, reaction=None, uppers=None, lowers=None, form='conservative',
            varying=()):
    """Species with Fick's law in a given flow of uniform total density."""
    m = Flow(('D', 'm2/s'), *symbols)
    if chart != 'cartesian':
        m.op('declare_symbol', name='r', unit='m')
    given = m.velocity(LAW, V, velocity, chart)
    row = m.substitute(FICK, given, V)
    time = () if steady else ('t',)
    row = m.depend(row, RHO)
    row = m.depend(row, D_I, *varying)
    if steady:
        row = m.depend(row, RHO_I, 'x', 'y', 'z')
    row = m.zero(row, 'g__dominio__None' + P)
    if reaction:
        m.op('declare_symbol', name='k_r', unit='1/s')
        rate = m.op('declare_relation', relationKind='constitutive', left=m.q('c__dominio__None' + P), right=m.text('k_r*') + m.q('rho__dominio__None(x, y, z' + ''.join(', ' + t for t in time) + ')'),
                    reason='First order')
        row = m.substitute(row, rate, 'c__dominio__None' + P)
    else:
        row = m.zero(row, 'c__dominio__None' + P)
    m.closed = row
    if form != 'conservative':
        total = m.depend(m.substitute(m.total(), given, V), RHO)
        m.reduced = row = m.op('reduce_advection', sources=[row], relation=total)
    m.body(row, axes, chart, uppers, lowers)
    m.final = m.expand(row)
    return m


def temperature(velocity, law, symbols=(('U', 'm/s'),), axes=('x',), chart='cartesian', uppers=None, steady=False):
    """Total energy law -> temperature equation of a fluid of uniform density and pressure in a given flow."""
    m = Flow(('c_p', 'J/(kg*K)'), ('k', 'W/(m*K)'), *symbols)
    if chart != 'cartesian':
        m.op('declare_symbol', name='r', unit='m')
    m.total_balance = m.depend(m.substitute(m.total(), m.velocity(LAW, V, velocity, chart), V), RHO)
    m.on('energy')
    first = [e['id'] for e in m.report['equations'] if e['family'] == 'energy' and e['current']][-1]
    row = m.substitute(first, 'energy.dominio.enthalpy-definition', U_S)
    row = m.substitute(row, m.velocity(first, V_E, velocity, chart), V_E)
    row = m.depend(row, RHO)
    row = m.depend(row, PRESSURE)
    m.conservative = row
    m.material = row = m.op('reduce_advection', sources=[row], relation=m.total_balance)
    m.op('declare_function', name='T', unit='K', dependencies=[m.q(a) for a in 'xyzt'])
    m.warm = row = m.op('apply_heat_capacity', sources=[row], symbol=m.q(H), potential=m.q(T), coefficient=m.text('c_p'), reason='Liquid of constant heat capacity')
    row = m.substitute(row, m.flux_law(row, Q, m.q(T), *law, chart=chart if len(law) > 1 else None), Q)
    if steady:
        row = m.depend(row, T, 'x', 'y', 'z')
    m.body(row, axes, chart, uppers)
    m.closed, m.final = row, m.expand(row)
    return m


def solid(*law, chart=None, axes=('x', 'y')):
    """Steady conduction at rest with the general flux law."""
    m = Flow(('k', 'W/(m*K)'), ('k_2', 'W/(m*K)'), ('T_w', 'K'), ('q_w', 'W/m2')).on('energy')
    m.op('declare_function', name='T', unit='K', dependencies=[m.q(a) for a in 'xyz'])
    first = [e['id'] for e in m.report['equations'] if e['family'] == 'energy' and e['current']][-1]
    row = m.depend(m.depend(m.zero(first, V_E), RHO), U_S, 'x', 'y', 'z')
    m.closed = m.substitute(row, m.flux_law(row, Q, m.q('T(x, y, z)'), *law, chart=chart), Q)
    m.body(m.closed, axes)
    m.final = m.expand(m.closed)
    return m


def flip(tree, term):
    """The tree with the sign of the first argument that satisfies ``term`` changed: a wrong-sign mutant."""
    tree = copy.deepcopy(tree)
    pending = [tree]
    while pending:
        node = pending.pop()
        for name, value in node.items():
            children = value if isinstance(value, list) else [value]
            for index, child in enumerate(children):
                if isinstance(child, dict):
                    if child.get('tipo') and term(child):
                        negative = {'tipo': 'producto', 'argumentos': [{'tipo': 'numero', 'valor': -1}, copy.deepcopy(child)]}
                        if isinstance(value, list):
                            value[index] = negative
                        else:
                            node[name] = negative
                        return tree
                    pending.append(child)
    raise AssertionError('no term to change')


def first_derivative(axis):
    """d(...)/d(axis) without another derivative inside: the advective term."""
    def inside(node):
        return isinstance(node, dict) and (node.get('tipo') == 'derivada' or any(inside(c) for v in node.values() for c in (v if isinstance(v, list) else [v])))
    return lambda node: node.get('tipo') == 'derivada' and node['respecto'] == axis and not inside(node['expresion'])


SAMPLE = Path(__file__).resolve().parents[1] / 'frontend' / 'testing' / 'transportOperations.json'


def interface_sample():
    """What Python answers after every transport operation, for the checks of the panel (rewrite with --write-sample)."""
    m = species(form='material', axes=('x', 'y'))
    field = m.q('rho__dominio__None(x, y, z)')
    m.op('declare_symbol', name='rho_f', unit='kg/m3')
    m.op('declare_symbol', name='j_w', unit='kg/(m2*s)')
    m.close(m.closed, 'inlet', 'x_lower', symbol=field, right=m.text('rho_f'))
    m.close(m.reduced, 'outlet', 'x_upper')
    m.close(m.closed, 'closed', 'y_lower')
    m.close(m.closed, 'diffusive', 'y_upper', right=m.text('j_w'))
    heat = temperature(('U', '0', '0'), ('k', 'k', '0'), axes=('x', 'y'))
    return {'matter': m.report, 'energy': heat.report}


class Checks(unittest.TestCase):
    def small(self, value, scale=1, tolerance='1e-12'):
        self.assertLess(abs(value), mp.mpf(tolerance) * scale)

    def large(self, value, scale=1):
        self.assertGreater(abs(value), mp.mpf('1e-3') * scale)

    def homogeneous(self, model):
        self.assertEqual([d for d in analizar_modelo(model)['diagnosticos'] if d['severidad'] == 'error'], [])


class DivergenceInThreeChartsTest(Checks):
    """The expansion against sympy.vector, with three components, all of them variable, and a full tensor."""

    def expansion(self, chart, build):
        axes = chart_axes(chart)
        graph = EquationGraph()
        # A declared domain has no active angle yet; the algebra is checked with all three axes active.
        domain = SimpleNamespace(chart=chart, axes=axes, coordinates=axes)
        graph.add('law', *build(axes), 'Test', 'declared_law')
        graph.spatial_domains['body'] = domain
        graph.add('body', sp.Symbol('s_0'), sp.Symbol('s_1'), 'Body', 'spatial_domain')
        key, _ = expand_spatial_operators(graph, 'out', 'law', 'body', 'matter')
        return graph.nodes[key].equation, axes

    def reference(self, chart, axes):
        system = CoordSys3D('S', transformation=chart, variable_names=list(CHARTS[chart].split()))
        return system, dict(zip(system.base_scalars(), axes)), system.base_vectors()

    @staticmethod
    def fields(axes):
        a, b, c = axes
        u = a**2 * sp.sin(b) + b * c**2
        speed = (a * b + c, a**2 * sp.cos(c), sp.sin(b) * a * c)
        tensor = ((2 + a, b, sp.Rational(1, 3)), (b, 3 + c**2, a / 5), (sp.Rational(1, 3), a / 5, 4 + b))
        return u, speed, tensor

    def values(self, expression, axes):
        return [sp.N(expression.subs(dict(zip(axes, point)), simultaneous=True).doit(), 25) for point in ((1.3, 0.7, 1.1), (1.9, 1.2, 0.4))]

    def test_conservative_and_material_forms(self):
        for chart in CHARTS:
            with self.subTest(chart=chart):
                field = sp.Function('u')
                def law(axes):  # noqa: E306
                    u, speed, tensor = self.fields(axes)
                    f = field(*axes)
                    vector = ChartVector(*speed, sp.Tuple(*axes))
                    k = ChartTensor(*(c for row in tensor for c in row), sp.Tuple(*axes))
                    return Divergence(f * vector - Contraction(k, Gradient(f)) - (1 + axes[0]) * Gradient(f)), Advection(vector, f)
                equation, axes = self.expansion(chart, law)
                system, names, unit = self.reference(chart, axes)
                back = {v: k for k, v in names.items()}
                u, speed, tensor = self.fields(axes)
                scalar = u.xreplace(back)
                slope = gradient(scalar)
                g = [slope.dot(e) for e in unit]
                flux = sum((e * (scalar * speed[i].xreplace(back) - sum(tensor[i][j].xreplace(back) * g[j] for j in range(3)) - (1 + system.base_scalars()[0]) * g[i])
                            for i, e in enumerate(unit)), 0 * unit[0])
                left, right = divergence(flux).xreplace(names), sum(s.xreplace(back) * c for s, c in zip(speed, g)).xreplace(names)
                for mine, other in ((equation.lhs, left), (equation.rhs, right)):
                    mine = mine.replace(field, lambda *args: u.subs(dict(zip(axes, args)), simultaneous=True))
                    for a, b in zip(self.values(mine, axes), self.values(other, axes)):
                        self.assertLess(abs(a - b), 1e-9 * (1 + abs(b)))
                        self.assertGreater(abs(b), 1e-3)

    def test_a_hidden_direction_is_kept_or_refused(self):
        """Without dependence on theta, div(u v e_theta) still has cot(theta) u v / r. It is refused, never dropped."""
        axes = chart_axes('spherical')
        r = axes[0]
        graph = EquationGraph()
        u, w = sp.Function('u')(r), sp.Symbol('w', real=True)
        graph.add('law', Divergence(u * ChartVector(0, w, 0, sp.Tuple(*axes))), 0, 'Test', 'declared_law')
        graph.spatial_domains['body'] = SpatialDomain('spherical', (r,), (DomainPremise(r, 'interval', lower='1', upper='2', lower_open=False, upper_open=False, scale=1, explicit_units=True),), ())
        graph.add('body', sp.Symbol('s_0'), sp.Symbol('s_1'), 'Body', 'spatial_domain')
        with self.assertRaisesRegex(MathematicsError, 'component along theta'):
            expand_spatial_operators(graph, 'out', 'law', 'body', 'matter')

    def test_normal_components(self):
        axes = chart_axes('cartesian')
        x, y, _ = axes
        u, c, k = sp.Function('u')(x, y), sp.Function('c')(x), sp.symbols('k_1:7', real=True)
        flux = 3 * u * ChartVector(c, 7, 0, sp.Tuple(*axes)) - Contraction(ChartTensor(k[0], k[3], k[4], k[3], k[1], k[5], k[4], k[5], k[2], sp.Tuple(*axes)), Gradient(u))
        field = x**2 * y + sp.cos(y)
        for coordinate, point, sign, by_hand in ((x, 2, 1, 3 * field * 5 * x - k[0] * 2 * x * y - k[3] * (x**2 - sp.sin(y))),
                                                 (y, 1, -1, -(3 * field * 7 - k[3] * 2 * x * y - k[1] * (x**2 - sp.sin(y))))):
            value = NormalComponent(flux, coordinate, sp.Integer(point), sp.Integer(sign))
            value = value.replace(lambda n: n.func.__name__ == 'BoundaryTrace', lambda n: n.args[0].subs({u: field, c: 5 * x}).doit().subs(n.args[1], n.args[2]))
            self.assertEqual(sp.simplify(value - by_hand.subs(coordinate, point)), 0)


class TotalMassTest(Checks):
    def test_sum_of_the_components(self):
        m = Flow()
        key = m.total()
        self.assertEqual(m.row(key)['kind'], 'balance')
        self.assertTrue(m.row(key)['dependent'])
        self.assertEqual({key + s for s in ('.sum', '.density', '.velocity', '.reactions')}, set(m.row(key)['derivation']['inputIds']))
        self.assertEqual([m.row(key + s)['kind'] for s in ('.density', '.velocity', '.reactions')], ['definition'] * 3)

    def test_a_reduced_law_is_refused(self):
        m = Flow()
        row = m.zero(LAW, 'g__dominio__None' + P)
        with self.assertRaisesRegex(Exception, 'as it was declared'):
            m.op('sum_components', sources=[row], symbol=m.q(RHO), reason='All')
        with self.assertRaisesRegex(Exception, 'density of the mixture'):
            m.op('sum_components', sources=[LAW], symbol=m.q(RHO_I), reason='All')


class SpeciesTest(Checks):
    def test_steady_profile_at_several_peclet_numbers(self):
        for form in ('conservative', 'material'):
            m = species(form=form)
            tree = m.equation(m.final)
            mutant = {**tree, **{s: flip(tree[s], first_derivative('x')) for s in ('izquierda',) if form == 'material'}, **({'derecha': flip(tree['derecha'], first_derivative('x'))} if form == 'conservative' else {})}
            self.homogeneous(m.model)
            for peclet in ('0.1', '3', '40'):
                L, D = mp.mpf(2), mp.mpf('0.7')
                U = mp.mpf(peclet) * D / L
                profile = lambda x: mp.expm1(U * x / D) / mp.expm1(U * L / D)  # noqa: E731
                fields = {'rho__dominio__None': (profile, ['x'])}
                for x in ('0.3', '1.9'):
                    env = {'x': mp.mpf(x), 'U': U, 'D__dominio__None': D, 'rho_mixture__dominio': mp.mpf(3)}
                    scale = U**2 / D * profile(mp.mpf(x)) + U / L
                    self.small(residual(tree, env, fields), scale)
                    self.large(residual(mutant, env, fields), scale * mp.exp(-U * L / D))

    def test_inlet_outlet_and_closed_side(self):
        """Reactor with axial dispersion: exact solution of Danckwerts, from its two published conditions."""
        m = species(reaction=True)
        m.op('declare_symbol', name='rho_f', unit='kg/m3')
        field = 'rho__dominio__None(x, y, z)'
        rows = {'inlet': m.close(m.closed, 'inlet', 'x_lower', symbol=m.q(field), right=m.text('rho_f')), 'outlet': m.close(m.closed, 'outlet', 'x_upper'),
                'closed': m.close(m.closed, 'closed', 'x_upper'), 'total': m.close(m.closed, 'total', 'x_lower', right='0-' + m.text('U*rho_f')),
                'diffusive': m.close(m.closed, 'diffusive', 'x_upper', right='0')}
        self.homogeneous(m.model)
        U, D, k, L, feed = map(mp.mpf, ('0.9', '0.4', '0.6', '2', '5'))
        s = mp.sqrt(U**2 + 4 * D * k)
        a, b = (U + s) / (2 * D), (U - s) / (2 * D)
        # c = A e^{ax} + B e^{bx};  U c - D c' = U feed at 0, c' = 0 at L
        A, B = mp.lu_solve(mp.matrix([[U - D * a, U - D * b], [a * mp.exp(a * L), b * mp.exp(b * L)]]), mp.matrix([U * feed, 0]))
        profile = lambda x: A * mp.exp(a * x) + B * mp.exp(b * x)  # noqa: E731
        fields = {'rho__dominio__None': (profile, ['x'])}
        env = {'U': U, 'D__dominio__None': D, 'rho_mixture__dominio': mp.mpf(3), 'k_r': k, 'rho_f': feed}
        self.small(residual(m.equation(m.final), {**env, 'x': mp.mpf('0.8')}, fields))
        at = lambda name, x: residual(m.condition(rows[name]), {**env, 'x': mp.mpf(x)}, fields)  # noqa: E731
        for name, x in (('inlet', 0), ('total', 0), ('outlet', 2), ('diffusive', 2)):
            self.small(at(name, x))
        # A closed side is another condition: the advective flux of this solution leaves through the outlet.
        self.small(at('closed', 2) - U * profile(L))
        self.large(at('closed', 2))
        # Exact signs: the outward total flux at the inlet is -(U c - D c'), and the right side is -U feed.
        inlet = m.condition(rows['inlet'])
        slope = mp.diff(profile, 0)
        self.small(evaluate(inlet['izquierda'], {**env, 'x': mp.mpf(0)}, fields) + U * profile(0) - D * slope)
        self.small(evaluate(inlet['derecha'], {**env, 'x': mp.mpf(0)}, fields) + U * feed)
        self.large(residual({**inlet, 'izquierda': flip(inlet['izquierda'], lambda n: n['tipo'] == 'derivada')}, {**env, 'x': mp.mpf(0)}, fields))
        record = m.report['spatial']['transport']
        self.assertEqual([(c['closes'], c['flux']) for c in record['conditions']], [('inlet', 'total'), ('outlet', 'diffusive'), ('closed', 'total'), ('total', 'total'), ('diffusive', 'diffusive')])
        self.assertEqual(record['velocities'][0]['components'], ['U', '0', '0'])
        text = ' '.join(m.row(rows['outlet'])['derivation']['assumptions'])
        self.assertIn('only the diffusive flux', text)

    def test_a_condition_keeps_the_unit_of_its_side(self):
        """The coordinate at a side is a length: S/r at r = 3 is S/(3 m), and the document writes it as r, read at that side."""
        D, S, feed, rho = map(mp.mpf, ('0.5', '0.8', '5', '3'))
        profile = lambda r: r**2 + 1  # noqa: E731
        fields = {'rho__dominio__None': (profile, ['r'])}
        for chart, n, unit in (('cylindrical', 1, 'm2/s'), ('spherical', 2, 'm3/s')):
            with self.subTest(chart=chart):
                m = species(('S/r^' + str(n), '0', '0'), (('S', unit),), ('r',), chart, uppers=['3'], lowers=['1.5'])
                m.op('declare_symbol', name='rho_f', unit='kg/m3')
                field = m.q('rho__dominio__None(x, y, z)')
                inlet, closed = m.close(m.closed, 'inlet', 'r_lower', symbol=field, right=m.text('rho_f')), m.close(m.closed, 'closed', 'r_upper')
                self.homogeneous(m.model)
                self.assertIn(r'\mathrm{m}', m.row(closed)['latex'])
                env = {'S': S, 'D__dominio__None': D, 'rho_mixture__dominio': rho, 'rho_f': feed}
                for key, r, by_hand in ((inlet, '1.5', D * 3 - S / mp.mpf('1.5')**n * (profile(mp.mpf('1.5')) - feed)), (closed, '3', S / mp.mpf(3)**n * 10 - D * 6)):
                    self.small(residual(m.condition(key), {**env, 'r': mp.mpf(r)}, fields) - by_hand)
                    self.large(by_hand)

    def test_a_velocity_written_after_the_condition(self):
        """A closed side recorded with v_r(r); then v_r = S/r is substituted in the condition itself."""
        m = Flow(('S', 'm2/s'), ('r', 'm'))
        m.op('declare_function', name='v_r', unit='m/s', dependencies=[m.q('r')])
        given = m.op('declare_velocity', sources=[LAW], symbol=m.q(V), chart='cylindrical', components=[m.q('v_r(r)'), '0', '0'], reason='Given')
        row = m.zero(m.substitute(FICK, given, V), 'c__dominio__None' + P)
        row = m.depend(m.depend(m.depend(row, RHO), D_I), RHO_I, 'x', 'y', 'z')
        m.body(row, ('r',), 'cylindrical', ['3'], ['1.5'])
        closed = m.close(row, 'closed', 'r_upper')
        relation = m.op('declare_relation', relationKind='constitutive', left=m.q('v_r(r)'), right=m.text('S/r'), reason='Line source')
        closed = m.substitute(closed, relation, 'v_r(r)')
        self.assertIn(r'\mathrm{m}', m.row(closed)['latex'])

    def test_a_coefficient_that_varies_up_to_a_side(self):
        """U (1 + x/L_0) in a closed side, and k (1 + x/L_0) with a given flux: q = -3 k T' at x = 2, L_0 = 1."""
        m = species(('U*(1 + x/L_0)', '0', '0'), (('U', 'm/s'), ('L_0', 'm')))
        closed = m.close(m.closed, 'closed', 'x_upper')
        env = {'x': mp.mpf(2), 'L_0': mp.mpf(1), 'U': mp.mpf('0.9'), 'D__dominio__None': mp.mpf('0.4'), 'rho_mixture__dominio': mp.mpf(3)}
        self.small(residual(m.condition(closed), env, {'rho__dominio__None': (lambda x: x**2, ['x'])}) - (3 * mp.mpf('0.9') * 4 - mp.mpf('0.4') * 4))
        m = Flow(('k', 'W/(m*K)'), ('L_0', 'm'), ('T_w', 'K'), ('q_w', 'W/m2')).on('energy')
        m.op('declare_function', name='T', unit='K', dependencies=[m.q(a) for a in 'xyz'])
        first = [e['id'] for e in m.report['equations'] if e['family'] == 'energy' and e['current']][-1]
        row = m.depend(m.depend(m.zero(first, V_E), RHO), U_S, 'x', 'y', 'z')
        row = m.substitute(row, m.flux_law(row, Q, m.q('T(x, y, z)'), 'k*(1 + x/L_0)'), Q)
        m.body(row, ('x',))
        final = m.expand(row)
        m.op('declare_condition', conditionKind='dirichlet', sources=[final], domains=[m.domain], boundary='x_lower', symbol=m.q('T(x)'), right=m.text('T_w'), reason='Held')
        given = m.close(row, 'diffusive', 'x_upper', right='0-' + m.text('q_w'))
        self.homogeneous(m.model)
        env = {'x': mp.mpf(2), 'L_0': mp.mpf(1), 'k': mp.mpf(2), 'q_w': mp.mpf(100)}
        self.small(residual(m.condition(given), env, {'T': (lambda x: x**2, ['x'])}) - (100 - 2 * 3 * 4))
        # Solved: T = T_w + (q_w L_0 / k) log(1 + x/L_0), by hand.
        chosen = recipe(prepare({'draft': m.draft, 'spatialExecution': None}), 64, {'k': (2, 'W/(m*K)'), 'L_0': (1, 'm'), 'T_w': (300, 'K'), 'q_w': (100, 'W/m2')})
        field = by_id(resolve({'draft': m.draft, 'spatialExecution': chosen})['series'], 'field:T')['valores']
        while isinstance(field[0], list):
            field = field[0]
        self.assertAlmostEqual(field[-1], 300 + 50 * float(mp.log(1 + 2 - mp.mpf(2) / 128)), places=2)

    def test_position_dependent_coefficient_stays_inside(self):
        """D(x) = D0 (1 + x): by hand, (U c)' = D0 ((1 + x) c')' is solved by c = (1 + x)^(U/D0)."""
        m = species(varying=('x',))
        U, D0 = mp.mpf('0.9'), mp.mpf('0.4')
        fields = {'rho__dominio__None': (lambda x: (1 + x)**(U / D0), ['x']), 'D__dominio__None': (lambda x: D0 * (1 + x), ['x'])}
        env = {'x': mp.mpf('0.8'), 'U': U, 'rho_mixture__dominio': mp.mpf(3)}
        self.small(residual(m.equation(m.final), env, fields))
        self.large(residual(m.equation(m.final), {**env, 'U': -U}, fields))

    def test_radial_flow_in_a_cylinder_and_a_sphere(self):
        """Source flow v_r = S/r^n is divergence free: (S/r^n) c' = D (r^n c')'/r^n, c = r^(S/D) or exp(-S/(D r))."""
        for chart, n, solution in (('cylindrical', 1, lambda r, a: r**a), ('spherical', 2, lambda r, a: mp.exp(-a / r))):
            for form in ('conservative', 'material'):
                with self.subTest(chart=chart, form=form):
                    m = species(('S/r^' + str(n), '0', '0'), (('S', 'm2/s' if n == 1 else 'm3/s'),), ('r',), chart, uppers=['3'], lowers=['1'], form=form)
                    S, D = mp.mpf('0.8'), mp.mpf('0.5')
                    fields = {'rho__dominio__None': (lambda r: solution(r, S / D), ['r'])}
                    env = {'r': mp.mpf('1.7'), 'S': S, 'D__dominio__None': D, 'rho_mixture__dominio': mp.mpf(3)}
                    self.small(residual(m.equation(m.final), env, fields))
                    self.large(residual(m.equation(m.final), {**env, 'S': -S}, fields))
                    self.homogeneous(m.model)

    def test_variable_density_keeps_the_mass_fraction(self):
        """rho_i moves with its fraction: rho (dw/dt + U dw/dx) = -div j, by hand, only through the recorded mass balance."""
        m = Flow(('U', 'm/s'))
        given = m.velocity(LAW, V, ('U', '0', '0'))
        total = m.substitute(m.total(), given, V)
        row = m.substitute(FICK, given, V)
        reduced = m.op('reduce_advection', sources=[row], relation=total)
        self.assertTrue(any('must satisfy the mass balance' in a for a in m.row(reduced + '.mass')['derivation']['assumptions']))
        m.body(reduced, ('x',), uppers=['2'])
        key = m.expand(reduced)
        U, D = mp.mpf('0.9'), mp.mpf('0.4')
        rho = lambda x, t: 2 + mp.sin(x - U * t)  # noqa: E731  a solution of the mass balance
        w = lambda x, t: mp.exp(-t) * (3 + mp.cos(x))  # noqa: E731
        x, t = mp.mpf('0.8'), mp.mpf('0.3')
        by_hand = rho(x, t) * (mp.diff(lambda s: w(x, s), t) + U * mp.diff(lambda s: w(s, t), x)) - D * mp.diff(lambda s: rho(s, t) * mp.diff(lambda q: w(q, t), s), x)
        zero = (lambda x, t: mp.mpf(0), ['x', 't'])
        fields = {'rho__dominio__None': (lambda x, t: rho(x, t) * w(x, t), ['x', 't']), 'rho_mixture__dominio': (rho, ['x', 't']), 'D__dominio__None': (lambda x, t: D, ['x', 't']),
                  'g__dominio__None': zero, 'c__dominio__None': zero}
        self.small(residual(m.equation(key), {'x': x, 't': t, 'U': U}, fields) - by_hand, tolerance='1e-10')
        self.large(by_hand)

    def test_given_total_mass_balance_is_never_assumed(self):
        m = Flow(('U', 'm/s'), ('a', '1/s'))
        row = m.substitute(FICK, m.velocity(LAW, V, ('U', '0', '0')), V)
        with self.assertRaisesRegex(Exception, 'not a mass balance|flux other than|storage'):
            m.op('reduce_advection', sources=[row], relation=row)
        m = Flow(('U', 'm/s'), ('a', '1/s'))
        given = m.velocity(LAW, V, ('U + a*x', '0', '0'))
        total = m.depend(m.substitute(m.total(), given, V), RHO)
        row = m.depend(m.substitute(FICK, given, V), RHO)
        with self.assertRaisesRegex(Exception, 'does not satisfy the recorded mass balance'):
            m.op('reduce_advection', sources=[row], relation=total)
        m.body(row, ('x',))         # the conservative form stays available
        self.assertIsNotNone(m.expand(row))


class TemperatureTest(Checks):
    def test_moving_gaussian_through_the_energy_law(self):
        m = temperature(('U', '0', '0'), ('k',))
        self.homogeneous(m.model)
        U, k, c, rho = map(mp.mpf, ('1.3', '0.6', '2', '1.5'))
        alpha = k / (rho * c)
        pulse = lambda x, t: 300 + mp.exp(-(x - U * t)**2 / (4 * alpha * t)) / mp.sqrt(t)  # noqa: E731
        env = {'x': mp.mpf('0.7'), 't': mp.mpf('0.4'), 'U': U, 'k': k, 'c_p': c, 'rho_mixture__dominio': rho}
        fields = {'T': (pulse, ['x', 't'])}
        tree = m.equation(m.final)
        self.small(residual(tree, env, fields), tolerance='1e-10')
        self.large(residual({**tree, 'izquierda': flip(tree['izquierda'], first_derivative('x'))}, env, fields))
        self.large(residual({**tree, 'derecha': flip(tree['derecha'], first_derivative('x'))}, env, fields))
        self.large(residual({**tree, 'izquierda': flip(tree['izquierda'], first_derivative('t'))}, env, fields))

    def test_graetz_with_axial_conduction_neglected(self):
        m = temperature(('0', '0', '2*U*(1 - r^2/R_0^2)'), ('k', 'k', '0'), (('U', 'm/s'), ('R_0', 'm')), ('r', 'z'), 'cylindrical', steady=True)
        self.homogeneous(m.model)
        lam = mp.findroot(lambda s: mp.hyp1f1(mp.mpf(1) / 2 - s / 4, 1, s), 2.7)
        self.small(lam - mp.mpf('2.7043644199'), tolerance='1e-9')       # first eigenvalue of Graetz, tabulated
        U, k, c, rho, R0 = map(mp.mpf, ('1.3', '0.6', '2', '1.5', '0.8'))
        def field(r, z):  # noqa: E306
            x = r / R0
            return 300 + mp.exp(-lam * x**2 / 2) * mp.hyp1f1(mp.mpf(1) / 2 - lam / 4, 1, lam * x**2) * mp.exp(-lam**2 * k * z / (2 * U * rho * c * R0**2))
        env = {'r': mp.mpf('0.5'), 'z': mp.mpf('0.4'), 'U': U, 'R_0': R0, 'k': k, 'c_p': c, 'rho_mixture__dominio': rho}
        fields = {'T': (field, ['r', 'z'])}
        self.small(residual(m.equation(m.final), env, fields), tolerance='1e-10')
        self.large(residual(m.equation(m.final), {**env, 'U': -U}, fields))
        self.small(field(R0, mp.mpf('0.4')) - 300)
        self.assertTrue(m.report['spatial']['transport']['fluxLaws'][0]['directional'])
        self.assertIn('The flux along z is neglected', ' '.join(e for r in m.report['equations'] for e in r['derivation']['assumptions']))

    def test_tensor_with_cross_terms_in_a_plate(self):
        m = temperature(('U', '0', '0'), ('k', 'k_2', 'k', 'k_12', '0', '0'), (('U', 'm/s'), ('k_2', 'W/(m*K)'), ('k_12', 'W/(m*K)')), ('x', 'y'))
        K = dict(k=mp.mpf(2), k_2=mp.mpf(3), k_12=mp.mpf('0.7'))
        U, c, rho = map(mp.mpf, ('1.3', '2', '1.5'))
        field = lambda x, y, t: mp.sin(x + 2 * y) * mp.exp(-t) + x**2 * y  # noqa: E731
        x, y, t = map(mp.mpf, ('0.7', '0.4', '0.2'))
        s, e = mp.sin(x + 2 * y), mp.exp(-t)
        diffusion = K['k'] * (-s * e + 2 * y) + 2 * K['k_12'] * (-2 * s * e + 2 * x) + K['k_2'] * (-4 * s * e)
        by_hand = rho * c * (-s * e + U * (mp.cos(x + 2 * y) * e + 2 * x * y)) - diffusion
        env = {'x': x, 'y': y, 't': t, 'U': U, 'c_p': c, 'rho_mixture__dominio': rho, **K}
        self.small(residual(m.equation(m.final), env, {'T': (field, ['x', 'y', 't'])}) - by_hand, tolerance='1e-10')
        wall = m.close(m.closed, 'diffusive', 'y_upper', right='0')
        flux = residual(m.condition(wall), {**env, 'y': mp.mpf(2)}, {'T': (field, ['x', 'y', 't'])})
        slope = [mp.diff(lambda a: field(a, mp.mpf(2), t), x), mp.diff(lambda b: field(x, b, t), 2)]
        self.small(flux + K['k_12'] * slope[0] + K['k_2'] * slope[1])
        self.homogeneous(m.model)

    def test_conductivity_of_the_temperature(self):
        """k(T) = k_0 + b (T - T_0), by hand: (k T')' = k T'' + b T'^2."""
        m = Flow(('c_p', 'J/(kg*K)'), ('k', 'W/(m*K)'), ('b', 'W/(m*K^2)'), ('T_0', 'K')).on('energy')
        m.op('declare_function', name='T', unit='K', dependencies=[m.q(a) for a in 'xyzt'])
        first = [e['id'] for e in m.report['equations'] if e['family'] == 'energy' and e['current']][-1]
        row = m.depend(m.zero(first, V_E), RHO)
        law = m.op('declare_flux_law', sources=[row], symbol=m.q(Q), potential=m.q(T), components=[m.text('k + b*(') + m.q(T) + m.text(' - T_0)')], reason='Measured')
        row = m.substitute(row, law, Q)
        self.assertTrue(any('positive' in a for a in m.row(law)['derivation']['assumptions']))
        m.body(row, ('x',))
        key = m.expand(row)
        k, b, T0, rho = map(mp.mpf, ('2', '0.01', '300', '1.5'))
        field = lambda x, t: 300 + 20 * mp.sin(x)  # noqa: E731
        x = mp.mpf('0.7')
        by_hand = -((k + b * 20 * mp.sin(x)) * (-20 * mp.sin(x)) + b * (20 * mp.cos(x))**2)
        value = residual(m.equation(key), {'x': x, 't': mp.mpf(1), 'k': k, 'b': b, 'T_0': T0, 'rho_mixture__dominio': rho},
                         {'T': (field, ['x', 't']), 'u_specific__dominio': (lambda x, t: mp.mpf(0), ['x', 't'])})
        self.small(value - by_hand, tolerance='1e-10')

    def test_heat_capacity_needs_the_material_form(self):
        m = temperature(('U', '0', '0'), ('k',))
        with self.assertRaisesRegex(Exception, 'outside d/dt and v.grad'):
            m.op('apply_heat_capacity', sources=[m.conservative], symbol=m.q(H), potential=m.q(T), coefficient=m.text('c_p'), reason='Liquid')
        with self.assertRaisesRegex(Exception, 'per kelvin'):
            m.op('apply_heat_capacity', sources=[m.material], symbol=m.q(H), potential=m.q(T), coefficient=m.text('k'), reason='Liquid')


class RefusalTest(Checks):
    def setUp(self):
        self.m = Flow(('U', 'm/s'), ('k', 'W/(m*K)'), ('D', 'm2/s'), ('L_0', 'm'))

    def refused(self, text, kind, **fields):
        cursor = self.m.draft['definition']['cursor']
        with self.assertRaisesRegex(Exception, text):
            self.m.op(kind, **fields)
        self.assertEqual(self.m.draft['definition']['cursor'], cursor)

    def test_velocity(self):
        m, base = self.m, dict(sources=[LAW], symbol=self.m.q(V), chart='cartesian', reason='Given')
        self.refused('needs m/s', 'declare_velocity', **base, components=[m.text('U*x'), '0', '0'])
        self.refused('not given data', 'declare_velocity', **base, components=[m.text('U*') + m.q(RHO) + '/' + m.q(RHO_I), '0', '0'])
        self.refused('three components', 'declare_velocity', **base, components=['0', '0'])
        self.refused('not a coordinate of the selected chart', 'declare_velocity', **{**base, 'chart': 'cylindrical'}, components=[m.text('U*x/L_0'), '0', '0'])
        self.refused('multiplies a scalar', 'declare_velocity', **{**base, 'symbol': m.q('U')}, components=['0', '0', '0'])

    def test_flux_law(self):
        m = self.m
        potential = m.q(RHO_I) + '/' + m.q(RHO)
        base = dict(sources=[LAW], symbol=m.q(J), potential=potential, reason='Given')
        self.refused('has the unit', 'declare_flux_law', **base, components=[m.text('D')])
        self.refused('zero coefficient is not a flux law', 'declare_flux_law', **base, components=['0'])
        rho_d = m.text('D') + '*' + m.q(RHO)
        self.refused('names the chart', 'declare_flux_law', **base, components=[rho_d] * 3)
        self.refused('cannot have cross', 'declare_flux_law', **base, chart='cartesian', components=[rho_d, rho_d, '0', '0', rho_d, '0'])
        self.assertIsNotNone(m.op('declare_flux_law', **base, chart='cartesian', components=[rho_d, rho_d, '0']))

    def test_velocity_on_another_chart(self):
        m = self.m
        row = m.substitute(FICK, m.velocity(LAW, V, ('0', '0', 'U'), 'cylindrical'), V)
        m.body(row, ('z',))
        self.refused('chart of the domain', 'expand_spatial_operators', sources=[row], domains=[m.domain])

    def test_conditions(self):
        m = species()
        self.m = m
        field = m.q('rho__dominio__None(x, y, z)')
        base = dict(domains=[m.domain], reason='Given')
        self.refused('conservative form', 'declare_flux_condition', sources=[m.final], boundary='x_upper', closes='outlet', **base)
        self.refused('An inlet names', 'declare_flux_condition', sources=[m.closed], boundary='x_lower', closes='inlet', **base)
        self.refused('has the unit', 'declare_flux_condition', sources=[m.closed], boundary='x_lower', closes='inlet', symbol=field, right=m.text('U'), **base)
        m.op('declare_symbol', name='rho_f', unit='kg/m3')
        key = m.close(m.closed, 'inlet', 'x_upper', symbol=field, right=m.text('rho_f'))        # U < 0 is then a recorded condition
        self.assertTrue(any('U \\leq 0' in a for a in m.row(key)['derivation']['assumptions']))

    def test_a_side_without_crossing_flow_is_no_inlet(self):
        m = self.m = species(axes=('x', 'y'))
        self.refused('does not cross', 'declare_flux_condition', sources=[m.closed], domains=[m.domain], boundary='y_upper', closes='outlet', reason='Given')
        wall = m.close(m.closed, 'closed', 'y_upper')
        env = {'x': mp.mpf(1), 'y': mp.mpf(2), 'D__dominio__None': mp.mpf('0.4'), 'rho_mixture__dominio': mp.mpf(3), 'U': mp.mpf(1)}
        self.small(residual(m.condition(wall), env, {'rho__dominio__None': (lambda x, y: x * y, ['x', 'y'])}) + mp.mpf('0.4'))


class ReviewTest(Checks):
    """Findings of the independent review (31 December 2026) and the kernel mutations that the other tests did not see."""

    def refused(self, m, text, kind, **fields):
        cursor = m.draft['definition']['cursor']
        with self.assertRaisesRegex(Exception, text):
            m.op(kind, **fields)
        self.assertEqual(m.draft['definition']['cursor'], cursor)

    def text(self, m, key):
        return ' '.join(m.row(key)['derivation']['assumptions'])

    def test_a_total_flux_needs_the_conservative_form(self):
        cold = species(form='material')
        for m, row in ((cold, cold.reduced), (warm := temperature(('U', '0', '0'), ('k',)), warm.closed)):
            m.op('declare_symbol', name='f_w', unit='kg/(m2*s)' if m is cold else 'W/m2')
            base = dict(sources=[row], domains=[m.domain], boundary='x_upper', reason='Given')
            self.refused(m, 'needs the conservative form', 'declare_flux_condition', closes='closed', **base)
            self.refused(m, 'needs the conservative form', 'declare_flux_condition', closes='total', right=m.text('f_w'), **base)
            slope = residual(m.condition(m.close(row, 'outlet', 'x_upper')), {'x': mp.mpf(2), 't': mp.mpf(1), 'k': mp.mpf(3), 'D__dominio__None': mp.mpf(3), 'rho_mixture__dominio': mp.mpf(1)},
                             {'rho__dominio__None': (lambda x: x**2, ['x']), 'T': (lambda x, t: x**2, ['x', 't'])})
            self.small(slope + 12)
        self.refused(cold, 'needs the conservative form', 'declare_flux_condition', sources=[cold.reduced], domains=[cold.domain], boundary='x_lower', closes='inlet',
                     symbol=cold.q('rho__dominio__None(x, y, z)'), right='0', reason='Given')

    def reduced(self, velocity, *symbols):
        m = Flow(('U', 'm/s'), *symbols)
        given = m.velocity(LAW, V, (velocity, '0', '0'))
        m.source = m.substitute(FICK, given, V)
        m.mass = m.substitute(m.total(), given, V)
        m.row_ = m.op('reduce_advection', sources=[m.source], relation=m.mass)
        return m

    def test_a_density_given_later_must_keep_the_mass_balance(self):
        m = self.reduced('U + a*x', ('a', '1/s'))
        self.refused(m, 'breaks that balance', 'change_dependencies', sources=[m.row_], symbol=m.q(RHO), dependencies=[], reason='Uniform')
        m.depend(m.row_, RHO, 't')          # d(rho)/dt = -a rho is possible, and stays a recorded condition
        m = self.reduced('U', ('rho_0', 'kg/m3'), ('b', '1/m'))
        relation = m.op('declare_relation', relationKind='constitutive', left=m.q(RHO), right=m.text('rho_0*(1 + b*') + m.q('x') + ')', reason='Stratified')
        self.refused(m, 'breaks that balance', 'substitute', sources=[m.row_], relation=relation, symbol=m.q(RHO))
        m.depend(m.row_, RHO)               # uniform flow of uniform density

    def test_uniform_density_that_changes_in_time(self):
        """v = U + a x with rho(t) = e^(-a t): div v = a = -rho'/rho, by hand."""
        m = Flow(('U', 'm/s'), ('a', '1/s'), ('D', 'm2/s'))
        given = m.velocity(LAW, V, ('U + a*x', '0', '0'))
        total = m.depend(m.substitute(m.total(), given, V), RHO, 't')
        row = m.depend(m.depend(m.substitute(FICK, given, V), RHO, 't'), D_I)
        row = m.op('reduce_advection', sources=[row], relation=total)
        m.body(row, ('x',))
        key = m.expand(row)
        U, a, D = map(mp.mpf, ('0.9', '0.5', '0.4'))
        c = lambda x, t: mp.exp(-t) * (3 + mp.cos(x))  # noqa: E731
        x, t = mp.mpf('0.8'), mp.mpf('0.3')
        by_hand = mp.diff(lambda s: c(x, s), t) + mp.diff(lambda s: c(s, t) * (U + a * s), x) - D * mp.diff(lambda s: c(s, t), x, 2)
        zero = (lambda x, t: mp.mpf(0), ['x', 't'])
        fields = {'rho__dominio__None': (c, ['x', 't']), 'rho_mixture__dominio': (lambda t: mp.exp(-a * t), ['t']), 'g__dominio__None': zero, 'c__dominio__None': zero}
        self.small(residual(m.equation(key), {'x': x, 't': t, 'U': U, 'a': a, 'D__dominio__None': D}, fields) - by_hand, tolerance='1e-9')

    def test_the_mass_balance_has_no_source_and_its_own_storage(self):
        m = self.reduced('U')
        given = m.velocity(LAW, V, ('U', '0', '0'))
        plain = m.zero(m.substitute(LAW, given, V), J)          # a component without diffusion, but with reaction
        self.refused(m, 'has a source or a storage', 'reduce_advection', sources=[m.source], relation=plain)

    def test_the_total_needs_every_component(self):
        from core.modelo.equation_workbench import describe, edit
        from test_requires_discretization import fick_model
        model = fick_model()
        model = model[0] if isinstance(model, tuple) else model
        report = describe(model)
        total = next(q['id'] for q in report['quantities'] if q['name'].startswith('rho_mixture__'))

        def add(*laws):
            return edit(model, {'kind': 'append', 'operation': {'kind': 'sum_components', 'family': 'matter', 'sources': list(laws), 'symbol': total, 'reason': 'All'}})
        with self.assertRaisesRegex(Exception, 'every component'):
            add('matter.v1.1.local')
        rows = add('matter.v1.1.local', 'matter.v1.2.local')['equations']
        self.assertIn('measured from the mass-average velocity', ' '.join(by_id(rows, 'operation.1.velocity')['derivation']['assumptions']))
        self.assertIn('equal diffusivities', ' '.join(by_id(rows, 'operation.1.velocity')['derivation']['assumptions']))

    def test_velocity_is_data_and_is_one(self):
        m = Flow(('U', 'm/s'), ('T_0', 'K'))
        m.op('declare_function', name='T', unit='K', dependencies=[m.q(a) for a in 'xyzt'])
        m.on('energy')
        first = [e['id'] for e in m.report['equations'] if e['family'] == 'energy' and e['current']][-1]
        m.op('declare_relation', relationKind='constitutive', left=m.q(U_S), right=m.q(U_S.replace('u_', 'h_')) + '*' + m.q(T) + '/' + m.text('T_0'), reason='Test relation')
        m.on('matter')
        base = dict(sources=[LAW], symbol=m.q(V), chart='cartesian', reason='Given')
        self.refused(m, 'another equation of the model determines', 'declare_velocity', **base, components=[m.text('U*') + m.q(T) + m.text('/T_0'), '0', '0'])
        m.velocity(LAW, V, ('U', '0', '0'))
        self.refused(m, 'another velocity', 'declare_velocity', **base, components=[m.text('2*U'), '0', '0'])
        m.on('energy')
        self.refused(m, 'another velocity', 'declare_velocity', **{**base, 'sources': [first], 'symbol': m.q(V_E)}, components=[m.text('2*U'), '0', '0'])
        self.assertIsNotNone(m.velocity(first, V_E, ('U', '0', '0')))

    def test_a_given_field_does_not_become_an_unknown(self):
        """The velocity U T/T_0 is data only while no balance determines T."""
        m = Flow(('U', 'm/s'), ('T_0', 'K'), ('c_p', 'J/(kg*K)'), ('k', 'W/(m*K)'))
        m.op('declare_function', name='T', unit='K', dependencies=[m.q(a) for a in 'xyzt'])
        m.op('declare_velocity', sources=[LAW], symbol=m.q(V), chart='cartesian', components=[m.text('U*') + m.q(T) + m.text('/T_0'), '0', '0'], reason='Given')
        m.on('energy')
        first = [e['id'] for e in m.report['equations'] if e['family'] == 'energy' and e['current']][-1]
        self.refused(m, 'an unknown of a balance', 'declare_flux_law', sources=[first], symbol=m.q(Q), potential=m.q(T), components=[m.text('k')], reason='Fourier')

    def test_a_field_that_only_the_flow_carries_is_an_unknown(self):
        """q = 0 and h = c_p T with v = U T/T_0: the energy balance would give T, with no gradient and no time derivative."""
        m = Flow(('U', 'm/s'), ('T_0', 'K'), ('c_p', 'J/(kg*K)'))
        m.op('declare_function', name='T', unit='K', dependencies=[m.q(a) for a in 'xyz'])
        m.on('energy')
        first = [e['id'] for e in m.report['equations'] if e['family'] == 'energy' and e['current']][-1]
        row = m.substitute(first, 'energy.dominio.enthalpy-definition', U_S)
        given = m.op('declare_velocity', sources=[row], symbol=m.q(V_E), chart='cartesian', components=[m.text('U*') + m.q('T(x, y, z)') + m.text('/T_0'), '0', '0'], reason='Given')
        row = m.depend(m.zero(m.substitute(row, given, V_E), Q), PRESSURE)
        relation = m.op('declare_relation', relationKind='constitutive', left=m.q(H), right=m.text('c_p*') + m.q('T(x, y, z)'), reason='Liquid')
        for density in (row, m.depend(row, RHO)):       # the density of the mixture is not what this balance determines
            self.refused(m, 'an unknown of a balance', 'substitute', sources=[density], relation=relation, symbol=m.q(H))

    def carried(self, component, *functions, pressure=False):
        """Enthalpy balance of a fluid at rest in q, with one given component of the velocity; the quantities are functions of ``functions``."""
        m = Flow(('U', 'm/s'), ('T_0', 'K'), ('c_p', 'J/(kg*K)'), ('p_0', 'Pa'))
        for name, unit, arguments in functions:
            m.op('declare_function', name=name, unit=unit, dependencies=[m.q(a) for a in arguments])
        m.on('energy')
        first = [e['id'] for e in m.report['equations'] if e['family'] == 'energy' and e['current']][-1]
        row = m.substitute(first, 'energy.dominio.enthalpy-definition', U_S)
        names = [name + '(' + ', '.join(arguments) + ')' for name, _, arguments in functions]
        given = m.op('declare_velocity', sources=[row], symbol=m.q(V_E), chart='cartesian', components=[component(m, *names), '0', '0'], reason='Given')
        row = m.depend(m.zero(m.substitute(row, given, V_E), Q), RHO)
        m.names = names
        return m, row if pressure else m.depend(row, PRESSURE)

    def warm(self, m, state, temperature):
        return m.op('declare_relation', relationKind='constitutive', left=m.q(state), right=m.text('c_p*') + m.q(temperature), reason='Liquid')

    def test_an_undetermined_pressure_does_not_hide_the_unknown(self):
        """p(x, t) is stored in the enthalpy balance, but the flow U T/T_0 carries rho c_p T only."""
        m, row = self.carried(lambda m, T: m.text('U*') + m.q(T) + m.text('/T_0'), ('T', 'K', 'xyzt'), pressure=True)
        self.refused(m, 'an unknown of a balance', 'substitute', sources=[row], relation=self.warm(m, H, m.names[0]), symbol=m.q(H))

    def test_a_balance_in_coordinates_remembers_what_the_flow_carries(self):
        """The expansion comes first: no divergence is left when h = c_p T is recorded."""
        for time in ('', 't'):
            with self.subTest(time=time):
                m, row = self.carried(lambda m, T: m.text('U*') + m.q(T) + m.text('/T_0'), ('T', 'K', 'x' + time), pressure=bool(time))
                state = 'h_specific__dominio(x' + (', t)' if time else ')')
                row = row if time else m.depend(row, H, 'x')
                m.body(row, ('x',))
                row = m.expand(row)
                self.refused(m, 'an unknown of a balance', 'substitute', sources=[row], relation=self.warm(m, state, m.names[0]), symbol=m.q(state))

    def test_a_component_related_to_the_unknown_later(self):
        """v_x(x) is given and T is the unknown; then v_x = U T/T_0 is recorded."""
        m, row = self.carried(lambda m, v, T: m.q(v), ('v_x', 'm/s', 'x'), ('T', 'K', 'x'))
        row = m.substitute(row, self.warm(m, H, 'T(x)'), H)
        relation = m.op('declare_relation', relationKind='constitutive', left=m.q('v_x(x)'), right=m.text('U*') + m.q('T(x)') + m.text('/T_0'), reason='Buoyancy')
        self.refused(m, 'an unknown of a balance', 'substitute', sources=[row], relation=relation, symbol=m.q('v_x(x)'))

    def test_a_given_field_beside_the_unknown(self):
        """The velocity U p_s(x, t)/p_0 with p = p_s: the pressure work uses the data, and T is the unknown, also in coordinates."""
        for first in ('state', 'expansion'):
            with self.subTest(first=first):
                m, row = self.carried(lambda m, p, T: m.text('U*') + m.q(p) + m.text('/p_0'), ('p_s', 'Pa', 'xt'), ('T', 'K', 'xt'), pressure=True)
                row = m.substitute(row, m.op('declare_relation', relationKind='constitutive', left=m.q(PRESSURE), right=m.q('p_s(x, t)'), reason='Measured'), PRESSURE)
                if first == 'state':
                    row = m.substitute(row, self.warm(m, H, 'T(x, t)'), H)
                m.body(row, ('x',))
                row = m.expand(row)
                if first == 'expansion':
                    row = m.substitute(row, self.warm(m, 'h_specific__dominio(x, t)', 'T(x, t)'), 'h_specific__dominio(x, t)')
                U, c, rho, x, t = map(mp.mpf, ('0.9', '2', '3', '0.8', '0.3'))
                p, T_ = lambda x, t: 5 + x * t, lambda x, t: 300 + mp.sin(x) * mp.exp(-t)
                by_hand = rho * c * mp.diff(lambda s: T_(x, s), t) - mp.diff(lambda s: p(x, s), t) + mp.diff(lambda s: rho * c * T_(s, t) * U * p(s, t) / 4, x)
                value = residual(m.equation(row), {'x': x, 't': t, 'U': U, 'c_p': c, 'p_0': mp.mpf(4), 'rho_mixture__dominio': rho}, {'p_s': (p, ['x', 't']), 'T': (T_, ['x', 't'])})
                self.small(value - by_hand, tolerance='1e-9')

    def test_a_given_density_with_a_radial_flow(self):
        """v_r = G/(r^n rho_s(r)): the species in a cylinder and a sphere, against the balance written by hand."""
        for chart, n, unit in (('cylindrical', 1, 'kg/(m*s)'), ('spherical', 2, 'kg/s')):
            with self.subTest(chart=chart):
                m = Flow(('G', unit), ('r', 'm'))
                m.op('declare_function', name='rho_s', unit='kg/m3', dependencies=[m.q('r')])
                given = m.op('declare_velocity', sources=[LAW], symbol=m.q(V), chart=chart, components=[m.text('G/r^' + str(n)) + '/' + m.q('rho_s(r)'), '0', '0'], reason='Given')
                mass = m.substitute(m.total(), given, V)
                row = m.op('reduce_advection', sources=[m.substitute(FICK, given, V)], relation=mass)
                relation = m.op('declare_relation', relationKind='constitutive', left=m.q(RHO), right=m.q('rho_s(r)'), reason='Measured')
                m.substitute(mass, relation, RHO)
                row = m.depend(m.substitute(row, relation, RHO), D_I)
                m.body(row, ('r',), chart, ['3'], ['1.5'])
                key = m.expand(row)
                density, w = lambda r: 2 + r, lambda r, t: mp.exp(-t) * (1 + r**2)
                r, t, G, D = map(mp.mpf, ('2', '0.3', '3', '0.4'))
                by_hand = (density(r) * mp.diff(lambda s: w(r, s), t) + G / r**n * mp.diff(lambda s: w(s, t), r)
                           - D / r**n * mp.diff(lambda s: s**n * density(s) * mp.diff(lambda q: w(q, t), s), r))
                zero = (lambda r, t: mp.mpf(0), ['r', 't'])
                fields = {'rho__dominio__None': (lambda r, t: density(r) * w(r, t), ['r', 't']), 'rho_s': (density, ['r']), 'g__dominio__None': zero, 'c__dominio__None': zero}
                self.small(residual(m.equation(key), {'r': r, 't': t, 'G': G, 'D__dominio__None': D}, fields) - by_hand, tolerance='1e-9')

    def test_a_given_density_with_its_velocity(self):
        """v = G/rho_s(x) with rho = rho_s(x): the data satisfy the total mass, and the species is the only unknown."""
        for arguments, steady in (('x', True), ('xt', False)):
            m = Flow(('G', 'kg/(m2*s)'))
            m.op('declare_function', name='rho_s', unit='kg/m3', dependencies=[m.q(a) for a in arguments])
            name = 'rho_s(' + ', '.join(arguments) + ')'
            given = m.op('declare_velocity', sources=[LAW], symbol=m.q(V), chart='cartesian', components=[m.text('G') + '/' + m.q(name), '0', '0'], reason='Given')
            mass, row = m.substitute(m.total(), given, V), m.substitute(FICK, given, V)
            row = m.op('reduce_advection', sources=[row], relation=mass)
            relation = m.op('declare_relation', relationKind='constitutive', left=m.q(RHO), right=m.q(name), reason='Measured')
            if not steady:      # d(rho_s)/dt is not zero, and G/rho_s cannot balance it
                self.refused(m, 'an unknown of a balance', 'substitute', sources=[mass], relation=relation, symbol=m.q(RHO))
                self.refused(m, 'breaks that balance', 'substitute', sources=[row], relation=relation, symbol=m.q(RHO))
                continue
            m.substitute(mass, relation, RHO)
            row = m.substitute(row, relation, RHO)
            m.body(row, ('x',))
            key = m.expand(row)
            density, w = lambda x: 2 + x, lambda x, t: mp.exp(-t) * (1 + x**2)
            D, G, x, t = mp.mpf('0.4'), mp.mpf(3), mp.mpf('0.8'), mp.mpf('0.3')
            by_hand = (density(x) * mp.diff(lambda s: w(x, s), t) + G * mp.diff(lambda s: w(s, t), x)
                       - D * mp.diff(lambda s: density(s) * mp.diff(lambda q: w(q, t), s), x))
            zero = (lambda x, t: mp.mpf(0), ['x', 't'])
            fields = {'rho__dominio__None': (lambda x, t: density(x) * w(x, t), ['x', 't']), 'rho_s': (density, ['x']), 'D__dominio__None': (lambda x, t: D, ['x', 't']),
                      'g__dominio__None': zero, 'c__dominio__None': zero}
            self.small(residual(m.equation(key), {'x': x, 't': t, 'G': G}, fields) - by_hand, tolerance='1e-9')

    def test_data_that_break_the_mass_balance_are_refused(self):
        """v = a(t) x has div v = a(t): never zero by itself, although a(t) is a function."""
        m = Flow(('U', 'm/s'))
        m.op('declare_function', name='a', unit='1/s', dependencies=[m.q('t')])
        given = m.op('declare_velocity', sources=[LAW], symbol=m.q(V), chart='cartesian', components=[m.q('a(t)') + '*' + m.q('x'), '0', '0'], reason='Given')
        total = m.depend(m.substitute(m.total(), given, V), RHO)
        row = m.depend(m.substitute(FICK, given, V), RHO)
        self.refused(m, 'does not satisfy the recorded mass balance', 'reduce_advection', sources=[row], relation=total)

    def test_the_same_velocity_written_in_another_way(self):
        m = Flow(('U', 'm/s'), ('R_0', 'm'), ('r', 'm'))
        m.velocity(LAW, V, ('0', '0', 'U*(1 - r^2/R_0^2)'), 'cylindrical')
        m.on('energy')
        first = [e['id'] for e in m.report['equations'] if e['family'] == 'energy' and e['current']][-1]
        self.assertIsNotNone(m.velocity(first, V_E, ('0', '0', 'U*(R_0^2 - r^2)/R_0^2'), 'cylindrical'))
        with self.assertRaisesRegex(Exception, 'use the same axes'):
            m.velocity(first, V_E, ('0', '0', 'U'))

    def test_conditions_follow_the_selected_balance_only(self):
        """A law recorded on the reduced row serves the conservative one, and a renamed speed is still one velocity."""
        m = temperature(('U', '0', '0'), ('k',))
        m.op('declare_symbol', name='T_f', unit='K')
        law = next(e['id'] for e in m.report['equations'] if e['derivation']['rule'] == 'flux_law')
        relation = m.op('declare_relation', relationKind='constitutive', left=m.q(H), right=m.text('c_p*(') + m.q(T) + m.text(' - T_f)'), reason='Liquid')
        row = m.substitute(m.substitute(m.conservative, law, Q), relation, H)
        self.assertIsNotNone(m.close(row, 'inlet', 'x_lower', symbol=m.q(T), right=m.text('T_f')))
        m.op('declare_symbol', name='G', unit='kg/(m2*s)')
        m.op('declare_symbol', name='rho_0', unit='kg/m3')
        speed = m.op('declare_relation', relationKind='definition', left=m.q('U'), right=m.text('G/rho_0'), reason='Mass flux')
        row = m.substitute(m.closed, speed, 'U')
        self.assertRegex(self.text(m, m.close(row, 'outlet', 'x_upper')), r'G.*\\geq 0')

    def test_the_potential_increases_with_the_state(self):
        m = Flow(('k', 'W/(m*K)'), ('G', 'W*K/m'), ('L_0', 'm'), ('s_0', '1')).on('energy')
        m.op('declare_function', name='T', unit='K', dependencies=[m.q(a) for a in 'xyzt'])
        first = [e['id'] for e in m.report['equations'] if e['family'] == 'energy' and e['current']][-1]
        base = dict(sources=[first], symbol=m.q(Q), reason='Given')
        self.refused(m, 'decreases with', 'declare_flux_law', **base, potential='0-' + m.q(T), components=[m.text('k')])
        self.refused(m, 'decreases with', 'declare_flux_law', **base, potential='1/' + m.q(T), components=[m.text('G')])
        self.refused(m, 'uniform body', 'declare_flux_law', **base, potential=m.q(T) + '*' + m.q('x') + m.text('/L_0'), components=[m.text('k')])
        for name, unit in (('s_x', '1'), ('T_a', 'K')):
            m.op('declare_function', name=name, unit=unit, dependencies=[m.q('x')])
        self.refused(m, 'decreases with', 'declare_flux_law', **base, potential=m.q('T_a(x)') + '-' + m.q(T), components=[m.text('k')])
        key = m.op('declare_flux_law', **base, potential=m.q('s_x(x)') + '*' + m.q(T), components=[m.text('k')])
        self.assertIn('s_x(x) is positive', self.text(m, key))
        key = m.op('declare_flux_law', **base, potential=m.text('s_0*') + m.q(T), components=[m.text('k')])
        self.assertIn('0} > 0', self.text(m, key))
        self.assertIsNotNone(m.op('declare_flux_law', **base, potential='0-1/' + m.q(T), components=[m.text('G')]))

    def test_tensor_order_and_definiteness(self):
        """k_13 couples x with z, and k_23 couples y with z: the cross flux through z = 2, by hand."""
        for law, axes, slope in ((('k', 'k', 'k', '0', 'k_2', '0'), ('x', 'z'), 'x'), (('k', 'k', 'k', '0', '0', 'k_2'), ('y', 'z'), 'y')):
            m = solid(*law, chart='cartesian', axes=axes)
            wall = m.close(m.closed, 'diffusive', 'z_upper', right='0')
            value = residual(m.condition(wall), {slope: mp.mpf(3), 'z': mp.mpf(2), 'k': mp.mpf(5), 'k_2': mp.mpf(2)}, {'T': (lambda a, z: a * z, [slope, 'z'])})
            self.small(value + 2 * 2 + 5 * 3)
        m = Flow(('k', 'W/(m*K)')).on('energy')
        m.op('declare_function', name='T', unit='K', dependencies=[m.q(a) for a in 'xyzt'])
        first = [e['id'] for e in m.report['equations'] if e['family'] == 'energy' and e['current']][-1]
        self.refused(m, 'positive definite', 'declare_flux_law', sources=[first], symbol=m.q(Q), potential=m.q(T), chart='cartesian', reason='Given',      # k k - (2 k)^2 < 0
                     components=[m.text(c) for c in ('k', 'k', 'k', '2*k', '0', '0')])

    def test_a_flux_along_an_axis_that_is_not_modelled_is_said(self):
        m = temperature(('U', '0', '0'), ('k', 'k_2', 'k', 'k_12', '0', '0'), (('U', 'm/s'), ('k_2', 'W/(m*K)'), ('k_12', 'W/(m*K)')))
        self.assertIn('If those sides are insulated', ' '.join(a for e in m.report['equations'] for a in e['derivation']['assumptions']))

    def test_conditions_say_what_crosses(self):
        m = species()
        key = m.close(m.closed, 'closed', 'x_upper')
        self.assertIn('selective membrane', self.text(m, key))
        m.op('declare_symbol', name='G', unit='kg/m4')
        self.refused(m, 'not an active coordinate', 'declare_flux_condition', sources=[m.closed], domains=[m.domain], boundary='x_lower', closes='inlet',
                     symbol=m.q('rho__dominio__None(x, y, z)'), right=m.text('G*') + m.q('y'), reason='Given')
        # U is of unknown sign: the direction of the flow is a typed condition with the outward normal of the side.
        for side, closes, condition in (('x_upper', 'inlet', r'2 U \leq 0'), ('x_lower', 'outlet', r'- 2 U \geq 0')):
            with self.subTest(closes=closes):
                m = Flow(('U', 'm/s'))
                m.op('declare_symbol', name='D_1', unit='kg/(m*s)')
                row = m.substitute(LAW, m.velocity(LAW, V, ('2*U', '0', '0')), V)
                row = m.substitute(row, m.flux_law(row, J, m.q(RHO_I) + '/' + m.q(RHO), 'D_1'), J)
                m.body(row, ('x',))
                extra = {'symbol': m.q(RHO_I), 'right': '0'} if closes == 'inlet' else {}
                self.assertIn(condition, self.text(m, m.close(row, closes, side, **extra)))

    def test_a_proved_direction_needs_no_condition(self):
        m = Flow(('U', 'm/s'), ('D_1', 'kg/(m*s)'))
        row = m.substitute(LAW, m.velocity(LAW, V, ('sqrt(U^2)', '0', '0')), V)          # |U| leaves through x = 2
        row = m.substitute(row, m.flux_law(row, J, m.q(RHO_I) + '/' + m.q(RHO), 'D_1'), J)
        m.body(row, ('x',))
        self.assertNotRegex(self.text(m, m.close(row, 'outlet', 'x_upper')), r'\\[gl]eq 0')

    def test_energy_through_a_side_with_flow(self):
        m = temperature(('U', '0', '0'), ('k',))
        row = m.substitute(m.conservative, m.flux_law(m.conservative, Q, m.q(T), 'k'), Q)
        # The inlet of the temperature comes from the conservative form, and the reference state cancels: rho c U (T - T_f) - k T' = 0.
        for name in ('T_r', 'T_f'):
            m.op('declare_symbol', name=name, unit='K')
        relation = m.op('declare_relation', relationKind='constitutive', left=m.q(H), right=m.text('c_p*(') + m.q(T) + m.text(' - T_r)'), reason='Liquid')
        warm = m.substitute(row, relation, H)
        inlet = m.condition(m.close(warm, 'inlet', 'x_lower', symbol=m.q(T), right=m.text('T_f')))
        rho, c, U, k, feed = map(mp.mpf, ('1.5', '2', '1.3', '0.6', '310'))
        env = {'x': mp.mpf(0), 't': mp.mpf(1), 'rho_mixture__dominio': rho, 'c_p': c, 'U': U, 'k': k, 'T_f': feed}
        for reference in ('300', '7'):
            value = residual(inlet, {**env, 'T_r': mp.mpf(reference)}, {'T': (lambda x, t: 300 + 5 * mp.sin(x), ['x', 't'])})
            self.small(value + rho * c * U * (300 - feed) - k * 5, tolerance='1e-9')
        self.refused(m, 'reference state', 'declare_flux_condition', sources=[row], domains=[m.domain], boundary='x_upper', closes='closed', reason='Given')

    def test_heat_capacity_of_the_state_only(self):
        m = temperature(('U', '0', '0'), ('k',))
        m.op('declare_symbol', name='t_0', unit='s')
        m.op('declare_symbol', name='L_0', unit='m')
        base = dict(sources=[m.material], symbol=m.q(H), potential=m.q(T), reason='Given')
        for variable, scale in (('t', 't_0'), ('x', 'L_0')):
            self.refused(m, 'temperature alone', 'apply_heat_capacity', **base, coefficient=m.text('c_p') + '*(1 + ' + m.q(variable) + '/' + m.text(scale) + ')')
        self.assertIn('Uniform composition', ' '.join(a for e in m.report['equations'] if e['id'].endswith('.capacity') for a in e['derivation']['assumptions']))
        self.assertIn('at constant pressure', ' '.join(a for e in m.report['equations'] if e['id'].endswith('.capacity') for a in e['derivation']['assumptions']))

    def test_a_balance_without_terms_is_said(self):
        m = Flow(('U', 'm/s'))
        row = m.depend(m.substitute(m.total(), m.velocity(LAW, V, ('U', '0', '0')), V), RHO, 'x', 'y', 'z')
        m.body(row, ('x',))
        flat = m.depend(row, 'rho_mixture__dominio(x, y, z)')
        self.refused(m, 'holds identically', 'expand_spatial_operators', sources=[flat], domains=[m.domain])


class RecordTest(Checks):
    def test_blank_text_and_malformed_domains(self):
        """The same blanks as frontend/verify_transport_operations.mjs, and a located refusal for domains that are no list."""
        from core.mathematics.contract import read_definition
        m = species()
        m.close(m.closed, 'closed', 'x_upper')
        for index, field, value, refused in ((1, 'reason', '\u0085\u001c\u00a0\u3000', True), (1, 'reason', '\ufeff', False), (1, 'reason', '\u200b', False), (-1, 'domains', 1, True), (-1, 'domains', 'x', True)):
            changed = copy.deepcopy(m.draft['definition'])
            changed['operations'][index][field] = value
            with self.subTest(value=value):
                if refused:
                    self.assertRaises(MathematicsError, read_definition, changed)
                else:
                    read_definition(changed)

    def test_undo_redo_and_replay(self):
        m = temperature(('U', '0', '0'), ('k',))
        final = m.report
        self.assertEqual(fundamental_report(copy.deepcopy(m.draft))['spatial'], final['spatial'])
        draft = copy.deepcopy(m.draft)
        for _ in range(3):
            draft['definition'] = fundamental_report(draft, {'kind': 'undo'})['definition']
        for _ in range(3):
            report = fundamental_report(draft, {'kind': 'redo'})
            draft['definition'] = report['definition']
        self.assertEqual(report['equations'], final['equations'])
        self.assertEqual(report['spatial'], final['spatial'])

    def test_an_unexpanded_vector_is_located(self):
        m = Flow(('U', 'm/s'))
        row = m.substitute(FICK, m.velocity(LAW, V, ('U', '0', '0')), V)
        m.body(row, ('x', 'y', 'z'))
        block = m.report['spatial']
        self.assertIsNone(block['matematico'])
        self.assertEqual((block['adapterFindings'][0]['code'], block['adapterFindings'][0]['equationId']), ('unexpanded_vector', row))

    def test_execution_is_refused_with_a_reason(self):
        """Slices N3 and N4 execute these. Until then a flow or a direction is refused, never read as pure isotropic conduction."""
        for m in (species(), species(('U*(1 - x/L_0)', '0', '0'), (('U', 'm/s'), ('L_0', 'm'))), temperature(('U', '0', '0'), ('k',)), solid('k', 'k_2', 'k', chart='cartesian')):
            with self.assertRaises(SpatialError) as raised:
                prepare({'draft': m.draft, 'spatialExecution': None})
            self.assertTrue(raised.exception.code and str(raised.exception))

    def test_an_isotropic_flux_law_reaches_the_executor(self):
        """A wall held at 300 K that receives 100 W/m2 through 2 m of k = 2 W/(m K): 400 K on the heated side, by hand."""
        m = solid('k', axes=('x',))
        m.op('declare_condition', conditionKind='dirichlet', sources=[m.final], domains=[m.domain], boundary='x_lower', symbol=m.q('T(x)'), right=m.text('T_w'), reason='Held')
        m.close(m.closed, 'diffusive', 'x_upper', right='0-' + m.text('q_w'))
        chosen = recipe(prepare({'draft': m.draft, 'spatialExecution': None}), 4, {'k': (2, 'W/(m*K)'), 'T_w': (300, 'K'), 'q_w': (100, 'W/m2')})
        result = resolve({'draft': m.draft, 'spatialExecution': chosen})
        field = by_id(result['series'], 'field:T')['valores']
        while isinstance(field[0], list):
            field = field[0]
        self.assertAlmostEqual(field[-1], 387.5, places=6)      # centre of the last of four cells

    def test_the_sample_of_the_interface_is_current(self):
        self.assertEqual(json.loads(SAMPLE.read_text(encoding='utf8')), json.loads(json.dumps(interface_sample())))

    def test_a_row_admitted_before_keeps_its_form(self):
        """(1/r) d(r k T')/dr = 0 at r = 3: the metre is a common factor, so the row recorded since PDE-2 is not rewritten."""
        m = Flow(('k', 'W/(m*K)'), ('r', 'm')).on('energy')
        m.op('declare_function', name='T', unit='K', dependencies=[m.q(a) for a in 'xyz'])
        first = [e['id'] for e in m.report['equations'] if e['family'] == 'energy' and e['current']][-1]
        row = m.depend(m.depend(m.zero(first, V_E), RHO), U_S, 'x', 'y', 'z')
        row = m.substitute(row, m.op('declare_fourier_law', sources=[row], symbol=m.q(Q), potential=m.q('T(x, y, z)'), coefficient=m.text('k'), reason='Fourier'), Q)
        m.body(row, ('r',), 'cylindrical', ['3'], ['1'])
        key = m.op('restrict_to_boundary', sources=[m.expand(row)], domains=[m.domain], boundary='r_upper', form='value')
        self.assertNotIn(r'\mathrm{m}', m.row(key)['latex'])
        self.assertIn(r'\frac{k', m.row(key)['latex'])

    def test_documents_without_transport_keep_their_block(self):
        self.assertNotIn('transport', Deduction().report['spatial'])


if __name__ == '__main__':
    if '--write-sample' in sys.argv:
        SAMPLE.write_text(json.dumps(interface_sample(), ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf8', newline='\n')
        sys.exit()
    unittest.main()
