"""F7-S1: the spatial core is not about one physics, one dimension or one kind of mesh.

Species diffusion, heat and species in one model, three coordinates and
triangular cells go through the same code as heat in a plate. The exact
solutions are closed forms written here.
"""
import math
import re
from pathlib import Path

import numpy as np
import pytest

from core.spatial import SpatialError, finite_volume, prepare, resolve
from core.spatial.finite_volume import Coefficients
from core.spatial.mesh import Mesh, check
from core.spatial.structured import to_mesh
from spatial_models import FLUX, SOURCE, Deduction, Species, recipe
from test_spatial_references import centres, field, report, solve_box, uniform

RHO, D = 'rho__dominio__None', 'D__dominio__None'
KG, RATE, DIFF, SPEED = 'kg/m3', '1/s', 'm2/s', 'm/s'


def preview(model):
    return prepare({'draft': model.draft, 'spatialExecution': None})


def run(model, cells, values, **options):
    return resolve({'draft': model.draft, 'spatialExecution': recipe(preview(model), cells, values=values, **options)})


def series(result, name):
    return next(s['valores'] for s in result['series'] if s['id'] == name)


def refused(code, action):
    with pytest.raises(SpatialError) as caught:
        action()
    assert caught.value.code == code, str(caught.value)


# --- the core names no physics -----------------------------------------------------------------------------------

def test_the_core_names_no_physics_and_no_shape():
    """Only the producer of structured meshes and its notices may speak of the box they cut."""
    words = re.compile(r'heat|temperat|fourier|thermal|conductiv|conduction|convection|insulat|fick\b|species|concentration|molar|celsius|navier|stokes', re.I)
    allowed = {('execution.py', 'concentration'): 1}      # an example inside a message to the user
    for path in sorted((Path(__file__).parents[1] / 'core' / 'spatial').glob('*.py')):
        found = [m.group().lower() for m in words.finditer(path.read_text(encoding='utf8'))]
        extra = [w for w in found if (path.name, w) not in allowed]
        assert not extra and len(found) <= sum(v for (name, _), v in allowed.items() if name == path.name), (path.name, found)
    for name in ('mesh.py', 'finite_volume.py', 'linear.py', 'problem.py', 'expressions.py'):
        assert not re.search(r'rectangle|\bplate\b|\bwall\b|\b2D\b', (Path(__file__).parents[1] / 'core' / 'spatial' / name).read_text(encoding='utf8')), name


# --- species: Fick's law with production and consumption --------------------------------------------------------

def test_diffusion_with_consumption_is_second_order():
    """D c'' = k_r c, given value at 0 and closed at L: c = c_w cosh(m (L - x))/cosh(m L), m^2 = k_r/D."""
    model = Species(sizes=('10',), consumed='k_r*rho', parameters=(('k_r', RATE), ('c_w', KG)))
    model.temperature_on('left', 'c_w')
    model.gradient_on('right')
    shown = preview(model)
    assert [(f['id'], f['family'], f['unit'], f['fluxUnit'], f['totalUnit']) for f in shown['fields']] == [(RHO, 'matter', 'kg/m^3', 'kg/(m^2*s)', 'kg/(m^2*s)')]
    d, k, c, m, errors = 1e-6, 1e-3, 2.0, math.sqrt(1e3), []
    for cells in (20, 40, 80):
        result = run(model, cells, {D: (d, DIFF), 'k_r': (k, RATE), 'c_w': (c, KG)})
        x = np.array(result['ejes'][0]['valores'])
        errors.append(np.max(np.abs(field(result, 'field:' + RHO) - c * np.cosh(m * (0.1 - x)) / math.cosh(m * 0.1))))
        assert report(result)['errorEstimate']['fields'][RHO]['maximum'] >= errors[-1]
    assert math.log2(errors[1] / errors[2]) == pytest.approx(2, abs=0.05), errors
    assert series(result, 'total:' + RHO + ':left') == pytest.approx(-d * c * m * math.tanh(m * 0.1), rel=2e-3)
    assert series(result, 'production:' + RHO) == pytest.approx(series(result, 'total:' + RHO + ':left'), rel=1e-11)


def test_species_and_heat_with_the_same_numbers_give_the_same_field():
    """Two materials, production, a given value, a given flux, an exchange and a closed side, in two coordinates."""
    region = {'regions': [('a', {'x': ['0', '8'], 'y': ['0', '10']})]}
    heat = Deduction(source='S_0', varying=True, parameters=[('S_0', 'W/m3'), ('u_w', 'K'), ('u_e', 'K'), ('h', 'W/(m2*K)'), ('q_w', 'W/m2')])
    mass = Species(produced='S_0', varying=True, parameters=[('S_0', 'kg/(m3*s)'), ('u_w', KG), ('u_e', KG), ('h', SPEED), ('q_w', 'kg/(m2*s)')])
    results = []
    for model, units, k in ((heat, ('W/m3', 'K', 'K', 'W/(m2*K)', 'W/m2'), ('k', 'W/(m*K)')), (mass, ('kg/(m3*s)', KG, KG, SPEED, 'kg/(m2*s)'), (D, DIFF))):
        model.temperature_on('left', 'u_w')
        model.gradient_on('right')
        model.flux_on('bottom', 'q_w')
        model.convection_on('top', 'h', 'u_e')
        values = dict(zip(('S_0', 'u_w', 'u_e', 'h', 'q_w'), zip((900.0, 400.0, 350.0, 7.0, 20.0), units)))
        results.append(run(model, (10, 6), values, fields={k[0]: ('2', {'a': '0.3'}, k[1])}, **region))
    np.testing.assert_allclose(field(results[1], 'field:' + RHO), field(results[0]), rtol=1e-13)
    assert series(results[1], 'total:' + RHO + ':top') == pytest.approx(series(results[0], 'total:T:top'), rel=1e-12)


def test_a_field_below_zero_is_reported():
    """A consumption that does not depend on the amount takes out more than there is."""
    model = Species(sizes=('10',), consumed='r_0', parameters=(('r_0', 'kg/(m3*s)'), ('c_w', KG)))
    model.temperature_on('left', 'c_w')
    model.gradient_on('right')
    codes = [[n['code'] for n in report(run(model, 20, {D: (1e-6, DIFF), 'r_0': (r, 'kg/(m3*s)'), 'c_w': (1.0, KG)}))['notices']] for r in (1e-4, 1e-3)]
    assert codes == [[], ['negative_values']]


# --- two fields in one model -------------------------------------------------------------------------------------

def test_heat_of_reaction_couples_two_deduced_balances():
    """k T'' + H k_r c = 0 with D c'' = k_r c, so T + (H D/k) c is linear in x."""
    model = Species(sizes=('10',), consumed='k_r*rho', parameters=(('k_r', RATE), ('c_w', KG), ('H_r', 'J/kg'), ('T_w', 'K'), ('k', 'W/(m*K)')))
    model.temperature_on('left', 'c_w')
    model.gradient_on('right')
    model.family = 'energy'
    law = [e['id'] for e in model.report['equations'] if e['family'] == 'energy' and e['current']][-1]
    row = model.op('apply_zero', sources=[law], symbol=model.q('velocity_energy__dominio(x, y, z, t)'), reason='At rest')
    row = model.op('change_dependencies', sources=[row], symbol=model.q('rho_mixture__dominio(x, y, z, t)'), dependencies=[], reason='Dilute')
    row = model.op('change_dependencies', sources=[row], symbol=model.q('u_specific__dominio(x, y, z, t)'), dependencies=[model.q('x')], reason='Steady')
    model.op('declare_function', name='T', unit='K', dependencies=[model.q('x')])
    released = model.op('declare_relation', relationKind='constitutive', left=model.q(SOURCE), right=model.text('H_r*k_r') + '*' + model.q(RHO + '(x)'), reason='Heat of reaction')
    row = model.op('substitute', sources=[row], relation=released, symbol=model.q(SOURCE))
    law = model.op('declare_fourier_law', sources=[row], symbol=model.q(FLUX), potential=model.q('T(x)'), coefficient=model.text('k'), reason='Isotropic')
    row = model.op('substitute', sources=[row], relation=law, symbol=model.q(FLUX))
    row = model.op('expand_spatial_operators', sources=[row], domains=[model.domain])
    model.op('declare_condition', conditionKind='dirichlet', sources=[row], domains=[model.domain], boundary='left', symbol=model.q('T(x)'), right=model.q('T_w'), reason='Given')
    refused('missing_condition', lambda: preview(model))
    model.op('declare_condition', conditionKind='dirichlet', sources=[row], domains=[model.domain], boundary='right', symbol=model.q('T(x)'), right=model.q('T_w'), reason='Given')
    assert preview(model)['limits']['cells'] == 5000     # half as many for two fields
    d, c, m, k, h, errors = 1e-6, 2.0, math.sqrt(1e3), 0.6, 1e6, []
    for cells in (40, 80):
        result = run(model, cells, {D: (d, DIFF), 'k_r': (1e-3, RATE), 'c_w': (c, KG), 'H_r': (h, 'J/kg'), 'T_w': (300.0, 'K'), 'k': (k, 'W/(m*K)')})
        x, beta = np.array(result['ejes'][0]['valores']), h * d / k
        amount = c * np.cosh(m * (0.1 - x)) / math.cosh(m * 0.1)
        errors.append(np.max(np.abs(field(result) - (300 + beta * (c - amount) + beta * (c / math.cosh(m * 0.1) - c) * x / 0.1))))
        assert report(result)['errorEstimate']['fields']['T']['maximum'] >= errors[-1]
    assert math.log2(errors[0] / errors[1]) == pytest.approx(2, abs=0.05), errors


def closed_sides(count):
    return {(axis, end): (0, 1, 0) for axis in range(count) for end in ('lower', 'upper')}


def test_a_reversible_change_between_two_fields_is_exact_in_the_sum():
    """a <-> b with equal diffusion: a + b obeys Laplace, and a - K b decays as sinh. Second order for both."""
    d, forward, back, errors = 0.7, 30.0, 10.0, []
    m = math.sqrt((forward + back) / d)
    part = lambda x: np.sinh(m * (1 - x)) / math.sinh(m)
    # a + b = 4 - 2 x, and forward a - back b = w(x) with w(0) = 40, w(1) = 0
    a = lambda x: (40 * part(x) + back * (4 - 2 * x)) / (forward + back)
    b = lambda x: 4 - 2 * x - a(x)
    for n in (80, 160):
        rows = [{(0, 'lower'): (1, 0, float(f(0.0))), (0, 'upper'): (1, 0, float(f(1.0)))} for f in (a, b)]
        mesh, found = solve_box(uniform((1,), (n,)), [d, d], [0, 0], rows, [[-forward, back], [forward, -back]])
        x = mesh.centres[:, 0]
        errors.append(max(np.max(np.abs(found.values[0] - a(x))), np.max(np.abs(found.values[1] - b(x)))))
        np.testing.assert_allclose(found.values.sum(axis=0), 4 - 2 * x, rtol=1e-12)
        assert np.all(found.cell_balance < 1e-13)
    assert math.log2(errors[0] / errors[1]) == pytest.approx(2, abs=0.05), errors


@pytest.mark.parametrize('reaction, sides, code', [
    ([[1.0]], 'given', 'growing_source'),
    ([[-1.0, 1.0], [1.0, -1.0]], 'closed', 'undetermined_field'),               # the sum is known only up to a constant
    ([[-1.0, 1e6], [1e-6, -1.0]], 'closed', 'undetermined_field'),              # the same with other units
    ([[-1.0, 1.0], [2.0, -2.0]], 'closed', 'undetermined_field'),
    ([[-1.0, 2.0], [2.0, -1.0]], 'given', 'coupling_not_certified'),
    ([[-1.0, -1.0], [1.0, -1.0]], 'given', 'coupling_not_certified'),
    ([[0.0, 0.0], [1.0, 0.0]], 'closed', 'undetermined_field'),
])
def test_couplings_without_one_steady_solution_are_refused(reaction, sides, code):
    m = len(reaction)
    rows = [closed_sides(2) if sides == 'closed' else {k: (1, 0, 1) for k in closed_sides(2)}] * m
    refused(code, lambda: solve_box(uniform((1, 1), (4, 4)), [1] * m, [0] * m, rows, reaction))


def test_couplings_that_lose_amount_need_no_given_value():
    mesh, found = solve_box(uniform((1, 1), (4, 4)), [1, 3], [5, 0], [closed_sides(2)] * 2, [[-2.0, 1.0], [2.0, -3.0]])
    np.testing.assert_allclose(found.values[0], 15 / 4, rtol=1e-13)         # -2 a + b + 5 = 0 and 2 a = 3 b
    np.testing.assert_allclose(found.values[1], 5 / 2, rtol=1e-13)


def test_a_loss_that_differs_by_region_is_certified():
    """a <-> b in the whole body, and b is lost only in one half: the same weights serve both halves."""
    plain, lossy = np.array([[-1.0, 1.0], [1.0, -1.0]]), np.array([[-1.0, 1.0], [1.0, -1.01]])
    for blocks, expected in (((plain, lossy), True), ((np.array([[-1, .05], [1, -1]]), np.array([[-1, .05], [1, -100]])), True),
                             ((np.array([[-1, 3.0], [.1, -1]]), np.array([[-1, .1], [3.0, -1]])), False)):      # stable apart, without common weights
        block = np.stack([blocks[0], blocks[1]], axis=2).astype(float)
        assert finite_volume._certified(block) == (expected, expected)
        units = np.array([1e8, 1e-8])
        assert finite_volume._certified(block * np.outer(units, 1 / units)[:, :, None]) == (expected, expected)


def test_no_certified_coupling_is_singular_or_growing():
    """Against the eigenvalues of the whole system, for random couplings that change from half to half."""
    chance, n, accepted = np.random.default_rng(7), 8, 0
    line = n ** 2 * (2 * np.eye(n) - np.eye(n, k=1) - np.eye(n, k=-1))
    line[0, 0] = line[-1, -1] = n ** 2          # closed ends: only the reaction can hold the fields
    for _ in range(400):
        m = int(chance.integers(2, 4))
        halves = 10 ** chance.uniform(-1, 1.5, (m, m, 2))
        for i in range(m):
            halves[i, i] = -np.sum(np.delete(halves[i], i, axis=0), axis=0) * chance.uniform(0.7, 1.6)
        block = np.repeat(halves, n // 2, axis=2)
        fine, strictly = finite_volume._certified(block)
        if fine and strictly:
            accepted += 1
            whole = np.block([[line * (i == j) - np.diag(block[i, j]) for j in range(m)] for i in range(m)])
            assert np.min(np.real(np.linalg.eigvals(whole))) > 0
    assert 40 < accepted < 360


@pytest.mark.parametrize('rate, told', [(1e-2, False), (0.1, False), (1.0, True), (1e3, True)])
def test_a_reaction_layer_thinner_than_the_cells_is_reported(rate, told):
    """c = c_w cosh(m (L - x))/cosh(m L): when 1/m is below the cell size the total is far too low, and the result says it."""
    model = Species(sizes=('10',), consumed='k_r*rho', parameters=(('k_r', RATE), ('c_w', KG)))
    model.temperature_on('left', 'c_w')
    model.gradient_on('right')
    result = run(model, 20, {D: (1e-6, DIFF), 'k_r': (rate, RATE), 'c_w': (2, KG)})
    m = math.sqrt(rate / 1e-6)
    error = abs(series(result, 'total:' + RHO + ':left') + 1e-6 * 2 * m * math.tanh(m * 0.1))
    assert [(n['code'], n['sides']) for n in report(result)['notices']] == ([('reaction_layer', ['left'])] if told else [])
    assert (error > report(result)['errorEstimate']['fields'][RHO]['sides']['left']) == told


def test_a_fast_reversible_change_in_equilibrium_has_no_layer():
    """The rate is large, but both sides hold the equilibrium values, so nothing varies within one cell. Out of equilibrium it does."""
    from types import SimpleNamespace
    from core.spatial.notices import _layers
    for other, count in ((1.0, 0), (3.0, 2)):
        rows = [{(0, 'lower'): (1, 0, 2.0), (0, 'upper'): (1, 0, 4.0)}, {(0, 'lower'): (1, 0, other), (0, 'upper'): (1, 0, 2.0)}]
        grid = uniform((1,), (20,))
        mesh, found = solve_box(grid, [1, 1], [0, 0], rows, [[-1e6, 2e6], [1e6, -2e6]])
        told, ones = [], np.ones((2, mesh.cells))
        nothing = np.ones((2, len(mesh.part)))
        data = Coefficients(ones, 0 * ones, np.array([[-1e6, 2e6], [1e6, -2e6]])[:, :, None] * np.ones(mesh.cells), nothing, 0 * nothing, nothing, nothing)
        sides = [SimpleNamespace(field=f, side=p, kind='value') for f in 'ab' for p in mesh.parts]
        _layers(SimpleNamespace(fields=['a', 'b'], conditions=sides), mesh, data, found, lambda field: lambda code, where, message: told.append((field, code)))
        assert len(told) == count


# --- three coordinates through the whole path -------------------------------------------------------------------

@pytest.mark.parametrize('kind', ['energy', 'matter'])
def test_a_deduced_box_in_three_coordinates(kind):
    """u = u_0 + A exp(p (x + y) + m z): given values and given gradients on the six sides."""
    data = [('A', None), ('u_0', None), ('p', '1/m'), ('m_z', '1/m'), ('E', '1'), ('C', '1')]
    shape = '(-A)*exp(p*(x+y)+m_z*z)*(m_z^2+2*p^2)'
    if kind == 'energy':
        unit, law = 'K', ('k', 'W/(m*K)')
        model = Deduction(sizes=('1', '1', '1'), unit='m', source='k_s*' + shape, parameters=[(n, u or unit) for n, u in data] + [('k_s', law[1])])
    else:
        unit, law = KG, (D, DIFF)
        model = Species(sizes=('1', '1', '1'), unit='m', produced='k_s*' + shape, parameters=[(n, u or unit) for n, u in data] + [('k_s', law[1])])
    model.temperature_on('left', 'u_0+A*exp(p*y+m_z*z)')
    model.gradient_on('right', 'A*p*E*exp(p*y+m_z*z)')
    model.temperature_on('bottom', 'u_0+A*exp(p*x+m_z*z)')
    model.temperature_on('top', 'u_0+A*E*exp(p*x+m_z*z)')
    model.gradient_on('back', '-A*m_z*exp(p*(x+y))')
    model.temperature_on('front', 'u_0+A*C*exp(p*(x+y))')
    p, m, errors = 0.8, 1.1, []
    values = {law[0]: (2.0, law[1]), 'k_s': (2.0, law[1]), 'A': (10.0, unit), 'u_0': (300.0, unit), 'p': (p, '1/m'), 'm_z': (m, '1/m'), 'E': (math.exp(p), '1'), 'C': (math.exp(m), '1')}
    name = model.temperature.split('(')[0]
    for cells in (5, 10):
        result = run(model, cells, values)
        x, y, z = centres(result)
        error = np.abs(field(result, 'field:' + name) - 300 - 10 * np.exp(p * (x + y) + m * z))
        errors.append(np.mean(error ** 2) ** 0.5)
        assert report(result)['errorEstimate']['fields'][name]['maximum'] >= error.max()
    assert math.log2(errors[0] / errors[1]) == pytest.approx(2, abs=0.2), errors
    assert report(result)['cells'] == 1000 and report(result)['checkCells'] == 27000


def test_the_edges_of_a_box_have_the_same_notices_as_the_corners_of_a_plate():
    """A body that does not change along z gives the totals of the plate times its depth, with the same warnings."""
    found = []
    for sizes, cells in ((('10', '10'), (10, 10)), (('10', '10', '5'), (10, 10, 4))):
        model = Deduction(sizes=sizes, varying=True, parameters=[('T_h', 'K'), ('T_c', 'K')])
        model.temperature_on('left', 'T_h')
        model.temperature_on('top', 'T_c')
        for side in ('right', 'bottom', *(('back', 'front') if len(sizes) == 3 else ())):
            model.gradient_on(side)
        box = lambda a, b: {'x': [a, b], 'y': [a, b], **({'z': ['0', '5']} if len(sizes) == 3 else {})}
        result = run(model, cells, {'T_h': (400.0, 'K'), 'T_c': (300.0, 'K')}, regions=[('a', box('0', '5')), ('b', box('5', '10'))], fields={'k': ('1', {'a': '50', 'b': '50'}, 'W/(m*K)')})
        found.append((series(result, 'total:T:left'), [(n['code'], n['sides']) for n in report(result)['notices']]))
    assert found[0][1] == found[1][1] == [('corner_jump', ['left', 'top']), ('material_point', ['left', 'top'])]
    assert found[1][0] == pytest.approx(0.05 * found[0][0], rel=1e-10)


@pytest.mark.parametrize('cells', [(1, 1), (2, 2)])
def test_a_corner_jump_is_reported_on_the_coarsest_meshes(cells):
    model = Deduction(sizes=('10', '10'), parameters=[('T_h', 'K'), ('T_c', 'K')])
    for side, value in (('left', 'T_h'), ('right', 'T_h'), ('bottom', 'T_c'), ('top', 'T_c')):
        model.temperature_on(side, value)
    result = run(model, cells, {'T_h': (400.0, 'K'), 'T_c': (300.0, 'K'), 'k': ('50', 'W/(m*K)')})
    assert len([n for n in report(result)['notices'] if n['code'] == 'corner_jump']) == 4


# --- cells that are not boxes ------------------------------------------------------------------------------------

def triangles(n):
    """An equilateral triangle of side 1 cut in n^2 equilateral triangles, from its vertices and edges only."""
    point = lambda i, j: np.array([(i + j / 2) / n, j * math.sqrt(3) / 2 / n])
    cells = [((i, j), (i + 1, j), (i, j + 1)) for j in range(n) for i in range(n - j)] + [((i + 1, j), (i + 1, j + 1), (i, j + 1)) for j in range(n) for i in range(n - j - 1)]
    centre = np.array([sum(point(*v) for v in c) / 3 for c in cells])
    edges = {}
    for number, corners in enumerate(cells):
        for a, b in zip(corners, corners[1:] + corners[:1]):
            edges.setdefault(frozenset((a, b)), []).append(number)
    rows = sorted(edges.items(), key=lambda e: -len(e[1]))
    inner = sum(len(o) == 2 for _, o in rows)
    owner, neighbour = np.array([o[0] for _, o in rows]), np.array([o[1] for _, o in rows[:inner]])
    ends = np.array([[point(*v) for v in e] for e, _ in rows])
    along, middle = ends[:, 1] - ends[:, 0], ends.mean(axis=1)
    length = np.linalg.norm(along, axis=1)
    normal = np.stack([along[:, 1], -along[:, 0]], axis=1) / length[:, None]
    distance = np.einsum('ij,ij->i', middle - centre[owner], normal)
    normal, distance = normal * np.sign(distance)[:, None], np.abs(distance)
    outward = normal[inner:]
    part = np.where(outward[:, 1] < -0.9, 0, np.where(outward[:, 0] > 0, 1, 2))
    return Mesh(np.full(len(cells), math.sqrt(3) / 4 / n ** 2), centre, np.full(len(cells), -1), owner, neighbour, length, normal, middle, distance,
                np.einsum('ij,ij->i', centre[neighbour] - middle[:inner], normal[:inner]), ('base', 'right', 'left'), part)


def on_triangles(n, exact, laplacian):
    mesh = check(triangles(n))
    faces, ones = len(mesh.owner) - mesh.inner, np.ones((1, len(mesh.owner) - mesh.inner))
    data = Coefficients(np.full((1, mesh.cells), 2.0), -2.0 * laplacian(*mesh.centres.T)[None] * np.ones((1, mesh.cells)), np.zeros((1, 1, mesh.cells)), ones, 0 * ones,
                        exact(*mesh.face_centres[mesh.inner:].T).reshape(1, faces), 2 * ones)
    return mesh, finite_volume.solve(mesh, data, ['u'])


def test_the_same_scheme_solves_on_triangular_cells():
    linear = lambda x, y: 3 + 2 * x - 5 * y
    mesh, found = on_triangles(6, linear, lambda x, y: 0 * x)
    np.testing.assert_allclose(found.values[0], linear(*mesh.centres.T), rtol=1e-12)
    np.testing.assert_allclose(found.flux_vectors(mesh, 0), np.tile([-4.0, 10.0], (mesh.cells, 1)), rtol=1e-10)
    exact, errors = lambda x, y: np.sin(2 * x) * np.exp(y), []
    for n in (8, 16, 32):
        mesh, found = on_triangles(n, exact, lambda x, y: -3 * exact(x, y))
        errors.append(np.max(np.abs(found.values[0] - exact(*mesh.centres.T))))
        assert found.cell_balance[0] < 1e-13
    assert math.log2(errors[1] / errors[2]) > 1.8, errors


def test_meshes_on_which_the_scheme_would_be_wrong_are_refused():
    mesh = triangles(3)
    change = lambda **fields: Mesh(**{**mesh.__dict__, **fields})
    refused('invalid_mesh', lambda: check(change(areas=mesh.areas * np.where(np.arange(len(mesh.areas)) == 0, 1.01, 1))))
    refused('invalid_mesh', lambda: check(change(volumes=mesh.volumes * 1.01)))
    refused('invalid_mesh', lambda: check(change(neighbour=mesh.owner[:mesh.inner])))
    refused('invalid_mesh', lambda: check(change(face_centres=mesh.face_centres + 10)))
    # Two bodies in one mesh, and a row of cells whose centres are not in front of the ends where the conditions are given.
    two = lambda a: np.concatenate([a, a])
    inner, n = mesh.inner, mesh.cells
    both = lambda a, shift=0: np.concatenate([a[:inner], a[:inner] + shift, a[inner:], a[inner:] + shift])
    refused('invalid_mesh', lambda: check(Mesh(two(mesh.volumes), two(mesh.centres), two(mesh.regions), both(mesh.owner, n), np.concatenate([mesh.neighbour, mesh.neighbour + n]), both(mesh.areas),
                                               both(mesh.normals), both(mesh.face_centres), both(mesh.owner_distance), two(mesh.neighbour_distance), mesh.parts, two(mesh.part))))
    box = to_mesh(uniform((1, 1), (4, 1)), [(str(a) + e, a, e) for a in (0, 1) for e in ('lower', 'upper')])
    owner_distance = box.owner_distance + 0.3 * box.normals[:, 1] * -1
    refused('not_orthogonal', lambda: check(Mesh(**{**box.__dict__, 'centres': box.centres + [0, 0.3], 'owner_distance': owner_distance})))
    # The same cells after a shear keep closed faces and right volumes, but the lines between centres are no longer normal to them.
    shear = np.array([[1.0, 0.0], [0.4, 1.0]])
    ends = np.stack([mesh.normals[:, 1], -mesh.normals[:, 0]], axis=1) * mesh.areas[:, None] @ shear
    length = np.linalg.norm(ends, axis=1)
    normals = np.stack([-ends[:, 1], ends[:, 0]], axis=1) / length[:, None]
    centre, middle = mesh.centres @ shear, mesh.face_centres @ shear
    distance = lambda cells, rows: np.abs(np.einsum('ij,ij->i', middle[rows] - centre[cells], normals[rows]))
    rows = slice(None, mesh.inner)
    refused('not_orthogonal', lambda: check(change(centres=centre, face_centres=middle, areas=length, normals=normals, owner_distance=distance(mesh.owner, slice(None)),
                                                   neighbour_distance=distance(mesh.neighbour, rows))))
