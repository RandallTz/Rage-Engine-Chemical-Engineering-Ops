"""Admission of rigid rotors: their contact powers must agree with every first law (F6 rotor, F-1, F-2, N-1 to N-3).

The integrated budget check compares an inventory with the integral of its own rate, so it measures
integration accuracy and accepts a relation with the wrong sign. This check is algebraic and runs before
integration. It sums the first-law rows of all volumes and resolves every recorded relation, whatever
quantity carries it, down to the speeds and the torques. For each torque tau of a rotor, with r the sign
with which the rotor row holds omega tau, the sum must have the form

    d(sum of inventories)/dt = streams and data + sum of r s omega tau,   with constant s.

The share s is the part of that power that crosses the outer boundary of the model: 0 when both sides
of the contact are modelled, 1 when the other side is not. A term that keeps a speed after this, such as
c omega^2 written without its torque, is attributed by replacing the torques by their laws and solving for
the constant shares that reproduce it at more points than unknowns. If none do, the model is rejected.

- Fluid and bearing: the rotor delivers the power, and no more than all of it can leave, so 0 <= s <= 1.
- Motor: 0 <= s. The drive may also supply its own losses (cooling water around the motor), so there is no
  upper limit, unless the law of the torque contains the speed of another rotor: then it is a coupling.
- Moment of the body force: an external power, 0 <= s <= 1.

A share that the user may not intend is published as a notice of the run. Two errors on the same torque that
compensate, and a reversed torque law (a matter of the second law), are outside this check.
"""
import mpmath
import sympy as sp

from core.balances.rotor_reductions import energy_findings
from core.mathematics.constants import si_magnitude
from .derived_graph import LoweringError

TORQUES = {'motor_torque': 1, 'fluid_torque': -1, 'bearing_torque': -1, 'other_torque': 1}
LABELS = {'motor_torque': 'motor torque', 'fluid_torque': 'fluid torque', 'bearing_torque': 'bearing torque', 'other_torque': 'body-force moment'}
WORK = ('energy_stress_rate', 'energy_viscous_rate', 'energy_body_rate')
HEAT, SOURCE = 'energy_heat_rate', 'energy_source_rate'
Applied = sp.core.function.AppliedUndef


def check(system, owner, state):
    for code, message in energy_findings(system.model, owner, state):
        raise LoweringError(code, message, 'momentum.' + owner + '.rigid.rotor')
    rotors = [v['id'] for v in system.model['volumenes'] if v['balances']['momento'] and 'momentum.' + v['id'] + '.rigid.contact-torques' in system.graph.nodes]
    volumes = [v['id'] for v in system.model['volumenes'] if v['balances']['energia']]
    rows = {v: _first_law(system, v) for v in volumes}
    quantity = lambda name, volume: sp.Function(name + '__' + volume)(system.time)

    # The rotor alone: first law minus mechanical-energy balance leaves its heat and source, no work.
    power = system.graph.nodes['momentum.' + owner + '.mechanical.power'].equation.rhs
    key, first_law = rows[owner]
    supplied = {quantity(name, owner): 0 for name in (HEAT, SOURCE)}
    speeds = {r: quantity('omega', r) for r in rotors}
    torques = {(r, name): quantity(name, r) for r in rotors for name in TORQUES}
    kept = {*speeds.values(), *torques.values()}
    residual = sp.simplify(_resolve(system, first_law.xreplace(supplied), kept) - _resolve(system, power, kept))
    if residual != 0:
        raise LoweringError('rotor_energy_inconsistent', 'The work in the first law of ' + owner + ' differs from the power of its rotor equation by '
                            + str(residual) + '. Use the deduced traction power and account for the body moment.', key)
    if owner != rotors[-1]:
        return      # the sum over the volumes needs every rotor; it is formed once, with the last one

    total = sp.Add(*(rhs for _, rhs in rows.values()))
    rates = {quantity(name, v) for name in (HEAT, SOURCE) for v in volumes}
    _shares(system, _resolve(system, total, kept | rates), speeds, torques, 'work', key)
    total = _resolve(system, total, kept)
    shares = _shares(system, total, speeds, torques, 'work, heat and sources', key)
    _unresolved(system, total, kept, {quantity(HEAT, v): v for v in volumes}, rows, key)
    system.contact_powers = _notices(system, shares, speeds, torques)


def _first_law(system, volume):
    prefix = 'energy.' + volume + '.'
    for key in system.replayed.selected:
        node = system.graph.nodes[key]
        if key.startswith(prefix) and node.kind == 'balance' and isinstance(node.equation.lhs, sp.Derivative):
            return key, node.equation.rhs
    raise LoweringError('rotor_energy_inconsistent', 'The first law of ' + volume + ' has no integrated inventory rate to compare with the rotor.')


def _resolve(system, expression, kept):
    """Every recorded relation applied, except those of the kept quantities."""
    replacements = {q: value for q, value in system.replacements.items() if q not in kept}
    return sp.expand(si_magnitude(system._expand(expression, replacements)).doit())


def _shares(system, expression, speeds, torques, kind, key):
    """{(rotor, torque): share}: the coefficients of omega tau, plus those attributed to a remainder written with a speed."""
    dummies = {q: sp.Dummy(q.func.__name__) for q in (*speeds.values(), *torques.values())}
    opaque = expression.xreplace(dummies)
    shares, rest = {}, opaque
    for (rotor, name), torque in torques.items():
        w, tau = dummies[speeds[rotor]], dummies[torque]
        shares[rotor, name] = coefficient = sp.diff(opaque, w, tau)
        rest -= coefficient * w * tau
    # What keeps a speed, or a torque without any speed, is not yet explained by a contact power.
    rest = sp.Add(*(term for term in sp.Add.make_args(sp.expand(rest)) if term.free_symbols & set(dummies.values())))
    if rest != 0:
        extra = _attribute(system, rest.xreplace({d: q for q, d in dummies.items()}), speeds, torques)
        if extra is None:
            raise LoweringError('rotor_interface_power', 'The ' + kind + ' of the first laws keeps ' + str(rest) + ', which is not a constant multiple of '
                                'speed times contact torque. Write the power that a rotor delivers with its recorded torque and its own speed.', key)
        shares = {pair: share + extra[pair] for pair, share in shares.items()}
    result = {}
    for (rotor, name), share in shares.items():
        value = sp.simplify((TORQUES[name] * share).subs(system.parameter_values))
        bounded = name != 'motor_torque' or _coupled(system, torques[rotor, name], rotor, speeds)
        if value.is_number is not True or float(value) < -1e-12 or bounded and float(value) > 1 + 1e-12:
            raise LoweringError('rotor_interface_power', 'The ' + kind + ' of the ' + LABELS[name] + ' of ' + rotor + ' does not balance between the volumes: the share that crosses '
                                'the outer boundary is ' + str(value) + ' and must be a constant ' + ('between 0 and 1' if bounded else 'of at least 0')
                                + '. Check the sign and the factor of the interface relations.', key)
        result[rotor, name] = float(value)
    return result


def _coupled(system, torque, rotor, speeds):
    """The law of a torque contains the speed of another rotor: both ends of the drive are in the model."""
    return system._expand(torque).has(*(q for r, q in speeds.items() if r != rotor)) if len(speeds) > 1 else False


def _attribute(system, rest, speeds, torques):
    """Constant shares k with rest = sum k omega tau, both sides with the torque laws applied; None if there are none.

    Parameters stay symbolic, so two different laws are never confused because their data coincide. Both sides are
    evaluated at 50 digits at more points than unknowns; the last points test the solution.
    """
    full = lambda expression: si_magnitude(system._expand(expression)).doit()
    columns = {pair: full(speeds[pair[0]] * torque) for pair, torque in torques.items()}
    columns = {pair: column for pair, column in columns.items() if column != 0}
    target = full(rest)
    expressions = [*columns.values(), target]
    # Derivatives first: their variables must not be replaced by numbers.
    derivatives = sorted(set().union(*(e.atoms(sp.Derivative) for e in expressions)), key=str)
    names = {d: sp.Dummy('rate') for d in derivatives}
    expressions = [e.xreplace(names) for e in expressions]
    functions = sorted(set().union(*(e.atoms(Applied) for e in expressions)), key=str)
    replace = {f: sp.Dummy(f.func.__name__) for f in functions}
    expressions = [e.xreplace(replace) for e in expressions]
    symbols = sorted(set().union(*(e.free_symbols for e in expressions)), key=lambda s: (str(s), s.sort_key()))
    evaluate = sp.lambdify(symbols, expressions, 'mpmath')
    size = len(columns)
    with mpmath.workdps(50):
        points = [[mpmath.mpf(1) / 2 + mpmath.frac(mpmath.sqrt(mpmath.mpf(2 + 3 * i + 7 * j)) * mpmath.sqrt(5 + i * j)) for j in range(len(symbols))]
                  for i in range(size + 4)]
        values = [evaluate(*point) for point in points]
        try:
            solution = mpmath.lu_solve(mpmath.matrix([row[:-1] for row in values]), mpmath.matrix([row[-1] for row in values]))
        except (ZeroDivisionError, ValueError):
            return None                                       # two torques with the same law and speed: the split is not unique
        size_of = max(abs(row[-1]) for row in values)
        if any(abs(sum(a * k for a, k in zip(row, solution)) - row[-1]) > mpmath.mpf(10) ** -20 * size_of for row in values):
            return None
        found = {pair: sp.nsimplify(sp.Float(str(k), 25), rational=True, tolerance=1e-15) for pair, k in zip(columns, solution)}
    return {pair: found.get(pair, sp.S.Zero) for pair in torques}


def _unresolved(system, total, kept, heats, rows, key):
    """A rate without a recorded relation hides its sign. Only the heat that leaves the model may stay unknown."""
    known = {*kept, *system.states, *system.algebraic_quantities, *system.closure_quantities}
    for q in sorted(total.atoms(Applied) - known, key=str):
        if q in heats:
            value = sp.simplify(sp.diff(total, q).subs(system.parameter_values))
            if value.is_number is True and 0 <= float(value) <= 1:
                continue
            raise LoweringError('rotor_interface_power', 'The heat rate of ' + heats[q] + ' enters the sum of the first laws with the factor ' + str(value)
                                + ', which must lie between 0 and 1. Check the interface relations.', rows[heats[q]][0])
        raise LoweringError('rotor_interface_power', 'The sum of the first laws keeps ' + str(q) + ' without a recorded relation, so it cannot be compared with the rotors.', key)


def _notices(system, shares, speeds, torques):
    notices = []
    for (rotor, name), share in shares.items():
        percent = format(100 * share, '.4g') + ' %'
        if abs(share) < 1e-12 or si_magnitude(system._expand(torques[rotor, name])).subs(system.parameter_values) == 0:
            continue
        if name in ('fluid_torque', 'bearing_torque'):
            text = percent + ' of the power of the ' + LABELS[name] + ' of ' + rotor + ' leaves the model: no volume receives it. If its other side is modelled, an interface relation is missing.'
        elif name == 'motor_torque' and _coupled(system, torques[rotor, name], rotor, speeds):
            text = percent + ' of the power that another rotor gives to ' + rotor + ' comes from outside the model: no volume supplies it. An interface relation may be missing.'
        elif name == 'motor_torque' and share > 1 + 1e-12:
            text = 'The model receives ' + percent + ' of the shaft power of the motor of ' + rotor + ': the part above 100 % must be a loss of the motor that enters a modelled volume.'
        else:
            continue
        notices.append({'code': 'rotor_contact_power', 'ownerId': rotor, 'torque': name, 'share': share, 'message': text})
    return notices
