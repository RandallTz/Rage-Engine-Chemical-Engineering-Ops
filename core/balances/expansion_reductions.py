"""Subsonic gas outlet deduced from the local momentum balance of a volume.

The stream leaves a stagnant interior through an opening. The Cauchy balance is
taken on the axis of that stream, where the transverse velocity is zero, and is
integrated from the interior to the smallest section:

    rho v dv/dx = -dp/dx,   p = p_r exp(kappa/(kappa-1) l),   rho = rho_r (p/p_r) exp(-l)

l is the logarithm of the temperature ratio T/T_r. The two relations are the
declared closure: an ideal gas with a constant isentropic exponent. Everything
after them is algebra on recorded rows. The result is the mass flux at the
smallest section. A discharge coefficient and an area are data of the model;
the author adds them as a separate constitutive relation.

Two conditions stay on the mass-flux row and are checked while a run advances:
the interior pressure is not below the exterior one (no reversed flow), and the
speed is not above the local speed of sound (no choking). In a subsonic stream
the pressure of the smallest section is the exterior pressure; at the speed of
sound that is no longer true, so the flow law ends there.
"""
import sympy as sp
from core.mathematics.preparation import reused
from core.modelo.equation_manipulation import EquationGraph

EXPANSION_FLAGS = ('isentropicExpansion', 'stagnantInterior', 'subsonicOutlet')
GROUP = 'Gas outlet'
EXPANSION_LABELS = {
    'isentropicExpansion': (GROUP, 'Ideal gas expands at constant entropy, constant exponent'),
    'stagnantInterior': (GROUP, 'Stream starts from the stagnant interior'),
    'subsonicOutlet': (GROUP, 'Subsonic outlet at the exterior pressure'),
}
PREMISES = ('pressureStress', 'massContinuity', 'negligibleViscousStress', 'negligibleBodyForce', 'zeroVelocityY', 'zeroVelocityZ', 'zeroLocalAccumulation')
# Units of the symbols that this reduction introduces; the workbench reads them.
UNITS = {'kappa': '1', 'log_T_ratio': '1', 'rho_r': 'kg/m3', 'p_exterior': 'Pa', 'x_r': 'm', 'x_e': 'm', 'C_v': 'm2/s2',
         'l_outlet': '1', 'v_outlet': 'm/s', 'rho_outlet': 'kg/m3', 'sound_outlet': 'm/s', 'G_outlet': 'kg/(m2*s)'}


def check(state, require):
    """Order of the recorded steps; called by the momentum journal normalizer."""
    if state['isentropicExpansion']:
        require(state['form'] == 'local' and all(state[k] for k in PREMISES),
                'The expansion of an outgoing stream needs the local form with separated pressure and mass continuity, no viscous stress, '
                'no body force, no transverse velocity on the axis of the stream and no local accumulation.')
        require(not state['negligibleConvection'] and not state['referenceDensity'] and not state['divergenceFree'],
                'An expanding stream accelerates and changes its density; keep convection and a variable density.')
        require(not any(state[k] for k in ('invariantX', 'velocityInvariantX', 'zeroVelocityX')),
                'The stream expands along x; its pressure and velocity vary along that axis.')
    if state['stagnantInterior']:
        require(state['isentropicExpansion'], 'Declare the expansion law before its stagnant reference state.')
    if state['subsonicOutlet']:
        require(state['stagnantInterior'], 'Integrate from the stagnant interior before evaluating the outlet section.')


def _merge(expression):
    """Collect the exponentials of each product: exp(a) exp(b) = exp(a + b), with the exponent simplified."""
    return sp.powsimp(expression, combine='exp').replace(lambda e: isinstance(e, sp.exp), lambda e: sp.exp(sp.factor(e.exp)))


def extend_expansion(graph, state):
    """Append the outlet rows to a local Cauchy graph; returns the rows to publish."""
    if not state.get('isentropicExpansion'):
        return []
    x, y, z, t = sp.symbols('x y z t', real=True)
    time = lambda name: sp.Function(name)(t)  # noqa: E731
    kappa, start, end = sp.symbols('kappa x_r x_e', real=True)
    p_r, rho_r = time('p_r'), time('rho_r')
    v, p, rho, l = (sp.Function(name)(x, t) for name in ('v_x', 'p', 'rho', 'log_T_ratio'))
    a = kappa / (kappa - 1)
    graph.names.update({kappa: r'\kappa', p_r: 'p_r(t)', rho_r: r'\rho_r(t)', start: 'x_r', end: 'x_e',
                        l: r'\ln\frac{T}{T_r}(x,t)', time('l_outlet'): r'\ln\frac{T_e}{T_r}(t)', time('v_outlet'): 'v_e(t)',
                        time('rho_outlet'): r'\rho_e(t)', time('p_exterior'): 'p_e(t)', time('sound_outlet'): 'a_e(t)',
                        time('G_outlet'): 'G_e(t)', time('C_v'): 'C_v(t)'})
    declare = lambda key, lhs, rhs, title, reasons, kind='constitutive', predicates=(), inputs=(), rule='constitutive_premise': (  # noqa: E731
        graph.add(key, lhs, rhs, title, rule, inputs, reasons, 'momentum', kind=kind, predicates=predicates), key)[1]
    rate = graph.nodes['local.x.zero-rate']
    graph.substitute('expansion.steady', rate.inputs[0], {rate.equation.lhs: sp.S.Zero},
                     'Apply the recorded zero accumulation: the stream crosses the opening much faster than the interior state changes',
                     inputs=('local.x.zero-rate',))
    axis = {f: sp.Function(f.func.__name__)(x, t) for f in graph.nodes['expansion.steady'].equation.atoms(sp.core.function.AppliedUndef)}
    graph.substitute('expansion.axis', 'expansion.steady', axis, 'Evaluate on the axis of the stream; x is the distance along it',
                     ('The axis of the stream is a streamline: v_y = v_z = 0 on it',))
    graph.transform('expansion.force', 'expansion.axis', lambda e: e.doit(), 'Evaluate the derivatives on the axis', 'evaluate_derivatives')
    if graph.nodes['expansion.force'].equation.has(y, z):
        raise ValueError('The axial balance keeps a transverse term.')
    exponent = (sp.Gt(kappa, 1, evaluate=False),)
    law = declare('expansion.isentrope', p, p_r * sp.exp(a * l), 'Isentropic expansion of an ideal gas with a constant exponent',
                  ('No heat exchange and no friction between the interior and the smallest section',
                   'kappa is a declared datum with its range of validity', 'l is the logarithm of the temperature ratio T/T_r'), predicates=exponent)
    gas = declare('expansion.gas', rho, rho_r * p / (p_r * sp.exp(l)), 'Ideal-gas density of the stream at constant composition',
                  ('No condensation and no reaction between the interior and the smallest section',))
    pressure = graph.nodes[law].equation.rhs
    graph.substitute('expansion.density', gas, {p: pressure}, 'Substitute the expansion law in the density', inputs=(law,))
    density = graph.nodes['expansion.density'].equation.rhs
    graph.substitute('expansion.momentum', 'expansion.force', {p: pressure, rho: density},
                     'Substitute both relations in the axial momentum balance', inputs=(law, 'expansion.density'))
    graph.transform('expansion.gradient', 'expansion.momentum', lambda e: _merge(e.doit() / density),
                    'Divide by the density', 'divide', (sp.Ne(rho_r, 0, evaluate=False), 'The density of the stream is rho_r times a positive factor'))
    C = time('C_v')
    graph.integrate('expansion.integral', 'expansion.gradient', x, C, 'Integrate along the axis; keep the integration quantity')
    if not state.get('stagnantInterior'):
        return ['expansion.integral']
    graph.substitute('expansion.reference', 'expansion.integral', {x: start}, 'Evaluate the integral in the interior')
    graph.substitute('expansion.reference-value', 'expansion.reference', {v.subs(x, start): sp.S.Zero, l.subs(x, start): sp.S.Zero},
                     'Apply the stagnant interior state', ('v(x_r,t) = 0 and T(x_r,t) = T_r(t): the interior is at rest and uniform',))
    graph.transform('expansion.reference-collected', 'expansion.reference-value',
                    lambda e: sum(sp.cancel(c) * C**power for (power,), c in sp.Poly(sp.together(e), C).terms()), 'Collect the integration quantity', 'collect')
    constant = graph.isolate('expansion.constant', 'expansion.reference-collected', C, 'Determine the integration quantity')
    graph.substitute('expansion.energy', 'expansion.integral', {C: constant.rhs}, 'Substitute the integration quantity', inputs=('expansion.constant',))
    if not state.get('subsonicOutlet'):
        return ['expansion.energy']
    l_e, v_e, p_e, rho_e, sound, flux = (time(n) for n in ('l_outlet', 'v_outlet', 'p_exterior', 'rho_outlet', 'sound_outlet', 'G_outlet'))
    at = {f.subs(x, end): value for f, value in ((l, l_e), (v, v_e), (p, p_e), (rho, rho_e))}

    def outlet(key, source, title):
        graph.substitute(key + '-section', source, {x: end}, title)
        graph.substitute(key, key + '-section', at, 'Name the state of the smallest section',
                         ('Subsonic stream: the pressure of the smallest section is the exterior pressure',))
        return key

    outlet('expansion.outlet-pressure', law, 'Evaluate the expansion law at the smallest section')
    ratio = graph.isolate('expansion.outlet-temperature', 'expansion.outlet-pressure', l_e, 'Solve the temperature ratio from the exterior pressure')
    outlet('expansion.outlet-density', 'expansion.density', 'Evaluate the density at the smallest section')
    outlet('expansion.outlet-energy', 'expansion.energy', 'Evaluate the integrated balance at the smallest section')
    square = sp.factor(2 * graph.nodes['expansion.outlet-energy'].equation.rhs)
    graph.add('expansion.outlet-speed', v_e, sp.sqrt(square), 'Take the root of a stream that leaves the volume', 'isolate',
              ('expansion.outlet-energy',), ('Outgoing stream: v_e >= 0',), 'momentum', kind='balance')
    slope = _merge(sp.diff(pressure, l) / sp.diff(density, l)).subs(x, end).xreplace(at)
    graph.add('expansion.sound-speed', sound**2, slope, 'Speed of sound at the smallest section: derivative of the pressure by the density along the expansion law',
              'definition', (law, 'expansion.density'), (), 'momentum', kind='definition')
    graph.add('expansion.flux-definition', flux, rho_e * v_e, 'Define the mass flux at the smallest section', 'definition', family='momentum', kind='definition')
    values = {rho_e: graph.nodes['expansion.outlet-density'].equation.rhs, v_e: sp.sqrt(square)}
    close = lambda e: e.xreplace(values).xreplace({l_e: ratio.rhs})  # noqa: E731
    subsonic = sp.Ge(sp.factor(slope - square).xreplace({l_e: ratio.rhs}), 0, evaluate=False)
    graph.add('expansion.mass-flux', flux, close(rho_e * v_e), 'Mass flux from the interior state and the exterior pressure', 'substitution',
              ('expansion.flux-definition', 'expansion.outlet-density', 'expansion.outlet-speed', 'expansion.outlet-temperature', 'expansion.sound-speed'),
              ('Valid while the speed at the smallest section is not above the speed of sound',), 'momentum', kind='balance', predicates=(subsonic, *exponent))
    return ['expansion.mass-flux']


@reused(maxsize=8)
def _published(values):
    """The same rows without a volume, for the development panel."""
    from .momentum_derivation import cartesian_relations, fundamental
    state = {**fundamental(), **{k: True for k in PREMISES}, **dict(zip(EXPANSION_FLAGS, values))}
    graph = EquationGraph()
    rate, convection, force = cartesian_relations(state, material=True)[0]
    graph.add('local.x', rate + convection, force, 'Axial momentum balance under the recorded assumptions', family='momentum')
    graph.add('local.x.zero-rate', rate, 0, 'No local accumulation', 'assumption', ('local.x',), family='momentum', kind='constraint')
    extend_expansion(graph, state)
    return tuple(row for row in graph.rows() if row['id'].startswith('expansion.'))


def expansion_nodes(state):
    if not state.get('isentropicExpansion'):
        return {}
    return {row['id']: row for row in _published(tuple(bool(state[k]) for k in EXPANSION_FLAGS))}


def journal_rows(previous, state):
    """Rows added or changed by one journal operation."""
    before = expansion_nodes(previous)
    return [row for key, row in expansion_nodes(state).items() if before.get(key, {}).get('latex') != row['latex']]
