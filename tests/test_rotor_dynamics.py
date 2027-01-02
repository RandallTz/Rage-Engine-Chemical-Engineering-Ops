"""Rigid rotor in fixed-axis rotation, deduced from Cauchy's law and coupled to energy (F6 rotor item).

Deduction: the rows published by the momentum journal, their order and their undo, and the inertia, kinetic
energy, contact torque and power checked by quadrature over a solid cylinder that the producer does not know.
Model: motor, rotor and viscous brake heating water (rotor_dynamics_inputs), against an independent DOP853
with package enthalpies, the analytic spin-down and the F4 brake at the same constant speed.

    python -m pytest -q tests/test_rotor_dynamics.py
"""
import copy
import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest
import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from core.balances import energy_derivation as energy, momentum_derivation as momentum  # noqa: E402
from core.balances.material_equations import BoundaryFlux as BF, VolumeIntegral as VI  # noqa: E402
from core.balances.momentum_transport import extend_transport  # noqa: E402
from core.balances.rotor_reductions import RIGID_FLAGS, rigid_nodes  # noqa: E402
from core.compilador.derived import DerivedSystem, resolve_system, source_signature  # noqa: E402
from core.compilador.derived_graph import LoweringError  # noqa: E402
from core.mathematics.dimensions import catalog  # noqa: E402
from core.modelo import leer_modelo_comun  # noqa: E402
from core.modelo.equation_manipulation import EquationGraph  # noqa: E402
from core.modelo.equation_workbench import build  # noqa: E402
from core.modelo.operation_journal import JournalError, replay  # noqa: E402
from derived_closure_inputs import _datum  # noqa: E402
from flowsheet_work_inputs import BRAKE, brake_power, water_enthalpy  # noqa: E402
from rotor_dynamics_inputs import FILM, MOMENTUM_STEPS, ROTOR, ROTOR_DATA, authored, rotor_journal  # noqa: E402

t = sp.Symbol('t', real=True)
x, y, z = sp.symbols('x y z', real=True)
fn = lambda name, owner=None: sp.Function(name + ('__' + owner if owner else ''))(t)


# ---------------------------------------------------------------- deduction

def last_state(journal):
    return replay(journal['volumes'][ROTOR], momentum.fundamental, momentum.normalize)[-1]


@pytest.fixture(scope='module')
def rotor():
    graph, state = EquationGraph(), last_state(rotor_journal())
    for axis, (rate, transport, force) in zip('xyz', momentum.cartesian_relations(momentum.fundamental())):
        graph.add('local.' + axis, rate + transport, force, 'Fundamental Cauchy conservation')
    return graph, extend_transport(graph, state)


def test_the_rotor_equation_and_the_power_balance_are_deduced(rotor):
    graph, final = rotor
    eq = lambda key: graph.nodes[key].equation
    J, omega, motor, bearing, fluid = map(fn, ('J', 'omega', 'motor_torque', 'bearing_torque', 'fluid_torque'))
    K, W = fn('rotor_energy'), fn('energy_stress_rate')
    net = motor - fluid - bearing
    for key, left, right in [('rigid.rotor', J * omega.diff(t), net), ('rigid.constant-inertia', J.diff(t), 0),
                             ('rigid.angular-inertia', fn('rotor_angular_momentum'), J * omega),
                             ('mechanical.kinetic-energy', K, J * omega**2 / 2), ('mechanical.power', K.diff(t), omega * net),
                             ('mechanical.contact-power', W, omega * net), ('mechanical.total-energy', fn('E'), fn('U') + K)]:
        assert sp.expand(eq(key).lhs - left) == 0 and sp.expand(eq(key).rhs - right) == 0, (key, eq(key))
        assert key in final or key == 'rigid.angular-inertia'
    # The power balance is the rotor equation times omega plus the constant inertia: a consequence, marked so.
    assert sp.expand((J * omega.diff(t) - net) * omega - (sp.diff(J * omega**2 / 2, t).subs(J.diff(t), 0) - omega * net)) == 0
    assert graph.nodes['mechanical.power'].dependent and not graph.nodes['rigid.rotor'].dependent

    # Ancestry: the rotor equation descends from the local Cauchy components, never from a declared law of motion.
    seen, pending = set(), ['rigid.rotor']
    while pending:
        key = pending.pop()
        if key not in seen:
            seen.add(key)
            pending.extend(graph.nodes[key].inputs)
    assert {'local.x', 'local.y', 'rigid.symmetric-stress', 'rigid.continuity', 'rigid.contact-torques', 'rigid.angular.gauss', 'rigid.angular.reynolds'} <= seen


def test_inertia_torque_and_power_agree_with_a_solid_cylinder(rotor):
    """rho 7800 kg/m3, R 0.05 m, length 0.2 m, in torsion sigma_zx = -G y, sigma_zy = G x, plus lateral shear."""
    graph, _ = rotor
    rho, R, length, speed, G, wall = 7800., .05, .2, 37., 2.0e5, -45.
    nodes, weights = np.polynomial.legendre.leggauss(12)
    r, wr = R * (nodes + 1) / 2, R * weights / 2
    angle = np.arange(24) * 2 * np.pi / 24
    rr, th = np.meshgrid(r, angle)
    disc = (rr * np.cos(th), rr * np.sin(th), wr[None, :] * rr * 2 * np.pi / 24)
    fields = {str(f.func): f for node in graph.nodes.values() for f in node.equation.atoms(sp.core.function.AppliedUndef) if len(f.args) == 4}

    def value(expression, points, extra):
        names = sorted(expression.free_symbols, key=str)
        given = {'x': points[0], 'y': points[1], 'z': 0., 't': 0., **extra}
        return np.broadcast_to(sp.lambdify(names, expression, 'numpy')(*[given[str(n)] for n in names]), np.shape(points[0]))

    omega = sp.Symbol('w')
    number = {fn('omega'): omega}
    density = {f: sp.Float(rho) for name, f in fields.items() if name == 'rho'}
    assert density, sorted(fields)

    def volume(expression):
        def one(node):
            return sp.Float(length * np.sum(value(node.args[0].xreplace(density).xreplace(number), disc, {'w': speed}) * disc[2]))
        return float(expression.replace(lambda n: isinstance(n, VI), one).xreplace(number).subs(omega, speed))
    mass = rho * np.pi * R**2 * length
    J = volume(graph.nodes['rigid.inertia.inventory'].equation.rhs)
    assert J == pytest.approx(mass * R**2 / 2, rel=1e-12)
    assert volume(graph.nodes['rigid.angular-inventory'].equation.rhs) == pytest.approx(J * speed, rel=1e-12)
    assert volume(graph.nodes['mechanical.kinetic-field'].equation.rhs) == pytest.approx(J * speed**2 / 2, rel=1e-12)

    # Surface moment: end face at the coupling in torsion, lateral surface with a uniform shear traction `wall`.
    contact = graph.nodes['rigid.contact-torques'].equation.rhs
    power = graph.nodes['mechanical.boundary-power'].equation.rhs

    def surface(expression, points, normal, tensor):
        total = np.zeros(np.shape(points[0]))
        for node in expression.atoms(BF):
            inner = node.args[0].xreplace(number)
            local = {f: sp.Symbol(str(f.func)) for f in inner.atoms(sp.core.function.AppliedUndef)}
            extra = {'w': speed, **{f'basis_{a}': n for a, n in zip('xyz', normal)}, **{str(s): tensor[''.join('xyz'[int(d) - 1] for d in str(s)[-2:])] for s in local.values()}}
            factor = expression.coeff(node).xreplace(number).subs(omega, speed)
            total = total + float(factor) * value(inner.xreplace(local), points, extra)
        return float(np.sum(total * points[2]))
    zero = np.zeros_like(disc[0])
    twist = {'xx': zero, 'yy': zero, 'zz': zero, 'xy': zero, 'yx': zero, 'xz': -G * disc[1], 'zx': -G * disc[1], 'yz': G * disc[0], 'zy': G * disc[0]}
    side = (R * np.cos(angle), R * np.sin(angle), np.full(24, 2 * np.pi * R * length / 24))
    c, s, o = np.cos(angle), np.sin(angle), np.zeros(24)
    # sigma = wall (e_r e_theta + e_theta e_r): traction wall e_theta on the lateral surface.
    shear = {'xx': -2 * wall * c * s, 'yy': 2 * wall * c * s, 'xy': wall * (c**2 - s**2), 'yx': wall * (c**2 - s**2), **{k: o for k in ('zz', 'xz', 'zx', 'yz', 'zy')}}
    for expression, factor in ((contact, 1.), (power, speed)):
        assert surface(expression, disc, (zero, zero, zero + 1), twist) == pytest.approx(factor * G * np.pi * R**4 / 2, rel=1e-12)
        assert surface(expression, side, (c, s, o), shear) == pytest.approx(factor * wall * R * 2 * np.pi * R * length, rel=1e-12)


def test_each_step_needs_the_previous_one_and_undo_restores_the_history():
    steps = list(MOMENTUM_STEPS)
    for removed in ('massContinuity', 'uniformGravity', 'integrate', 'materialBoundary', 'axialMoment', 'rigidRotation', 'axialInertia'):
        with pytest.raises(JournalError):
            rotor_journal(steps=[s for s in steps if s != removed])
    for conflict in ('pressureStress', 'fixedBoundary'):
        with pytest.raises(JournalError):
            rotor_journal(steps=['massContinuity', 'uniformGravity', *([conflict] if conflict == 'pressureStress' else []), 'integrate',
                                 *([conflict] if conflict == 'fixedBoundary' else []), *steps[3:]])
    journal = rotor_journal()
    assert set(RIGID_FLAGS) <= {k for k, v in last_state(journal).items() if v is True}
    shorter = journal
    for count in range(len(steps) - 1, 1, -1):
        shorter = momentum.edit_journal(shorter, ROTOR, {'kind': 'undo'})
        assert last_state(shorter) == last_state(rotor_journal(steps=steps[:count]))
    unbalanced = last_state(rotor_journal(steps=[s for s in steps if s != 'balancedAxis']))
    assert 'other_torque' not in rigid_nodes(last_state(journal))['rigid.rotor']['latex']
    assert r'\tau_{\mathrm{body}}' in rigid_nodes(unbalanced)['rigid.rotor']['latex']   # an unbalanced body keeps its weight moment


def test_journals_without_the_new_steps_carry_no_rotor_rows():
    journal = momentum.edit_journal({'format': momentum.FORMAT, 'version': 1, 'volumes': {}}, ROTOR, {'kind': 'start'})
    state = last_state(momentum.edit_journal(journal, ROTOR, {'kind': 'integrate'}))
    assert not any(state[flag] for flag in RIGID_FLAGS) and rigid_nodes(state) == {}


# ---------------------------------------------------------------- worked model

@pytest.fixture(scope='module')
def document():
    return authored()


@pytest.fixture(scope='module')
def replayed(document):
    return build(leer_modelo_comun(copy.deepcopy(document['model'])))


def variant(document, tf=None, samples=None, **data):
    """The same recorded model with other data; no operation changes."""
    model = copy.deepcopy(document['model'])
    if 'omega0' in data or 'inertia' in data:
        inertia, speed = data.get('inertia', ROTOR_DATA['inertia']), data.get('omega0', ROTOR_DATA['omega0'])
        data['energy0'] = data.pop('energy0', inertia * speed**2 / 2)
    keys = {'inertia': 'rotor.inertia', 'omega0': 'rotor.initialSpeed', 'energy0': 'rotor.initialTotalEnergy', 'stall': 'motor.stallTorque',
            'noLoad': 'motor.noLoadSpeed', 'bearing': 'bearing.coefficient', 'b': 'brake.b', 'c': 'brake.c', 'mu0': 'brake.mu0', 'delta': 'brake.delta', 'area': 'brake.area'}
    for name, value in data.items():
        model['datos'][keys[name]]['declaracion']['texto'] = repr(float(value))
    if tf is not None:
        model['datos'][model['estudio']['tiempoId']]['declaracion']['texto'] = repr(float(tf))
    if samples is not None:
        model['estudio']['muestras'] = samples
    return leer_modelo_comun(model)


class Run:
    def __init__(self, model):
        self.result = resolve_system(DerivedSystem(model))
        assert self.result['estado'] == 'resuelto', self.result['procedencia']['mensaje']
        self.t = np.array(self.result['ejes'][0]['valores'], dtype=float)

    def __getitem__(self, name):
        [row] = [r for r in self.result['series'] if r['nombre'] == name or r['nombre'] == name + '(t)']
        return np.array(row['valores'], dtype=float)


@pytest.fixture(scope='module')
def dynamic(document):
    return Run(variant(document))


@pytest.fixture(scope='module')
def liquid():
    return water_enthalpy()


def reference(times, liquid, data):
    """DOP853 of (omega, T): J omega' = tau_m - k(T) omega - c omega; m cp T' = m' (h_in - h) + (k + c) omega^2."""
    from scipy.integrate import solve_ivp
    h, spline = liquid
    cp, inlet = spline.derivative(), h(data['Tin'], data['Pin'])
    drag = lambda T: brake_power(T, {**data, 'omega': 1.})

    def rhs(_, state):
        w, T, _q = state
        motor = data['stall'] * (1 - w / data['noLoad'])
        k = drag(T) + data['bearing']
        return [(motor - k * w) / data['inertia'], (data['coolantFlow'] * (inlet - spline(T)) + k * w * w) / (data['mj0'] * cp(T)), k * w * w]
    solution = solve_ivp(rhs, (0, float(times[-1])), [data['omega0'], data['Tj0'], 0.], method='DOP853', rtol=1e-12, atol=[1e-12, 1e-11, 1e-9], t_eval=times)
    return solution.y


def test_friction_appears_once_in_the_recorded_energy_balances(document, replayed):
    rows = document['rows']
    eq = lambda name: replayed.graph.nodes[rows[name]].equation
    assert all(step['kind'] not in ('zero', 'apply_zero') for step in document['model']['motores']['equationWorkbench']['operations'])
    omega, motor, load, bearing = (fn(n, ROTOR) for n in ('omega', 'motor_torque', 'fluid_torque', 'bearing_torque'))
    # First law minus the mechanical-energy balance: no friction is left inside a rigid adiabatic rotor.
    assert eq('rotor.internal') == sp.Eq(fn('U', ROTOR).diff(t), 0, evaluate=False)
    friction = omega * (load + bearing)
    streams = sp.expand(eq('liquid').rhs - friction)
    assert not streams.has(omega, load, bearing, motor)
    assert sp.expand(eq('internal').lhs - fn('U', ROTOR).diff(t) - fn('U', FILM).diff(t) - fn('H', BRAKE).diff(t)) == 0
    assert sp.expand(eq('internal').rhs - streams - friction) == 0             # once, with coefficient one
    assert sp.expand(eq('everything').rhs - streams - omega * motor) == 0        # only the motor crosses the outer boundary


def test_constitutive_laws_are_declared_and_the_rotor_row_is_not(document, replayed):
    rows, nodes = document['rows'], replayed.graph.nodes
    operations = document['model']['motores']['equationWorkbench']['operations']
    declared = [o for o in operations if o['kind'] == 'declare_relation' and o['family'] == 'momentum']
    assert len(declared) == 5 and all(o['relationKind'] == 'constitutive' for o in declared)
    assert nodes[rows['rotor']].rule == 'substitution' and nodes['momentum.' + ROTOR + '.rigid.rotor'].kind == 'balance'


def test_dynamic_run_agrees_with_an_independent_integration(dynamic, liquid):
    w, T, _ = reference(dynamic.t, liquid, ROTOR_DATA)
    errors = np.max(np.abs(dynamic['omega__' + ROTOR] - w)), np.max(np.abs(dynamic['T__' + BRAKE] - T))
    print('\nDOP853: |d omega| %.2g 1/s, |dT| %.2g K; end %.6f 1/s, %.6f K' % (*errors, w[-1], T[-1]))
    assert errors[0] < 1e-6 and errors[1] < 2e-6
    assert w[-1] > 90 and T[-1] - T[0] > .5


def test_total_energy_is_conserved_and_the_rotor_gains_no_internal_energy(dynamic, liquid):
    from scipy.interpolate import CubicSpline
    w = dynamic['omega__' + ROTOR]
    E, H, film = dynamic['E__' + ROTOR], dynamic['H__' + BRAKE], dynamic['U__' + FILM]
    inlet = liquid[0](ROTOR_DATA['Tin'], ROTOR_DATA['Pin'])
    power = dynamic['motor_torque__' + ROTOR] * w + ROTOR_DATA['coolantFlow'] * (inlet - H / dynamic[f'm__{BRAKE}__1'])
    supplied = CubicSpline(dynamic.t, power).antiderivative()(dynamic.t)
    stored = (E + H + film) - (E + H + film)[0]
    work = CubicSpline(dynamic.t, dynamic['motor_torque__' + ROTOR] * w).antiderivative()(dynamic.t)[-1]
    [budget] = [v for v in dynamic.result['verificaciones'] if v['id'].startswith('conservation.')]
    assert budget['valor'] < budget['tolerancia']                                # integration accuracy only, never conservation
    assert work > 500
    drift = np.max(np.abs(stored - supplied))
    print('\nenergy: work %.3f J, |stored - supplied| %.2g J, |U_rotor| %.2g J, Engine budget %.2g' % (work, drift, np.max(np.abs(dynamic['U__' + ROTOR])), budget['valor']))
    assert drift < 1e-6 * work
    # `supplied` holds the motor and stream powers only, so a friction power lost or counted twice would show here.
    # E comes from the first law and omega from the moment of momentum: U = E - J omega^2/2 must stay put.
    assert np.max(np.abs(dynamic['U__' + ROTOR])) < 1e-6 * work


def test_spin_down_follows_the_analytic_exponential(document):
    data = {**ROTOR_DATA, 'omega0': 100., 'b': 0., 'c': 0.}
    run = Run(variant(document, tf=30., samples=61, omega0=100., stall=0., b=0., c=0.))
    rate = (brake_power(300., {**data, 'omega': 1.}) + data['bearing']) / data['inertia']
    exact = 100. * np.exp(-rate * run.t)
    print('\nspin-down: |d omega| %.2g 1/s, end %.4f 1/s' % (np.max(np.abs(run['omega__' + ROTOR] - exact)), exact[-1]))
    assert np.max(np.abs(run['omega__' + ROTOR] - exact)) < 1e-6
    assert exact[-1] < 10
    lost = data['inertia'] * (100.**2 - exact**2) / 2
    assert np.max(np.abs(run['E__' + ROTOR][0] - run['E__' + ROTOR] - lost)) < 1e-6 * lost[-1]


def test_constant_speed_limit_is_the_f4_brake(document, liquid):
    """A very large inertia holds 100 1/s; without bearing friction the liquid is the F4 brake at its governed speed."""
    from scipy.integrate import solve_ivp
    h, spline = liquid
    cp, inlet, d = spline.derivative(), h(ROTOR_DATA['Tin'], ROTOR_DATA['Pin']), ROTOR_DATA
    run = Run(variant(document, tf=3000., samples=61, inertia=1e9, omega0=100., energy0=0., bearing=0., stall=0.))
    assert np.max(np.abs(run['omega__' + ROTOR] - 100.)) < 1e-4
    f4 = solve_ivp(lambda _, T: [(d['coolantFlow'] * (inlet - spline(T[0])) + brake_power(T[0])) / (d['mj0'] * cp(T[0]))], (0, 3000.), [d['Tj0']],
                   method='DOP853', rtol=1e-12, atol=1e-10, t_eval=run.t)
    print('\nconstant speed: |dT| %.2g K, |d omega| %.2g 1/s, power %.4f -> %.4f W' % (np.max(np.abs(run['T__' + BRAKE] - f4.y[0])), np.max(np.abs(run['omega__' + ROTOR] - 100.)), *run['energy_viscous_rate__' + BRAKE][[0, -1]]))
    assert np.max(np.abs(run['T__' + BRAKE] - f4.y[0])) < 5e-6
    assert np.max(np.abs(run['energy_viscous_rate__' + BRAKE] - brake_power(f4.y[0]))) < 1e-5


def test_long_run_reaches_the_torque_balance(document):
    """At constant speed dK/dt = 0: the motor power equals the brake heat plus the bearing heat."""
    run = Run(variant(document, tf=6000., samples=61))
    w, motor = run['omega__' + ROTOR], run['motor_torque__' + ROTOR]
    print('\nlong run: %.4f 1/s, %.4f K, motor %.4f W' % (w[-1], run['T__' + BRAKE][-1], motor[-1] * w[-1]))
    assert abs(w[-1] - w[-2]) < 1e-3
    assert motor[-1] * w[-1] == pytest.approx(run['energy_viscous_rate__' + BRAKE][-1] + run['energy_viscous_rate__' + FILM][-1], rel=1e-6)
    assert run['energy_heat_rate__' + BRAKE][-1] == pytest.approx(ROTOR_DATA['bearing'] * w[-1]**2, rel=1e-9)
    assert run['energy_heat_rate__' + FILM][-1] == pytest.approx(-run['energy_viscous_rate__' + FILM][-1], rel=1e-12)


# ---------------------------------------------------------------- rejections

def code(caught):
    return caught.value.diagnostics[0]['code']


def test_zero_inertia_negative_friction_and_wrong_units_are_rejected(document):
    for change in ({'inertia': 0.}, {'inertia': -.02}, {'bearing': -2e-4}, {'delta': 0.}, {'mu0': -1e-3}, {'area': -.06}):
        with pytest.raises(LoweringError) as caught:
            Run(variant(document, **change))
        assert code(caught) == 'invalid_initial_domain', (change, caught.value)
    model = copy.deepcopy(document['model'])
    model['datos']['rotor.inertia']['declaracion']['unidad'] = 'kg*m'
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(leer_modelo_comun(model))
    assert code(caught) == 'invalid_data', caught.value


def test_a_torque_law_with_wrong_units_and_a_changed_sign_are_rejected(document):
    operations = document['model']['motores']['equationWorkbench']['operations']
    [friction] = [i for i, o in enumerate(operations) if o['kind'] == 'declare_relation' and o['reason'].startswith('Viscous bearing')]
    model = copy.deepcopy(document['model'])
    row = model['motores']['equationWorkbench']['operations'][friction]
    row['right'] = 'bearingCoefficient'
    with pytest.raises(JournalError, match='incompatible dimensions'):
        build(model)
    # The recorded inputs of every later operation pin the sign of the relation they used.
    [work] = [i for i, o in enumerate(operations) if o['kind'] == 'declare_relation' and o['reason'].endswith('positive into the liquid')]
    model = copy.deepcopy(document['model'])
    row = model['motores']['equationWorkbench']['operations'][work]
    row['right'] = '-' + row['right']
    with pytest.raises((JournalError, LoweringError)) as caught:
        DerivedSystem(leer_modelo_comun(model))
    assert 'changed' in str(caught.value), caught.value


def repinned(document, reason, change):
    """The model with one declared relation changed and every later operation signed again."""
    model = copy.deepcopy(document['model'])
    operations = model['motores']['equationWorkbench']['operations']
    [row] = [o for o in operations if o['kind'] == 'declare_relation' and o['reason'].startswith(reason[0]) and o['reason'].endswith(reason[1])]
    row['right'] = change(row['right'])
    return sign(model)


def sign(model):
    operations = model['motores']['equationWorkbench']['operations']
    for operation in operations:
        operation.pop('sourceSignatures', None)
    for operation, receipt in zip(operations, build(leer_modelo_comun(copy.deepcopy(model))).receipts):
        if receipt.calculated_input_signatures:
            operation['sourceSignatures'] = dict(receipt.calculated_input_signatures)
    model['motores']['derivedExecution']['sourceSignature'] = source_signature(model, build(model))
    return leer_modelo_comun(model)


BRAKE_POWER, FILM_POWER, BEARING_HEAT = ('Traction', 'the liquid'), ('Traction', 'the film'), ('Immersed bearing', 'insulated')


@pytest.mark.parametrize('reason', [BRAKE_POWER, FILM_POWER, BEARING_HEAT])
def test_a_reversed_interface_sign_is_rejected_even_when_signed_again(document, reason):
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(repinned(document, reason, lambda right: '-(' + right + ')'))
    assert code(caught) == 'rotor_interface_power' and 'is 2 ' in str(caught.value).replace('2.0', '2'), caught.value


def test_a_partial_heat_loss_is_admitted_and_an_excess_is_not(document):
    """Half of the bearing heat may leave to the surroundings; the liquid cannot receive more than the film gives."""
    system = DerivedSystem(repinned(document, BEARING_HEAT, lambda right: '(' + right + ')/2'))
    assert [(n['torque'], n['share']) for n in system.report['derivedExecution']['contactPowers']] == [('bearing_torque', .5)]
    assert '50 % of the power of the bearing torque of rotor leaves the model' in system.contact_powers[0]['message']
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(repinned(document, BEARING_HEAT, lambda right: '3*(' + right + ')/2'))
    assert code(caught) == 'rotor_interface_power', caught.value


# Cases of the second re-check (N-1 to N-3), each run through the whole Engine.
def renumbered(value, count):
    return json.loads(re.sub(r'operation\.(\d+)', lambda found: f'operation.{int(found[1]) + count}', json.dumps(value)))


def prepend(model, *operations):
    """Record operations before the existing ones; every later reference moves with them."""
    workbench = model['motores']['equationWorkbench']
    workbench['operations'] = [*operations, *renumbered(workbench['operations'], len(operations))]
    workbench['cursor'] += len(operations)
    model['motores']['derivedExecution'] = renumbered(model['motores']['derivedExecution'], len(operations))


def relation(left, right):
    return {'kind': 'declare_relation', 'family': 'energy', 'left': left, 'right': right, 'reason': 'Declared power (test)', 'relationKind': 'constitutive'}


def declared(model, reason):
    [row] = [o for o in model['motores']['equationWorkbench']['operations'] if o['kind'] == 'declare_relation'
             and o['reason'].startswith(reason[0]) and o['reason'].endswith(reason[1])]
    return row


def names(replayed):
    return {str(q): key for key, q in [*replayed.introduced.items(), *catalog(replayed.graph, replayed.units).items()]}


def another_first_law(model, replayed, owner, actions):
    """Record the energy journal of `owner` again; the workbench follows its new integrated balance. Returns the quantity ids."""
    balance = lambda result: next(k for k in result.selected if k.startswith('energy.' + owner + '.') and result.graph.nodes[k].kind == 'balance')
    journal = {**model['motores']['energyDerivation'], 'volumes': {k: v for k, v in model['motores']['energyDerivation']['volumes'].items() if k != owner}}
    for action in actions:
        journal = energy.edit_journal(journal, owner, {'kind': action})
    model['motores']['energyDerivation'] = journal
    next(v for v in model['volumenes'] if v['id'] == owner)['supuestos']['energia'].update(replay(journal['volumes'][owner], energy.fundamental, energy.normalize)[-1])
    bare = copy.deepcopy(model)
    kept = {name: bare['motores'].pop(name) for name in ('equationWorkbench', 'derivedExecution')}
    result = build(leer_modelo_comun(bare))
    text = json.dumps(kept).replace('"' + balance(replayed) + '"', '"' + balance(result) + '"')
    model['motores'].update(json.loads(text))
    return names(result)


def hidden_power(model, replayed, sign_):
    q = names(replayed)
    load, omega = q[f'fluid_torque__{ROTOR}(t)'], q[f'omega__{ROTOR}(t)']
    declared(model, BRAKE_POWER)['right'] = 'brakePower'
    prepend(model, {'kind': 'declare_function', 'family': 'energy', 'name': 'brakePower', 'unit': 'W', 'dependencies': [q['t']]}, relation('brakePower', f'{sign_}{load}*{omega}'))
    for operation in model['motores']['equationWorkbench']['operations']:     # the torque law now enters through the power
        if operation['kind'] == 'substitute' and operation['family'] == 'energy' and operation['symbol'] == load:
            operation.update(relation='operation.2', symbol='brakePower')


def friction_also_as_source(model, replayed):
    actions = ('start', 'pressure_stress', 'no_kinetic', 'no_body_work', 'integrate', 'reynolds', 'total', 'enthalpy', 'uniform_state', 'uniform_pressure', 'prescribed_pressure')
    q = another_first_law(model, replayed, BRAKE, actions)
    prepend(model, relation(q[f'energy_source_rate__{BRAKE}(t)'], q[f'fluid_torque__{ROTOR}(t)'] + '*' + q[f'omega__{ROTOR}(t)']))


def heat_in_the_speed(model, replayed):
    row = declared(model, BEARING_HEAT)
    row['right'] += '-2*bearingCoefficient*' + names(replayed)[f'omega__{ROTOR}(t)'] + '^2'


@pytest.mark.parametrize('change', [lambda m, r: hidden_power(m, r, '-'), friction_also_as_source, heat_in_the_speed], ids=['hidden-power', 'work-and-source', 'speed-only-heat'])
def test_accepted_but_wrong_models_of_the_second_check_are_rejected(document, replayed, change):
    """At 3e12ad6 these three ran with a clean budget: 294.568 K instead of 295.561 K, 534 J from 333 J of work, and lost heat."""
    model = copy.deepcopy(document['model'])
    change(model, replayed)
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(sign(model))
    assert code(caught) == 'rotor_interface_power' and 'does not balance' in str(caught.value), caught.value


def short(model):
    model['datos'][model['estudio']['tiempoId']]['declaracion']['texto'] = '20.0'
    model['estudio']['muestras'] = 201
    return Run(sign(model))


def outside_supply(run, liquid):
    """Energy given by the streams up to each sample, from the package enthalpy of the inlet."""
    inlet = liquid[0](ROTOR_DATA['Tin'], ROTOR_DATA['Pin'])
    return ROTOR_DATA['coolantFlow'] * (inlet - run['H__' + BRAKE] / run[f'm__{BRAKE}__1'])


def integral(run, power):
    from scipy.interpolate import CubicSpline
    return CubicSpline(run.t, power).antiderivative()(run.t)


def stored(run):
    total = run['E__' + ROTOR] + run['H__' + BRAKE] + run['U__' + FILM]
    return total - total[0]


def test_a_brake_power_through_an_intermediate_quantity_gives_the_same_run(document, replayed, dynamic):
    model = copy.deepcopy(document['model'])
    hidden_power(model, replayed, '')
    run = short(model)
    assert run['T__' + BRAKE][-1] == pytest.approx(np.interp(20., dynamic.t, dynamic['T__' + BRAKE]), abs=1e-7)
    assert 'contactPowers' not in run.result['procedencia']['compilation']['derivedExecution']


def test_motor_losses_cooled_by_the_water_are_admitted_with_a_notice(document, replayed, liquid):
    """The drive gives 125 % of its shaft power: the rotor work and a loss of a quarter of it, which heats the water."""
    q = names(replayed)
    model = copy.deepcopy(document['model'])
    declared(model, BEARING_HEAT)['right'] += '+' + q[f'motor_torque__{ROTOR}(t)'] + '*' + q[f'omega__{ROTOR}(t)'] + '/4'
    run = short(model)
    work = run['motor_torque__' + ROTOR] * run['omega__' + ROTOR]
    assert np.max(np.abs(stored(run) - integral(run, 1.25 * work + outside_supply(run, liquid)))) < 1e-6 * integral(run, work)[-1]
    compilation = run.result['procedencia']['compilation']
    assert [(n['torque'], n['share']) for n in compilation['derivedExecution']['contactPowers']] == [('motor_torque', 1.25)]
    assert '125 % of the shaft power' in compilation['derivedExecution']['contactPowers'][0]['message']


def test_an_unbalanced_rotor_runs_with_its_body_power_in_the_first_law(document, replayed, liquid):
    model = copy.deepcopy(document['model'])
    unbalance(model)
    q = another_first_law(model, replayed, ROTOR, ('start', 'no_volume_source', 'adiabatic', 'integrate', 'reynolds', 'total'))
    prepend(model, relation(q[f'energy_body_rate__{ROTOR}(t)'], q[f'other_torque__{ROTOR}(t)'] + '*' + q[f'omega__{ROTOR}(t)']))
    model['motores']['derivedExecution']['parameters'][q[f'other_torque__{ROTOR}(t)']] = _datum(model, 'rotor.bodyTorque', .2, 'N*m')
    run = short(model)
    w = run['omega__' + ROTOR]
    work = integral(run, (run['motor_torque__' + ROTOR] + .2) * w)[-1]
    kinetic = ROTOR_DATA['inertia'] * w**2 / 2
    assert work > 300 and np.max(np.abs(run['E__' + ROTOR] - kinetic)) < 1e-6 * work        # 450 J when the first law ignored it
    supplied = integral(run, (run['motor_torque__' + ROTOR] + .2) * w + outside_supply(run, liquid))
    assert np.max(np.abs(stored(run) - supplied)) < 1e-6 * work
    assert 'contactPowers' not in run.result['procedencia']['compilation']['derivedExecution']


def test_the_shear_stress_form_of_the_brake_power_is_admitted(document, replayed):
    """F4 writes the brake power with the wall shear stress; its law makes it the same power as omega tau_f."""
    q = names(replayed)
    model = copy.deepcopy(document['model'])
    load = q[f'fluid_torque__{ROTOR}(t)']
    declared(model, BRAKE_POWER)['right'] = 'wallShearStress*' + q[f'omega__{ROTOR}(t)'] + '*rotorRadius*wettedArea'
    operations = model['motores']['equationWorkbench']['operations']
    law = next('operation.' + str(i) for i, o in enumerate(operations, 1) if o['kind'] == 'substitute' and o['family'] == 'momentum'
               and str(replayed.graph.nodes['operation.' + str(i)].equation.lhs) == 'wallShearStress(t)')
    for operation in operations:
        if operation['kind'] == 'substitute' and operation['family'] == 'energy' and operation['symbol'] == load:
            operation.update(relation=law, symbol='wallShearStress')
    assert DerivedSystem(sign(model)).contact_powers == []


def test_two_rotors_and_a_slipping_clutch():
    """omega_a - omega_b = s + (s0 - s) exp(-r t), J_a omega_a + J_b omega_b = L0 + M t, and the film stores k slip^2."""
    import rotor_clutch_inputs as clutch
    clutched, d = clutch.authored(), clutch.CLUTCH_DATA
    run = Run(leer_modelo_comun(copy.deepcopy(clutched['model'])))
    Ja, Jb, k, M = d['driverInertia'], d['drivenInertia'], d['slip'], d['torque']
    rate = k * (1 / Ja + 1 / Jb)
    steady, start = M / Ja / rate, d['driver0'] - d['driven0']
    slip = steady + (start - steady) * np.exp(-rate * run.t)
    moment = Ja * d['driver0'] + Jb * d['driven0'] + M * run.t
    driver, driven = (moment + Jb * slip) / (Ja + Jb), (moment - Ja * slip) / (Ja + Jb)
    e = np.exp(-rate * run.t)
    heat = k * (steady**2 * run.t + 2 * steady * (start - steady) * (1 - e) / rate + (start - steady)**2 * (1 - e**2) / (2 * rate))
    errors = [np.max(np.abs(run['omega__driver'] - driver)), np.max(np.abs(run['omega__driven'] - driven)), np.max(np.abs(run['U__clutch'] - heat)),
              *(np.max(np.abs(run['U__' + owner])) for owner in ('driver', 'driven'))]
    print('\nclutch: |d omega| %.2g and %.2g 1/s, |dU film| %.2g J of %.2f J, |U rotors| %.2g and %.2g J' % (*errors[:3], heat[-1], *errors[3:]))
    assert max(errors[:2]) < 1e-6 and max(errors[2:]) < 1e-6 * heat[-1]
    assert contact_powers(run.result['procedencia']['compilation']) == EXTERNAL_DRIVE
    row = lambda model: next(o for o in model['motores']['equationWorkbench']['operations'] if o['kind'] == 'declare_relation' and o['reason'].startswith('No slip at both'))
    for change in (lambda right: '-(' + right + ')', lambda right: right.replace('-', '+')):
        model = copy.deepcopy(clutched['model'])
        row(model)['right'] = change(row(model)['right'])
        with pytest.raises(LoweringError) as caught:
            DerivedSystem(sign(model))
        assert code(caught) == 'rotor_interface_power', caught.value
    model = copy.deepcopy(clutched['model'])
    row(model)['right'] = '0*(' + row(model)['right'] + ')'
    assert contact_powers(DerivedSystem(sign(model)).report) == {**EXTERNAL_DRIVE, ('driver', 'fluid_torque'): 1., ('driven', 'motor_torque'): 1.}


# Cases of the third check (P-1 and P-3), each run through the whole Engine.
EXTERNAL_DRIVE = {('driver', 'motor_torque'): 1.}          # with several rotors, an external motor is published
CLUTCH_POWER = '{ta}*{wa}-{tb}*{wb}'


def contact_powers(report):
    return {(n['ownerId'], n['torque']): n['share'] for n in report['derivedExecution'].get('contactPowers', [])}


@pytest.fixture(scope='module')
def clutch():
    import rotor_clutch_inputs
    model = rotor_clutch_inputs.authored()['model']
    q = names(build(leer_modelo_comun(copy.deepcopy(model))))
    ids = {'ta': q['fluid_torque__driver(t)'], 'tb': q['motor_torque__driven(t)'], 'wa': q['omega__driver(t)'], 'wb': q['omega__driven(t)']}
    return model, q, ids


def dry(clutch, power):
    """A dry clutch at its slipping limit: the constant torque driveTorque/2 on both faces."""
    model, q, ids = clutch
    model = copy.deepcopy(model)
    declared(model, ('Viscous clutch', ''))['right'] = 'driveTorque/2'
    declared(model, ('No slip', ''))['right'] = power.format(**ids)
    del model['motores']['derivedExecution']['parameters'][q['slipCoefficient']]
    return sign(model)


def test_a_dry_clutch_with_a_constant_torque(clutch):
    from rotor_clutch_inputs import CLUTCH_DATA as d
    run = Run(dry(clutch, CLUTCH_POWER))
    wa, wb, half = run['omega__driver'], run['omega__driven'], d['torque'] / 2
    assert np.max(np.abs(wa - d['driver0'] - half / d['driverInertia'] * run.t)) < 1e-6 and np.max(np.abs(wb - d['driven0'] - half / d['drivenInertia'] * run.t)) < 1e-6
    inventory = run['E__driver'] + run['E__driven'] + run['U__clutch']
    work = integral(run, d['torque'] * wa)
    assert work[-1] == pytest.approx(1912.5) and np.max(np.abs(inventory - inventory[0] - work)) < 1e-6 * work[-1]
    assert np.max(np.abs(run['U__clutch'] - integral(run, half * (wa - wb)))) < 1e-6 * work[-1]
    assert contact_powers(run.result['procedencia']['compilation']) == EXTERNAL_DRIVE


@pytest.mark.parametrize('power', ['{ta}*{wa}', '{ta}*{wa}+{tb}*{wb}'], ids=['driver-face-only', 'both-faces-added'])
def test_a_dry_clutch_that_creates_energy_is_rejected(clutch, power):
    """At eeaca22 these stored 2160 J and 2407.5 J from 1912.5 J of motor work, the first without any notice."""
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(dry(clutch, power))
    assert code(caught) == 'rotor_interface_power' and 'motor torque of driven' in str(caught.value) and 'fluid torque of driver drives it' in str(caught.value), caught.value


def coupled_model(kind, power=None):
    """The same clutch held in other torques; `power` replaces the power that the film receives."""
    import rotor_clutch_inputs
    model = copy.deepcopy(rotor_clutch_inputs.authored(kind)['model'])
    if power:
        q = names(build(leer_modelo_comun(copy.deepcopy(model))))
        declared(model, ('No slip', ''))['right'] = power.format(**{n: q[n + '(t)'] for n in ('omega__driver', 'omega__driven', 'fluid_torque__driver', 'motor_torque__driver')})
    return sign(model)


def test_a_magnetic_coupling_drives_through_the_body_moment():
    """Q-1: the moment of the body force on the driven rotor is the torque that the driver delivers."""
    run = Run(coupled_model('magnetic'))
    inventory = run['E__driver'] + run['E__driven'] + run['U__clutch']
    work = integral(run, run['motor_torque__driver'] * run['omega__driver'])
    assert work[-1] == pytest.approx(1272.27, abs=.02) and np.max(np.abs(inventory - inventory[0] - work)) < 1e-6 * work[-1]
    assert run['U__clutch'][-1] == pytest.approx(409.6121, abs=1e-3)
    assert contact_powers(run.result['procedencia']['compilation']) == EXTERNAL_DRIVE


@pytest.mark.parametrize('kind, power, reason', [
    ('magnetic', '{fluid_torque__driver}*{omega__driver}', 'fluid torque of driver drives it'),       # stored 1824.62 J at 0291508
    ('magnetic', '-{fluid_torque__driver}*{omega__driver}', 'does not balance'),
    ('motors', '-{motor_torque__driver}*{omega__driver}', 'motor torque of driver drives it'),        # called independent at 0291508
    ('motors', '{motor_torque__driver}*{omega__driver}', 'does not balance')])
def test_a_coupling_held_in_any_torque_is_bounded_by_its_driver(kind, power, reason):
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(coupled_model(kind, power))
    assert code(caught) == 'rotor_interface_power' and reason in str(caught.value), caught.value


def test_a_dry_clutch_written_as_two_motor_torques():
    """Q-2: with both powers in the film the pair is a closed coupling: no motor work and no notice."""
    model = coupled_model('motors')
    model['datos'][model['estudio']['tiempoId']]['declaracion']['texto'] = '5.0'      # the clutch still slips; later the constant torque would reverse the slip
    run = Run(sign(model))
    inventory = run['E__driver'] + run['E__driven'] + run['U__clutch']
    assert run['U__clutch'][-1] == pytest.approx(47.8125) and np.max(np.abs(inventory - inventory[0])) < 1e-6 * run['U__clutch'][-1]
    assert contact_powers(run.result['procedencia']['compilation']) == {}


def test_a_steady_run_without_a_torque_balance_has_no_solution(clutch):
    """Q-4: a constant motor torque that nothing opposes. It ended in an AttributeError at 0291508; steady rotors run since the shaft connections."""
    from core.compilador.steady import SteadySystem
    model = copy.deepcopy(clutch[0])
    old = model['motores']['derivedExecution']
    unit = {q['quantityId']: 'J' for q in old['states']}
    unit.update({q: '1/s' for name, q in clutch[1].items() if name.startswith('omega__')})
    data = lambda key, value, u: _datum(model, 'steady.' + key, value, u)
    model['motores']['derivedExecution'] = {
        **{k: old[k] for k in ('format', 'sourceSignature', 'timeId', 'states', 'parameters', 'reconstructions')}, 'version': 5, 'algebraic': [],
        'unknowns': [r['quantityId'] for r in old['states']], 'invariants': {}, 'checks': [], 'nonlinear': {
            'variables': {r['quantityId']: {k: data(f'{i}.{k}', v, unit[r['quantityId']]) for k, v in (('seedDataId', 1.), ('lowerDataId', -1e5), ('upperDataId', 1e5), ('scaleDataId', 1.))}
                          for i, r in enumerate(old['states'])},
            'residualScales': {r['equationId']: data(f'r{i}', 1., 'N*m' if unit[r['quantityId']] == '1/s' else 'W') for i, r in enumerate(old['states'])},
            'residualTolerance': 1e-9, 'stepTolerance': 1e-9, 'maxIterations': 20, 'maxBacktracks': 20}}
    model['estudio'] = {'tipo': 'steady', 'version': 1, 'metodoSolicitado': 'damped_newton'}
    with pytest.raises(LoweringError, match='no common solution'):
        SteadySystem(model)


def test_the_steady_proof_reads_the_data_of_a_power_solved_by_its_own_row(clutch):
    """The factor ca - cb of the row is 2 N*m*s. Read with its unit it was no number, and the correct power was refused."""
    from core.compilador.steady import SteadySystem
    model = solved(clutch, CLUTCH_POWER, factor=(3., 1.))
    DerivedSystem(model)
    old = model['motores']['derivedExecution']
    speeds = {q for name, q in clutch[1].items() if name.startswith('omega__')}
    data = lambda key, value, u: _datum(model, 'steady.' + key, value, u)
    nonlinear = copy.deepcopy(old['nonlinear'])
    for i, row in enumerate(old['states']):
        speed = row['quantityId'] in speeds
        nonlinear['variables'][row['quantityId']] = {k: data(f'{i}.{k}', v, '1/s' if speed else 'J')
                                                     for k, v in (('seedDataId', 1.), ('lowerDataId', -1e5), ('upperDataId', 1e5), ('scaleDataId', 1.))}
        nonlinear['residualScales'][row['equationId']] = data(f'r{i}', 1., 'N*m' if speed else 'W')
    model['motores']['derivedExecution'] = {
        **{k: old[k] for k in ('format', 'sourceSignature', 'timeId', 'states', 'parameters', 'reconstructions', 'algebraic')}, 'version': 5,
        'unknowns': [row['quantityId'] for row in (*old['states'], *old['algebraic'])], 'invariants': {}, 'checks': [], 'nonlinear': nonlinear}
    model['estudio'] = {'tipo': 'steady', 'version': 1, 'metodoSolicitado': 'damped_newton'}
    with pytest.raises(LoweringError) as caught:    # the proof passes; nothing opposes the motor, so this clutch has no steady speed
        SteadySystem(model)
    assert code(caught) == 'steady_constraint_conflict', caught.value


def solved(clutch, power, factor=None):
    """The film receives slipPower, a nonlinear algebraic unknown with its own row."""
    model, q, ids = clutch
    model = copy.deepcopy(model)
    declared(model, ('No slip', ''))['right'] = 'slipPower'
    law, symbols = power.format(**ids), []
    if factor:      # both sides multiplied by the difference of two data
        symbols = [{'kind': 'declare_symbol', 'family': 'energy', 'name': name, 'unit': 'N*m*s'} for name in ('ca', 'cb')]
    row = 'operation.%d' % (2 + len(symbols))
    prepend(model, {'kind': 'declare_function', 'family': 'energy', 'name': 'slipPower', 'unit': 'W', 'dependencies': [q['t']]}, *symbols,
            relation('(ca-cb)*slipPower', f'(ca-cb)*({law})') if factor else relation('slipPower', law))
    for operation in model['motores']['equationWorkbench']['operations']:
        operation.pop('sourceSignatures', None)
    bare = copy.deepcopy(model)
    del bare['motores']['derivedExecution']
    names_ = {str(value): k for k, value in build(leer_modelo_comun(bare)).introduced.items()}
    unknown = names_['slipPower(t)']
    datum = lambda key, value, unit='W': _datum(model, 'slipPower.' + key, value, unit)
    for name, value in zip(('ca', 'cb'), factor or ()):
        model['motores']['derivedExecution']['parameters'][names_[name]] = datum(name, value, 'N*m*s')
    model['motores']['derivedExecution'].update(version=3, algebraic=[{'quantityId': unknown, 'equationId': row}], nonlinear={
        'variables': {unknown: {'seedDataId': datum('seed', 1.), 'lowerDataId': datum('lower', -1e5), 'upperDataId': datum('upper', 1e5), 'scaleDataId': datum('scale', 30.)}},
        'residualScales': {row: datum('residual', 30., 'N*m*s*W' if factor else 'W')}, 'residualTolerance': 1e-10, 'stepTolerance': 1e-12, 'maxIterations': 30, 'maxBacktracks': 20})
    return sign(model)


def test_a_power_solved_by_its_own_row_is_resolved_before_the_proof(clutch):
    run = Run(solved(clutch, CLUTCH_POWER))
    inventory = run['E__driver'] + run['E__driven'] + run['U__clutch']
    work = integral(run, run['motor_torque__driver'] * run['omega__driver'])
    assert run['U__clutch'][-1] == pytest.approx(409.6121, abs=1e-3) and np.max(np.abs(inventory - inventory[0] - work)) < 1e-6 * work[-1]
    assert contact_powers(run.result['procedencia']['compilation']) == EXTERNAL_DRIVE    # eeaca22 said that all the power left


@pytest.mark.parametrize('power', ['-({ta}*{wa}-{tb}*{wb})', '5*({ta}*{wa}-{tb}*{wb})'], ids=['reversed', 'fivefold'])
def test_a_wrong_power_solved_by_its_own_row_is_rejected(clutch, power):
    """At eeaca22 the film ended at -409.6 J and at 2048 J, with the notices of the correct model."""
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(solved(clutch, power))
    assert code(caught) == 'rotor_interface_power' and 'does not balance' in str(caught.value), caught.value


def test_a_heat_written_with_the_stored_energy_of_the_rotor_is_rejected(document, replayed):
    """P-4 in the Engine: with U = 0, 4 c E/J is 2 c omega^2."""
    q = names(replayed)
    model = copy.deepcopy(document['model'])
    declared(model, BEARING_HEAT)['right'] += '-4*bearingCoefficient*' + q[f'E__{ROTOR}(t)'] + '/' + q[f'J__{ROTOR}(t)']
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(sign(model))
    assert code(caught) == 'rotor_interface_power' and 'does not balance' in str(caught.value), caught.value


# The rigid-rotor momentum journal against the energy of the same volume (review finding F-1).
def neglect_kinetic(model):
    journal = {'format': energy.FORMAT, 'version': 1, 'volumes': {k: v for k, v in model['motores']['energyDerivation']['volumes'].items() if k != ROTOR}}
    for action in ('start', 'no_kinetic', 'no_body_work', 'no_volume_source', 'adiabatic', 'integrate', 'reynolds', 'total'):
        journal = energy.edit_journal(journal, ROTOR, {'kind': action})
    model['motores']['energyDerivation'] = journal
    rotor_volume(model)['supuestos']['energia'] = replay(journal['volumes'][ROTOR], energy.fundamental, energy.normalize)[-1]


def rotor_volume(model):
    return next(v for v in model['volumenes'] if v['id'] == ROTOR)


def unbalance(model):
    model['motores']['momentumDerivation'] = rotor_journal(steps=[s for s in MOMENTUM_STEPS if s != 'balancedAxis'])


CONFLICTS = {'kinetic_energy_review': neglect_kinetic, 'rotor_body_work': unbalance,
             'energy_inactive': lambda model: rotor_volume(model)['balances'].update(energia=False),
             'rotor_open_boundary': lambda model: model['corrientes'][0].update(hasta=ROTOR)}


def test_energy_conflicts_are_published_and_stop_the_execution(document):
    codes = lambda model: {r['code'] for r in momentum.describe_volume(model['motores']['momentumDerivation'], ROTOR, model)['requirements']}
    assert not codes(document['model']) & set(CONFLICTS)
    system = DerivedSystem(leer_modelo_comun(copy.deepcopy(document['model'])))
    for expected, conflict in CONFLICTS.items():
        model = copy.deepcopy(document['model'])
        conflict(model)
        assert codes(model) & set(CONFLICTS) == {expected}
        system.model = model
        with pytest.raises(LoweringError) as caught:
            system._reduced_momentum_admission()
        assert code(caught) == expected, caught.value
    # Another traction power than the deduced one, here without the bearing, does not fit the rotor equation.
    system.model = leer_modelo_comun(copy.deepcopy(document['model']))
    system._reduced_momentum_admission()
    system.replacements[fn('energy_stress_rate', ROTOR)] += fn('omega', ROTOR) * fn('bearing_torque', ROTOR)
    with pytest.raises(LoweringError) as caught:
        system._reduced_momentum_admission()
    assert code(caught) == 'rotor_energy_inconsistent', caught.value


def test_an_unbalanced_rotor_needs_its_body_power_in_the_first_law(document):
    """Reviewer's reproducer: a body torque of 0.2 N m that the first law ignores changed the internal energy by 450 J in 20 s."""
    model = copy.deepcopy(document['model'])
    unbalance(model)
    sign(model)
    replayed = build(model)
    [torque] = [k for k, q in catalog(replayed.graph, replayed.units).items() if str(q) == f'other_torque__{ROTOR}(t)']
    model['motores']['derivedExecution']['parameters'][torque] = _datum(model, 'rotor.bodyTorque', .2, 'N*m')
    model = sign(model)
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(model)
    assert code(caught) == 'rotor_body_work', caught.value


def test_the_speed_of_a_rigid_rotor_cannot_be_prescribed(document):
    model = copy.deepcopy(document['model'])
    selection = model['motores']['derivedExecution']
    [state] = [s for s in selection['states'] if s['equationId'] == document['rows']['rotor']]
    selection['states'].remove(state)
    selection['parameters'][state['quantityId']] = selection['initialValues'].pop(state['quantityId'])
    selection['sourceSignature'] = source_signature(model, build(model))
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(leer_modelo_comun(model))
    assert code(caught) == 'unsupported_operation', caught.value     # the recorded rotor equation would not hold
    # The momentum admission itself also asks for the rotor row, whatever the other rows are.
    system = DerivedSystem(leer_modelo_comun(copy.deepcopy(document['model'])))
    system._reduced_momentum_admission()
    system.selection['states'] = [s for s in system.selection['states'] if s['equationId'] != document['rows']['rotor']]
    with pytest.raises(LoweringError) as caught:
        system._reduced_momentum_admission()
    assert code(caught) == 'unsupported_momentum_regime', caught.value
