"""Winding heat of an electric motor in the power check of rigid rotors: the algebra, without journals or integration.

    V = R I + k omega,  tau = k I   =>   V I = omega tau + R I^2

The winding region receives V I and delivers omega tau to the rotor. Every sign and factor of that first law is tried.
The same motor runs through the Engine in test_rotor_winding_heat.py.
"""
import pytest
import sympy as sp

from core.compilador.derived_graph import LoweringError
from test_rotor_admission import MOTOR, Q, S, T, V, W, bearing, c, fn, load, motor, rejected, shares, t, w

U, I, back = fn('windingVoltage'), fn('windingCurrent'), fn('backVoltage')
supply, ohm, km, ke = sp.symbols('supplyVoltage windingResistance torqueConstant speedConstant', real=True)
DATA = {supply: 24, ohm: .8, km: .11, ke: .11, c: 2e-4}
UNITS = {U: 'V', I: 'A', back: 'V', supply: 'V', ohm: 'ohm', km: 'N*m/A', ke: 'V*s'}
MOTOR_LAWS = {motor: km * I, I: (U - back) / ohm, back: km * w, U: supply, load: c * w * 4, bearing: c * w}
FAN = {('r', 'fluid_torque'): 1., ('r', 'bearing_torque'): 1.}                       # the driven machine is not modelled
ROWS = {'r': S('r'), 'm': V('m') + W('m') + Q('m')}
OUT = {Q('m'): -5 * (T - 300)}


def winding(source, work, laws=(), data=(), domains={ohm: 'positive'}, **extra):
    changes = {V('m'): source, W('m'): work, **OUT}
    found = shares(changes, ROWS, rotors=('r',), laws={**MOTOR_LAWS, **dict(laws)}, values={**DATA, **dict(data)}, units=UNITS, domains=domains, **extra)
    return found


def wrong(match, source, work, laws=(), data=(), **extra):
    with pytest.raises(LoweringError, match=match) as caught:
        winding(source, work, laws, data, **extra)
    assert caught.value.diagnostics[0]['code'] == 'rotor_interface_power', caught.value


@pytest.fixture(autouse=True)
def only_two_volumes(monkeypatch):
    import test_rotor_admission as shared
    monkeypatch.setattr(shared, 'ROWS', {})
    monkeypatch.setattr(shared, 'RIGHT', {})


@pytest.mark.parametrize('source, work', [
    (U * I, -w * motor), (U * I - w * motor, 0), (ohm * I**2, 0), (ohm * I**2 + back * I, -w * motor), (supply * I, -km * I * w)],
    ids=['supply-minus-shaft', 'as-one-source', 'resistance-heat', 'both-parts', 'data-form'])
def test_the_winding_heat_is_admitted_in_every_equal_form(source, work):
    assert winding(source, work) == {MOTOR: 1., **FAN}


@pytest.mark.parametrize('source, work', [
    (U * I, w * motor), (U * I, 0), (-U * I, -w * motor), (2 * U * I, -w * motor), (U * I, -2 * w * motor), (U * I / 2, -w * motor),
    (-ohm * I**2, 0), (2 * ohm * I**2, 0), (ohm * I**2, -w * motor), (ohm * I**2 + w * motor, 0), (supply * back / ohm, 0)],
    ids=['reversed-shaft', 'no-shaft', 'reversed-supply', 'double-supply', 'double-shaft', 'half-supply', 'cooling', 'double-heat', 'no-supply', 'shaft-as-heat', 'cross-term'])
def test_a_wrong_sign_or_factor_is_refused(source, work):
    wrong('electric supply|not proved|does not balance', source, work)


def test_the_torque_and_the_back_voltage_need_the_same_constant():
    wrong('not proved', U * I, -w * motor, {back: ke * w}, {ke: .13})
    # Two data typed apart are two constants for the proof, whatever their values.
    wrong('not proved', U * I, -w * motor, {back: ke * w})
    wrong('not proved', U * I, -w * motor, {motor: 2 * km * I})


def test_the_loss_must_be_a_loss_and_must_be_constant():
    # The sign comes from the declared domain, which every run enforces; a datum could change in another instance.
    wrong('declare the domain of the resistance', U * I, -w * motor, domains={})
    wrong('declare the domain of the resistance', U * I, -w * motor, data={ohm: -.8}, domains={ohm: 'negative'})
    wrong('not proved', U * I, -w * motor, {I: (U - back) / (ohm * (1 + w / 100))})                    # a resistance that follows the speed
    wrong('must be a constant|not proved', U * I, -w * motor, {I: (U - back) / (ohm * (1 + (T - 300) / 250))})  # its sign is not proved
    hot = {I: (U - back) / (ohm * sp.exp((T - 300) / 250))}                                            # positive at every temperature
    assert winding(U * I, -w * motor, hot) == {MOTOR: 1., **FAN}


def test_the_voltage_and_the_current_must_be_recorded():
    plain = {motor: km * (supply - km * w) / ohm}
    changes = {V('m'): ohm * ((supply - km * w) / ohm)**2, W('m'): 0, **OUT}
    with pytest.raises(LoweringError, match='not proved'):
        shares(changes, ROWS, laws={**MOTOR_LAWS, **plain}, values=DATA)


def test_special_supplies():
    assert winding(U * I, -w * motor, {U: supply * sp.sin(t)}) == {MOTOR: 1., **FAN}                    # any voltage that no speed moves
    controlled = {U: 2 * (100 - w)}
    assert winding(U * I, -w * motor, controlled) == {MOTOR: 1., **FAN}                                # a speed controller
    brake = {U: sp.S.Zero}                                                                             # short circuit: all shaft power is heat
    assert winding(-w * motor, 0, brake) == {MOTOR: 0., **FAN}
    fan = {**brake, load: c * w**2, bearing: sp.S.Zero}                                                        # not proportional to the braking torque
    assert winding(ohm * I**2, 0, fan) == {MOTOR: 0., ('r', 'fluid_torque'): 1.}
    source = {I: supply / 10, U: ohm * I + back, load: c * w**2, bearing: sp.S.Zero}                   # constant current: constant heat
    assert winding(U * I, -w * motor, source) == {('r', 'fluid_torque'): 1.}
