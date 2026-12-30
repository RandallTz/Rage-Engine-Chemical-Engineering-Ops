"""Notices beside a result (`procedencia.notices`): where a finished calculation left what was tested or what its model holds.

They are read after the run from the published values, so they change no equation, no root and no trajectory.
`liquid_above_bubble_point`: a volume declared liquid-only forms no vapour, and the closure does not test it.
`connection_outside_published_range`: a connection replaces declared data of a published unit by values of another
instance; `published_templates.check_data` sees declared values only, so the replaced ones are compared here.
In a dynamic run each one is read at the published times; a shorter excursion between them is not seen.
"""
import math

import numpy as np
import sympy as sp

from core.resultados.notices import BOILING, OUTSIDE
from core.termodinamica import derived_bridge as bridge

SLACK = 1e-9   # relative: a value that repeats the limit up to rounding is not outside


def document(rows):
    return {'notices': {'version': 1, 'rows': rows}} if rows else {}


def _worst(excess, times):
    """(index of the largest excess, time fields), or None when no sample is outside."""
    outside = [k for k, e in enumerate(excess) if e is not None and e > SLACK]
    if not outside:
        return None
    k = max(outside, key=excess.__getitem__)
    return k, {} if times is None else {'time': float(times[k]), 'firstTime': float(times[outside[0]])}


def _when(at):
    return f' at t = {at["time"]:.6g} s' if at else ''


def boiling(closures, times, samples, *, dynamic=True, owner=None, names=None):
    """One notice for each liquid-only volume above its bubble point: sum x_i gamma_i Psat_i(T) > P."""
    rows = []
    for closure in closures or ():
        if not closure.liquid_only:
            continue        # the other single-phase closures test their stability against a vapour
        states = []
        for t, y in zip(times, samples):
            n, _, P = closure._inputs(t, y)
            values = closure.evaluate(t, y, 'publication')[1]
            states.append((values['phases']['L']['x'], float(values['T']), float(P)))
        pressures = [bridge.bubble_pressure(closure.package, closure.species, x, T) for x, T, _ in states]
        found = _worst([p / P - 1 for p, (_, _, P) in zip(pressures, states)], times if dynamic else None)
        if found is None:
            continue
        k, at = found
        x, T, P = states[k]
        bubble = bridge.bubble_temperature(closure.package, closure.species, x, P)
        volume = (names or {}).get(closure.owner, closure.owner)
        where = f'Instance {owner["instanceId"]}, volume {volume}' if owner and 'instanceId' in owner else f'Volume {volume}'
        rows.append({'code': BOILING, **(owner or {}), 'volumeId': volume, 'quantity': 'bubble_pressure', 'side': 'upper',
                     'value': pressures[k], 'limit': P, 'unit': 'Pa', 'temperature': T,
                     **({} if bubble is None else {'bubbleTemperature': bubble}), **at,
                     'message': f'{where}: the liquid would boil{f" from t = {at['firstTime']:.6g} s" if at else ""}. It reaches {T:.5g} K'
                                + (f', above its bubble temperature of {bubble:.5g} K' if bubble is not None else '')
                                + f' at {P:.6g} Pa. This model holds liquid only, so the result is not physical there.'})
    return rows


def network_notices(network, times, samples, evaluate, *, dynamic):
    """Every notice of a connected network. `evaluate(j, expression)` gives the published samples of a stage expression."""
    rows = []
    for j, stage in enumerate(network.stages):
        mapping = network.expansion['stages'][j]
        owner = {'stage': j + 1, **({'instanceId': mapping['instanceId']} if mapping.get('instanceId') else {})}
        names = {new: old for old, new in mapping['provenance']['identityMap']['volumes'].items()}
        local = np.asarray(samples)[:, network.offsets[j]:network.offsets[j + 1]]
        rows += boiling(stage.closures, times, local, dynamic=dynamic, owner=owner, names=names)
    return [*rows, *_connected(network, times if dynamic else None, evaluate)]


def _entering_temperature(closure, masses, enthalpy, P):
    """T [K] of a connected stream at the pressure of the receiving volume, from the enthalpy that the connection carries.
    None when the package has no such state, which also stops the calculation that uses it."""
    n = np.array(masses) / np.array(closure.molar_masses)
    H = enthalpy * float(np.sum(masses))
    try:
        if closure.liquid_only:
            return bridge.phase_temperature(closure.package, closure.species, n, P, H, quantity='H', phase='liquid', anchor=closure.anchor,
                                            liquid_only=True, check_stability=False)['T']
        return bridge.close_state(closure.package, closure.species, n, 'PH', P, H, anchor=closure.anchor).T
    except bridge.DerivedThermoError:
        return None


def _connected(network, times, evaluate):
    published = getattr(network, 'published', None) or {}
    if not published:
        return []
    from .indexed_network import _datum_symbol
    stages = network.expansion['stages']
    rows = []

    def unit_of(j):
        return published.get(stages[j]['templateRef'])

    def compare(j, port, connection, quantity, name, values, low, high, unit, extra=None):
        for side, limit in (('lower', low), ('upper', high)):
            sign = 1 if side == 'upper' else -1
            size = max(abs(low), abs(high))
            found = _worst([None if v is None else sign * (v - limit) / size for v in values or ()], times)
            if found is None:
                continue
            k, at = found
            instance, text = stages[j]['instanceId'], '' if unit == '1' else ' ' + unit
            rows.append({'code': OUTSIDE, 'stage': j + 1, 'instanceId': instance, 'port': port, 'connectionId': connection,
                         'quantity': quantity, **(extra or {}), 'side': side, 'value': float(values[k]), 'limit': float(limit), 'unit': unit, **at,
                         'message': f'Instance {instance}, port {port}: {name} is {values[k]:.6g}{text}{_when(at)} through the connection; '
                                    f'the published range is {low:.6g} to {high:.6g}{text}. The unit was not tested there.'})

    def datum(j, symbol, port, connection, quantity, values=None):
        """The value that a connection puts in place of a published parameter."""
        value = unit_of(j)
        row = next((p for p in value['parameters'] if _datum_symbol(p['id']) == symbol), None) if value else None
        if row is None:
            return
        from core.unidades.servicio import a_SI, interpretar, unidad_SI
        compare(j, port, connection, quantity, row['name'], evaluate(j, symbol) if values is None else values(),
                a_SI(row['minimum'], row['unit']), a_SI(row['maximum'], row['unit']), unidad_SI(interpretar(row['unit'])['dimension']))

    connections = {c['id']: c for c in network.expansion['connections']}
    for inlet in network.material_inlets:
        a, b, closure = inlet['donor'], inlet['receiver'], inlet['closure']
        value = unit_of(b)
        if value is None:
            continue
        row = connections[inlet['connectionId']]
        port, receiver = row['to']['port'], network.stages[b]
        where = port, row['id']
        flows = [evaluate(a, q) for q in inlet['fluxes']]
        if any(v is None for series in flows for v in series or [None]):
            continue
        flows = np.array(flows)
        datum(b, inlet['flow'], *where, 'flow')
        exterior = next(s for s in receiver.model['corrientes'] if s['id'] == inlet['stream'])['estadoExterior']
        datum(b, _datum_symbol(exterior['temperaturaId']), *where, 'temperature',
              lambda: [_entering_temperature(closure, w, h, p) for w, h, p in
                       zip(flows.T, evaluate(a, inlet['enthalpy']), evaluate(b, receiver._expand(closure.P)))])
        feed = next((f for f in value['feeds'] if f['port'] == port), None)
        if feed is None:
            continue
        parts = flows / (np.array(closure.molar_masses)[:, None] if feed['basis'] == 'molar' else 1.)
        totals = parts.sum(axis=0)
        by_cas = {c['cas']: c for c in value['components']}
        for cas, series in zip(closure.species, parts):
            component = by_cas[cas]
            key = component['id']
            compare(b, *where, 'fraction', f'the {"mole" if feed["basis"] == "molar" else "mass"} fraction of {component["name"]}',
                    [float(v / total) if total > 0 and math.isfinite(v / total) else None for v, total in zip(series, totals)],
                    feed['minimum'][key], feed['maximum'][key], '1', {'componentId': key})
    for row in network.pressure_couplings:
        j = row['from']['stage'] - 1
        datum(j, sp.Symbol(row['from']['replacedDatum'], real=True), connections[row['connectionId']]['from']['port'], row['connectionId'], 'pressure')
    for row in network.heat_couplings:
        for role, quantity in (('law', 'temperature'), ('duty', 'power')):
            datum(row[role]['stage'] - 1, _datum_symbol(row[role]['replacedDatum']), row[role]['port'], row['connectionId'], quantity)
    for row in network.work_couplings:
        end = row['prescribed']
        datum(end['stage'] - 1, _datum_symbol(end['replacedDatum']), end['port'], row['connectionId'], 'power')
    return rows
