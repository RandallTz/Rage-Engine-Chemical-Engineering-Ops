"""Strict reader of `procedencia.domainMargins` version 1 (docs/contracts/results-format.md)."""
import math

ROW = {'equationId', 'condition', 'quantity', 'side', 'strict', 'unit', 'margin', 'dependsOn'}
OWNER = {'stage', 'instanceId'}


def read_domain_margins(result):
    value = result['procedencia']['domainMargins']
    if not isinstance(value, dict) or set(value) != {'version', 'rows', 'notEnforced', 'scope'} or type(value['version']) is not int or value['version'] != 1:
        raise ValueError('Expected domain margins version 1 with exactly its fields.')
    if not isinstance(value['rows'], list) or not isinstance(value['notEnforced'], list) or not isinstance(value['scope'], str):
        raise ValueError('Domain margins need their rows, the premises not enforced and a scope.')
    axis = next((row['valores'] for row in result['ejes'] if row['rol'] == 'tiempo'), None)
    network = result.get('indexedNetwork')

    def text(row, fields):
        if any(not isinstance(row[field], str) or not row[field] for field in fields):
            raise ValueError('A recorded limit names its equation, condition, quantity and unit.')

    def owner(row):
        if ('stage' in row) != (network is not None) or 'instanceId' in row and 'stage' not in row:
            raise ValueError('A limit names its stage exactly in a connected network.')
        if 'stage' in row and (type(row['stage']) is not int or not 1 <= row['stage'] <= network['count']):
            raise ValueError('A limit names an existing stage.')
        if 'instanceId' in row:
            text(row, ['instanceId'])
    for row in value['rows']:
        if not isinstance(row, dict) or not ROW <= set(row) or set(row)-ROW-OWNER-{'boundSI', 'time'}:
            raise ValueError('A domain margin has unknown or missing fields.')
        text(row, ['equationId', 'condition', 'quantity', 'unit'])
        if row['side'] not in ('lower', 'upper', 'excluded') or type(row['strict']) is not bool or row['dependsOn'] not in ('run', 'data'):
            raise ValueError('A domain margin names its side, and whether it depends on the run.')
        numbers = [row[field] for field in ('margin', 'boundSI', 'time') if field in row]
        if any(type(number) not in (int, float) or not math.isfinite(number) for number in numbers) or row['margin'] < 0:
            raise ValueError('A domain margin is a finite nonnegative distance.')
        if ('time' in row) != (axis is not None) or axis is not None and not (axis and axis[0] <= row['time'] <= axis[-1]):
            raise ValueError('A dynamic margin is read within the published times; a steady one has no time.')
        owner(row)
    for row in value['notEnforced']:
        if not isinstance(row, dict) or set(row)-OWNER != {'equationId', 'condition', 'reason'} or row['reason'] not in ('inactive', 'eliminated_coordinate'):
            raise ValueError('A premise that is not enforced names its equation, condition and reason.')
        text(row, ['equationId', 'condition'])
        owner(row)
    stop = result['procedencia'].get('stop') or {}
    if 'side' in stop and not any(all(row.get(k) == stop.get(k) for k in ('equationId', 'side', 'stage')) for row in value['rows']):
        raise ValueError('The limit that stopped the run is missing from its margins.')
    return value
