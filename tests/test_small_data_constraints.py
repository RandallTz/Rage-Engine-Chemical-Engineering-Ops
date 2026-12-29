"""Bound data of a run agree by their own size, not by an absolute 1e-12 (F4 finding R-7).

    python -m pytest -q tests/test_small_data_constraints.py
"""
import copy
import math
import sys
from pathlib import Path

import pytest
import sympy as sp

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
        value, unit = value if isinstance(value, tuple) else (value, unit)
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


@pytest.mark.parametrize('relation, units, values, holds', [
    # Finding F-1: expanding a side leaves terms far larger than the two sides that the relation compares.
    ('(first-second)^2=third^2', ('Pa',)*3, ('10000001', '10000000', '3'), False),
    ('(first-second)^2=third^2', ('Pa',)*3, ('10000001', '10000000', '1'), True),
    ('first^2-2*first*second+second^2=third^2', ('Pa',)*3, ('10000001', '10000000', '3'), False),
    ('(first-second)^3=third^3', ('K',)*3, ('300.01', '300', '0.02'), False),
    ('(first-second)^3=third^3', ('K',)*3, ('300.01', '300', '0.01'), True),
    ('first=(second-third)^2', ('m^2', 'm', 'm'), ('9e-6', '5000.001', '5000'), False),
    ('first=(second-third)^2', ('m^2', 'm', 'm'), ('1e-6', '5000.001', '5000'), True),
    ('first=second-third', ('Pa',)*3, ('1e-5', '15000000.00003', '15000000'), False),
    ('first=second-third', ('Pa',)*3, ('3e-5', '15000000.00003', '15000000'), True),
    ('first-second+third=0', ('Pa',)*3, ('1e-5', '15000000.00003', '15000000'), False),
    ('first-second=0', ('m2/s',)*2, ('1e-12', '9e-12'), False),
    ('first^4-second^4=third^4', ('K',)*3, ('1000.001', '1000', '0.9'), False),
])
def test_a_difference_of_large_data_is_not_measured_by_their_size(dilution, relation, units, values, holds):
    data = dict(zip(('first', 'second', 'third'), zip(values, units)))
    assert accepted(related(dilution, relation, None, **data)) is holds


@pytest.mark.parametrize('left, right, values, holds', [
    ('a-b', 'c', (15000000.04, 15000000., .01), False),
    ('a-b', 'c', (15000000.04, 15000000., .04), True),    # binary64 data: known to their round-off only
    ('(a-b)**2', 'c**2', (300.001, 300., .0005), False),
    ('c', 'pi*a**2', (2e-3, 0., math.pi*4e-6*(1+5e-10)), True),
    ('c', 'pi*a**2', (2e-3, 0., math.pi*4e-6*(1+5e-9)), False),
])
def test_a_geometric_premise_agrees_to_its_own_digits(dilution, left, right, values, holds):
    system = DerivedSystem(copy.deepcopy(dilution))
    symbols = sp.symbols('a b c', real=True)
    system.parameter_values = dict(zip(symbols, map(sp.Float, values)))
    sides = [sp.sympify(side, {str(q): q for q in symbols}) for side in (left, right)]
    assert system._data_agree(sides[0], 1e-9, expected=sides[1]) is holds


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
