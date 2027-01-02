"""A drawn distillation column: its degrees of freedom, its refusals in words, and its solution against an independent column.

The two units are published here without their range tests, because a certificate names the exact code that made it.
"""
import copy
import dataclasses
from pathlib import Path
import re
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests'), str(ROOT / 'tools' / 'templates')]

import column_plant  # noqa: E402
import column_reference as reference  # noqa: E402
import publish_assembly  # noqa: E402
from backend import flowsheet_start, plant_assembly as assemblies, plant_column  # noqa: E402
from core.modelo import published_templates as library  # noqa: E402
from test_plant_calculation import plants, publish  # noqa: E402

UNITS = ('column-stage-ethanol-water', 'total-condenser-ethanol-water')
CASE = dict(z=.08, stages=4, feed_stage=2, reflux=3., flow=.5, T=330.)
MASS = {'distillate_flow': (.08, 'kg/s')}


@pytest.fixture(scope='module', autouse=True)
def published(tmp_path_factory):
    publish(tmp_path_factory.mktemp('units'), (*UNITS, 'two-phase-drum-ethanol-water', 'mixer-ethanol-water-process', 'splitter-ethanol-water-process'))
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


def test_the_best_purity_is_the_maximum_over_the_distillate():
    """At a given reflux ratio the purity rises and then falls with the distillate. The maxima are those of an independent solution (review of db7a5aed)."""
    for change, best in ((dict(z=.08, stages=10, feed_stage=6, reflux=3.), .7882), (dict(z=.01, stages=3, feed_stage=1, reflux=20., T=349.), .3381)):
        asked = lambda part: column(**change, given={'distillate_purity': (part, '1')})
        assert not column_plant.refusals(asked(best - 2e-4))
        text = refused(asked(best + 3e-4), 'purity_not_reached', 'conditions.distillate_purity')
        said = float(re.search(r'at most ([0-9.]+) %', text)[1]) / 100
        assert 0 <= best + 1e-4 - said < 2e-3 and not column_plant.refusals(asked(said))


def test_two_columns_with_one_purity_are_said():
    note = lambda purity: next((row['message'] for row in plants.calculation(column(z=.4, reflux=1.5, T=300., given={'distillate_purity': (purity, 'percent')}))['findings']
                                if row['code'] == 'two_solutions'), None)
    text = note(69.9)
    large, hot, small, cool = map(float, re.findall(r'([0-9.]+) k[gW]', text))
    assert abs(hot - 1032) < 3 and abs(cool - 234) < 3 and 6 < large / small < 7, text        # both checked with the independent column below
    for distillate in (large, small):
        F = .5 / (.4 * reference.MOLAR[0] + .6 * reference.MOLAR[1])
        assert abs(reference.column(4, 2, F, .4, 300., 1.5, distillate=distillate)['xD'] - .699) < 1e-4
    assert note(60) is None         # the other one has less distillate than the unit takes


def drum(duty, given, stages=6, feed_stage=3, reflux=2.):
    plant = column_plant.fed(.1).equipment('D', 'flash_drum', 'D-101', duty=(duty, 'kW'), pressure=(1.01325, 'bar')) \
        .equipment('T', 'distillation_column', 'T-101', stages=(stages, '1'), feed_stage=(feed_stage, '1'), reflux_ratio=(reflux, '1'), **given) \
        .stream('feed', 'raw', ('D', 'feed')).stream('steam', ('D', 'vapour'), 'vap').stream('liq', ('D', 'liquid'), ('T', 'feed')) \
        .stream('top', ('T', 'distillate'), 'spirit').stream('bottom', ('T', 'bottoms'), 'residue').units()
    next(m for m in plant['materials'] if m['id'] == 'raw')['pressure'] = {'text': '2', 'unit': 'bar'}
    return plant


@pytest.mark.parametrize('duty,given,distillate', [(150, {'distillate_purity': (60, 'percent')}, None), (250, {'distillate_flow': (.05, 'kg/s')}, .05)])
def test_a_drum_before_the_column(duty, given, distillate):
    made, seen, _ = column_plant.solve(drum(duty, given))
    assert set(made['start']['instances']) == {row['id'] for row in made['model']['flowsheet']['instances']}        # the drum too
    top = next(row for row in seen['streams'] if row['id'] == 'top')
    found = column_plant.compare(seen, stages=6, feed_stage=3, reflux=2., distillate=distillate or top['massFlow'], **column_plant.fed_by(seen, 'liq'))
    assert column_plant.agrees(found), found
    assert not seen['notices'], seen['notices']         # a liquid at its boiling point is inside the tested range


def test_two_columns_in_series():
    """The bottoms of the first feed the second. A stream is called as an inner one of the first number, which is then not used."""
    plant = column_plant.fed(.1).equipment('T', 'distillation_column', 'T-101', stages=(4, '1'), feed_stage=(2, '1'), reflux_ratio=(2, '1'), distillate_flow=(.06, 'kg/s')) \
        .equipment('U', 'distillation_column', 'T-102', stages=(3, '1'), feed_stage=(1, '1'), reflux_ratio=(1, '1'), distillate_flow=(.04, 'kg/s')) \
        .stream('feed', 'raw', ('T', 'feed')).stream('column-1-reflux', ('T', 'bottoms'), ('U', 'feed')).stream('top', ('T', 'distillate'), 'spirit') \
        .stream('top2', ('U', 'distillate'), 'weak').stream('bottom2', ('U', 'bottoms'), 'residue').units()
    made, seen, _ = column_plant.solve(plant)
    assert {row['id'].split('-')[1] for row in made['model']['flowsheet']['instances']} == {'2', '3'}
    found = column_plant.compare(seen, **{**CASE, 'z': .1, 'reflux': 2.}, distillate=.06, bottom='column-1-reflux')
    assert column_plant.agrees(found), found
    found = column_plant.compare(seen, stages=3, feed_stage=1, reflux=1., distillate=.04, block='U', top='top2', bottom='bottom2', **column_plant.fed_by(seen, 'column-1-reflux'))
    assert column_plant.agrees(found) and not seen['notices'], (found, seen['notices'])


@pytest.mark.parametrize('T,P', [(372., 3e5), (300., 5e5)])
def test_the_feed_keeps_its_own_pressure(T, P):
    case = dict(z=.08, stages=4, feed_stage=2, reflux=2., flow=.5, T=T)
    _, seen, _ = column_plant.solve(column_plant.column(**case, P=P, distillate_flow=(.06, 'kg/s')))
    found = column_plant.compare(seen, **case, P=P, distillate=.06)
    assert found['temperature'] < 1e-7 and max(found[k] for k in ('liquid', 'vapour', 'flows')) < 1e-8 and found['heat'] < 1e-7, found


ENRICHED, DILUTED = (.08, 4, 2, 1.5, 'distillate', .5), (.4, 4, 2, 1.5, 'bottoms', .6)


@pytest.mark.parametrize('case,purity', [(ENRICHED, .61), (ENRICHED, .63), (DILUTED, .67), (DILUTED, .68)])
def test_a_purity_inside_a_recycle(case, purity):
    """The fresh feed alone allows 60.7 % in the first plant: what comes back is richer. Review of 81de1b4e."""
    made, seen, _ = column_plant.solve(column_plant.recycled(*case, distillate_purity=(purity, '1')))
    assert not [row for row in made['findings'] if row['code'] == 'two_solutions']
    top = next(row for row in seen['streams'] if row['id'] == 'top')
    assert abs(next(s['moleFraction'] for s in top['substances'] if s['substance'] == 'ethanol') - purity) < 1e-7
    other = column_plant.closed_reference(*case, distillate=top['massFlow'])
    own = next(row for row in seen['equipment'] if row['block'] == 'T')['column']
    assert abs(other['xD'] - purity) < 1e-7 and abs(own['reboilerHeat'] / other['reboiler'] - 1) < 1e-6
    # The one with more distillate: a little more gives less purity.
    assert column_plant.closed_reference(*case, distillate=1.02 * top['massFlow'])['xD'] < purity


def test_the_best_purity_inside_a_recycle():
    asked = lambda part: column_plant.recycled(*ENRICHED, distillate_purity=(part, '1'))
    texts = [refused(asked(part), 'purity_not_reached', 'conditions.distillate_purity') for part in (.64, .7)]
    assert texts[0] == texts[1] and 'what comes back to it' in texts[0]         # the maximum does not move with what is asked
    said = float(re.search(r'at most ([0-9.]+) %', texts[0])[1]) / 100
    best = max(column_plant.closed_reference(*ENRICHED, distillate=d)['xD'] for d in (.11, .12, .125, .13, .135, .14, .15))
    assert 0 <= best - said < 1.1e-3 and not column_plant.refusals(asked(said))
    # When no maximum was found, none is said.
    text = refused(column_plant.recycled(*DILUTED, distillate_purity=(.75, '1')), 'purity_not_reached', 'conditions.distillate_purity')
    assert 'at most' not in text and 'whatever' not in text and 'distillate flow rate' in text


def test_a_refused_purity_is_kept(monkeypatch):
    from backend import stage_column
    plants_ = column(given={'distillate_purity': (85, 'percent')}), column_plant.recycled(*ENRICHED, distillate_purity=(.7, '1'))
    before = [column_plant.refusals(plant) for plant in plants_]
    monkeypatch.setattr(stage_column, 'with_purity', lambda *a, **k: pytest.fail('searched again'))
    monkeypatch.setattr(stage_column, 'distillate_for', lambda *a, **k: pytest.fail('searched again'))
    assert [column_plant.refusals(plant) for plant in plants_] == before


def test_a_distillate_equal_to_the_feed():
    for flow in (.3, .5, .7):
        assert 'smaller than that' in refused(column(flow=flow, given={'distillate_flow': (flow, 'kg/s')}), 'column_not_possible', 'conditions.distillate_flow')


def test_one_cause_has_one_message():
    rows = column_plant.refusals(column(flow=1., reflux=20., given={'distillate_flow': (.15, 'kg/s')}))
    assert [row['code'] for row in rows] == ['out_of_range'] and 'The heat duty of the reboiler' in rows[0]['message'], rows
    # Almost all the feed distilled: the distillate has little ethanol, and that is what is said.
    rows = column_plant.refusals(column(flow=.1, stages=10, feed_stage=6, given={'distillate_flow': (.09, 'kg/s')}))
    assert [row['code'] for row in rows] == ['out_of_range'] and 'temperature of the reflux' in rows[0]['message'], rows


@pytest.fixture
def forgetful(monkeypatch):
    """The Engine as it is, except that the states from which the package continues are lost after a solution: the first `times` ones.
    `lose.lost` is true from a loss to the next solution."""
    from core.compilador.indexed_steady import IndexedSteadySystem
    solve = IndexedSteadySystem.solve

    def lose(times):
        left = [times]

        def solved(self, **options):
            lose.lost = False
            answer = solve(self, **options)
            if left[0] > 0:
                left[0] -= 1
                lose.lost = True
                for closure in (c for stage in self.dynamic.stages for c in stage.closures if not c.single):
                    closure.seed = None
                    closure.cache.clear()
            return answer
        monkeypatch.setattr(IndexedSteadySystem, 'solve', solved)
        return left
    lose.lost = False
    return lose


def test_a_vapour_read_in_two_parts_is_not_published(forgetful, monkeypatch):
    """The package divided the vapour of stage 17 in two equal phases when it was called without a previous state, and the Engine read the last one:
    0.2239 kg/s were published instead of 0.2913, without a notice. Review of 07725367. The package answers one vapour now, with the same amount, and
    the Engine joins two equal ones (51f58525), so the division is made here to keep both defences under test."""
    from core.compilador import derived_closure
    from core.modelo.flowsheet import FlowsheetError
    plant = column_plant.column(**LONG, distillate_purity=(82, 'percent'))

    def right():
        _, seen, _ = column_plant.solve(plant)
        top = next(row['massFlow'] for row in seen['streams'] if row['id'] == 'top')
        assert column_plant.agrees(column_plant.compare(seen, **LONG, distillate=top))
    close, divided = derived_closure.bridge.close_state, []

    def dividing(*given, seed=None, **options):
        state = close(*given, seed=seed, **options)
        vapour = next((p for p in state.phases if p.kind == 'vapor'), None)
        if not forgetful.lost or seed is not None or vapour is None or not 3e-5 < vapour.x[0] < 1e-4:       # only the vapour of stage 17
            return state
        divided.append(vapour.amount)
        parts = [dataclasses.replace(vapour, id=vapour.id + mark, amount=share * vapour.amount, beta=share * vapour.beta) for mark, share in (('', .23), ('-2', .77))]
        return dataclasses.replace(state, phases=(*parts, *(p for p in state.phases if p is not vapour)))
    monkeypatch.setattr(derived_closure.bridge, 'close_state', dividing)
    forgetful(9)                    # lost always: the parts are joined, and the result is right
    right()
    assert divided
    # The reading of before: both parts stay in the state and only the last one counts. A second solution and the balances are the other defences.
    monkeypatch.setattr(derived_closure, '_one_piece', lambda state, pieces: dataclasses.replace(
        state, phases=tuple(dataclasses.replace(p, amount=0., beta=0.) if p in pieces[:-1] else p for p in state.phases)))
    left = forgetful(1)             # lost once: it is solved again from the solution, and published right
    right()
    assert left == [0]
    forgetful(9)                    # lost always: refused, with its stage
    with pytest.raises(FlowsheetError, match='balance of .* so the result is not shown') as caught:
        column_plant.solve(plant)
    assert caught.value.diagnostics[0]['code'] == 'plant_balance_not_closed' and caught.value.diagnostics[0]['instanceId'] in ('column-1-stage-16', 'column-1-stage-17')


LONG = dict(z=.1, stages=20, feed_stage=12, reflux=4., flow=.5, T=330.)


def test_an_almost_pure_bottoms_is_solved():
    """8e-9 of ethanol in moles leaves below, and the package alone gives the vapour of one stage as two phases. 80 and 82 % failed."""
    made, seen, _ = column_plant.solve(column_plant.column(**LONG, distillate_purity=(80, 'percent')))
    top = next(row['massFlow'] for row in seen['streams'] if row['id'] == 'top')
    found = column_plant.compare(seen, **LONG, distillate=top)
    assert column_plant.agrees(found) and abs(found['reference']['distillatePurity'] - .8) < 1e-7, found
    below = next(row['column']['stages'][-1]['liquid']['substances'] for row in seen['equipment'] if row['block'] == 'T')
    own = next(row['moleFraction'] for row in below if row['substance'] == 'ethanol')
    assert 0 < own < 1e-7 and abs(own / found['reference']['bottomsPurity'] - 1) < 1e-3, (own, found['reference'])
    lowest = [row['data'] for row in made['model']['flowsheet']['instances'] if row['id'].endswith('stage-20')]
    assert lowest[0]['solve.A']['texto'] == '2.0'         # the large vessel


def test_a_bottoms_too_pure_is_refused_with_what_can_be_asked():
    asked = lambda **given: column_plant.column(**LONG, **given)
    text = refused(asked(distillate_purity=(60, 'percent')), 'bottoms_too_pure', 'conditions.distillate_purity')
    purity, flow = re.search(r'Ask for ([0-9.]+) %.* at most ([0-9.]+) kg/s', text).groups()
    assert not column_plant.refusals(asked(distillate_purity=(float(purity), 'percent')))
    assert not column_plant.refusals(asked(distillate_flow=(float(flow), 'kg/s')))
    assert refused(asked(distillate_purity=(float(purity) - .5, 'percent')), 'bottoms_too_pure', 'conditions.distillate_purity')
    text = refused(asked(distillate_flow=(1.02 * float(flow), 'kg/s')), 'bottoms_too_pure', 'conditions.distillate_flow')
    assert f'at most {flow}' in text


def test_an_advised_purity_is_one_that_is_accepted(monkeypatch):
    """Its largest purity, rounded up, is not reached: only the distillate is said."""
    case = dict(z=.3, stages=40, feed_stage=30, reflux=2., flow=.4, T=330.)
    text = refused(column_plant.column(**case, distillate_purity=(75, 'percent')), 'bottoms_too_pure', 'conditions.distillate_purity')
    assert 'Ask for' not in text and 'Ask, instead of a purity, for at most' in text, text
    flow = float(re.search(r'at most ([0-9.]+) kg/s', text)[1])
    assert not column_plant.refusals(column_plant.column(**case, distillate_flow=(flow, 'kg/s')))


def test_a_purity_beyond_the_units_in_a_recycle_says_which_value():
    text = refused(column_plant.recycled(.2, 4, 2, 6., 'distillate', .75, distillate_purity=(73.39, 'percent')), 'out_of_range', 'conditions.distillate_purity')
    assert 'With ' in text and 'heat duty of the reboiler would be' in text and 'to 2000 kW' in text, text


def test_bottoms_back_to_a_long_column():
    """With the default vapour in each stage the equations of this plant were too sensitive, although the start was already a solution."""
    case = .1, 12, 7, 2., 'bottoms', .5
    _, seen, _ = column_plant.solve(column_plant.recycled(*case, distillate_flow=(.1, 'kg/s')))
    other = column_plant.closed_reference(*case, distillate=.1)
    own = next(row for row in seen['equipment'] if row['block'] == 'T')['column']
    assert abs(own['reboilerHeat'] / other['reboiler'] - 1) < 1e-6


def two_columns(link, first, second):
    """A mixer, T-101 and T-102. 'inside': T-102 takes the distillate of T-101 and returns its bottoms. 'after': half of that distillate returns and T-102 takes the rest."""
    drawing = column_plant.fed(.08).equipment('M', 'mixer', 'M-101').equipment('T', 'distillation_column', 'T-101', reflux_ratio=(2. if link == 'inside' else 1.5, '1'),
                                                                              **dict(zip(('stages', 'feed_stage'), ((6, '1'), (3, '1')) if link == 'inside' else ((4, '1'), (2, '1')))), **first) \
        .equipment('U', 'distillation_column', 'T-102', stages=(5, '1'), feed_stage=(3, '1'), reflux_ratio=(2, '1'), **second) \
        .stream('feed', 'raw', ('M', 'inlet1')).stream('mix', ('M', 'outlet'), ('T', 'feed')).stream('b1', ('T', 'bottoms'), 'residue').stream('top2', ('U', 'distillate'), 'spirit')
    if link == 'inside':
        return drawing.stream('top', ('T', 'distillate'), ('U', 'feed')).stream('back', ('U', 'bottoms'), ('M', 'inlet2')).units()
    return (drawing.equipment('X', 'splitter', 'X-101', split_fraction=(.5, '1')).stream('top', ('T', 'distillate'), ('X', 'inlet')).stream('back', ('X', 'outlet2'), ('M', 'inlet2'))
            .stream('on', ('X', 'outlet1'), ('U', 'feed')).stream('b2', ('U', 'bottoms'), 'weak')).units()


def test_a_purity_that_rises_as_far_as_the_units_go():
    """Two columns in one recycle: 70.4 % was refused, although 0.14 kg/s of distillate give it."""
    _, seen, _ = column_plant.solve(two_columns('inside', {'distillate_purity': (70.4, 'percent')}, {'distillate_flow': (.06, 'kg/s')}))
    top = next(row for row in seen['streams'] if row['id'] == 'top')
    assert abs(next(s['moleFraction'] for s in top['substances'] if s['substance'] == 'ethanol') - .704) < 1e-7 and .13 < top['massFlow'] < .15


def test_what_leaves_a_recycle_is_not_followed_in_its_search(monkeypatch):
    solved, design = [], plant_column.design
    monkeypatch.setattr(plant_column, 'design', lambda unit, data, *a: solved.append(data.get('column.stages')) or design(unit, data, *a))
    assert not column_plant.refusals(two_columns('after', {'distillate_purity': (61, 'percent')}, {'distillate_flow': (.06, 'kg/s')}))
    assert solved.count(5.) == 1 < solved.count(4.), solved


def test_a_failure_is_told_as_the_plant_is_drawn(monkeypatch):
    from fastapi.testclient import TestClient
    from backend import main
    from core.solvers.nonlinear import NonlinearError

    def fail(*_):
        raise ValueError('Newton iteration limit') from NonlinearError('nonlinear_iteration_limit', 'Newton iteration limit')
    monkeypatch.setattr(flowsheet_start, 'resolve', fail)
    made = plants.calculation(column())
    body = {'modelo': made['model'], 'flowsheetExecution': made['selection'], 'flowsheetStart': made['start']}
    said = lambda: TestClient(main.app).post('/modelo/resolver', json=body).json()['detail']['message']
    text = said()
    assert text.startswith('The column did not converge') and 'recycle' not in text and 'Newton iteration limit' in text
    assert plant_column.drawn_recycles({**made['model']['flowsheet'], 'recycles': [*made['model']['flowsheet']['recycles'], 'back']}) == ['back']
    # Equations that are too sensitive are not a recycle that is too large.
    ill = ValueError('cond')
    ill.__cause__ = NonlinearError('nonlinear_ill_conditioned', 'cond')
    monkeypatch.setattr(flowsheet_start, 'resolve', lambda *_: (_ for _ in ()).throw(ill))
    text = said()
    assert 'too sensitive' in text and 'smaller fraction' not in text and 'fewer stages' in text
