"""Rigid body in fixed-axis rotation, deduced from Cauchy's law (F6 rotor).

Extends the integral form of the momentum journal; the two-port angular path of a fluid
passage (momentum_transport) is a different branch and is unchanged. Each flag is one
recorded assumption or definition:

    materialBoundary  the control boundary moves with the material: v_b = v
    axialMoment       axial moment of Cauchy's law, integrated over the body
    rigidRotation     v = omega(t) e_z x r
    axialInertia      J = integral of rho (x^2 + y^2) dV; dJ/dt = 0 follows from continuity
    contactTorques    the surface moment split over coupling, bearing and working surface
    balancedAxis      the centre of mass lies on the axis: uniform gravity has no moment

One sign convention: moments and omega are positive about +z. The motor torque acts ON the
rotor; the fluid and bearing torques are delivered BY the rotor. A power is positive into the
body that receives it. No torque law is chosen here.
"""

import sympy as sp

from core.mathematics.preparation import reused
from core.modelo.operation_journal import JournalError
from .material_equations import VolumeIntegral as VI, BoundaryFlux as BF

RIGID_FLAGS = ('materialBoundary', 'axialMoment', 'rigidRotation', 'axialInertia', 'contactTorques', 'balancedAxis')
GROUP = 'Rigid body in fixed-axis rotation'
RIGID_LABELS = {
    'materialBoundary': (GROUP, 'Boundary moves with the material'),
    'axialMoment': (GROUP, 'Take the axial moment of the body'),
    'rigidRotation': (GROUP, 'Rigid rotation about the fixed axis'),
    'axialInertia': (GROUP, 'Define the axial moment of inertia over the body'),
    'contactTorques': (GROUP, 'Split the surface moment: coupling, bearing, working surface'),
    'balancedAxis': (GROUP, 'Centre of mass on the axis'),
}


def check(state, require):
    """Order of the recorded steps; called by the momentum journal normalizer."""
    if state['materialBoundary']:
        require(state['form'] == 'integral' and not state['fixedBoundary'],
                'A boundary that moves with its material needs the integral form and cannot also be fixed.')
    if state['axialMoment']:
        require(state['materialBoundary'] and state['form'] == 'integral',
                'Integrate Cauchy conservation over a body with a material boundary before taking its axial moment.')
    if state['rigidRotation']:
        require(state['axialMoment'] and state['massContinuity'],
                'Take the axial moment and record total mass continuity before restricting the body to a rigid rotation.')
        require(not state['pressureStress'],
                'The stress inside a rigid body is not determined by its motion; keep the general Cauchy stress.')
    if state['axialInertia']:
        require(state['rigidRotation'], 'The axial inertia is a constant of a rigid rotation; declare that motion first.')
    if state['contactTorques']:
        require(state['axialInertia'], 'Define the axial inertia before splitting the surface moment.')
    if state['balancedAxis']:
        require(state['axialInertia'] and state['uniformGravity'],
                'A centre of mass on the axis removes the moment of a uniform body force only; record uniform gravity and the inertia first.')


def energy_findings(model, owner, state):
    """Conflicts between the rigid-rotor assumptions and the rest of the model, as (code, message).

    Published as requirements of the momentum development and enforced before execution.
    """
    if not state['contactTorques']:
        return []
    from core.modelo.operation_journal import replay
    from . import energy_derivation as energy
    volume = next(v for v in model['volumenes'] if v['id'] == owner)
    findings = []
    if any(owner in (stream['desde'], stream['hasta']) for stream in model.get('corrientes', [])):
        findings.append(('rotor_open_boundary', 'A material stream touches ' + owner + ', but the boundary of the rigid body moves with its material. Remove the stream or the rigid-body assumptions.'))
    if not volume['balances']['energia']:
        findings.append(('energy_inactive', 'Enable energy in ' + owner + ' to account for the shaft power; momentum alone cannot supply a coupled rotor.'))
        return findings
    entry = model['motores'].get('energyDerivation', {}).get('volumes', {}).get(owner)
    assumed = replay(entry, energy.fundamental, energy.normalize)[-1] if entry else volume['supuestos'].get('energia') or {}
    if assumed.get('sinCinetica'):
        findings.append(('kinetic_energy_review', 'Energy neglects the kinetic energy of ' + owner + ', but its rotor equation stores it. Retain kinetic energy in the first law.'))
    if assumed.get('sinFuerzasVolumen') and not state['balancedAxis']:
        findings.append(('rotor_body_work', 'Energy neglects the body-force power of ' + owner + ', but its rotor equation keeps the moment of the body force. Record the centre of mass on the axis or retain the body-force power.'))
    return findings


def _uniform_factors(expression):
    """Take factors that do not vary over the body outside its integrals (linearity)."""
    def varies(factor):
        return any(str(s) in ('x', 'y', 'z') or str(s).startswith('basis_') for s in factor.atoms(sp.Symbol))

    def pull(node):
        total = sp.S.Zero
        for term in sp.Add.make_args(sp.expand(node.args[0])):
            outside, inside = [], []
            for factor in sp.Mul.make_args(term):
                (inside if varies(factor) else outside).append(factor)
            if not inside:
                return node   # a uniform integrand is the measure itself; leave it
            total += sp.Mul(*outside) * node.func(sp.Mul(*inside))
        return total
    return sp.expand(sp.expand(expression).replace(lambda n: isinstance(n, (VI, BF)), pull))


def _recognize(expression, definition):
    """Add c (left - right) = 0 of a definition so that its integrals leave the expression.

    c is read from one integral of the definition; the rewrite is an identity for every c.
    """
    expression, total = _uniform_factors(expression), _uniform_factors(definition.rhs)
    for atom in sorted(total.atoms(VI, BF), key=sp.srepr):
        if expression.has(atom):
            c = sp.cancel(expression.coeff(atom) / total.coeff(atom))
            return sp.expand(expression - c * total + c * definition.lhs)
    return expression


def extend_rotor(graph, state, *, add, integrate, stress, body, velocity, density, substitutions, final):
    """Append the rigid-body rows to the integrated Cauchy graph of momentum_transport."""
    x, y, z = coordinates = sp.symbols('x y z', real=True)
    t = sp.Symbol('t', real=True)
    basis = sp.symbols('basis_x basis_y basis_z', real=True)
    v = velocity
    time = lambda name: sp.Function(name)(t)

    def step(key, source, change, title, rule, inputs=(), assumptions=(), family='momentum'):
        """One recorded rewrite of both sides; `change` acts on the typed expression."""
        equation = graph.nodes[source].equation
        add(key, change(equation.lhs), change(equation.rhs), title, rule, (source, *inputs), assumptions, kind=graph.nodes[source].kind, family=family)
        return key

    def replace(key, source, relation, title, family='momentum'):
        definition = graph.nodes[relation].equation
        return step(key, source, lambda e: _recognize(e, definition), title, 'substitution', (relation,), family=family)

    # --- axial moment of Cauchy's law over the body --------------------------------------------
    graph.combine('rigid.moment', ['local.y', 'local.x'], 'Take the axial moment of the Cauchy components', [x, -y])
    symmetry = add('rigid.symmetric-stress', stress[0][1], stress[1][0], 'Declare symmetric Cauchy stress', 'assumption',
                   assumptions=('No distributed body couples; classical Cauchy continuum',), kind='constraint')
    symmetric = {stress[0][1]: stress[1][0]}
    graph.substitute('rigid.symmetric', 'rigid.moment', symmetric, 'Apply stress symmetry to the moment balance', inputs=(symmetry,))
    arm = density * (x * v[1] - y * v[0])
    L = time('rotor_angular_momentum')
    graph.names[L] = r'L_z(t)'
    current = integrate('rigid.angular', 'rigid.symmetric', arm, [arm * w for w in v],
                        [(x * stress[1][j] - y * stress[0][j]).xreplace(symmetric) for j in range(3)],
                        density * (x * body[1] - y * body[0]), L)
    if not state['rigidRotation']:
        final.append(current)
        return final

    # --- rigid rotation: kinematics applied to the inventory -----------------------------------
    omega = time('omega')
    field = {v[0]: -omega * y, v[1]: omega * x, v[2]: sp.S.Zero}
    motion = tuple(add('rigid.velocity-' + axis, q, value, 'Rigid rotation about the fixed axis · ' + axis + ' component', 'assumption',
                       assumptions=('Rigid body; the axis z is fixed; omega is positive about +z',), kind='constraint')
                   for axis, (q, value) in zip('xyz', field.items()))
    # Densities already carry a recorded constant-density premise when there is one.
    rigid = lambda e: _uniform_factors(e.xreplace(field).doit())
    step('rigid.angular-inventory', 'rigid.angular.inventory', rigid, 'Evaluate the angular momentum of the rigid rotation',
         'field_substitution', motion)
    if not state['axialInertia']:
        final.extend([current, 'rigid.angular-inventory'])
        return final

    # --- J is a definition; its constancy follows from mass continuity -------------------------
    J = time('J')
    rho = density
    square = x**2 + y**2
    add('rigid.continuity', sp.diff(rho, t) + sum(sp.diff(rho * w, q) for w, q in zip(v, coordinates)), 0,
        'Total mass continuity of the body', 'declared_law', kind='balance', family='matter')
    graph.transform('rigid.second-moment', 'rigid.continuity', lambda e: sp.expand(square * e),
                    'Multiply mass continuity by the squared distance to the axis', 'multiply')
    # Product rule: r^2 div(rho v) = div(rho r^2 v) - rho v.grad(r^2).
    rate = integrate('rigid.inertia', 'rigid.second-moment', rho * square, [rho * square * w for w in v], [sp.S.Zero] * 3,
                     rho * (2 * x * v[0] + 2 * y * v[1]), J, family='matter')
    constant = step('rigid.constant-inertia', rate, lambda e: rigid(e), 'A rigid rotation keeps every distance to the axis',
                    'field_substitution', motion, family='matter')
    if graph.nodes[constant].equation.rhs != 0:
        raise JournalError('The axial inertia of a rigid rotation must be constant.')
    inventory = replace('rigid.angular-inertia', 'rigid.angular-inventory', 'rigid.inertia.inventory', 'Recognize the axial inertia in the angular momentum')
    graph.differentiate('rigid.angular-rate', inventory, t, 'Differentiate the angular momentum')
    graph.substitute('rigid.constant-rate', 'rigid.angular-rate', {sp.Derivative(J, t): sp.S.Zero}, 'Use the constant axial inertia', inputs=(constant,))
    left = sp.Derivative(L, t)
    graph.substitute('rigid.rotation', current, {left: graph.nodes['rigid.constant-rate'].equation.rhs},
                     'Substitute the angular-momentum rate of the rigid body', inputs=('rigid.constant-rate',))

    # --- mechanical energy: v . (Cauchy), with continuity removing v^2/2 ------------------------
    speed2 = sum(w**2 for w in v)
    graph.combine('mechanical.local', ['local.x', 'local.y', 'local.z', 'rigid.continuity'],
                  'Multiply Cauchy conservation by the velocity and mass continuity by -v^2/2', [*v, -speed2 / 2])
    graph.nodes['mechanical.local'].family = 'energy'
    K = time('rotor_energy')
    graph.names[K] = r'K(t)'
    kinetic = rho * speed2 / 2
    traction = [sum(v[i] * stress[i][j] for i in range(3)) for j in range(3)]
    internal = sum(stress[i][j] * sp.diff(v[i], coordinates[j]) for i in range(3) for j in range(3))
    power = integrate('mechanical', 'mechanical.local', kinetic, [kinetic * w for w in v], traction,
                      -internal + rho * sum(a * b for a, b in zip(v, body)), K, family='energy')
    bounded = lambda e: rigid(e.xreplace(symmetric))
    step('mechanical.kinetic-field', 'mechanical.inventory', rigid, 'Evaluate the kinetic energy of the rigid rotation', 'field_substitution', motion, family='energy')
    replace('mechanical.kinetic-energy', 'mechanical.kinetic-field', 'rigid.inertia.inventory', 'Recognize the axial inertia in the kinetic energy', 'energy')
    # The stress power -integral of sigma : grad v vanishes here: grad v is skew and sigma symmetric.
    work = step('mechanical.rigid', power, bounded, 'Rigid motion with symmetric stress · no internal stress power', 'field_substitution', (*motion, symmetry), family='energy')
    W = time('energy_stress_rate')
    graph.names[W] = r'\dot W_\sigma'
    add('mechanical.traction-power', W, sum(BF(f * e) for f, e in zip(traction, basis)),
        'Evaluate the first-law traction power in components', 'definition', family='energy', kind='definition')
    boundary = step('mechanical.boundary-power', 'mechanical.traction-power', bounded, 'Traction power of a rigid rotation', 'field_substitution', (*motion, symmetry), family='energy')
    add('mechanical.total-energy', time('E'), time('U') + K, 'Total energy is internal plus kinetic energy', 'definition',
        assumptions=('Specific kinetic energy is v.v/2, integrated over the body',), family='energy', kind='definition')

    # --- body moment, then the contact partition ------------------------------------------------
    other = time('other_torque')
    graph.names[other] = r'\tau_{\mathrm{body}}(t)'
    moment = VI(sp.expand((rho * (x * body[1] - y * body[0])).xreplace(substitutions)))
    rows = ['rigid.rotation', work, boundary]
    moment = _uniform_factors(moment)
    if moment != 0:
        add('rigid.body-moment', other, moment, 'Define the axial moment of the body force')
        rows[0] = replace('rigid.rotation-body', rows[0], 'rigid.body-moment', 'Use the axial moment of the body force')
        rows[1] = replace('mechanical.rigid-body', rows[1], 'rigid.body-moment', 'Use the axial moment of the body force', 'energy')
        if state['balancedAxis']:
            # With a recorded constant density the factor rho is already outside the integral.
            first = [VI(rho.xreplace(substitutions) * q) for q in (x, y)]
            centre = {atom: sp.S.Zero for q in first for atom in _uniform_factors(q).atoms(VI)}
            premises = tuple(add('rigid.centre-' + axis, integral, 0, 'Centre of mass on the axis · first moment of mass along ' + axis, 'assumption', kind='constraint')
                             for axis, integral in zip('xy', centre))
            step('rigid.no-body-moment', 'rigid.body-moment', lambda e: e.xreplace(centre), 'Uniform gravity has no moment about an axis through the centre of mass', 'substitution', premises)
            for index, key in ((0, 'rigid.rotation-balanced'), (1, 'mechanical.rigid-balanced')):
                family = 'momentum' if index == 0 else 'energy'
                rows[index] = step(key, rows[index], lambda e: e.xreplace({other: sp.S.Zero}), 'Apply the zero body moment', 'substitution', ('rigid.no-body-moment',), family=family)
    if state['contactTorques']:
        motor, bearing, fluid = time('motor_torque'), time('bearing_torque'), time('fluid_torque')
        graph.names.update({motor: r'\tau_{\mathrm{motor}}(t)', bearing: r'\tau_{\mathrm{bearing}}(t)', fluid: r'\tau_f(t)'})
        surface = sum(BF((x * stress[1][j] - y * stress[0][j]).xreplace(symmetric) * e) for j, e in enumerate(basis))
        add('rigid.contact-torques', motor - fluid - bearing, surface, 'Split the axial surface moment over the body surface', 'boundary_partition',
            assumptions=('The surface is the coupling section, the bearing surface and the working surface; the rest is free of traction',
                         'Motor torque acts on the rotor; fluid and bearing torques are delivered by the rotor'), kind='definition')
        rows[0] = replace('rigid.rotor', rows[0], 'rigid.contact-torques', 'Rotor equation · moments about the fixed axis')
        rows[1] = replace('mechanical.power', rows[1], 'rigid.contact-torques', 'Rotational power balance of the rotor', 'energy')
        rows[2] = replace('mechanical.contact-power', rows[2], 'rigid.contact-torques', 'Traction power through the contact torques', 'energy')
    for key in rows[1:]:
        graph.nodes[key].dependent = True   # consequences of the momentum balance, never extra equations
    final.extend([rows[0], constant, 'mechanical.kinetic-energy', 'mechanical.total-energy', *rows[1:]])
    return final


@reused(64)
def _nodes(flags):
    """Rigid-body rows of one journal state, from the same graph the workbench publishes."""
    from core.modelo.equation_manipulation import EquationGraph
    from . import momentum_derivation as momentum
    from .momentum_transport import extend_transport
    state = {**momentum.fundamental(), 'form': 'integral', **{key: True for key in flags}}
    graph = EquationGraph()
    for axis, (rate, transport, force) in zip('xyz', momentum.cartesian_relations(momentum.fundamental())):
        graph.add('local.' + axis, rate + transport, force, 'Fundamental Cauchy conservation')
    final = set(extend_transport(graph, state))
    return {row['id']: {**{k: row[k] for k in ('id', 'title', 'latex', 'family', 'kind', 'dependent', 'derivation')}, 'final': row['id'] in final}
            for row in graph.rows() if row['id'].startswith(('rigid.', 'mechanical.'))}


def rigid_nodes(state):
    if not state['axialMoment']:
        return {}
    return _nodes(tuple(sorted(key for key, value in state.items() if value is True)))


def journal_rows(previous, state):
    """Rows added or changed by one journal operation."""
    before = rigid_nodes(previous)
    return [{k: v for k, v in item.items() if k != 'final'} for key, item in rigid_nodes(state).items()
            if before.get(key, {}).get('latex') != item['latex']]
