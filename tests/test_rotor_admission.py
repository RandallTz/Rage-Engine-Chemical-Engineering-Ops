"""Contact powers of rigid rotors against the sum of the first laws: the algebra of core/compilador/rotor_admission.py.

Hand-written first laws, no journals and no integration, so every sign and factor can be tried in seconds.
The same cases that matter for a user are run through the Engine in test_rotor_dynamics.py.

    python -m pytest -q tests/test_rotor_admission.py
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.compilador import rotor_admission as admission  # noqa: E402
from core.compilador.derived_graph import DerivedGraph, LoweringError  # noqa: E402
from core.mathematics.domains import DomainPremise  # noqa: E402

t = sp.Symbol('t', real=True)
fn = lambda name, owner=None: sp.Function(name + ('__' + owner if owner else ''))(t)
S, W, Q, V, B = (lambda v, n=n: fn('energy_' + n + '_rate', v) for n in ('stress', 'viscous', 'heat', 'source', 'body'))
wall = fn('wallTemperature')
w, motor, load, bearing, body = (fn(n, 'r') for n in ('omega', 'motor_torque', 'fluid_torque', 'bearing_torque', 'other_torque'))
stall, noload, c, k, R, A, J = sp.symbols('stall noload c k R A J', real=True)
stress, power, T = fn('wallShearStress'), fn('brakePower'), fn('T', 'w')
VALUES = {stall: .5, noload: 150, c: 2e-4, k: 1.5e-3, R: .05, A: .06}
LAWS = {motor: stall * (1 - w / noload), bearing: c * w, load: stress * R * A, stress: k * w / (1 + T / 300)}
ROWS = {'r': S('r'), 'film': W('film') + Q('film'), 'w': W('w') + Q('w')}
RIGHT = {W('w'): w * load, W('film'): w * bearing, Q('film'): -W('film'), Q('w'): -Q('film')}


def shares(changes=(), rows=(), rotors=('r',), laws=LAWS, unbalanced=(), values=VALUES, algebraic=(), executed=(), rates=(), domains=(), units=()):
    """Admit the model and return its notices as {(rotor, torque): share}.

    `algebraic` {unknown: right side of its own row}; `executed` relations that only the integrated rows use;
    `rates` {declared auxiliary state: rate}; `domains` {quantity: declared sign}; `units` {quantity: unit}.
    """
    rows, nodes, algebraic, rates = {**ROWS, **dict(rows)} if rotors == ('r',) else dict(rows), {}, dict(algebraic), dict(rates)
    relations = {**laws, **(RIGHT if rotors == ('r',) else {}), **dict(changes)}
    add = lambda key, left, right, kind='definition': nodes.update({key: SimpleNamespace(kind=kind, equation=sp.Eq(left, right, evaluate=False))})
    states = {}
    for r in rotors:
        net = fn('motor_torque', r) - fn('fluid_torque', r) - fn('bearing_torque', r) + (fn('other_torque', r) if r in unbalanced else 0)
        contact = fn('omega', r) * (net - (fn('other_torque', r) if r in unbalanced else 0))
        relations.setdefault(S(r), contact)
        relations[fn('J', r)] = J
        states[fn('omega', r)] = net / J
        add(f'momentum.{r}.mechanical.power', sp.Derivative(fn('rotor_energy', r), t), fn('omega', r) * net)
        add(f'momentum.{r}.mechanical.total-energy', fn('E', r), fn('U', r) + J * fn('omega', r)**2 / 2)
        nodes[f'momentum.{r}.rigid.contact-torques'] = None
        relations[fn('U', r)] = fn('E', r) - J * fn('omega', r)**2 / 2
    for volume, rhs in rows.items():
        add(f'energy.{volume}.total', sp.Derivative(fn('E', volume), t), rhs, 'balance')
        states[fn('E', volume)] = rhs
    states.update({T: sp.S.Zero, **rates})
    for z, right in algebraic.items():
        add('row.' + str(z), z, right)
    system = SimpleNamespace(
        model={'volumenes': [{'id': v, 'balances': {'energia': True, 'momento': v in rotors}} for v in rows]}, time=t,
        replayed=SimpleNamespace(selected=list(nodes), introduced={str(q): q for q in rates}, units={T: 'K', **{q: 'W' for q in algebraic}, wall: 'K', **dict(units)}),
        graph=SimpleNamespace(nodes=nodes, domains={str(q): DomainPremise(q, d) for q, d in dict(domains).items()}),
        replacements=relations, parameter_values={**values, J: .02}, parameter_symbols={},
        states=list(states), algebraic_quantities=list(algebraic), closure_quantities=[],
        algebraic_rows=[{'equationId': 'row.' + str(z)} for z in algebraic], _equation=lambda key: nodes[key])
    system._expand = lambda expression, replacements=None: DerivedGraph._expand(system, expression, replacements)
    system.rates = {sp.Derivative(q, t): system._expand(rate, {**relations, **dict(executed)}) for q, rate in states.items()}
    for r in rotors:
        admission.check(system, r, {'contactTorques': False})     # the journal findings are tested on real journals
    return {(n['ownerId'], n['torque']): round(n['share'], 12) for n in system.contact_powers}


def rejected(match, *args, **kwargs):
    with pytest.raises(LoweringError, match=match) as caught:
        shares(*args, **kwargs)
    assert caught.value.diagnostics[0]['code'] == 'rotor_interface_power', caught.value


FLUID, BEARING, MOTOR = ('r', 'fluid_torque'), ('r', 'bearing_torque'), ('r', 'motor_torque')


@pytest.mark.parametrize('changes, rows', [
    ({W('w'): -w * load}, {}), ({W('film'): -w * bearing}, {}), ({Q('w'): Q('film')}, {}),
    ({W('w'): power, power: -w * load}, {}),                                            # hidden in another quantity
    ({W('w'): w * load, V('w'): w * load}, {'w': W('w') + Q('w') + V('w')}),            # counted as work and as source
    ({W('w'): 0, V('w'): -w * load}, {'w': W('w') + Q('w') + V('w')}),
    ({Q('w'): -Q('film') + w * load}, {}),                                              # counted as work and as heat
    ({Q('w'): -Q('film') - 2 * c * w**2}, {}),                                          # written with the speed only
    ({W('w'): -stress * w * R * A}, {}),
    ({W('w'): -w * load, Q('w'): -Q('film') + 2 * w * load}, {}),                       # the heat repairs the work
], ids=['brake', 'film', 'heat', 'hidden', 'work-and-source', 'source', 'work-and-heat', 'speed-only', 'shear-form', 'repaired'])
def test_wrong_signs_and_double_counting_are_rejected(changes, rows):
    rejected('does not balance between the volumes', changes, rows)


def test_a_power_that_no_torque_explains_is_rejected():
    rejected('its own speed', {W('w'): noload * load})                                 # a speed that is not the rotor's
    rejected('its own speed', {Q('w'): -Q('film') + k * w**2})                         # not the law of any torque
    rejected('must be a constant', {Q('w'): -Q('film') * (1 - T / 1000)})              # a varying fraction cannot be bounded
    rejected('without a recorded relation', {W('w'): power})
    rejected('without a recorded relation', {W('w'): W('w') + 0}, {'w': W('w') + Q('w') + V('w')})


@pytest.mark.parametrize('changes, rows, expected', [
    ({}, {}, {}),
    ({W('w'): power, power: w * load}, {}, {}),
    ({W('w'): 0, V('w'): w * load}, {'w': W('w') + Q('w') + V('w')}, {}),
    ({W('w'): stress * w * R * A}, {}, {}),                                             # the F4 form of the brake power
    ({Q('w'): c * w**2}, {}, {}),
    ({Q('w'): -Q('film') - c * (T - 300)}, {}, {}),                                     # a heat loss without the speed
    ({W('w'): 0}, {}, {FLUID: 1.}), ({W('w'): w * load / 2}, {}, {FLUID: .5}),
    ({W('w'): stress * w * R * A / 2, Q('w'): c * w**2 / 4}, {}, {FLUID: .5, BEARING: .75}),
    ({Q('w'): -Q('film') + motor * w / 4}, {}, {MOTOR: 1.25}),                          # motor losses cooled by the water
    ({S('m'): motor * w / sp.Rational(4, 5) - motor * w}, {'m': S('m')}, {MOTOR: 1.25}),
    ({S('m'): stall - motor * w}, {'m': S('m')}, {MOTOR: 0.}),                          # electrical power as a datum
    ({W('w'): w * load - w * motor / 4}, {}, {MOTOR: .75}),                             # the liquid drives the motor in part
], ids=['right', 'intermediate', 'as-source', 'shear-form', 'speed-form', 'loss', 'forgotten', 'half', 'speed-half', 'motor-losses', 'motor-body', 'motor-datum', 'motor-inside'])
def test_valid_models_are_admitted_with_their_notices(changes, rows, expected):
    assert shares(changes, rows) == pytest.approx(expected)


def test_the_power_of_a_body_moment_is_external():
    rows = {'r': S('r') + B('r')}
    assert shares({B('r'): w * body, body: stall}, rows, unbalanced=('r',)) == {}
    with pytest.raises(LoweringError) as caught:
        shares({B('r'): -w * body, body: stall}, rows, unbalanced=('r',))
    assert caught.value.diagnostics[0]['code'] == 'rotor_energy_inconsistent'
    rejected('body-force moment', {B('r'): w * body, body: stall, V('w'): w * body}, {**rows, 'w': W('w') + Q('w') + V('w')}, unbalanced=('r',))


# Two rotors: the fluid torque of `a` drives `b` through a slipping clutch.
wa, wb, ta, tb = fn('omega', 'a'), fn('omega', 'b'), fn('fluid_torque', 'a'), fn('motor_torque', 'b')
SLIP = k * (wa - wb)
CLUTCH = {'a': S('a'), 'b': S('b'), 'clutch': W('clutch')}
OTHERS = {fn('motor_torque', 'a'): stall, fn('bearing_torque', 'a'): sp.S.Zero, fn('bearing_torque', 'b'): c * wb, fn('fluid_torque', 'b'): sp.S.Zero}


@pytest.mark.parametrize('laws', [{ta: SLIP, tb: SLIP}, {ta: SLIP, tb: ta}], ids=['two-laws', 'equal-torque'])
def test_a_clutch_between_two_rotors(laws):
    def clutch(work):
        found = shares({W('clutch'): work}, CLUTCH, rotors=('a', 'b'), laws={**OTHERS, **laws}, values=VALUES)
        assert found.pop(('b', 'bearing_torque')) == found.pop(('a', 'motor_torque')) == 1.  # no volume of its own; an external drive
        return found
    for right in (wa * ta - wb * tb, (wa - wb) * ta, k * (wa - wb)**2):
        assert clutch(right) == {}
    assert clutch(sp.S.Zero) == {('a', 'fluid_torque'): 1., ('b', 'motor_torque'): 1.}  # forgotten: visible on both rotors
    for wrong in (wb * tb - wa * ta, wa * ta + wb * tb, wa * ta, -wa * ta - wb * tb, wb * ta - wa * tb, -(wa - wb) * ta):
        with pytest.raises(LoweringError) as caught:
            clutch(wrong)
        assert caught.value.diagnostics[0]['code'] == 'rotor_interface_power'


# ---------------------------------------------------------------- third check (P-1 to P-4)

@pytest.mark.parametrize('laws', [{ta: stall / 2, tb: ta}, {ta: tb, tb: stall / 2}, {ta: stall / 2, tb: stall / 2}, {ta: k * sp.sqrt(T), tb: ta}],
                         ids=['driven-follows', 'driver-follows', 'same-datum', 'temperature'])
def test_a_constant_torque_clutch_is_a_coupling(laws):
    """P-1: no law contains the speed of the other rotor, and the torque still comes from it."""
    clutch = lambda work: shares({W('clutch'): work}, CLUTCH, rotors=('a', 'b'), laws={**OTHERS, **laws})
    external = {('a', 'motor_torque'): 1., ('b', 'bearing_torque'): 1.}
    assert clutch((wa - wb) * ta) == clutch(wa * ta - wb * tb) == external
    assert clutch(sp.S.Zero) == {**external, ('a', 'fluid_torque'): 1., ('b', 'motor_torque'): 1.}
    for wrong in (wa * ta, wa * ta + wb * tb, wa * ta + 3 * wb * tb, -(wa - wb) * ta):
        with pytest.raises(LoweringError) as caught:
            clutch(wrong)
        assert caught.value.diagnostics[0]['code'] == 'rotor_interface_power', caught.value


def test_a_drive_that_may_depend_on_another_rotor_is_never_silent():
    clutch = lambda laws, **extra: shares({W('clutch'): wa * ta}, CLUTCH, rotors=('a', 'b'), laws={**OTHERS, **laws}, **extra)
    x = fn('integralAction')
    # Torques that share a datum, or follow the other speed through a declared state: bounded, and published.
    assert clutch({ta: k * wa, tb: k * stall})['b', 'motor_torque'] == 1.
    assert clutch({ta: k * wa, tb: k * x}, rates={x: wa - wb})['b', 'motor_torque'] == 1.
    for laws, extra in (({ta: k * wa, tb: k * stall}, {}), ({ta: k * wa, tb: k * x}, {'rates': {x: wa - wb}})):
        with pytest.raises(LoweringError, match='not independent of the other rotors'):
            shares({W('clutch'): wa * ta + wb * tb}, CLUTCH, rotors=('a', 'b'), laws={**OTHERS, **laws}, **extra)
    # Two data typed separately are independent as far as the model says; the external supply is still published.
    assert clutch({ta: R, tb: A})['b', 'motor_torque'] == 1.


def test_a_coupling_may_be_held_in_any_received_torque():
    """Q-1 and Q-2: the body moment, or two motor torques of one datum with equal or opposite laws."""
    ma, mb, oa, ob = fn('motor_torque', 'a'), tb, fn('other_torque', 'a'), fn('other_torque', 'b')
    zero = {fn(n + '_torque', r): sp.S.Zero for n in ('motor', 'fluid', 'bearing') for r in 'ab'}
    def clutch(work, laws, unbalanced=()):
        rows = {**CLUTCH, **{r: S(r) + B(r) for r in unbalanced}}
        return shares({W('clutch'): work, **{B(r): fn('omega', r) * fn('other_torque', r) for r in unbalanced}}, rows, rotors=('a', 'b'), laws={**zero, **laws}, unbalanced=unbalanced)
    def wrong(*args):
        with pytest.raises(LoweringError, match='drives it') as caught:
            clutch(*args)
        assert caught.value.diagnostics[0]['code'] == 'rotor_interface_power'
    drive, half = {('a', 'motor_torque'): 1.}, stall / 2
    for law in ({ta: SLIP, ob: ta}, {ta: half, ob: half}, {ta: stall, ob: stall}):                    # magnetic coupling
        laws = {ma: stall, **law}
        assert clutch(wa * ta - wb * ob, laws, ('b',)) == drive
        assert clutch(sp.S.Zero, laws, ('b',)) == {**drive, ('a', 'fluid_torque'): 1., ('b', 'other_torque'): 1.}
        wrong(wa * ta, laws, ('b',))
    assert clutch(sp.S.Zero, {ma: stall, ob: k}, ('b',)) == {**drive, ('b', 'other_torque'): 1.}       # independent and published
    for sign in (1, -1):                                                                              # two motors; -1: opposite axes
        for laws in ({ma: -half, mb: sign * half}, {ma: -half, mb: -sign * ma}):
            assert clutch(-wa * ma - wb * mb, laws) == {}
            wrong(-wa * ma, laws)
        assert clutch(sp.S.Zero, {ma: half, mb: sign * half}) == {**drive, ('b', 'motor_torque'): 1.}
    # The real motor of `a` has the same torque as the coupling that it feeds.
    assert clutch(wa * ta - wb * mb, {ma: stall, ta: stall, mb: stall}) == drive
    wrong(wa * ta, {ma: stall, ta: stall, mb: stall})
    pair = {ma: stall, oa: -stall, ob: stall}
    assert clutch(-wa * oa - wb * ob, pair, ('a', 'b')) == drive
    wrong(-wa * oa, pair, ('a', 'b'))


a = sp.Abs(w)
BRANCHES = [
    ({W('w'): k * w * a**1.85}, k * a**1.85, True), ({W('w'): k * w * a**1.86}, k * a**1.85, False),      # a decimal exponent
    ({W('w'): k * w * a**.123457}, k * a**.123457, True),
    ({W('w'): k * w**3}, k * w * a, False), ({W('w'): k * a**3}, k * w * a, True),          # wrong for negative speeds; right
    ({W('w'): k * w}, k * w / a, False), ({W('w'): k * a}, k * w / a, True),
    ({W('w'): k * w**2}, k * sp.Min(w, 100), False), ({W('w'): k * w * sp.Min(w, 100)}, k * sp.Min(w, 100), True),
    ({W('w'): R * w**2}, R * w + k * sp.Max(0, w - 10), False),
    ({W('w'): k * w * sp.sqrt(w**2)}, k * w, False), ({W('w'): k * w * sp.sqrt(w**2)}, k * a, True),
    ({W('w'): sp.Max(w * load, 0)}, k * w, True), ({W('w'): sp.Max(w * load, 0)}, k * (w - 10), False), ({W('w'): w * sp.sqrt(load**2)}, k * w, False),
    ({W('w'): k * w**2 * sp.exp(-T / 300)}, k * w * sp.exp(-T / 300), True), ({W('w'): k * w**2 * sp.exp(-T / 301)}, k * w * sp.exp(-T / 300), False),
]


@pytest.mark.parametrize('changes, law, valid', BRANCHES, ids=map(str, range(len(BRANCHES))))
def test_a_power_is_proved_on_every_branch_of_its_law(changes, law, valid):
    """P-2: eeaca22 compared the powers at speeds between 0.5 and 1.5 only."""
    laws = {**LAWS, load: law}
    if valid:
        assert shares(changes, laws=laws) == {}
    else:
        rejected('not proved|does not balance', changes, laws=laws)


def test_the_sign_of_a_datum_and_a_declared_domain_are_used():
    changes, laws = {W('w'): sp.Abs(k) * w**2}, {**LAWS, load: k * w}
    assert shares(changes, laws=laws) == {}
    rejected('does not balance', changes, laws=laws, values={**VALUES, k: -1.5e-3})
    cubic = {W('w'): k * w**3}
    assert shares(cubic, laws={**LAWS, load: k * w * a}, domains={w: 'nonnegative'}) == {}   # enforced during the run


z, y = fn('slipPower'), fn('otherPower')


def test_algebraic_rows_are_solved_before_the_proof():
    """P-3: at eeaca22 a reversed or fivefold power passed because its own row solves for it."""
    use = {W('w'): z}
    assert shares(use, algebraic={z: w * load}) == {}
    assert shares(use, algebraic={z: y, y: w * load}) == {}
    assert shares(use, algebraic={z: w * load / 2}) == {FLUID: .5}
    for wrong in (-w * load, 5 * w * load, -k * w**2 / (1 + T / 300) * R * A):
        rejected('does not balance', use, algebraic={z: wrong})
    rejected('does not balance', use, algebraic={z: y, y: -w * load})
    # A row that is not linear in its unknown has several roots: no proof, so it is refused by name.
    rejected('slipPower', use, algebraic={z: (w * load)**2 / z})
    rejected('otherPower', use, algebraic={z: y**3, y: w * load - z})
    # An unknown that no rotor reaches stays allowed, for example a wall temperature.
    assert shares({Q('w'): -Q('film') - c * (wall - 300)}, algebraic={wall: T**2 / wall}) == {}
    # A power stays refused even if its row shows no rotor.
    rejected('a power that its algebraic row does not determine', use, algebraic={z: z})
    rejected('a power that its algebraic row does not determine', use, algebraic={z: stall**2 / z})


def test_a_speed_cannot_hide_in_a_stored_energy_or_a_declared_state():
    """P-4: E, J omega and any state declared with the speed."""
    E, x = fn('E', 'r'), fn('auxiliary')
    rejected('does not balance', {Q('w'): -Q('film') - 4 * c * E / J})
    rejected('auxiliary', {Q('w'): -Q('film') - c * x}, rates={x: 2 * w * (motor - load - bearing) / J})
    rejected('auxiliary', {W('w'): x}, rates={x: fn('second'), fn('second'): w})
    assert shares({Q('w'): -Q('film') - c * x}, rates={x: T - 300}) == {}


def test_the_run_must_integrate_the_rows_that_were_summed():
    """Own attempt: a second relation for the same quantity, used only by the integrated row."""
    for executed in ({W('w'): -w * load}, {bearing: -c * w}, {load: 2 * stress * R * A}):
        with pytest.raises(LoweringError) as caught:
            shares(executed=executed)
        assert caught.value.diagnostics[0]['code'] == 'rotor_energy_inconsistent', caught.value


def test_other_attempts_to_hide_a_power():
    stream = fn('stream')
    rows = {'w': W('w') + Q('w') + stream}
    rejected('does not balance', {stream: w * load}, rows)                                # inside a transport term
    rejected('stream', {}, rows)                                                          # never defined
    rejected('energy_heat_rate__w', {Q('w'): Q('w') + 0})                                 # a heat without a relation
    rejected('must be a constant', {W('w'): w * load * sp.sin(t)})
    rejected('must be a constant', {W('w'): w * load * T / 300})
    with pytest.raises(LoweringError, match='proved'):
        shares({Q('w'): -Q('film') + k * w * sp.Derivative(w, t)})
    rejected('proportional', {W('w'): 2 * c * w**2}, laws={**LAWS, load: 2 * c * w})      # valid, and not unique: a stated limit
