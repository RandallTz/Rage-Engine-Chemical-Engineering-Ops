"""Published templates: loading deduces nothing, equals a new deduction, and refuses every changed or outdated file.

The mechanism is tested on a publication made here, because a certificate names the exact code that made
it: after a change of `core` the repository's own publications are outdated until they are published again.
Their integrity is tested; that they are current is a release check (`tools/templates/publish.py --check`).
"""
import asyncio
import copy
import gzip
import json
from pathlib import Path
import sys
import zlib

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

from core.compilador import template_lowering  # noqa: E402
from core.compilador.flowsheet_network import prepare  # noqa: E402
from core.mathematics.preparation import preparation_policy  # noqa: E402
from core.modelo import flowsheet, published_templates as library  # noqa: E402
from core.modelo.flowsheet import FlowsheetError, digest  # noqa: E402
from test_compiled_templates import counting, forget  # noqa: E402
from tools.templates.publish import ends, evaluate, plant, results, write  # noqa: E402
from tools.templates.units import UNITS, content  # noqa: E402

UNIT = 'two-phase-drum-ethanol-water'


def new_process():
    forget()
    template_lowering._recalled.clear()
    flowsheet._replayed.cache_clear()


@pytest.fixture(scope='module')
def published(tmp_path_factory):
    """The bytes of one publication, without the long range tests of the publishing command."""
    value = content(UNIT)
    value['model']['procedencia']['publishedTemplate'] = library.pin(value)
    _, files = library.seal(value, results(value), date='2026-12-29', tests=[], review={'publication': 'pending'})
    return files


@pytest.fixture
def folder(published, tmp_path):
    write(tmp_path / UNIT / '1', published)
    library.configure(tmp_path)
    new_process()
    yield tmp_path / UNIT / '1'
    library.configure()
    new_process()


def rewrite(folder, edit):
    """A careful editor: correct spelling, but the certificate is the old one."""
    value = json.loads((folder / library.DOCUMENT).read_bytes())
    edit(value)
    (folder / library.DOCUMENT).write_bytes(library.text(value))


def refused(call, code):
    with pytest.raises(FlowsheetError) as caught:
        call()
    assert caught.value.code == code, caught.value.diagnostics
    return caught.value


def test_a_loaded_unit_deduces_nothing_and_equals_a_new_deduction(folder, monkeypatch):
    value = library.load(UNIT, '1')
    from core.compilador import derived
    solved = []
    original = derived.solve_unique
    monkeypatch.setattr(derived, 'solve_unique', lambda *a: solved.append(1) or original(*a))
    count = counting(monkeypatch)
    loaded = evaluate(value)
    assert count.replays == 0 and not solved
    with preparation_policy(cached=False, proofs=True):
        fresh = evaluate(value)
    assert count.replays > 0 and solved          # the reference accepted no stored result
    assert loaded['steady']['estado'] == loaded['dynamic']['estado'] == 'resuelto'
    assert loaded == fresh


def test_data_and_feed_composition_need_no_new_preparation(folder, monkeypatch):
    value = library.load(UNIT, '1')
    first = prepare(plant(value), 'dynamic')[0]
    count = counting(monkeypatch)
    row = {'id': 'U1', 'template': 'unit', 'data': {'solve.Q': {'texto': '250000', 'unidad': 'W'}}, 'compositions': {'feed': {'1': 0.3, '2': 0.7}}}
    model = plant(value, [row])
    warm = prepare(model, 'dynamic')[0]
    assert count.replays == 0
    y = first.initial()
    assert not np.array_equal(first.rhs(0., y), warm.rhs(0., y))
    # The same fractions written in the template give the same system when everything is deduced again.
    other = copy.deepcopy(value['model'])
    other['procedencia'].pop('publishedTemplate')
    other['datos']['solve.Q']['declaracion']['texto'] = '250000'
    feed = next(s for s in other['corrientes'] if s['id'] == 'feed')
    feed['estadoExterior']['composicion']['fracciones'] = {'1': 0.3, '2': 0.7}
    with preparation_policy(cached=False, proofs=True):
        fresh = prepare(plant({**value, 'model': other}), 'dynamic')[0]
    assert np.array_equal(warm.initial(), fresh.initial()) and np.array_equal(warm.rhs(0., y), fresh.rhs(0., y))


def test_every_changed_file_is_refused(folder):
    names = [library.DOCUMENT, *library.PARTS.values()]
    kept = {name: (folder / name).read_bytes() for name in names}
    edits = [lambda v: v['model']['datos']['solve.Q']['declaracion'].update(texto='1'), lambda v: v['parameters'][0].update(maximum=1e9),
             lambda v: v['model']['motores']['equationWorkbench']['operations'].pop(), lambda v: v['certificate']['environment'].update(sympy='0'),
             lambda v: v['certificate'].update(tests=['all passed']), lambda v: v.update(extra=1), lambda v: v.pop('ports')]
    for edit in edits:
        rewrite(folder, edit)
        refused(lambda: library.load(UNIT, '1'), 'published_template_changed')
        (folder / library.DOCUMENT).write_bytes(kept[library.DOCUMENT])
    for name in names:
        damaged = bytearray(kept[name])
        damaged[len(damaged) // 2] ^= 1
        for body in (bytes(damaged), kept[name] + b'\n', kept[name][:-1], b''):
            (folder / name).write_bytes(body)
            refused(lambda: library.load(UNIT, '1'), 'published_template_changed')
        (folder / name).unlink()
        refused(lambda: library.load(UNIT, '1'), 'published_template_unknown' if name == library.DOCUMENT else 'published_template_changed')
        (folder / name).write_bytes(kept[name])
    assert library.load(UNIT, '1')['id'] == UNIT
    # A folder that was renamed holds another template.
    folder.rename(folder.with_name('2'))
    refused(lambda: library.load(UNIT, '2'), 'published_template_changed')
    for identity, version in (('..', '1'), (UNIT, '../1'), (UNIT, '01'), ('unknown-unit', '1')):
        refused(lambda: library.load(identity, version), 'published_template_unknown')


def test_an_outdated_certificate_is_refused_everywhere(folder, monkeypatch):
    value = library.load(UNIT, '1')
    now = library.environment()
    for key, name in (('codeVersion', 'the Engine code'), ('sympy', 'sympy'), ('thermo', 'thermo')):
        monkeypatch.setattr(library, 'environment', lambda: {**now, key: 'other'})
        assert name in str(refused(lambda: library.load(UNIT, '1'), 'published_template_outdated'))
        refused(lambda: prepare(plant(value), 'dynamic'), 'published_template_outdated')
        row, = library.list_published()['templates']
        assert row['status'] == 'outdated' and 'parameters' not in row
    monkeypatch.setattr(library, 'environment', lambda: None)      # the sources changed under the running process
    refused(lambda: library.load(UNIT, '1'), 'published_template_outdated')


def test_a_stored_result_of_another_deduction_is_refused(folder):
    """Even with a consistent certificate, the replay must have the signature of the document."""
    value = library.load(UNIT, '1')
    replay = json.loads(gzip.decompress((folder / library.PARTS['replay']).read_bytes()))
    equations = (folder / library.PARTS['equations']).read_bytes()
    row = next(n for n in replay['nodes'] if n[0] == 'integer' and n[1] == '2')
    row[1] = '3'
    core = {k: v for k, v in value.items() if k in library.CONTENT}
    for parts in ({'replay': replay, 'equations': equations}, {'replay': {'nodes': [], 'value': None}, 'equations': equations}):
        write(folder, library.seal(core, parts, date='2026-12-29', tests=[], review={})[1])
        new_process()
        refused(lambda: library.install(UNIT, '1'), 'published_template_changed')


def test_every_decoding_failure_of_a_stored_result_is_refused(folder, monkeypatch):
    """The certificate can agree with bytes that no longer decompress or unpack: another machine wrote both."""
    value = library.load(UNIT, '1')
    parts = {name: (folder / file).read_bytes() for name, file in library.PARTS.items()}
    broken = bytearray(parts['replay'])
    broken[12:40] = b'\xff' * 28
    with pytest.raises(zlib.error):
        gzip.decompress(bytes(broken))
    core = {k: v for k, v in value.items() if k in library.CONTENT}
    write(folder, library.seal(core, {**parts, 'replay': bytes(broken)}, date='2026-12-29', tests=[], review={})[1])
    new_process()
    refused(lambda: library.install(UNIT, '1'), 'published_template_changed')
    write(folder, library.seal(core, parts, date='2026-12-29', tests=[], review={})[1])
    for error in (ZeroDivisionError, OverflowError, NotImplementedError):
        def fail(data):
            raise error('damaged')
        monkeypatch.setattr(library, '_body', fail)
        new_process()
        refused(lambda: library.install(UNIT, '1'), 'published_template_changed')


def test_a_flowsheet_uses_only_the_publication_it_names(folder):
    value = library.load(UNIT, '1')
    assert digest(json.loads(json.dumps(value['model']))) == digest(value['model'])
    edited = copy.deepcopy(value)
    edited['model']['datos']['drum.volume']['declaracion']['texto'] = '2'
    error = refused(lambda: prepare(plant(edited), 'dynamic'), 'published_template_modified')
    assert error.ruta == 'flowsheet.templates.unit'
    edited = copy.deepcopy(value)
    edited['model']['procedencia']['publishedTemplate']['version'] = '7'
    refused(lambda: prepare(plant(edited), 'dynamic'), 'published_template_unknown')
    # A browser writes 0 for 0.0; that is the same document and gives the same system.
    browser = json.loads(json.dumps(value), parse_float=lambda t: int(float(t)) if float(t).is_integer() else float(t))
    a, b = (prepare(plant(v), 'dynamic')[0] for v in (value, browser))
    assert np.array_equal(a.rhs(0., a.initial()), b.rhs(0., b.initial()))


def test_values_outside_the_publication_are_refused(folder):
    value = library.load(UNIT, '1')

    def attempt(**row):
        return lambda: prepare(plant(value, [{'id': 'U1', 'template': 'unit', 'data': {}, **row}]), 'dynamic')
    error = refused(attempt(data={'solve.Q': {'texto': '9e6', 'unidad': 'W'}}), 'published_template_out_of_range')
    assert error.ruta == 'flowsheet.instances[0].data.solve.Q' and 'Heat duty' in str(error)
    refused(attempt(data={'solve.g': {'texto': '1.6', 'unidad': 'm/s2'}}), 'published_template_fixed_datum')
    error = refused(attempt(compositions={'feed': {'1': 0.9, '2': 0.1}}), 'published_template_out_of_range')
    assert error.ruta == 'flowsheet.instances[0].compositions.feed' and 'ethanol' in str(error)
    refused(attempt(compositions={'feed': {'1': 0.3, '2': 0.6}}), 'flowsheet_invalid_composition')
    for _, change in ends(value):
        library.check_data(value, {'data': {}, **change}, 'instance')     # both ends belong to the range


def test_the_routes_list_and_return_the_units(folder):
    import httpx
    from fastapi import FastAPI
    from backend.api_modelo import router
    app = FastAPI()
    app.include_router(router)

    def get(path):
        async def send():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                return await client.get('/modelo/published-templates' + path)
        return asyncio.run(send())
    response = get('')
    assert response.status_code == 200 and response.json()['format'] == library.LIST_FORMAT
    row, = response.json()['templates']
    assert row['status'] == 'certified' and 'model' not in row
    assert {p['id'] for p in row['ports']} == {'feed', 'vapour', 'liquid', 'heat'}
    assert all(p['minimum'] <= p['default'] <= p['maximum'] and p['unit'] and p['name'] for p in row['parameters'])
    detail = get(f'/{UNIT}/1')
    assert detail.status_code == 200
    system = prepare(plant(detail.json()), 'dynamic')[0]
    assert len(system.expressions) == 5
    assert get('/unknown-unit/1').status_code == 404
    rewrite(folder, lambda v: v.update(title='Another'))
    response = get(f'/{UNIT}/1')
    assert response.status_code == 422 and response.json()['detail']['diagnostics'][0]['code'] == 'published_template_changed'
    row, = get('').json()['templates']
    assert row['status'] == 'changed' and row['message'] and 'parameters' not in row


def test_the_repository_library_is_complete_and_intact():
    library.configure()
    rows = library.list_published()['templates']
    assert {row['id'] for row in rows} == set(UNITS)
    for row in rows:
        assert row['status'] in ('certified', 'outdated'), row
        value, _ = library._read(row['id'], row['templateVersion'])
        stops = UNITS[row['id']]['dynamicStops']
        tests = {t['id']: t for t in value['certificate']['tests']}
        assert {key: t['result'] for key, t in tests.items()} == {
            'loaded_equals_fresh': 'equal', 'range_ends': 'solved', 'fixed_data_inactive': 'inactive',
            'range_ends_dynamic': 'stops_recorded' if stops else 'solved'}
        assert {t['end'] for t in tests['range_ends_dynamic']['stopped']} == set(stops)
        assert value['assumptions'] and value['limits']
