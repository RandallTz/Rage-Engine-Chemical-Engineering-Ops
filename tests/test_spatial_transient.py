"""F7-S2: fields that change in time, against references that do not use the code under test.

Every model that can be authored is deduced through the recorded operations; the
exact solutions are closed forms or a matrix exponential written here.
"""
import copy
import math
import re
from dataclasses import replace

import numpy as np
import pytest
import sympy as sp
from scipy.integrate import quad, solve_ivp, trapezoid
from scipy.interpolate import CubicSpline
from scipy.linalg import expm
from scipy.special import erf, erfc, erfcx

from core.cancellation import Cancelled, stoppable
from core.resultados import ErrorResultados, leer_resultados
from core.spatial import changes, execution, limits, resolve, transient
from core.spatial.errors import SpatialError
from core.spatial.expressions import symbol
from core.spatial.finite_volume import Coefficients
from core.spatial.recipe import Data
from core.spatial.structured import to_mesh
from spatial_models import FLUX, SOURCE, Deduction, Species, cell_means, recipe
from test_spatial_generality import D, DIFF, KG, RATE, RHO, preview, refused, series
from test_spatial_references import report, uniform

DENSITY = 'rho_mixture__dominio'
SOLID = {'k': (15.0, 'W/(m*K)'), 'c': (500.0, 'J/(kg*K)'), DENSITY: (6000.0, 'kg/m3')}
ALPHA = 15.0 / (500 * 6000)


def run(model, cells, values, time, **options):
    return resolve({'draft': model.draft, 'spatialExecution': recipe(preview(model), cells, values=values, time=time, **options)})


def of(result, name):
    return np.array(series(result, name))


def places(result):
    return np.meshgrid(*(a['valores'] for a in result['ejes'][1:]), indexing='ij')


def instants(result):
    return np.array(result['ejes'][0]['valores'])


def estimate(result, field='T'):
    return report(result)['errorEstimate']['fields'][field]


def check(result, name):
    return next(c['valor'] for c in result['verificaciones'] if c['id'] == name)


def unresolved(result, side, number=0):
    return next(s for s in report(result)['sides'] if s['id'] == side)['conditions'][number]['unresolved']


# --- the method alone --------------------------------------------------------------------------------------------

def test_the_method_has_the_stated_order():
    """Order conditions of Runge-Kutta methods: four for the solution, three for the comparison, and full damping of fast parts."""
    a, b, c, low = transient.STAGES, transient.WEIGHTS, transient.PLACES, transient.WEIGHTS - transient.ERROR
    third = lambda w: [w.sum() - 1, w @ c - 1 / 2, w @ c ** 2 - 1 / 3, w @ a @ c - 1 / 6]
    fourth = lambda w: [w @ c ** 3 - 1 / 4, (w * c) @ a @ c - 1 / 8, w @ a @ c ** 2 - 1 / 12, w @ a @ a @ c - 1 / 24]
    assert np.max(np.abs(third(b) + fourth(b) + third(low))) < 1e-14
    assert min(map(abs, fourth(low))) > 1e-3
    growth = lambda z: 1 + z * b @ np.linalg.solve(np.eye(5) - z * a, np.ones(5))
    assert max(abs(growth(1j * y)) for y in np.logspace(-3, 6, 400)) <= 1 + 1e-12 and abs(growth(-1e9)) < 1e-7


def march_box(grid, diffusion, capacity, source, conditions, start, times, tolerance, reaction=None, supplies=None):
    """``conditions``: per field, {(axis, end): (alpha, beta, gamma)}. Returns (mesh, frames, record)."""
    mesh = to_mesh(grid, [(str(axis) + end, axis, end) for axis in range(len(grid.shape)) for end in ('lower', 'upper')])
    m, faces = len(conditions), len(mesh.owner) - mesh.inner
    robin = np.empty((3, m, faces))
    for i, rows in enumerate(conditions):
        for (axis, end), values in rows.items():
            robin[:, i, mesh.on(str(axis) + end)] = np.array(values, dtype=float)[:, None]
    wide = lambda rows: np.stack([np.broadcast_to(np.asarray(r, dtype=float), mesh.cells).copy() for r in rows])
    k = wide(diffusion)
    full = np.zeros((m, m, mesh.cells)) if reaction is None else np.array(reaction, dtype=float)[:, :, None] * np.ones(mesh.cells)
    data, frames = Coefficients(k, wide(source), full, *robin, k[:, mesh.owner[mesh.inner:]], wide(capacity)), []
    record = transient.march(mesh, data, wide(start), np.asarray(times, dtype=float), tolerance, lambda n, f: frames.append(f), supplies and transient.Forcing(supplies))
    return mesh, frames, record


def test_steps_against_the_matrix_exponential():
    """Random materials and an uneven start: the exact solution of the discrete equations, from a matrix assembled here."""
    random, n = np.random.default_rng(5), 12
    k, c, s, u0 = 10 ** random.uniform(-1, 1, n), 10 ** random.uniform(-1, 1, n), random.uniform(-5, 5, n), random.uniform(300, 400, n)
    grid = uniform((1.0,), (n,))
    h, matrix, right = 1 / n, np.zeros((n, n)), s / n
    for i in range(n - 1):
        g = 1 / (h / 2 / k[i] + h / 2 / k[i + 1])
        matrix[np.ix_([i, i + 1], [i, i + 1])] += [[g, -g], [-g, g]]
    left, robin = k[0] / (h / 2), 1 / (h / 2 / k[-1] + 1 / 3.0)
    matrix[0, 0] += left
    matrix[-1, -1] += robin
    right[0] += left * 350
    right[-1] += robin * 320
    rate, steady = matrix / (c * h)[:, None], np.linalg.solve(matrix, right)
    errors = []
    for tolerance in (1e-4, 1e-6, 1e-8):
        _, frames, record = march_box(grid, [k], [c], [s], [{(0, 'lower'): (1, 0, 350), (0, 'upper'): (3.0, k[-1], 960)}], [u0], [0, 0.02, 0.1, 2.0], tolerance)
        exact = [steady + expm(-rate * t) @ (u0 - steady) for t in (0, 0.02, 0.1, 2.0)]
        errors.append(max(np.max(np.abs(f.solution.values[0] - e)) for f, e in zip(frames, exact)))
        assert errors[-1] < 20 * tolerance * 100
        assert record.balance[0] < 1e-12 and record.cell_balance[0] < 1e-12 and record.accumulated[0] < 1e-13
    assert errors[0] / errors[2] > 300, errors


def test_random_materials_conserve_in_every_step_in_one_two_and_three_dimensions():
    random = np.random.default_rng(11)
    for shape in ((30,), (9, 11), (5, 4, 6)):
        n = math.prod(shape)
        k, c, s = 10 ** random.uniform(-3, 3, n), 10 ** random.uniform(-3, 3, n), random.uniform(-1e3, 1e3, n)
        rows = {(a, 'lower'): (1, 0, 300 + 50 * a) for a in range(len(shape))} | {(a, 'upper'): (0, 1, 7.0) for a in range(len(shape))}
        mesh, frames, record = march_box(uniform((1.0,) * len(shape), shape), [k], [c], [s], [rows], [random.uniform(300, 400, n)], [0, 1e-3, 1.0], 1e-4)
        assert record.balance[0] < 1e-11 and record.cell_balance[0] < 1e-11 and record.accumulated[0] < 1e-12
        # What is stored is also the change of the fields, which the steps never add up by themselves.
        change = np.sum(c * mesh.volumes * (frames[-1].solution.values[0] - frames[0].solution.values[0]))
        assert frames[-1].stored[0] == pytest.approx(change, rel=1e-9)


def test_two_fields_that_turn_around_each_other_are_followed():
    """u' = -w v, v' = w u in a closed body: a circle. No steady solver accepts this coupling."""
    w, closed = 40.0, {(0, e): (0, 1, 0) for e in ('lower', 'upper')}
    times = np.linspace(0, 1, 9)
    _, frames, _ = march_box(uniform((1.0,), (3,)), [1, 1], [1, 1], [0, 0], [closed, closed], [1.0, 0.0], times, 1e-6, [[0, -w], [w, 0]])
    for t, frame in zip(times, frames):
        np.testing.assert_allclose(frame.solution.values[:, 1], [math.cos(w * t), math.sin(w * t)], atol=2e-4)


# --- heat, from the local first law --------------------------------------------------------------------------------

def test_half_space_with_a_given_value():
    """T = T_w + (T_0 - T_w) erf(x / sqrt(4 a t)), while the far side has not noticed. Second order, and the flow and the amount that entered."""
    model = Deduction(sizes=('20',), transient=True, parameters=[('T_w', 'K'), ('T_0', 'K')])
    model.temperature_on('left', 'T_w')
    model.gradient_on('right')
    model.start_at('T_0')
    values, errors = {**SOLID, 'T_w': ('100', 'degC'), 'T_0': ('20', 'degC')}, []
    for cells in (40, 80, 160):
        result = run(model, cells, values, (2, 'min', 4, 1e-7))
        t = instants(result)
        exact = [cell_means(result, lambda x: 373.15 - 80 * erf(x / math.sqrt(4 * ALPHA * s))) for s in t[1:]]
        found = [np.max(np.abs(a - b)) for a, b in zip(of(result, 'field:T')[1:], exact)]
        errors.append(found[-1])
        assert all(e <= m for e, m in zip(found, estimate(result)['maximum'][1:]))
    assert math.log2(errors[0] / errors[1]) == pytest.approx(2, abs=0.2) and math.log2(errors[1] / errors[2]) == pytest.approx(2, abs=0.1), errors
    np.testing.assert_allclose(of(result, 'total:T:left')[1:], -15 * 80 / np.sqrt(math.pi * ALPHA * t[1:]), rtol=2e-3)
    np.testing.assert_allclose(of(result, 'left:T:left')[1:], -2 * 15 * 80 * np.sqrt(t[1:] / (math.pi * ALPHA)), rtol=2e-3)
    np.testing.assert_allclose(of(result, 'stored:T'), -of(result, 'left:T:left'), rtol=1e-11)
    assert unresolved(result, 'left') == [0] and [n['code'] for n in report(result)['notices']] == ['time_layer']
    assert check(result, 'maximum_principle:T') == 0
    assert report(result)['fields'][0]['amountUnit'] == 'J/m^2'


def test_half_space_with_a_given_flux():
    """T = T_0 + 2 q/k sqrt(a t) ierfc(x / sqrt(4 a t)): second order, and the amount that entered is exact."""
    model = Deduction(sizes=('20',), transient=True, parameters=[('q_w', 'W/m2'), ('T_0', 'K')])
    model.flux_on('left', '-q_w')
    model.gradient_on('right')
    model.start_at('T_0')
    errors = []
    for cells in (40, 80, 160):
        result = run(model, cells, {**SOLID, 'q_w': (5000.0, 'W/m2'), 'T_0': (300.0, 'K')}, (2, 'min', 2, 1e-7))
        t = instants(result)
        shape = lambda z: np.exp(-z ** 2) / math.sqrt(math.pi) - z * erfc(z)
        exact = cell_means(result, lambda x: 300 + 2 * 5000 / 15 * math.sqrt(ALPHA * t[-1]) * shape(x / math.sqrt(4 * ALPHA * t[-1])))
        errors.append(np.max(np.abs(of(result, 'field:T')[-1] - exact)))
        assert errors[-1] <= estimate(result)['maximum'][-1]
        np.testing.assert_allclose(of(result, 'left:T:left'), -5000 * t, rtol=1e-11)
    assert math.log2(errors[0] / errors[1]) == pytest.approx(2, abs=0.2) and math.log2(errors[1] / errors[2]) == pytest.approx(2, abs=0.2), errors


@pytest.mark.parametrize('kind', ['value', 'exchange'])
def test_the_error_of_the_flow_is_estimated_or_the_instant_is_marked(kind):
    """On a coarse mesh the first instants cannot be right: each one is inside its estimate or in the notice."""
    model = Deduction(sizes=('20',), transient=True, parameters=[('T_w', 'K'), ('T_0', 'K'), ('h', 'W/(m2*K)')])
    model.temperature_on('left', 'T_w') if kind == 'value' else model.convection_on('left', 'h', 'T_w')
    model.gradient_on('right')
    model.start_at('T_0')
    values = {**SOLID, 'T_w': (400.0, 'K'), 'T_0': (300.0, 'K'), **({'h': (5000.0, 'W/(m2*K)')} if kind == 'exchange' else {})}
    result = run(model, 20, values, (60, 's', 60, 1e-5))
    t, marked = instants(result), unresolved(result, 'left')
    root = lambda s: 5000 / 15 * math.sqrt(ALPHA * s)
    exact = np.array([1500 / math.sqrt(math.pi * ALPHA * s) if kind == 'value' else 5e5 * erfcx(root(s)) for s in t[1:]])
    error = np.abs(of(result, 'total:T:left')[1:] + exact)
    limits = np.array(estimate(result)['sides']['left'][1:]) * 1.1
    assert marked == list(range(len(marked))) and 1 < len(marked) < 20
    assert all(e <= m for n, (e, m) in enumerate(zip(error, limits), start=1) if n not in marked)
    assert next(n for n in report(result)['notices'] if n['code'] == 'time_layer')['message'].startswith('Until t = ')


def test_slab_that_cools_by_an_exchange():
    """Series with b tan(b) = Bi, insulated at 0. The amount that left is that of the series."""
    model = Deduction(sizes=('10',), transient=True, parameters=[('T_inf', 'K'), ('T_0', 'K'), ('h', 'W/(m2*K)')])
    model.gradient_on('left')
    model.convection_on('right')
    model.start_at('T_0')
    result = run(model, 60, {**SOLID, 'T_inf': (300.0, 'K'), 'T_0': (400.0, 'K'), 'h': (300.0, 'W/(m2*K)')}, (30, 'min', 6, 1e-7))
    from scipy.optimize import brentq
    roots = np.array([brentq(lambda b: b * math.sin(b) - 2 * math.cos(b), n * math.pi, n * math.pi + math.pi / 2) for n in range(60)])
    x, t = places(result)[0], instants(result)
    parts = 4 * np.sin(roots) / (2 * roots + np.sin(2 * roots))
    for n in range(1, 7):
        decay = parts * np.exp(-roots ** 2 * ALPHA * t[n] / 0.01)
        np.testing.assert_allclose(of(result, 'field:T')[n], 300 + 100 * np.cos(np.outer(x / 0.1, roots)) @ decay, atol=0.02)
        mean = float(np.sum(decay * np.sin(roots) / roots))
        assert of(result, 'left:T:right')[n] == pytest.approx(3e6 * 0.1 * 100 * (1 - mean), rel=5e-4)


def test_rectangle_is_the_product_of_two_slabs():
    """All sides at T_w: the product of two series."""
    model = Deduction(sizes=('10', '6'), transient=True, parameters=[('T_w', 'K'), ('T_0', 'K')])
    for side in ('left', 'right', 'bottom', 'top'):
        model.temperature_on(side, 'T_w')
    model.start_at('T_0')
    slab = lambda x, size, t: sum(4 / (n * math.pi) * np.sin(n * math.pi * x / size) * math.exp(-(n * math.pi / size) ** 2 * ALPHA * t) for n in range(1, 200, 2))
    errors = []
    for cells in ((10, 6), (20, 12)):
        result = run(model, cells, {**SOLID, 'T_w': (300.0, 'K'), 'T_0': (400.0, 'K')}, (2, 'min', 2, 1e-6))
        assert report(result)['fields'][0]['amountUnit'] == 'J/m'
        errors.append(np.max(np.abs(of(result, 'field:T')[-1] - cell_means(result, lambda x, y: 300 + 100 * slab(x, 0.1, 120) * slab(y, 0.06, 120)))))
        assert errors[-1] <= estimate(result)['maximum'][-1]
    assert math.log2(errors[0] / errors[1]) == pytest.approx(2, abs=0.2), errors
    assert not {n['code'] for n in report(result)['notices']} - {'time_layer'}


def test_two_bodies_in_contact_meet_at_the_temperature_of_their_effusivities():
    """Start and conductivity by region: T_i = (e1 T1 + e2 T2)/(e1 + e2), with erfc on both sides."""
    model = Deduction(sizes=('20',), varying=True, transient=True)
    model.op('declare_function', name='T_0', unit='K', dependencies=[model.q('x')])
    for side in ('left', 'right'):
        model.gradient_on(side)
    model.start_at('T_0(x)')
    result = run(model, 200, {n: SOLID[n] for n in ('c', DENSITY)}, (30, 's', 3, 1e-6), regions=[('hot', {'x': ['0', '10']})],
                 fields={'k': ('1.5', {'hot': '15'}, 'W/(m*K)'), 'T_0': ('300', {'hot': '400'}, 'K')})
    contact = 300 + 100 * math.sqrt(10) / (math.sqrt(10) + 1)
    for n in (1, 3):
        t = instants(result)[n]
        exact = lambda x: np.where(x < 0, contact + (400 - contact) * erf(-x / math.sqrt(4 * ALPHA * t)), 300 + (contact - 300) * erfc(x / math.sqrt(0.4 * ALPHA * t)))
        assert np.max(np.abs(of(result, 'field:T')[n] - exact(places(result)[0] - 0.1))) < 0.45
        assert np.max(np.abs(of(result, 'field:T')[n] - cell_means(result, lambda x: exact(x - 0.1)))) <= estimate(result)['maximum'][n]
    np.testing.assert_allclose(of(result, 'stored:T'), 0, atol=1e-6)


def test_values_given_as_functions_of_time_and_place():
    """T = A exp(t/s + x/l) with l^2 = a s solves the equation: both ends and the start follow it, from t = 50 s on."""
    model = Deduction(sizes=('10',), transient=True, parameters=[('A', 'K'), ('s_0', 's'), ('l_0', 'm'), ('E', '1')])
    model.temperature_on('left', 'A*exp(t/s_0)')
    model.temperature_on('right', 'A*E*exp(t/s_0)')
    model.op('declare_symbol', name='G', unit='1')
    model.start_at('A*G*exp(x/l_0)', instant='5/6', unit='min')
    length, errors = math.sqrt(ALPHA * 300), []
    values = {**SOLID, 'A': (300.0, 'K'), 's_0': (300.0, 's'), 'l_0': (length, 'm'), 'E': (math.exp(0.1 / length), '1'), 'G': (math.exp(1 / 6), '1')}
    for cells in (20, 40):
        result = run(model, cells, values, (5, 'min', 5, 1e-7))
        t = instants(result)
        assert t[0] == 50 and t[-1] == 350
        errors.append(np.max(np.abs(of(result, 'field:T')[-1] - cell_means(result, lambda x: 300 * np.exp(t[-1] / 300 + x / length)))))
        assert errors[-1] <= estimate(result)['maximum'][-1]
    assert math.log2(errors[0] / errors[1]) == pytest.approx(2, abs=0.1), errors


def test_a_short_pulse_is_not_stepped_over():
    """A source that acts for 0.2 s in the middle of one interval of an hour: the step may not jump over it."""
    model = Deduction(sizes=('10',), source='S_0*exp(-((t-t_m)/w_0)^2)', transient=True, parameters=[('S_0', 'W/m3'), ('t_m', 's'), ('w_0', 's'), ('T_0', 'K')])
    model.gradient_on('left')
    model.gradient_on('right')
    model.start_at('T_0')
    result = run(model, 4, {**SOLID, 'S_0': (1e9, 'W/m3'), 't_m': (1234.5, 's'), 'w_0': (0.1, 's'), 'T_0': (300.0, 'K')}, (1, 'h', 1, 1e-6))
    made = 1e9 * 0.1 * math.sqrt(math.pi) * 0.1
    assert of(result, 'made:T')[-1] == pytest.approx(made, rel=1e-5) and of(result, 'stored:T')[-1] == pytest.approx(made, rel=1e-5)
    np.testing.assert_allclose(of(result, 'field:T')[-1], 300 + made / 3e5, rtol=1e-6)


def test_a_given_flux_heats_the_closed_body_exactly_and_the_end_is_the_steady_state():
    model = Deduction(sizes=('10', '10'), transient=True, parameters=[('q_w', 'W/m2'), ('T_0', 'K')])
    model.flux_on('left', '-q_w')
    for side in ('right', 'bottom', 'top'):
        model.gradient_on(side)
    model.start_at('T_0')
    result = run(model, (8, 3), {**SOLID, 'q_w': (2000.0, 'W/m2'), 'T_0': (300.0, 'K')}, (1, 'h', 4, 1e-6))
    np.testing.assert_allclose(of(result, 'field:T').mean(axis=(1, 2)), 300 + 2000 * instants(result) / 3e5, rtol=1e-12)
    np.testing.assert_allclose(of(result, 'stored:T'), 200 * instants(result), rtol=1e-12)
    # The same plate with a source and an exchange, for a long time and as a steady model.
    results = []
    for in_time in (True, False):
        model = Deduction(source='S_0', transient=in_time, parameters=[('S_0', 'W/m3'), ('T_inf', 'K'), ('h', 'W/(m2*K)'), ('T_w', 'K')] + [('T_0', 'K')] * in_time)
        model.temperature_on('left', 'T_w')
        model.gradient_on('right')
        model.convection_on('bottom')
        model.convection_on('top')
        values = {'k': SOLID['k'], 'S_0': (1e5, 'W/m3'), 'T_inf': (290.0, 'K'), 'h': (50.0, 'W/(m2*K)'), 'T_w': (350.0, 'K')}
        if in_time:
            model.start_at('T_0')
            results.append(run(model, (10, 5), {**values, **SOLID, 'T_0': (300.0, 'K')}, (40, 'h', 2, 1e-6)))
        else:
            results.append(resolve({'draft': model.draft, 'spatialExecution': recipe(preview(model), (10, 5), values=values)}))
    np.testing.assert_allclose(of(results[0], 'field:T')[-1], of(results[1], 'field:T'), rtol=1e-9)
    assert of(results[0], 'total:T:top')[-1] == pytest.approx(series(results[1], 'total:T:top'), rel=1e-6)
    assert abs(of(results[0], 'storing:T')[-1]) < 1e-5 * of(results[0], 'production:T')[-1]


# --- what sources and sides do in time --------------------------------------------------------------------------------

PULSE = [('S_0', 'W/m3'), ('w_0', 's'), ('t_m', 's')]
ROOT_PI = math.sqrt(math.pi)


def heated(source, values, minutes=60, intervals=1, tolerance=1e-5):
    """A closed body with a source that changes in time: the heat is the integral of the source, and the field stays uniform."""
    model = Deduction(sizes=('10',), source=source, transient=True, parameters=[('T_0', 'K')] + [p for p in PULSE if p[0] in values])
    model.gradient_on('left')
    model.gradient_on('right')
    model.start_at('T_0')
    units = {**dict(PULSE), 'S_0': 'W/m3'}
    return run(model, 4, {**SOLID, 'T_0': (300.0, 'K'), **{n: (v, units[n]) for n, v in values.items()}}, (minutes, 'min', intervals, tolerance))


@pytest.mark.parametrize('source, values, intervals, exact', [
    ('S_0*exp(-(t/w_0)^2)', {'S_0': 1e8, 'w_0': 1.0}, 1, 1e8 * ROOT_PI / 2),                       # a pulse is flat at its centre
    ('S_0*exp(-(t/w_0)^2)', {'S_0': 1e8, 'w_0': 1.0}, 10, 1e8 * ROOT_PI / 2),
    ('S_0/(1+(t/w_0)^2)^2', {'S_0': 1e8, 'w_0': 1.0}, 1, 1e8 * math.pi / 4),
    ('S_0*(w_0-abs(t-t_m)+abs(w_0-abs(t-t_m)))/(2*w_0)', {'S_0': 1e8, 'w_0': 10.0, 't_m': 1234.0}, 1, 1e9),     # a triangle
    ('S_0*(abs(t-t_m+w_0)-abs(t-t_m)-abs(t-2*w_0-t_m)+abs(t-3*w_0-t_m))/(2*w_0)', {'S_0': 1e5, 'w_0': 10.0, 't_m': 1790.0}, 1, 3e6),        # a trapezoid
    ('S_0*(abs(t)-abs(t-w_0)+w_0)/(2*w_0)', {'S_0': 1e5, 'w_0': 10.0}, 1, 1e5 * 3595),             # a ramp that holds
    ('S_0*(1+(t-t_m)/abs(t-t_m))/2', {'S_0': 1e5, 't_m': 1234.0}, 1, 1e5 * (3600 - 1234)),         # an ideal step
    ('S_0/(1+exp(-(t-t_m)/w_0))', {'S_0': 1e5, 'w_0': 10.0, 't_m': 1234.0}, 1, 1e5 * (3600 - 1234)),
    ('S_0*exp((t-t_m)/w_0)/(1+exp((t-t_m)/w_0))', {'S_0': 1e5, 'w_0': 10.0, 't_m': 3000.0}, 1, 1e5 * 600),
    ('S_0*(exp(-((t-t_m)/w_0)^2)+exp(-((t-2*t_m)/w_0)^2))', {'S_0': 1e7, 'w_0': 10.0, 't_m': 1500.0}, 2, 2e8 * ROOT_PI),
])
def test_no_change_of_a_source_is_stepped_over(source, values, intervals, exact):
    result = heated(source, values, intervals=intervals)
    warmer = exact / 3e6
    found, estimated = of(result, 'field:T')[-1][0] - 300, estimate(result)['maximum'][-1]
    assert found == pytest.approx(warmer, rel=1e-4)
    assert abs(found - warmer) <= estimated + 1e-9 * warmer
    assert of(result, 'made:T')[-1] == pytest.approx(exact * 0.1, rel=1e-4)


SMOOTH = 'S_0*(sqrt((t-t_m+w_0)^2+e_0^2)-sqrt((t-t_m)^2+e_0^2)-sqrt((t-2*w_0-t_m)^2+e_0^2)+sqrt((t-3*w_0-t_m)^2+e_0^2))/(2*w_0)'


@pytest.mark.parametrize('tolerance', [1e-3, 1e-5])
def test_roots_that_bend_are_not_stepped_over_when_the_halves_start_apart(tolerance):
    """Two halves at 400 and 300 K that mix long before a short trapezoid with round corners. All of it is counted: 360 K at the end, and not 350 K."""
    model = Deduction(sizes=('10',), source=SMOOTH, transient=True, parameters=[('S_0', 'W/m3'), ('w_0', 's'), ('t_m', 's'), ('e_0', 's')])
    model.op('declare_function', name='T_0', unit='K', dependencies=[model.q('x')])
    model.gradient_on('left')
    model.gradient_on('right')
    model.start_at('T_0(x)')
    result = run(model, 10, {**SOLID, 'S_0': (1e6, 'W/m3'), 'w_0': (10.0, 's'), 't_m': (20000.0, 's'), 'e_0': (0.1, 's')}, (10, 'h', 4, tolerance),
                 regions=[('half', {'x': ['0', '5']})], fields={'T_0': ('300', {'half': '400'}, 'K')})
    np.testing.assert_allclose(of(result, 'field:T')[-1], 360, atol=1e-4)
    assert of(result, 'made:T')[-1] == pytest.approx(3e6, rel=1e-5)


@pytest.mark.parametrize('source, values, seconds, intervals, exact', [
    ('S_0*(abs(t-t_m)+t-t_m)/(2*t_m)', {'S_0': 1e8, 't_m': 0.2}, 0.6, 3, 1e8 * 0.16 / 0.4),        # the turn is one rounding away from a result
    ('S_0*(abs(t-t_m)+t-t_m)/(2*t_m)', {'S_0': 1e8, 't_m': 0.05}, 0.6, 12, 1e8 * 0.55 ** 2 / 0.1),
    ('S_0*sqrt(abs(t-t_m)/t_m)', {'S_0': 1e4, 't_m': 1234.0}, 3600, 1, 1e4 * 1234 * 2 / 3 * (1 + (2366 / 1234) ** 1.5)),
    ('S_0*sqrt((t-t_m+abs(t-t_m))/t_m)', {'S_0': 1e4, 't_m': 1234.0}, 3600, 1, 1e4 * 1234 * 2 / 3 * math.sqrt(2) * (2366 / 1234) ** 1.5),
    ('S_0*(abs(t-t_m)/t_m)^(1/3)', {'S_0': 1e5, 't_m': 1234.0}, 3600, 1, 1e5 * 1234 * 0.75 * (1 + (2366 / 1234) ** (4 / 3))),
    ('S_0*(1+(w_0-abs(t-t_m))/abs(w_0-abs(t-t_m)))/2', {'S_0': 1e5, 'w_0': 5.0, 't_m': 1234.0}, 3600, 1, 1e6),      # on for ten seconds
    ('S_0*w_0*log(1+exp((t-t_m)/w_0))/t_m', {'S_0': 1e5, 'w_0': 1.0, 't_m': 1234.0}, 3600, 1, 1e5 * 2366 ** 2 / 2 / 1234),      # exp(2366)
    ('S_0*(exp(1)*(t/t_m)*exp(-t/t_m))^100', {'S_0': 1e6, 't_m': 1620.0}, 360000, 1, 1e6 * 1620 * math.exp(100 + math.lgamma(101) - 101 * math.log(100))),
])
def test_forms_that_were_refused_or_lost_are_followed(source, values, seconds, intervals, exact):
    result = heated(source, values, minutes=seconds / 60, intervals=intervals)
    assert of(result, 'field:T')[-1][0] - 300 == pytest.approx(exact / 3e6, rel=1e-4)
    assert of(result, 'made:T')[-1] == pytest.approx(exact * 0.1, rel=1e-4)


def test_an_ideal_pulse_too_short_for_the_duration_is_refused():
    pulse = 'S_0*(1+(t-t_m)/abs(t-t_m))/2-S_0*(1+(t-t_m-w_0)/abs(t-t_m-w_0))/2'
    with pytest.raises(SpatialError) as caught:
        heated(pulse, {'S_0': 1e17, 'w_0': 1e-9, 't_m': 1234.0})
    assert caught.value.code == 'too_short_change'
    assert of(heated(pulse, {'S_0': 1e8, 'w_0': 0.01, 't_m': 1234.0}), 'made:T')[-1] == pytest.approx(1e5, rel=1e-6)


def test_a_slow_change_that_is_already_over_does_not_limit_the_steps():
    result = heated('S_0/(1+exp(-(t-t_m)/w_0))', {'S_0': 1e5, 'w_0': 1.0, 't_m': 1234.0})
    assert report(result)['time']['steps'] < 400


def test_two_counts_of_what_a_source_supplies_must_agree(monkeypatch):
    """The last defence: if the steps passed over a pulse, the counts of its amount differ, and nothing is published."""
    attempt = transient._Walk.attempt

    def careless(self, at, step, level, tolerance):
        return min(attempt(self, at, step, level, tolerance)[0], 1.0), attempt(self, at, step, level, tolerance)[1]
    monkeypatch.setattr(changes.Watch, 'allows', lambda *_: True)
    monkeypatch.setattr(transient._Walk, 'attempt', careless)
    with pytest.raises(SpatialError) as caught:
        heated('S_0*exp(-((t-t_m)/w_0)^2)', {'S_0': 1e8, 'w_0': 40.0, 't_m': 1234.0})
    assert caught.value.code == 'not_accurate'


def test_a_source_that_changes_with_place_and_time_together_is_a_mean_of_each_cell():
    """A narrow peak that moves: what a closed body receives is its integral, whatever the cells."""
    model = Deduction(sizes=('10',), source='S_0*exp(-((x-v*t)/b)^2)', transient=True, parameters=[('T_0', 'K'), ('S_0', 'W/m3'), ('v', 'm/s'), ('b', 'm')])
    model.gradient_on('left')
    model.gradient_on('right')
    model.start_at('T_0')
    result = run(model, 5, {**SOLID, 'T_0': (300.0, 'K'), 'S_0': (1e8, 'W/m3'), 'v': (1e-3, 'm/s'), 'b': (1e-3, 'm')}, (100, 's', 4, 1e-5))
    x, t = np.linspace(0, 0.1, 2001), np.linspace(0, 100, 2001)
    exact = trapezoid(trapezoid(1e8 * np.exp(-((x[:, None] - 1e-3 * t) / 1e-3) ** 2), t, axis=1), x)
    assert of(result, 'made:T')[-1] == pytest.approx(exact, rel=1e-4)
    assert 'uneven_data' in {n['code'] for n in report(result)['notices']}


MIXED = {'S_0': 'W/m3', 'x_0': 'm', 'b': 'm', 'v': 'm/s', 't_m': 's', 'w_0': 's', 'T_0': 'K'}


def placed(source, values, seconds, cells=20, intervals=2, tolerance=1e-5, sizes=('10',)):
    """A closed body at 300 K with a source that depends on place and time."""
    model = Deduction(sizes=sizes, source=source, transient=True, parameters=[('T_0', 'K')] + [(n, MIXED[n]) for n in values])
    for side in ('left', 'right', 'bottom', 'top', 'back', 'front')[:2 * len(sizes)]:
        model.gradient_on(side)
    model.start_at('T_0')
    return run(model, cells, {**SOLID, 'T_0': (300.0, 'K'), **{n: (v, MIXED[n]) for n, v in values.items()}}, (seconds, 's', intervals, tolerance))


def amount(shape, seconds):
    """The integral of a source over 10 cm and the duration, by fine sums of values."""
    x, t = np.linspace(0, 0.1, 4001)[:, None], np.linspace(0, seconds, 40001)
    return trapezoid(sum(trapezoid(shape(x, t[k:k + 2001]), t[k:k + 2001], axis=1) for k in range(0, 40000, 2000)), x.ravel())


@pytest.mark.parametrize('source, values, seconds, shape', [
    # A pulse in time and a peak in place in one exponential. The constant of the square is exp(-567), and is not lost.
    ('S_0*exp(-((x-x_0)/b)^2-((t-t_m)/w_0)^2)', {'x_0': 0.033, 'b': 0.01, 't_m': 50.0, 'w_0': 2.1}, 100, lambda x, t: np.exp(-((x - 0.033) / 0.01) ** 2 - ((t - 50) / 2.1) ** 2)),
    ('S_0*exp(-((x-x_0)/b)^2)*exp(-((t-t_m)/w_0)^2)', {'x_0': 0.033, 'b': 0.01, 't_m': 50.0, 'w_0': 1.5}, 100, lambda x, t: np.exp(-((x - 0.033) / 0.01) ** 2 - ((t - 50) / 1.5) ** 2)),
    ('S_0*exp(-((x-x_0)/b)^2)*(exp(-((t-t_m)/w_0)^2)+exp(-((t-t_m/5)/w_0)^2))', {'x_0': 0.033, 'b': 0.01, 't_m': 48.0, 'w_0': 2.0}, 60,
     lambda x, t: np.exp(-((x - 0.033) / 0.01) ** 2) * (np.exp(-((t - 48) / 2) ** 2) + np.exp(-((t - 9.6) / 2) ** 2))),
    # What becomes zero to the computer at some instant.
    ('S_0*(x/b)*exp(-t/w_0)', {'b': 0.1, 'w_0': 0.25}, 200, lambda x, t: x / 0.1 * np.exp(-t / 0.25)),
    ('S_0*exp(-((x-v*t)/b)^2)', {'v': 1e-3, 'b': 5e-3}, 400, lambda x, t: np.exp(-((x - 1e-3 * t) / 5e-3) ** 2)),
    # A layer with a factor in time that is a sum: only the sum of its parts has an amount.
    ('S_0*(1+(x-x_0)/abs(x-x_0))/2*(1+t/w_0)', {'x_0': 0.05, 'w_0': 50.0}, 100, lambda x, t: (1 + np.sign(x - 0.05)) / 2 * (1 + t / 50)),
    # The same with a pulse beside the constant, which arrives with exp((t-t_m)^2/w_0^2) as a factor of the step.
    ('S_0*(1+(x-x_0)/abs(x-x_0))/2*(1+5*exp(-((t-t_m)/w_0)^2))', {'x_0': 0.05, 't_m': 70.0, 'w_0': 1.0}, 100, lambda x, t: (1 + np.sign(x - 0.05)) / 2 * (1 + 5 * np.exp(-(t - 70) ** 2))),
    # What an ideal step multiplies keeps its form, also when both depend on the same quantity.
    ('S_0*exp(-((x-v*t)/b)^2)*(1-(t-t_m)/abs(t-t_m))/2', {'v': 2e-3, 'b': 0.01, 't_m': 25.0}, 40, lambda x, t: np.exp(-((x - 2e-3 * t) / 0.01) ** 2) * (1 - np.sign(t - 25)) / 2),
    ('S_0*((x-x_0)/b)^2*exp(-(x-x_0)/b)*(1+(x-x_0)/abs(x-x_0))/2*exp(-t/w_0)', {'x_0': 0.05, 'b': 5e-3, 'w_0': 20.0}, 40, lambda x, t: np.where(x > 0.05, ((x - 0.05) / 5e-3) ** 2 * np.exp(np.minimum(-(x - 0.05) / 5e-3, 0) - t / 20), 0.0)),
    # Parts of an exponent that cannot be written by themselves.
    ('S_0*(x/b)*exp(-abs(t-t_m)/w_0)', {'b': 0.1, 't_m': 1000.0, 'w_0': 1.0}, 1200, lambda x, t: x / 0.1 * np.exp(-np.abs(t - 1000))),
    ('S_0*exp(-((x-v*t)/b)^2)/(1+exp((t-t_m)/w_0))', {'v': 2e-3, 'b': 0.01, 't_m': 25.0, 'w_0': 0.5}, 40, lambda x, t: np.exp(-((x - 2e-3 * t) / 0.01) ** 2) / (1 + np.exp((t - 25) / 0.5))),
    ('S_0/(1+((x-v*t)/b)^2)^2', {'v': 1e-2, 'b': 5e-3}, 30, lambda x, t: (1 + ((x - 1e-2 * t) / 5e-3) ** 2) ** -2.0),
])
def test_what_mixes_place_and_time_gives_all_its_amount(source, values, seconds, shape):
    result = placed(source, {'S_0': 1e8, **values}, seconds)
    assert of(result, 'made:T')[-1] == pytest.approx(1e8 * amount(shape, seconds), rel=2e-4)
    leer_resultados(result)


def test_what_is_absorbed_in_a_layer_much_thinner_than_a_cell_is_counted():
    result = placed('S_0*exp((x-x_0)/b)/(1+t/w_0)', {'S_0': 1e8, 'x_0': 0.1, 'b': 1e-4, 'w_0': 10.0}, 100)        # exp(-x_0/b) alone cannot be written
    assert of(result, 'made:T')[-1] == pytest.approx(1e8 * 1e-4 * 10 * math.log(11), rel=1e-5)


def test_a_spot_that_crosses_a_plate_is_followed_in_a_reasonable_time():
    result = placed('S_0*exp(-((x-v*t)/b)^2-((y-x_0)/b)^2)', {'S_0': 1e8, 'v': 1e-3, 'b': 5e-3, 'x_0': 0.031}, 100, (10, 6), sizes=('10', '6'), tolerance=1e-4)
    inside = 1e8 * amount(lambda x, t: np.exp(-((x - 1e-3 * t) / 5e-3) ** 2), 100) * 5e-3 * ROOT_PI
    assert of(result, 'made:T')[-1] == pytest.approx(inside, rel=2e-4)


def test_the_steps_are_rewritten_without_a_change_of_value():
    """The same numbers before and after, for steps of place and time in products, quotients, powers and exponents."""
    from core.spatial.expressions import evaluate, steps, symbol
    x, t, a, b, w = map(symbol, 'xtabw')
    side, late, generator = (x - a) / sp.Abs(x - a), (t - b) / sp.Abs(t - b), np.random.default_rng(1)
    for case in (((t - b) / w) ** 3 * (1 + late), (1 + side) * (1 + late) * (1 + t / w), (1 + late) ** 2, sp.exp(-(1 + late) * (t - b) / w), sp.Abs((x - a) * (t - b)) / ((x - a) * (t - b)),
                 sp.Abs(t - sp.Abs(x - a)) / (t - sp.Abs(x - a)), sp.cos(t - b) * (late + (x + 2) ** 3) ** 2):
        for form in (case, sp.together(case)):
            for _ in range(50):
                point = {n: generator.uniform(0.1, 3) for n in 'xtabw'}
                assert float(evaluate(steps(form), point)) == pytest.approx(float(evaluate(form, point)), rel=1e-8, abs=1e-9)


@pytest.mark.parametrize('source, values, seconds, exact', [
    ('S_0/(1+((t-t_m)/w_0)^2)^2', {'S_0': 1e7, 't_m': 1500.0, 'w_0': 1.0}, 3600, 1e7 * math.pi / 2),        # as a polynomial its digits are lost
    ('S_0*(1-t/w_0)^50', {'S_0': 1e6, 'w_0': 3600.0}, 3600, 1e6 * 3600 / 51),
    ('S_0*(4*t/w_0*(1-t/w_0))^50', {'S_0': 1e6, 'w_0': 1e4}, 10000, 1e10 * 4 ** 50 * math.gamma(51) ** 2 / math.gamma(102)),        # w_0^100 cannot be written
    ('S_0*((t-t_m)/w_0)^4*exp(-(t-t_m)/w_0)*(1+(t-t_m)/abs(t-t_m))/2', {'S_0': 1e6, 't_m': 100.0, 'w_0': 1.0}, 1200, 24e6),
    ('S_0*(1-((t-t_m)/w_0)^2)^4*(1+(w_0-abs(t-t_m))/abs(w_0-abs(t-t_m)))/2', {'S_0': 1e6, 't_m': 1000.0, 'w_0': 2.0}, 1200, 4e6 * 128 / 315),
    ('S_0*exp(-(t-t_m)/w_0)*(1+(t-t_m)/abs(t-t_m))/2', {'S_0': 1e6, 't_m': 1000.0, 'w_0': 0.5}, 1200, 5e5),       # zero times exp(2000) before the start
    ('S_0*exp(-exp((t-t_m)/w_0))', {'S_0': 1e4, 't_m': 1234.0, 'w_0': 1.0}, 2400, 1e4 * (1234 - np.euler_gamma)),
])
def test_powers_stay_as_they_were_written(source, values, seconds, exact):
    result = heated(source, values, minutes=seconds / 60)
    assert of(result, 'made:T')[-1] == pytest.approx(0.1 * exact, rel=1e-5)
    assert report(result)['time']['steps'] < 600


def test_a_start_that_changes_inside_the_cells_keeps_its_amount():
    model = Deduction(sizes=('10',), transient=True, parameters=[('T_a', 'K'), ('T_b', 'K'), ('b', 'm')])
    model.gradient_on('left')
    model.gradient_on('right')
    model.start_at('T_a+T_b*exp(-(x/b)^2)')
    result = run(model, 4, {**SOLID, 'T_a': (300.0, 'K'), 'T_b': (100.0, 'K'), 'b': (0.5, 'mm')}, (10, 'h', 2, 1e-5))
    np.testing.assert_allclose(of(result, 'field:T')[-1], 300 + 100 * 0.05e-2 * ROOT_PI / 2 / 0.1, atol=1e-5)
    assert 'uneven_data' in {n['code'] for n in report(result)['notices']}


def test_a_pulse_of_the_flux_at_the_start_is_followed():
    model = Deduction(sizes=('10',), transient=True, parameters=[('T_0', 'K'), ('q_w', 'W/m2'), ('w_0', 's')])
    model.flux_on('left', '-q_w*exp(-(t/w_0)^2)')
    model.gradient_on('right')
    model.start_at('T_0')
    result = run(model, 20, {**SOLID, 'T_0': (300.0, 'K'), 'q_w': (1e6, 'W/m2'), 'w_0': (5.0, 's')}, (1, 'h', 20, 1e-5))
    assert of(result, 'left:T:left')[-1] == pytest.approx(-5e6 * ROOT_PI / 2, rel=1e-5)


def test_a_turn_that_moves_through_the_body_is_refused():
    model = Deduction(sizes=('10',), source='S_0*abs(x-v*t)/b', transient=True, parameters=[('T_0', 'K'), ('S_0', 'W/m3'), ('v', 'm/s'), ('b', 'm')])
    model.gradient_on('left')
    model.gradient_on('right')
    model.start_at('T_0')
    refused('moving_change', lambda: run(model, 4, {**SOLID, 'T_0': (300.0, 'K'), 'S_0': (1.0, 'W/m3'), 'v': (1.0, 'm/s'), 'b': (1.0, 'm')}, (1, 'min', 1, 1e-5)))


def test_bounds_hold_and_turns_are_exact():
    """Against many values of random expressions, and turns known by hand."""
    t, a, b = sp.symbols('t a b', real=True)
    chance = np.random.default_rng(3)
    for expression in (sp.exp(-((t - a) / b) ** 2), t ** 3 - a * t + b, 1 / (1 + (t / b) ** 2), sp.tanh(t - a) * sp.cosh(t / b), sp.sin(a * t) + sp.log(1 + t ** 2), sp.Abs(t - a) ** sp.Rational(3, 2), (t - a) ** -3, 2 ** (t / b)):
        for _ in range(40):
            data, low, width = {'a': chance.uniform(-2, 2), 'b': chance.uniform(0.2, 2)}, chance.uniform(-3, 3), 10 ** chance.uniform(-3, 0.5)
            with np.errstate(all='ignore'):
                values = np.array([changes.evaluate(expression, {**data, 't': x}) for x in np.linspace(low, low + width, 60)])
                for lowest, highest in (changes.bounds(expression, {**data, 't': (low, low + width)}), changes.closer(expression, sp.diff(expression, t), data, 't', low, low + width)):
                    size = 1e-12 * (1 + np.max(np.abs(values[np.isfinite(values)])))
                    assert lowest - size <= np.nanmin(values) and np.nanmax(values) <= highest + size, (expression, data, low, width)
    turns = changes.Turns('t')
    turns.without(sp.Abs(b - sp.Abs(t - a)) + sp.Abs(t ** 3 - t) + sp.Abs(t ** 2 + 1))
    np.testing.assert_allclose(turns.instants([{'a': 2.5, 'b': 0.7}], -3.0, 4.0), [-1, 0, 1, 1.8, 2.5, 3.2], atol=1e-10)


@pytest.mark.parametrize('duration, tolerance', [(20, 1e-2), (200, 1e-3)])
def test_the_error_of_the_steps_is_in_the_estimate(duration, tolerance):
    """c' = k c: the steps are limited by the growth, equally with any tolerance. The run that checks must still use smaller ones."""
    model = Species(sizes=('10',), produced='k_g*rho', transient=True, parameters=(('k_g', RATE), ('c_0', KG)))
    for side in ('left', 'right'):
        model.gradient_on(side)
    model.start_at('c_0')
    result = run(model, 4, {D: (1e-6, DIFF), 'k_g': (1.0, RATE), 'c_0': (1.0, KG)}, (duration, 's', 2, tolerance))
    t = instants(result)[1:]
    error = np.abs(of(result, 'field:' + RHO)[1:, 0] - np.exp(t))
    assert np.all(error <= np.array(estimate(result, RHO)['maximum'][1:])) and np.all(error > 1e-6 * np.exp(t))
    assert report(result)['time']['checkSteps'] >= 2 * report(result)['time']['steps']


def test_a_part_of_a_side_that_is_not_resolved_is_not_hidden_by_the_rest():
    """A strip that hardly conducts, and two halves whose flows cancel."""
    def plate(k, start, minutes=1):
        model = Deduction(sizes=('20', '12'), varying=True, transient=True, parameters=[('T_w', 'K')])
        model.op('declare_function', name='T_0', unit='K', dependencies=[model.q('x'), model.q('y')])
        model.temperature_on('left', 'T_w')
        for side in ('right', 'bottom', 'top'):
            model.gradient_on(side)
        model.start_at('T_0(x, y)')
        return run(model, (20, 12), {'c': SOLID['c'], DENSITY: SOLID[DENSITY], 'T_w': (350.0, 'K')}, (minutes, 'min', 12, 1e-5), regions=[('strip', {'x': ['0', '20'], 'y': ['0', '6']})],
                   fields={'k': (str(k[0]), {'strip': str(k[1])}, 'W/(m*K)'), 'T_0': (str(start[0]), {'strip': str(start[1])}, 'K')})
    slow = plate((15, 0.15), (300, 300), 4)
    assert unresolved(slow, 'left') == list(range(13))
    cancel = plate((15, 15), (300, 400))
    assert abs(of(cancel, 'total:T:left')[1]) < 1e-9 and unresolved(cancel, 'left') == [0, 1, 2, 3, 4]
    assert [n['code'] for n in report(cancel)['notices']] == ['time_layer', 'start_jump'] and [n['code'] for n in report(slow)['notices']] == ['time_layer']


# --- species, through the same path ----------------------------------------------------------------------------------

def test_species_that_is_consumed_while_it_enters_a_half_space():
    """Danckwerts: c = c_w/2 [exp(-m x) erfc(x/2 sqrt(Dt) - sqrt(kt)) + exp(m x) erfc(x/2 sqrt(Dt) + sqrt(kt))]."""
    model = Species(sizes=('2',), consumed='k_r*rho', transient=True, parameters=(('k_r', RATE), ('c_w', KG)))
    model.temperature_on('left', 'c_w')
    model.gradient_on('right')
    model.start_at('0')
    d, k, errors = 1e-9 * 100, 1e-2, []
    for cells in (40, 80):
        result = run(model, cells, {D: (d, DIFF), 'k_r': (k, RATE), 'c_w': (2.0, KG)}, (3, 'min', 3, 1e-6))
        t, m = instants(result)[-1], math.sqrt(k / d)
        exact = lambda x: np.exp(-m * x) * erfc(x / math.sqrt(4 * d * t) - math.sqrt(k * t)) + np.exp(m * x) * erfc(x / math.sqrt(4 * d * t) + math.sqrt(k * t))
        errors.append(np.max(np.abs(of(result, 'field:' + RHO)[-1] - cell_means(result, exact))))
        assert errors[-1] <= estimate(result, RHO)['maximum'][-1]
    assert math.log2(errors[0] / errors[1]) == pytest.approx(2, abs=0.2), errors
    assert of(result, 'stored:' + RHO)[-1] == pytest.approx(of(result, 'made:' + RHO)[-1] - of(result, 'left:' + RHO + ':left')[-1], rel=1e-11)
    assert report(result)['fields'][0]['family'] == 'matter'


def test_a_source_that_grows_with_the_field_has_a_solution_in_time():
    """c' = k c in a closed box of three coordinates: the steady model refuses it, and in time it grows as exp(k t)."""
    model = Species(sizes=('2', '2', '2'), produced='k_g*rho', transient=True, parameters=(('k_g', RATE), ('c_0', KG)))
    for side in ('left', 'right', 'bottom', 'top', 'back', 'front'):
        model.gradient_on(side)
    model.start_at('c_0')
    result = run(model, 3, {D: (1e-6, DIFF), 'k_g': (0.02, RATE), 'c_0': (1.5, KG)}, (100, 's', 4, 1e-7))
    t = instants(result)
    np.testing.assert_allclose(of(result, 'field:' + RHO)[:, 1, 2, 0], 1.5 * np.exp(0.02 * t), rtol=1e-5)
    np.testing.assert_allclose(of(result, 'made:' + RHO), 1.5 * 8e-6 * (np.exp(0.02 * t) - 1), rtol=1e-5, atol=1e-20)


def heated_reaction(energy_in_time=True):
    """A species that enters, reacts and heats: two deduced balances, coupled by the declared heat of reaction."""
    model = Species(sizes=('10',), consumed='k_r*rho', transient=True, parameters=(('k_r', RATE), ('c_w', KG), ('H_r', 'J/kg'), ('T_w', 'K'), ('k', 'W/(m*K)'), ('c', 'J/(kg*K)'), ('T_ref', 'K')))
    model.temperature_on('left', 'c_w')
    model.gradient_on('right')
    model.start_at('0')
    model.family = 'energy'
    on = '(x, t)' if energy_in_time else '(x)'
    stored = 'u_specific__dominio(x, y, z, t)'
    law = [e['id'] for e in model.report['equations'] if e['family'] == 'energy' and e['current']][-1]
    row = model.op('apply_zero', sources=[law], symbol=model.q('velocity_energy__dominio(x, y, z, t)'), reason='At rest')
    row = model.op('change_dependencies', sources=[row], symbol=model.q('rho_mixture__dominio(x, y, z, t)'), dependencies=[], reason='Dilute')
    model.op('declare_function', name='T', unit='K', dependencies=[model.q(a) for a in (('x', 't') if energy_in_time else ('x',))])
    if energy_in_time:
        held = model.op('declare_relation', relationKind='constitutive', left=model.q(stored), right=model.text('c') + '*(' + model.q('T(x, t)') + '-' + model.text('T_ref') + ')', reason='Constant heat capacity')
        row = model.op('substitute', sources=[row], relation=held, symbol=model.q(stored))
    else:
        row = model.op('change_dependencies', sources=[row], symbol=model.q(stored), dependencies=[model.q('x')], reason='Steady')
    released = model.op('declare_relation', relationKind='constitutive', left=model.q(SOURCE), right=model.text('H_r*k_r') + '*' + model.q(RHO + '(x, t)'), reason='Heat of reaction')
    row = model.op('substitute', sources=[row], relation=released, symbol=model.q(SOURCE))
    law = model.op('declare_fourier_law', sources=[row], symbol=model.q(FLUX), potential=model.q('T' + on), coefficient=model.text('k'), reason='Isotropic')
    row = model.op('substitute', sources=[row], relation=law, symbol=model.q(FLUX))
    model.equation = model.op('expand_spatial_operators', sources=[row], domains=[model.domain])
    model.temperature = 'T' + on
    model.temperature_on('left', 'T_w')
    model.temperature_on('right', 'T_w')
    if energy_in_time:
        model.start_at('T_w')
    return model


def test_heat_of_reaction_in_time_against_an_independent_integration():
    """Nodes, central differences and the Radau method of SciPy, written here, on a much finer line."""
    d, rate, heat, k, store, c_w = 1e-6, 1e-3, 1e7, 0.6, 1000 * 4000, 2.0
    n, length, times = 801, 0.1, np.linspace(0, 7200, 4)
    h = length / (n - 1)

    def change(_, y):
        c, temperature = y[:n], y[n:]
        out = np.zeros_like(y)
        out[1:n - 1] = d * (c[2:] - 2 * c[1:-1] + c[:-2]) / h ** 2 - rate * c[1:-1]
        out[n - 1] = 2 * d * (c[-2] - c[-1]) / h ** 2 - rate * c[-1]
        out[n + 1:-1] = (k * (temperature[2:] - 2 * temperature[1:-1] + temperature[:-2]) / h ** 2 + heat * rate * c[1:-1]) / store
        return out
    import scipy.sparse as sparse
    near = sparse.diags([1, 1, 1], [-1, 0, 1], shape=(n, n))
    pattern = sparse.bmat([[near, None], [sparse.identity(n), near]])
    begin = np.concatenate([[c_w], np.zeros(n - 1), np.full(n, 300.0)])
    reference = solve_ivp(change, (0, times[-1]), begin, 'Radau', t_eval=times, rtol=1e-8, atol=1e-8, jac_sparsity=pattern).y
    model, errors = heated_reaction(), []
    values = {D: (d, DIFF), 'k_r': (rate, RATE), 'c_w': (c_w, KG), 'H_r': (heat, 'J/kg'), 'T_w': (300.0, 'K'), 'k': (k, 'W/(m*K)'), 'c': (4000.0, 'J/(kg*K)'), DENSITY: (1000.0, 'kg/m3')}
    for cells in (40, 80):
        result = run(model, cells, values, (2, 'h', 3, 1e-7))
        line, worst = np.linspace(0, length, n), {}
        for name, first in ((RHO, 0), ('T', n)):
            exact = np.array([cell_means(result, CubicSpline(line, reference[first:first + n, i])) for i in range(1, 4)])
            found = np.max(np.abs(of(result, 'field:' + name)[1:] - exact), axis=1)
            assert np.all(found <= np.array(estimate(result, name)['maximum'][1:])), (name, found)
            worst[name] = found[-1]
        errors.append(worst)
    assert max(of(result, 'field:T')[-1]) > 303       # the coupling matters
    for name in (RHO, 'T'):
        assert math.log2(errors[0][name] / errors[1][name]) == pytest.approx(2, abs=0.25), errors


# --- refusals and cancellation ----------------------------------------------------------------------------------------

def plain(start=True, **options):
    model = Deduction(sizes=('10',), transient=True, parameters=[('T_w', 'K'), ('T_0', 'K'), ('w', '1/s')], **options)
    model.temperature_on('left', 'T_w')
    model.gradient_on('right')
    if start:
        model.start_at('T_0')
    return model


def test_a_time_model_needs_one_start_and_an_accumulation():
    model = plain(start=False)
    refused('missing_initial', lambda: preview(model))
    model.start_at('T_0')
    assert preview(model)['time']['begins'] == 0
    model.start_at('T_w')
    refused('repeated_condition', lambda: preview(model))
    # Time in the unknown and no rate in the balance: a state that only follows its sides.
    model = Deduction(sizes=('10',), steady=True, parameters=[('T_w', 'K'), ('w', '1/s')])
    model.temperature_on('left', 'T_w*exp(-w*t)')
    model.gradient_on('right')
    refused('mixed_time', lambda: preview(model))


def test_a_steady_field_beside_a_transient_one_is_refused_with_its_name():
    model = heated_reaction(energy_in_time=False)
    with pytest.raises(ValueError, match='T does not'):
        preview(model)
    refused('mixed_time', lambda: preview(model))


def test_cancelling_stops_in_the_middle_of_a_step(monkeypatch):
    model, calls, attempts, original = plain(), [], [], transient._Walk.attempt

    def attempt(self, *arguments):
        attempts.append(1)
        return original(self, *arguments)

    def stop():
        calls.append(1)
        return len(attempts) >= 3
    monkeypatch.setattr(transient._Walk, 'attempt', attempt)
    with pytest.raises(Cancelled), stoppable(stop):
        run(model, 20, {**SOLID, 'T_w': (350.0, 'K'), 'T_0': (300.0, 'K')}, (10, 'min', 4, 1e-6))
    assert len(attempts) == 3


def test_only_sources_and_given_amounts_change_with_time():
    model = plain()
    model.draft = copy.deepcopy(model.draft)
    model = Deduction(sizes=('10',), transient=True, parameters=[('T_w', 'K'), ('T_0', 'K'), ('w', '1/s'), ('h_0', 'W/(m2*K)')])
    model.convection_on('left', 'h_0*exp(-w*t)', 'T_w')
    model.gradient_on('right')
    model.start_at('T_0')
    refused('time_dependent_coefficient', lambda: preview(model))
    model = Deduction(sizes=('10',), transient=True, conductivity='k_0*exp(-w*t)', parameters=[('T_w', 'K'), ('T_0', 'K'), ('w', '1/s'), ('k_0', 'W/(m*K)')])
    model.temperature_on('left', 'T_w')
    model.gradient_on('right')
    model.start_at('T_0')
    refused('time_dependent_coefficient', lambda: preview(model))


@pytest.mark.parametrize('change, code', [
    ({'duration': '0'}, 'invalid_time'), ({'duration': '-3'}, 'invalid_time'), ({'duration': ''}, 'missing_data'), ({'duration': 'x'}, 'invalid_number'), ({'unit': 'm'}, 'wrong_unit'),
    ({'intervals': 0}, 'invalid_time'), ({'intervals': 501}, 'invalid_time'), ({'intervals': 2.0}, 'invalid_time'), ({'tolerance': '1'}, 'invalid_time'), ({'tolerance': '1e-12'}, 'invalid_time'), ({'extra': 1}, 'invalid_recipe')])
def test_times_that_mean_nothing_are_refused(change, code):
    model = plain()
    chosen = recipe(preview(model), 10, values={**SOLID, 'T_w': (400.0, 'K'), 'T_0': (300.0, 'K')}, time=(10, 'min', 5, 1e-5))
    chosen['time'].update(change)
    refused(code, lambda: resolve({'draft': model.draft, 'spatialExecution': chosen}))


def test_the_version_of_the_recipe_the_size_of_the_result_and_the_data_are_checked():
    model, values = plain(), {**SOLID, 'T_w': (400.0, 'K'), 'T_0': (300.0, 'K')}
    refused('invalid_recipe', lambda: run(model, 10, values, None))
    refused('too_many_results', lambda: run(model, 2000, values, (10, 'min', 400, 1e-5)))
    refused('too_many_cells', lambda: run(model, 2001, values, (10, 'min', 4, 1e-5)))
    refused('nonpositive_capacity', lambda: run(model, 10, {**values, 'c': (-500.0, 'J/(kg*K)')}, (10, 'min', 4, 1e-5)))
    refused('below_absolute_zero', lambda: run(model, 10, {**values, 'T_0': ('-300', 'degC')}, (10, 'min', 4, 1e-5)))
    cold = Deduction(sizes=('10',), transient=True, parameters=[('q_w', 'W/m2'), ('T_0', 'K')])
    cold.flux_on('left', 'q_w')
    cold.gradient_on('right')
    cold.start_at('T_0')
    refused('below_absolute_zero', lambda: run(cold, 10, {**SOLID, 'q_w': (1e5, 'W/m2'), 'T_0': (300.0, 'K')}, (1, 'h', 4, 1e-5)))


def test_a_change_that_cannot_be_followed_stops_with_its_instant(monkeypatch):
    monkeypatch.setattr(transient, 'MAX_WORK', 500)
    refused('too_many_steps', lambda: run(plain(), 10, {**SOLID, 'T_w': (400.0, 'K'), 'T_0': (300.0, 'K')}, (1, 'h', 4, 1e-7)))


# --- the reader --------------------------------------------------------------------------------------------------------

@pytest.fixture(scope='module')
def sample():
    return run(plain(), 6, {**SOLID, 'T_w': (400.0, 'K'), 'T_0': (300.0, 'K')}, (10, 'min', 4, 1e-5))


@pytest.mark.parametrize('change', [
    lambda r, s, e: s['stored:T']['valores'].__setitem__(2, 0.0), lambda r, s, e: s['left:T:left']['valores'].__setitem__(4, 1.0), lambda r, s, e: s['made:T']['valores'].__setitem__(0, 5.0),
    lambda r, s, e: s['storing:T']['valores'].__setitem__(3, 0.0), lambda r, s, e: s['total:T:left']['valores'].__setitem__(3, 0.0), lambda r, s, e: s['field:T']['valores'][3].__setitem__(1, -5.0),
    lambda r, s, e: s['flux:T:x']['valores'][2].__setitem__(1, 1e5), lambda r, s, e: r['ejes'][0]['valores'].__setitem__(2, 299.0), lambda r, s, e: e['time'].update(steps=2),
    lambda r, s, e: e['time'].update(tolerance=1e-3), lambda r, s, e: e['time'].update(checkTolerance=1e-3), lambda r, s, e: e['time'].update(duration=60.0), lambda r, s, e: e.pop('time'),
    lambda r, s, e: e.update(version=1), lambda r, s, e: e['sides'][0]['conditions'][0].update(unresolved=[]), lambda r, s, e: e['notices'].clear(), lambda r, s, e: e['errorEstimate']['fields']['T']['left'].pop('left'),
    lambda r, s, e: e['errorEstimate']['fields']['T']['maximum'].pop(), lambda r, s, e: r['series'].remove(s['made:T']), lambda r, s, e: e['fields'][0].update(amountUnit='W/m^2')])
def test_the_reader_refuses_a_history_that_contradicts_itself(sample, change):
    leer_resultados(copy.deepcopy(sample))
    broken = copy.deepcopy(sample)
    change(broken, {s['id']: s for s in broken['series']}, broken['procedencia']['spatial'])
    with pytest.raises(ErrorResultados):
        leer_resultados(broken)


# --- the independent review of 31 December 2026 ----------------------------------------------------------------------

def warm_plate(kind, drop, seconds, cells=10, intervals=4, wall=None, parameters=()):
    """A start that grows by 1000 K/m, and at the right side something ``drop`` K below what would keep it there."""
    model = Deduction(sizes=('10',), transient=True, parameters=[('T_a', 'K'), ('G_a', 'K/m'), ('T_w', 'K'), ('h', 'W/(m2*K)'), *((n, u) for n, u, _ in parameters)])
    model.gradient_on('left')
    model.temperature_on('right', wall or 'T_w') if kind == 'value' else model.convection_on('right', 'h', 'T_w')
    model.start_at('T_a+G_a*x')
    outside = 400 - drop if kind == 'value' else 400 + 1000 * 15 / 5000 - drop       # at rest: h (T_w - T) = k dT/dx
    values = {**SOLID, 'T_a': (300.0, 'K'), 'G_a': (1000.0, 'K/m'), 'T_w': (outside, 'K'), **({'h': (5000.0, 'W/(m2*K)')} if kind == 'exchange' else {}), **{n: (v, u) for n, u, v in parameters}}
    return run(model, cells, values, (seconds, 's', intervals, 1e-5))


@pytest.mark.parametrize('kind, drop, seconds, cells', [('value', 5.0, 0.02, 10), ('value', 5.0, 1.0, 10), ('value', 4.0, 5.0, 10), ('value', 8.0, 40.0, 10), ('value', 5.0, 5.0, 20), ('exchange', 8.0, 1.0, 10), ('exchange', 5.0, 40.0, 10)])
def test_a_jump_that_cancels_the_flow_of_the_start_is_marked(kind, drop, seconds, cells):
    """The flow of the jump and that of the gradient of the start add up, and their sum may be anything: it says nothing of the layer."""
    result = warm_plate(kind, drop, seconds, cells)
    t, marked = instants(result)[1:], unresolved(result, 'right')
    root = 5000 / 15 * np.sqrt(ALPHA * t)
    entered = 15 * drop / np.sqrt(math.pi * ALPHA * t) if kind == 'value' else 5000 * drop * erfcx(root)
    error = np.abs(of(result, 'total:T:right')[1:] - (entered - 15000))
    for n, (e, limit) in enumerate(zip(error, estimate(result)['sides']['right'][1:]), start=1):
        assert n in marked or e <= 1.1 * limit
    note = next(n for n in report(result)['notices'] if n['code'] == 'time_layer')['message']
    assert 0 in marked and ('has no limit at that instant' in note) == (kind == 'value')
    if seconds == 40:
        assert marked == [0, 1]


def test_a_start_at_rest_has_no_layer():
    for kind in ('value', 'exchange'):
        result = warm_plate(kind, 0.0, 1.0)
        assert unresolved(result, 'right') == [] and report(result)['notices'] == []


@pytest.mark.parametrize('wall', ['T_w-D_T*(1+(t-t_m)/abs(t-t_m))/2', 'T_w-D_T/(1+exp(-(t-t_m)/w_0))'])
def test_a_later_jump_that_cancels_the_flow_is_marked(wall):
    result = warm_plate('value', 0.0, 200.0, 10, 100, wall, [('D_T', 'K', 5.0), ('t_m', 's', 100.0), *([('w_0', 's', 0.05)] if 'w_0' in wall else [])])
    marked, t = unresolved(result, 'right'), instants(result)
    assert set(range(51, 55)) <= set(marked) <= set(range(50, 66)), [t[n] for n in marked]


def test_a_jump_between_regions_that_cancels_the_flow_is_marked():
    """1000 K/m in both halves, and 10 K that jump at the contact: their first flow through the two half cells is that of the gradient."""
    model = Deduction(sizes=('10',), varying=True, transient=True, parameters=[('G_a', 'K/m')])
    model.op('declare_function', name='T_0', unit='K', dependencies=[model.q('x')])
    for side in ('left', 'right'):
        model.gradient_on(side)
    model.start_at('T_0(x)+G_a*x')
    result = run(model, 10, {'c': SOLID['c'], DENSITY: SOLID[DENSITY], 'G_a': (1000.0, 'K/m')}, (1, 's', 4, 1e-5), regions=[('half', {'x': ['0', '5']})],
                 fields={'k': ('15', {'half': '15'}, 'W/(m*K)'), 'T_0': ('290', {'half': '300'}, 'K')})
    assert abs(of(result, 'flux:T:x')[0][4]) < 7501         # half of what the other face of this cell carries: nothing passes the contact
    note = next(n for n in report(result)['notices'] if n['code'] == 'start_jump')
    assert 'Until t = 1 s' in note['message'] and 'has no limit at the start' in note['message']


@pytest.mark.parametrize('power, scale', [(90, 3600), (100, 3600), (100, 1000)])
def test_numbers_of_a_power_that_cannot_be_written_keep_their_digits(power, scale):
    """1/3600^100 is a number of the expression, and it is zero to the computer."""
    result = heated('S_0*(t/(%d*w_0))^%d' % (scale, power), {'S_0': 1e5, 'w_0': 1.0}, minutes=scale / 60, intervals=2)
    exact = 1e5 * scale / (power + 1)
    assert of(result, 'made:T')[-1] == pytest.approx(exact * 0.1, rel=2e-6)
    assert abs(of(result, 'field:T')[-1][0] - 300 - exact / 3e6) <= estimate(result)['maximum'][-1]


@pytest.mark.parametrize('source, exact', [
    ('S_0*(t/w_0)^100*(t/w_0)^57', 1 / 158), ('S_0*(t/w_0)^78.5', 1 / 79.5), ('S_0*((t/w_0)^100*(t/w_0)^57)/(1+(t/w_0)^100*(t/w_0)^57)', None), ('S_0*((w_0^2+t^2)/w_0^2)^49.5', None)])
@pytest.mark.parametrize('w', [1e-4, 60.0])
def test_a_high_power_whose_base_is_zero_at_the_start(source, exact, w):
    """Zero to the power 157 has no logarithm, and it is zero: the start is a number, and the amount is exact."""
    size = (1.0 if '49.5' in source else 1e8) / w         # enough to be seen beside 300 K
    result = heated(source, {'S_0': size, 'w_0': w}, minutes=w / 60, intervals=2)
    if exact is None:
        shape = (lambda u: (1 + u * u) ** 49.5) if '49.5' in source else (lambda u: u ** 157 / (1 + u ** 157))
        exact = quad(shape, 0, 1, epsabs=0, epsrel=1e-11, points=[0.9])[0]
    assert of(result, 'production:T')[0] == pytest.approx(0.1 * size if '49.5' in source else 0.0, rel=1e-9)
    assert of(result, 'made:T')[-1] == pytest.approx(0.1 * size * w * exact, rel=1e-5)


@pytest.mark.parametrize('size, w, power', [(1e-3, 60.0, 70), (1e-3, 1e4, 50), (1e4, 60.0, 45), (0.1, 1e3, 90)])
def test_high_powers_of_place_and_time_together(size, w, power):
    """The means over the cells and the function of time are found apart, and each alone may be too small or too large."""
    model = Deduction(sizes=(repr(100 * size),), source='S_0*(x/b)^%d*(t/w_0)^%d' % (power, power), transient=True, parameters=[('T_0', 'K'), ('S_0', 'W/m3'), ('b', 'm'), ('w_0', 's')])
    for side in ('left', 'right'):
        model.gradient_on(side)
    model.start_at('T_0')
    result = run(model, 10, {**SOLID, 'T_0': (300.0, 'K'), 'S_0': (1e9 / w, 'W/m3'), 'b': (size, 'm'), 'w_0': (w, 's')}, (w, 's', 2, 1e-5))
    assert of(result, 'made:T')[-1] == pytest.approx(1e9 * size / (power + 1) ** 2, rel=1e-5)


def clean(produced, values, seconds, cells=4, wall=None, intervals=1):
    """A species that is not there when the time begins."""
    units = {'S_0': 'kg/(m3*s)', 't_m': 's', 'w_0': 's', 'c_w': KG}
    model = Species(sizes=('10',), produced=produced, transient=True, parameters=tuple((n, units[n]) for n in values))
    model.temperature_on('left', wall) if wall else model.gradient_on('left')
    model.gradient_on('right')
    model.start_at('0')
    return run(model, cells, {D: (1e-5, DIFF), **{n: (v, units[n]) for n, v in values.items()}}, (seconds, 's', intervals, 1e-5))


@pytest.mark.parametrize('source, exact, steps', [
    ('S_0*exp(-((t-t_m)/w_0)^2)', 60 * ROOT_PI, 400), ('S_0/(1+exp(-(t-t_m)/w_0))', 1800.0, 400), ('4*S_0/(exp((t-t_m)/w_0)+exp(-(t-t_m)/w_0))^2', 120.0, 400)])
def test_a_pulse_in_a_clean_body_is_followed(source, exact, steps):
    """The tail of the pulse grows by hundreds of orders of magnitude, and only its last values matter."""
    result = clean(source, {'S_0': 1e-2, 't_m': 1800.0, 'w_0': 5.0 if 'S_0/(1+' in source else 60.0}, 3600)
    found = of(result, 'field:' + RHO)[-1]
    np.testing.assert_allclose(found, 1e-2 * exact, rtol=1e-4)
    assert np.max(np.abs(found - 1e-2 * exact)) <= estimate(result, RHO)['maximum'][-1] and report(result)['time']['steps'] < steps


@pytest.mark.parametrize('shape, amount', [('exp(-x/w)', 1e-6), ('exp(-x/w)', 1e-7), ('exp(-((x-x_0)/w)^2)', 1e-6 * ROOT_PI)])
def test_a_source_thinner_than_a_cell_in_a_clean_body(shape, amount):
    """At the centres of the cells it is zero to the computer; its means are not, and they say when it is largest."""
    units = {'S_0': 'kg/(m3*s)', 't_m': 's', 'w_0': 's', 'w': 'm', 'x_0': 'm'}
    values = {'S_0': 1.0, 't_m': 1800.0, 'w_0': 60.0, 'w': 1e-7 if amount == 1e-7 else 1e-6, **({'x_0': 0.0512} if 'x_0' in shape else {})}
    model = Species(sizes=('10',), produced='S_0*' + shape + '*exp(-((t-t_m)/w_0)^2)', transient=True, parameters=tuple((n, units[n]) for n in values))
    for side in ('left', 'right'):
        model.gradient_on(side)
    model.start_at('0')
    result = run(model, 40, {D: (1e-6, DIFF), **{n: (v, units[n]) for n, v in values.items()}}, (3600, 's', 1, 1e-5))
    assert of(result, 'made:' + RHO)[-1] == pytest.approx(amount * 60 * ROOT_PI, rel=1e-6)
    assert report(result)['time']['steps'] < 400


def test_numbers_that_bring_back_a_power_of_place_stay_beside_it(monkeypatch):
    """(a/(a+x))^29 is a^29, 1e-145, by (a+x)^-29. Apart they keep no digits; the whole was averaged at every instant."""
    monkeypatch.setattr(Data, '_at_all', lambda *_: pytest.fail('place and time were averaged together'))
    model = Deduction(sizes=('10', '10'), source='S_0*(a_0/(a_0+x))^29*exp(-y/b)*exp(-t/w_0)', transient=True, parameters=[('T_0', 'K'), ('S_0', 'W/m3'), ('a_0', 'm'), ('b', 'm'), ('w_0', 's')])
    for side in ('left', 'right', 'bottom', 'top'):
        model.gradient_on(side)
    model.start_at('T_0')
    result = run(model, (10, 10), {**SOLID, 'T_0': (300.0, 'K'), 'S_0': (1e9, 'W/m3'), 'a_0': (1e-5, 'm'), 'b': (0.02, 'm'), 'w_0': (20.0, 's')}, (100, 's', 1, 1e-5))
    assert of(result, 'made:T')[-1] == pytest.approx(1e9 * 1e-5 / 28 * 0.02 * 20 * (1 - math.exp(-5)) ** 2, rel=1e-6)


def alone(source, values, cells, time, diffusion=1e-5, start='0', sizes=('10',)):
    """A closed body with a species and the given data: ``values`` maps a name to (value, unit)."""
    model = Species(sizes=sizes, produced=source, transient=True, parameters=tuple((n, u) for n, (_, u) in values.items()))
    for side in ('left', 'right', 'bottom', 'top')[:2 * len(sizes)]:
        model.gradient_on(side)
    model.start_at(start)
    return run(model, cells, {D: (diffusion, DIFF), **values}, time)


def codes(result):
    return {n['code'] for n in report(result)['notices']}


def test_lost_digits_of_a_source_in_time():
    """(exp(g t) - 1)/g is t. With a second difference nothing is left of it, and the steps find nothing larger."""
    values = {'S_0': (1.0, 'kg/(m3*s)'), 'g': (1e-13, '1'), 'w_0': (1.0, 's')}
    assert of(alone('S_0*(exp(g*t/w_0)-1)/g', values, 5, (10, 's', 1, 1e-5)), 'made:' + RHO)[-1] == pytest.approx(0.1 * 50, rel=1e-6)
    # With a smaller g what is left has a few values instead of thousands, and the steps do not follow each of them.
    refused('digits_lost', lambda: alone('S_0*(exp(g*t/w_0)-1-g*t/w_0)/g^2', {**values, 'g': (1e-15, '1')}, 5, (10, 's', 1, 1e-2)))


@pytest.mark.parametrize('source, cells, sizes', [('S_0*(1+x/b)*exp(-((t-t_m)/w_0)^2)', 20, ('10',)), ('S_0*(1+x/b)*(1+y/b)*exp(-((t-t_m)/w_0)^2)', (10, 10), ('10', '5'))])
def test_a_smooth_source_that_has_ended_is_not_uneven(source, cells, sizes):
    values = {'S_0': (1.0, 'kg/(m3*s)'), 'b': (0.1, 'm'), 't_m': (50.0, 's'), 'w_0': (2.0, 's')}
    assert 'uneven_data' not in codes(alone(source, values, cells, (100, 's', 2, 1e-4), sizes=sizes))


def test_a_thin_source_between_two_looks_keeps_its_notice(monkeypatch):
    """It lasts 0.1 s of 100, and nothing else tells that the value beside it is wrong by a factor of eight."""
    monkeypatch.setattr(execution, 'LOOKS', 2)      # the first and the last step: a longer calculation has thousands between two looks
    source = 'S_0+S_1*exp(-((x-x_0)/d)^2)*exp(-((t-t_m)/w_0)^2)'
    values = {'S_0': (1.0, 'kg/(m3*s)'), 'S_1': (1e5, 'kg/(m3*s)'), 'x_0': (0.0325, 'm'), 'd': (1e-5, 'm'), 't_m': (40.1, 's'), 'w_0': (0.1, 's')}
    assert 'uneven_data' in codes(alone(source, values, 20, (100, 's', 1, 1e-3), 1e-10))
    assert 'uneven_data' not in codes(alone(source, {**values, 'S_1': (1e-3, 'kg/(m3*s)')}, 20, (100, 's', 1, 1e-3), 1e-10))


def test_a_closed_body_that_settles_is_solved():
    """Nothing crosses its sides, so at the end nothing is exchanged but the rounding of the flows between its cells."""
    values = {'r_0': ('300', 'kg/m3'), 'b': ('0.03', 'm')}
    for duration in (1e5, 1e7):
        result = alone('0', values, (16, 12), (duration, 's', 2, 1e-4), 1e-4, 'r_0*(1+x/b/10)', ('10', '5'))
        assert of(result, 'field:' + RHO)[-1] == pytest.approx(np.full((16, 12), 300 * (1 + 0.05 / 0.3)), rel=1e-10)


@pytest.mark.parametrize('lost', ['cell', 'change'])
def test_an_imbalance_in_a_settled_body_is_refused(monkeypatch, lost):
    """1e-12 of the first flows, a hundred times their rounding."""
    stage = transient._Walk._stage

    def leaking(self, earlier, step, matrix, invert):
        change, flows, made, net, found = stage(self, earlier, step, matrix, invert)
        leak = np.zeros_like(net)
        leak[0, 3] = 1e-12 * self.most[0]
        return (change, flows, made, net + leak, found) if lost == 'cell' else (change + leak * step / self.capacity, flows, made, net, found)
    monkeypatch.setattr(transient._Walk, '_stage', leaking)
    with pytest.raises(SpatialError) as caught:
        alone('0', {'r_0': ('300', 'kg/m3'), 'b': ('0.03', 'm')}, (16, 12), (1e7, 's', 2, 1e-4), 1e-4, 'r_0*(1+x/b/10)', ('10', '5'))
    assert caught.value.code == 'not_accurate' and 'Balance of' in str(caught.value)


def test_a_source_whose_total_is_zero():
    """What one half gains the other loses. With K p'' = -(x - L/2)/K the field grows as t p(x) once the start is forgotten."""
    values = {'S_0': (1.0, 'kg/(m4*s2)'), 'a': (0.05, 'm')}
    result = alone('S_0*(x-a)*t', values, 40, (100, 's', 2, 1e-5), 1e-3)
    x, p = sp.symbols('x p')
    first = sp.integrate(-(x - 0.05) / 1e-3, (x, 0, x))
    shape = sp.integrate(first, x)
    shape -= sp.integrate(shape, (x, 0, 0.1)) / 0.1
    second = sp.integrate(shape / 1e-3, (x, 0, x))
    late = sp.integrate(second, x)
    late -= sp.integrate(late, (x, 0, 0.1)) / 0.1
    exact = [float((100 * shape + late).subs(x, (n + 0.5) * 0.1 / 40)) for n in range(40)]
    assert of(result, 'field:' + RHO)[-1] == pytest.approx(exact, abs=2e-3 * max(exact))
    assert abs(of(result, 'made:' + RHO)[-1]) < 1e-12


def test_a_source_whose_total_is_zero_is_counted_in_each_cell(monkeypatch):
    attempt = transient._Walk.attempt
    monkeypatch.setattr(changes.Watch, 'allows', lambda *_: True)
    monkeypatch.setattr(transient._Walk, 'attempt', lambda self, *a: (lambda error, found: (min(error, 1.0), found))(*attempt(self, *a)))
    with pytest.raises(SpatialError) as caught:
        alone('S_0*(x-a)*exp(-((t-t_m)/w_0)^2)', {'S_0': (1.0, 'kg/(m4*s)'), 'a': (0.05, 'm'), 't_m': (1234.0, 's'), 'w_0': (40.0, 's')}, 10, (3600, 's', 1, 1e-4))
    assert caught.value.code == 'not_accurate' and 'do not follow the source' in str(caught.value)


def test_a_pulse_of_the_surroundings_enters_a_clean_body():
    """The amount that a short pulse at the wall leaves in a thick body: D^(1/2) times its half integral."""
    result = clean(None, {'c_w': 2.0, 't_m': 60.0, 'w_0': 2.0}, 90, 100, 'c_w*exp(-((t-t_m)/w_0)^2)', 3)
    s = np.linspace(0, math.sqrt(90), 200001)
    exact = 2 * trapezoid(2 * np.exp(-((90 - s ** 2 - 60) / 2) ** 2), s) * math.sqrt(1e-5 / math.pi)
    assert of(result, 'stored:' + RHO)[-1] == pytest.approx(exact, rel=5e-3) and report(result)['time']['steps'] < 1000


STEP = '(1+(k_0-x)/abs(k_0-x))/2'
TRIANGLE = '(1-abs(t-t_m)/w_0+abs(1-abs(t-t_m)/w_0))/2'


@pytest.mark.parametrize('box', [STEP, '(k_0-x+abs(k_0-x))/(2*abs(k_0-x))'])
def test_a_sum_of_two_simple_sources_stays_a_sum(box):
    """A triangle in time by a line in place, and a logistic by a box. As one fraction, place and time would no longer be apart."""
    model = Deduction(sizes=('10',), transient=True, parameters=[('T_0', 'K'), ('S_0', 'W/m3'), ('t_m', 's'), ('w_0', 's'), ('b', 'm'), ('k_0', 'm'), ('t_n', 's'), ('w_n', 's')],
                      source='S_0*%s*(1+x/b)+S_0*%s/(1+exp((t-t_n)/w_n))' % (TRIANGLE, box))
    for side in ('left', 'right'):
        model.gradient_on(side)
    model.start_at('T_0')
    result = run(model, 15, {**SOLID, 'T_0': (300.0, 'K'), 'S_0': (1e6, 'W/m3'), 't_m': (12.0, 's'), 'w_0': (2.5, 's'), 'b': (0.03, 'm'), 'k_0': (0.0498, 'm'), 't_n': (59.8, 's'), 'w_n': (4.18, 's')}, (100, 's', 2, 1e-5))
    exact = 2.5 * (0.1 + 0.005 / 0.03) + 0.0498 * 4.18 * (np.logaddexp(0, 59.8 / 4.18) - np.logaddexp(0, -40.2 / 4.18))
    assert of(result, 'made:T')[-1] == pytest.approx(1e6 * exact, rel=1e-5)


@pytest.mark.parametrize('cells', [20])
def test_a_step_at_a_face_beside_a_peak_that_moves(cells):
    """0.05 is not the edge of a cell to the last digit: what is left between them is counted as doubt, and nothing is refused."""
    result = placed('S_0*(1+(x-x_0)/abs(x-x_0))/2*exp(-((x-v*t)/b)^2)', {'S_0': 1e6, 'x_0': 0.05, 'v': 1e-3, 'b': 5e-3}, 100, cells)
    x = np.linspace(0.05, 0.1, 20001)
    exact = trapezoid(5 * ROOT_PI / 2 * (erf((0.1 - x) / 5e-3) + erf(x / 5e-3)), x)
    assert of(result, 'made:T')[-1] == pytest.approx(1e6 * exact, rel=1e-5)


def test_the_exponent_may_be_a_datum_of_each_region():
    """No model is written this way yet; the watch that limits the steps must not fail because of it."""
    t, a, n = (sp.Symbol(s, real=True) for s in 'tan')
    watch = changes.Watch(((t - a) / 3) ** n, 't')
    rows = watch.prepare({'a': np.array([5.0, 5.0]), 'n': np.array([2.0, 1.5])}, {}, 0.0, 100.0)
    assert watch.allows(rows, 50.0, 50.1) and not watch.allows(rows, 5.5, 100.0)


@pytest.mark.parametrize('change', [
    lambda e: e['recipe']['time'].update(unit='minz'), lambda e: e['fields'][0].update(totalUnit='W/mz'), lambda e: e['recipe'].update(extra=1), lambda e: e['recipe'].pop('values'),
    lambda e: e['recipe']['time'].update(extra=1), lambda e: e['recipe']['time'].update(intervals=4.0), lambda e: e['recipe']['mesh']['x'].update(cells=6.0), lambda e: e['recipe']['values']['k'].update(text=15),
    lambda e: e['time'].update(smallest=True), lambda e: e['axes'][0].update(smallest=True), lambda e: e['axes'][0].update(largest=1.0)])
def test_the_reader_refuses_other_units_and_other_recipes(sample, change):
    broken = copy.deepcopy(sample)
    change(broken['procedencia']['spatial'])
    with pytest.raises(ErrorResultados):
        leer_resultados(broken)


STEP, WINDOW = '(1+(t-t_a)/abs(t-t_a))/2', '((1+(t-t_a)/abs(t-t_a))/2-(1+(t-t_b)/abs(t-t_b))/2)'
SWITCH = {'t_a': (3.0, 's'), 't_b': (4.0, 's')}


@pytest.mark.parametrize('source, extra, exact', [
    (WINDOW, {}, 1.0), (STEP, {}, 7.0), ('(1-' + STEP + ')', {}, 3.0), ('c*' + WINDOW, {'c': (2.0, '1')}, 2.0), ('c*' + STEP, {'c': (2.0, '1')}, 14.0),
    ('x/b*' + WINDOW, {'b': (0.1, 'm')}, 0.5), ('(1+x/b)*' + WINDOW, {'b': (0.1, 'm')}, 1.5), ('(c+' + WINDOW + ')', {'c': (5.0, '1')}, 51.0),
    ('(t-t_a+abs(t-t_a))/(2*t_b)', {}, 49 / 8)])
def test_a_source_that_is_switched_in_time(source, extra, exact):
    """The sign that stands for the switch does not name the time; it was taken for a number, and the source for zero."""
    used = {n: v for n, v in SWITCH.items() if n in source}
    result = alone('S_0*' + source, {'S_0': (1.0, 'kg/(m3*s)'), **used, **extra}, 20, (10, 's', 2, 1e-4))
    assert of(result, 'field:' + RHO)[-1].mean() == pytest.approx(exact, rel=1e-6)
    assert of(result, 'made:' + RHO)[-1] == pytest.approx(0.1 * exact, rel=1e-6)


@pytest.mark.parametrize('kind, value, exact', [
    ('flux', 'N_0*' + WINDOW, -1.0), ('flux', 'N_0*c*' + STEP, -14.0), ('value', 'r_0*' + WINDOW.replace('t_a', 't_1'), 1.0), ('value', 'r_0*c*' + STEP, 2.0),
    ('exchange', 'r_0*' + STEP, 1 - math.exp(-7 * 0.01 / 0.1)), ('exchange', 'r_0*c*' + STEP, 2 - 2 * math.exp(-0.7)), ('exchange', 'r_0*' + WINDOW, math.exp(-0.6) * (1 - math.exp(-0.1)))])
def test_a_side_that_is_switched_in_time(kind, value, exact):
    """A body of 10 cm in which the field evens out at once. A given flux is the one that leaves."""
    units = {'N_0': (0.1, 'kg/(m2*s)'), 'r_0': (1.0, 'kg/m3'), 'c': (2.0, '1'), 'h': (0.01, 'm/s'), 't_1': (1.0, 's'), **SWITCH}
    if 't_1' in value:
        units['t_b'] = (20.0, 's')
    used = {n: v for n, v in units.items() if n in value or n == 'h' and kind == 'exchange'}
    model = Species(sizes=('10',), transient=True, parameters=tuple((n, u) for n, (_, u) in used.items()))
    {'flux': model.flux_on, 'value': model.temperature_on, 'exchange': lambda side, v: model.convection_on(side, 'h', v)}[kind]('left', value)
    model.gradient_on('right')
    model.start_at('0')
    result = run(model, 20, {D: (100.0, DIFF), **used}, (10, 's', 2, 1e-5))
    assert of(result, 'field:' + RHO)[-1].mean() == pytest.approx(exact, rel=2e-4)


@pytest.mark.parametrize('source', [STEP, WINDOW, '(t-t_a+abs(t-t_a))/t_b'])
def test_a_switch_after_the_end_gives_nothing(source):
    values = {'S_0': (1.0, 'kg/(m3*s)'), **{n: v for n, v in {'t_a': (12.0, 's'), 't_b': (14.0, 's')}.items() if n in source}}
    assert np.all(of(alone('S_0*' + source, values, 20, (10, 's', 2, 1e-4)), 'field:' + RHO) == 0)


@pytest.mark.parametrize('width, told', [(1e-4, True), (3e-4, True), (0.05, False)])
def test_a_thin_spot_beside_a_large_even_source(width, told):
    """It gives less than 1 % of the supply of a cell."""
    source = 'S_0*(1+g*b/d*exp(-((x-x_0)/d)^2)*exp(-((t-t_m)/w_0)^2))'
    values = {'S_0': (1.0, 'kg/(m3*s)'), 'g': (0.005 if width < 0.01 else 0.05, '1'), 'b': (0.005, 'm'), 'd': (width, 'm'), 'x_0': (0.0525, 'm'), 't_m': (50.0, 's'), 'w_0': (5.0, 's')}
    assert ('uneven_data' in codes(alone(source, values, 20, (100, 's', 1, 1e-4), 1e-11))) == told


@pytest.mark.parametrize('share, diffusion, told', [(1.0, 1e-11, True), (0.1, 1e-11, True), (1e-2, 1e-5, True), (1e-4, 1e-5, False)])
def test_a_thin_spot_that_is_always_there(share, diffusion, told):
    """Nothing changes by itself in time. The cell stores 277, which is its exact mean, where the centre of the spot reaches 5100.
    The estimate is of the mean, so only the notice speaks of that peak."""
    values = {'S_0': (1.0, 'kg/(m3*s)'), 'g': (share, '1'), 'b': (0.005, 'm'), 'd': (1e-4, 'm'), 'x_0': (0.0525, 'm')}
    result = alone('S_0*(1+g*b/d*exp(-((x-x_0)/d)^2))', values, 20, (100, 's', 1, 1e-4), diffusion)
    assert ('uneven_data' in codes(result)) == told
    if diffusion < 1e-10:       # nothing spreads in that time
        error = abs(100 * (1 + share * 50) - of(result, 'field:' + RHO)[-1][10])
        limit, mean = estimate(result, RHO)['maximum'][-1], 100 * (1 + share * ROOT_PI)
        assert 'The estimated error of those means may be too low.' in next(n['message'] for n in report(result)['notices'] if n['code'] == 'uneven_data')
        assert error > 1e3 * limit and abs(mean - of(result, 'field:' + RHO)[-1][10]) <= limit + 1e-6


@pytest.mark.parametrize('source, told', [('S_0*(1+x/b+g*exp(-((x-x_0)/d)^2))', True), ('S_0*(1+x/b)', False), ('S_0*(1+(x-x_0)/abs(x-x_0))/2', False)])
def test_what_the_cells_beside_show_is_not_uneven(source, told):
    """A spot on a slope is told; the slope, and a step in the middle of a cell, are what the cells beside it say."""
    values = {n: v for n, v in {'S_0': (1.0, 'kg/(m3*s)'), 'b': (0.01, 'm'), 'g': (5.0, '1'), 'x_0': (0.0525, 'm'), 'd': (1e-4, 'm')}.items() if n in source.replace('abs', '')}
    assert ('uneven_data' in codes(alone(source, values, 20, (100, 's', 1, 1e-4), 1e-11))) == told


def test_a_thin_spot_of_the_start_on_a_slope():
    values = {'r_0': (1.0, 'kg/m3'), 'b': (0.001, 'm'), 'g': (20.0, '1'), 'x_0': (0.0525, 'm'), 'd': (1e-4, 'm')}
    source = {'S_0': (0.0, 'kg/(m3*s)')}
    assert 'uneven_data' in codes(alone('S_0', {**source, **values}, 20, (100, 's', 1, 1e-4), 1e-11, start='r_0*(1+x/b+g*exp(-((x-x_0)/d)^2))'))
    assert 'uneven_data' not in codes(alone('S_0', {**source, **{n: values[n] for n in ('r_0', 'b')}}, 20, (100, 's', 1, 1e-4), 1e-11, start='r_0*(1+x/b)'))


OTHER = '(1+abs(t-t_a)/(t-t_a))/2-(1+abs(t-t_b)/(t-t_b))/2'
ZONE = '((1+(x-x_0)/abs(x-x_0))/2-(1+(x-x_1)/abs(x-x_1))/2)'


@pytest.mark.parametrize('source', ['S_0*%s*%s' % (WINDOW, ZONE), 'S_0*(%s)*((1+abs(x-x_0)/(x-x_0))/2-(1+abs(x-x_1)/(x-x_1))/2)' % OTHER])
@pytest.mark.parametrize('ends', [(0.03, 0.06), (0.0312, 0.0625)])
def test_a_heater_that_is_on_for_a_while_in_one_zone(source, ends):
    """The two ways to write a step, multiplied out by the deduction, with the zone on faces of the mesh and inside its cells."""
    values = {'S_0': (2.0, 'kg/(m3*s)'), 't_a': (20.0, 's'), 't_b': (50.0, 's'), 'x_0': (ends[0], 'm'), 'x_1': (ends[1], 'm')}
    result = alone(source, values, 20, (100, 's', 2, 1e-4))
    assert of(result, 'made:' + RHO) == pytest.approx([0.0, 2 * 30 * (ends[1] - ends[0]), 2 * 30 * (ends[1] - ends[0])], rel=1e-9)
    assert 'uneven_data' not in codes(result)


@pytest.mark.parametrize('source', ['(t-t_a+abs(t-t_a))/t_a', '(1-abs(t-t_a)/t_b+abs(1-abs(t-t_a)/t_b))/2', '(1+(1-abs(t-t_a)/t_b)/abs(1-abs(t-t_a)/t_b))/2', '(x-x_0+abs(x-x_0))/x_0'])
def test_a_ramp_that_begins_exactly_at_the_end(source):
    """The ramp begins at the last instant, or at the last face: all that it gives is the rounding of two equal numbers."""
    values = {'S_0': (1.0, 'kg/(m3*s)'), **{n: v for n, v in {'t_a': (10.0 if 't_b' not in source else 11.5, 's'), 't_b': (1.5, 's'), 'x_0': (0.1, 'm')}.items() if n in source}}
    assert np.all(of(alone('S_0*' + source, values, 20, (10, 's', 2, 1e-4)), 'field:' + RHO) == 0)


class Plate(Species):
    """The same body, with an amount S_0 that has a value in each region."""

    def _steady(self, row, varying):
        if 'S_0' not in [q['name'].split('(')[0] for q in self.report['quantities']]:
            self.op('declare_function', name='S_0', unit='kg/(m3*s)', dependencies=[self.q(a) for a in self.axes])
        return super()._steady(row, varying)


def test_what_was_prepared_for_one_mesh_is_not_used_on_the_other():
    """One step in all, and the largest value in its middle: the second run begins with an instant that the first one had prepared."""
    values = {'S_0': (1.0, 'kg/(m3*s)'), 'b': (0.05, 'm'), 'w': (1e3, 's'), 't_0': (50.0, 's')}
    result = alone('S_0/(1+((t-t_0)/w)^2*(1+x/b))', values, 12, (100, 's', 1, 1e-4))
    root = np.sqrt(1 + np.linspace(0, 0.1, 2001) / 0.05)
    exact = trapezoid(2 * np.arctan(50 * root / 1e3) * 1e3 / root, np.linspace(0, 0.1, 2001))
    assert of(result, 'made:' + RHO)[-1] == pytest.approx(exact, rel=1e-5)


def test_a_heater_given_as_a_region_of_a_plate():
    """In two dimensions the zone is a region of the mesh, and only the window in time is a formula."""
    values = {'t_a': (20.0, 's'), 't_b': (50.0, 's')}
    model = Plate(sizes=('10', '10'), produced='S_0(x, y)*' + WINDOW, transient=True, parameters=(('t_a', 's'), ('t_b', 's')))
    for side in ('left', 'right', 'bottom', 'top'):
        model.gradient_on(side)
    model.start_at('0')
    result = run(model, 20, {D: (1e-5, DIFF), **values}, (100, 's', 2, 1e-4), regions=[('heater', {'x': ['3', '6'], 'y': ['2', '4']})],
                 fields={'S_0': ('0', {'heater': '2'}, 'kg/(m3*s)')})
    assert of(result, 'made:' + RHO) == pytest.approx([0.0, 2 * 30 * 0.03 * 0.02, 2 * 30 * 0.03 * 0.02], rel=1e-9)


def named(units, text):
    """The data whose names are in the text."""
    return {n: v for n, v in units.items() if re.search(r'(?<!\w)' + n + r'(?!\w)', text)}


def joined(k, seconds, start='T_0+G_a*x', limit=(8, 10), cells=10, source=None, wall=None, sizes=('10',), capacity=3e6):
    """A closed plate of 10 cm, or with a given value on its left side, whose part ``limit`` (cm) conducts ``k[1]`` and the rest ``k[0]``."""
    units = {'T_0': (300.0, 'K'), 'G_a': (1000.0, 'K/m'), 'S_0': (2e5, 'W/m3'), 't_a': (0.5 * seconds, 's'), 'D_T': (50.0, 'K'), 'b': (0.1, 'm')}
    values = named(units, ' '.join((start, source or '', wall or '')))
    model = Deduction(sizes=sizes, source=source, varying=True, transient=True, parameters=[(n, u) for n, (_, u) in values.items()])
    model.temperature_on('left', wall) if wall else model.gradient_on('left')
    for side in ('right', 'bottom', 'top', 'back', 'front')[:2 * len(sizes) - 1]:
        model.gradient_on(side)
    model.start_at(start)
    box = {'x': [repr(v) for v in limit], **{axis: ['0', size] for axis, size in zip('yz', sizes[1:])}}
    return run(model, cells, {'c': (capacity / 6000, 'J/(kg*K)'), DENSITY: SOLID[DENSITY], **values}, (seconds, 's', 1, 1e-5), regions=[('part', box)], fields={'k': (repr(k[0]), {'part': repr(k[1])}, 'W/(m*K)')})


def joined_exactly(k, seconds, limit=(8, 10), cells=10, source=lambda x, t: 0 * x, start=lambda x: 300 + 1000 * x, wall=None, capacity=3e6, parts=60, turns=()):
    """The means of the cells of ``joined``, from the exact solution in time of the balances of cells that are ``parts`` times thinner."""
    n, h = cells * parts, 0.1 / (cells * parts)
    x = (np.arange(n) + 0.5) * h
    conductivity = np.where((x > limit[0] / 100) & (x < limit[1] / 100), k[1], k[0])
    through = 2 / (1 / conductivity[1:] + 1 / conductivity[:-1]) / (h * h * capacity)
    matrix = np.diag(np.r_[through, 0] + np.r_[0, through]) - np.diag(through, 1) - np.diag(through, -1)
    first = 2 * conductivity[0] / (h * h * capacity) if wall else 0.0
    matrix[0, 0] += first
    rates, modes = np.linalg.eigh(matrix)
    u, stops = start(x), [0.0, *turns, seconds]
    for a, b in zip(stops, stops[1:]):
        middle = (a + b) / 2
        made = source(x, middle) / capacity
        made[0] += first * wall(middle) if wall else 0.0
        decay = np.maximum(rates, 0) * (b - a)
        u = modes @ (np.exp(-decay) * (modes.T @ u) + (b - a) * np.where(decay > 1e-12, -np.expm1(-decay) / np.where(decay > 1e-12, decay, 1.0), 1.0) * (modes.T @ made))
    return u.reshape(cells, parts).mean(axis=1)


STARTED = '(1+abs(t-t_a)/(t-t_a))/2'


@pytest.mark.parametrize('case, exact, told', [
    (dict(k=(15.0, 0.03), seconds=100.0), {}, True),                                       # the start has 1000 K/m everywhere, and so a flux of its own in each part
    (dict(k=(15.0, 0.03), seconds=100.0, limit=(4, 5)), {}, True),                         # a film of one cell
    (dict(k=(0.075, 15.0), seconds=40.0), {}, True),
    (dict(k=(15.0, 0.015), seconds=400.0, start='T_0', source='S_0*(1-x/b)*' + STARTED), dict(start=lambda x: 300 + 0 * x, source=lambda x, t: 2e5 * (1 - x / 0.1) * (t > 200), turns=(200.0,)), True),
    (dict(k=(150.0, 0.015), seconds=400.0, start='T_0', wall='T_0+D_T*' + STARTED), dict(start=lambda x: 300 + 0 * x, wall=lambda t: 300 + 50 * (t > 200), turns=(200.0,)), True),
    (dict(k=(15.0, 5.0), seconds=60.0), {}, False), (dict(k=(15.0, 1.5), seconds=200.0), {}, False), (dict(k=(15.0, 15.0), seconds=5.0), {}, False),
    (dict(k=(0.15, 30.0), seconds=3600.0, limit=(5, 10), cells=20), {}, False)])
def test_a_layer_at_a_limit_that_the_cells_do_not_follow_is_told(case, exact, told):
    """While the layer is thinner than the cells of both meshes, both have the same wrong flow. Where the cells follow it, the estimate covers the error and nothing is said."""
    result = joined(**case)
    means = joined_exactly(**{**{n: v for n, v in case.items() if n in ('k', 'seconds', 'limit', 'cells')}, **exact})
    error, limit = float(np.max(np.abs(of(result, 'field:T')[-1] - means))), estimate(result)['maximum'][-1]
    assert (error > limit) == told == ('limit_layer' in codes(result)), (error, limit)
    if told:
        note = next(n for n in report(result)['notices'] if n['code'] == 'limit_layer')
        assert note['sides'] == [] and 'Put an edge of the cells at each limit, and use smaller cells next to it' in note['message']


def test_a_layer_at_a_limit_is_told_in_a_plate_and_in_a_box():
    line, plate = joined((15.0, 0.03), 100.0), joined((15.0, 0.03), 100.0, sizes=('10', '10'), cells=(10, 3))
    np.testing.assert_allclose(of(plate, 'field:T')[-1][:, 1], of(line, 'field:T')[-1], rtol=1e-9)
    box = joined((15.0, 0.03), 100.0, sizes=('10', '10', '10'), cells=(10, 2, 2))
    np.testing.assert_allclose(of(box, 'field:T')[-1][:, 1, 1], of(line, 'field:T')[-1], rtol=1e-9)
    assert 'limit_layer' in codes(box) and 'limit_layer' in codes(plate) and 'limit_layer' in codes(joined((15.0, 0.03), 100.0, start='T_0+G_a*x*(1+y/b)', sizes=('10', '10'), cells=(10, 4)))
    assert 'limit_layer' not in codes(joined((15.0, 5.0), 60.0, start='T_0+G_a*x*(1+y/b)', sizes=('10', '10'), cells=(10, 4)))


STEP_IN_PLACE = '(1+(x-x_0)/abs(x-x_0))/2'


def one_expression(k, seconds, place, step=STEP_IN_PLACE, start='T_0+G_a*x', source=None, cells=10, sizes=('10',)):
    """The plate of ``joined`` without regions: its conductivity is an expression that steps at ``place``, which need not be an edge of the cells."""
    units = {'T_0': (300.0, 'K'), 'G_a': (1000.0, 'K/m'), 'S_0': (2e5, 'W/m3'), 'x_0': (place, 'm'), 'k_1': (k[0], 'W/(m*K)'), 'k_2': (k[1], 'W/(m*K)'), 'd': (3e-4, 'm')}
    conductivity = '(k_1+(k_2-k_1)*' + step + ')' if k[0] != k[1] else 'k_1'
    values = named(units, ' '.join((conductivity, start, source or '')))
    model = Deduction(sizes=sizes, source=source, conductivity=conductivity, transient=True, parameters=[(n, u) for n, (_, u) in values.items()])
    for side in ('left', 'right', 'bottom', 'top')[:2 * len(sizes)]:
        model.gradient_on(side)
    model.start_at(start)
    return run(model, cells, {'c': SOLID['c'], DENSITY: SOLID[DENSITY], **values}, (seconds, 's', 1, 1e-5))


@pytest.mark.parametrize('k, seconds, place, told', [
    ((0.03, 15.0), 10.0, 0.058, True), ((0.03, 15.0), 100.0, 0.058, True), ((15.0, 0.03), 100.0, 0.081, True), ((15.0, 0.03), 100.0, 0.08, True),
    ((15.0, 5.0), 60.0, 0.084, False), ((15.0, 0.03), 1000.0, 0.084, False), ((0.03, 15.0), 1000.0, 0.058, False)])
def test_a_layer_at_a_limit_inside_a_cell_is_told(k, seconds, place, told):
    """The mean of the cell joins two materials, and both meshes have the same wrong flow through it."""
    result = one_expression(k, seconds, place)
    error = float(np.max(np.abs(of(result, 'field:T')[-1] - joined_exactly(k, seconds, limit=(100 * place, 10)))))
    limit = estimate(result)['maximum'][-1]
    assert (error > limit) == told == ('limit_layer' in codes(result)), (error, limit)


def test_a_limit_inside_a_cell_is_told_in_a_plate():
    line, plate = (one_expression((0.03, 15.0), 10.0, 0.058, sizes=s, cells=c) for s, c in ((('10',), 10), (('10', '10'), (10, 3))))
    np.testing.assert_allclose(of(plate, 'field:T')[-1][:, 1], of(line, 'field:T')[-1], rtol=1e-9)
    assert 'limit_layer' in codes(plate) and 'limit_layer' not in codes(one_expression((15.0, 5.0), 60.0, 0.084, sizes=('10', '10'), cells=(10, 3)))


def test_a_steep_slope_inside_a_cell_is_a_limit():
    """Without an absolute value: the conductivity goes from one value to the other in a tenth of a cell."""
    assert 'limit_layer' in codes(one_expression((0.03, 15.0), 10.0, 0.058, step='1/(1+exp(-(x-x_0)/d))'))


@pytest.mark.parametrize('seconds, place, told', [(1.0, 0.06, True), (10.0, 0.06, True), (100000.0, 0.06, False), (300.0, 0.0637, False)])
def test_a_source_that_ends_at_a_face_of_one_material(seconds, place, told):
    """What enters the cold cell is a layer too. Inside a cell the mean of the source spreads it, and the estimate shows that."""
    k = (1.0, 1.0)
    result = one_expression(k, seconds, place, start='T_0', source='S_0*' + STEP_IN_PLACE)
    exact = joined_exactly(k, seconds, start=lambda x: 300 + 0 * x, source=lambda x, t: 2e5 * (x > place), parts=100)
    error, limit = float(np.max(np.abs(of(result, 'field:T')[-1] - exact))), estimate(result)['maximum'][-1]
    assert (error > limit) == told == ('limit_layer' in codes(result)), (error, limit)


def test_a_layer_that_cannot_be_calculated_again_is_not_taken_for_right(monkeypatch):
    def failing(*_):
        raise SpatialError('step_too_small', 'spatial', 'Too fast.')
    monkeypatch.setattr(limits, '_again', failing)
    note = next(n for n in report(joined((15.0, 0.03), 100.0))['notices'] if n['code'] == 'limit_layer')
    assert 'could not be settled' in note['message']


@pytest.mark.parametrize('source, told', [
    ('S_0*(1+g*exp(-((x-x_0)/d)^2))*(%s)', True), ('S_0*(1+g*exp(-((x-x_0)/d)^2)*(%s))', True), ('S_0*(1+g*exp(-((x-x_0)/d)^2)*' + STEP + ')', True),
    ('S_0*(%s)', False), ('S_0*(1+x/b)*(%s)', False), ('S_0*(1+x/b*' + STEP + ')', False)])
def test_a_thin_spot_that_is_switched_in_time_is_told(source, told):
    """A switch has no t of its own once its sign is fixed, so the datum seemed to be the one of the start."""
    units = {'S_0': (1.0, 'kg/(m3*s)'), 'g': (5.0, '1'), 'b': (0.03, 'm'), 'd': (1e-4, 'm'), 'x_0': (0.0325, 'm'), 't_a': (3.0, 's'), 't_b': (3.5, 's')}
    source = source % OTHER if '%s' in source else source
    assert ('uneven_data' in codes(alone(source, named(units, source), 20, (10, 's', 1, 1e-3), 1e-10))) == told


def test_every_interval_between_turns_is_looked_at(monkeypatch):
    """A source that goes on and off ten times, and a spot in one of the 20 intervals, more than those that were looked at."""
    t, x, read = symbol('t'), symbol('x'), execution.read_problem
    on = lambda n: (1 + sp.Abs(t - n) / (t - n)) / 2
    even = sum(on(n) - on(n + 1) for n in range(1, 20, 2))

    def told(source):
        def changed(request):
            name, problem = read(request)
            return name, replace(problem, balances=(replace(problem.balances[0], source=source * symbol('S_0')),))
        monkeypatch.setattr(execution, 'read_problem', changed)
        return 'uneven_data' in codes(alone('S_0', {'S_0': (1.0, 'kg/(m3*s)')}, 20, (20, 's', 1, 1e-3), 1e-10))
    spot = 5 * sp.exp(-((x - sp.Float(0.0325)) / sp.Float(1e-4)) ** 2)
    assert not told(even) and all(told(even + spot * (on(n) - on(n + 1))) for n in (4, 11, 17))


@pytest.mark.parametrize('g', [0.0, 5.0])
def test_a_thin_spot_of_a_side_that_is_switched_in_time_is_told(g):
    units = {'c_1': KG, 'g': '1', 'x_0': 'm', 'd': 'm', 't_a': 's', 't_b': 's'}
    model = Species(sizes=('10', '10'), transient=True, parameters=tuple(units.items()))
    model.temperature_on('left', 'c_1*(1+g*exp(-((y-x_0)/d)^2)*(%s))' % OTHER)
    for side in ('right', 'bottom', 'top'):
        model.gradient_on(side)
    model.start_at('c_1')
    values = {'c_1': 1.0, 'g': g, 'x_0': 0.0325, 'd': 1e-4, 't_a': 3.0, 't_b': 3.5}
    result = run(model, (4, 20), {D: (1e-9, DIFF), **{n: (v, units[n]) for n, v in values.items()}}, (10, 's', 1, 1e-3))
    assert ('uneven_data' in codes(result)) == (g > 0)
