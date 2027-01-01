"""Recorded domain limits: which one rejects a steady state, and how far a run stays from each of them (F4, RE-2).

A margin is the distance, in SI units of the limited quantity, from its value to the recorded bound; for an excluded
value it is the distance to that value. It is read from the same guards that stop a run, after the run: publishing it
changes no trajectory and no root. The smallest value is the smallest one that was read: at the published samples and,
in a dynamic run, inside every accepted step (`interior_minima` of core/solvers/integrador.py).
"""
import math
from types import SimpleNamespace

import sympy as sp

from core.mathematics.graph import math_latex
from core.mathematics.constants import si_magnitude
from core.solvers.integrador import interior_minima

NOT_ENFORCED = ' Premises listed as not enforced concern quantities outside this calculation.'
SCOPE = ('Distance from the solution to each recorded limit, in SI units.'+NOT_ENFORCED)
DYNAMIC_SCOPE = ('Smallest distance found to each recorded limit, in SI units. The run reads every limit at the published times, '
                 'at both ends and the quarter points of each accepted step, and at the minimum estimated from them when '
                 'that estimate is below the smallest value so far. It stops at the end of a step that has passed a limit '
                 '(with phase or regime events, also at its quarter points), and inside a step where a reading passes a limit by more than the integration tolerance and round-off. '
                 'A solution that comes closer to a limit than the integration error may be stopped there; a smaller '
                 'tolerance decides. A shorter excursion between readings cannot be excluded.'+NOT_ENFORCED)


def describe(system, bounds, key, condition, strict):
    """The published identity of one limit; `bounds` is a row of DerivedSystem._premise_bounds."""
    quantity, measured, bound, upper, *_ = bounds
    declared = {symbol: q for q, symbol in getattr(system, 'parameter_symbols', {}).items()}
    if quantity.free_symbols & declared.keys():  # a condition written with bound data: show the quantities of the model
        quantity = quantity.xreplace(declared)
        condition = math_latex(sp.Ne(quantity, bound, evaluate=False), system.graph.names) if upper is None else condition
    return {'equationId': key, 'condition': condition, 'quantity': math_latex(quantity, system.graph.names),
            'side': 'excluded' if upper is None else 'upper' if upper else 'lower', 'strict': bool(strict),
            'unit': system._unit(measured), **({'boundSI': float(si_magnitude(bound))} if si_magnitude(bound).is_number else {})}


def _row(record, values, times, run):
    """`run`: whether the limited quantity can change in this calculation; otherwise it is fixed by the data."""
    smallest = min(range(len(values)), key=values.__getitem__)
    return {**record, 'margin': values[smallest], 'dependsOn': 'run' if run or len(set(values)) > 1 else 'data',
            **({'time': times[smallest]} if times is not None else {})}


def _not_enforced(system):
    """Recorded premises on quantities outside the run: reduced away, or on an eliminated coordinate."""
    rows = [{'equationId': r['equationId'], 'condition': r['latex'], 'reason': 'inactive' if r['kind'] == 'inactive_premise' else 'eliminated_coordinate'}
            for r in [*(getattr(system, 'inactive', None) or []), *getattr(system, 'proof_conditions', [])]
            if r['kind'] in ('inactive_premise', 'eliminated_coordinate_premise')]
    return [row for index, row in enumerate(rows) if row not in rows[:index]]


def _document(rows, not_enforced, scope=SCOPE):
    return {'domainMargins': {'version': 1, 'rows': rows, 'notEnforced': not_enforced, 'scope': scope}} if rows or not_enforced else {}


def _runs(system, expression):
    """Whether a margin contains more than bound data."""
    return bool((expression.free_symbols | expression.atoms(sp.core.function.AppliedUndef)) - set(system.parameter_values) - {system.time})


def _inside_steps(runtime, trajectory, end):
    """{index: (smallest margin, time)} inside the accepted steps up to `end`, the last published time of the runtime."""
    lowest = {}
    for segment in trajectory.tramos:
        if segment[1] > end:
            break
        found = trajectory.interior.get(segment[:2])
        for index, row in (interior_minima(runtime, segment, {k: v for k, (v, _) in lowest.items()}) if found is None else found).items():
            if index not in lowest or row[0] < lowest[index][0]:
                lowest[index] = row
    return lowest


def _with_interior(values, times, inside, index, scale, time_scale=1):
    """The published margins of one limit, followed by the smallest one inside a step."""
    if index not in inside:
        return values, times
    value, t = inside[index]
    return [*values, max(0., value/scale)], [*times, float(t*time_scale)]


def dynamic_margins(system, times, samples, runtime, trajectory, time_scale=1):
    """`procedencia.domainMargins` of one dynamic system, at its published samples and inside its steps."""
    premises = getattr(system, 'premises', {})
    if not samples:
        return {}
    table = [system.numeric.dominio(t, y) for t, y in zip(times, samples)] if premises else []
    inside = _inside_steps(runtime, trajectory, times[-1]/time_scale*(1+1e-15)) if premises else {}
    rows = []
    for index in sorted(premises):
        expression, strict, key, condition = system.margins[index]
        values = [max(0., float(row[index])/float(premises[index][5])) for row in table]
        values, read = _with_interior(values, times, inside, index, float(premises[index][5]), time_scale)
        rows.append(_row(describe(system, premises[index], key, condition, strict), values, read, _runs(system, expression)))
    return _document(rows, _not_enforced(system), DYNAMIC_SCOPE)


def network_margins(network, times, samples, *, trajectory=None):
    """The same for every stage of a connected network; each row names its stage, and its instance in a flowsheet."""
    owners = [_owner(network, j) for j in range(len(network.stages))]
    table = [network.dominio(t, y) for t, y in zip(times, samples)]
    inside = _inside_steps(network, trajectory, times[-1]*(1+1e-15)) if trajectory is not None else {}
    rows = []
    for index, (j, local) in enumerate(network.guard_origins):
        stage = network.stages[j]
        if table and local in stage.premises:
            expression, strict, key, condition = stage.margins[local]
            values = [max(0., float(row[index])/float(stage.premises[local][5])) for row in table]
            values, read = _with_interior(values, times, inside, index, float(stage.premises[local][5]))
            rows.append({**_row(describe(stage, stage.premises[local], key, condition, strict), values,
                                read if trajectory is not None else None, _runs(stage, expression)), **owners[j]})
    return _document(rows, [{**row, **owners[j]} for j, stage in enumerate(network.stages) for row in _not_enforced(stage)],
                     SCOPE if trajectory is None else DYNAMIC_SCOPE)


def _owner(network, j):
    instance = network.expansion['stages'][j].get('instanceId')
    return {'stage': j+1, **({'instanceId': instance} if instance else {})}


def recorded_limits(system, predicate, key):
    """The limits of one recorded premise of a steady system, with the expression that measures each one."""
    from .derived import DerivedSystem
    namer = SimpleNamespace(states=[], selection={'states': []}, graph=system.graph, _dim=system._dim)
    condition = math_latex(predicate, system.graph.names)
    strict = (isinstance(predicate, (sp.Unequality, sp.StrictGreaterThan, sp.StrictLessThan)),)*2
    if isinstance(predicate, sp.Contains) and isinstance(predicate.args[1], sp.Interval):
        allowed = predicate.args[1]
        strict = [opened for bound, opened in ((allowed.start, allowed.left_open), (allowed.end, allowed.right_open)) if bound.is_finite]
    return [(bounds, key, condition, bool(opened)) for bounds, opened in zip(DerivedSystem._premise_bounds(namer, predicate), strict)]


def _steady_margin(system, bounds, substitutions):
    quantity, _, bound, upper, *_ = bounds
    value = system.specialize(si_magnitude(system._expand(quantity-bound)))
    margin = float(value.subs(substitutions))
    return value, abs(margin) if upper is None else -margin if upper else margin


def steady_margins(system, substitutions):
    """`procedencia.domainMargins` of one steady root."""
    rows = []
    for bounds, key, condition, strict in system.limits:
        value, margin = _steady_margin(system, bounds, substitutions)
        if math.isfinite(margin):
            rows.append(_row(describe(system, bounds, key, condition, strict), [max(0., margin)], None, bool(value.free_symbols)))
    return _document(rows, _not_enforced(system))


# --- the limit that rejects a steady calculation -----------------------------------------------------------------
def _sentence(record, owner=''):
    limit = f"{record['boundSI']:.12g} {record['unit']}" if 'boundSI' in record else 'recorded bound'
    side = 'excluded value' if record['side'] == 'excluded' else record['side'] + ' bound'
    value = f" = {record['valueSI']:.12g} {record['unit']}" if 'valueSI' in record else ''
    return (f"{owner}Recorded domain limit violated: {record['condition']} (equation {record['equationId']}). "
            f"{record['quantity']}{value} is not admitted by its {side} {limit}.")


def name_rejection(error, found):
    """Add the violated premise (`found`: a record and its owner text) to a rejected steady solution. Its code is unchanged."""
    row = getattr(error, 'diagnostic', None) or error.diagnostics[0]
    if found is None or 'premise' in row:
        return
    record, owner = found
    row.update(message=row['message'] + ' ' + _sentence(record, owner), equationId=record['equationId'], premise=record)
    error.args = (row['message'],)


def name_solver_bound(error, network, position):
    """A connected Newton step that cannot leave a declared solver bound: name the unknown and its instance."""
    j = next(k for k in range(len(network.stages)) if position < network.offsets[k+1])
    stage, owner = network.stages[j], _owner(network, j)
    local = position-network.offsets[j]
    where = f"Instance {owner['instanceId']}" if 'instanceId' in owner else f'Stage {j+1}'
    row = error.diagnostic
    row.update(message=f"{row['message']} {where}: the unknown is {stage.states[local]}.", quantityIds=[stage.state_ids[local]], instance=owner)
    error.args = (row['message'],)


def steady_violation(system, values):
    """(record, '') of the first recorded limit that a rejected trial violates, or None."""
    substitutions = dict(zip(system.unknowns, map(sp.Float, values)))
    try:
        if system.closures:
            substitutions.update(zip(system.closures.outputs, map(sp.Float, system.closures.vector(values))))
        for bounds, key, condition, strict in system.limits:
            _, margin = _steady_margin(system, bounds, substitutions)
            if margin < 0 or strict and margin == 0:
                return _violated(system, bounds, key, condition, strict, margin), ''
    except (ArithmeticError, ValueError, TypeError):
        return None
    return None


def _violated(system, bounds, key, condition, strict, margin):
    record = describe(system, bounds, key, condition, strict)
    if 'boundSI' in record and record['side'] != 'excluded':
        record['valueSI'] = record['boundSI'] + (-margin if record['side'] == 'upper' else margin)
    return record


def network_violation(network, state):
    """(record with its stage and instance, owner text) of the first limit a connected steady trial violates, or None."""
    margins = network.dominio(0., state)
    for index, margin in enumerate(margins):
        strict = network.guards[index][1]
        j, local = network.guard_origins[index]
        stage = network.stages[j]
        if not math.isfinite(margin) or margin > 0 or margin == 0 and not strict or local not in stage.premises:
            continue
        _, _, key, condition = stage.margins[local]
        owner = _owner(network, j)
        record = _violated(stage, stage.premises[local], key, condition, strict, float(margin)/float(stage.premises[local][5]))
        return {**record, **owner}, f"Instance {owner['instanceId']}: " if 'instanceId' in owner else f'Stage {j+1}: '
    return None
