"""Steady plants of different library units: one published profile per quantity, in every order of the instances.

Species 2 is water in the ethanol-water tank and acetic acid in the esterification units, and both call it `2` in
their variables. A profile was named after its first member only, so one order gave a repeated identity (review R1).

    python -m pytest -q tests/test_mixed_templates.py
"""
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

from core.compilador.flowsheet_network import resolve, selection_for  # noqa: E402
from tools.templates.publish import plant  # noqa: E402
from tools.templates.units import content  # noqa: E402

BINARY, ESTER, REACTOR = 'heated-tank-ethanol-water', 'heated-tank-esterification', 'cstr-esterification'


@pytest.fixture(scope='module')
def units():
    return {name: content(name) for name in (BINARY, ESTER, REACTOR)}


def steady(units, order, connections=()):
    """`order`: the units, one instance of each, named after its unit."""
    model = plant(units[order[0]], [{'id': name, 'template': name, 'data': {}} for name in order])
    record = model['flowsheet']
    record['templates'] = {name: units[name]['model'] for name in order}
    record['connections'] = list(connections)
    joined = {(end['instance'], end['port']) for row in connections for end in (row['from'], row['to'])}
    record['exposures'] = [{'id': f'{name}-{p["id"]}', 'instance': name, 'port': p['id']}
                           for name in order for p in units[name]['ports'] if (name, p['id']) not in joined]
    result = resolve(model, selection_for(model, 'steady'))
    assert result['estado'] == 'resuelto'
    return result


def by_instance(result, order):
    """{instance: {name of the quantity: value}}, without the stage number that each identity carries."""
    values = {row['id']: row['valores'] for row in result['series']}
    return {name: {key.split('.stage.', 1)[1].split('.', 1)[1]: values[key] for key in stage['seriesIds']}
            for name, stage in zip(order, result['indexedNetwork']['stages'], strict=True)}


def check_profiles(result, order):
    network, series = result['indexedNetwork'], {row['id']: row for row in result['series']}
    profiles = [row['seriesId'] for row in network['profiles']]
    assert len(series) == len(result['series']) and len(set(profiles)) == len(profiles)
    # The earlier rule named a profile after its first member. It stays wherever it is unique.
    repeated, seen = [], set()
    for row in network['profiles']:
        first = next(key for key in row['stageSeriesIds'] if key)
        name = network['indexSetId'] + '.profile.' + first.split('.stage.', 1)[1].split('.', 1)[1]
        stage = next(j for j, key in enumerate(row['stageSeriesIds'], 1) if key)
        assert row['seriesId'] == (f'{name}.from_stage.{stage}' if name in seen else name)
        repeated += [row] if name in seen else []
        seen.add(name)
        assert series[row['seriesId']]['valores'] == [key and series[key]['valores'] for key in row['stageSeriesIds']]
    labels = {row['seriesId']: row['label'] for row in network['display']}
    for row in network['profiles']:     # the quantities of one profile have one name, that of their own component
        assert {labels[key] for key in row['stageSeriesIds'] if key} == {labels[row['seriesId']]}
    return repeated


def test_both_orders_of_two_units_solve_with_the_same_values(units):
    results = {}
    for order in ((BINARY, ESTER), (ESTER, BINARY)):
        results[order] = steady(units, order)
        repeated = check_profiles(results[order], order)
        assert bool(repeated) == (order[0] == BINARY)     # this order stopped with a repeated identity
    first, second = (by_instance(result, order) for order, result in results.items())
    assert first.keys() == second.keys() == {BINARY, ESTER}
    for name in first:
        assert first[name].keys() == second[name].keys()
        for key, value in first[name].items():
            assert second[name][key] == pytest.approx(value, rel=1e-8, abs=1e-8), (name, key)


def test_the_binary_tank_joined_by_heat_to_the_reactor(units):
    """Reference: the enthalpy that the streams carry, which does not read the wall law or the joint balance."""
    values = {}
    for order in ((BINARY, REACTOR), (REACTOR, BINARY)):
        result = steady(units, order, [{'id': 'Q', 'from': {'instance': REACTOR, 'port': 'jacket'}, 'to': {'instance': BINARY, 'port': 'heat'},
                                        'heat': {'law': 'from', 'exteriorTemperature': 'jacket.T'}}])
        check_profiles(result, order)
        values[order] = by_instance(result, order)
        network, series = result['indexedNetwork'], {row['id']: row for row in result['series']}
        gained, temperature = {}, {}
        for port in [*network['endPorts'], *network['sidePorts']]:
            name, sign = order[port['stage'] - 1], 1 if port['direction'] == 'outlet' else -1
            flow, enthalpy = (series[port['variables'][role]]['valores'] for role in ('flow', 'specificEnthalpy'))
            gained[name] = gained.get(name, 0.) + sign * abs(flow) * enthalpy
        for row in network['display']:
            if row['label'] == 'Temperature' and '.stage.' in row['seriesId']:
                temperature[order[int(row['seriesId'].split('.stage.', 1)[1].split('.', 1)[0]) - 1]] = series[row['seriesId']]['valores']
        # The jacket receives UA (T_tank - T_reactor), so the two streams together keep their enthalpy.
        UA = float(units[REACTOR]['model']['datos']['jacket.UA']['declaracion']['texto'])
        duty = UA * (temperature[BINARY] - temperature[REACTOR])
        assert abs(duty) > 1.
        assert gained[REACTOR] == pytest.approx(duty, rel=1e-5) and gained[BINARY] == pytest.approx(-duty, rel=1e-5)
    first, second = values.values()
    for name in first:
        for key, value in first[name].items():
            assert second[name][key] == pytest.approx(value, rel=1e-7, abs=1e-7), (name, key)
