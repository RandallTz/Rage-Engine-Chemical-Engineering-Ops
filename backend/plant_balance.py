"""Whether a published steady result of a plant closes the balances of matter and energy, unit by unit, from the numbers that are shown.

The solver certifies its own equations. The published flows are read once more afterwards, and a wrong amount of one phase there would
change a flow without touching those equations. So nothing is taken from the solver here: only the streams and the heats of the result.
"""
import math

import numpy as np

from core.modelo.flowsheet import FlowsheetError

# Good results leave at most 1e-9 (docs/contracts/plant-document.md, "Balances of a result").
TOLERANCE = 1e-6
TRACE = 1e-4        # of the flow through a unit: a substance with less is compared with this much
DEGREE = 4e3        # J/kg, about one kelvin of a liquid: the least energy that a balance is compared with


def is_plant(model):
    """A flowsheet written by `backend.plant_calculation`, where each heat of a unit is a port. Another one can have heats that no port tells."""
    return model.get('id') == 'plant' and model.get('flowsheet', {}).get('id') == 'plant'


def _reactions(template):
    """{instance's CAS: [moles formed by each recorded reaction]}."""
    names = {str(row['id']): row['identidadQuimica'].get('cas') for row in template['componentes']}
    found = {}
    for volume in (template['motores'].get('kineticReactions') or {}).get('volumes', {}).values():
        for row in volume['reactions']:
            for cas in names.values():
                found.setdefault(cas, []).append(0.)
            for key, value in row['stoichiometry'].items():
                found[names[key]][-1] = float(value)
    return found


def _side(rows):
    """The flows of one side by substance [kg/s], and [(kg/s, J/kg)]."""
    parts = {}
    for row in rows:
        for part in row['components']:
            parts.setdefault(part['cas'], []).append(part['massFlow'])
    return {cas: math.fsum(v) for cas, v in parts.items()}, [(row['massFlow'], row['specificEnthalpy'] or 0.) for row in rows]


def _errors(entering, leaving, heats, reactions, molar):
    """{balance: its error, over the size of what goes through}."""
    (a, hot), (b, cold) = _side(entering), _side(leaving)
    whole = max(math.fsum(abs(f) for f, _ in hot), math.fsum(abs(f) for f, _ in cold))
    species = sorted({*a, *b})
    change = np.array([b.get(cas, 0.) - a.get(cas, 0.) for cas in species])
    size = np.array([max(abs(a.get(cas, 0.)), abs(b.get(cas, 0.)), TRACE * whole) for cas in species])
    out = {'mass': abs(math.fsum(change)) / whole if whole else 0.}
    if reactions:       # what no extent of the reactions explains
        made = np.array([[v * molar[cas] for v in reactions.get(cas, ())] for cas in species]) / size[:, None]
        change = (change / size - made @ np.linalg.lstsq(made, change / size, rcond=None)[0]) * size
    for cas, error, scale in zip(species, change, size):
        out[cas] = abs(float(error)) / scale if scale else 0.
    # The enthalpies have an arbitrary reference: they are counted from the mean of what enters or leaves.
    mean = math.fsum(f * h for f, h in (*hot, *cold)) / (math.fsum(f for f, _ in (*hot, *cold)) or 1.)
    error = math.fsum((*(f * h for f, h in hot), *heats, *(-f * h for f, h in cold)))
    scale = max(math.fsum(map(abs, heats)), 0.5 * math.fsum(abs(f * (h - mean)) for f, h in (*hot, *cold)), DEGREE * whole)
    out['energy'] = abs(error) / scale if scale else 0.
    return out


def balances(model, result):
    """{instance: {'mass' | CAS | 'energy': relative error}}; the whole plant is under None."""
    flowsheet, network = model['flowsheet'], result['indexedNetwork']
    rows = result['procedencia'].get('networkStreams', {}).get('rows', [])
    series = {row['id']: row['valores'] for row in result['series']}
    powers = {row['portId']: series[row['variables']['power']] for row in (*network['endPorts'], *network['sidePorts']) if row['kind'] == 'heat'}
    heats = {}
    for row in flowsheet['exposures']:
        if row['id'] in powers:         # a heat that is not known is not zero
            heats.setdefault(row['instance'], []).append(math.nan if powers[row['id']] is None else float(powers[row['id']]))
    molar = {part['cas']: part['molarMass'] for row in rows for part in row['components']}
    reactions = {key: _reactions(template) for key, template in flowsheet['templates'].items()}
    at = lambda row, side: (row[side] or {}).get('instanceId')
    out = {row['id']: _errors([r for r in rows if at(r, 'to') == row['id']], [r for r in rows if at(r, 'from') == row['id']],
                              heats.get(row['id'], []), reactions[row['template']], molar) for row in flowsheet['instances']}
    used = [value for row in flowsheet['instances'] for value in [reactions[row['template']]] if value]
    joined = {cas: [v for value in used for v in value.get(cas, [0.] * len(next(iter(value.values()))))] for cas in molar} if used else {}
    out[None] = _errors([r for r in rows if r['kind'] == 'inlet'], [r for r in rows if r['kind'] == 'outlet'], [v for own in heats.values() for v in own], joined, molar)
    return out


def require(model, result, path, name=lambda instance: f'Instance {instance}'):
    """Refuses a result with an open balance, naming the one that fails most. `name` writes a unit in words."""
    worst = (0., None, None)
    for instance, errors in balances(model, result).items():
        for what, error in errors.items():
            error = error if math.isfinite(error) else math.inf
            # The plant is named only when no unit is.
            if error > TOLERANCE and (worst[2] is None or error > worst[0] and instance is not None):
                worst = error, instance, what
    if worst[2] is None:
        return
    what = {'mass': 'mass', 'energy': 'energy'}.get(worst[2], 'one substance')
    place = 'The plant' if worst[1] is None else name(worst[1])
    size = 'cannot be checked' if worst[0] == math.inf else f'is wrong by {100 * worst[0]:.2g} %'
    text = (f'{place}: the balance of {what} of the calculated result {size}, so the result is not shown. The equations were solved, but the '
            'property package gave another state when the flows were read. Change a little the conditions of this equipment and calculate again.')
    error = FlowsheetError('plant_balance_not_closed', path, text)
    error.args = (text,)        # without the path, which means nothing to a person
    if worst[1] is not None:
        error.diagnostics[0]['instanceId'] = worst[1]
    raise error
