"""Drawn plants with a distillation column, and their solution as the service gives it."""
import json
import math
import time

import column_reference as reference
from test_plant_calculation import Drawing, plants

SUBSTANCES = ('ethanol', 'water')


def fed(z, flow=.5, T=330., P=101325.):
    drawing = Drawing(*SUBSTANCES).raw(fractions={'ethanol': (100 * z, 'percent'), 'water': (100 - 100 * z, 'percent')}, T=(T, 'K'), amount=(flow, 'kg/s'))
    next(m for m in drawing.plant['materials'] if m['id'] == 'raw')['pressure'] = {'text': repr(P), 'unit': 'Pa'}
    return drawing


def column(z=.08, stages=10, feed_stage=6, reflux=3., flow=.5, T=330., P=101325., **given):
    """A raw material, a column and its two products. `given`: one of duty, distillate_flow, distillate_purity, as (value, unit)."""
    return (fed(z, flow, T, P).equipment('T', 'distillation_column', 'T-101', stages=(stages, '1'), feed_stage=(feed_stage, '1'), reflux_ratio=(reflux, '1'), **given)
            .stream('feed', 'raw', ('T', 'feed')).stream('top', ('T', 'distillate'), 'spirit').stream('bottom', ('T', 'bottoms'), 'residue')).units()


def recycled(z, stages, feed_stage, reflux, product, part, **given):
    """A mixer, a column and a splitter that sends `part` of a product ('distillate' or 'bottoms') back to the mixer."""
    out, other = ('top', 'bottom') if product == 'distillate' else ('bottom', 'top')
    return (fed(z).equipment('M', 'mixer', 'M-101')
            .equipment('T', 'distillation_column', 'T-101', stages=(stages, '1'), feed_stage=(feed_stage, '1'), reflux_ratio=(reflux, '1'), **given)
            .equipment('X', 'splitter', 'X-101', split_fraction=(part, '1')).stream('feed', 'raw', ('M', 'inlet1')).stream('mix', ('M', 'outlet'), ('T', 'feed'))
            .stream(out, ('T', product), ('X', 'inlet')).stream(other, ('T', 'bottoms' if product == 'distillate' else 'distillate'), 'whole')
            .stream('out', ('X', 'outlet1'), 'product').stream('back', ('X', 'outlet2'), ('M', 'inlet2'))).units()


def closed_reference(z, stages, feed_stage, reflux, product, part, distillate, flow=.5, T=330., P=101325.):
    """The independent column with the same recycle, closed by direct substitution: nothing of the plant is used."""
    from scipy.optimize import brentq
    R, back, near = reference, (0., 0., 0.), None       # mol/s of ethanol, mol/s in all, W
    fresh = flow / (z * R.MOLAR[0] + (1 - z) * R.MOLAR[1])
    for _ in range(200):
        F = fresh + back[1]
        x = (fresh * z + back[0]) / F
        h = (fresh * R.liquid(T, z, P) + back[2]) / F
        seen = R.column(stages, feed_stage, F, x, brentq(lambda t: R.liquid(t, x, P) - h, 290., 380., xtol=1e-11), reflux, P, distillate=distillate, near=near)
        near = seen['state']
        at, amount, hot = ('xD', 'D', seen['Treflux']) if product == 'distillate' else ('xB', 'B', seen['T'][-1])
        y = seen[at]
        n = part * seen[amount] / (y * R.MOLAR[0] + (1 - y) * R.MOLAR[1])
        new = n * y, n, n * R.liquid(hot, y, P)
        if max(abs(new[0] - back[0]), abs(new[1] - back[1])) < 1e-12 * F:
            return seen
        back = new
    raise ValueError('The recycle of the reference was not closed.')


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


def fed_by(seen, stream):
    """The feed of a column that comes from another unit, as `compare` takes it: a liquid."""
    row = next(row for row in seen['streams'] if row['id'] == stream)
    return {'z': next(s['moleFraction'] for s in row['substances'] if s['substance'] == 'ethanol'), 'flow': row['massFlow'], 'T': row['temperature']}


def compare(seen, z, stages, feed_stage, reflux, flow, T, distillate=None, duty=None, P=None, block='T', top='top', bottom='bottom'):
    """The largest differences between a solved column of a plant and the independent one. `P`: the pressure of the feed, when it is not that of the column."""
    F = flow / (z * reference.MOLAR[0] + (1 - z) * reference.MOLAR[1])
    # The split of the condenser is by mass; the reflux and the distillate have the same composition, so it is also the one by moles.
    other = reference.column(stages, feed_stage, F, z, T, reflux, distillate=distillate, duty=duty, P_feed=P)
    own = next(row for row in seen['equipment'] if row['block'] == block)['column']
    part = lambda row, phase: next(s['moleFraction'] for s in row[phase]['substances'] if s['substance'] == 'ethanol')
    rows, largest = own['stages'], lambda pairs: max(abs(a - b) for a, b in pairs)
    streams = {row['id']: row for row in seen['streams']}
    return {'temperature': largest((r['temperature'], t) for r, t in zip(rows, other['T'])), 'liquid': largest((part(r, 'liquid'), x) for r, x in zip(rows, other['x'])),
            'vapour': largest((part(r, 'vapour'), y) for r, y in zip(rows, other['y'])),
            'flows': max(largest((r['liquid']['massFlow'], v) for r, v in zip(rows, other['L'])), largest((r['vapour']['massFlow'], v) for r, v in zip(rows, other['V'])),
                         abs(streams[top]['massFlow'] - other['D']), abs(streams[bottom]['massFlow'] - other['B'])) / flow,
            'heat': max(abs(own['reboilerHeat'] / other['reboiler'] - 1), abs(own['condenserHeat'] / other['condenser'] - 1)),
            'reference': {'distillatePurity': other['xD'], 'bottomsPurity': other['xB']}}


LIMITS = {'temperature': 1e-4, 'liquid': 1e-6, 'vapour': 1e-6, 'flows': 1e-6, 'heat': 1e-5}


def agrees(found):
    return all(math.isfinite(found[key]) and found[key] <= limit for key, limit in LIMITS.items())
