"""Replacing one recorded operation keeps the history, names what changes and can be undone (F4, reversible source edit).

The reference for every re-pinned signature is the same history typed again from its first operation, replayed cold.

    python -m pytest -q tests/test_source_edit.py
"""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from core.compilador import NoSoportado  # noqa: E402
from core.compilador.derived import DerivedSystem, resolve_system, source_signature  # noqa: E402
from core.mathematics import replay_prefix  # noqa: E402
from core.mathematics.preparation import preparation_policy  # noqa: E402
from core.mathematics.proofs import structure  # noqa: E402
from core.modelo import leer_modelo_comun, preparation_cache  # noqa: E402
from core.modelo.equation_workbench import build, edit, fundamental_report  # noqa: E402
from matter_lowering_inputs import matter_case  # noqa: E402

EMPTY = {'format': 'rage.equation-workbench', 'version': 1, 'operations': [], 'cursor': 0}
SOURCE = {'kind': 'literature', 'citation': 'Bridgeman and Aldrich (1964), NIST Chemistry WebBook',
          'url': 'https://webbook.nist.gov/cgi/cbook.cgi?ID=C7732185&Type=ANTOINE',
          'table': 'Antoine Equation Parameters', 'validRange': '273 to 303 K'}
CORRECTED = {**SOURCE, 'citation': 'Gubkov, Fermor and Smirnov (1964), NIST Chemistry WebBook', 'validRange': '293 to 343 K'}
OUT = ROOT / '.tmp' / 'source-edit'


class Draft:
    """Authoring through the public entry of the Model worksheet, on the unbound fundamental laws."""

    def __init__(self, definition=EMPTY):
        self.definition, self.report = copy.deepcopy(definition), None

    def act(self, kind, **fields):
        draft = {'format': 'rage.fundamental-equations', 'version': 3, 'modelId': 'source-edit', 'ports': [],
                 'materialJournal': {'origin': 'recorded', 'operations': []}, 'definition': copy.deepcopy(self.definition)}
        self.report = json.loads(json.dumps(fundamental_report(draft, {'kind': kind, **fields}), allow_nan=False))
        self.definition = self.report['definition']
        return self.report

    def add(self, **operation):
        return self.act('append', operation={'family': 'thermodynamics', **operation})

    def quantity(self, name):
        return next(q['id'] for q in self.report['quantities'] if q['name'] == name)


def antoine(source=SOURCE, lower='273', upper='303'):
    """7 quantities, 8 the temperature, 9 its range, 10 the relation, 11 to 13 its consequences and 14 an independent relation."""
    draft = Draft()
    for name, unit in [('p', 'Pa'), ('pref', 'Pa'), ('T', 'K'), ('A', '1'), ('B', 'K'), ('C', 'K'), ('Tw', 'K')]:
        draft.add(kind='declare_symbol', name=name, unit=unit)
    draft.add(kind='declare_relation', left='T', right='Tw', reason='The correlation temperature is the water temperature')
    draft.add(**interval(draft, lower, upper))
    draft.add(**relation(source))
    draft.add(kind='multiply', sources=['operation.10'], right='A')
    draft.add(kind='substitute', sources=['operation.10'], relation='operation.8', symbol=draft.quantity('T'))
    draft.add(kind='expand', sources=['operation.12'])
    draft.add(kind='declare_relation', left='A', right='5', reason='Independent of the vapour pressure')
    return draft


def interval(draft, lower, upper):
    return {'kind': 'declare_domain', 'family': 'thermodynamics', 'sources': ['operation.8'], 'symbol': draft.quantity('T'),
            'domain': 'interval', 'lower': lower, 'upper': upper, 'lowerOpen': False, 'upperOpen': False,
            'endpointUnit': 'K', 'reason': 'Published range'}


def relation(source, right='pref*exp(log(10)*(A-B/(T+C)))'):
    return {'kind': 'declare_relation', 'family': 'thermodynamics', 'left': 'p', 'right': right,
            'reason': 'Empirical vapour pressure', 'relationKind': 'constitutive', 'source': source, 'domains': ['operation.9']}


@pytest.fixture(scope='module')
def recorded():
    return antoine()


@pytest.fixture
def draft(recorded):
    copied = Draft(recorded.definition)
    copied.report = recorded.report
    return copied


def statuses(report):
    return {row['operation']: row['status'] for row in report['sourceEdit']['rows']}


def operations(definition):
    return json.dumps(definition['operations'])


def publish(name, value):
    """Inputs of frontend/verificar_source_edit.mjs."""
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f'{name}.json').write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')


def test_a_preview_names_each_later_operation_and_saves_nothing(draft):
    stored = copy.deepcopy(draft.definition)
    report = draft.act('preview_replace', position=10, operation=relation(CORRECTED), reason='Coefficients of the wider range')
    assert report['definition'] == stored and report['sourceEdit']['recordable'] and not report['sourceEdit']['recorded']
    assert statuses(report) == {10: 'edited', 11: 'changed', 12: 'changed', 13: 'changed', 14: 'unchanged'}
    for row in report['sourceEdit']['rows'][:4]:
        # The equation is the same; the source it depends on is not.
        assert row['before']['latex'] == row['after']['latex']
        assert any('Bridgeman' in c for c in row['before']['conditions']) and any('Gubkov' in c for c in row['after']['conditions'])
    publish('preview', report)


def test_the_edited_history_equals_the_one_typed_again(draft):
    """The corrected source and a narrower range, in two edits, against a new history replayed without any reuse."""
    before = copy.deepcopy(draft.definition)
    draft.act('replace', position=10, operation=relation(CORRECTED), reason='Corrected source')
    report = draft.act('replace', position=9, operation=interval(draft, '293', '303'), reason='Common range of both fits')
    publish('recorded', report)
    assert statuses(report) == {9: 'edited', 10: 'changed', 11: 'changed', 12: 'changed', 13: 'changed', 14: 'unchanged'}
    with preparation_policy(cached=False):
        typed = antoine(CORRECTED, '293', '303')
    assert draft.definition['operations'] == typed.definition['operations'] and draft.definition['cursor'] == typed.definition['cursor']
    assert report['equations'] == typed.report['equations'] and report['quantities'] == typed.report['quantities']
    assert [e['operation'] for e in draft.definition['edits']['entries']] == [10, 9]
    # Undo restores the earlier operations byte for byte, one edit at a time; redo restores the edited ones.
    edited = copy.deepcopy(draft.definition)
    draft.act('undo_replace')
    undone = draft.act('undo_replace')
    publish('undone', undone)
    assert operations(draft.definition) == operations(before) and draft.definition['cursor'] == before['cursor']
    draft.act('redo_replace')
    draft.act('redo_replace')
    assert json.dumps(draft.definition) == json.dumps(edited)


def test_replacing_an_operation_by_itself_changes_nothing(draft):
    before = copy.deepcopy(draft.definition)
    for position in (3, 9, 10, 12):
        report = draft.act('replace', position=position, operation=before['operations'][position-1], reason='No change')
        assert set(statuses(report).values()) == {'unchanged'} and draft.definition == before


def test_one_failing_consequence_rejects_the_whole_edit(draft):
    before = copy.deepcopy(draft.definition)
    without_temperature = relation(CORRECTED, 'pref*exp(log(10)*A)')
    del without_temperature['domains']
    report = draft.act('preview_replace', position=10, operation=without_temperature, reason='No temperature')
    assert not report['sourceEdit']['recordable']
    # 12 substitutes the temperature, 13 reads 12; 11 and 14 do not need it.
    assert statuses(report) == {10: 'edited', 11: 'changed', 12: 'failing', 13: 'failing', 14: 'unchanged'}
    publish('failing', report)
    with pytest.raises(ValueError, match=r'operation\.12: This operation fails after the edit of operation 10, so nothing was changed'):
        draft.act('replace', position=10, operation=without_temperature, reason='No temperature')
    assert draft.definition == before


@pytest.mark.parametrize('position, operation, message', [
    (10, {**relation(CORRECTED), 'left': 'T'}, 'incompatible dimensions'),
    (10, {**relation(CORRECTED), 'family': 'matter'}, 'stays in its equation family'),
    (10, {'kind': 'declare_relation', 'family': 'thermodynamics', 'left': 'A', 'right': '5', 'reason': 'Repeated'}, r'already recorded as operation\.14'),
    (10, relation(CORRECTED, '(1+A)^20000*pref'), 'operation.10'),
    (8, {'kind': 'declare_relation', 'family': 'thermodynamics', 'left': 'T', 'right': 'T', 'reason': 'Identity'}, 'is an identity'),
    (1, {'kind': 'declare_symbol', 'family': 'thermodynamics', 'name': 'pi', 'unit': 'Pa'}, 'reserved'),
    (15, relation(CORRECTED), 'Select an applied operation'), (0, relation(CORRECTED), 'Select an applied operation')])
def test_an_invalid_replacement_is_rejected(draft, position, operation, message):
    before = copy.deepcopy(draft.definition)
    with pytest.raises(ValueError, match=message):
        draft.act('replace', position=position, operation=operation, reason='Invalid')
    assert draft.definition == before


def test_a_history_changed_elsewhere_is_still_rejected(draft):
    """The re-pinning covers the consequences of the edited operation, never an earlier or a later alteration."""
    for position, field, value in [(8, 'reason', 'Altered'), (9, 'upper', '302'), (12, 'sourceSignatures', {'operation.10': '0'*64, 'operation.8': '0'*64})]:
        tampered = Draft(draft.definition)
        tampered.definition['operations'][position-1][field] = value
        with pytest.raises(ValueError, match='changed behind the same ID'):
            tampered.act('replace', position=11 if position < 11 else 10,
                         operation=draft.definition['operations'][10 if position < 11 else 9], reason='Must not repair another change')


def test_a_renamed_unit_reaches_operations_that_sign_no_input(draft):
    """A declared relation signs only its domains, yet a new unit of its symbol changes what it states."""
    report = draft.act('preview_replace', position=4, operation={'kind': 'declare_symbol', 'family': 'thermodynamics', 'name': 'A', 'unit': 'K'}, reason='Wrong unit')
    assert statuses(report)[10] == 'failing' and statuses(report)[14] == 'failing' and statuses(report)[5] == 'unchanged'
    report = draft.act('replace', position=2, operation={'kind': 'declare_symbol', 'family': 'thermodynamics', 'name': 'pref', 'unit': 'kPa'}, reason='Reference in kPa')
    assert statuses(report) == {2: 'edited', **{n: 'unchanged' for n in (3, 4, 5, 6, 7, 8, 9, 14)}, **{n: 'changed' for n in (10, 11, 12, 13)}}


def test_edits_and_the_ordinary_history_do_not_overwrite_each_other(draft):
    draft.act('undo')   # Operation 14 waits for redo; it stays in the edited history.
    draft.act('replace', position=10, operation=relation(CORRECTED), reason='Corrected source')
    assert draft.definition['cursor'] == 13 and len(draft.definition['operations']) == 14
    draft.act('append', operation={'kind': 'factor', 'family': 'thermodynamics', 'sources': ['operation.10']})
    with pytest.raises(ValueError, match='recorded after this edit first, or edit operation 10 again'):
        draft.act('undo_replace')
    draft.act('undo')
    # The newer branch of operation 14 is still kept for redo: the message names it, and following its advice works.
    with pytest.raises(ValueError, match=r'Operation 14 is not applied: it was undone and is only kept for Redo.*it becomes operation 14'):
        draft.act('undo_replace')
    draft.act('append', operation={'kind': 'declare_relation', 'family': 'thermodynamics', 'left': 'A', 'right': '6', 'reason': 'Independent'})
    draft.act('undo_replace')
    assert 'Bridgeman' in draft.definition['operations'][9]['source']['citation'] and draft.definition['operations'][13]['right'] == '6'
    draft.act('append', operation={'kind': 'declare_symbol', 'family': 'thermodynamics', 'name': 'other', 'unit': 'K'})
    assert 'edits' not in draft.definition   # A new branch leaves nothing to redo.
    with pytest.raises(ValueError, match='no edit to redo'):
        draft.act('redo_replace')


def test_an_undone_operation_is_marked_and_named_when_it_blocks_an_edit(draft):
    draft.act('undo')
    draft.act('undo')   # 13 reads 12, which substitutes the temperature; both 13 and 14 are now undone
    without_temperature = relation(CORRECTED, 'pref*exp(log(10)*A)')
    del without_temperature['domains']
    report = draft.act('preview_replace', position=10, operation=without_temperature, reason='No temperature')
    rows = {row['operation']: row for row in report['sourceEdit']['rows']}
    assert {n for n, row in rows.items() if row.get('undone')} == {13, 14}
    assert 'Operation 13 is not applied: it was undone' in rows[13]['message'] and 'undone' not in rows[12]['message']
    publish('undone-rows', report)
    draft.act('undo')
    with pytest.raises(ValueError, match=r'operation\.12: .*Operation 12 is not applied.*it becomes operation 12'):
        draft.act('replace', position=10, operation=without_temperature, reason='No temperature')
    draft.act('append', operation={'kind': 'declare_relation', 'family': 'thermodynamics', 'left': 'A', 'right': '5', 'reason': 'Independent'})
    draft.act('replace', position=10, operation=without_temperature, reason='No temperature')
    assert len(draft.definition['operations']) == 12


@pytest.mark.parametrize('position, operation', [
    (2, {'kind': 'declare_symbol', 'family': 'thermodynamics', 'name': 'pref', 'unit': 'bar'}),
    (11, {'kind': 'multiply', 'family': 'thermodynamics', 'sources': ['operation.10'], 'right': '2*A'}),
    (14, {'kind': 'declare_relation', 'family': 'thermodynamics', 'left': 'A', 'right': '6', 'reason': 'Independent'})])
def test_every_kind_of_edit_equals_its_cold_preparation(draft, position, operation):
    report = draft.act('replace', position=position, operation=operation, reason='Another value')
    with preparation_policy(cached=False):
        cold = Draft(copy.deepcopy(draft.definition)).act('redo')
    assert report['equations'] == cold['equations'] and report['quantities'] == cold['quantities']


def test_an_unsigned_consequence_is_replayed_but_not_certified(draft):
    del draft.definition['operations'][12]['sourceSignatures']
    draft.act('replace', position=10, operation=relation(CORRECTED), reason='Corrected source')
    assert 'sourceSignatures' not in draft.definition['operations'][12] and draft.report['findings']


def test_the_record_is_additive_and_strictly_read(draft):
    from core.modelo.equation_workbench import read_definition
    read_definition(draft.definition)
    draft.act('replace', position=10, operation=relation(CORRECTED), reason='Corrected source')
    good = draft.definition
    read_definition(good)
    def broken(change):
        value = copy.deepcopy(good)
        change(value['edits'])
        with pytest.raises(ValueError):
            read_definition(value)
    broken(lambda e: e.update(cursor=2))
    broken(lambda e: e.update(entries=[]))
    broken(lambda e: e['entries'][0].pop('reason'))
    broken(lambda e: e['entries'][0].update(operation=9))
    broken(lambda e: e['entries'][0]['changes'][0]['after'].update(kind='formula'))
    broken(lambda e: e['entries'][0]['changes'][1].update(operation=10))


@pytest.fixture(scope='module')
def dilution():
    return matter_case('dilution')


def expansion(model, right):
    """(position, edited operation) of the prescribed volume of the dilution case."""
    history = model['motores']['equationWorkbench']['operations']
    position = next(n for n, op in enumerate(history, 1) if op.get('reason') == 'Prescribed expanding control volume')
    operation = {k: v for k, v in history[position-1].items() if k != 'sourceSignatures'}
    return position, {**operation, 'right': right(operation['right'])}


def test_a_saved_selection_becomes_outdated_and_the_new_law_is_solved(dilution):
    """V = V0 + r t becomes V = V0 + 2 r t: rho = (6 + 0.3 t)/(2 + 0.4 t). An undone edit restores the earlier selection."""
    model = copy.deepcopy(dilution)
    [state] = model['motores']['derivedExecution']['states']
    def final(m):
        return next(row for row in resolve_system(DerivedSystem(copy.deepcopy(m)))['series'] if state['quantityId'] in row['id'])['valores'][-1]
    first = final(model)
    position, operation = expansion(model, lambda right: right.replace('expansionRate*', '2*expansionRate*'))
    signature = source_signature(model)
    model['motores']['equationWorkbench'] = edit(model, {'kind': 'replace', 'position': position, 'operation': operation, 'reason': 'Faster expansion'})['definition']
    leer_modelo_comun(model)
    with pytest.raises(NoSoportado) as caught:
        DerivedSystem(copy.deepcopy(model))
    assert caught.value.diagnostics[0]['code'] == 'stale_formulation'
    undone = copy.deepcopy(model)
    undone['motores']['equationWorkbench'] = edit(undone, {'kind': 'undo_replace'})['definition']
    assert source_signature(undone) == signature and final(undone) == first
    model['motores']['derivedExecution']['sourceSignature'] = source_signature(model)
    assert model['motores']['derivedExecution']['sourceSignature'] != signature
    assert first == pytest.approx(7.5/3, rel=1e-6) and final(model) == pytest.approx(7.5/4, rel=1e-6)


def test_kept_replays_never_answer_for_an_edited_source(dilution):
    """Warm memory, edited source: the same graph as a cold preparation, in both directions."""
    def graph(result):
        return [(key, structure(node.equation), result.graph.conditions_for(key)) for key, node in result.graph.nodes.items()], result.definition
    warm = copy.deepcopy(dilution)
    build(warm)
    position, operation = expansion(warm, lambda right: right.replace('expansionRate*', '3*expansionRate*'))
    warm['motores']['equationWorkbench'] = edit(warm, {'kind': 'replace', 'position': position, 'operation': operation, 'reason': 'Edited'})['definition']
    kept = graph(build(warm))
    assert 'edits' not in kept[1]
    with preparation_policy(cached=False):
        assert graph(build(warm)) == kept
    preparation_cache.clear(); replay_prefix.clear()
    assert graph(build(warm)) == kept
    plain = copy.deepcopy(warm)
    del plain['motores']['equationWorkbench']['edits']
    assert source_signature(plain) == source_signature(warm)
    warm['motores']['equationWorkbench'] = edit(warm, {'kind': 'undo_replace'})['definition']
    assert graph(build(warm)) == graph(build(dilution)) != kept
