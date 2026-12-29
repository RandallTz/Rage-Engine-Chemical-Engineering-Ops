"""Winding heat of an electric motor, deduced and solved with its rigid rotor (rotor_winding_inputs).

    V = R I + k omega, tau = k I   =>   V I - omega tau = R I^2   =>   dU/dt = R I^2 + Q

    python -m pytest -q tests/test_rotor_winding_heat.py
"""
import copy

import numpy as np
import pytest
import sympy as sp

from core.compilador import resolver, template_lowering
from core.compilador.compilador import AdmissionError
from core.compilador.derived import DerivedSystem
from core.compilador.derived_graph import LoweringError
from rotor_winding_inputs import DATA, ROTOR, WINDING, author, reference, select
from test_compiled_templates import forget, store, text  # noqa: F401 (store is a fixture)

q = lambda name: sp.Function(name)(sp.Symbol('t', real=True))
CASES = {'start': {}, 'braking': {'omega0': 400., 'temperature0': 330.}, 'reversed-supply': {'supply': -24., 'omega0': 150.}}


@pytest.fixture(scope='module')
def recorded():
    return author()


@pytest.fixture(scope='module', params=CASES, ids=str)
def solved(request, recorded):
    data = {**DATA, **CASES[request.param]}
    result = resolver(select(*recorded, data))
    assert result['estado'] == 'resuelto', result['procedencia'].get('mensaje')
    return data, result, {s['nombre'].removesuffix('(t)'): np.array(s['valores'], dtype=float) for s in result['series']}


def test_the_winding_heat_is_deduced(recorded):
    a, out = recorded
    equation = lambda key: a.result.graph.nodes[out[key]].equation
    current, resistance = q('windingCurrent'), a.result.introduced['windingResistance']
    loss, heating = equation('loss'), equation('winding')
    assert sp.expand(loss.rhs - resistance * current**2) == 0
    assert sp.expand(loss.lhs - q('windingVoltage') * current + q('motor_torque__' + ROTOR) * q('omega__' + ROTOR)) == 0
    assert not heating.rhs.has(q('omega__' + ROTOR), q('windingVoltage')) and sp.expand(heating.rhs).coeff(current, 2) == resistance


def test_speed_current_and_temperature_match_the_closed_form(solved):
    data, _, series = solved
    exact = reference(np.linspace(0, data['tf'], 201), data)
    np.testing.assert_allclose(series['omega__' + ROTOR], exact['omega'], rtol=1e-8, atol=1e-7)
    np.testing.assert_allclose(series['windingCurrent'], exact['current'], rtol=1e-8, atol=1e-7)
    np.testing.assert_allclose(series['windingTemperature'], exact['temperature'], rtol=1e-9)


def test_the_supply_is_shaft_power_plus_winding_heat(solved):
    data, result, series = solved
    current, heat = series['windingCurrent'], data['resistance'] * series['windingCurrent']**2
    np.testing.assert_allclose(series['suppliedPower'], series['shaftPower'] + heat, rtol=1e-10, atol=1e-8)
    assert (heat >= 0).all() and max(abs(c['valor']) / c['tolerancia'] for c in result['verificaciones']) < 1
    # The rotor keeps no heat: its internal energy does not change when the current or the speed reverses.
    assert np.ptp(series['U__' + ROTOR]) < 1e-3
    if data['omega0'] == 400.:
        assert current[0] < 0 < current[-1]                    # it starts as a generator, and the winding heats all the same


def test_the_notice_names_the_supply_and_the_winding_heat(solved):
    notices = {n['torque']: n for n in solved[1]['procedencia']['compilation']['derivedExecution']['contactPowers']}
    motor = notices['motor_torque']
    assert motor['share'] == 1 and motor['ownerId'] == ROTOR
    for text in ('Voltage', 'windingCurrent', 'winding heat', 'windingResistance/torqueConstant**2'):
        assert text in motor['message'], motor['message']
    assert notices['fluid_torque']['share'] == notices['bearing_torque']['share'] == 1       # the driven machine is not modelled


@pytest.mark.parametrize('extra, value', [({'shaft_sign': 1}, None), ({'torque': 'secondConstant'}, .11)], ids=['reversed-work', 'second-constant'])
def test_a_wrong_first_law_is_refused_before_the_run(extra, value):
    a, out = author(**extra)
    with pytest.raises(LoweringError) as caught:
        resolver(select(a, out, torque=extra.get('torque', 'torqueConstant'), torque_value=value))
    assert caught.value.diagnostics[0]['code'] == 'rotor_interface_power', caught.value


def test_a_first_law_without_the_fixed_part_of_the_heat_is_refused(monkeypatch):
    """F-1 of the review: V I - V^2/R - omega tau changes with the speed exactly as R I^2, and cooled the winding."""
    import rotor_winding_inputs as inputs
    relation = inputs.Author.relation
    def edited(self, left, right, reason, *args, **kwargs):
        return relation(self, left, right + ('-windingVoltage^2/windingResistance' if reason.startswith('Poynting') else ''), reason, *args, **kwargs)
    monkeypatch.setattr(inputs.Author, 'relation', edited)
    with pytest.raises(LoweringError, match='of its supply') as caught:
        resolver(select(*author()))
    assert caught.value.diagnostics[0]['code'] == 'rotor_interface_power'


def test_a_negative_resistance_is_refused(recorded):
    with pytest.raises(AdmissionError, match='windingResistance'):
        resolver(select(*recorded, {'resistance': -.8}))


def test_the_notice_and_the_rates_survive_the_store(recorded, store):  # noqa: F811
    folder, counted = store
    source = select(*recorded, DATA)
    direct = DerivedSystem(copy.deepcopy(source))
    for _ in range(2):                                                          # written, then read
        forget()
        plan = template_lowering.compile_template(source)
        assert plan.contact_powers == direct.contact_powers and text(plan.report) == text(direct.report)
        assert plan.rhs(0., plan.initial()).tolist() == direct.rhs(0., direct.initial()).tolist()
    assert counted('unencodable') == 0 and counted('hits') >= 1
