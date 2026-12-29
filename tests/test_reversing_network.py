"""Flow that may reverse in a constrained liquid network (reversing_network_inputs), F6.

The direction of the middle branch of the three-reservoir problem is a result. One recorded deduction serves both
directions: the friction keeps loss = r F |F| and each stream carries the state of the region that it leaves.
Every number is compared with reversing_network_reference, which does not import the Engine.

    python -m pytest -q tests/test_reversing_network.py
"""
import copy
import functools

import numpy as np
import pytest
import sympy as sp

import reversing_network_reference as reference
from core.compilador import resolver
from core.compilador.dae import interval
from core.mathematics import magnitudes
from test_compiled_templates import forget, store, text  # noqa: F401 (store is a fixture)
from reversing_network_inputs import DATA, PATHS, author, select

PATH_NAMES = list(PATHS)
STEADY = {  # pressure of each reservoir [Pa]; the direction of the supply, middle and drain paths that follows
    'as-drawn': ({}, (1, 1, 1)), 'middle-reversed': ({'middle': 125000.}, (1, -1, 1)),
    'supply-reversed': ({'upper': 90000., 'middle': 140000.}, (-1, -1, 1)),
    'only-the-discharge-feeds': ({'upper': 90000., 'middle': 95000., 'discharge': 190000.}, (-1, 1, -1))}


@functools.lru_cache(maxsize=None)
def recorded(mode):
    return author(mode)


def solve(mode, data):
    result = resolver(select(*recorded(mode), mode, data))
    assert result['estado'] == 'resuelto', result['procedencia'].get('mensaje')
    assert all(abs(c['valor']) <= c['tolerancia'] for c in result['verificaciones'])
    return {s['nombre'].removesuffix('(t)'): np.array(s['valores'], dtype=float) for s in result['series']}


# ---------------------------------------------------------------- deduction

@pytest.mark.parametrize('mode', ['steady', 'quasi_steady', 'inertial'])
def test_the_magnitude_stays_in_every_path_that_may_reverse(mode):
    session, out = recorded(mode)
    for path, flow in out['flow'].items():
        row = session.result.graph.nodes[out['path'][path]].equation
        declared = mode == 'quasi_steady' and path != 'middleline'
        assert (row.has(sp.Abs(flow))) is not declared, (path, row)
        premises = [p.domain for p in session.result.graph.domains.values() if p.quantity == flow]
        assert premises == (['positive'] if declared else [])
        if not declared:                                        # friction changes sign with the flow
            r = sp.Dummy(real=True)
            friction = sp.expand((row.rhs - row.rhs.xreplace({sp.Abs(flow): 0})).xreplace({flow: r}))
            assert friction != 0 and sp.expand(friction + friction.xreplace({r: -r})) == 0


def test_the_total_flow_of_a_path_follows_from_its_component_flows():
    """q_1 + q_2 = F is deduced from the donor law of each component, in both directions."""
    session, out = recorded('inertial')
    row = session.result.graph.nodes[out['junction']].equation
    assert row.rhs.free_symbols | row.rhs.atoms(sp.core.function.AppliedUndef) == {sp.Symbol('t', real=True), *out['flow'].values()}
    kinds = {op.get('relationKind') for op in session.definition['operations'] if op['kind'] == 'declare_relation'}
    assert kinds == {'constraint', 'definition', 'constitutive'}


# ---------------------------------------------------------------- steady

@pytest.mark.parametrize('case', STEADY)
def test_steady_flows_and_enthalpies_in_every_direction(case):
    pressures, signs = STEADY[case]
    data = copy.deepcopy(DATA)
    data['pressure'].update(pressures)
    exact, found = reference.steady(data), solve('steady', data)
    streams = {path: found[f'q__{PATHS[path][0]}__1'] for path in PATHS}
    assert tuple(int(np.sign(f)) for f in streams.values()) == signs
    for path in PATHS:
        assert streams[path] == pytest.approx(exact['flow'][path], rel=1e-9)
        assert found['enthalpy_' + path] == pytest.approx(exact['path'][path], rel=1e-9)
        assert found['dissipation_' + path] > 0
    assert found['pressure_junction'] == pytest.approx(exact['pressure'], rel=1e-9)
    assert found['enthalpy_junction'] == pytest.approx(exact['junction'], rel=1e-9)


# ---------------------------------------------------------------- dynamic

@pytest.mark.parametrize('mode', ['quasi_steady', 'inertial'])
def test_the_middle_branch_reverses_during_the_run(mode):
    times = np.linspace(0, DATA['tf'], 121)
    exact, found = reference.dynamic(DATA, times, mode == 'inertial'), solve(mode, DATA)
    for path in PATHS:
        np.testing.assert_allclose(found['flow_' + path], exact['flow'][path], rtol=0, atol=2e-6, err_msg=path)
        assert (found['dissipation_' + path] >= 0).all()
    for i, name in enumerate(('m__upper__1', 'm__upper__2', 'm__middle__1', 'm__middle__2')):
        np.testing.assert_allclose(found[name], exact['mass'][i], rtol=0, atol=2e-5, err_msg=name)
    np.testing.assert_allclose(found['pressure_junction'], exact['pressure'], rtol=1e-7)
    middle = found['flow_middleline']
    assert middle[0] > 0 > middle[-1] and 14 < reference.turning_time(times, middle) < 18
    # The stream takes the composition of the junction, then that of the tank, and the junction that of its feeds.
    share = found['q__b1__2'] / np.where(middle == 0, np.nan, middle)
    np.testing.assert_allclose(share, np.where(middle > 0, found['fraction_junction_2'], found['fraction_middle_2']), rtol=1e-9)
    assert np.ptp(found['fraction_upper_2']) < 1e-9 and np.ptp(found['fraction_junction_2'][middle > .05]) < 1e-9 < found['fraction_junction_2'][-1] - .012


def test_a_prepared_network_is_the_same_with_the_store(store):  # noqa: F811
    from core.compilador.derived import DerivedSystem
    from core.compilador.template_lowering import compile_template
    folder, counted = store
    source = select(*recorded('quasi_steady'), 'quasi_steady', DATA)
    direct = DerivedSystem(copy.deepcopy(source))
    for _ in range(2):
        forget()
        plan = compile_template(source)
        assert text(plan.report) == text(direct.report)
        np.testing.assert_array_equal(plan.rhs(0., plan.initial()), direct.rhs(0., direct.initial()))
    assert counted('unencodable') == 0


# ---------------------------------------------------------------- the algebra of magnitudes

x, y = sp.symbols('x y', real=True)


def test_a_consequence_is_proved_with_the_magnitude_as_an_independent_quantity():
    seen = {}
    first = magnitudes.generic(x*sp.Abs(x) + sp.Abs(y)**sp.Rational(7, 4), seen)
    assert not first.has(sp.Abs) and magnitudes.generic(sp.Abs(x), seen) in seen.values()
    assert magnitudes.admitted(sp.sqrt(sp.Abs(x))) == sp.Abs(x) and magnitudes.admitted(sp.sqrt(x)) is None
    assert magnitudes.admitted(sp.Max(x, y)) is None


def test_the_jacobian_of_a_signed_square_is_continuous():
    f = sp.Function('F')(sp.Symbol('t', real=True))
    row = magnitudes.jacobian([3*f*sp.Abs(f) + y, f - y], [f, y])
    assert row == sp.Matrix([[6*sp.Abs(f), 1], [1, -1]])


def test_intervals_of_magnitudes_are_bounds():
    box = {x: (sp.Integer(-2), sp.Integer(3)), y: (sp.Integer(2), sp.Integer(5))}
    assert interval(sp.Abs(x), box) == (0, 3) and interval(sp.Abs(-y), box) == (2, 5) and interval(sp.sign(x), box) == (-1, 1)
    low, high = interval(sp.Abs(y)**sp.Rational(7, 4), box)
    assert low**4 <= 2**7 and high**4 >= 5**7 and float(high - low) == pytest.approx(5**1.75 - 2**1.75)
    with pytest.raises(ValueError):
        interval(sp.sqrt(x), box)
    with pytest.raises(ValueError):
        interval(sp.Abs(x)**sp.Rational(-1, 4), box)


@pytest.mark.parametrize('expression', [x/(x + y) + y/(x + y)**2 - x, 1/(1/x + 1/y), (x + y)**2/(x + y) - x - y, (x**2 - y**2)/(x - y)**2 - (x + y)/(x - y), 3*x**-3])
def test_the_numerator_differs_from_the_reduced_one_by_denominator_factors(expression):
    found, (above, below) = magnitudes.numerator(expression), sp.fraction(sp.cancel(expression))
    if above == 0:
        assert found == 0
        return
    extra = sp.cancel(found/above)
    assert sp.denom(extra).is_number                             # a polynomial multiple of the reduced numerator
    for x0, y0 in ((2, 5), (-3, 7), (4, -1)):                    # that does not vanish where the expression is defined
        assert extra.subs({x: x0, y: y0}) != 0


def test_the_derivative_of_a_magnitude_has_its_units_and_records_where_it_exists():
    """F-5 (b) of the review: the closure row could not be differentiated in time (a misleading dimension error)."""
    from core.mathematics.dimensions import dimension
    from core.mathematics.graph import EquationGraph
    time = sp.Symbol('t', real=True); flow, loss, r = sp.Function('F')(time), sp.Function('loss')(time), sp.Symbol('r')
    units = {time: 's', flow: 'kg/s', loss: 'Pa', r: 'Pa*s^2/kg^2'}
    graph = EquationGraph({})
    graph.add('signed', loss, r * flow * sp.Abs(flow), 'Loss')
    graph.differentiate('signed.rate', 'signed', time, 'Differentiate')
    node = graph.nodes['signed.rate']
    assert sp.expand(node.equation.rhs - 2 * r * sp.Abs(flow) * flow.diff(time)) == 0
    assert not any(isinstance(p, sp.Ne) for p in node.predicates)                    # F |F| is differentiable at zero
    assert dimension(node.equation.rhs, units) == dimension(node.equation.lhs, units)
    graph.add('size', loss, sp.Abs(flow), 'Magnitude alone')
    graph.differentiate('size.rate', 'size', time, 'Differentiate')
    node = graph.nodes['size.rate']
    assert node.equation.rhs == sp.sign(flow) * flow.diff(time) and dimension(node.equation.rhs, units) == {'M': 1, 'T': -2}
    assert sp.Ne(flow, 0, evaluate=False) in node.predicates                         # a corner, recorded as a condition
