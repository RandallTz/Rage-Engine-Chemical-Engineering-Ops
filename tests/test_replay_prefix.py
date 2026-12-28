"""Prefix reuse must be indistinguishable from the full replay (F9, authoring speed).

Every workbench history stored in the repository is replayed twice: in full from its source with reuse
disabled, and one operation at a time with reuse. Graphs, identities, hashes, receipts and reports must be
identical, and an edit of any earlier operation or of the source must be rejected exactly as in a full replay.
"""
import copy
import json
import sys
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

import pytest
import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core.mathematics import replay_prefix  # noqa: E402
from core.mathematics.dimensions import known_unit  # noqa: E402
from core.mathematics.graph import EquationGraph  # noqa: E402
from core.mathematics.preparation import preparation_policy  # noqa: E402
from core.mathematics.provenance import equation_signature  # noqa: E402
from core.mathematics.session import edit_history, replay_operations  # noqa: E402
from core.modelo import equation_workbench as workbench, preparation_cache  # noqa: E402

SOURCES = ('docs/ejemplos/**/*.json', 'tests/reference_data/*.json', 'frontend/testing/**/*.ts')
EMPTY = {'format': 'rage.equation-workbench', 'version': 1, 'operations': [], 'cursor': 0}


def _document(path):
    text = path.read_text(encoding='utf-8')
    if '"rage.equation-workbench"' not in text:
        return None
    if path.suffix == '.json':
        return json.loads(text)
    start = text.index('{', text.index('= '))
    return json.JSONDecoder().raw_decode(text[start:])[0]


def _histories(value):
    if isinstance(value, dict):
        engines = value.get('motores')
        if isinstance(engines, dict) and (engines.get('equationWorkbench') or {}).get('operations'):
            yield value
        for item in value.values():
            yield from _histories(item)
    elif isinstance(value, list):
        for item in value:
            yield from _histories(item)


@lru_cache(maxsize=1)
def stored():
    """Every distinct stored model with a recorded history, keyed by the file that first holds it."""
    found, seen = {}, set()
    for pattern in SOURCES:
        for path in sorted(ROOT.glob(pattern)):
            document = _document(path)
            for index, model in enumerate(_histories(document) if document is not None else ()):
                content = json.dumps(model, sort_keys=True)
                if content not in seen:
                    seen.add(content)
                    found[f'{path.relative_to(ROOT).as_posix()}#{index}'] = model
    return found


def test_the_inventory_covers_every_stored_history():
    files = {name.split('#')[0] for name in stored()}
    assert {'docs/ejemplos/demo-0.1/batch-reactor.rage-model.json', 'docs/ejemplos/demo-0.1/flash-drum.rage-model.json',
            'docs/ejemplos/demo-0.2/column.index-set.json', 'docs/ejemplos/demo-0.2/continuous-reactor.rage-model.json',
            'docs/ejemplos/demo-0.2/flash-drum.rage-model.json', 'docs/ejemplos/demo-0.2/jacketed-reactor.rage-model.json',
            'docs/ejemplos/demo-0.3/controlled-reactor.rage-model.json', 'tests/reference_data/m1-a.json',
            'tests/reference_data/m1-b.json', 'tests/reference_data/m1-c.json'} <= files


def fingerprint(result):
    """Everything a consumer can read, in order: expressions as exact text, never as a comparison."""
    graph = result.graph
    return json.dumps({
        'nodes': [[key, sp.srepr(n.equation), n.title, n.rule, n.inputs, n.assumptions, n.family, n.kind, n.dependent,
                   [[sp.srepr(e), a] for e, a in n.branches], [sp.srepr(p) for p in n.predicates], n.source]
                  for key, n in graph.nodes.items()],
        'names': [[sp.srepr(k) if isinstance(k, sp.Basic) else repr(k), v] for k, v in graph.names.items()],
        'domains': [[k, repr(v), sp.srepr(v.quantity)] for k, v in graph.domains.items()],
        'spatial': [[k, repr(v)] for k, v in graph.spatial_domains.items()],
        'selected': result.selected, 'owners': list(result.owners.items()),
        'units': [[sp.srepr(k), v] for k, v in result.units.items()],
        'definition': result.definition, 'lowering': result.requires_lowering,
        'introduced': [[k, sp.srepr(v)] for k, v in result.introduced.items()],
        'receipts': [[r.operation_id, list(r.input_signatures.items()), list(r.calculated_input_signatures.items()), r.signature_status,
                      [[k, sp.srepr(e)] for k, e in r.before], [[k, sp.srepr(e)] for k, e in r.after], r.conditions,
                      [[sp.srepr(q), u] for q, u in r.declared_quantities], [[sp.srepr(e), a] for e, a in r.branches],
                      [sp.srepr(p) for p in r.validity_predicates]] for r in result.receipts],
        'signatures': {key: equation_signature(graph, key, result.units, workbench._known_unit) for key in result.selected},
    }, ensure_ascii=False)


class Replay:
    def __init__(self, model):
        self.source = workbench._source_graph(model)
        self.definition = model['motores']['equationWorkbench']

    def __call__(self, definition):
        return replay_operations(*self.source, definition, require_same_family=True, unit_resolver=workbench._known_unit)

    def cold(self, definition):
        with preparation_policy(cached=False):
            return self(definition)

    def at(self, cursor):
        return {**copy.deepcopy(self.definition), 'cursor': cursor}


def outcome(call, definition):
    try:
        return fingerprint(call(definition))
    except ValueError as error:
        return type(error).__name__, str(error), getattr(error, 'code', None), getattr(error, 'location', None)


@pytest.mark.parametrize('name', stored())
def test_incremental_replay_equals_the_full_replay(name):
    """One operation at a time against one replay from the source; receipts compare every intermediate step."""
    model = copy.deepcopy(stored()[name])
    replay = Replay(model)
    total = replay.definition['cursor']
    reference = fingerprint(replay.cold(replay.definition))
    replay_prefix.clear()
    for cursor in range(1, total + 1):
        result = replay(replay.at(cursor))
    assert fingerprint(result) == reference
    assert fingerprint(replay(replay.definition)) == reference, 'a complete reuse returns the same result'
    assert replay_prefix.evidence()['replayedOperations'] == total, 'each operation runs exactly once'


@pytest.mark.parametrize('name', ['tests/reference_data/m1-a.json#0', 'docs/ejemplos/demo-0.1/flash-drum.rage-model.json#0'])
def test_workspace_append_records_the_stored_history_and_report(name):
    """The Model workspace path: the last appends reproduce the pinned signatures and the published report."""
    model = copy.deepcopy(stored()[name])
    definition = model['motores']['equationWorkbench']
    replay_prefix.clear(); preparation_cache.clear()
    start = definition['cursor'] - 4
    working = copy.deepcopy(model)
    working['motores']['equationWorkbench'] = {**definition, 'operations': definition['operations'][:start], 'cursor': start}
    for operation in definition['operations'][start:]:
        unsigned = {k: v for k, v in operation.items() if k != 'sourceSignatures'}
        report = workbench.edit(working, {'kind': 'append', 'operation': unsigned})
        working['motores']['equationWorkbench'] = report['definition']
    assert working['motores']['equationWorkbench'] == definition
    assert replay_prefix.evidence()['hits'] > 0
    # The stored file orders the keys of an operation differently, so the full replay reads the appended model.
    with preparation_policy(cached=False):
        reference = workbench.describe(working)
    assert json.dumps(report, ensure_ascii=False) == json.dumps(reference, ensure_ascii=False)


def _tampers(operations, index):
    """Edits of one earlier operation, each on its own copy."""
    signed = operations[index].get('sourceSignatures')
    if signed:
        for change in ('wrong', 'missing'):
            changed = copy.deepcopy(operations)
            key = next(iter(signed))
            if change == 'wrong':
                changed[index]['sourceSignatures'][key] = '0' * 64
            else:
                del changed[index]['sourceSignatures'][key]
            yield change + ' signature', changed
    for field, value in (('reason', 'Edited after recording'), ('right', '0'), ('unit', 'kg')):
        if field in operations[index]:
            changed = copy.deepcopy(operations)
            changed[index][field] = value
            yield field, changed
    yield 'removed', operations[:index] + operations[index + 1:]


@pytest.mark.parametrize('name', ['tests/reference_data/m1-a.json#0', 'tests/reference_data/m1-b.json#0', 'tests/reference_data/m1-c.json#0'])
def test_a_tampered_earlier_operation_has_the_outcome_of_the_full_replay(name):
    replay = Replay(copy.deepcopy(stored()[name]))
    total = replay.definition['cursor']
    operations = replay.definition['operations'][:total]
    replay_prefix.clear()
    accepted = replay(replay.definition)
    rejected = 0
    first_signed = next(i for i, op in enumerate(operations) if op.get('sourceSignatures'))
    for index in sorted({0, first_signed, total // 2, total - 2}):
        for label, changed in _tampers(operations, index):
            definition = {**replay.definition, 'operations': changed, 'cursor': len(changed)}
            replay_prefix.clear()
            replay(replay.definition)          # the untampered history is warm
            warm, cold = outcome(replay, definition), outcome(replay.cold, definition)
            assert warm == cold, f'operation {index + 1}: {label}'
            rejected += isinstance(warm, tuple)
            if label.endswith('signature'):
                expected = 'changed behind the same ID' if label.startswith('wrong') else 'must cover exactly the input equations'
                assert isinstance(warm, tuple) and expected in warm[1]
    assert rejected
    assert fingerprint(accepted) == fingerprint(replay(replay.definition))


def _small():
    x, y = sp.Symbol('x', real=True), sp.Symbol('y', real=True)
    graph = EquationGraph({x: 'x'})
    graph.add('law', y, 2 * x, 'Law', family='matter')
    return [graph, ['law'], {'law': 'region'}, {x: 'kg', y: 'kg'}]


def _history(*operations):
    return {**EMPTY, 'operations': list(operations), 'cursor': len(operations)}


SCALE = {'kind': 'multiply', 'family': 'matter', 'sources': ['law'], 'right': '3'}
EXPAND = {'kind': 'expand', 'family': 'matter', 'sources': ['operation.1']}


def test_a_changed_source_never_continues_an_old_prefix():
    replay_prefix.clear()
    replay_operations(*_small(), _history(SCALE))
    replay_operations(*_small(), _history(SCALE))
    assert replay_prefix.evidence()['hits'] == 1
    x, y = sp.Symbol('x', real=True), sp.Symbol('y', real=True)

    def equation(s): s[0].nodes['law'].equation = sp.Eq(y, 2.0 * x, evaluate=False)
    def precision(s): s[0].nodes['law'].equation = sp.Eq(y, sp.Float('2.0', 30) * x, evaluate=False)
    def assumption(s): s[0].nodes['law'].assumptions = ('Another premise',)
    def dependent(s): s[0].nodes['law'].dependent = True
    def names(s): s[0].names[x] = 'X'
    def selected(s): s[1].append('law')
    def owner(s): s[2]['law'] = 'other'
    def unit(s): s[3][x] = 'g'
    for change in (equation, precision, assumption, dependent, names, selected, owner, unit):
        source = _small()
        change(source)
        before = replay_prefix.evidence()['hits']
        warm = fingerprint(replay_operations(*source, _history(SCALE)))
        assert replay_prefix.evidence()['hits'] == before, change.__name__
        with preparation_policy(cached=False):
            assert warm == fingerprint(replay_operations(*source, _history(SCALE)))


def test_a_source_record_changed_in_place_never_matches():
    replay_prefix.clear()
    source = _small()
    source[0].nodes['law'].source = {'citation': {'title': 'A'}}
    replay_operations(*source, _history(SCALE))
    source[0].nodes['law'].source['citation']['title'] = 'B'
    warm = replay_operations(*source, _history(SCALE))
    assert replay_prefix.evidence()['hits'] == 0
    assert warm.graph.nodes['law'].source == {'citation': {'title': 'B'}}


def test_the_source_graph_cache_owns_its_source_records():
    preparation_cache.clear()

    def build(_):
        graph, selected, owners, units = _small()
        graph.nodes['law'].source = {'citation': 'A'}
        return graph, selected, owners, units
    model = {'id': 'm', 'motores': {}}
    for _ in range(3):
        graph = preparation_cache.source_graph(model, False, build)[0]
        assert graph.nodes['law'].source == {'citation': 'A'}
        graph.nodes['law'].source['citation'] = 'changed by the caller'


def test_a_model_without_volumes_or_engines_has_an_empty_source_graph():
    model = {'id': 'm', 'componentes': [], 'corrientes': [], 'volumenes': []}
    for _ in range(2):
        graph, selected, owners, units = workbench._source_graph(model)
        assert not graph.nodes and not selected and not owners and not units
    with preparation_policy(cached=False):
        assert not workbench._source_graph(model)[0].nodes
    assert 'motores' not in model


@pytest.mark.parametrize('flag', ['evaluate', 'distribute', 'exp_is_pow'])
def test_non_default_symbolic_flags_bypass_every_cache(flag):
    # SymPy keeps these flags per thread and its own cache per process, so keying on them is not enough.
    from sympy.core.parameters import _exp_is_pow, distribute, evaluate
    changed = {'evaluate': lambda: evaluate(False), 'distribute': lambda: distribute(False), 'exp_is_pow': lambda: _exp_is_pow(True)}[flag]
    # Unsigned receipts are never cached as a build, so this result carries none.
    result = replace(replay_operations(*_small(), _history(SCALE)), receipts=())
    built = []

    def build(name, value):
        built.append(name)
        return value

    def use_every_cache():
        replayed = outcome(lambda definition: replay_operations(*_small(), definition), _history(SCALE))
        preparation_cache.source_graph({'id': 'm'}, False, lambda _: build('source', tuple(_small())))
        preparation_cache.replay_build({'id': 'm'}, {}, False, 'r', lambda _: build('replay', result))
        preparation_cache.remember_verified_instance({'id': 'instance'}, result, 'r')
        return replayed

    def kept():
        return list(replay_prefix._entries), list(preparation_cache._builds), list(preparation_cache._sources.kept)

    replay_prefix.clear(); preparation_cache.clear()
    with changed():
        with preparation_policy(cached=False):
            expected = use_every_cache()
        assert use_every_cache() == expected and preparation_cache.evidence()['selected'] == 'uncached'
    assert kept() == ([], [], []) and built == ['source', 'replay'] * 2, 'nothing is stored'
    reference = use_every_cache()
    stored_by_default = kept()
    assert [len(keys) for keys in stored_by_default] == [1, 2, 1]
    with changed():
        assert use_every_cache() == expected
    assert kept() == stored_by_default and built == ['source', 'replay'] * 4, 'nothing is served or replaced'
    assert use_every_cache() == reference and len(built) == 8 and replay_prefix.evidence()['hits'] == 1


def test_context_is_part_of_the_match():
    replay_prefix.clear()
    replay_operations(*_small(), _history(SCALE))
    replay_operations(*_small(), _history(SCALE), require_same_family=True)
    replay_operations(*_small(), _history(SCALE), unit_resolver=lambda value, units: known_unit(value, units))
    with sp.assuming(sp.Q.positive(sp.Symbol('marker', real=True))):
        replay_operations(*_small(), _history(SCALE))
    units = _small()[3]
    replay_operations(*_small(), _history(SCALE), unit_resolver=lambda value, given: units.get(value))
    assert replay_prefix.evidence()['hits'] == 0
    assert replay_prefix.evidence()['entries'] == 4, 'a resolver with captured state is never cached'


def test_operation_text_distinguishes_equal_values_of_different_type():
    make = lambda operations: replay_prefix.Prefix(*_small(), operations, False, known_unit)
    replay_prefix.clear()
    one = make([{'flag': 1}])
    assert one.start() == (0, None)
    one.finish(0, (*[_small()[i] for i in (0, 1, 2, 3)], {}, False, [], []))
    assert make([{'flag': True}]).start() == (0, None) == make([{'flag': 1.0}]).start()
    assert make([{'flag': 1}]).start()[0] == 1


def test_results_are_independent_and_a_rejection_is_not_kept():
    replay_prefix.clear()
    first = replay_operations(*_small(), _history(SCALE))
    reference = fingerprint(first)
    first.graph.nodes['operation.1'].title = 'Changed'
    first.graph.nodes.pop('law'); first.graph.names.clear(); first.units.clear(); first.owners.clear(); first.selected.clear()
    second = replay_operations(*_small(), _history(SCALE))
    assert fingerprint(second) == reference
    second.graph.nodes.clear()
    entries = replay_prefix.evidence()['entries']
    bad = {**EXPAND, 'sources': ['operation.9']}
    for _ in range(2):
        with pytest.raises(ValueError, match='input equation changed or was removed'):
            edit_history(*_small(), _history(SCALE), {'kind': 'append', 'operation': bad})
    assert replay_prefix.evidence()['entries'] == entries
    assert fingerprint(replay_operations(*_small(), _history(SCALE))) == reference


def test_memory_is_bounded_and_the_uncached_policy_replays_in_full():
    replay_prefix.clear()
    for factor in range(2, 2 * replay_prefix.LIMIT):
        replay_operations(*_small(), _history({**SCALE, 'right': str(factor)}))
    assert replay_prefix.evidence()['entries'] == replay_prefix.LIMIT
    counts = replay_prefix.evidence()
    with preparation_policy(cached=False):
        replay_operations(*_small(), _history(SCALE))
    assert replay_prefix.evidence() == counts


if __name__ == '__main__':
    sys.exit(pytest.main([__file__, '-q']))
