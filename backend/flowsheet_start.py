"""The steady solution of a flowsheet from a start calculated before (`rage.flowsheet-start` v1).

A start names, for some instances, the masses inside [kg by CAS], their enthalpy [J, in the reference of the property package] and the
flows that leave [kg/s, in the order of the unit]. It only says where Newton begins: the equations, their tolerances and the certificate
of the solution are those of `core.compilador.flowsheet_network.resolve`. The other instances begin at their initial data.

A column needs it: its stages have the same published data, so the Engine prepares them once, and only the start tells them apart.
"""
import json
import math

import numpy as np

from core.modelo import preparation_cache
from core.termodinamica import derived_bridge as bridge

FORMAT = 'rage.flowsheet-start'
# Prepared units kept in memory. The Engine keeps 8; a flowsheet with more prepares each one twice. It holds 64 units at most.
preparation_cache.LIMIT = max(preparation_cache.LIMIT, 80)


def read(value):
    if (not isinstance(value, dict) or set(value) != {'format', 'version', 'sourceSignature', 'instances'} or value['format'] != FORMAT
            or type(value['version']) is not int or value['version'] != 1 or not isinstance(value['instances'], dict)):
        raise ValueError('Expected rage.flowsheet-start version 1.')
    number = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    for row in value['instances'].values():
        if (not isinstance(row, dict) or set(row) != {'masses', 'enthalpy', 'flows'} or not isinstance(row['masses'], dict) or not isinstance(row['flows'], list)
                or not all(map(number, (*row['masses'].values(), row['enthalpy'], *row['flows'])))):
            raise ValueError('A start has the masses, the enthalpy and the flows of each instance, as numbers.')
    return value


def _anchored(closure, moles, enthalpy):
    """The enthalpy in the reference of the unit: the difference is linear in the amounts, whatever the state."""
    at = lambda anchor: bridge.phase_caloric(closure.package, closure.species, 320., 101325., list(moles), anchor=anchor)['H']
    return enthalpy + at(closure.anchor) - at(None)


def place(system, start):
    """Put a start in the seed of a prepared steady system."""
    rows = dict(start['instances'])
    seed, position = np.array(system.seed, float), 0
    for row, stage, steady in zip(system.dynamic.expansion['stages'], system.dynamic.stages, system.stages):
        size = len(steady.seed)
        given = rows.pop(row['instanceId'], None)
        if given is not None:
            closure = next(c for c in stage.closures if hasattr(c, 'anchor'))
            if set(given['masses']) != set(closure.species):
                raise ValueError(f'The start of {row["instanceId"]} does not have the substances of its unit.')
            mass = {str(key): given['masses'][cas] for key, cas in zip(closure.components, closure.species)}
            moles = np.array([given['masses'][cas] for cas in closure.species]) / np.array(closure.molar_masses, float)
            flows, values = iter(given['flows']), []
            for name in map(str, stage.states):
                if name.startswith('m__'):
                    values.append(mass[name[:-len('(t)')].rpartition('__')[2]])
                elif name.startswith('H__'):
                    values.append(_anchored(closure, moles, given['enthalpy']))
                else:
                    values.append(next(flows, math.nan))
            if len(values) != size or not np.all(np.isfinite(values)) or next(flows, None) is not None:
                raise ValueError(f'The start of {row["instanceId"]} does not have the unknowns of its unit.')
            seed[position:position + size] = values
        position += size
    if rows:
        raise ValueError('The start names an instance that the flowsheet does not have: ' + ', '.join(sorted(rows)) + '.')
    system.seed = np.clip(seed, system.bounds[:, 0], system.bounds[:, 1])
    _prepare_closures(system, start)


NEAR = (1e-6, -1e-6, 1e-5, -1e-5, 1e-4, -1e-4, 1e-3)        # relative changes of the enthalpy


def _prepare_closures(system, start):
    """Let the phase equilibrium of each instance begin beside its start.

    When a liquid is almost pure, the package called without a previous state refuses a few states, here and there, and for a few others it
    gives the vapour as two equal phases, of which the Engine reads one. From a state beside them it finds the equilibrium and certifies it
    with the same tests, and that is how the Engine goes from one iteration to the next. Only the first evaluation has no state before it."""
    from core.solvers import Detencion
    dynamic, whole = system.dynamic, system.state(system.seed)
    for j, (row, stage) in enumerate(zip(dynamic.expansion['stages'], dynamic.stages)):
        local = whole[dynamic.offsets[j]:dynamic.offsets[j + 1]]
        energy = [i for i, name in enumerate(map(str, stage.states)) if name.startswith('H__')]
        if row['instanceId'] not in start['instances'] or len(energy) != 1:
            continue
        for closure in (c for c in stage.closures if not c.single):
            for change in NEAR:
                beside = np.array(local)
                beside[energy] *= 1. + change
                closure.seed = None
                closure.cache.clear()
                try:
                    for state in (beside, local):
                        kinds = [phase.kind for phase in closure.evaluate(0., state, 'runtime')[1]['state'].phases]
                    if len(kinds) == len(set(kinds)):
                        break
                except Detencion:
                    continue


def resolve(model, selected, start=None):
    """The published steady result, as `flowsheet_network.resolve` gives it."""
    from core.compilador import flowsheet_network as network
    from core.compilador.indexed_publication import steady_result
    if start is None:
        return network.resolve(model, selected)
    network.validate_selection(model, selected)
    if read(start)['sourceSignature'] != selected['sourceSignature'] or selected['mode'] != 'steady':
        raise ValueError('The start belongs to another flowsheet, or to a calculation in time.')
    system, report = network.prepare(model, 'steady')
    place(system, start)
    result = steady_result(system)
    # The same closing as `flowsheet_network.resolve`. It can move there when the Engine is certified again.
    result['procedencia']['flowsheetCompilation'] = report
    result = json.loads(json.dumps(result, ensure_ascii=False, allow_nan=False))
    result['procedencia']['flowsheetResultSignature'] = network.digest(result)
    return network.read_result(result, selected)
