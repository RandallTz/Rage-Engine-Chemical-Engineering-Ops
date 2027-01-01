"""F7-S1: steady conduction against references that do not use the code under test.

Every model that can be authored is deduced through the recorded operations; the
exact solutions are closed forms written here.
"""
import math

import numpy as np
import pytest

from core.spatial import finite_volume, prepare, resolve
from core.spatial.finite_volume import Coefficients
from core.spatial.structured import Grid, spaced_edges, to_mesh
from spatial_models import Deduction, cell_means, recipe

K, W3, W2, H = 'K', 'W/m3', 'W/m2', 'W/(m2*K)'
KAPPA = 'W/(m*K)'


def run(deduction, cells, **options):
    preview = prepare({'draft': deduction.draft, 'spatialExecution': None})
    return resolve({'draft': deduction.draft, 'spatialExecution': recipe(preview, cells, **options)})


def field(result, name='field:T'):
    return np.array(next(s['valores'] for s in result['series'] if s['id'] == name))


def centres(result):
    return np.meshgrid(*(e['valores'] for e in result['ejes']), indexing='ij')


def heats(result):
    return {s['id'].split(':')[2]: s['valores'] for s in result['series'] if s['id'].startswith('total:')}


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
    assert field(result, 'side_value:T:right') == pytest.approx(300 + flux / 10, rel=1e-12)
    assert check(result, 'maximum_principle:T') == 0


def test_one_dimensional_generation_with_convection_is_second_order():
    """k T'' + S = 0, insulated at 0, convection at L: T = T_inf + S L/h + S (L^2 - x^2)/(2k)."""
    d = Deduction(sizes=('10',), source='S_0', parameters=[('S_0', W3), ('T_inf', K), ('h', H)])
    d.gradient_on('left')
    d.convection_on('right')
    errors = []
    for cells in (8, 16, 32):
        result = run(d, cells, values={'k': (2.0, KAPPA), 'S_0': (5e3, W3), 'T_inf': (290.0, K), 'h': (25.0, H)})
        exact = lambda x: 290 + 5e3 * 0.1 / 25 + 5e3 * (0.01 - x ** 2) / 4
        errors.append(np.max(np.abs(field(result) - cell_means(result, exact))))
        # The centre is apart from the mean by h^2 |T''|/24, which the estimate does not say.
        np.testing.assert_allclose(exact(centres(result)[0]) - cell_means(result, exact), (0.1 / cells) ** 2 * 2500 / 24, rtol=1e-6)
        assert heats(result)['right'] == pytest.approx(500, rel=1e-11)       # all the generation leaves there
        assert report(result)['errorEstimate']['fields']['T']['maximum'] >= errors[-1]
    assert np.log2(errors[0] / errors[1]) == pytest.approx(2, abs=0.05) and np.log2(errors[1] / errors[2]) == pytest.approx(2, abs=0.05)


@pytest.mark.parametrize('cells, ratio', [(6, '1'), (20, '1'), (10, '10'), (20, '0.1')])
@pytest.mark.parametrize('shape', ['x/l', '(x/l)^3', 'exp(3*x/l)', 'exp(-9*x/l)', '1/(1+2*x/l)'])
def test_the_estimate_covers_the_error_of_the_mean(shape, cells, ratio):
    """T = T_0 + A f(x/l), given on both sides. The estimate covers the error of every mean, and is not more than twice as large."""
    second = {'x/l': '0', '(x/l)^3': '6*x/l', 'exp(3*x/l)': '9*exp(3*x/l)', 'exp(-9*x/l)': '81*exp(-9*x/l)', '1/(1+2*x/l)': '8/(1+2*x/l)^3'}[shape]
    d = Deduction(sizes=('10',), source='-k_s*A*(%s)/l^2' % second, parameters=[('T_w', K), ('T_e', K), ('A', K), ('k_s', KAPPA), ('l', 'm')])
    d.temperature_on('left', 'T_w')
    d.temperature_on('right', 'T_e')
    f = {'x/l': lambda s: s, '(x/l)^3': lambda s: s ** 3, 'exp(3*x/l)': lambda s: np.exp(3 * s), 'exp(-9*x/l)': lambda s: np.exp(-9 * s), '1/(1+2*x/l)': lambda s: 1 / (1 + 2 * s)}[shape]
    data = {'k': (2.0, KAPPA), 'k_s': (2.0, KAPPA), 'l': (0.1, 'm'), 'A': (50.0, K), 'T_w': (300 + 50 * f(0.0), K), 'T_e': (300 + 50 * f(1.0), K)}
    result = run(d, cells, values={n: v for n, v in data.items() if shape != 'x/l' or n not in ('k_s', 'l', 'A')}, ratios={'x': ratio})
    error, estimate = np.max(np.abs(field(result) - cell_means(result, lambda x: 300 + 50 * f(x / 0.1)))), report(result)['errorEstimate']['fields']['T']['maximum']
    assert error <= estimate + 1e-9 and estimate <= 2 * error + 1e-9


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
        errors.append(np.max(np.abs(field(result) - cell_means(result, lambda x, y: 300 + a * np.exp(p * x + r * y)))))
        heat_errors.append(abs(heats(result)['right'] - exact_right))
        assert check(result, 'balance:T') < 1e-11
        assert report(result)['errorEstimate']['fields']['T']['maximum'] >= errors[-1]
    orders = [math.log2(errors[n] / errors[n + 1]) for n in range(2)]
    assert orders[-1] == pytest.approx(2, abs=0.15), (errors, orders)
    assert max(heat_errors) < 1e-9 * abs(exact_right)          # a given flux is integrated over each face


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
    assert {s['id'] for s in report(result)['sides'] if s['conditions'][0]['meshDependent']} == {'left', 'right', 'top'}
    assert check(result, 'maximum_principle:T') == 0 and check(result, 'balance:T') < 1e-11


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

def uniform(sizes, cells):
    return Grid(tuple(spaced_edges(0.0, s, n, 1.0, [], '') for s, n in zip(sizes, cells)), np.full(cells, -1))


def solve_box(grid, diffusion, source, conditions, reaction=None):
    """``conditions``: per field, {(axis, end): (alpha, beta, gamma) at the face centres}; numbers or functions of the coordinates."""
    ends = [(n, end) for n in range(len(grid.shape)) for end in ('lower', 'upper')]
    mesh = to_mesh(grid, [(str(axis) + end, axis, end) for axis, end in ends])
    walls, owners, m = mesh.face_centres[mesh.inner:], mesh.owner[mesh.inner:], len(conditions)
    at = lambda value, points: np.broadcast_to(value(*points.T) if callable(value) else np.asarray(value, dtype=float).ravel(), len(points)).copy()
    diffusion = np.stack([at(k, mesh.centres) for k in diffusion])
    robin = np.empty((3, m, len(walls)))
    for i, rows in enumerate(conditions):
        for place, values in rows.items():
            faces = mesh.on(str(place[0]) + place[1])
            for part, value in enumerate(values):
                robin[part, i, faces] = at(value, walls[faces])
    full = np.zeros((m, m, mesh.cells)) if reaction is None else np.stack([np.stack([at(r, mesh.centres) for r in row]) for row in reaction])
    data = Coefficients(diffusion, np.stack([at(f, mesh.centres) for f in source]), full, *robin, diffusion[:, owners])
    return mesh, finite_volume.solve(mesh, data, ['u' + str(i) for i in range(m)])


def leaving(mesh, found, name, field=0):
    return float(found.flows[field, mesh.inner + mesh.on(name)].sum())


def test_convection_eigenfunction_is_second_order():
    """T - T_inf = cos(m x) cosh(m y) with m tan(m a) = h/k: insulated at x = 0 and y = 0, convection at x = a."""
    a, b, m, k = 0.3, 0.2, 4.0, 1.7
    h = k * m * math.tan(m * a)
    exact, errors = lambda x, y: 300 + 50 * np.cos(m * x) * np.cosh(m * y), []
    for n in (12, 24, 48):
        mesh, found = solve_box(uniform((a, b), (n, n)), [k], [0.0], [{(0, 'lower'): (0, 1, 0), (0, 'upper'): (h, k, h * 300), (1, 'lower'): (0, 1, 0), (1, 'upper'): (1, 0, exact)}])
        errors.append(np.max(np.abs(found.values[0] - exact(*mesh.centres.T))))
        assert leaving(mesh, found, '0upper') == pytest.approx(h * 50 * math.cos(m * a) * math.sinh(m * b) / m, rel=3 / n ** 2)
    assert math.log2(errors[1] / errors[2]) == pytest.approx(2, abs=0.1), errors


def test_random_coefficients_conserve_in_one_two_and_three_dimensions():
    """Coefficients over six decades and very unequal cells: every cell balance closes, not only the total."""
    random = np.random.default_rng(7)
    for shape in ((40,), (17, 23), (7, 9, 8)):
        grid = Grid(tuple(np.concatenate([[0.0], np.cumsum(random.uniform(0.01, 1, n))]) for n in shape), np.full(shape, -1))
        k, s = 10 ** random.uniform(-3, 3, shape), random.uniform(-1e3, 1e3, shape) + 1e4
        rows = {}
        for axis in range(len(shape)):
            rows[(axis, 'lower')] = (1, 0, random.uniform(300, 400, shape[:axis] + shape[axis + 1:]))
            rows[(axis, 'upper')] = (5.0, np.take(k, -1, axis), 5.0 * 350)
        mesh, found = solve_box(grid, [k], [s], [rows])
        assert found.balance[0] < 1e-11 and found.cell_balance[0] < 1e-11 and found.residual < 1e-14
        assert found.flows[0, mesh.inner:].sum() == pytest.approx(float(np.sum(s.ravel() * mesh.volumes)), rel=1e-9)


def test_three_dimensional_assembly_is_second_order():
    exact, errors = lambda x, y, z: 300 + np.sin(2 * x) * np.exp(y) * np.cos(z), []
    for n in (6, 12, 24):
        # div grad T = (-4 + 1 - 1)(T - 300)
        mesh, found = solve_box(uniform((1, 1, 1), (n, n, n)), [2.0], [lambda x, y, z: 8 * (exact(x, y, z) - 300)], [{(a, e): (1, 0, exact) for a in range(3) for e in ('lower', 'upper')}])
        errors.append(np.mean((found.values[0] - exact(*mesh.centres.T)) ** 2) ** 0.5)
    assert math.log2(errors[1] / errors[2]) == pytest.approx(2, abs=0.2), errors
