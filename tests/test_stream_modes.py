"""Stream material modes: one case table read by both common-model readers (F4 finding W-2).

docs/contracts/common-model.md admits `por_componente`, `total_desde_donante` and `total_y_composicion`.
Writes .tmp/stream-modes/cases.json for frontend/verificar_stream_modes.mjs.

    python -m pytest -q tests/test_stream_modes.py
"""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from core.modelo import leer_modelo_comun  # noqa: E402
from core.modelo.lector import ErrorModelo  # noqa: E402
from m1_acceptance import mixing_source  # noqa: E402

AT = 'corrientes[0].materia'


def base():
    """Two components, a feed and an outlet; no selection, so only the stream declaration is under test."""
    model = mixing_source()
    model['datos']['feed.total'] = {'magnitud': 'feed total', 'funcion': 'frontera', 'declaracion': {'texto': '0.1', 'unidad': 'kg/s'},
                                    'origen': {'propietarioId': 'corriente:feed', 'ruta': 'materia.caudal'}}
    return model


def composition(**changes):
    return {'modo': 'total_y_composicion', 'base': 'masica', 'caudalId': 'feed.total', 'fracciones': {'1': .25, '2': .75}, **changes}


def without(value, key):
    return {k: v for k, v in value.items() if k != key}


DONOR = {'modo': 'total_desde_donante', 'base': 'masica', 'caudalId': 'feed.total'}
EACH = {'modo': 'por_componente', 'base': 'masica', 'caudalIds': {'1': 'feed.total', '2': 'feed.total'}}
CASES = [
    ('total and composition', composition(), None),
    ('molar base', composition(base='molar'), None),
    ('pure stream', composition(fracciones={'1': 1}), None),
    ('integer fractions', composition(fracciones={'1': 0, '2': 1}), None),
    ('rounding within tolerance', composition(fracciones={'1': 1 / 3, '2': 2 / 3 + 5e-13}), None),
    ('donor total', DONOR, None),
    ('each component', EACH, None),
    ('fractions below one', composition(fracciones={'1': .25, '2': .7}), AT + '.fracciones'),
    ('sum outside tolerance', composition(fracciones={'1': .25, '2': .75 + 1e-11}), AT + '.fracciones'),
    ('negative fraction', composition(fracciones={'1': -.25, '2': 1.25}), AT + '.fracciones'),
    ('no fractions', composition(fracciones={}), AT + '.fracciones'),
    ('fractions as a list', composition(fracciones=[.25, .75]), AT + '.fracciones'),
    ('text fraction', composition(fracciones={'1': '1'}), AT + '.fracciones.1'),
    ('boolean fraction', composition(fracciones={'1': True}), AT + '.fracciones.1'),
    ('null fraction', composition(fracciones={'1': None}), AT + '.fracciones.1'),
    ('unknown component', composition(fracciones={'9': 1}), AT + '.fracciones.9'),
    ('named component', composition(fracciones={'water': 1}), AT + '.fracciones.water'),
    ('unknown datum', composition(caudalId='absent'), AT + '.caudalId'),
    ('missing fractions', without(composition(), 'fracciones'), AT),
    ('missing datum', without(composition(), 'caudalId'), AT),
    ('extra field', composition(caudalIds={}), AT),
    ('unknown base', composition(base='mass'), AT + '.base'),
    ('unknown mode', composition(modo='total'), AT + '.modo'),
    ('missing mode', without(composition(), 'modo'), AT + '.modo'),
    ('donor with fractions', {**DONOR, 'fracciones': {'1': 1}}, AT),
    ('each component, unknown component', {**EACH, 'caudalIds': {'9': 'feed.total'}}, AT + '.caudalIds.9'),
    ('each component, unknown datum', {**EACH, 'caudalIds': {'1': 'absent'}}, AT + '.caudalIds.1'),
    ('each component, extra field', {**EACH, 'caudalId': 'feed.total'}, AT),
]


def test_every_mode_is_read_and_every_rejection_is_located():
    rows, source = [], base()
    for name, matter, path in CASES:
        model = copy.deepcopy(source)
        model['corrientes'][0]['materia'] = matter
        if path is None:
            leer_modelo_comun(copy.deepcopy(model))
        else:
            with pytest.raises(ErrorModelo) as caught:
                leer_modelo_comun(copy.deepcopy(model))
            assert caught.value.ruta == path, name
        rows.append({'name': name, 'model': model, 'path': path})
    folder = ROOT / '.tmp' / 'stream-modes'
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'cases.json').write_text(json.dumps(rows), encoding='utf-8')
