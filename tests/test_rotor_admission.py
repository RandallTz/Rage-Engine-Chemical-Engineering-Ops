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

t = sp.Symbol('t', real=True)
fn = lambda name, owner=None: sp.Function(name + ('__' + owner if owner else ''))(t)
S, W, Q, V, B = (lambda v, n=n: fn('energy_' + n + '_rate', v) for n in ('stress', 'viscous', 'heat', 'source', 'body'))
w, motor, load, bearing, body = (fn(n, 'r') for n in ('omega', 'motor_torque', 'fluid_torque', 'bearing_torque', 'other_torque'))
stall, noload, c, k, R, A = sp.symbols('stall noload c k R A', real=True)
stress, power, T = fn('wallShearStress'), fn('brakePower'), fn('T', 'w')
VALUES = {stall: .5, noload: 150, c: 2e-4, k: 1.5e-3, R: .05, A: .06}
LAWS = {motor: stall * (1 - w / noload), bearing: c * w, load: stress * R * A, stress: k * w / (1 + T / 300)}
ROWS = {'r': S('r'), 'film': W('film') + Q('film'), 'w': W('w') + Q('w')}
RIGHT = {W('w'): w * load, W('film'): w * bearing, Q('film'): -W('film'), Q('w'): -Q('film')}


def shares(changes=(), rows=(), rotors=('r',), laws=LAWS, unbalanced=(), values=VALUES):
    """Admit the model and return its notices as {(rotor, torque): share}."""
    rows, nodes = {**ROWS, **dict(rows)} if rotors == ('r',) else dict(rows), {}
    relations = {**laws, **(RIGHT if rotors == ('r',) else {}), **dict(changes)}
    for volume, rhs in rows.items():
        nodes[f'energy.{volume}.total'] = SimpleNamespace(kind='balance', equation=sp.Eq(sp.Derivative(fn('E', volume), t), rhs, evaluate=False))
    for r in rotors:
        contact = fn('omega', r) * (fn('motor_torque', r) - fn('fluid_torque', r) - fn('bearing_torque', r))
        relations.setdefault(S(r), contact)
        rate = contact + (fn('omega', r) * fn('other_torque', r) if r in unbalanced else 0)
        nodes[f'momentum.{r}.mechanical.power'] = SimpleNamespace(equation=sp.Eq(sp.Derivative(fn('rotor_energy', r), t), rate, evaluate=False))
        nodes[f'momentum.{r}.rigid.contact-torques'] = None
    system = SimpleNamespace(
        model={'volumenes': [{'id': v, 'balances': {'energia': True, 'momento': v in rotors}} for v in rows]}, time=t,
        replayed=SimpleNamespace(selected=list(nodes)), graph=SimpleNamespace(nodes=nodes), replacements=relations, parameter_values=values,
        states=[*(fn('omega', r) for r in rotors), T], algebraic_quantities=[], closure_quantities=[])
    system._expand = lambda expression, replacements=None: DerivedGraph._expand(system, expression, replacements)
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
    ({S('m'): stall - motor * w}, {'m': S('m')}, {}),                                   # electrical power as a datum
], ids=['right', 'intermediate', 'as-source', 'shear-form', 'speed-form', 'loss', 'forgotten', 'half', 'speed-half', 'motor-losses', 'motor-body', 'motor-datum'])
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
        assert found.pop(('b', 'bearing_torque')) == 1.                                 # this bearing has no volume of its own
        return found
    for right in (wa * ta - wb * tb, (wa - wb) * ta, k * (wa - wb)**2):
        assert clutch(right) == {}
    assert clutch(sp.S.Zero) == {('a', 'fluid_torque'): 1., ('b', 'motor_torque'): 1.}  # forgotten: visible on both rotors
    for wrong in (wb * tb - wa * ta, wa * ta + wb * tb, -wa * ta - wb * tb, wb * ta - wa * tb, -(wa - wb) * ta):
        with pytest.raises(LoweringError) as caught:
            clutch(wrong)
        assert caught.value.diagnostics[0]['code'] == 'rotor_interface_power'
