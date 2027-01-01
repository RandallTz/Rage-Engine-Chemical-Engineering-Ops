"""Data that change inside a cell: integrated exactly, never lost, and said when the mesh does not follow them.

Findings of the independent review of F7-S1, each with a reference outside the code.
"""
import copy
import math
import random
import time
from types import SimpleNamespace

import numpy as np
import pytest
import sympy as sp
from scipy.integrate import quad, solve_bvp

from core.resultados import ErrorResultados, leer_resultados
from core.spatial import SpatialError, prepare, resolve
from core.spatial.digits import _sides, exactly, kept
from core.spatial.expressions import evaluate, gathered, proportion, steps, symbol
from core.spatial.means import beyond, bounds, means, slopes_of
from core.spatial.recipe import Data, _without_tails
from spatial_models import Deduction, Species, cell_means, recipe

RHO, D = 'rho__dominio__None', 'D__dominio__None'
KG, RATE, DIFF, SPEED = 'kg/m3', '1/s', 'm2/s', 'm/s'
SOURCE = {'S_0': 'W/m3', 'w': 'm', 'x_0': 'm', 'R': 'm'}


def run(model, cells, values, **options):
    preview = prepare({'draft': model.draft, 'spatialExecution': None})
    return resolve({'draft': model.draft, 'spatialExecution': recipe(preview, cells, values=values, **options)})


def of(result, name):
    return np.array(next(s['valores'] for s in result['series'] if s['id'] == name))


def report(result):
    return result['procedencia']['spatial']


def noted(result):
    return {n['code']: n['sides'] for n in report(result)['notices']}


def heated(source, values, cells, sizes=('10',)):
    model = Deduction(sizes=sizes, source=source, parameters=[(n, SOURCE[n]) for n in values] + [('T_w', 'K')])
    for side in ('left', 'right', 'bottom', 'top')[:2 * len(sizes)]:
        model.temperature_on(side, 'T_w')
    return run(model, cells, {**{n: (v, SOURCE[n]) for n, v in values.items()}, 'T_w': (300.0, 'K'), 'k': (10.0, 'W/(m*K)')})


def refused(code, action):
    with pytest.raises(SpatialError) as error:
        action()
    assert error.value.code == code, str(error.value)


@pytest.mark.parametrize('x_0', [0.05, 0.0512])
@pytest.mark.parametrize('w', [5e-3, 5e-4, 2e-5])
def test_a_peak_narrower_than_a_cell_is_not_lost(w, x_0):
    result = heated('S_0*exp(-abs(x-x_0)/w)', {'S_0': 1e3 / w, 'x_0': x_0, 'w': w}, 20)
    exact = 1e3 * (2 - math.exp(-x_0 / w) - math.exp(-(0.1 - x_0) / w))
    assert float(of(result, 'production:T')) == pytest.approx(exact, rel=1e-6)
    a, edges = 1e3 * w, np.array(report(result)['axes'][0]['edges'])

    def far(y):         # -k T'' = S: a kink of slope 2 a/w, plus the peak itself, zero at both ends
        particular = lambda z: -a * w * math.exp(-abs(z - x_0) / w) - a * abs(z - x_0)
        left, right = particular(0.0), particular(0.1)
        return (particular(y) - left - (right - left) * y / 0.1) / (10 * w)
    means = [quad(far, *pair, points=[x_0] if pair[0] < x_0 < pair[1] else None, limit=200)[0] / (pair[1] - pair[0]) for pair in zip(edges[:-1], edges[1:])]
    # With the peak between two cells, its means are up to 0.1 % of the field farther than their estimate, and the notice says that this may be.
    assert np.max(np.abs(of(result, 'field:T') - 300 - means)) <= report(result)['errorEstimate']['fields']['T']['maximum'] + 1e-3 * max(means)
    assert 'uneven_data' in noted(result)       # the cells are of 5 mm


@pytest.mark.parametrize('w', [5e-3, 1e-3, 1e-5])
def test_a_gaussian_written_as_a_product_of_exponentials(w):
    """The deduction expands the square: exp(-x^2/w^2) exp(-x_0^2/w^2) exp(2 x x_0/w^2) is zero times infinity."""
    result = heated('S_0*exp(-((x-x_0)/w)^2)', {'S_0': 1e3 / w, 'x_0': 0.05, 'w': w}, 40)
    assert float(of(result, 'production:T')) == pytest.approx(1e3 * math.sqrt(math.pi), rel=1e-6)


def test_radiation_absorbed_in_the_first_micrometres():
    model = Deduction(sizes=('10',), source='S_0*exp(-x/w)', parameters=(('S_0', 'W/m3'), ('w', 'm'), ('T_w', 'K')))
    model.temperature_on('left', 'T_w')
    model.gradient_on('right')
    result = run(model, 40, {'S_0': (1e7, 'W/m3'), 'w': (1e-4, 'm'), 'T_w': (300.0, 'K'), 'k': (10.0, 'W/(m*K)')})
    assert float(of(result, 'total:T:left')) == pytest.approx(1e3, rel=1e-6) and 'uneven_data' in noted(result)
    assert abs(of(result, 'field:T')[-1] - 300.01) <= report(result)['errorEstimate']['fields']['T']['maximum']


@pytest.mark.parametrize('w', [1e-2, 2e-5])
def test_a_spot_of_flux_on_a_side(w):
    model = Deduction(sizes=('10', '10'), parameters=(('q_a', 'W/m2'), ('x_0', 'm'), ('w', 'm'), ('T_w', 'K')))
    model.flux_on('bottom', '-q_a*exp(-abs(x-x_0)/w)')
    model.temperature_on('top', 'T_w')
    model.gradient_on('left')
    model.gradient_on('right')
    result = run(model, (20, 20), {'q_a': (1e3 / w, 'W/m2'), 'x_0': (0.0512, 'm'), 'w': (w, 'm'), 'T_w': (300.0, 'K'), 'k': (10.0, 'W/(m*K)')})
    exact = 1e3 * (2 - math.exp(-0.0512 / w) - math.exp(-0.0488 / w))
    assert float(of(result, 'total:T:top')) == pytest.approx(exact, rel=1e-6)
    assert 'uneven_data' in noted(result)       # a peak with a corner, of two cells, goes beyond what they show too


@pytest.mark.parametrize('rate, w, x_0', [(1.0, 5e-3, 0.05), (1e2, 2e-4, 0.05), (1e2, 2e-4, 0.0525)])
def test_a_narrow_zone_of_reaction(rate, w, x_0):
    """Against SciPy's collocation on nodes gathered in the zone."""
    model = Species(sizes=('10',), consumed='k_r*exp(-abs(x-x_0)/w)*rho', parameters=(('k_r', RATE), ('x_0', 'm'), ('w', 'm'), ('c_1', KG)))
    model.temperature_on('left', 'c_1')
    model.temperature_on('right', 'c_1')
    nodes = np.unique(np.concatenate([np.linspace(0, 0.1, 400), np.clip(x_0 + w * np.sinh(np.linspace(-5, 5, 1001)) / 6, 0, 0.1)]))
    nodes = nodes[np.r_[True, np.diff(nodes) > 1e-9]]
    exact = solve_bvp(lambda x, y: np.array([y[1], rate * 1e6 * np.exp(-abs(x - x_0) / w) * y[0]]), lambda a, b: np.array([a[0] - 1, b[0] - 1]), nodes, np.array([0.5 + 0 * nodes, 0 * nodes]), tol=1e-6, max_nodes=200000)
    assert exact.status == 0
    flows = [float(of(run(model, cells, {D: (1e-6, DIFF), 'k_r': (rate, RATE), 'x_0': (x_0, 'm'), 'w': (w, 'm'), 'c_1': (1.0, KG)}), 'total:' + RHO + ':left')) for cells in (20, 300)]
    assert flows[1] == pytest.approx(-exact.y[1][0] * -1e-6, rel=1e-3) and flows[0] == pytest.approx(flows[1], rel=0.05)


def test_a_thin_insulating_film_inside_a_cell():
    """The mean of 1/K is the resistance: 1/k = (1 + b exp(-|x - x_0|/w))/k_0."""
    model = Deduction(sizes=('10',), conductivity='k_0/(1+b*exp(-abs(x-x_0)/w))', parameters=[('k_0', 'W/(m*K)'), ('b', '1'), ('x_0', 'm'), ('w', 'm'), ('T_w', 'K'), ('T_e', 'K')])
    model.temperature_on('left', 'T_w')
    model.temperature_on('right', 'T_e')
    result = run(model, 20, {'k_0': (10.0, 'W/(m*K)'), 'b': (1e4, '1'), 'x_0': (0.0512, 'm'), 'w': (2e-5, 'm'), 'T_w': (400.0, 'K'), 'T_e': (300.0, 'K')})
    assert float(of(result, 'total:T:right')) == pytest.approx(100 / ((0.1 + 1e4 * 2 * 2e-5) / 10), rel=1e-6) and 'uneven_data' in noted(result)


@pytest.mark.parametrize('source, exact', [
    ('S_0*(1+(R^2-(x-x_0)^2-(y-x_0)^2)/abs(R^2-(x-x_0)^2-(y-x_0)^2))/2', math.pi * 4e-4),         # a disc with a sharp limit
    ('S_0*exp(-sqrt((x-x_0)^2+(y-x_0)^2)/w)', 2 * math.pi * 1e-6),
    ('S_0*abs(x-y)/R', 1e-3 / 3 / 0.02),
    ('S_0/(1+exp((x-x_0)/w))', 0.0513 * 0.1),
    ('S_0*w*log(1+exp((x-x_0)/w))/R', None),
])
def test_shapes_that_do_not_follow_the_cells(source, exact):
    values = {name: value for name, value in {'S_0': 1e6, 'x_0': 0.0513, 'w': 1e-3, 'R': 0.02}.items() if name in source}
    if exact is None:
        exact = ((0.1 - 0.0513) ** 2 / 2 + math.pi ** 2 / 6 * 1e-6) * 0.1 / 0.02
    assert float(of(heated(source, values, (30, 30), ('10', '10')), 'production:T')) == pytest.approx(1e6 * exact, rel=1e-5)


@pytest.mark.parametrize('scale, w', [(3600, 1.0), (3600, 1e-3), (1000, 1e-4), (12, 1e-6)])
@pytest.mark.parametrize('power', [20, 60, 90, 100, 151])
def test_a_high_power_of_a_quotient_with_a_number(scale, w, power):
    """x/(3600 w) to a high power is kept as 3600^(-100) w^(-100) x^100, factors that cannot be written: the amount was lost without a notice."""
    x, y, edges = symbol('x'), symbol('w'), np.linspace(0, scale * w, 11)
    for sign in (1, -1):
        found = means([sign * 1000000 * (x / (scale * y)) ** power], {'w': w}, {'x': edges[:-1]}, {'x': edges[1:]}, 'test')
        assert found.sum() / 10 == pytest.approx(sign * 1e6 / (power + 1), rel=1e-6)


def test_high_powers_of_two_coordinates_and_exponentials_beside_a_number():
    """Factors with different exponents, none of which can be written: together they keep a value and bounds."""
    x, y, w = map(symbol, ('x', 'y', 'w'))
    edges = np.linspace(0, 1e-4, 6)
    low, high = (np.meshgrid(e, e) for e in (edges[:-1], edges[1:]))
    box = ({'x': low[0].ravel(), 'y': low[1].ravel()}, {'x': high[0].ravel(), 'y': high[1].ravel()})
    found = means([(x / w) ** 100 * (y / w) ** 60, ((x ** 2 + y ** 2) / (2 * w ** 2)) ** 50], {'w': 1e-4}, *box, 'test')
    exact = quad(lambda a: math.cos(a) ** -102.0 / 102, 0, math.pi / 4, epsabs=0, epsrel=1e-11)[0] * 2 / 2 ** 50
    assert found.mean(axis=1) == pytest.approx([1 / (101 * 61), exact], rel=1e-6)
    edges = np.linspace(0, 0.082, 11)
    found = means([(sp.exp(x / w) / 3600) ** 100], {'w': 0.01}, {'x': edges[:-1]}, {'x': edges[1:]}, 'test')
    assert found.mean() == pytest.approx(math.exp(820 - 100 * math.log(3600)) / 820, rel=1e-6)


@pytest.mark.parametrize('w', [1e-4, 4.2e-4, 1.0, 11.0, 342.8])
def test_no_step_of_a_product_loses_its_digits(w):
    """A half-integer power beside an integer one, and partial products that are almost zero, gave zero or a wrong amount without a notice."""
    x, y, s = map(symbol, ('x', 'y', 'w'))
    edges = np.linspace(0, w, 11)
    half = means([((x ** 2 + s ** 2) ** sp.Rational(99, 2)) * s ** -99], {'w': w}, {'x': edges[:-1]}, {'x': edges[1:]}, 'test')
    assert half.mean() == pytest.approx(quad(lambda u: (1 + u * u) ** 49.5, 0, 1, epsabs=0, epsrel=1e-11)[0], rel=1e-6)
    for scale, first, second in ((1000, 40, 40), (60, 50, 25)):
        places = np.linspace(0, scale * w, 200)[1:]
        found = evaluate((x / (scale * s)) ** first * (y / (scale * s)) ** second, {'x': places, 'y': places[::-1], 'w': w})
        exact = np.exp(first * np.log(places / (scale * w)) + second * np.log(places[::-1] / (scale * w)))
        assert found == pytest.approx(exact, rel=1e-10, abs=0)


def test_bounds_hold_the_values_of_random_high_powers():
    x, w = symbol('x'), symbol('w')
    random = np.random.default_rng(4)
    bases = (x / w, (x - w) / (3600 * w), (x + 2 * w) / w, x ** 2 / w ** 2 + 1, 1 / (x / w + 3), sp.exp(x / w) / 3, 1 - x / w)
    for _ in range(150):
        size, begin = 10 ** random.uniform(-5, 4), random.uniform(-1.5, 1.2)
        e = sp.Integer(random.choice([1, -5, 1000000])) * sp.Mul(*(bases[random.integers(len(bases))] ** int(random.choice([99, 100, -100, 45, 3, 15])) for _ in range(random.integers(1, 4))))
        ends = begin * size, (begin + 10 ** random.uniform(-3, 0.3)) * size
        with np.errstate(all='ignore'):
            low, high = bounds(e, {'w': size, 'x': ends})
            values = np.asarray(evaluate(e, {'w': size, 'x': np.linspace(*ends, 41)}), dtype=float)
        values, room = values[np.isfinite(values)], 1e-9 * max(abs(low), abs(high))
        assert np.all((low - room <= values) & (values <= high + room)), e


@pytest.mark.parametrize('scale, w, first, second', [(1000, 11.09, 40, 40), (1000, 10.8, 40, 40), (1000, 1.0, 40, 40), (60, 342.8, 50, 25)])
def test_powers_along_two_axes_beside_numbers_that_cannot_be_written(scale, w, first, second):
    """The means along x and along y are found apart, and the numbers alone, 1e-324, had no digits left: the amount was up to twice the exact one."""
    result = heated('S_0*(x/(%d*w))^%d*(y/(%d*w))^%d' % (scale, first, scale, second), {'S_0': 1.0, 'w': w}, (10, 10), sizes=(repr(100 * scale * w),) * 2)
    assert float(of(result, 'production:T')) == pytest.approx((scale * w) ** 2 / (first + 1) / (second + 1), rel=1e-6)


@pytest.mark.filterwarnings('error')
def test_a_source_whose_factors_have_no_square_keeps_its_notice():
    """b^30/(b+y)^30 changes much inside a cell. Its factor of y is 1e159, and the square of that has no number: the notice was lost."""
    values = {'b': 4.6914e-6, 'S_0': 8.9017e-56, 'a': 3.2067e-4}
    units = {'b': 'm', 'S_0': 'W/m3', 'a': 'm', 'k': 'W/(m*K)', 'T_w': 'K'}
    for source in ('b^30*S_0*x^25/(a^25*(b+y)^30)', 'S_0*b^30/(b+y)^30'):
        used = {n: v for n, v in values.items() if n in source}
        model = Deduction(sizes=('10', '5'), source=source, parameters=[(n, units[n]) for n in used] + [('T_w', 'K')])
        for side in ('left', 'right', 'bottom', 'top'):
            model.temperature_on(side, 'T_w')
        result = run(model, (4, 4), {**{n: (v, units[n]) for n, v in used.items()}, 'T_w': (300.0, 'K'), 'k': (10.0, 'W/(m*K)')})
        assert 'uneven_data' in [n['code'] for n in result['procedencia']['spatial']['notices']]


def produced(source, values):
    values = {**({'S_0': (1.0, 'W/m3')} if 'S_0' in source else {}), **({'b': (1.0, 'm')} if 'x/b' in source else {}), **values}
    model = Deduction(sizes=('100',), source=source, parameters=[*((n, u) for n, (_, u) in values.items()), ('T_w', 'K')])
    for side in ('left', 'right'):
        model.temperature_on(side, 'T_w')
    result = run(model, 20, {'T_w': (300.0, 'K'), 'k': (1.0, 'W/(m*K)'), **values})
    return float(np.squeeze(next(s['valores'] for s in result['series'] if s['id'] == 'production:T')))


@pytest.mark.parametrize('small', [1e-5, 1e-14, 3e-16, 1e-17])
@pytest.mark.parametrize('source, exact', [
    ('log(1+g*(1+x/b))/g', 1.5), ('(exp(g*(1+x/b))-1)/g', 1.5), ('((1+g*(1+x/b))^3-1)/(3*g)', 1.5), ('log((a+g*(1+x/b))/a)*a/g', 1.5),
    ('(log(a+g*(1+x/b))-log(a))*a/g', 1.5), ('(1-a/(a+g*(1+x/b)))*a/g', 1.5), ('(exp(g*x/b)-exp(-g*(2+x/b)))/(2*g)', 1.5), ('(sqrt(1+g*(1+x/b))-1)*2/g', 1.5)])
def test_a_small_number_beside_one_keeps_its_digits(source, exact, small):
    values = {'g': (small, '1'), **({'a': (3.7, '1')} if 'a' in source.replace('/a', 'a') and '(a+' in source else {})}
    assert produced('S_0*' + source, values) == pytest.approx(exact, rel=1e-9 + 3 * small)


@pytest.mark.parametrize('small', [1e-3, 1e-9, 1e-17])
def test_forms_that_the_editor_does_not_write_yet(small):
    x, g = symbol('x'), symbol('g')
    at = np.linspace(0.1, 1, 7)
    for form, exact in (((1 + g * x) ** (1 / g), np.exp(np.log1p(small * at) / small)), (2 * (1 - sp.cos(g * x)) / g ** 2, (np.sin(small * at / 2) * 2 / small) ** 2),
                        ((sp.cosh(g * x) - sp.cosh(2 * g * x)) / g ** 2, -2 * np.sinh(1.5 * small * at) * np.sinh(small * at / 2) / small ** 2)):
        best = kept(form, [{'x': at, 'g': small}], {'g': small}, {'g': small, 'x': (0.0, 1.1)})[0]
        np.testing.assert_allclose(evaluate(best, {'x': at, 'g': small}), exact, rtol=1e-9)
        low, high = bounds(best, {'x': (at - 0.01, at + 0.01), 'g': small})
        assert np.all((low <= exact) & (exact <= high))


def test_digits_that_no_form_keeps_are_not_published():
    refused('digits_lost', lambda: produced('S_0*(exp(g*(1+x/b))-1-g*(1+x/b))/g^2', {'g': (1e-10, '1')}))


def test_a_window_between_the_centres_is_not_taken_for_lost_digits():
    """(sqrt((x-a)^2+c^2) - ...) is rounding at every centre, and 1 in a window thinner than a cell."""
    source = 'S_0/(2*d)*(sqrt((x-a+d)^2+c^2)-sqrt((x-a)^2+c^2)-sqrt((x-a-2*d)^2+c^2)+sqrt((x-a-3*d)^2+c^2))'
    assert produced(source, {'a': (0.402, 'm'), 'd': (1e-3, 'm'), 'c': (1e-9, 'm')}) == pytest.approx(3e-3, rel=1e-5)


STEP = '(1+(x-a)/abs(x-a))/2'


@pytest.mark.parametrize('source, values, exact', [
    ('(x-a+abs(x-a))/(2*b)', {'a': (2.0, 'm')}, 0), (STEP, {'a': (2.0, 'm')}, 0), (STEP, {'a': (-1.0, 'm')}, 1), ('(a-x+abs(a-x))/(2*b)', {'a': (-0.7, 'm')}, 0),
    ('(' + STEP + '-' + STEP.replace('a)', 'd)') + ')', {'a': (1.3, 'm'), 'd': (1.7, 'm')}, 0), ('(' + STEP + '-' + STEP.replace('a)', 'd)') + ')', {'a': (0.3, 'm'), 'd': (0.45, 'm')}, 0.15),
    ('(1-1/(1+exp(2*(x-a)/d)))', {'a': (2.0, 'm'), 'd': (0.01, 'm')}, 0)])
def test_a_zone_moved_out_of_the_body(source, values, exact):
    """It is zero in the whole body, and was refused as if its digits were lost."""
    if '*b)' in source:
        values = {**values, 'b': (1.0, 'm')}
    assert produced('S_0*' + source, values) == pytest.approx(exact, abs=1e-12)


@pytest.mark.parametrize('least', [1e-9, 1e-12])
def test_a_jump_of_the_conductivity_over_many_decades_keeps_its_digits(least):
    """1 + (q - 1)(1 + tanh u)/2 is q beyond the jump, and there 1 - 1 is all that the computer sees of it."""
    x, q = symbol('x'), sp.Rational(repr(least))
    at = np.linspace(0.025, 0.975, 20)
    for jump, exact in ((sp.tanh(50 * x - 15), np.tanh(50 * at - 15)), ((x - sp.Rational(3, 10)) / sp.Abs(x - sp.Rational(3, 10)), np.sign(at - 0.3))):
        best, part, _ = kept(1 + (q - 1) * (1 + jump) / 2, [{'x': at}], {}, {'x': (0.0, 1.0)}, everywhere=True)
        beyond = 1 / (1 + np.exp(2 * (50 * at - 15))) if jump.has(sp.tanh) else (1 - exact) / 2
        np.testing.assert_allclose(evaluate(best, {'x': at}), least * (1 - beyond) + beyond, rtol=1e-9)
        assert part < 1e-9


def test_an_error_that_cannot_be_told_is_not_nothing():
    """(log(1 + exp(a + g x)) - log(1 + exp(a)))/g is x/b for a large a, and was published as zero: exp(a) has no number."""
    x, a, g = symbol('x'), symbol('a'), symbol('g')
    at, data = np.linspace(0.025, 0.975, 20), {'a': 1000.0, 'g': 1e-14}
    form = (sp.log(1 + sp.exp(a + g * x)) - sp.log(1 + sp.exp(a))) / g
    best, part, _ = kept(form, [{'x': at, **data}], data, {'x': (0.0, 1.0), **data})
    np.testing.assert_allclose(evaluate(best, {'x': at, **data}), at, rtol=1e-9)
    assert part < 1e-9


def test_an_expression_that_is_right_comes_back_as_it_is():
    x = symbol('x')
    for form in (1 + x, sp.exp(-x), sp.tanh(5 * x - 2) + 3, (1 + (x - 2) / sp.Abs(x - 2)) + 5 * x):
        assert kept(form, [{'x': np.linspace(0.025, 0.975, 20)}], {}, {'x': (0.0, 1.0)})[0] is form


def test_terms_that_balance_are_zero():
    """0.1*3 - 0.3 is 5e-17 to the computer."""
    assert abs(produced('S_1*g-S_2', {'S_1': (0.1, 'W/m3'), 'g': (3.0, '1'), 'S_2': (0.3, 'W/m3')})) < 1e-15


def test_the_tail_of_a_smooth_function_is_zero():
    assert _without_tails(np.array([[1e-250, 1e-3, 1e-210]])).tolist() == [[0.0, 1e-3, 0.0]]


def test_a_source_without_a_finite_amount_is_refused():
    refused('not_integrated', lambda: heated('S_0*(w/x)^2', {'S_0': 1.0, 'w': 0.01}, 20))


def test_bounds_and_means_of_random_expressions():
    x, a, b = map(symbol, ('x', 'a', 'b'))
    chance = np.random.default_rng(8)
    for expression in (sp.exp(-(x / b) ** 2) * sp.exp(-(a / b) ** 2) * sp.exp(2 * a * x / b ** 2), x ** 3 - a * x + b, sp.tanh((x - a) / b), sp.sin(5 * x) * sp.log(4 + x) + sp.cosh(x), sp.sqrt((x - a) ** 2 + b ** 2),
                       sp.Abs(x - a) * sp.exp(x), gathered(sp.exp(x / b) / (sp.exp(a / b) + sp.exp(x / b))), steps((1 + (x - a) / sp.Abs(x - a)) / 2), 1 / (1 + (x / b) ** 2), sp.tan(x / 3)):
        for _ in range(12):
            data, low, width = {'a': chance.uniform(-2, 2), 'b': 10 ** chance.uniform(-2, 0.3)}, chance.uniform(-2, 1), 10 ** chance.uniform(-2, 0.3)
            values = evaluate(expression, {**data, 'x': np.linspace(low, low + width, 400)})
            low_bound, high_bound = bounds(expression, {**data, 'x': (low, low + width)}, slopes_of(expression, ['x']))
            slack = 1e-9 * (1 + np.max(np.abs(values)))
            assert low_bound - slack <= np.min(values) and np.max(values) <= high_bound + slack, (expression, data, low, width)
            (found,) = means([expression], data, {'x': np.array([low])}, {'x': np.array([low + width])}, 'test')
            points = sorted(p for p in (data['a'], *(data['a'] + s * data['b'] for s in (-3, -1, 1, 3)), *(s * data['b'] for s in (-3, -1, 0, 1, 3))) if low < p < low + width)
            exact = quad(lambda z: float(evaluate(expression, {**data, 'x': z})), low, low + width, points=points or None, limit=500, epsabs=1e-13, epsrel=1e-12)[0] / width
            assert found[0] == pytest.approx(exact, rel=2e-6, abs=1e-6 * float(np.mean(np.abs(values))) + 1e-12), (expression, data, low, width)


def test_what_one_balance_loses_another_receives_with_position():
    """Rates that depend on position, k(x) + k'(x) and its two parts, integrated in one partition: the amounts still cancel."""
    x, w = map(symbol, ('x', 'w'))
    edges = np.linspace(0, 1, 21)
    one, two = sp.exp(-sp.Abs(x - 0.31) / w), 3 / (1 + ((x - sp.Rational(7, 10)) / w) ** 2)
    found = means([-one - two, one, two], {'w': 1e-3}, {'x': edges[:-1]}, {'x': edges[1:]}, 'test')
    assert np.max(np.abs(found.sum(axis=0)) / np.abs(found[0])) < 1e-13


# --- a flux coefficient that changes inside a cell ---------------------------------------------------------------------


PLATE = {'k_0': (1.0, 'W/(m*K)'), 'k_1': (1e2, 'W/(m*K)'), 'y_0': (0.0512, 'm'), 'w': (1e-4, 'm'), 'x_m': (0.05, 'm'), 's_x': (0.03, 'm'), 'slope': (0.3, '1'), 'h_e': (50.0, 'W/(m2*K)'), 'T_h': (400.0, 'K'), 'T_e': (300.0, 'K')}


def plate(conductivity, cells=(20, 20), exchange=False, **changed):
    """10 x 10 cm between 400 K at the left and 300 K at the right, closed above and below."""
    names = [n for n in PLATE if n in conductivity or n in ('T_h', 'T_e') or exchange and n == 'h_e']
    model = Deduction(sizes=('10', '10'), conductivity=conductivity, parameters=[(n, PLATE[n][1]) for n in names])
    if exchange:
        model.convection_on('left', 'h_e', 'T_h')
        model.convection_on('right', 'h_e', 'T_e')
    else:
        model.temperature_on('left', 'T_h')
        model.temperature_on('right', 'T_e')
    model.gradient_on('bottom')
    model.gradient_on('top')
    return run(model, cells, {n: (changed.get(n, PLATE[n][0]), PLATE[n][1]) for n in names})


def limited(result):
    """The sides whose total has no estimate."""
    return {s['id'] for s in report(result)['sides'] for c in s['conditions'] if c['meshDependent']}


@pytest.mark.parametrize('k_1, w', [(1e2, 1e-4), (1e4, 1e-5), (1e6, 1e-7), (9.0, 1e-3)])
def test_a_film_that_conducts_along_the_flow_adds_its_conductance(k_1, w):
    """Much thinner than a cell: the paths of the film and of the rest are beside each other, not one after the other."""
    result = plate('k_0+k_1*exp(-abs(y-y_0)/w)', k_1=k_1, w=w)
    exact = 1e3 * (0.1 + k_1 * w * (2 - math.exp(-0.0512 / w) - math.exp(-0.0488 / w)))
    assert float(of(result, 'total:T:right')) == pytest.approx(exact, rel=1e-5) and not limited(result)


def test_a_film_across_the_flow_and_a_product_of_both():
    across = plate('k_0/(1+k_1/k_0*exp(-abs(x-y_0)/w))', k_1=1e4, w=1e-5)
    assert float(of(across, 'total:T:right')) == pytest.approx(10 / (0.1 + 1e4 * 2e-5), rel=1e-5) and not limited(across)
    both = plate('k_0*(1+k_1/k_0*exp(-abs(y-y_0)/w))/(1+k_1/k_0*exp(-abs(x-y_0)/w))')
    assert float(of(both, 'total:T:right')) == pytest.approx(100 * (0.1 + 1e2 * 2e-4) / (0.1 + 1e2 * 2e-4), rel=1e-5) and not limited(both)


@pytest.mark.parametrize('conductivity, k_1, w', [
    ('k_0+k_1*exp(-abs(y-y_0)/w-((x-x_m)/s_x)^4)', 1e5, 1e-5),         # a film that stops inside
    ('k_0+k_1*exp(-abs(y-y_0-slope*(x-x_m))/w)', 1e2, 1e-4),           # a slanted film
    ('k_0+k_1*exp(-((x-x_m)^2+(y-y_0)^2)/w^2)', 1e4, 1e-3),            # a grain
])
def test_what_passes_a_cell_in_two_directions_is_said_to_be_between_limits(conductivity, k_1, w):
    result = plate(conductivity, k_1=k_1, w=w)
    assert limited(result) == {'left', 'right'} == set(noted(result)['uneven_data'])
    least, most = 100.0, 100 + 1e3 * k_1 * 2 * w * 1.1
    assert least < float(of(result, 'total:T:right')) < most
    leer_resultados(result)


def test_a_smooth_coefficient_of_both_coordinates_keeps_its_estimate():
    """The mesh follows it: no notice, and the difference with a finer mesh is inside the estimate."""
    shape = 'k_0+k_1*exp(-((x-x_m)^2+(y-y_0)^2)/w^2)'
    coarse, fine = (plate(shape, cells, k_1=4.0, w=0.03) for cells in ((20, 20), (90, 90)))
    assert not limited(coarse) and 'uneven_data' not in noted(coarse)
    assert abs(float(of(coarse, 'total:T:right') - of(fine, 'total:T:right'))) <= report(coarse)['errorEstimate']['fields']['T']['sides']['right']


def test_a_film_that_ends_at_an_exchange_is_held_back_by_it():
    result = plate('k_0+k_1*exp(-abs(y-y_0)/w)', exchange=True, k_1=1e4, w=1e-5)
    assert limited(result) == {'left', 'right'}
    free = plate('k_0+k_1*exp(-abs(y-y_0)/w)', exchange=True, k_1=1e4, w=1e-5, h_e=1e-3)      # the exchange alone decides
    assert not limited(free) and float(of(free, 'total:T:right')) == pytest.approx(100 * 0.1 * 1e-3 / 2, rel=1e-3)


def test_an_exchange_beside_an_insulating_film():
    """The film takes away its width, 2 w ln(k_1/k_0) where it stops the flow. K and the exchange cancel in the condition although exp(5000) has no number."""
    result = plate('k_0/(1+k_1/k_0*exp(-abs(y-y_0)/w))', exchange=True, k_1=1e4, w=1e-5, h_e=50.0)
    # A dense solver of the reviewer, on a mesh fitted to the film, gives 71.31 W/m; without the film it is 100 K/(2/h + L/k_0) times 0.1 m.
    assert float(of(result, 'total:T:right')) == pytest.approx(71.31, rel=2e-3) and float(of(result, 'total:T:right')) < 100 / (2 / 50 + 0.1) * 0.1


def test_data_of_position_need_the_sizes_of_the_cells():
    data = object.__new__(Data)
    data.problem = SimpleNamespace(axes=('x',))
    with pytest.raises(SpatialError) as error:
        data.means([symbol('x')], {}, np.zeros((2, 1)), None, 'k_0')
    assert error.value.code == 'unknown_cell_shape'


def test_a_proportion_of_opposite_exponentials():
    u, k = sp.symbols('u k', positive=True)
    assert proportion(k / (1 + 7 * sp.exp(-u)) * 3, -k * sp.exp(u) / (7 + sp.exp(u))) == -3
    assert sp.simplify(proportion(sp.exp(u) + 1, sp.exp(-u)) - sp.exp(u) * (sp.exp(u) + 1)) == 0


def test_a_narrow_peak_over_a_base_is_seen():
    x = symbol('x')
    found = means([1 + 2.9 * sp.exp(-((x - 0.137) / 0.02) ** 2)], {}, {'x': np.array([0.0])}, {'x': np.array([1.0])}, 'test')
    assert found[0, 0] == pytest.approx(1 + 2.9 * 0.02 * math.sqrt(math.pi), rel=2e-6)


# --- layers -----------------------------------------------------------------------------------------------------------


def consumed(c_2, rate, sizes=('10',), cells=20, exchange=False, **options):
    model = Species(sizes=sizes, consumed='k_r*rho', parameters=(('k_r', RATE), ('c_1', KG), ('c_2', KG)) + ((('h_m', SPEED),) if exchange else ()))
    model.convection_on('left', 'h_m', 'c_1') if exchange else model.temperature_on('left', 'c_1')
    model.temperature_on('right', 'c_2') if c_2 else model.gradient_on('right')
    for side in ('bottom', 'top')[:2 * len(sizes) - 2]:
        model.gradient_on(side)
    return run(model, cells, {D: (1e-6, DIFF), 'k_r': (rate, RATE), 'c_1': (1.0, KG), **({'c_2': (c_2, KG)} if c_2 else {}), **({'h_m': (1e-2, SPEED)} if exchange else {})}, **options)


@pytest.mark.parametrize('c_2', [2.0, 150.0, 1e5])
@pytest.mark.parametrize('options', [{}, {'exchange': True}, {'sizes': ('10', '10'), 'cells': (20, 5)}])
def test_a_layer_is_told_whatever_the_field_is_elsewhere(c_2, options):
    result = consumed(c_2, 10.0, **options)
    assert noted(result)['reaction_layer'] == ['left', 'right']


def test_a_layer_beside_a_large_production_far_away():
    model = Species(sizes=('10',), produced='g_0*exp(-(L-x)/w)', consumed='k_r*rho', parameters=(('g_0', 'kg/(m3*s)'), ('L', 'm'), ('w', 'm'), ('k_r', RATE), ('c_1', KG)))
    model.temperature_on('left', 'c_1')
    model.gradient_on('right')
    result = run(model, 20, {D: (1e-6, DIFF), 'k_r': (10.0, RATE), 'c_1': (1.0, KG), 'g_0': (5e3, 'kg/(m3*s)'), 'L': (0.1, 'm'), 'w': (0.01, 'm')})
    assert noted(result)['reaction_layer'] == ['left']


@pytest.mark.parametrize('cells, ratio', [(4, '1000'), (6, '1000'), (10, '100'), (20, '1')])
def test_without_a_notice_the_estimate_covers_the_error(cells, ratio):
    told = 0
    for rate in np.logspace(-4, 6, 21):
        result, m = consumed(None, float(rate), cells=cells, ratios={'x': ratio}), math.sqrt(rate / 1e-6)
        estimate = report(result)['errorEstimate']['fields'][RHO]
        if noted(result):
            told += 1
            continue
        exact = cell_means(result, lambda x: np.exp(-m * x) * (1 + np.exp(-2 * m * (0.1 - x))) / (1 + math.exp(-0.2 * m)))
        assert np.max(np.abs(of(result, 'field:' + RHO) - exact)) <= estimate['maximum'] + 1e-12
        assert abs(float(of(result, 'total:' + RHO + ':left')) + 1e-6 * m * math.tanh(0.1 * m)) <= estimate['sides']['left'] + 1e-18
    assert 0 < told < 21


# --- extreme data, and the reader -------------------------------------------------------------------------------------


@pytest.mark.parametrize('change', [{'S_0': (1e300, 'W/m3')}, {'S_0': (1e308, 'W/m3')}, {'k': (1e-300, 'W/(m*K)')}])
def test_numbers_too_large_are_refused_with_their_reason(change):
    model = Deduction(sizes=('10',), source='S_0', parameters=(('S_0', 'W/m3'), ('T_w', 'K')))
    model.temperature_on('left', 'T_w')
    model.gradient_on('right')
    refused('not_finite', lambda: run(model, 10, {'S_0': (1e3, 'W/m3'), 'T_w': (300.0, 'K'), 'k': (1.0, 'W/(m*K)'), **change}))


def test_a_half_integer_power_through_the_program():
    result = heated('S_0*((R^2+x^2)/R^2)^49.5', {'S_0': 1.0, 'R': 1e-4}, (20,), sizes=('0.01',))
    exact = 1e-4 * quad(lambda u: (1 + u * u) ** 49.5, 0, 1, epsabs=0, epsrel=1e-11)[0]
    assert float(of(result, 'production:T')) == pytest.approx(exact, rel=1e-6)


def test_the_reader_refuses_a_repeated_notice_and_a_flow_against_the_values():
    result = consumed(3.0, 10.0)

    def altered(change):
        other = copy.deepcopy(result)
        change(other['procedencia']['spatial'], {s['id']: s for s in other['series']})
        with pytest.raises(ErrorResultados):
            leer_resultados(other)
    altered(lambda spatial, series: spatial['notices'].append(copy.deepcopy(spatial['notices'][0])))
    altered(lambda spatial, series: series['side_value:' + RHO + ':left'].update(valores=-77.0))


def test_bounds_hold_for_numbers_that_cannot_be_written():
    """Bounds and values of powers, products and exponentials against 60 digits, where a factor alone is zero or infinite to the computer."""
    mpmath, random = pytest.importorskip('mpmath'), np.random.default_rng(1)
    x, a, b = (sp.Symbol(n, real=True) for n in 'xab')
    forms = [a * (x / (3600 * b)) ** 100, a * (x / (3600 * b)) ** 100 * (1 - x / (7 * b)), -(x / (1000 * b)) ** 201, (x / (3600 * b)) ** -90, a * ((x - b) / (4000 * b)) ** 101,
             a * (x / (3600 * b)) ** 100 * sp.exp(-x / b), sp.exp(700 - x) * (x / (50 * b)) ** 150, sp.Integer(10) ** 400 * sp.exp(-x), 1 / (1 + (x / (3600 * b)) ** 100), (x * a) ** 100 * (b / x) ** 99]
    with mpmath.workdps(60), np.errstate(all='ignore'):
        for form in forms:
            exact = sp.lambdify((a, b, x), form, 'mpmath')
            for _ in range(40):
                p, q, low = float(10 ** random.uniform(-3, 6)), float(10 ** random.uniform(-1, 1)), 10 ** random.uniform(-3, 3.7)
                high = low * (1 + 10 ** random.uniform(-8, 1.5))
                least, most = (float(v) for v in bounds(form, {'a': np.float64(p), 'b': np.float64(q), 'x': (np.float64(low), np.float64(high))}))
                for at in np.linspace(low, high, 5):
                    value = exact(mpmath.mpf(p), mpmath.mpf(q), mpmath.mpf(float(at)))
                    slack = abs(value) * 1e-9 + mpmath.mpf(10) ** -300
                    assert least <= value + slack and value - slack <= most, (form, p, q, at)
                    if 1e-290 < abs(value) < 1e290:
                        assert float(evaluate(form, {'a': p, 'b': q, 'x': np.float64(at)})) == pytest.approx(float(value), rel=1e-9)


@pytest.mark.parametrize('ratio', [1e-2, 1e-5, 1e-6, 1e-8])
@pytest.mark.parametrize('place, cells', [(0.05, 20), (0.05, 40), (0.025, 16), (0.03, 40), (0.052, 20)])
def test_two_materials_written_as_a_step_of_the_flux_coefficient(place, cells, ratio):
    """Their resistances add. The place may be a face of the mesh, which is not zero to the last digit there, or be inside a cell."""
    k, x, x_0, q = (symbol(n) for n in ('k', 'x', 'x_0', 'q'))
    written = k * (1 + (q - 1) * (1 + (x - x_0) / sp.Abs(x - x_0)) / 2)
    edges = np.linspace(0, 0.1, cells + 1)
    found = means([1 / written], {'k': 10.0, 'x_0': place, 'q': ratio}, {'x': edges[:-1]}, {'x': edges[1:]}, 'K', body=False)[0]
    assert np.mean(found) * 0.1 == pytest.approx((place + (0.1 - place) / ratio) / 10, rel=1e-9)


def test_steps_multiplied_out_are_found_again():
    """Another form is always the same function: with many digits, at places of both sides of every step."""
    t, x, y, a, b, w = (symbol(n) for n in 'txyabw')
    for step in (lambda u: (1 + u / sp.Abs(u)) / 2, lambda u: (1 + sp.Abs(u) / u) / 2):
        in_time, in_x, in_y = step(t - a) - step(t - b), step(x - a) - step(x - b), step(y - a)
        tent = 1 - sp.Abs(x - a) / w
        for expression in (in_time * in_x, in_time * in_x * in_y, in_time + in_x, in_time * step(tent) * tent):
            for written in (expression, sp.expand(expression), sp.together(expression)):
                found = steps(written)
                assert not any(p.exp.is_negative and p.base.has(t, x, y) for p in found.atoms(sp.Pow)), found
                for values in np.random.default_rng(3).uniform(-0.5, 1.5, (20, 3)):
                    point = {**dict(zip('txy', values)), 'a': 0.3, 'b': 0.7, 'w': 0.25}
                    assert exactly(found - written, point) in (0, None) or abs(exactly(found, point) - exactly(written, point)) < 1e-30


def test_an_exponential_with_long_numbers_is_one_number():
    """As a power of exp(t/13957), of degree 1000, its factors took minutes."""
    t, x = symbol('t'), symbol('x')
    u = sp.Rational(500, 6979) * t - sp.Rational(3182, 997)
    wave = 1 / (1 + sp.exp(sp.Rational(61002, 13957) - 1000 * t / 13957))
    written = (sp.Abs(u) + u) / 2 * (1 + x) + wave * (1 + sp.Abs(u) / u)
    begun = time.perf_counter()
    found = steps(written)
    assert time.perf_counter() - begun < 10
    assert abs(exactly(found, {'t': 60, 'x': 0.05}) - exactly(written, {'t': 60, 'x': 0.05})) < 1e-30


def test_a_term_without_limit_says_what_to_change():
    with pytest.raises(SpatialError, match='a region of the mesh') as error:
        heated('S_0*x_0/x', {'S_0': 1.0, 'x_0': 0.05}, 20)
    assert error.value.code == 'not_integrated'


@pytest.mark.parametrize('sizes, cells', [(('10',), 20), (('10', '10'), (20, 20))])
@pytest.mark.parametrize('g, w, told', [(1e3, 1e-4, True), (1.0, 1e-4, True), (1e3, 2e-2, False)])
def test_a_thin_spot_beside_an_even_source_in_a_steady_plate(sizes, cells, g, w, told):
    """What is told is the datum, whatever the flux makes of it."""
    place = '+'.join('((%s-x_0)/w)^2' % a for a in 'xy'[:len(sizes)])
    model = Deduction(sizes=sizes, source='S_0*(1+g*exp(-(%s)))' % place, parameters=[('S_0', 'W/m3'), ('g', '1'), ('x_0', 'm'), ('w', 'm'), ('T_w', 'K')])
    for side in ('left', 'right', 'bottom', 'top')[:2 * len(sizes)]:
        model.temperature_on(side, 'T_w')
    result = run(model, cells, {'S_0': (1e3, 'W/m3'), 'g': (g, '1'), 'x_0': (0.0525, 'm'), 'w': (w, 'm'), 'T_w': (300.0, 'K'), 'k': (10.0, 'W/(m*K)')})
    assert ('uneven_data' in noted(result)) == told


def told(result):
    return ' '.join(n['message'] for n in result['procedencia']['spatial']['notices'] if n['code'] == 'uneven_data')


SPOT = 'exp(-((x-x_0)/w)^2)'


def body(values, produced='S_0', consumed=None, start='0', left=None, sizes=('10',), cells=20, time=(10, 's', 1, 1e-4), diffusion=1e-9):
    """A species in a closed body, or with what is given on its left side. ``time`` is None for a steady model."""
    units = {'S_0': 'kg/(m3*s)', 'k_r': RATE, 'r_0': KG, 'g': '1', 'x_0': 'm', 'w': 'm', 'b': 'm', 'c_1': KG, 'N_0': 'kg/(m2*s)'}
    model = Species(sizes=sizes, produced=produced, consumed=consumed, transient=time is not None, parameters=tuple((n, units[n]) for n in values))
    for side in ('left', 'right', 'bottom', 'top', 'back', 'front')[:2 * len(sizes)]:
        if side == 'left' and left is not None:
            (model.temperature_on if left[0] == 'value' else model.flux_on)(side, left[1])
        else:
            model.gradient_on(side)
    if time is not None:
        model.start_at(start)
    spatial = {D: (diffusion, DIFF), **{n: (v, units[n]) for n, v in values.items()}}
    return run(model, cells, spatial, time=time)


PLACE = {'x_0': 0.0325, 'w': 1e-5}


@pytest.mark.parametrize('case', [
    dict(values={'S_0': 1.0, 'g': 1.0, **PLACE}, produced='S_0*(1+g*%s)' % SPOT),
    dict(values={'S_0': 1.0, 'g': 1.0, 'b': 0.02, **PLACE}, produced='S_0*(1+x/b+g*%s)' % SPOT),                                         # on a slope
    dict(values={'S_0': 1.0, 'g': 0.3, 'b': 0.02, **PLACE, 'w': 1e-4}, produced='S_0*(1+x/b+g*%s)' % SPOT),      # lower than what the slope changes to the next cell
    dict(values={'S_0': 0.0, 'r_0': 1.0, 'k_r': 1.0, 'g': 1.0, **PLACE}, consumed='-k_r*rho', start='r_0*(1+g*%s)' % SPOT),              # that grows
    dict(values={'S_0': 1.0, 'k_r': 1.0, 'g': 1.0, **PLACE}, consumed='-k_r*rho', produced='S_0*(1+g*%s)' % SPOT),
    dict(values={'S_0': 1.0, 'k_r': 0.1, 'g': 10.0, **PLACE}, consumed='k_r*(1+g*%s)*rho' % SPOT),
    dict(values={'S_0': 1.0, 'k_r': 0.1, 'g': 10.0, **PLACE}, consumed='k_r*(1+g*%s)*rho' % SPOT, time=None),
])
def test_a_spot_thinner_than_a_cell_is_always_told(case):
    assert 'inside some cells' in told(body(**case))


@pytest.mark.parametrize('kind', ['flux', 'value'])
@pytest.mark.parametrize('g', [0.3, 10.0])
def test_a_thin_spot_along_a_side_is_told(kind, g):
    unit, spot = {'flux': 'N_0', 'value': 'c_1'}[kind], 'exp(-((y-x_0)/w)^2)'
    result = body({'S_0': 0.0, unit: 1.0, 'g': g, 'x_0': 0.0325, 'w': 1e-5}, left=(kind, '%s*(1+g*%s)' % (unit, spot)), sizes=('10', '10'), cells=(6, 20))
    assert 'what is given on left changes' in told(result) and ('may be wrong too' in told(result)) == (kind == 'value')


@pytest.mark.parametrize('sizes, cells', [(('10', '10'), (10, 10)), (('10', '10', '10'), (6, 6, 6))])
def test_a_thin_spot_on_a_slope_in_two_and_three_dimensions(sizes, cells):
    """In three dimensions the centre reached 318 where 18.3 was published, and nothing was said."""
    source = 'S_0*(1+x/b+g*exp(-(%s)/w^2))' % '+'.join('(%s-x_0)^2' % a for a in 'xyz'[:len(sizes)])
    values = {'S_0': 1.0, 'b': 0.05, 'g': 30.0, 'x_0': 0.0417, 'w': 2e-4}
    assert 'its source changes' in told(body(values, produced=source, sizes=sizes, cells=cells))
    assert not told(body({n: values[n] for n in ('S_0', 'b')}, produced='S_0*(1+x/b)', sizes=sizes, cells=cells))


def test_smooth_random_models_say_nothing():
    """Hills from one and a half cells on, over four bases, in the source, the rate and the start."""
    for seed in range(36):
        pick = random.Random(seed)
        cells, steady = pick.choice([10, 20, 40]), seed % 2 == 0
        where = pick.choice(['source', 'rate'] if steady else ['source', 'rate', 'start'])
        values = {'S_0': 1.0, 'k_r': 10 ** pick.uniform(-1, 1), 'b': 0.03, 'g': 10 ** pick.uniform(-1, 1), 'x_0': pick.uniform(0.01, 0.09), 'w': 0.1 / cells * pick.uniform(1.5, 8)}
        hill = '(1+g*%s)*%s' % (SPOT, pick.choice(['(1+x/b)', '1', '1/(1+(x/b)^2)', 'exp(-x/b)']))
        if where == 'start':
            values['r_0'] = 1.0
        values = {n: v for n, v in values.items() if n in ('S_0', 'k_r', 'r_0') or n in hill}
        result = body(values, 'S_0*' + hill if where == 'source' else 'S_0', 'k_r*rho*' + hill if where == 'rate' else 'k_r*rho', 'r_0*' + hill if where == 'start' else '0',
                      cells=cells, time=None if steady else (10, 's', 1, 1e-3), diffusion=10 ** pick.uniform(-9, -3))
        assert not told(result), (seed, where, values, hill)


def test_what_is_beyond_some_limits_is_found_or_said_not_to_be_known():
    x, w = symbol('x'), symbol('w')
    ends = {'x': np.array([0.0, 1.0])}, {'x': np.array([1.0, 2.0])}
    found, settled = beyond(1 + sp.exp(-((x - sp.Rational(1, 3)) / w) ** 2), {'w': 1e-9}, *ends, np.full(2, 0.5), np.full(2, 1.5))
    assert settled.all() and 0 < found[0] <= 0.5 and found[1] == 0


@pytest.mark.parametrize('rate', [0.1, 1.0, 10.0])
@pytest.mark.parametrize('diffusion, cells', [(1.0, 10), (1e-2, 20), (1e-4, 40)])
def test_a_closed_body_that_loses_what_it_makes(rate, diffusion, cells):
    """Nothing leaves through the sides, and what is made and what is lost add up to the rounding of both."""
    result = body({'S_0': 1.0, 'b': 1.0, 'k_r': rate}, 'S_0*(1+x/b)', 'k_r*rho', cells=cells, time=None, diffusion=diffusion)
    assert abs(float(of(result, 'production:' + RHO))) < 1e-12 and float(np.mean(of(result, 'field:' + RHO))) == pytest.approx(1.05 / rate, rel=1e-9)


@pytest.mark.parametrize('sizes, cells', [(('10',), 20), (('10', '10'), (6, 6)), (('10', '10', '10'), (4, 4, 4))])
@pytest.mark.parametrize('rate, diffusion', [(1.0, 1e-4), (0.1, 1e-2), (1e-3, 1.0)])
def test_a_closed_body_with_an_even_source_and_a_loss(sizes, cells, rate, diffusion):
    """Nothing flows, and what is made is lost where it is made: the field is S/k_r everywhere, and the balance has only the rounding of both."""
    result = body({'S_0': 1.0, 'k_r': rate}, 'S_0', 'k_r*rho', sizes=sizes, cells=cells, time=None, diffusion=diffusion)
    np.testing.assert_allclose(of(result, 'field:' + RHO), 1 / rate, rtol=1e-12)
    assert abs(float(of(result, 'production:' + RHO))) < 1e-12 and not report(result)['notices']


def test_a_sign_that_is_zero_keeps_both_sides():
    """With s = -1 the argument of the inner sign is zero, and the two halves of each side added to one half."""
    s, x, g = symbol('sign of change 1'), symbol('x'), symbol('g')
    for written in ((-(g * x + 1) * sp.Abs(s / 2 + sp.Rational(1, 2)) + 1 / (sp.exp(x) + 1)) / g, -(x + 1) * sp.Abs(g * x) + (1 + g * x) ** 3):
        for way in (-1, 1):
            point = {'x': 0.0 if not written.has(s) else 0.4, 'g': 2.0, s.name: way}
            exact = exactly(written, point)
            assert all(abs(exactly(form, point) - exact) < 1e-25 for form in _sides(written, {s.name: None}))
