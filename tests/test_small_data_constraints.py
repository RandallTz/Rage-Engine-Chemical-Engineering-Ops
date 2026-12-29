"""Bound data of a run agree by their own size, not by an absolute 1e-12 (F4 finding R-7).

    python -m pytest -q tests/test_small_data_constraints.py
"""
import copy
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from core.compilador import NoSoportado  # noqa: E402
from core.compilador.derived import DerivedSystem, source_signature  # noqa: E402
from core.modelo.equation_workbench import edit  # noqa: E402
from matter_lowering_inputs import matter_case  # noqa: E402


@pytest.fixture(scope='module')
def dilution():
    return matter_case('dilution')


def related(model, relation, unit, **values):
    """The dilution case with further bound constants and one recorded condition between them."""
    model = copy.deepcopy(model)
    def append(**operation):
        report = edit(model, {'kind': 'append', 'operation': {'family': 'matter', **operation}})
        model['motores']['equationWorkbench'] = report['definition']
        return report
    for name, value in values.items():
        append(kind='declare_symbol', name=name, unit=unit)
        model['datos'][name] = {'magnitud': name, 'funcion': 'parametro', 'declaracion': {'texto': value, 'unidad': unit},
                                'origen': {'propietarioId': 'estudio', 'ruta': name}}
        model['motores']['derivedExecution']['parameters'][name] = name
    left, right = relation.split('=')
    append(kind='declare_relation', left=left, right=right, relationKind='constraint', reason='Independently recorded')
    model['motores']['derivedExecution']['sourceSignature'] = source_signature(model)
    return model


def accepted(model):
    try:
        DerivedSystem(model)
    except NoSoportado as error:
        assert error.diagnostics[0]['code'] == 'unsupported_operation', error
        return False
    return True


@pytest.mark.parametrize('relation, unit, values, holds', [
    ('first=second', 'm2/s', dict(first='1e-12', second='9e-12'), False),
    ('first=second', 'm2/s', dict(first='1e-13', second='2e-13'), False),
    ('first=second', 'm2/s', dict(first='1e-12', second='1e-12'), True),
    ('first=second', 'm2/s', dict(first='3e-20', second='3.0e-20'), True),
    ('first=0', 'm2/s', dict(first='1e-13'), False),
    ('first=0', 'm2/s', dict(first='0'), True),
    ('first=second', 'Pa', dict(first='15000000', second='15000001'), False),
    # The common part cancels before the difference is measured.
    ('1e7*first+second=1e7*first+third', 'm2/s', dict(first='1', second='1e-12', third='2e-12'), False),
    # An irrational value agrees to round-off, at any size.
    ('sqrt(2)*sqrt(3)*first=sqrt(6)*second', 'Pa', dict(first='1e9', second='1e9'), True),
    ('first^2=second*third', 'Pa', dict(first='1e-9', second='1e-10', third='1e-8'), True),
    ('first^2=second*third', 'Pa', dict(first='1e-9', second='1e-10', third='2e-8'), False),
])
def test_a_constraint_between_data_is_decided_at_its_own_size(dilution, relation, unit, values, holds):
    assert accepted(related(dilution, relation, unit, **values)) is holds


def test_a_quantity_of_the_run_is_never_decided_by_its_data(dilution):
    system = DerivedSystem(copy.deepcopy(dilution))
    assert system._data_agree(system.states[0]) is None


@pytest.mark.parametrize('factor, holds', [(1, True), (1 + 1e-6, False), (2, False)])
def test_the_area_of_a_microscopic_channel_must_match_its_radius(factor, holds):
    """R = 10 um: the difference between the two areas is far below the earlier absolute 1e-9."""
    from derived_execution_inputs import fixture
    model, radius = copy.deepcopy(fixture('b')[0]), 1e-5
    area = factor * math.pi * radius**2
    for key, value in {'solve.radius': radius, 'diameter': 2 * radius, 'area': area, 'channel__inicial_1': 1e4 * area}.items():
        model['datos'][key]['declaracion']['texto'] = repr(value)
    if holds:
        DerivedSystem(model)
        return
    with pytest.raises(NoSoportado) as caught:
        DerivedSystem(model)
    [row] = caught.value.diagnostics
    assert (row['code'], row['equationId']) == ('inconsistent_parameter_premise', 'momentum.channel.wall.geometry')
