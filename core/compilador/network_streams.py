"""States of the material streams of a steady network (`procedencia.networkStreams` v1), one row for each connection and exposed port.

A connection carries component flows and enthalpy; it publishes no temperature, and a discharge through a path has none
either, because the path holds no state. Both are read here after the solve, with the package that the model already
uses: the state is the package state with the carried enthalpy at the pressure where the stream arrives (the receiving
volume, or the discharge). They are results only: no equation, root or trajectory reads them.
"""
import numpy as np
import sympy as sp

from core.termodinamica import derived_bridge as bridge
from .derived_graph import LoweringError
from .indexed_network import align_transport, discharge

VERSION = 1


def _source(model, volume):
    """The volume with a package closure whose material a transport path carries, following the recorded streams."""
    seen = set()
    while volume not in seen:
        seen.add(volume)
        if any(v['id'] == volume and (v.get('termodinamica') or {}).get('tipo') == 'equilibrio' for v in model['volumenes']):
            return volume
        origins = [s['desde'] for s in model['corrientes'] if s.get('hasta') == volume and s.get('desde')]
        if len(origins) != 1:
            return None
        volume = origins[0]
    return None


def _pressure(stage, volume):
    """The recorded pressure at the exit of a transport path, or that of the volume from which a phase is drawn."""
    boundary = sp.Function('p2__' + volume)(stage.time)
    recorded = any(isinstance(node.equation, sp.Equality) and node.equation.lhs == boundary for node in stage.graph.nodes.values())
    return stage._expand(boundary if recorded else sp.Function('P__' + volume)(stage.time))


def _state(closure, masses, enthalpy, pressure):
    """{temperature, phase, vapourFraction} at (P, H), or the reason why the package gives none."""
    amounts, total = masses / np.array(closure.molar_masses), float(masses.sum())
    if total <= 0:
        return {'temperature': None, 'phase': None, 'vapourFraction': None, 'reason': 'There is no flow.'}
    try:
        if closure.liquid_only:     # the volume declares that it holds liquid only, and its package may not describe the vapour
            T = bridge.phase_temperature(closure.package, closure.species, amounts, pressure, enthalpy * total, quantity='H', phase='liquid',
                                         anchor=closure.anchor, liquid_only=True, check_stability=False)['T']
            return {'temperature': float(T), 'phase': 'liquid', 'vapourFraction': 0.}
        state = bridge.close_state(closure.package, closure.species, amounts, 'PH', pressure, enthalpy * total, anchor=closure.anchor)
    except bridge.DerivedThermoError as error:
        return {'temperature': None, 'phase': None, 'vapourFraction': None, 'reason': str(error)}
    vapour = sum(p.beta for p in state.phases if p.kind == 'vapor')
    # A saturated stream sits on the boundary, where rounding decides whether a trace of the other phase appears.
    vapour = 0. if vapour < 1e-6 else 1. if vapour > 1 - 1e-6 else float(vapour)
    return {'temperature': float(state.T), 'phase': 'liquid' if vapour == 0 else 'vapour' if vapour == 1 else 'mixed', 'vapourFraction': vapour}


def network_streams(network, evaluate):
    """Rows of the steady solution. `evaluate(j, expression)` gives the published value of an expression of stage j, in a list."""
    stages, rows = network.expansion['stages'], []

    def value(j, expression):
        found = evaluate(j, expression)
        return None if not found or found[0] is None else float(found[0])

    def add(identity, kind, ends, j, fluxes, enthalpy, closure, pressure):
        masses, h = [value(j, q) for q in fluxes], value(j, enthalpy)
        if h is None or pressure is None or any(m is None for m in masses):
            return
        total = float(sum(masses))      # an empty stream carries no enthalpy: its specific value is not known
        rows.append({'id': identity, 'kind': kind, **ends, 'massFlow': total, 'specificEnthalpy': h if total else None, 'pressure': pressure,
                     'components': [{'cas': cas, 'molarMass': float(m), 'massFlow': q} for cas, m, q in zip(closure.species, closure.molar_masses, masses)],
                     **_state(closure, np.array(masses), h, pressure)})

    def end(row):
        return {'stage': row['stage'], 'port': row.get('port') or row['portId'], **({'instanceId': stages[row['stage'] - 1]['instanceId']} if stages[row['stage'] - 1].get('instanceId') else {})}
    connections = {c['id']: c for c in network.expansion['connections']}
    for inlet in network.material_inlets:
        row, b, closure = connections[inlet['connectionId']], inlet['receiver'], inlet['closure']
        add(row['id'], 'connection', {'from': end(row['from']), 'to': end(row['to'])}, inlet['donor'], inlet['fluxes'], inlet['enthalpy'], closure,
            value(b, network.stages[b]._expand(closure.P)))
    for item in network.expansion['ports']:
        port, j = item['port'], item['endpoint']['stage'] - 1
        if port['kind'] != 'material':
            continue
        stage, stream = network.stages[j], port['boundary']['id']
        try:
            components, fluxes, enthalpy = discharge(stage, port, 'ports.' + port['id'])
        except LoweringError:
            continue        # an exposed port needs no component transport to be solved; without it there is no state to give
        inlet = port['direction'] == 'inlet'
        owner = None if inlet else _source(stage.model, port['volumeId'])
        closure = next((c for c in stage.closures if (stream in c.inlets if inlet else c.owner == owner)), None)
        if closure is None:
            continue
        try:
            _, fluxes = align_transport(stage.model, components, fluxes, closure, 'ports.' + port['id'])
        except LoweringError:
            continue
        exterior = closure.inlets[stream] if inlet else None
        pressure = float(exterior['P']) if inlet else value(j, _pressure(stage, port['volumeId']))
        side = {'to': end(item['endpoint']), 'from': None} if inlet else {'from': end(item['endpoint']), 'to': None}
        add(port['id'], 'inlet' if inlet else 'outlet', side, j, fluxes, enthalpy, closure, pressure)
    return {'networkStreams': {'version': VERSION, 'rows': rows}} if rows else {}
