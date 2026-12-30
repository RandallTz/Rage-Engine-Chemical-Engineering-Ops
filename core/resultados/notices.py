"""Strict reader of `procedencia.notices` version 1 (docs/contracts/results-format.md)."""
import math

BOILING = 'liquid_above_bubble_point'
OUTSIDE = 'connection_outside_published_range'
COMMON = {'code', 'quantity', 'side', 'value', 'limit', 'unit', 'message'}
OWNER = {'stage', 'instanceId'}
FIELDS = {BOILING: ({'volumeId', 'temperature'}, {'bubbleTemperature'}),
          OUTSIDE: ({'port', 'connectionId', 'stage', 'instanceId'}, {'componentId'})}
QUANTITIES = {BOILING: {'bubble_pressure'}, OUTSIDE: {'flow', 'temperature', 'pressure', 'power', 'fraction'}}


def read_notices(result):
    value = result['procedencia']['notices']
    if not isinstance(value, dict) or set(value) != {'version', 'rows'} or type(value['version']) is not int or value['version'] != 1:
        raise ValueError('Expected notices version 1 with exactly its fields.')
    if not isinstance(value['rows'], list) or not value['rows']:
        raise ValueError('Notices are present only with at least one row.')
    axis = next((row['valores'] for row in result['ejes'] if row['rol'] == 'tiempo'), None)
    network = result.get('indexedNetwork')
    for row in value['rows']:
        if not isinstance(row, dict) or row.get('code') not in FIELDS:
            raise ValueError('Unknown notice.')
        required, optional = FIELDS[row['code']]
        required = COMMON | required | (set() if axis is None else {'time', 'firstTime'})
        if not required <= set(row) or set(row) - required - optional - OWNER:
            raise ValueError('A notice has unknown or missing fields.')
        texts = [row[k] for k in ('unit', 'message', 'volumeId', 'port', 'connectionId', 'instanceId', 'componentId') if k in row]
        if any(not isinstance(text, str) or not text for text in texts):
            raise ValueError('A notice names its unit, place and message.')
        numbers = [row[k] for k in ('value', 'limit', 'temperature', 'bubbleTemperature', 'time', 'firstTime') if k in row]
        if any(type(number) not in (int, float) or not math.isfinite(number) for number in numbers):
            raise ValueError('The values of a notice are finite numbers.')
        if row['quantity'] not in QUANTITIES[row['code']] or ('componentId' in row) != (row['quantity'] == 'fraction'):
            raise ValueError('Unknown quantity of a notice.')
        if row['side'] not in ('lower', 'upper') or not (row['value'] > row['limit'] if row['side'] == 'upper' else row['value'] < row['limit']):
            raise ValueError('The value of a notice is outside its limit.')
        if ('stage' in row) != (network is not None) or 'instanceId' in row and 'stage' not in row:
            raise ValueError('A notice names its stage exactly in a connected network.')
        if 'stage' in row and (type(row['stage']) is not int or not 1 <= row['stage'] <= network['count']):
            raise ValueError('A notice names an existing stage.')
        if axis is not None and not (axis and axis[0] <= row['firstTime'] <= row['time'] <= axis[-1]):
            # The worst sample can only come after the first one outside.
            raise ValueError('A notice is read at the published times.')
    return value
