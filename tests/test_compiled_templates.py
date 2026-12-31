"""Reuse of deduced and lowered templates, in memory and on disk, never hides a change.

Every equality is against a computation without the store or without any reuse.
"""
import ast
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
import sympy as sp

from core.compilador import template_lowering
from core.compilador.derived import DerivedSystem
from core.compilador.derived_graph import source_signature
from core.mathematics import domains, proofs
from core.mathematics.expression_codec import Encoder, Unencodable, pack, unpack
from core.mathematics.preparation import preparation_policy
from core.mathematics.validity import validate
from core.modelo import compiled_template, preparation_cache, template_instance, template_store
from core.modelo.equation_workbench import build
from core.modelo.template_instance import instantiate_template

ROOT = Path(__file__).resolve().parents[1]


def reactor():
    from demo02_cstr import frozen_model
    return frozen_model()


def forget():
    """What a new process starts with."""
    preparation_cache.clear()
    template_instance._COLD_VERIFIED.clear()
    template_instance._SYMBOLIC.clear()
    template_lowering._plans.clear()
    template_lowering._normalized.clear()


@pytest.fixture
def store(tmp_path):
    folder = tmp_path / 'store'
    template_store.configure(cache=folder, shipped=[])
    forget()
    before = template_store.evidence()
    yield folder, lambda key: template_store.evidence()[key] - before[key]
    template_store.disable()
    forget()


def text(value):
    return json.dumps(value, sort_keys=True)


def prepare(model, namespace='unit'):
    instance = instantiate_template(model, identity_namespace=namespace)
    plan = template_lowering.compile_template(model)
    stage = template_lowering.bind_stage(plan, instance)
    return instance, plan, stage


def published(result):
    instance, plan, stage = result
    return (text(instance), text(plan.report), text(stage.report), text(stage.lowered),
            {str(k): sp.srepr(v) for k, v in stage.rates.items()}, stage.initial().tolist(),
            stage.rhs(0., stage.initial()).tolist())


class counting:
    """Count the replays and lowerings that really run."""
    def __init__(self, monkeypatch):
        import core.modelo.equation_workbench as workbench
        self.replays = self.lowerings = 0
        replay, lower = workbench.replay_operations, DerivedSystem._initialize

        def replayed(*args, **kwargs):
            self.replays += 1
            return replay(*args, **kwargs)

        def lowered(*args, **kwargs):
            self.lowerings += 1
            return lower(*args, **kwargs)
        monkeypatch.setattr(workbench, 'replay_operations', replayed)
        monkeypatch.setattr(DerivedSystem, '_initialize', lowered)


# --- numbers and structure -----------------------------------------------------------------------

def test_a_number_edit_replays_nothing_and_equals_a_fresh_preparation(monkeypatch):
    forget()
    source = reactor()
    prepare(source)
    edited = copy.deepcopy(source)
    edited['datos']['jacket.T']['declaracion']['texto'] = '347.0'
    count = counting(monkeypatch)
    warm = published(prepare(edited))
    assert count.replays == 0
    forget()
    fresh = published(prepare(edited))
    assert count.replays > 0
    assert warm == fresh
    assert warm != published(prepare(source))


def test_kinetic_numbers_are_admitted_again_without_a_replay(monkeypatch):
    forget()
    source = reactor()
    build(source)
    count = counting(monkeypatch)
    rate = copy.deepcopy(source)
    datum = rate['datos']['forwardRate']['declaracion']
    datum['texto'] = repr(float(datum['texto']) * 2)
    build(rate)
    assert count.replays == 0
    for key, value in (('forwardRate', '-1'), ('molarMass1', '0.5'), ('rateTemperature', '0')):
        wrong = copy.deepcopy(source)
        wrong['datos'][key]['declaracion']['texto'] = value
        with pytest.raises(ValueError):
            build(wrong)


def test_an_equation_unit_or_history_edit_replays(monkeypatch):
    forget()
    source = reactor()
    build(source)
    count = counting(monkeypatch)
    units = copy.deepcopy(source)
    datum = units['datos']['jacket.T']
    datum['magnitud'] = 'another magnitude'
    build(units)          # data that no replay reads
    assert count.replays == 0
    shorter = copy.deepcopy(source)
    shorter['motores']['equationWorkbench']['cursor'] -= 1
    build(shorter)
    assert count.replays == 1
    incompatible = copy.deepcopy(source)
    incompatible['datos']['molarMass1']['declaracion']['unidad'] = 'K'
    with pytest.raises(ValueError):
        build(incompatible)


def test_an_observed_document_records_every_way_of_reading_a_number():
    model = {'datos': {'a': {'declaracion': {'texto': '1', 'unidad': 'm'}}, 'b': {'declaracion': {'texto': '2', 'unidad': 'm'}}},
             'estudio': {'muestras': 3}, 'motores': {'derivedExecution': {'version': 1}}}
    reads = {
        'unit': (lambda m: m['datos']['a']['declaracion']['unidad'], {'datum:a'}),
        'number': (lambda m: m['datos']['a']['declaracion']['texto'], {'datum:a', 'number:a'}),
        'get': (lambda m: m['datos']['a']['declaracion'].get('texto'), {'datum:a', 'number:a'}),
        'absent': (lambda m: m['datos'].get('zz'), {'datum:zz'}),
        'json': (lambda m: json.dumps(m['datos']['a']['declaracion']), {'datum:a', 'number:a'}),
        'copy': (lambda m: copy.deepcopy(m['datos']['a']['declaracion'])['texto'], {'datum:a', 'number:a'}),
        'merge': (lambda m: {**m['datos']['a']['declaracion']}, {'datum:a', 'number:a'}),
        'iterate': (lambda m: sorted(m['datos']), {'$data'}),
        'study': (lambda m: m['estudio']['muestras'], {'$study'}),
        'selection': (lambda m: m['motores']['derivedExecution'].get('version'), {'$selection'}),
        'nothing': (lambda m: m['motores'].get('other'), set()),
    }
    for name, (read, expected) in reads.items():
        document, log = preparation_cache.observed(model)
        assert read(document) == read(model), name
        assert expected <= set(log), name
        assert bool(expected) == bool(log), name
        assert all(preparation_cache._value(model, key) == value for key, value in log.items()), name


def test_a_stale_selection_is_rejected_by_every_reuse_path(store):
    from core.modelo.template_instance import TemplateInstanceError
    source = reactor()
    instantiate_template(source, identity_namespace='unit')
    stale = copy.deepcopy(source)
    stale['motores']['derivedExecution']['sourceSignature'] = '0' * 64
    for reset in (lambda: None, forget, template_store.disable, forget):   # memory, store, memory only, complete
        reset()
        with pytest.raises(TemplateInstanceError, match='stale'):
            instantiate_template(stale, identity_namespace='unit')


# --- contradiction witnesses -----------------------------------------------------------------------

def test_a_witness_never_hides_a_proved_contradiction():
    """Exhaustive over typings and intervals: with and without reuse, the same conditions are accepted."""
    t = sp.Symbol('t', real=True)
    quantities = [sp.Symbol('x', real=True), sp.Symbol('x', positive=True), sp.Symbol('x', nonnegative=True),
                  sp.Symbol('x', negative=True), sp.Symbol('x', zero=True), sp.Symbol('x', integer=True, positive=True),
                  sp.Function('f')(t), sp.Function('f', positive=True)(t),
                  sp.Function('f', negative=True)(t), sp.Function('f', integer=True, nonnegative=True)(t)]
    P = domains.DomainPremise
    sets = [None, ('positive',), ('nonnegative',), ('negative',), ('interval', '0', '1'), ('interval', '2', '3')]
    y = sp.Symbol('y', positive=True)
    checked = 0
    for q in quantities:
        for allowed in sets:
            premises = () if allowed is None else (P(q, *allowed),)
            for condition in (sp.Ne(q, 0), sp.Ne(q, 1), sp.Ne(q + y, 0), sp.Ne(q * y, 0), sp.Ne(q**2 + y, 0), sp.Ne(q - q*y/y, 0, evaluate=False)):
                def outcome():
                    try:
                        validate((condition,), premises)
                        return 'admitted'
                    except ValueError as error:
                        return str(error)
                with preparation_policy(cached=False):
                    reference = outcome()
                with preparation_policy(cached=False, proofs=True):
                    assert outcome() == reference, (q.assumptions0, allowed, condition)
                checked += 1
    assert checked == 360


def test_pure_results_never_match_across_precision_or_sympy_flags():
    calls = []

    @proofs.pure(8)
    def double(value):
        calls.append(value)
        return value * 2
    x = sp.Symbol('x')
    double(x), double(x)
    assert len(calls) == 1
    double(sp.Float('0.1', 15) * x), double(sp.Float('0.1', 15) * x)
    assert len(calls) == 3
    with sp.evaluate(False):
        double(x), double(x)
    assert len(calls) == 5
    with preparation_policy(cached=False):
        double(x)
    assert len(calls) == 6


def test_nothing_is_kept_or_served_under_other_sympy_flags(store, monkeypatch):
    """An entry made under a flag never answers a default request, and the reverse, in every cache."""
    from sympy.core.parameters import _exp_is_pow, distribute, evaluate
    from core.modelo import flowsheet, index_sets
    folder, counted = store
    source = reactor()
    flags = [lambda: _exp_is_pow(True), lambda: distribute(False), lambda: evaluate(False)]
    x = sp.Symbol('flagged', real=True)
    predicate = sp.Q.positive(x)

    def sizes():
        return (len(template_lowering._plans), len(template_lowering._normalized), len(template_instance._SYMBOLIC),
                len(template_instance._COLD_VERIFIED), preparation_cache.evidence()['entries'],
                preparation_cache.evidence()['structures']['entries'], domains._ask_exact.cache_info().currsize,
                flowsheet._replayed.cache_info().currsize, index_sets._replayed_stage.cache_info().currsize,
                counted('written'), counted('hits'), counted('misses'))

    # Flagged first: whatever the real preparation gives there, nothing stays.
    before = sizes()
    with _exp_is_pow(True):
        try:
            instantiate_template(source, identity_namespace='unit')
            template_lowering.compile_template(source)
        except ValueError:
            pass
        domains.ask_once(predicate)
    assert sizes() == before and not folder.exists()

    # Default first: the flagged request computes for itself.
    instance, plan, _ = prepare(source)
    domains.ask_once(predicate)
    kept = sizes()

    class Lowered(Exception):
        pass

    def compute(*args, **kwargs):
        raise Lowered

    class Fresh:
        def __init__(self, model):
            raise Lowered
    for flag in flags:
        with flag(), monkeypatch.context() as patch:
            patch.setattr(template_lowering, 'DerivedSystem', Fresh)
            patch.setattr(template_instance, 'build', compute)
            with pytest.raises(Lowered):
                template_lowering.compile_template(source)
            # SymPy itself may be unable to admit the model without evaluation; a kept instance would answer.
            with pytest.raises((Lowered, template_instance.TemplateInstanceError)):
                instantiate_template(source, identity_namespace='unit')
            assert preparation_cache.kept_replay(instance['model'], template_lowering.SOURCE_REVISION) is None
            assert compiled_template.load('plan', source, source) is None
            compiled_template.save('plan', ['flagged'], source, 1)
    assert sizes() == kept
    assert template_lowering.compile_template(source) is plan

    calls = []
    monkeypatch.setattr(template_instance, 'instantiate_template', lambda *args, **kwargs: calls.append(1) or len(calls))
    for function in (flowsheet._replayed, index_sets._replayed_stage):
        first = len(calls)
        with evaluate(False):
            assert function('{"flagged": 1}', 'n') == first + 1
        assert function('{"flagged": 1}', 'n') == first + 2 == function('{"flagged": 1}', 'n')
        with evaluate(False):
            assert function('{"flagged": 1}', 'n') == first + 3
        function.cache_clear()


def test_quantity_identities_do_not_depend_on_what_the_process_saw_first():
    from core.mathematics.dimensions import catalog
    from core.mathematics.graph import EquationGraph
    short = sp.Symbol('declaredTwice', real=True)
    long = sp.Symbol('declaredTwice', **short.assumptions0)
    assert short == long and sp.srepr(short) != sp.srepr(long)
    rate = sp.Symbol('rate', real=True)

    def identities(symbol):
        graph = EquationGraph()
        graph.add('row', rate, symbol, 'Row', 'definition')   # a product would come from SymPy's own cache
        return list(catalog(graph, {}))
    with preparation_policy(cached=False):
        reference = identities(short), identities(long)
    assert reference[0] != reference[1]
    assert (identities(short), identities(long)) == reference
    assert (identities(long), identities(short)) == reference[::-1]


def test_presentation_text_is_in_no_key_or_certificate_and_its_code_is_in_the_version(monkeypatch):
    import core.mathematics.graph as graph
    source = reactor()
    replayed = build(source)

    def refuse(*args, **kwargs):
        raise AssertionError('Presentation requested.')
    signature = source_signature(source, replayed)
    definition = source['motores']['equationWorkbench']
    monkeypatch.setattr(graph, '_render', refuse)
    for names in ({}, {key: 'other text' for key in replayed.graph.names}):
        replayed.graph.names = names
        assert source_signature(source, replayed) == signature == source['motores']['derivedExecution']['sourceSignature']
    compiled_template.canonical(compiled_template._content(source, definition))
    compiled_template.dimensions(source)
    assert 'core.mathematics.graph' in set(template_store._modules('core'))

    def digest(text):
        value = hashlib.sha256()
        template_store._digest_code(compile(text, 'any', 'exec'), value)
        return value.hexdigest()
    assert digest("def f():\n    return 'a^2'") != digest("def f():\n    return 'a'")
    assert digest('def f(): return 1') == digest('\n\ndef f(): return 1')


# --- the store -------------------------------------------------------------------------------------

def test_the_codec_returns_the_same_expression_and_rejects_the_rest():
    x, y, t = sp.Symbol('x', real=True), sp.Symbol('y', positive=True, integer=True), sp.Symbol('t', real=True)
    f = sp.Function('f', positive=True)(t)
    for value in (x + 2*y + sp.pi, sp.Mul(2, x + y, evaluate=False), sp.Eq(x, x, evaluate=False), sp.Float('0.1', 40) * x,
                  sp.Derivative(f*x, t, evaluate=False), sp.Rational(-3, 7), sp.exp(-x), sp.Ne(x, 0),
                  sp.Contains(x, sp.Interval.open(0, sp.oo), evaluate=False), {'a': (1, 2.5, None, {x: 'kg'})}):
        read = unpack(json.loads(json.dumps(pack(value))))
        assert sp.srepr(read) == sp.srepr(value) and read == value
    for value in (sp.Dummy('d'), sp.Lambda(x, x), lambda: 0, object()):
        with pytest.raises(Unencodable):
            pack(value)
    for body in ({'nodes': [['eval', '1+1']], 'value': {'x': 0}}, {'nodes': [['Add', [5]]], 'value': {'x': 0}},
                 {'nodes': [], 'value': {'os.system': []}}, {'nodes': [['symbol', 'x', [['real', 1]]]], 'value': {'x': 0}}):
        with pytest.raises((ValueError, KeyError)):
            unpack(body)


def test_a_new_process_state_replays_and_lowers_nothing_and_publishes_the_same(store, monkeypatch):
    folder, counted = store
    source = reactor()
    template_store.disable()
    reference = published(prepare(source))
    template_store.configure(cache=folder, shipped=[])
    forget()
    assert published(prepare(source)) == reference
    assert counted('written') == 4 and counted('unencodable') == 0
    count = counting(monkeypatch)
    forget()
    assert published(prepare(source)) == reference
    assert (count.replays, count.lowerings) == (0, 0)
    # Another instance and another number only need the certified replay.
    forget()
    edited = copy.deepcopy(source)
    edited['datos']['jacket.T']['declaracion']['texto'] = '347.0'
    warm = published(prepare(edited, 'other'))
    assert count.replays == 0 and count.lowerings == 1
    template_store.disable()
    forget()
    assert published(prepare(edited, 'other')) == warm


def test_an_edit_of_the_deduction_or_the_context_never_finds_an_old_entry(store, monkeypatch):
    folder, counted = store
    source = reactor()
    prepare(source)
    hits = lambda: counted('hits') + counted('shippedHits')
    definition = source['motores']['equationWorkbench']
    full = {**definition, 'cursor': len(definition['operations'])}
    load = lambda model=source, history=full: compiled_template.load('replay', compiled_template._content(model, history), model)
    assert load() is not None
    start = hits()
    shorter = {**full, 'cursor': full['cursor'] - 1}
    assert load(history=shorter) is None
    for edit in (lambda m: m['componentes'][0]['identidadQuimica'].update(cas='71-43-2'),
                 lambda m: m['componentes'].pop(),
                 lambda m: m['termodinamica']['paquetes'][0]['modelo'].update(id='another-package'),
                 lambda m: m['volumenes'][0]['termodinamica'].update(tipo='supuesto'),
                 lambda m: m['corrientes'][0].update(desde='elsewhere')):
        changed = copy.deepcopy(source)
        edit(changed)
        assert load(changed) is None
    with sp.evaluate(False):
        assert load() is None
    monkeypatch.setattr(sp, '__version__', '0.0')
    assert load() is None
    monkeypatch.undo()
    monkeypatch.setitem(template_store._state, 'code', ('0' * 64, {}))
    assert load() is None
    monkeypatch.undo()
    assert hits() == start
    assert load() is not None
    # A number that belongs to a plan is part of its content.
    assert compiled_template.load('plan', source, source) is not None
    edited = copy.deepcopy(source)
    edited['datos']['jacket.T']['declaracion']['texto'] = '347.0'
    assert compiled_template.load('plan', edited, edited) is None


def test_damaged_or_foreign_files_are_ignored_and_recomputed(store):
    folder, counted = store
    source = reactor()
    reference = published(prepare(source))
    files = sorted(folder.glob('*.template.json'))
    good = {path: path.read_bytes() for path in files}
    first, body = next(iter(good.values())).split(b'\n')[:2]

    def resigned(data):
        """A foreign file with a consistent digest but another content."""
        head, content = data.split(b'\n')[:2]
        value = json.loads(content)
        value['nodes'][0] = ['symbol', 'foreign', []]
        content = template_store.text(value).encode()
        return template_store.text({**json.loads(head), 'bodyDigest': hashlib.sha256(content).hexdigest()}).encode() + b'\n' + content + b'\n'
    damages = (lambda data: b'', lambda data: data[:len(data)//2], lambda data: data.replace(b'"value"', b'"valve"', 1),
                   lambda data: b'\x80\x04cos\nsystem\n(S"echo"\ntR.', lambda data: first + b'\n' + body[:-5] + b'\n')
    for turn in range(2):   # every damage at least once, two different ones for each kind of entry
        for index, (path, data) in enumerate(good.items()):
            path.write_bytes(damages[(4*turn + index) % len(damages)](data))
        forget()
        ignored = counted('ignored')
        assert published(prepare(source)) == reference
        assert counted('ignored') > ignored
        assert {path: path.read_bytes() for path in files} == good   # written again, byte for byte
    # A replay whose digest was recomputed still fails its signatures.
    for path, data in good.items():
        if json.loads(data.split(b'\n')[0])['kind'] in ('replay', 'instance'):
            path.write_bytes(resigned(data))
        else:
            path.unlink()
    forget()
    ignored = counted('ignored')
    assert published(prepare(source)) == reference
    assert counted('ignored') >= ignored + 2


def forged_body(value):
    """The body of a crafted file: encoded without the check that `pack` makes."""
    encoder = Encoder()
    encoded = encoder.value(value)
    return {'nodes': encoder.nodes, 'value': encoded}


def test_a_crafted_entry_never_runs_code(store, tmp_path, monkeypatch):
    """Names reach the source text of generated functions; a valid digest must not make them executable."""
    from core.mathematics import expression_codec
    from core.mathematics.numeric_lowering import UnboundQuantity, lambdify_numeric
    folder, counted = store
    source = reactor()
    reference = published(prepare(source))
    marker = tmp_path / 'executed.txt'
    code = "__import__('pathlib').Path(%r).write_text('x')" % marker.as_posix()
    payload = sp.Tuple(*map(sp.Integer, code.encode()))
    attacks = (sp.Symbol(code, real=True), sp.Function(code)(sp.Integer(1)),
               sp.Function('eval')(sp.Function('bytes')(payload)))   # identifiers and integers only
    files = [path for path in folder.glob('*.template.json') if json.loads(path.read_bytes().split(b'\n')[0])['kind'] in ('plan', 'stage')]
    assert len(files) == 2
    good = {path: path.read_bytes() for path in files}
    for attack in attacks:
        for path, data in good.items():
            head, body = data.split(b'\n')[:2]
            state = unpack(json.loads(body))
            first = next(iter(state['rates']))
            state['rates'][first] += attack
            for atom in attack.atoms(sp.Symbol):
                state['ids'][atom] = state['ids'][state['time']]
            content = template_store.text(forged_body(state)).encode()
            path.write_bytes(template_store.text({**json.loads(head), 'bodyDigest': hashlib.sha256(content).hexdigest()}).encode() + b'\n' + content + b'\n')
            with pytest.raises(ValueError):
                unpack(json.loads(content))
        forget()
        ignored = counted('ignored')
        assert published(prepare(source)) == reference
        assert counted('ignored') == ignored + 2 and not marker.exists()
        assert {path: path.read_bytes() for path in files} == good
        # Without that check the generator still refuses the name (core/mathematics/numeric_lowering.py).
        with monkeypatch.context() as patch:
            patch.setattr(expression_codec, 'checked_name', lambda name, function=False: name)
            decoded = unpack(forged_body(attack))
        x = sp.Symbol('x', real=True)
        with pytest.raises(UnboundQuantity):
            lambdify_numeric([[x]], x + decoded, modules='numpy', cse=True)
        assert not marker.exists()
        # Without both the expression does run, so this test would notice their loss.
        try:
            sp.lambdify([[x]], x + decoded, modules='numpy', cse=True)([1.0])
        except TypeError:
            pass   # the payload ran; its result is not a number to add
        assert marker.exists()
        marker.unlink()


def test_only_names_of_model_quantities_are_read():
    from core.mathematics.expression_codec import checked_name
    for name in ('rho', 'E', 'b_y__cell', 'phase_h__volume_8be44194579cb640728e0bbb__L', 'datum_b15526c9c0e7', '_z', 'x1'):
        assert checked_name(name) == checked_name(name, function=True) == name
    assert checked_name('gamma_1') and checked_name('beta')
    for name in ('', 'a b', 'a.b', 'a-b', 'a(1)', 'f\n', '1x', '__import__', '__builtins__', 'eval', 'lambda', 'None', 'numpy', 'caf\u00e9', 'x'*257, 3, None):
        with pytest.raises(ValueError):
            checked_name(name)
    for name in ('exp', 'load', 'inv', 'fromfunction', 'gamma'):   # what numpy, numpy.linalg and math define
        with pytest.raises(ValueError):
            checked_name(name, function=True)
    for row in (['symbol', 'eval', []], ['text', 'a b'], ['function', 'exec', [], []], ['symbol', 'x', [['_imp_', True]]], ['unit', 'eval']):
        with pytest.raises(ValueError):
            unpack({'nodes': [row], 'value': {'x': 0}})
    with pytest.raises(Unencodable):
        pack(sp.Symbol('a b'))


def test_every_name_of_the_saved_histories_can_be_stored():
    """No name in a stored document makes its template unstorable. Names come from the documents, without a replay."""
    from core.mathematics.expression_codec import checked_name
    from test_replay_prefix import stored
    declared, owners = set(), set()
    for model in stored().values():
        for operation in model['motores']['equationWorkbench']['operations']:
            if isinstance(operation.get('name'), str):
                declared.add(operation['name'])
        owners |= {str(row['id']) for key in ('volumenes', 'corrientes') for row in model.get(key) or []}
    assert declared and owners
    for name in declared | {'q__' + owner for owner in owners}:
        assert checked_name(name, function=True) == name


def test_an_entry_that_sympy_cannot_build_is_ignored(store, monkeypatch):
    folder, counted = store
    compiled_template.save('replay', ['x'], {}, 1)

    def fail(body):
        raise NotImplementedError
    monkeypatch.setattr(compiled_template, 'unpack', fail)
    ignored = counted('ignored')
    assert compiled_template.load('replay', ['x'], {}) is None and counted('ignored') == ignored + 1


def test_two_threads_read_the_report_of_one_plan(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    forget()
    source = reactor()
    reference = text(template_lowering.compile_template(source).report)
    plan = template_lowering.compile_template(source)
    ordinary = DerivedSystem._report
    barrier = Barrier(4, timeout=120)

    def together(self):
        barrier.wait()   # every thread is inside the report at the same time
        try:
            return ordinary(self)
        finally:
            barrier.wait()
    monkeypatch.setattr(DerivedSystem, '_report', together)
    for _ in range(3):
        plan.report = None
        with ThreadPoolExecutor(4) as pool:
            assert set(pool.map(lambda _: text(plan.report), range(4))) == {reference}
    assert not any('describe' in vars(closure) for closure in plan.closures)
    forget()


def test_only_own_files_are_removed(store):
    folder, _ = store
    folder.mkdir()
    foreign = [folder / name for name in ('.my-notes.tmp', '.12-abc.tmp', 'other.template.json', '.1234-' + 'g'*32 + '.tmp')]
    own, recent = (folder / ('.%d-%s.tmp' % (pid, 'a'*32)) for pid in (1234, 1235))
    for path in (*foreign, own, recent):
        path.write_text('kept')
    for path in (*foreign, own):
        os.utime(path, (1, 1))
    compiled_template.save('replay', ['x'], {}, 1)
    assert all(path.exists() for path in (*foreign, recent)) and not own.exists()


@pytest.mark.parametrize('setting', ['off', 'OFF', ' Off ', '0'])
def test_the_store_can_be_switched_off(setting, tmp_path, monkeypatch):
    monkeypatch.setenv('RAGE_TEMPLATE_STORE', setting)
    template_store.configure()
    try:
        assert not template_store.enabled()
        compiled_template.save('replay', ['x'], {}, 1)
        assert compiled_template.load('replay', ['x'], {}) is None
    finally:
        template_store.disable()


def test_a_source_file_changed_before_the_first_digest_turns_the_store_off(tmp_path, monkeypatch):
    """Even when the edited file carries an old modification time."""
    path = tmp_path / 'module.py'
    path.write_text('A = 1')
    os.utime(path, (1, 1))
    stat = path.stat()
    monkeypatch.setattr(template_store, '_compute_code', lambda: ('digest', {str(path): (path.stat().st_mtime_ns, path.stat().st_size)}))
    monkeypatch.setitem(template_store._state, 'code', None)
    monkeypatch.setitem(template_store._state, 'sources', {template_store._key(path): (stat.st_mtime_ns, stat.st_size)})
    assert template_store.code_version() == 'digest'
    path.write_text('A = 22')
    os.utime(path, (1, 1))
    template_store._state['code'] = None
    assert template_store.code_version() is None


def test_configure_records_the_running_sources(tmp_path, monkeypatch):
    monkeypatch.setitem(template_store._state, 'sources', None)
    monkeypatch.setitem(template_store._state, 'code', None)
    try:
        template_store.configure(cache=tmp_path, shipped=[])
        assert template_store._key(template_store.__file__) in template_store._state['sources']
        assert template_store.code_version() is not None
    finally:
        template_store.disable()


def test_code_outside_the_digest_cannot_be_reached_by_a_template():
    """The digest leaves out the spatial execution. That is right only while nothing else in core imports it."""
    root = Path(template_store.__file__).resolve().parents[1]
    importers = set()
    for path in root.rglob('*.py'):
        relative = path.relative_to(root.parent).with_suffix('').parts
        name = '.'.join(relative[:-1] if relative[-1] == '__init__' else relative)
        if template_store._separate(name):
            continue
        package = name if relative[-1] == '__init__' else name.rpartition('.')[0]
        text = path.read_text(encoding='utf-8-sig')
        for node in ast.walk(ast.parse(text)):
            found = []
            if isinstance(node, ast.Import):
                found = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = '.'.join(package.split('.')[:len(package.split('.')) - node.level + 1]) if node.level else ''
                module = '.'.join(part for part in (base, node.module) if part)
                found = [module, *(module + '.' + alias.name for alias in node.names)]
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                found = [node.value]   # import_module('core.spatial...')
            if any(template_store._separate(item) for item in found) and name != template_store.__name__:
                importers.add(name)
    # The reader of results opens the spatial reader only for a result whose provenance says `spatial`.
    assert importers == {'core.resultados.formato'}
    assert not template_store._separate('core.spatially') and template_store._separate('core.spatial.mesh')


def test_the_digest_follows_the_code_that_a_template_can_run(monkeypatch):
    seen, real = [], template_store._digest_code
    monkeypatch.setattr(template_store, '_digest_code', lambda code, digest: (seen.append(code.co_filename), real(code, digest)))
    _, files = template_store._compute_code()
    names = {Path(name).as_posix().rpartition('/core/')[2] for name in seen}
    assert {'mathematics/session.py', 'compilador/flowsheet_network.py', 'resultados/formato.py'} <= names
    assert not any(name.startswith('spatial/') or name == 'resultados/spatial.py' for name in names)
    assert len(files) == len({template_store._key(name) for name in seen})


def test_files_can_be_shipped_read_only(store, tmp_path, monkeypatch):
    folder, counted = store
    source = reactor()
    reference = published(prepare(source))
    shipped = {path.name: path.read_bytes() for path in folder.glob('*.template.json')}
    for name, data in shipped.items():
        head = json.loads(data.split(b'\n')[0])
        assert head['format'] == 'rage.compiled-template' and head['version'] == 1
        assert head['dimensions']['componentCount'] == 4 and head['dimensions']['stageCount'] == 1
        assert head['dimensions']['components'] == ['64-17-5', '64-19-7', '141-78-6', '7732-18-5']
        assert head['dimensions']['mode'] == 'dynamic' and head['dimensions']['packages'][0]['model']['id'] == 'unifac-dortmund-public'
        for private in (str(ROOT), str(tmp_path), os.path.expanduser('~'), ROOT.name):
            assert private.encode() not in data and json.dumps(private)[1:-1].encode() not in data
    template_store.configure(cache=False, shipped=[folder])
    count = counting(monkeypatch)
    forget()
    assert published(prepare(source)) == reference
    assert (count.replays, count.lowerings) == (0, 0) and counted('shippedHits') == 4
    prepare(source, 'another')
    assert {path.name: path.read_bytes() for path in folder.glob('*')} == shipped


def test_the_store_is_bounded_and_off_by_default(tmp_path, monkeypatch):
    template_store.disable()
    assert compiled_template.load('replay', ['x'], {}) is None
    folder = tmp_path / 'small'
    template_store.configure(cache=folder, shipped=[])
    try:
        monkeypatch.setattr(template_store, 'LIMIT_FILES', 3)
        for i in range(6):
            compiled_template.save('replay', ['x', i], {}, i)
        assert len(list(folder.iterdir())) == 3
        assert compiled_template.load('replay', ['x', 5], {}) == 5
        monkeypatch.setenv('RAGE_TEMPLATE_STORE', 'off')
        template_store.configure(cache=folder, shipped=[])
        assert not template_store.enabled()
    finally:
        template_store.disable()


WORKER = '''
import hashlib, json, sys
sys.path[:0] = [sys.argv[1], sys.argv[1] + '/tests']
from core.modelo import template_store
from demo02_cstr import frozen_model
from core.compilador import template_lowering
from core.modelo.template_instance import instantiate_template
template_store.configure(cache=sys.argv[2], shipped=[])
source = frozen_model()
instance = instantiate_template(source, identity_namespace='unit')
stage = template_lowering.bind_stage(template_lowering.compile_template(source), instance)
print(json.dumps([hashlib.sha256(json.dumps([instance, stage.report], sort_keys=True).encode()).hexdigest(), template_store.evidence()]))
'''


def test_the_served_application_turns_the_store_on(tmp_path, monkeypatch):
    import asyncio
    from backend.main import app
    monkeypatch.setenv('RAGE_TEMPLATE_STORE', str(tmp_path))
    assert not template_store.enabled()

    async def serve():
        async with app.router.lifespan_context(app):
            assert template_store.enabled() and template_store._state['cache'] == tmp_path
    try:
        asyncio.run(serve())
    finally:
        template_store.disable()


def test_two_processes_share_the_folder_and_write_the_same_bytes(tmp_path):
    """Both start with an empty folder, with different hash seeds; a third writes its own folder.

    Every value that reaches a file or a signature must be independent of the order of Python sets.
    """
    def start(folder, seed):
        return subprocess.Popen([sys.executable, '-c', WORKER, str(ROOT), str(folder)], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, env={**os.environ, 'PYTHONHASHSEED': str(seed)})
    shared, alone = tmp_path / 'shared', tmp_path / 'alone'
    processes = [start(shared, 0), start(shared, 1), start(alone, 2)]
    results = []
    for process in processes:
        output, errors = process.communicate()
        assert process.returncode == 0, errors[-2000:]
        results.append(json.loads(output.strip().splitlines()[-1]))
    assert len({digest for digest, _ in results}) == 1
    contents = [{path.name: path.read_bytes() for path in folder.iterdir()} for folder in (shared, alone)]
    assert contents[0] == contents[1] and len(contents[0]) == 4
    output, errors = start(shared, 3).communicate()
    digest, evidence = json.loads(output.strip().splitlines()[-1])
    assert digest == results[0][0] and evidence['hits'] == 4 and evidence['written'] == 0, errors[-2000:]
