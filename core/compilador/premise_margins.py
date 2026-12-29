"""Recorded domain limits: which one rejects a steady state, and how far a run stays from each of them (F4, RE-2).

A margin is the distance, in SI units of the limited quantity, from its value to the recorded bound; for an excluded
value it is the distance to that value. It is read from the same guards that stop a run, after the run: publishing it
changes no trajectory and no root. The smallest value is the smallest one at the published samples.
"""
import math
from types import SimpleNamespace

import sympy as sp

from core.mathematics.graph import math_latex
from core.mathematics.constants import si_magnitude

SCOPE = ('Smallest distance to each recorded limit at the published samples, in SI units; between two samples it can be '
         'smaller, but a run always stops when a limit is reached. Premises listed as not enforced concern quantities '
         'outside this calculation.')


def describe(system, bounds, key, condition, strict):
    """The published identity of one limit; `bounds` is a row of DerivedSystem._premise_bounds."""
    quantity, measured, bound, upper, *_ = bounds
    declared = {symbol: q for q, symbol in getattr(system, 'parameter_symbols', {}).items()}
    if quantity.free_symbols & declared.keys():  # a condition written with bound data: show the quantities of the model
        quantity = quantity.xreplace(declared)
        condition = math_latex(sp.Ne(quantity, bound, evaluate=False), system.graph.names) if upper is None else condition
    return {'equationId': key, 'condition': condition, 'quantity': math_latex(quantity, system.graph.names),
            'side': 'excluded' if upper is None else 'upper' if upper else 'lower', 'strict': bool(strict),
            'unit': system._unit(measured), **({'boundSI': float(bound)} if bound.is_number else {})}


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


def _document(rows, not_enforced):
    return {'domainMargins': {'version': 1, 'rows': rows, 'notEnforced': not_enforced, 'scope': SCOPE}} if rows or not_enforced else {}


def _runs(system, expression):
    """Whether a margin contains more than bound data."""
    return bool((expression.free_symbols | expression.atoms(sp.core.function.AppliedUndef)) - set(system.parameter_values) - {system.time})


def dynamic_margins(system, times, samples):
    """`procedencia.domainMargins` of one dynamic system, at its published samples."""
    premises = getattr(system, 'premises', {})
    if not samples:
        return {}
    table = [system.numeric.dominio(t, y) for t, y in zip(times, samples)] if premises else []
    rows = []
    for index in sorted(premises):
        expression, strict, key, condition = system.margins[index]
        values = [max(0., float(row[index])/float(premises[index][5])) for row in table]
        rows.append(_row(describe(system, premises[index], key, condition, strict), values, times, _runs(system, expression)))
    return _document(rows, _not_enforced(system))


def network_margins(network, times, samples, *, dynamic=True):
    """The same for every stage of a connected network; each row names its stage, and its instance in a flowsheet."""
    owners = [_owner(network, j) for j in range(len(network.stages))]
    table = [network.dominio(t, y) for t, y in zip(times, samples)]
    rows = []
    for index, (j, local) in enumerate(network.guard_origins):
        stage = network.stages[j]
        if table and local in stage.premises:
            expression, strict, key, condition = stage.margins[local]
            values = [max(0., float(row[index])/float(stage.premises[local][5])) for row in table]
            rows.append({**_row(describe(stage, stage.premises[local], key, condition, strict), values,
                                times if dynamic else None, _runs(stage, expression)), **owners[j]})
    return _document(rows, [{**row, **owners[j]} for j, stage in enumerate(network.stages) for row in _not_enforced(stage)])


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
