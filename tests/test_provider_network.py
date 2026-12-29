"""Liquid properties from the declared package and friction laws admitted only in their range (F6).

The references below are written with literal coefficients and do not import the Engine.

    python -m pytest -q tests/test_provider_network.py
"""
import copy
import functools
import math

import numpy as np
import pytest
from scipy.integrate import solve_ivp
from scipy.optimize import brentq

from core.compilador import resolver
from core.compilador.compilador import AdmissionError
from core.compilador.derived import DerivedSystem
from core.compilador.derived_graph import LoweringError
from core.compilador.steady import SteadySystem
from core.termodinamica.liquid_properties import PropertyError, liquid_law
from test_compiled_templates import forget, store, text  # noqa: F401 (store is a fixture)
from provider_network_inputs import DATA, LAMINAR, PACKAGE, author, select

WATER, ETHANOL = '7732-18-5', '64-17-5'


# ---------------------------------------------------------------- independent reference

def viscosity(cas, t):
    c = {WATER: (-52.843, 3703.6, 5.866, -5.879e-29, 10.), ETHANOL: (7.875, 781.98, -3.0418, 0., 0.)}[cas]
    return math.exp(c[0] + c[1]/t + c[2]*math.log(t) + c[3]*t**c[4])


def acceleration(data, flow, upstream):
    """(L/A) dF/dt = p_1 - p_2 + rho g (z_1 - z_2) - (f L/D + K) F|F|/(2 rho A^2)."""
    rho = {WATER: 997.0642571373307, ETHANOL: None}[data['cas']] or liquid_law('density', PACKAGE, ETHANOL).value(298.15)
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
    rho = liquid_law('density', PACKAGE, ETHANOL).value(298.15)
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
