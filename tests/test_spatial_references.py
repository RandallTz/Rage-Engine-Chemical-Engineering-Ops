"""F7-S1: steady conduction against references that do not use the code under test.

Every model that can be authored is deduced through the recorded operations; the
exact solutions are closed forms written here.
"""
import math

import numpy as np
import pytest

from core.spatial import finite_volume, prepare, resolve
from core.spatial.mesh import Mesh, spaced_edges
from spatial_models import Deduction, recipe

K, W3, W2, H = 'K', 'W/m3', 'W/m2', 'W/(m2*K)'
KAPPA = 'W/(m*K)'


def run(deduction, cells, **options):
    preview = prepare({'draft': deduction.draft, 'spatialExecution': None})
    return resolve({'draft': deduction.draft, 'spatialExecution': recipe(preview, cells, **options)})


def field(result, name='temperature'):
    return np.array(next(s['valores'] for s in result['series'] if s['id'] == name))


def centres(result):
    return np.meshgrid(*(e['valores'] for e in result['ejes']), indexing='ij')


def heats(result):
    return {s['id'].split(':')[1]: s['valores'] for s in result['series'] if s['id'].startswith('heat:')}


def report(result):
    return result['procedencia']['spatial']


def check(result, name):
    return next(c['valor'] for c in result['verificaciones'] if c['id'] == name)


# --- one coordinate: the same code -------------------------------------------------------------------------------

def test_two_layers_with_convection_have_the_exact_interface_temperature():
    """Series resistances L1/k1 + L2/k2 + 1/h: exact on any mesh, also with unequal cells."""
    d = Deduction(sizes=('20',), varying=True, parameters=[('T_hot', K), ('T_inf', K), ('h', H)])
    d.temperature_on('left', 'T_hot')
    d.convection_on('right')
    result = run(d, 7, ratios={'x': '3'}, regions=[('steel', {'x': ['0', '5']})], fields={'k': ('0.5', {'steel': '15'}, KAPPA)},
                 values={'T_hot': (400.0, K), 'T_inf': (300.0, K), 'h': (10.0, H)})
    flux = 100 / (0.05 / 15 + 0.15 / 0.5 + 1 / 10)
    x = np.array(result['ejes'][0]['valores'])
    interface = 400 - flux * 0.05 / 15
    exact = np.where(x < 0.05, 400 - flux * x / 15, interface - flux * (x - 0.05) / 0.5)
    assert 0.05 in report(result)['axes'][0]['edges']
    np.testing.assert_allclose(field(result), exact, rtol=1e-12)
    assert heats(result)['right'] == pytest.approx(flux, rel=1e-11)
    assert heats(result)['left'] == pytest.approx(-flux, rel=1e-11)
    assert field(result, 'side_temperature:right') == pytest.approx(300 + flux / 10, rel=1e-12)
    assert check(result, 'maximum_principle') == 0


def test_one_dimensional_generation_with_convection_is_second_order():
    """k T'' + S = 0, insulated at 0, convection at L: T = T_inf + S L/h + S (L^2 - x^2)/(2k)."""
    d = Deduction(sizes=('10',), source='S_0', parameters=[('S_0', W3), ('T_inf', K), ('h', H)])
    d.gradient_on('left')
    d.convection_on('right')
    errors = []
    for cells in (8, 16, 32):
        result = run(d, cells, values={'k': (2.0, KAPPA), 'S_0': (5e3, W3), 'T_inf': (290.0, K), 'h': (25.0, H)})
        x = np.array(result['ejes'][0]['valores'])
        errors.append(np.max(np.abs(field(result) - (290 + 5e3 * 0.1 / 25 + 5e3 * (0.01 - x ** 2) / 4))))
        assert heats(result)['right'] == pytest.approx(500, rel=1e-11)       # all the generation leaves there
        assert report(result)['errorEstimate']['maximum'] >= errors[-1]
    assert np.log2(errors[0] / errors[1]) == pytest.approx(2, abs=0.05) and np.log2(errors[1] / errors[2]) == pytest.approx(2, abs=0.05)


# --- two coordinates ----------------------------------------------------------------------------------------------

def test_manufactured_solution_with_varying_conductivity_is_second_order():
    """T = T_0 + A exp(p x + r y), k = k_0 (1 + b x), on graded cells, with all four kinds of side condition."""
    d = Deduction(sizes=('1', '1'), unit='m', conductivity='k_0*(1+b*x)', source='-A*exp(p*x+m_y*y)*k_0*(b*p+(1+b*x)*(p^2+m_y^2))',
                  parameters=[('k_0', KAPPA), ('b', '1/m'), ('A', K), ('p', '1/m'), ('m_y', '1/m'), ('T_0', K), ('E_x', '1'), ('E_y', '1')])
    d.temperature_on('left', 'T_0+A*exp(m_y*y)')
    d.gradient_on('right', 'A*p*E_x*exp(m_y*y)')
    d.flux_on('bottom', 'k_0*(1+b*x)*A*m_y*exp(p*x)')                          # n = -y: q.n = +k dT/dy
    # Robin with coefficient k r and ambient T_0 + 2 A E_y exp(p x): -k dT/dn = k r (T - ambient).
    d.convection_on('top', 'k_0*(1+b*x)*m_y', 'T_0+2*A*E_y*exp(p*x)')
    p, r, b, a, k0 = 1.3, 0.8, 0.7, 20.0, 3.0
    data = {'k_0': (k0, KAPPA), 'b': (b, '1/m'), 'A': (a, K), 'p': (p, '1/m'), 'm_y': (r, '1/m'), 'T_0': (300.0, K), 'E_x': (math.exp(p), '1'), 'E_y': (math.exp(r), '1')}
    errors, heat_errors = [], []
    exact_right = -k0 * (1 + b) * a * p * math.exp(p) * (math.exp(r) - 1) / r
    for cells in (10, 20, 40):
        result = run(d, cells, values=data, ratios={'x': '2', 'y': '0.5'})
        x, y = centres(result)
        errors.append(np.max(np.abs(field(result) - (300 + a * np.exp(p * x + r * y)))))
        heat_errors.append(abs(heats(result)['right'] - exact_right))
        assert check(result, 'energy_balance') < 1e-11
        assert report(result)['errorEstimate']['maximum'] >= errors[-1]
    orders = [math.log2(errors[n] / errors[n + 1]) for n in range(2)]
    assert orders[-1] == pytest.approx(2, abs=0.15), (errors, orders)
    assert math.log2(heat_errors[0] / heat_errors[1]) > 1.8


def plate_series(x, y, length, height, terms=400):
    """0 on three sides and 1 on the top (separation of variables); exponentials written to avoid overflow."""
    total = np.zeros_like(x)
    for n in range(1, terms, 2):
        a = n * math.pi / length
        total += 4 / (n * math.pi) * np.sin(a * x) * (np.exp(a * (y - height)) - np.exp(-a * (y + height))) / (1 - math.exp(-2 * a * height))
    return total


def test_fourier_series_of_a_rectangle_with_one_hot_side():
    d = Deduction(parameters=[('T_c', K), ('T_h', K)])
    for side in ('left', 'right', 'bottom'):
        d.temperature_on(side, 'T_c')
    d.temperature_on('top', 'T_h')
    values = {'k': (15.0, KAPPA), 'T_c': ('20', 'degC'), 'T_h': ('120', 'degC')}
    errors = []
    for cells in ((20, 10), (40, 20), (80, 40)):
        result = run(d, cells, values=values)
        x, y = centres(result)
        away = np.minimum(x, 0.2 - x) ** 2 + (0.1 - y) ** 2 > 0.03 ** 2     # the two corners where the given temperature jumps
        errors.append(np.max(np.abs(field(result) - (293.15 + 100 * plate_series(x, y, 0.2, 0.1)))[away]))
    assert errors[-1] < 0.05 and math.log2(errors[1] / errors[2]) == pytest.approx(2, abs=0.2), errors
    assert {tuple(n['sides']) for n in report(result)['notices']} == {('left', 'top'), ('right', 'top')}
    assert {s['id'] for s in report(result)['sides'] if s['meshDependent']} == {'left', 'right', 'top'}
    assert check(result, 'maximum_principle') == 0 and check(result, 'energy_balance') < 1e-11


def test_two_materials_side_by_side_are_exact_in_two_dimensions_and_along_either_axis():
    for hot, cold, still, box in (('left', 'right', ('bottom', 'top'), {'x': ['0', '4'], 'y': ['0', '10']}), ('bottom', 'top', ('left', 'right'), {'x': ['0', '10'], 'y': ['0', '4']})):
        d = Deduction(sizes=('10', '10'), varying=True, parameters=[('T_h', K), ('T_c', K)])
        d.temperature_on(hot, 'T_h')
        d.temperature_on(cold, 'T_c')
        for side in still:
            d.gradient_on(side)
        result = run(d, (9, 9), values={'T_h': (400.0, K), 'T_c': (300.0, K)}, regions=[('copper', box)], fields={'k': ('0.2', {'copper': '400'}, KAPPA)})
        flux = 100 / (0.04 / 400 + 0.06 / 0.2)
        s = centres(result)[0 if hot == 'left' else 1]
        exact = np.where(s < 0.04, 400 - flux * s / 400, 300 + flux * (0.1 - s) / 0.2)
        np.testing.assert_allclose(field(result), exact, rtol=1e-12)
        assert heats(result)[cold] == pytest.approx(flux * 0.1, rel=1e-10) and not report(result)['notices']


def test_dividing_the_balance_by_the_conductivity_keeps_the_physical_heat():
    whole, divided = (Deduction(source='S_0', parameters=[('S_0', W3), ('T_w', K)], divide=k) for k in (None, 'k'))
    results = []
    for d in (whole, divided):
        for side in ('left', 'right', 'bottom', 'top'):
            d.temperature_on(side, 'T_w')
        results.append(run(d, (12, 6), values={'k': (4.0, KAPPA), 'S_0': (1e5, W3), 'T_w': (300.0, K)}))
    np.testing.assert_allclose(field(results[0]), field(results[1]), rtol=1e-13)
    for result in results:
        assert sum(heats(result).values()) == pytest.approx(1e5 * 0.2 * 0.1, rel=1e-11)


# --- the numerical core alone ----------------------------------------------------------------------------------

def side(name, axis, end, alpha, beta, gamma, k):
    return finite_volume.Boundary(name, axis, end, *(np.asarray(v, dtype=float) for v in (alpha, beta, gamma, k)))


def uniform(sizes, cells):
    return Mesh(tuple(spaced_edges(0.0, s, n, 1.0, [], '') for s, n in zip(sizes, cells)), np.full(cells, -1))


def test_convection_eigenfunction_is_second_order():
    """T - T_inf = cos(m x) cosh(m y) with m tan(m a) = h/k: insulated at x = 0 and y = 0, convection at x = a."""
    a, b, m, k = 0.3, 0.2, 4.0, 1.7
    h = k * m * math.tan(m * a)
    errors = []
    for n in (12, 24, 48):
        mesh = uniform((a, b), (n, n))
        x, y = mesh.centres
        found = finite_volume.solve(mesh, k, 0.0, [side('left', 0, 'lower', 0, 1, 0, k), side('right', 0, 'upper', h, k, h * 300, k), side('bottom', 1, 'lower', 0, 1, 0, k),
                                                   side('top', 1, 'upper', 1, 0, 300 + 50 * np.cos(m * x) * math.cosh(m * b), k)])
        errors.append(np.max(np.abs(found.temperature - 300 - 50 * np.outer(np.cos(m * x), np.cosh(m * y)))))
        exact = h * 50 * math.cos(m * a) * math.sinh(m * b) / m
        assert found.sides['right']['heat'] == pytest.approx(exact, rel=3 / n ** 2)
    assert math.log2(errors[1] / errors[2]) == pytest.approx(2, abs=0.1), errors


def test_random_materials_conserve_heat_in_one_two_and_three_dimensions():
    """Conductivities over six decades and very unequal cells: every cell balance closes, not only the total."""
    random = np.random.default_rng(7)
    for shape in ((40,), (17, 23), (7, 9, 8)):
        edges = tuple(np.concatenate([[0.0], np.cumsum(random.uniform(0.01, 1, n))]) for n in shape)
        mesh = Mesh(edges, np.full(shape, -1))
        k, s = 10 ** random.uniform(-3, 3, shape), random.uniform(-1e3, 1e3, shape)
        sides = []
        for axis in range(len(shape)):
            rest = shape[:axis] + shape[axis + 1:]
            low = np.take(k, 0, axis)
            sides += [side('l' + str(axis), axis, 'lower', 1, 0, random.uniform(300, 400, rest), low), side('u' + str(axis), axis, 'upper', 5.0, np.take(k, -1, axis), 5.0 * 350, np.take(k, -1, axis))]
        found = finite_volume.solve(mesh, k, s + 1e4, sides)
        assert found.balance < 1e-11 and found.cell_balance < 1e-11 and found.residual < 1e-14
        assert sum(v['heat'] for v in found.sides.values()) == pytest.approx(found.generation, rel=1e-9)


def test_three_dimensional_assembly_is_second_order():
    errors = []
    for n in (6, 12, 24):
        mesh = uniform((1, 1, 1), (n, n, n))
        x, y, z = (c.reshape(s) for c, s in zip(mesh.centres, ((-1, 1, 1), (1, -1, 1), (1, 1, -1))))
        exact = lambda x, y, z: 300 + np.sin(2 * x) * np.exp(y) * np.cos(z)
        sides = []
        for axis, name in enumerate('xyz'):
            for end, value in (('lower', 0.0), ('upper', 1.0)):
                place = [x, y, z]
                place[axis] = np.full((1, 1, 1), value)
                sides.append(side(name + end, axis, end, 1, 0, np.squeeze(exact(*place), axis), 2.0))
        # div grad T = (-4 + 1 - 1)(T - 300)
        found = finite_volume.solve(mesh, 2.0, 2.0 * 4 * (exact(x, y, z) - 300), sides)
        errors.append(np.mean((found.temperature - exact(x, y, z)) ** 2) ** 0.5)
    assert math.log2(errors[1] / errors[2]) == pytest.approx(2, abs=0.2), errors
