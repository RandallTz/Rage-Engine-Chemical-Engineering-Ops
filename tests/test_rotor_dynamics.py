"""Rigid rotor in fixed-axis rotation, deduced from Cauchy's law and coupled to energy (F6 rotor item).

Deduction: the rows published by the momentum journal, their order and their undo, and the inertia, kinetic
energy, contact torque and power checked by quadrature over a solid cylinder that the producer does not know.
Model: motor, rotor and viscous brake heating water (rotor_dynamics_inputs), against an independent DOP853
with package enthalpies, the analytic spin-down and the F4 brake at the same constant speed.

    python -m pytest -q tests/test_rotor_dynamics.py
"""
import copy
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
from core.modelo import leer_modelo_comun  # noqa: E402
from core.modelo.equation_manipulation import EquationGraph  # noqa: E402
from core.modelo.equation_workbench import build  # noqa: E402
from core.modelo.operation_journal import JournalError, replay  # noqa: E402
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
    assert code(caught) == 'rotor_interface_power' and 'is 2 ' in str(caught.value), caught.value


def test_a_partial_heat_loss_is_admitted_and_an_excess_is_not(document):
    """Half of the bearing heat may leave to the surroundings; the liquid cannot receive more than the film gives."""
    DerivedSystem(repinned(document, BEARING_HEAT, lambda right: '(' + right + ')/2'))
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(repinned(document, BEARING_HEAT, lambda right: '3*(' + right + ')/2'))
    assert code(caught) == 'rotor_interface_power', caught.value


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
    from core.mathematics.dimensions import catalog
    from derived_closure_inputs import _datum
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
