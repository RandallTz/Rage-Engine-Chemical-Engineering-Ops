"""A drawn distillation column: its degrees of freedom, its refusals in words, and its solution against an independent column.

The two units are published here without their range tests, because a certificate names the exact code that made it.
"""
import copy
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests'), str(ROOT / 'tools' / 'templates')]

import column_plant  # noqa: E402
import publish_assembly  # noqa: E402
from backend import flowsheet_start, plant_assembly as assemblies, plant_column  # noqa: E402
from core.modelo import published_templates as library  # noqa: E402
from test_plant_calculation import plants, publish  # noqa: E402

UNITS = ('column-stage-ethanol-water', 'total-condenser-ethanol-water')
CASE = dict(z=.08, stages=4, feed_stage=2, reflux=3., flow=.5, T=330.)
MASS = {'distillate_flow': (.08, 'kg/s')}


@pytest.fixture(scope='module', autouse=True)
def published(tmp_path_factory):
    publish(tmp_path_factory.mktemp('units'), UNITS)
    folder = tmp_path_factory.mktemp('assemblies')
    publish_assembly.draft(folder)
    yield folder
    library.configure()
    assemblies.configure()


def column(**change):
    given = change.pop('given', MASS)
    return column_plant.column(**{**CASE, **change}, **given)


def refused(plant, code, field):
    rows = [row for row in column_plant.refusals(plant) if row['code'] == code]
    assert rows, column_plant.refusals(plant)
    assert rows[0]['field'] == field and rows[0]['block'] == 'T', rows
    return rows[0]['message']


def test_the_table_names_the_data_of_the_assembly():
    from backend.plant_units import DISCHARGE, EQUIPMENT, FEED
    row, unit = EQUIPMENT['distillation_column'], assemblies.load(publish_assembly.COLUMN, '1')
    data = {p['id'] for p in unit['parameters']}
    assert set(row['conditions'].values()) | set(FEED.values()) | {DISCHARGE, DISCHARGE + '2'} == data and unit['unit'] == row['unit']
    names = {port: plant_column.endpoint(1, {'column.stages': 9., 'column.feedStage': 4.}, port) for port in row['ports'].values()}
    assert names == {'feed': ('column-1-stage-04', 'feed'), 'second': ('column-1-condenser', 'second'), 'liquid': ('column-1-stage-09', 'liquid')}
    assert {names['feed'][1], names['liquid'][1]} <= {p['id'] for p in unit['units']['stage']['ports']} and 'second' in {p['id'] for p in unit['units']['condenser']['ports']}


def test_the_degrees_of_freedom_are_counted():
    assert 'one more value fixes the column' in refused(column(given={}), 'condition', 'conditions.duty')
    text = refused(column(given={**MASS, 'duty': (400, 'kW')}), 'given_twice', 'conditions.distillate_flow')
    assert 'It has 2: keep one' in text
    for key in ('stages', 'feed_stage', 'reflux_ratio'):
        plant = column()
        del next(b for b in plant['blocks'] if b['id'] == 'T')['conditions'][key]
        refused(plant, 'condition', 'conditions.' + key)


def test_the_conditions_are_checked_before_the_run():
    assert 'whole number' in refused(column(stages=4.5), 'condition', 'conditions.stages')
    assert 'below its last stage' in refused(column(feed_stage=5), 'out_of_range', 'conditions.feed_stage')
    assert not column_plant.refusals(column(given={'duty': (2000, 'kW')}))         # the largest one
    refused(column(stages=60), 'out_of_range', 'conditions.stages')
    assert 'smaller than that' in refused(column(given={'distillate_flow': (.6, 'kg/s')}), 'column_not_possible', 'conditions.distillate_flow')
    assert 'does not bring vapour to the top' in refused(column(given={'duty': (20, 'kW')}), 'column_not_possible', 'conditions.duty')
    assert 'evaporates all the liquid' in refused(column(reflux=.5, given={'duty': (2000, 'kW')}), 'column_not_possible', 'conditions.duty')


def test_a_purity_and_its_limits():
    text = refused(column(given={'distillate_purity': (95, 'percent')}), 'azeotrope', 'conditions.distillate_purity')
    assert 'azeotrope' in text and '89.9 % in moles' in text
    assert 'at most' in refused(column(given={'distillate_purity': (85, 'percent')}), 'purity_not_reached', 'conditions.distillate_purity')
    assert 'already has' in refused(column(given={'distillate_purity': (6, 'percent')}), 'column_not_possible', 'conditions.distillate_purity')
    made = plants.calculation(column(given={'distillate_purity': (60, 'percent')}))
    assert made['ready'] and any(row['code'] == 'duty_found' for row in made['findings'])


def test_a_column_after_a_unit_without_known_liquid_or_with_too_many_stages_is_refused():
    # 40 stages and their condenser, twice, are more than the Engine takes together.
    plant = column_plant.fed(.08).equipment('T', 'distillation_column', 'T-101', stages=(40, '1'), feed_stage=(20, '1'), reflux_ratio=(2, '1'), distillate_flow=(.1, 'kg/s')) \
        .equipment('U', 'distillation_column', 'T-102', stages=(40, '1'), feed_stage=(20, '1'), reflux_ratio=(2, '1'), distillate_flow=(.06, 'kg/s')) \
        .stream('feed', 'raw', ('T', 'feed')).stream('mid', ('T', 'distillate'), ('U', 'feed')).stream('b1', ('T', 'bottoms'), 'water1') \
        .stream('top', ('U', 'distillate'), 'spirit').stream('b2', ('U', 'bottoms'), 'water2').units()
    assert 'It has 82 units' in next(row['message'] for row in column_plant.refusals(plant) if row['code'] == 'too_many_units')


def test_the_assembly_is_refused_when_it_or_a_unit_changed(published):
    path = published / publish_assembly.COLUMN / '1' / assemblies.DOCUMENT
    kept = path.read_bytes()
    try:
        path.write_bytes(kept.replace(b'Reflux ratio', b'Reflux Ratio'))
        assert 'not the certified one' in assemblies.published()[1][publish_assembly.COLUMN, '1']
        content = publish_assembly.column_content()
        content['pieces']['stage']['fingerprint'] = 'f' * 64
        path.write_bytes(assemblies.text(assemblies.seal(content, date='2026-12-31', tests=[], review={})))
        assert 'published again with other content' in assemblies.published()[1][publish_assembly.COLUMN, '1']
    finally:
        path.write_bytes(kept)
    assert (publish_assembly.COLUMN, '1') in assemblies.published()[0]


def test_a_column_is_solved_from_its_drawing():
    plant = column()
    made, seen, _ = column_plant.solve(plant)
    found = column_plant.compare(seen, **CASE, distillate=.08)
    assert column_plant.agrees(found), found
    assert [row['id'] for row in seen['streams']] and {row['id'] for row in seen['streams']} == {'feed', 'top', 'bottom'}
    assert {(row['from']['block'], row['to']['block']) for row in seen['streams']} == {(None, 'T'), ('T', None)}
    assert seen['balance']['mass']['relative'] < 1e-10 and seen['balance']['energy']['relative'] < 1e-9 and not seen['notices']
    unit = seen['equipment'][0]
    assert unit['heat'] == unit['column']['condenserHeat'] + unit['column']['reboilerHeat'] and len(unit['column']['stages']) == 4
    # The start changes where the solver begins and nothing else; a damaged one is refused.
    for change in (lambda s: s['instances']['column-1-stage-01'].pop('flows'), lambda s: s.update(sourceSignature='0' * 64),
                   lambda s: s['instances'].update(other=copy.deepcopy(s['instances']['column-1-stage-01']))):
        start = copy.deepcopy(made['start'])
        change(start)
        with pytest.raises(ValueError):
            flowsheet_start.resolve(made['model'], made['selection'], start)


def test_the_properties_are_exact_at_the_boiling_point():
    import numpy as np
    properties = plant_column.Properties('unifac-dortmund-public', ('64-17-5', '7732-18-5'), 101325.)
    for part in (1e-6, .1, .9):
        x = np.array([part, 1 - part])
        assert abs(np.exp(properties.ln_k(properties.bubble(x), x)) @ x - 1) < 1e-10
