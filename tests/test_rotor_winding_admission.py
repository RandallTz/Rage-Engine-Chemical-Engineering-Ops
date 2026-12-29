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
    assert winding(U * I, -w * motor, source) == {MOTOR: 1., ('r', 'fluid_torque'): 1.}


FIXED = supply**2 / ohm                                                                                # no speed multiplies it
CONSTANT = {I: supply / 10, U: ohm * I + back, load: c * w**2, bearing: sp.S.Zero}                     # a current source


@pytest.mark.parametrize('source, work, laws', [
    (U * I - FIXED, -w * motor, {}), (ohm * I**2 - FIXED, 0, {}), (ohm * I**2 + 10 * FIXED, 0, {}), (ohm * I**2 - 2 * FIXED, 0, {}), (FIXED, 0, {}),
    (-ohm * I**2, 0, CONSTANT), (2 * ohm * I**2, 0, CONSTANT), (U * I, 0, CONSTANT)],
    ids=['supply-less-fixed', 'heat-less-fixed', 'heat-and-ten', 'heat-less-two', 'fixed-only', 'constant-reversed', 'constant-double', 'constant-no-shaft'])
def test_a_wrong_part_that_no_speed_multiplies_is_refused(source, work, laws):
    """F-1 of the review: the proof covered only what changes with the speed."""
    wrong('of its supply|does not balance|electric supply', source, work, laws)


DATUM, TORQUE, DRIVER = sp.symbols('currentDatum torqueDatum driverResistance', real=True)


def without_voltage(source, laws, data, extra=()):
    """The same motor with a current and no recorded voltage."""
    kept = {q: law for q, law in MOTOR_LAWS.items() if q not in (U, back)}
    units = {**{q: u for q, u in UNITS.items() if u != 'V'}, DATUM: 'A', TORQUE: 'N*m', DRIVER: 'ohm'}
    return shares({V('m'): source, W('m'): 0, **OUT}, ROWS, laws={**kept, load: c * w**2, bearing: sp.S.Zero, **laws},
                  values={**{q: v for q, v in DATA.items() if q != supply}, **data}, units=units, domains={ohm: 'positive', **dict(extra)})


@pytest.mark.parametrize('laws,data', [({motor: km * I, I: DATUM}, {DATUM: 3}), ({motor: TORQUE, I: TORQUE / km}, {TORQUE: .33})], ids=['current-datum', 'torque-datum'])
def test_the_heat_of_a_motor_without_a_recorded_voltage(laws, data):
    """R-3 of the review: nothing was checked without a voltage, so a heat of the wrong sign was admitted."""
    assert without_voltage(ohm * I**2, laws, data) == {MOTOR: 1., ('r', 'fluid_torque'): 1.}           # published, not certified
    for source in (-ohm * I**2, 2 * ohm * I**2, ohm * I**2 / 2):
        with pytest.raises(LoweringError, match='of its supply') as caught:
            without_voltage(source, laws, data)
        assert caught.value.diagnostics[0]['code'] == 'rotor_interface_power'


def test_a_current_recorded_from_a_torque_datum_names_the_form_that_works():
    """S-3 of the second re-check: the refusal advised the shaft power, which cannot help."""
    laws, data = {motor: TORQUE, U: ohm * I + back, load: c * w**2, bearing: sp.S.Zero}, {TORQUE: .33}
    units = {**UNITS, TORQUE: 'N*m'}
    def case(current, source=U * I):
        return shares({V('m'): source, W('m'): -w * motor, **OUT}, ROWS, laws={**MOTOR_LAWS, **laws, I: current}, values={**{q: v for q, v in DATA.items() if q != supply}, **data},
                      units=units, domains={ohm: 'positive'})
    with pytest.raises(LoweringError, match='from the torque datum itself, I = T0/k') as caught:
        case(motor / km)
    assert 'its own speed' not in str(caught.value)
    assert case(TORQUE / km)[MOTOR] == 1.
    with pytest.raises(LoweringError):
        case(TORQUE / km, 2 * U * I)


def test_the_heat_of_the_driver_is_admitted_without_a_certificate(monkeypatch):
    """R-4 of the review: it was admitted before the first repair and refused after it."""
    import test_rotor_admission as shared
    systems, check = [], shared.admission.check
    monkeypatch.setattr(shared.admission, 'check', lambda system, *a: (check(system, *a), systems.append(system)))
    laws, data = {motor: km * I, I: DATUM}, {DATUM: 3, DRIVER: .1}
    message = lambda: next(n['message'] for n in systems[-1].contact_powers if n['torque'] == 'motor_torque')
    assert without_voltage(DRIVER * I**2, laws, data, {DRIVER: 'positive'}.items())[MOTOR] == 1.
    assert 'driverResistance' in message() and 'not certified' in message() and 'No domain' not in message()
    without_voltage((DRIVER + ohm) * I**2, laws, data)
    assert 'windingResistance' in message() and 'No domain declares that driverResistance' in message()
    with pytest.raises(LoweringError, match='of its supply'):
        without_voltage(DRIVER * I**2, laws, {**data, DRIVER: -.1})


def test_only_the_net_heat_that_is_proved_is_certified(monkeypatch):
    import test_rotor_admission as shared
    systems = []
    check = shared.admission.check
    monkeypatch.setattr(shared.admission, 'check', lambda system, *a: (check(system, *a), systems.append(system)))
    message = lambda: next(n['message'] for n in systems[-1].contact_powers if n['torque'] == 'motor_torque')
    monkeypatch.setitem(OUT, Q('m'), sp.S.Zero)
    winding(U * I, -w * motor)
    assert 'winding heat' in message() and 'not certified' not in message()
    winding(U * I - 100, -w * motor)                                                                   # a constant heat of unknown origin
    assert '-100' in message() and 'not certified' in message()
    assert winding(0, 0, CONSTANT) == {('r', 'fluid_torque'): 1.}                                      # no heat at constant current: no certificate
