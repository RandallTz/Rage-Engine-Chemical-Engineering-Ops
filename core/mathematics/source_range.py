"""Optional numeric validity ranges of a sourced relation, compared with the recorded domains (F4 finding RE-2).

`source.ranges` states in numbers what `source.validRange` says in words: `[{symbol, lower, upper, unit}]`, one closed
interval per quantity of the relation. A range describes the source and limits nothing. Only a recorded domain stops a
run, so Model gives a notice when no recorded domain keeps the quantity inside the range.
"""
import json

import sympy as sp

from core.unidades import ErrorUnidad, exact_conversion, interpretar
from .domains import exact_endpoint, validate_domains
from .errors import MathematicsError

LIMIT = 8
PROVIDERS = {'friction_factor_provider', 'liquid_property_provider'}     # they record and enforce their own interval


def read_ranges(value):
    """Shape of `source.ranges`; the quantities and units are admitted with the relation."""
    fields = {'symbol', 'lower', 'upper', 'unit'}
    if not isinstance(value, list) or not 1 <= len(value) <= LIMIT:
        raise MathematicsError('Invalid relation source field: ranges.')
    for row in value:
        if not isinstance(row, dict) or set(row) != fields or any(not isinstance(row[k], str) or not row[k].strip() or len(row[k]) > (160 if k == 'symbol' else 80) for k in fields):
            raise MathematicsError('Invalid relation source field: ranges. Each range names one quantity, its lower and upper values and their unit.')
    if len({row['symbol'] for row in value}) != len(value):
        raise MathematicsError('Invalid relation source field: ranges. A quantity has one published range.')


def _interval(row):
    try:
        conversion = exact_conversion(row['unit'])
    except ErrorUnidad as error:
        raise MathematicsError('Source range: the unit ' + json.dumps(row['unit'], ensure_ascii=False) + ' is not recognized or has no supported exact conversion.') from error
    if conversion['afin']:
        raise MathematicsError('Source range: use an absolute unit.')
    factor = sp.Rational(conversion['factor'])
    lower, upper = (exact_endpoint(row[side])*factor for side in ('lower', 'upper'))
    if not lower < upper:
        raise MathematicsError('Source range: the lower value must be smaller than the upper one.')
    return sp.Interval(lower, upper), conversion['dimension']


def admit_ranges(source, sides, quantities, unit_of):
    """Reject a range whose quantity is not in the relation or whose unit does not measure it."""
    for row in (source or {}).get('ranges', []):
        quantity = quantities.get(row['symbol'])
        if quantity is None or not any(side.has(quantity) for side in sides):
            raise MathematicsError('Source range: its quantity must occur in the relation.')
        unit = unit_of(quantity)
        if unit is None or interpretar(unit)['afin']:
            raise MathematicsError('Source range: its quantity needs a declared absolute unit.')
        if _interval(row)[1] != interpretar(unit)['dimension']:
            raise MathematicsError('Source range: the unit ' + row['unit'] + ' does not measure its quantity.')


def range_findings(graph, definition, quantities, latex):
    """One notice per sourced relation without numbers, and per range that no recorded domain keeps."""
    recorded = {}
    for premise in graph.domains.values():
        recorded.setdefault(premise.quantity, []).append(premise)
    findings = []
    for index, op in enumerate(definition['operations'][:definition['cursor']], 1):
        source, key = op.get('source'), f'operation.{index}'
        if source is None or key not in graph.nodes:
            continue
        def notice(message):
            findings.append({'ownerId': key, 'family': op['family'], 'message': f'Source of {key}: ' + message})
        if 'ranges' not in source and source.get('kind') not in PROVIDERS:
            notice('its validity range is recorded only as text (' + source['validRange'] + '). Edit the operation and add the numeric range to compare it with the recorded limits.')
        for row in source.get('ranges', []):
            quantity = quantities.get(row['symbol'])
            if quantity is None:
                continue
            published = f"{latex(quantity)} from {row['lower']} to {row['upper']} {row['unit']}"
            if quantity not in recorded:
                notice(f'it is valid for {published}, but no limit on this quantity is recorded, so a run does not stop outside that range. Record it as a quantity domain.')
            elif validate_domains(recorded[quantity])[quantity].is_subset(_interval(row)[0]) is not True:
                notice(f'it is valid for {published}, but the recorded limits also admit values outside that range. Record a narrower quantity domain.')
    return findings
