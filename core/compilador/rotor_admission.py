"""Admission of a rigid rotor: its contact powers must agree with every first law (F6 rotor, F-1 and F-2).

The integrated budget check compares an inventory with the integral of its own rate, so it measures
integration accuracy and accepts a relation with the wrong sign. This check is algebraic and runs before
integration. It reads the first-law row of each journal, resolves only the work and heat rates through the
relations that the run uses, and stops at the contact torques.

For a contact torque tau the rotor row holds r omega tau, with r = +1 for the motor and -1 for the fluid
and the bearing. Summed over the volumes, the coefficient is c r omega tau, where c is the share of that
power that crosses the outer boundary of the model. It must lie between 0 (an interface inside the model)
and 1 (the other side is not modelled). A reversed sign gives 2; heat counted besides work gives -1.
"""
import sympy as sp

from core.balances.rotor_reductions import energy_findings
from .derived_graph import LoweringError

CONTACTS = {'motor_torque': 1, 'fluid_torque': -1, 'bearing_torque': -1}
WORK = ('energy_stress_rate', 'energy_viscous_rate', 'energy_body_rate')
HEAT = 'energy_heat_rate'


def check(system, owner, state):
    for code, message in energy_findings(system.model, owner, state):
        raise LoweringError(code, message, 'momentum.' + owner + '.rigid.rotor')
    t = system.time
    quantity = lambda name, volume: sp.Function(name + '__' + volume)(t)
    volumes = [v['id'] for v in system.model['volumenes'] if v['balances']['energia']]
    rows = {v: _first_law(system, v) for v in volumes}

    def resolve(expression, names):
        """Replace the named rates by their recorded relations, never the torques or their laws."""
        targets = {quantity(name, v) for name in names for v in volumes}
        for _ in range(2 * len(targets) + 1):
            found = {q: system.replacements[q] for q in expression.atoms(sp.core.function.AppliedUndef) & targets
                     if q in system.replacements and q not in system.parameter_symbols}
            if not found:
                break
            expression = expression.xreplace(found)
        return sp.expand(expression)

    omega = quantity('omega', owner)
    # The rotor alone: first law minus mechanical-energy balance leaves its heat and source, no work.
    power = system.graph.nodes['momentum.' + owner + '.mechanical.power'].equation.rhs
    key, first_law = rows[owner]
    supplied = {quantity(name, owner): 0 for name in (HEAT, 'energy_source_rate')}
    residual = sp.simplify(resolve(first_law, WORK).xreplace(supplied) - power)
    if residual != 0:
        raise LoweringError('rotor_energy_inconsistent', 'The work in the first law of ' + owner + ' differs from the power of its rotor equation by '
                            + str(residual) + '. Use the deduced traction power and account for the body moment.', key)

    work = resolve(sp.Add(*(rhs for _, rhs in rows.values())), WORK)
    total = resolve(work, (*WORK, HEAT))
    w = sp.Dummy('omega')
    for name, sign in CONTACTS.items():
        torque, tau = quantity(name, owner), sp.Dummy(name)
        for expression, kind in ((work, 'work'), (total, 'work and heat')):
            share = sign * sp.diff(expression.xreplace({omega: w, torque: tau}), w, tau)
            _admit(system, share, 'The ' + kind + ' of ' + name + ' of ' + owner, key)
        work = work.xreplace({torque: sp.S.Zero})
    if work.has(omega):
        raise LoweringError('rotor_interface_power', 'A first law contains surface work with the speed of ' + owner
                            + ' that is not written with its contact torques; it cannot be compared with the rotor.', key)
    for volume in volumes:
        heat = quantity(HEAT, volume)
        if total.has(heat):
            _admit(system, sp.diff(total, heat), 'The heat rate of ' + volume, rows[volume][0])


def _first_law(system, volume):
    prefix = 'energy.' + volume + '.'
    for key in system.replayed.selected:
        node = system.graph.nodes[key]
        if key.startswith(prefix) and node.kind == 'balance' and isinstance(node.equation.lhs, sp.Derivative):
            return key, node.equation.rhs
    raise LoweringError('rotor_energy_inconsistent', 'The first law of ' + volume + ' has no integrated inventory rate to compare with the rotor.')


def _admit(system, share, label, key):
    value = sp.simplify(system._expand(share).subs(system.parameter_values))
    if value.is_number is not True or not -1e-12 <= float(value) <= 1 + 1e-12:
        raise LoweringError('rotor_interface_power', label + ' does not balance between the volumes: the share that leaves the model is '
                            + str(value) + ' and must lie between 0 and 1. Check the sign of the interface relations.', key)
