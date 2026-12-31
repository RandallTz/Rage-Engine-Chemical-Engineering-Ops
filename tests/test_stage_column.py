"""`backend.stage_column` against an independent ethanol-water column and against the McCabe-Thiele construction."""
from pathlib import Path
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

import column_reference as reference  # noqa: E402
from backend import stage_column as columns  # noqa: E402
from backend.plant_column import Properties  # noqa: E402

P = 101325.
PACKAGE, SPECIES = 'unifac-dortmund-public', (reference.ETHANOL, reference.WATER)


def case(n, nf, z, reflux, mass=.5, T=330.):
    F = mass / (z * reference.MOLAR[0] + (1 - z) * reference.MOLAR[1])
    properties = Properties(PACKAGE, SPECIES, P)
    return F, columns.Column(n, nf, F * np.array([z, 1 - z]), F * properties.liquid(T, [z, 1 - z]), reflux, .1), properties


def test_the_reference_uses_the_published_group_parameters():
    from core import unifac
    tables = unifac.tablas('dortmund')
    assert unifac.asignacion(reference.ETHANOL, 'dortmund') == {1: 1, 2: 1, 14: 1} and unifac.asignacion(reference.WATER, 'dortmund') == {16: 1}
    assert [tables['sub'][k][:3] for k in (1, 2, 14, 16)] == list(reference.GROUPS)
    assert all(tables['inter'][key] == value for key, value in reference.INTERACTION.items())


# Feeds near a ferment, 5 to 10 % in moles, and one distillate next to the azeotrope.
@pytest.mark.parametrize('n,nf,z,reflux,distillate', [(6, 3, .05, 2., .06), (10, 6, .08, 3., .08), (20, 14, .10, 5., .09), (12, 5, .60, 6., .25)])
def test_the_profile_is_the_one_of_the_independent_column(n, nf, z, reflux, distillate):
    F, column, properties = case(n, nf, z, reflux)
    found, expected = columns.with_distillate(column, properties, distillate, reference.MOLAR), reference.column(n, nf, F, z, 330., reflux, P, distillate=distillate)
    np.testing.assert_allclose(found.T, expected['T'], rtol=0, atol=1e-5)
    np.testing.assert_allclose(found.x[:, 0], expected['x'], rtol=0, atol=1e-7)
    np.testing.assert_allclose(found.y[:, 0], expected['y'], rtol=0, atol=1e-7)
    np.testing.assert_allclose(found.reboiler_heat, expected['reboiler'], rtol=1e-6)
    np.testing.assert_allclose(found.condenser_heat, expected['condenser'], rtol=1e-6)
    again = columns.with_reboiler_heat(column, properties, found.reboiler_heat)
    np.testing.assert_allclose(again.y[:, 0], found.y[:, 0], rtol=0, atol=1e-6)


def test_the_azeotrope_is_a_limit():
    _, column, properties = case(20, 14, .1, 5.)
    limit = columns.azeotrope(properties)
    assert abs(limit - reference.azeotrope(P)) < 1e-8 and .88 < limit < .91       # measured: about 0.894 in moles at 1 atm
    # More stages and more reflux come closer to it and never go past it.
    _, rich, _ = case(40, 20, .6, 20.)
    top = columns.with_distillate(rich, properties, .05, reference.MOLAR).y[0, 0]
    assert .88 < top < limit
    with pytest.raises(columns.ColumnError) as refused:
        columns.with_purity(column, properties, .95)
    assert refused.value.code == 'purity' and refused.value.detail['best'] < limit


def test_a_purity_is_reached():
    _, column, properties = case(15, 10, .08, 4.)
    assert abs(columns.with_purity(column, properties, .8).y[0, 0] - .8) < 1e-9


class Constant:
    """Constant relative volatility and equal molar heats of vaporization: the assumptions of McCabe and Thiele."""
    def __init__(self, alpha): self.alpha = alpha
    def ln_k(self, T, x): return np.log([self.alpha, 1.]) + 10. * (1. - 350. / T)
    def liquid(self, T, x): return 1e-6 * (T - 350.)
    def vapour(self, T, y): return 4e4 + 1e-6 * (T - 350.)
    def bubble(self, x): return 350. / (1. + np.log(self.alpha * x[0] + x[1]) / 10.)


def test_the_limit_of_mccabe_and_thiele():
    alpha, n, nf, reflux, z, D = 2.5, 12, 6, 3., .5, .45
    column = columns.Column(n, nf, np.array([z, 1 - z]), 0., reflux, 0.)
    found = columns.with_distillate(column, Constant(alpha), D)
    xD, xB = found.y[0, 0], found.x[-1, 0]
    # The construction: from (xD, xD) to the equilibrium curve and to the operating lines, one stage after another.
    y, steps = xD, []
    for j in range(1, n + 1):
        x = y / (alpha - (alpha - 1) * y)
        steps.append(x)
        L, V = reflux * D + (j >= nf), (1 + reflux) * D
        y = (reflux * D * x + D * xD) / V if j < nf else (L * x - (1 - D) * xB) / V
    np.testing.assert_allclose(found.x[:, 0], steps, rtol=0, atol=1e-6)
    np.testing.assert_allclose(steps[-1], xB, atol=1e-6)
    np.testing.assert_allclose(D * xD + (1 - D) * xB, z, atol=1e-9)
    # Fenske: at a very large reflux ratio the stages separate as many times as the relative volatility.
    total = columns.with_distillate(columns.Column(6, 3, np.array([z, 1 - z]), 0., 1e5, 0.), Constant(alpha), .5)
    ratio = lambda v: v[0] / v[1]
    np.testing.assert_allclose(ratio(total.y[0]) / ratio(total.x[-1]), alpha**6, rtol=1e-3)
