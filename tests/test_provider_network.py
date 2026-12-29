"""Liquid properties from the declared package and friction laws admitted only in their range (F6).

The references below are written with literal coefficients and do not import the Engine.

    python -m pytest -q tests/test_provider_network.py
"""
import copy
import functools
import math

import numpy as np
import pytest
import sympy as sp
from scipy.integrate import solve_ivp
from scipy.optimize import brentq

import provider_network_inputs as inputs
from core.compilador import resolver
from core.compilador.compilador import AdmissionError
from core.compilador.derived import DerivedSystem
from core.compilador.derived_graph import LoweringError
from core.compilador.steady import SteadySystem
from core.mathematics.dimensions import catalog
from core.modelo.equation_workbench import build
from core.termodinamica.liquid_properties import PropertyError, liquid_law
from test_compiled_templates import forget, store, text  # noqa: F401 (store is a fixture)
from provider_network_inputs import DATA, LAMINAR, PACKAGE, author, select

WATER, ETHANOL = '7732-18-5', '64-17-5'
DENSITY = {WATER: 997.0642571373307, ETHANOL: 785.1620202880626}     # kg/m3 at 298.15 K, literal


# ---------------------------------------------------------------- independent reference

def viscosity(cas, t):
    c = {WATER: (-52.843, 3703.6, 5.866, -5.879e-29, 10.), ETHANOL: (7.875, 781.98, -3.0418, 0., 0.)}[cas]
    return math.exp(c[0] + c[1]/t + c[2]*math.log(t) + c[3]*t**c[4])


def acceleration(data, flow, upstream):
    """(L/A) dF/dt = p_1 - p_2 + rho g (z_1 - z_2) - (f L/D + K) F|F|/(2 rho A^2)."""
    rho = DENSITY[data['cas']]
    area, mu = math.pi*data['diameter']**2/4, viscosity(data['cas'], data['temperature'])
    re = 4*abs(flow)/(math.pi*data['diameter']*mu)
    f = 64/re if data['friction'] == 'laminar' else .316*re**-.25
    loss = (f*data['length']/data['diameter'] + data['loss'])*flow*abs(flow)/(2*rho*area**2)
    head = upstream - data['dischargePressure'] + rho*data['gravity']*(data['top'] - data['bottom'])
    return area/data['length']*(head - loss), re


def drained(data, lower):
    """Time at which the Reynolds number leaves the range of the law, and the trajectory until then."""
    def rate(_, y):
        level = data['gravity']*y[1]/data['section']
        return [acceleration(data, y[0], data['surfacePressure'] + level)[0], -y[0]]
    leaves = lambda t, y: acceleration(data, y[0], 0.)[1] - lower
    leaves.terminal, leaves.direction = True, -1
    return solve_ivp(rate, (0, data['tf']), [data['flow0'], data['mass']], events=leaves, rtol=1e-11, atol=1e-13, method='DOP853', dense_output=True)


@functools.lru_cache(maxsize=None)
def recorded(mode, kind='blasius', without=()):
    return author(mode, DATA if kind == 'blasius' else LAMINAR, without)


def model(mode, data=DATA, *, without=(), constants=None):
    return select(*recorded(mode, data['friction'], without), mode, data, constants)


def values(result):
    return {s['nombre'].removesuffix('(t)'): np.array(s['valores'], dtype=float) for s in result['series']}


def refusal(document, mode='inertial'):
    """(code, equation, message) of the refusal before the run."""
    with pytest.raises((LoweringError, AdmissionError)) as caught:
        (SteadySystem if mode == 'steady' else DerivedSystem)(document)
    row = caught.value.diagnostics[0]
    return row['code'], (row.get('equationIds') or [row.get('equationId')])[0], str(caught.value)


# ---------------------------------------------------------------- properties

@pytest.mark.parametrize('cas,density,mu', [(WATER, 997.05, 8.90e-4), (ETHANOL, 785.1, 1.074e-3)])
def test_the_laws_give_measured_values_at_25_degrees(cas, density, mu):
    """Handbook values; the correlation of Perry is within 3 %."""
    assert liquid_law('density', PACKAGE, cas).value(298.15) == pytest.approx(density, rel=5e-3)
    law = liquid_law('viscosity', PACKAGE, cas)
    assert law.value(298.15) == pytest.approx(mu, rel=3e-2) and law.value(298.15) == pytest.approx(viscosity(cas, 298.15), rel=1e-12)


def test_a_law_says_what_it_does_not_know():
    for arguments, code in ((('viscosity', PACKAGE, '0-0-0'), 'property_component'), (('density', 'srk-public', WATER), None), (('colour', PACKAGE, WATER), 'property_unknown')):
        with pytest.raises(PropertyError) as caught:
            liquid_law(*arguments)
        assert code is None or caught.value.code == code
    with pytest.raises(PropertyError, match='273.16 K to 646.15 K'):
        liquid_law('viscosity', PACKAGE, WATER).value(260.)


# ---------------------------------------------------------------- runs

def test_the_run_stops_where_the_flow_leaves_the_range_of_the_friction_law():
    exact, result = drained(DATA, 4000.), resolver(model('inertial'))
    found = values(result)
    leave = exact.t_events[0][0]
    assert 5 < leave < DATA['tf'] - 5
    assert result['estado'] != 'resuelto', 'The run went on outside the range.'
    times = np.array(result['ejes'][0]['valores'], dtype=float)
    assert times[-1] == pytest.approx(leave, abs=1e-3)
    assert found['reynolds'].min() >= 4000*(1 - 1e-6)
    np.testing.assert_allclose(found['q__in__1'], exact.sol(np.minimum(times, leave))[0], rtol=0, atol=1e-6)
    np.testing.assert_allclose(found['m__tank__1'], exact.sol(np.minimum(times, leave))[1], rtol=0, atol=1e-6)
    assert 'operation.' in str(result['eventos']) + str(result['procedencia'])


def test_the_steady_flow_with_the_blasius_law():
    data = {**DATA, 'reservoirPressure': 111000.}
    exact = brentq(lambda f: acceleration(data, f, data['reservoirPressure'])[0], .1, 2., xtol=1e-14)
    result = resolver(model('steady', data))
    assert result['estado'] == 'resuelto' and values(result)['q__in__1'] == pytest.approx(exact, rel=1e-9)


def test_the_steady_laminar_flow_is_that_of_hagen_and_poiseuille():
    result = resolver(model('steady', LAMINAR))
    assert result['estado'] == 'resuelto', result['procedencia'].get('mensaje')
    rho = DENSITY[ETHANOL]
    drop = LAMINAR['reservoirPressure'] - LAMINAR['dischargePressure']
    exact = rho*math.pi*LAMINAR['diameter']**4*drop/(128*viscosity(ETHANOL, 298.15)*LAMINAR['length'])
    found = values(result)
    assert found['q__in__1'] == pytest.approx(exact, rel=1e-9) and 100 < found['reynolds'] < 2100


def test_a_steady_answer_outside_the_range_is_not_published():
    with pytest.raises(LoweringError) as caught:
        resolver(model('steady', {**LAMINAR, 'reservoirPressure': 125000.}))        # Re about 6000 by 64/Re
    row = caught.value.diagnostics[0]
    assert row['code'] == 'nonlinear_domain' and row['equationIds'][0].startswith('operation.') and '2100' in str(caught.value)


# ---------------------------------------------------------------- refusals

def test_a_run_does_not_start_outside_the_range():
    code, equation, message = refusal(model('inertial', {**DATA, 'flow0': .02}))     # Re about 1400
    assert code == 'INITIALIZATION_OUT_OF_DOMAIN' and 'reynolds' in message and '(equation operation.' in message


@pytest.mark.parametrize('mode', ['inertial', 'steady'])
@pytest.mark.parametrize('without,expected', [('friction range', 'friction_range_missing'), ('temperature range', 'provider_range_missing')])
def test_a_law_without_its_range_is_refused(mode, without, expected):
    code, equation, message = refusal(model(mode, without=(without,)), mode)
    assert code == expected and equation.startswith('operation.')


@pytest.mark.parametrize('mode', ['inertial', 'steady'])
def test_a_temperature_outside_the_viscosity_law_is_refused(mode):
    code, equation, message = refusal(model(mode, {**DATA, 'temperature': 270.}), mode)
    assert 'temperature' in message, (code, message)


@pytest.mark.parametrize('constant,value', [('molarVolumeConstant', 1.9e-5), ('molarMassConstant', .02), ('viscosityUnitConstant', 1.1)])
def test_a_datum_that_contradicts_the_provider_is_refused(constant, value):
    assert refusal(model('inertial', constants={constant: value}))[0] == 'provider_law_mismatch'


def wrong(change):
    def edit(kind, fields):
        change(kind, fields)
        return fields
    return refusal(select(*author('inertial', DATA, edit=edit), 'inertial', DATA))[0]


def test_a_wrong_copy_of_a_law_is_refused():
    def coefficient(kind, fields):
        if fields.get('left') == 'frictionFactor': fields['right'] = fields['right'].replace('0.316', '0.36')
    def wider(kind, fields):
        if kind == 'declare_domain' and fields['symbol'] == 'reynolds': fields['lower'] = '100'
    def other_number(kind, fields):
        if fields.get('left') == 'reynolds': fields['right'] = fields['right'].replace('4*', '2*')
    assert wrong(coefficient) == 'provider_law_mismatch'
    assert wrong(wider) == 'friction_range_missing'
    assert wrong(other_number) == 'friction_reynolds_mismatch'


def test_a_law_of_ones_own_also_needs_the_range():
    """The regime check does not depend on the source: a factor that follows the flow declares where it holds."""
    def own(kind, fields):
        if fields.get('left') == 'frictionFactor': fields['source'] = {'kind': 'empirical correlation', 'citation': 'Test data', 'validRange': 'Turbulent flow'}
        return fields
    accepted = select(*author('inertial', DATA, edit=own), 'inertial', DATA)
    assert DerivedSystem(accepted).momentum_paths == ['drainline']
    assert refusal(select(*author('inertial', DATA, ('friction range',), own), 'inertial', DATA))[0] == 'friction_range_missing'


OWN = {'kind': 'empirical correlation', 'citation': 'Test data', 'validRange': 'Turbulent flow'}


def as_unknown(document, name='frictionFactor(t)'):
    """The same document with one reconstruction moved to the algebraic unknowns of the steady run."""
    selection, replayed = document['motores']['derivedExecution'], build(document)
    ids = {str(q): key for key, q in {**catalog(replayed.graph, replayed.units), **replayed.introduced}.items()}
    row = next(r for r in selection['reconstructions'] if r['quantityId'] == ids[name])
    selection['reconstructions'].remove(row); selection['algebraic'].append(row); selection['unknowns'].append(ids[name])
    datum = lambda key, value: inputs.datum(document, 'unknown.' + key, value, '1')
    selection['nonlinear']['variables'][ids[name]] = {'seedDataId': datum('seed', .03), 'lowerDataId': datum('lower', 1e-4), 'upperDataId': datum('upper', 10.), 'scaleDataId': datum('scale', .03)}
    selection['nonlinear']['residualScales'][row['equationId']] = datum('residual', .03)
    return document


def own_law(kind, fields):
    if fields.get('left') == 'frictionFactor': fields['source'] = OWN
    return fields


@pytest.mark.parametrize('without,expected', [(('friction range',), 'friction_range_missing'), ((), None)])
def test_a_factor_that_is_an_unknown_is_followed_through_its_row(without, expected):
    """F-2 (a) of the review: Blasius as an algebraic unknown ran at Re = 316 without a range."""
    document = as_unknown(select(*author('steady', DATA, without, own_law), 'steady', DATA))
    if expected:
        assert refusal(document, 'steady')[0] == expected
    else:
        found = values(resolver(document))
        assert found['q__in__1'] == pytest.approx(brentq(lambda f: acceleration(DATA, f, DATA['reservoirPressure'])[0], .1, 2., xtol=1e-14), rel=1e-9)


def test_an_implicit_friction_law_is_followed_through_its_row():
    """Colebrook in a smooth pipe holds the factor on both sides."""
    def colebrook(kind, fields):
        if fields.get('left') == 'frictionFactor':
            fields.update(source=OWN, left='frictionFactor*log(reynolds*frictionFactor/2.51)^2', right='1.3')
        return fields
    session, out = author('steady', DATA, ('friction range',), colebrook)
    assert refusal(as_unknown(select(session, out, 'steady', DATA)), 'steady')[0] == 'friction_range_missing'


def in_the_local_coefficient(mode, data, without, implicit=False):
    """The friction law written in K = f L/D, with f = 0; `implicit`: through another unknown that no relation isolates."""
    def zero(kind, fields):
        if fields.get('left') == 'frictionFactor': fields.update(right='0', source=OWN)
        return fields
    session, out = author(mode, data, without, zero)
    K, D, L = (inputs.constant(name + '__' + inputs.PATH) for name in 'KDL')
    if implicit:
        session.append('declare_function', 'momentum', name='drag', unit='1', dependencies=[session.q(sp.Symbol('t', real=True))])
        law = session.append('declare_relation', 'momentum', left='drag*reynolds^0.25', right='0.316', relationKind='constitutive', source=OWN, reason='Test')
        out['reconstruct'].append((sp.Function('drag')(sp.Symbol('t', real=True)), law))
    row = session.append('declare_relation', 'momentum', left=session.q(K), right=f'{"drag" if implicit else "0.316/reynolds^0.25"}*{session.q(L)}/{session.q(D)}', relationKind='constitutive', source=OWN, reason='Test')
    out['reconstruct'].append((K, row))
    document = select(session, out, mode, data)
    replayed = build(document)
    document['motores']['derivedExecution']['parameters'].pop(next(key for key, q in catalog(replayed.graph, replayed.units).items() if q == K))
    return document


@pytest.mark.parametrize('mode', ['inertial', 'steady'])
def test_a_law_in_the_local_loss_coefficient_needs_the_range_too(mode):
    """F-2 (b) of the review."""
    code, equation, message = refusal(in_the_local_coefficient(mode, DATA, ('friction range',)), mode)
    assert code == 'friction_range_missing' and equation.startswith('operation.') and 'K__drainline' in message
    accepted = in_the_local_coefficient(mode, DATA, ())
    (SteadySystem if mode == 'steady' else DerivedSystem)(accepted)


def test_a_coefficient_is_followed_through_another_unknown_with_an_implicit_law():
    document = as_unknown(in_the_local_coefficient('steady', DATA, ('friction range',), implicit=True), 'drag(t)')
    code, _, message = refusal(document, 'steady')
    assert code == 'friction_range_missing' and 'K__drainline' in message


def test_a_liquid_that_would_boil_is_refused():
    """F-4 of the review: the vapour pressure of water at 450 K is 9.3 bar."""
    code, _, message = refusal(model('inertial', {**DATA, 'temperature': 450.}))
    assert code == 'provider_not_liquid' and '101325' in message
    pressed = {'surfacePressure': 1.2e6, 'dischargePressure': 1.2e6}
    assert DerivedSystem(model('inertial', {**DATA, 'temperature': 450., 'flow0': .05, **pressed})).provider_laws


def test_the_law_of_a_pure_liquid_is_not_used_for_a_mixture():
    from core.compilador import provider_admission
    system = DerivedSystem(model('inertial'))
    system.model['componentes'].append({'id': 2, 'nombre': 'Ethanol', 'simbolo': 'E', 'identidadQuimica': {'cas': ETHANOL}})
    next(v for v in system.model['volumenes'] if v['id'] == inputs.PATH)['componenteIds'].append(2)
    with pytest.raises(LoweringError) as caught:
        provider_admission.check(system)
    assert caught.value.diagnostics[0]['code'] == 'provider_component_mismatch'


# ---------------------------------------------------------------- prepared templates

def test_a_prepared_template_checks_the_data_of_each_instance():
    from core.compilador.template_lowering import bind_stage, compile_template
    good = model('inertial')
    plan = compile_template(good)
    assert plan.provider_laws is True
    stage = bind_stage(plan, {'model': copy.deepcopy(good)})
    np.testing.assert_array_equal(stage.rhs(0., stage.initial()), DerivedSystem(good).rhs(0., stage.initial()))
    with pytest.raises(LoweringError) as caught:
        bind_stage(plan, {'model': model('inertial', constants={'molarMassConstant': .02})})
    assert caught.value.diagnostics[0]['code'] == 'provider_law_mismatch'


def test_the_provider_laws_survive_the_store(store):  # noqa: F811
    from core.compilador.template_lowering import compile_template
    folder, counted = store
    source = model('inertial')
    direct = DerivedSystem(copy.deepcopy(source))
    for _ in range(2):
        forget()
        plan = compile_template(source)
        assert plan.provider_laws is True and text(plan.report) == text(direct.report)
        assert plan.rhs(0., plan.initial()).tolist() == direct.rhs(0., direct.initial()).tolist()
    assert counted('unencodable') == 0 and counted('hits') >= 1
