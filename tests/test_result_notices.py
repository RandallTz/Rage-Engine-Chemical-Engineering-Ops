"""Notices beside a result: liquid above its bubble point, and connections outside a published range (review M1 and M3).

References: the package's own tangent-plane stability test for the bubble point (it uses no `bubble_pressure`), and
the state of the donor instance for what a connection carries.

    python -m pytest -q tests/test_result_notices.py      (writes .tmp/result-notices/ for frontend/verificar_result_notices.mjs)
"""
import copy
import json
from pathlib import Path
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

from core.compilador import derived, result_notices, steady  # noqa: E402
from core.compilador.flowsheet_network import resolve, selection_for  # noqa: E402
from core.modelo import published_templates as library  # noqa: E402
from core.resultados import ErrorResultados, leer_resultados  # noqa: E402
from core.termodinamica import derived_bridge as bridge  # noqa: E402
from tools.templates.publish import plant, published_values, results, write  # noqa: E402
from tools.templates.units import content  # noqa: E402

OUT = ROOT / '.tmp' / 'result-notices'
PACKAGE, BINARY = 'unifac-dortmund-public', ('64-17-5', '7732-18-5')


def number(value, unit):
    return {'texto': repr(float(value)), 'unidad': unit}


def run(model, mode):
    result = resolve(model, selection_for(model, mode))
    OUT.mkdir(parents=True, exist_ok=True)
    return result


def keep(name, result):
    (OUT / f'{name}.json').write_text(json.dumps(result, ensure_ascii=False), encoding='utf-8')


def rows(result, code=None):
    return [r for r in result['procedencia'].get('notices', {'rows': []})['rows'] if code in (None, r['code'])]


@pytest.mark.parametrize('x', [(1., 0.), (0., 1.), (0.12, 0.88), (0.5, 0.5), (0.9, 0.1)])
@pytest.mark.parametrize('P', [5e4, 101325., 3e5])
def test_the_bubble_point_is_where_the_package_finds_a_vapour(x, P):
    T = bridge.bubble_temperature(PACKAGE, BINARY, x, P)
    assert bridge.bubble_pressure(PACKAGE, BINARY, x, T) == pytest.approx(P, rel=1e-9)

    def stable(T):
        H = bridge.phase_caloric(PACKAGE, BINARY, T, P, list(x), phase='liquid')['H']
        return bridge.phase_temperature(PACKAGE, BINARY, list(x), P, H, quantity='H', phase='liquid')['single_phase_stable']
    assert stable(T - 0.1) and not stable(T + 0.1)      # the package keeps the Poynting factor, which moves T by less


def test_no_bubble_temperature_outside_the_package_range():
    assert bridge.bubble_temperature(PACKAGE, BINARY, (0.5, 0.5), 200.) is None


@pytest.fixture(scope='module')
def esterification():
    return content('heated-tank-esterification')


HOT = {'data': {'solve.F': number(5e-4, 'kg/s'), 'solve.Q': number(30, 'W'), 'feed.T': number(340, 'K')},
       'compositions': {'feed': {'1': 0.13, '2': 0.02, '3': 0.60, '4': 0.25}}}


@pytest.mark.parametrize('mode', ['steady', 'dynamic'])
def test_a_superheated_liquid_is_reported_and_no_number_changes(esterification, mode, monkeypatch):
    model = plant(esterification, [{'id': 'U1', 'template': 'unit', **HOT}])
    result = run(model, mode)
    keep('boiling-' + mode, result)
    [row] = rows(result)
    assert (row['code'], row['instanceId'], row['volumeId'], row['limit'], row['unit']) == ('liquid_above_bubble_point', 'U1', 'drum', 101325., 'Pa')
    assert row['temperature'] == pytest.approx(366.50, abs=0.01) and row['bubbleTemperature'] == pytest.approx(344.8, abs=0.05)
    assert row['value'] > row['limit'] and 'U1' in row['message']
    if mode == 'dynamic':
        T = next(s for s in result['series'] if s['id'].endswith('closure.drum.' + s['id'].rsplit('.', 1)[-1]) and s['nombre'].startswith('T__'))
        assert row['temperature'] in T['valores'] and 0 < row['firstTime'] < row['time']      # it starts below the bubble point
    monkeypatch.setattr(result_notices, 'network_notices', lambda *a, **k: [])
    plain = run(model, mode)
    assert 'notices' not in plain['procedencia'] and published_values(plain) == published_values(result)


def test_the_defaults_give_no_notice(esterification):
    assert 'notices' not in run(plant(esterification), 'steady')['procedencia']


def test_a_single_model_reports_it_too(esterification):
    model = copy.deepcopy(esterification['model'])
    for key, value in HOT['data'].items():
        model['datos'][key]['declaracion'].update(texto=value['texto'])
    result = derived.resolve(model)
    [row] = rows(result)
    assert row['code'] == 'liquid_above_bubble_point' and 'stage' not in row and row['volumeId'] == 'drum'
    leer_resultados(result)
    system = derived.DerivedSystem(model)
    y = np.array(system.initial(), float)
    assert result_notices.boiling(system.closures, [0.], [y], dynamic=False) == []      # it starts at 335 K


@pytest.fixture(scope='module')
def tanks(tmp_path_factory):
    """Two published tanks in series; the second one keeps its declared feed, which the connection replaces."""
    value = content('heated-tank-ethanol-water')
    value['model']['procedencia']['publishedTemplate'] = library.pin(value)
    value, files = library.seal(value, results(value), date='2026-12-29', tests=[], review={})
    folder = tmp_path_factory.mktemp('published')
    write(folder / value['id'] / '1', files)
    library.configure(folder)

    def model(data, compositions=None):
        first = {'id': 'A', 'template': 'unit', 'data': data, **({'compositions': {'feed': compositions}} if compositions else {})}
        plan = plant(value, [first, {'id': 'B', 'template': 'unit', 'data': {}}])
        record = plan['flowsheet']
        record['connections'] = [{'id': 'AB', 'from': {'instance': 'A', 'port': 'liquid'}, 'to': {'instance': 'B', 'port': 'feed'}}]
        record['exposures'] = [e for e in record['exposures'] if (e['instance'], e['port']) not in (('A', 'liquid'), ('B', 'feed'))]
        return plan
    yield model
    library.configure()


@pytest.mark.parametrize('mode', ['steady', 'dynamic'])
def test_a_connected_feed_outside_the_published_range_is_reported(tanks, mode):
    result = run(tanks(HOT['data']), mode)
    keep('connection-' + mode, result)
    assert result['estado'] == 'resuelto'
    [row] = rows(result, 'connection_outside_published_range')
    assert (row['instanceId'], row['port'], row['connectionId'], row['quantity'], row['side'], row['limit'], row['unit']) == (
        'B', 'feed', 'AB', 'temperature', 'upper', 340., 'K')
    donor = next(r for r in rows(result, 'liquid_above_bubble_point') if r['instanceId'] == 'A')
    # Both vessels are at the same pressure, so the entering stream has the temperature of the donor.
    assert row['value'] == pytest.approx(donor['temperature'], abs=1e-6) and row['value'] == pytest.approx(356.49, abs=0.01)


def test_a_connected_composition_and_flow_are_compared(tanks, monkeypatch):
    model = tanks({'solve.Q': number(0, 'W')}, {'1': 0.3, '2': 0.7})      # no heating: the first tank stays at 335 K
    assert rows(run(model, 'steady')) == []
    publication = copy.deepcopy(library.publications(model)['unit'])
    publication['feeds'][0]['maximum']['1'] = 0.25
    next(p for p in publication['parameters'] if p['id'] == 'solve.F')['maximum'] = 1e-3 * 0.5
    monkeypatch.setattr(library, 'publications', lambda model: {'unit': publication})
    found = {r['quantity']: r for r in rows(run(model, 'steady'))}
    assert set(found) == {'fraction', 'flow'}
    assert found['fraction']['value'] == pytest.approx(0.3, rel=1e-9) and found['fraction']['componentId'] == '1'
    assert found['flow']['value'] == pytest.approx(1e-3, rel=1e-6)


def test_the_reader_is_strict(esterification):
    result = json.loads((OUT / 'boiling-dynamic.json').read_text(encoding='utf-8'))
    leer_resultados(copy.deepcopy(result))
    edits = [lambda d: d.update(version=2), lambda d: d.update(rows=[]), lambda d: d['rows'][0].update(extra=1), lambda d: d['rows'][0].pop('time'),
             lambda d: d['rows'][0].update(value=1.), lambda d: d['rows'][0].update(code='other'), lambda d: d['rows'][0].update(message=''),
             lambda d: d['rows'][0].update(stage=2), lambda d: d['rows'][0].pop('stage'), lambda d: d['rows'][0].update(firstTime=1e9),
             lambda d: d['rows'][0].update(quantity='flow'), lambda d: d['rows'][0].update(side='left')]
    for edit in edits:
        changed = copy.deepcopy(result)
        edit(changed['procedencia']['notices'])
        with pytest.raises(ErrorResultados):
            leer_resultados(changed)
