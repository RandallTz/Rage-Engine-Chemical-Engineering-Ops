"""Strict reader of `procedencia.networkStreams` version 1 (docs/contracts/results-format.md)."""
import math

ROW = {'id', 'kind', 'from', 'to', 'massFlow', 'specificEnthalpy', 'pressure', 'components', 'temperature', 'phase', 'vapourFraction'}
ENDS = {'connection': (True, True), 'inlet': (False, True), 'outlet': (True, False)}


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def read_network_streams(result):
    value, network = result['procedencia']['networkStreams'], result.get('indexedNetwork')
    if not isinstance(value, dict) or set(value) != {'version', 'rows'} or type(value['version']) is not int or value['version'] != 1:
        raise ValueError('Expected network streams version 1 with exactly its fields.')
    if not isinstance(network, dict) or network.get('mode') != 'steady':
        raise ValueError('Only a steady network publishes the states of its streams.')
    if not isinstance(value['rows'], list) or not value['rows']:
        raise ValueError('Network streams are present only with at least one row.')
    seen = set()
    for row in value['rows']:
        if not isinstance(row, dict) or set(row) - {'reason'} != ROW or row['kind'] not in ENDS:
            raise ValueError('A stream has unknown or missing fields.')
        if not isinstance(row['id'], str) or not row['id'] or row['id'] in seen:
            raise ValueError('Each stream has its own identity.')
        seen.add(row['id'])
        for present, side in zip(ENDS[row['kind']], ('from', 'to')):
            end = row[side]
            if (end is not None) != present or present and (not isinstance(end, dict) or set(end) - {'instanceId'} != {'stage', 'port'}
                    or type(end['stage']) is not int or not 1 <= end['stage'] <= network['count'] or not isinstance(end['port'], str)
                    or not isinstance(end.get('instanceId', ''), str)):
                raise ValueError('The ends of a stream name an existing stage and its port.')
        if not all(_number(row[k]) for k in ('massFlow', 'pressure')) or row['pressure'] <= 0 or (
                row['specificEnthalpy'] is not None if row['massFlow'] == 0 else not _number(row['specificEnthalpy'])):
            raise ValueError('The state of a stream is given by finite numbers.')
        parts = row['components']
        if not isinstance(parts, list) or not parts or any(
                not isinstance(p, dict) or set(p) != {'cas', 'molarMass', 'massFlow'} or not isinstance(p['cas'], str) or not p['cas']
                or not _number(p['molarMass']) or p['molarMass'] <= 0 or not _number(p['massFlow']) for p in parts) or len({p['cas'] for p in parts}) != len(parts):
            raise ValueError('A stream lists each of its species once, with its molar mass and mass flow.')
        if abs(math.fsum(p['massFlow'] for p in parts) - row['massFlow']) > 1e-9 * max(abs(row['massFlow']), *(abs(p['massFlow']) for p in parts)):
            raise ValueError('The flows of the species add up to the flow of the stream.')
        if row['temperature'] is None:
            if row['phase'] is not None or row['vapourFraction'] is not None or not isinstance(row.get('reason'), str) or not row['reason']:
                raise ValueError('A stream without a state gives the reason.')
        elif ('reason' in row or not _number(row['temperature']) or row['temperature'] <= 0 or not _number(row['vapourFraction'])
              or not 0 <= row['vapourFraction'] <= 1 or row['phase'] != {0: 'liquid', 1: 'vapour'}.get(row['vapourFraction'], 'mixed')):
            raise ValueError('The phase of a stream agrees with its vapour fraction.')
    return value
