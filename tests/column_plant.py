"""Drawn plants with a distillation column, and their solution as the service gives it."""
import json
import math
import time

import column_reference as reference
from test_plant_calculation import Drawing, plants

SUBSTANCES = ('ethanol', 'water')


def fed(z, flow=.5, T=330.):
    return Drawing(*SUBSTANCES).raw(fractions={'ethanol': (100 * z, 'percent'), 'water': (100 - 100 * z, 'percent')}, T=(T, 'K'), amount=(flow, 'kg/s'))


def column(z=.08, stages=10, feed_stage=6, reflux=3., flow=.5, T=330., **given):
    """A raw material, a column and its two products. `given`: one of duty, distillate_flow, distillate_purity, as (value, unit)."""
    return (fed(z, flow, T).equipment('T', 'distillation_column', 'T-101', stages=(stages, '1'), feed_stage=(feed_stage, '1'), reflux_ratio=(reflux, '1'), **given)
            .stream('feed', 'raw', ('T', 'feed')).stream('top', ('T', 'distillate'), 'spirit').stream('bottom', ('T', 'bottoms'), 'residue')).units()


def refusals(plant):
    return [row for row in plants.calculation(plant)['findings'] if row['severity'] != 'note']


def solve(plant):
    """(calculation, summary, seconds of the solution) through the same function as POST /modelo/resolver."""
    from backend.flowsheet_start import resolve
    made = json.loads(json.dumps(plants.calculation(plant)))
    assert made['ready'], [row for row in made['findings'] if row['severity'] != 'note']
    started = time.time()
    result = resolve(made['model'], made['selection'], made['start'])
    return made, plants.summary(plant, result), time.time() - started


def compare(seen, z, stages, feed_stage, reflux, flow, T, distillate=None, duty=None):
    """The largest differences between a solved column of a plant and the independent one."""
    F = flow / (z * reference.MOLAR[0] + (1 - z) * reference.MOLAR[1])
    # The split of the condenser is by mass; the reflux and the distillate have the same composition, so it is also the one by moles.
    other = reference.column(stages, feed_stage, F, z, T, reflux, distillate=distillate, duty=duty)
    own = next(row for row in seen['equipment'] if 'column' in row)['column']
    part = lambda row, phase: next(s['moleFraction'] for s in row[phase]['substances'] if s['substance'] == 'ethanol')
    rows, largest = own['stages'], lambda pairs: max(abs(a - b) for a, b in pairs)
    streams = {row['id']: row for row in seen['streams']}
    return {'temperature': largest((r['temperature'], t) for r, t in zip(rows, other['T'])), 'liquid': largest((part(r, 'liquid'), x) for r, x in zip(rows, other['x'])),
            'vapour': largest((part(r, 'vapour'), y) for r, y in zip(rows, other['y'])),
            'flows': max(largest((r['liquid']['massFlow'], v) for r, v in zip(rows, other['L'])), largest((r['vapour']['massFlow'], v) for r, v in zip(rows, other['V'])),
                         abs(streams['top']['massFlow'] - other['D']), abs(streams['bottom']['massFlow'] - other['B'])) / flow,
            'heat': max(abs(own['reboilerHeat'] / other['reboiler'] - 1), abs(own['condenserHeat'] / other['condenser'] - 1)),
            'distillatePurity': other['xD'], 'bottomsPurity': other['xB']}


LIMITS = {'temperature': 1e-4, 'liquid': 1e-6, 'vapour': 1e-6, 'flows': 1e-6, 'heat': 1e-5}


def agrees(found):
    return all(math.isfinite(found[key]) and found[key] <= limit for key, limit in LIMITS.items())
