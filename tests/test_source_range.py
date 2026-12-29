"""An optional numeric range in the source of a relation, compared with the recorded domains (F4 finding RE-2).

    python -m pytest -q tests/test_source_range.py
"""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from core.mathematics.contract import read_definition  # noqa: E402
from core.mathematics.errors import MathematicsError  # noqa: E402
from test_source_edit import SOURCE, Draft, antoine, interval, relation  # noqa: E402

OUT = ROOT / '.tmp' / 'source-range'


@pytest.fixture(scope='module')
def recorded():
    return antoine()


@pytest.fixture
def draft(recorded):
    copied = Draft(recorded.definition)
    copied.report = recorded.report
    return copied


def ranged(draft, lower='273', upper='303', unit='K', name='T'):
    return {**SOURCE, 'ranges': [{'symbol': draft.quantity(name), 'lower': lower, 'upper': upper, 'unit': unit}]}


def notices(report):
    return [row['message'] for row in report['findings'] if row['ownerId'] == 'operation.10']


def record(draft, source):
    return draft.act('replace', position=10, operation=relation(source), reason='Numeric range of the source')


def publish(name, value):
    """Inputs of frontend/verificar_source_range.mjs."""
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f'{name}.json').write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')


def test_a_source_without_numbers_gives_a_notice(draft):
    [message] = notices(draft.report)
    assert 'recorded only as text (273 to 303 K)' in message
    publish('text', draft.report)


def test_a_range_kept_by_the_recorded_domain_gives_no_notice(draft):
    report = record(draft, ranged(draft))
    assert notices(report) == [] and report['definition']['operations'][9]['source']['ranges'][0]['upper'] == '303'
    publish('kept', report)


@pytest.mark.parametrize('lower, upper, unit, kept', [
    ('273', '302', 'K', False), ('274', '303', 'K', False), ('200', '400', 'K', True),
    ('273000', '303000', 'mK', True), ('273000', '302999', 'mK', False)])
def test_the_recorded_domain_is_compared_in_si(draft, lower, upper, unit, kept):
    found = notices(record(draft, ranged(draft, lower, upper, unit)))
    assert (found == []) is kept
    if not kept:
        assert 'also admit values outside that range' in found[0] and f'from {lower} to {upper} {unit}' in found[0]


def test_a_quantity_without_a_recorded_domain_is_named(draft):
    report = record(draft, ranged(draft, '1', '2', 'Pa', 'p'))
    [message] = notices(report)
    assert 'no limit on this quantity is recorded' in message
    publish('missing', report)


def test_a_narrower_domain_recorded_later_clears_the_notice(draft):
    assert notices(record(draft, ranged(draft, '280', '300')))
    assert notices(draft.add(**interval(draft, '280', '300'))) == []


def test_undoing_the_range_restores_the_notice(draft):
    before = copy.deepcopy(draft.definition['operations'])
    record(draft, ranged(draft))
    report = draft.act('undo_replace')
    assert len(notices(report)) == 1 and draft.definition['operations'] == before


@pytest.mark.parametrize('change, message', [
    ({'symbol': 'absent'}, 'must occur in the relation'), ({'unit': 'Pa'}, 'does not measure its quantity'),
    ({'unit': 'nounit'}, 'is not recognized'), ({'unit': '°C'}, 'absolute unit'), ({'lower': '303', 'upper': '273'}, 'smaller than'),
    ({'lower': 'low'}, 'finite exact numeric')])
def test_an_unusable_range_is_rejected_and_nothing_is_saved(draft, change, message):
    stored = copy.deepcopy(draft.definition)
    source = ranged(draft)
    source['ranges'][0].update(change)
    with pytest.raises(MathematicsError, match=message):
        record(draft, source)
    assert draft.definition == stored


def test_a_quantity_outside_the_relation_is_rejected(draft):
    with pytest.raises(MathematicsError, match='must occur in the relation'):
        record(draft, ranged(draft, name='Tw'))


def test_the_reader_admits_only_the_exact_shape(draft):
    definition = record(draft, ranged(draft))['definition']
    read_definition(definition)
    row = definition['operations'][9]['source']['ranges'][0]
    for ranges in ([], {}, [row, row], [{**row, 'extra': '1'}], [{k: v for k, v in row.items() if k != 'unit'}], [{**row, 'lower': 273}], [row]*9):
        altered = copy.deepcopy(definition)
        altered['operations'][9]['source']['ranges'] = ranges
        with pytest.raises(MathematicsError, match='source field: ranges'):
            read_definition(altered)
