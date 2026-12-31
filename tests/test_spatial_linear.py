"""F7-N2: the iterative solver of large linear systems against the direct one, on many random problems.

The systems come from the finite volumes of random bodies or are written here; no answer is compared with the code under test.
"""
import logging
import warnings
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest
import scipy.sparse as sparse
from scipy.sparse.linalg import splu

from core.cancellation import Cancelled, stoppable
from core.spatial import finite_volume, linear, linear_multigrid, transient
from core.spatial.errors import SpatialError
from core.spatial.finite_volume import Coefficients
from core.spatial.linear import DIRECT, ITERATIVE, factorize, matrix_of
from core.spatial.mesh import Mesh, check
from core.spatial.structured import Grid, spaced_edges, to_mesh


def body(shape, ratio=1.0):
    grid = Grid(tuple(spaced_edges(0.0, 1.0, n, ratio, [], 'x') for n in shape), np.full(shape, -1))
    return to_mesh(grid, [(str(a) + end, a, end) for a in range(len(shape)) for end in ('lower', 'upper')])


def triangles(count, seed):
    """Equilateral triangles in a parallelogram, with the cells in a random order: no rows and no axes."""
    height, corners, order = np.sqrt(3) / 2, [], np.random.default_rng(seed).permutation(2 * count * count)
    for j in range(count):
        for i in range(count):
            a, b, c, d = ((p + q / 2, q * height) for p, q in ((i, j), (i + 1, j), (i, j + 1), (i + 1, j + 1)))
            corners += [(a, b, c), (b, d, c)]
    corners = np.array(corners)[np.argsort(order)]
    seen, inner, outer = {}, [], []
    for cell, points in enumerate(corners):
        for k in range(3):
            ends = points[k], points[(k + 1) % 3]
            seen.setdefault(tuple(sorted(tuple(np.round(p, 6)) for p in ends)), []).append((cell, *ends))
    for sides in seen.values():
        (inner if len(sides) == 2 else outer).append(sides)
    faces, centres = inner + outer, corners.mean(axis=1)
    p, q = np.array([f[0][1] for f in faces]), np.array([f[0][2] for f in faces])
    lengths = np.linalg.norm(q - p, axis=1)
    normals = np.stack([(q - p)[:, 1], (p - q)[:, 0]], axis=1) / lengths[:, None]
    owner, neighbour = np.array([f[0][0] for f in faces]), np.array([f[1][0] for f in inner])
    apart = np.full(len(faces), height / 3)
    return check(Mesh(volumes=np.full(len(corners), height / 2), centres=centres, regions=np.full(len(corners), -1), owner=owner, neighbour=neighbour, areas=lengths, normals=normals,
                      face_centres=(p + q) / 2, owner_distance=apart, neighbour_distance=apart[:len(inner)], parts=('rim',), part=np.zeros(len(outer), dtype=int)))


def problem(mesh, random, decades=0.0, fields=1, reaction=None, exchange=None):
    """Random coefficients over ``decades``, sources and side values; ``exchange``: decades of a transfer coefficient on every side."""
    cells, sides = mesh.cells, len(mesh.owner) - mesh.inner
    diffusion = 10 ** random.uniform(-decades / 2, decades / 2, (fields, cells))
    alpha, beta = np.ones((fields, sides)), np.zeros((fields, sides))
    if exchange is not None:
        alpha, beta = 10 ** random.uniform(*exchange, (fields, sides)), np.ones((fields, sides))
    return Coefficients(diffusion, random.uniform(-1, 1, (fields, cells)), np.zeros((fields, fields, cells)) if reaction is None else reaction, alpha, beta,
                        alpha * random.uniform(0, 1, (fields, sides)), diffusion[:, mesh.owner[mesh.inner:]])


def system(mesh, data, monkeypatch):
    """The matrix and the first right side that the finite volumes ask to solve."""
    kept = {}

    class Stop(Exception):
        pass

    def keep(matrix):
        def ask(right):
            kept.update(matrix=matrix, right=right.copy())
            raise Stop
        return ask
    with monkeypatch.context() as patch:
        patch.setattr(linear, 'factorize', keep)
        with pytest.raises(Stop):
            finite_volume.solve(mesh, data, ['u' + str(n) for n in range(len(data.diffusion))])
    return kept['matrix'], kept['right']


def both(mesh, data, monkeypatch):
    """The complete solution with each solver, and the report of the iterative one."""
    found, original = [], linear.Solver
    for method in (DIRECT, ITERATIVE):
        with monkeypatch.context() as patch:
            patch.setattr(linear, 'factorize', lambda matrix: original(matrix, method))
            with linear.observed() as reports:
                found.append(finite_volume.solve(mesh, data, ['u' + str(n) for n in range(len(data.diffusion))]))
    return *found, reports[0]


def same(one, other, tolerance):
    span = np.ptp(one.values, axis=1)[:, None]
    assert np.all(np.abs(one.values - other.values) <= tolerance * span)
    assert np.max(np.abs(one.flows - other.flows)) <= tolerance * np.max(np.abs(one.flows))
    assert other.residual < 1e-13 and np.all(other.balance < 1e-13) and np.all(other.cell_balance < 1e-13)


def reversible(cells, forward, back, spread, random):
    """A <=> B with rates that change from cell to cell."""
    one, two = forward * 10 ** random.uniform(-spread, spread, cells), back * 10 ** random.uniform(-spread, spread, cells)
    return np.array([[-one, two], [one, -two]])


# --- the same answer as the direct solver ---------------------------------------------------------------------------

@pytest.mark.parametrize('seed', range(24))
def test_random_bodies_give_the_field_of_the_direct_solver(seed, monkeypatch):
    random = np.random.default_rng(seed)
    dimension = 2 + seed % 2
    shape = tuple(int(n) for n in random.integers(*((45, 80) if dimension == 2 else (11, 19)), dimension))
    mesh = body(shape, float(random.choice([1, 30, 1000])))
    data = problem(mesh, random, decades=float(random.choice([0, 2, 6, 8])), exchange=None if seed % 3 else (-2, 3))
    direct, iterative, report = both(mesh, data, monkeypatch)
    assert report['method'] == ITERATIVE and report['reason'] is None and report['iterations'] > 0
    same(direct, iterative, 1e-11)


@pytest.mark.parametrize('forward, back, spread, decades', [(1e3, 1e3, 0, 0), (1.0, 1e-3, 0, 0), (1e6, 1e3, 0, 2), (10.0, 1e5, 1, 0), (1e3, 10.0, 1, 6), (1e8, 1e2, 2, 0)])
@pytest.mark.parametrize('shape', [(50, 50), (14, 14, 14)])
def test_reversible_reaction_couples_two_fields_whatever_their_units(shape, forward, back, spread, decades, monkeypatch):
    random, mesh = np.random.default_rng(5), body(shape)
    data = problem(mesh, random, decades=decades, fields=2, reaction=reversible(mesh.cells, forward, back, spread, random))
    monkeypatch.setattr(finite_volume, '_require_one_solution', lambda *_: None)     # its certificate is tested elsewhere
    matrix, right = system(mesh, data, monkeypatch)
    solver = factorize(matrix, ITERATIVE)
    assert not solver._iterative.blocks[0].symmetric or spread == 0 and forward == back
    x, exact = (v.reshape(2, -1) for v in (solver(right), splu(matrix.tocsc()).solve(right)))
    # A reaction 1e4 times faster than the diffusion of a cell amplifies the residual; the complete solution below removes it.
    assert np.all(np.max(np.abs(x - exact), axis=1) <= (1e-6 if forward < 1e7 else 1e-4) * np.max(np.abs(exact), axis=1))
    assert solver.report['iterations'] < 100
    direct, iterative, _ = both(mesh, data, monkeypatch)
    same(direct, iterative, 1e-8)


def test_a_field_that_only_feeds_another_is_solved_first(monkeypatch):
    """Heat of a reaction: the second balance contains the first field, with a factor of 1e7 between their units."""
    mesh, random = body((13, 13, 13)), np.random.default_rng(2)
    reaction = np.zeros((2, 2, mesh.cells))
    reaction[0, 0], reaction[1, 0] = -50.0, 1e7
    data = problem(mesh, random, fields=2, reaction=reaction)
    direct, iterative, _ = both(mesh, data, monkeypatch)
    same(direct, iterative, 1e-12)
    solver = factorize(system(mesh, data, monkeypatch)[0], ITERATIVE)
    assert [int(part[0]) for part in solver._iterative.parts] == [0, mesh.cells]
    assert all(block.symmetric for block in solver._iterative.blocks)


@pytest.mark.parametrize('exchange, tolerance', [(1e-3, 1e-11), (1e-6, 1e-8), (1e-9, 1e-5)])
def test_weak_exchange_is_as_good_as_with_the_direct_solver(exchange, tolerance, monkeypatch):
    """Nearly singular. The level of the field is lost in the rounding of the diagonal, as it is with the LU; the flows are not."""
    mesh = body((15, 15, 15))
    data = problem(mesh, np.random.default_rng(1), exchange=(np.log10(exchange), np.log10(exchange)))
    direct, iterative, _ = both(mesh, data, monkeypatch)
    level = np.max(np.abs(direct.values))
    assert np.max(np.abs(direct.values - iterative.values)) <= tolerance * level
    assert np.max(np.abs(direct.flows - iterative.flows)) <= 1e-11 * np.max(np.abs(direct.flows))
    assert iterative.residual < 1e-13 and np.all(iterative.balance < 1e-12)


@pytest.mark.parametrize('speed', [10.0, 1e3, 1e5, 1e7])
@pytest.mark.parametrize('shape', [(60, 60), (16, 16, 16)])
def test_unsymmetric_system_of_a_closed_rotating_flow(shape, speed, monkeypatch):
    """Upwind advection added to the diffusion, for the slice that will need it."""
    mesh, random = body(shape), np.random.default_rng(3)
    matrix, right = system(mesh, problem(mesh, random, decades=2), monkeypatch)
    x, y = np.pi * mesh.face_centres[:, 0], np.pi * mesh.face_centres[:, 1]
    velocity = np.zeros_like(mesh.face_centres)
    velocity[:, 0], velocity[:, 1] = np.sin(x) * np.cos(y), -np.cos(x) * np.sin(y)
    flow = (speed * np.sum(velocity * mesh.normals, axis=1) * mesh.areas)[:mesh.inner]
    low, high, out, back = mesh.owner[:mesh.inner], mesh.neighbour, np.maximum(flow, 0), np.minimum(flow, 0)
    matrix = matrix + matrix_of(mesh.cells, np.concatenate([low, low, high, high]), np.concatenate([low, high, low, high]), np.concatenate([out, back, -out, -back]))
    solver, exact = factorize(matrix, ITERATIVE), splu(matrix.tocsc()).solve(right)
    assert np.max(np.abs(solver(right) - exact)) <= 1e-9 * np.max(np.abs(exact))
    assert solver.report['iterations'] < 80 and solver.report['backwardError'] <= linear.ACCURACY


def test_triangles_in_a_random_order(monkeypatch):
    """Only the matrix is read: a mesh without rows or axes needs the same iterations."""
    counts = []
    for size in (25, 50):
        mesh = triangles(size, 4)
        direct, iterative, report = both(mesh, problem(mesh, np.random.default_rng(6), decades=3), monkeypatch)
        same(direct, iterative, 1e-12)
        counts.append(report['iterations'] / report['solutions'])
    assert counts[1] < 1.4 * counts[0]


# --- cost ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize('shapes', [((60, 60), (400, 400)), ((14, 14, 14), (50, 50, 50))])
@pytest.mark.parametrize('ratio, decades', [(1.0, 0.0), (100.0, 0.0), (1.0, 3.0)])
def test_iterations_do_not_grow_with_the_mesh(shapes, ratio, decades, monkeypatch):
    counts = []
    for shape in shapes:
        mesh = body(shape, ratio)
        matrix, right = system(mesh, problem(mesh, np.random.default_rng(7), decades=decades), monkeypatch)
        solver = factorize(matrix, ITERATIVE)
        solver(right)
        counts.append(solver.report['iterations'])
    assert counts[1] <= 1.5 * counts[0] + 3 and counts[1] < 60


def test_the_choice_follows_the_width_of_the_body_not_its_dimension(monkeypatch):
    def pattern(shape):
        mesh = body(shape)
        return system(mesh, problem(mesh, np.random.default_rng(0)), monkeypatch)[0]
    for shape, method in (((3000,), DIRECT), ((200, 200), DIRECT), ((45, 45, 45), ITERATIVE), ((4, 4, 4000), DIRECT)):
        assert factorize(pattern(shape)).report['method'] == method
    (short, small), (long, large) = (linear.cost(pattern((n, n, n)))[0] for n in (15, 30))
    assert 30 < long / short < 100 and 8 < large / small < 30      # n^2 and n^(4/3) of the number of cells: 64 and 16


# --- repeated solutions, determinism, refusals ----------------------------------------------------------------------

def test_refresh_keeps_the_groups_and_solves_the_new_matrix(monkeypatch):
    mesh = body((22, 22, 22))
    matrix, right = system(mesh, problem(mesh, np.random.default_rng(8), decades=2), monkeypatch)
    solver = factorize(matrix, ITERATIVE)
    solver(right)
    groups = [level.group for level in solver._iterative.blocks[0].hierarchy.levels]
    assert len(groups) > 1
    for added in (1e-3, 1.0, 10.0):            # what a step in time adds to the diagonal
        stepped = (matrix + sparse.diags(added * mesh.volumes)).tocsc()
        before = solver.report['iterations']
        assert solver.refresh(stepped) is solver
        same_groups = [level.group for level in solver._iterative.blocks[0].hierarchy.levels]
        assert all(one is other for one, other in zip(groups, same_groups))
        exact, fresh = splu(stepped).solve(right), factorize(stepped, ITERATIVE)
        assert np.max(np.abs(solver(right) - exact)) <= 1e-9 * np.max(np.abs(exact))
        fresh(right)
        assert solver.report['iterations'] - before <= fresh.report['iterations'] + 3      # every level has the new values


def test_refresh_with_another_pattern_starts_again(monkeypatch):
    systems = [system(mesh, problem(mesh, np.random.default_rng(8)), monkeypatch) for mesh in (body((50, 50)), body((14, 14, 14)))]
    solver = factorize(systems[0][0], ITERATIVE)
    matrix, right = systems[1]
    exact = splu(matrix).solve(right)
    assert np.max(np.abs(solver.refresh(matrix)(right) - exact)) <= 1e-9 * np.max(np.abs(exact))


def test_a_coupling_that_appears_later_is_seen(monkeypatch):
    """Same stored pattern, but the entries that join the two fields were zero in the first matrix."""
    mesh, random = body((40, 40)), np.random.default_rng(9)
    data = problem(mesh, random, fields=2, reaction=reversible(mesh.cells, 1e3, 1e2, 0, random))
    matrix, right = system(mesh, data, monkeypatch)
    rows = np.repeat(np.arange(matrix.shape[1]), np.diff(matrix.indptr))
    apart = matrix.copy()
    apart.data[(matrix.indices < mesh.cells) != (rows < mesh.cells)] = 0
    solver = factorize(apart, ITERATIVE)
    assert solver._iterative.blocks[0].symmetric
    exact = splu(matrix).solve(right)
    assert np.max(np.abs(solver.refresh(matrix)(right) - exact)) <= 1e-8 * np.max(np.abs(exact))
    assert not solver._iterative.blocks[0].symmetric


def test_the_answer_is_the_same_in_every_run(monkeypatch):
    mesh = body((15, 15, 15), 50.0)
    matrix, right = system(mesh, problem(mesh, np.random.default_rng(4), decades=6), monkeypatch)
    first, second = (factorize(matrix, ITERATIVE)(right) for _ in range(2))
    assert np.array_equal(first, second)
    assert not np.any(factorize(matrix, ITERATIVE)(0 * right))


def test_cancellation_is_attended_while_preparing_and_between_iterations(monkeypatch):
    mesh = body((16, 16, 16))
    matrix, right = system(mesh, problem(mesh, np.random.default_rng(4)), monkeypatch)
    with stoppable(lambda: True), pytest.raises(Cancelled):
        factorize(matrix, ITERATIVE)
    solver, asked = factorize(matrix, ITERATIVE), []
    with stoppable(lambda: asked.append(1) or len(asked) > 5), pytest.raises(Cancelled):
        solver(right)
    assert len(asked) == 6


def indefinite(size):
    """A Helmholtz operator: symmetric, with many negative eigenvalues; not a balance that the iteration is for."""
    line = sparse.diags([-np.ones(size - 1), 2 * np.ones(size), -np.ones(size - 1)], [-1, 0, 1])
    return (sparse.kronsum(line, line) - 1.3 * sparse.identity(size * size)).tocsc()


def test_a_failed_iteration_is_replaced_and_said(monkeypatch, caplog):
    matrix = indefinite(60)
    right = np.random.default_rng(1).uniform(size=matrix.shape[0])
    monkeypatch.setattr(linear.Solver, '_choice', lambda self: ITERATIVE)
    with caplog.at_level(logging.WARNING), linear.observed() as reports:
        solver = factorize(matrix)
        x = solver(right)
    assert np.max(np.abs(matrix @ x - right)) < 1e-8 * np.max(np.abs(x))
    assert reports == [solver.report] and solver.report['method'] == DIRECT and 'did not converge' in solver.report['reason']
    assert 'did not converge' in caplog.text


def test_a_failed_iteration_is_refused_when_nothing_can_replace_it(monkeypatch):
    matrix = indefinite(60)
    with pytest.raises(SpatialError) as refused:
        factorize(matrix, ITERATIVE)(np.ones(matrix.shape[0]))
    assert refused.value.code == 'not_converged'
    monkeypatch.setattr(linear.Solver, '_choice', lambda self: ITERATIVE)
    monkeypatch.setattr(linear, 'MEMORY', 0.1)
    with pytest.raises(SpatialError) as refused:
        factorize(matrix)(np.ones(matrix.shape[0]))
    assert refused.value.code == 'not_converged' and 'GB' in str(refused.value)


def test_a_system_that_does_not_fit_is_refused_before_it_starts(monkeypatch):
    mesh = body((30, 30, 30))
    matrix, _ = system(mesh, problem(mesh, np.random.default_rng(0)), monkeypatch)
    monkeypatch.setattr(linear, 'MEMORY', 10)
    monkeypatch.setattr(linear, 'Iterative', None)
    monkeypatch.setattr(linear, 'splu', None)
    with pytest.raises(SpatialError) as refused:
        factorize(matrix)
    assert refused.value.code == 'too_large' and '27,000' in str(refused.value) and 'fewer cells' in str(refused.value)


def test_memory_that_runs_out_is_a_located_refusal(monkeypatch):
    def full(*_, **__):
        raise MemoryError
    mesh = body((14, 14, 14))
    matrix, _ = system(mesh, problem(mesh, np.random.default_rng(0)), monkeypatch)
    for name, method in (('Iterative', ITERATIVE), ('splu', DIRECT)):
        with monkeypatch.context() as patch:
            patch.setattr(linear, name, full)
            with pytest.raises(SpatialError) as refused:
                factorize(matrix, method)
            assert refused.value.code == 'too_large'


def test_values_that_are_not_finite_and_singular_systems_are_refused():
    with pytest.raises(SpatialError) as refused:
        factorize(sparse.csc_matrix(np.array([[1.0, np.nan], [0.0, 1.0]])))
    assert refused.value.code == 'not_finite'
    with pytest.raises(SpatialError) as refused:
        factorize(sparse.csc_matrix(np.zeros((3, 3))))
    assert refused.value.code == 'singular_system'


# --- found by the independent review --------------------------------------------------------------------------------

def laplacian(shape, weights=None):
    """Seven-point matrix written here, with one conductance per axis and a wall of conductance 1 at the two ends of the first axis."""
    lines = [sparse.diags([-np.ones(n - 1), np.append(np.append(1.0, 2 * np.ones(n - 2)), 1.0), -np.ones(n - 1)], [-1, 0, 1]) for n in shape]
    lines[0] = lines[0] + sparse.diags(np.append(np.append(1.0, np.zeros(shape[0] - 2)), 1.0))
    total = 0
    for axis, line in enumerate(lines):
        parts = [line if n == axis else sparse.identity(size) for n, size in enumerate(shape)]
        term = parts[0]
        for part in parts[1:]:
            term = sparse.kron(term, part)
        total = total + (1.0 if weights is None else weights[axis]) * term
    return sparse.csc_matrix(total)


@pytest.mark.parametrize('sink', [0.1, 1.0, 3.0, 10.0, 1e3, 1e6])
def test_a_solution_that_decays_by_many_decades_is_right_in_every_cell(sink):
    """A sink much faster than the diffusion of a cell: the exact solution of each row of cells is a power."""
    shape = (30, 12, 12)
    matrix = laplacian(shape) + sink * sparse.identity(30 * 144)
    right = np.zeros(shape)
    right[0] = 1.0
    x = factorize(matrix.tocsc(), ITERATIVE)(right.ravel()).reshape(shape)
    root = 1 + sink / 2 + np.sqrt(sink + sink ** 2 / 4)          # u_n = a r^-n + b r^n, zero at the far wall
    far = root ** -31.0
    exact = (root ** -np.arange(1.0, 31.0) - far * root ** (np.arange(1.0, 31.0) - 31)) / (1 - far ** 2)
    assert np.max(np.abs(x / exact[:, None, None] - 1)) < 1e-7
    assert sink < 1 or exact[-1] < 1e-12


@pytest.mark.parametrize('sink', [2.0, 10.0, 1e3, 1e6])
@pytest.mark.parametrize('where', ['some', 'layers', 'half'])
def test_a_sink_in_a_part_of_the_cells(where, sink):
    random, place = np.random.default_rng(1), np.indices((18, 18, 18))[0].ravel()
    chosen = {'some': random.random(18 ** 3) < 0.3, 'layers': place % 2 == 0, 'half': place < 9}[where]
    matrix = (laplacian((18, 18, 18)) + sparse.diags(sink * chosen)).tocsc()
    right = random.uniform(size=18 ** 3)
    solver, exact = factorize(matrix, ITERATIVE), splu(matrix).solve(right)
    assert np.max(np.abs(solver(right) / exact - 1)) < 1e-8 and solver.report['iterations'] < 45


def test_refresh_makes_the_groups_again_when_the_values_are_another_problem():
    """The strong direction turns; the groups of the first matrix join what is hardly connected in the second one."""
    along, across, right = laplacian((20, 20, 20), (1e4, 1, 1)), laplacian((20, 20, 20), (1, 1e4, 1)), np.random.default_rng(1).uniform(size=8000)
    solver, fresh = factorize(along, ITERATIVE), factorize(across, ITERATIVE)
    solver(right), fresh(right)
    solver.refresh(across)
    exact = splu(across).solve(right)
    assert np.max(np.abs(solver(right) - exact)) < 1e-8 * np.max(np.abs(exact))
    before = solver.report['iterations']
    solver(right)
    assert solver.report['iterations'] - before == fresh.report['iterations']


def test_one_failure_does_not_condemn_the_later_steps(monkeypatch):
    monkeypatch.setattr(linear.Solver, '_choice', lambda self: ITERATIVE)
    good, right = laplacian((60, 60)), np.ones(3600)
    bad = good - 1.3 * sparse.identity(3600)
    solver = factorize(good)
    solver(right)
    solver.refresh(bad.tocsc())(right)
    assert solver.report['method'] == DIRECT and solver.report['reason']
    solver.refresh(good)(right)
    assert solver.report['method'] == ITERATIVE and solver.report['reason'] is None
    for _ in range(linear.ATTEMPTS):
        solver.refresh(bad.tocsc())(right)
    solver.refresh(good)(right)
    assert solver.report['method'] == DIRECT


def test_the_cost_sees_every_body_and_is_not_diluted_by_a_thin_part():
    cube, thin = laplacian((40, 40, 40)), sparse.diags([-np.ones(4999), 3 * np.ones(5000), -np.ones(4999)], [-1, 0, 1])
    alone = linear.cost(cube)[0][0]
    joined = sparse.block_diag([thin, cube]).tolil()
    joined[4999, 5000] = joined[5000, 4999] = -1.0
    for matrix in (sparse.block_diag([sparse.identity(1), cube]), sparse.block_diag([thin, cube]), joined):
        assert linear.cost(matrix.tocsr())[0][0] == pytest.approx(alone, rel=0.2)
    assert linear.cost(sparse.block_diag([laplacian((12, 12, 12))] * 30).tocsr())[0][0] == pytest.approx(30 * linear.cost(laplacian((12, 12, 12)))[0][0], rel=0.01)


def test_a_direct_solution_is_checked_and_exchanges_rows_when_it_must():
    solver = factorize(sparse.csc_matrix(np.array([[1e-20, 1.0], [1.0, 1e-20]])))
    assert np.allclose(solver(np.array([1.0, 2.0])), [2.0, 1.0]) and solver.report['backwardError'] < 1e-15
    with pytest.raises(SpatialError) as refused:
        factorize(sparse.csc_matrix(np.array([[1.0, 1.0], [1.0, 1.0]])))(np.array([1.0, 2.0]))
    assert refused.value.code == 'singular_system'


def test_no_answer_of_an_earlier_matrix_after_a_refusal_or_a_cancellation():
    good, right = laplacian((16, 16, 16)), np.random.default_rng(0).uniform(size=4096)
    exact = splu(good).solve(right)
    for method in (ITERATIVE, DIRECT):
        solver, broken = factorize(good, method), good.copy()
        broken.data[5] = np.nan
        for _ in range(2):
            with pytest.raises(SpatialError) as refused:
                solver.refresh(broken) if _ == 0 else solver(right)
            assert refused.value.code == 'not_finite'
        assert np.allclose(solver.refresh(good)(right), exact, rtol=1e-8)
    twice = (2 * good).tocsc()
    solver = factorize(good, ITERATIVE)
    with stoppable(lambda: True), pytest.raises(Cancelled):
        solver.refresh(twice)
    assert np.allclose(solver(right), exact / 2, rtol=1e-8)
    solver = factorize(indefinite(60), ITERATIVE)
    for _ in range(2):
        with pytest.raises(SpatialError) as refused:
            solver(np.ones(3600))
        assert refused.value.code == 'not_converged'
    with pytest.raises(SpatialError) as refused:
        factorize(good, ITERATIVE)(np.full(4096, np.inf))
    assert refused.value.code == 'not_finite'


@pytest.mark.parametrize('size', [1e-200, 1e-170, 1e170, 1e200])
def test_the_size_of_the_numbers_does_not_matter(size):
    matrix, right = laplacian((14, 14, 14)), np.random.default_rng(0).uniform(size=14 ** 3)
    exact = splu(matrix).solve(right)
    assert np.allclose(factorize(matrix, ITERATIVE)(size * right) / size, exact, rtol=1e-8)
    assert np.allclose(factorize(size * matrix, ITERATIVE)(right) * size, exact, rtol=1e-8)


def test_many_separate_bodies_and_a_long_chain_of_them():
    bodies = [(1.0 + n) * laplacian((8, 8, 8)) for n in range(70)]
    apart = sparse.block_diag(bodies, format='csc')
    size = apart.shape[0]
    chained = (apart - sparse.diags([np.ones(size - 512)], [-512])).tocsc()
    for matrix, blocks in ((apart, 1), (chained, 70)):
        right = np.random.default_rng(0).uniform(size=size)
        solver = factorize(matrix, ITERATIVE)
        assert np.allclose(solver(right), splu(matrix).solve(right), rtol=1e-7) and len(solver._iterative.blocks) == blocks


def test_the_two_steps_of_a_coarse_problem_are_its_projection(monkeypatch):
    """The combination leaves a residual that neither step sees: a 2 x 2 system solved here, for an unsymmetric level."""
    random, matrix = np.random.default_rng(3), laplacian((16, 16, 16)).tocsr()
    matrix = (matrix + sparse.diags([0.6 * np.ones(4096), -0.6 * np.ones(4095)], [0, 1]).tocsr()).tocsr()
    levels = linear_multigrid.Iterative(matrix).blocks[0].hierarchy
    steps, right = random.uniform(-1, 1, (2, 4096)), random.uniform(size=4096)
    monkeypatch.setattr(levels, 'cycle', lambda rest, number=0, left=list(steps): left.pop(0).copy())
    monkeypatch.setattr(linear_multigrid, 'ENOUGH', 0.0)
    here = levels.levels[0].matrix
    small = np.linalg.solve(steps @ (here @ steps.T), steps @ right)
    assert np.allclose(levels._steps(right, 0, True), small @ steps, rtol=1e-10)


@pytest.mark.parametrize('ratio, decades', [(1.0, 0.0), (1.0, 6.0), (300.0, 2.0)])
def test_the_work_of_one_iteration_is_bounded(ratio, decades, monkeypatch):
    """Stored terms of each level times its visits, in units of the matrix: about 4 for a regular body."""
    mesh = body((36, 36, 36), ratio)
    matrix, right = system(mesh, problem(mesh, np.random.default_rng(2), decades=decades), monkeypatch)
    solver = factorize(matrix, ITERATIVE)
    solver(right)
    visits, work = 1, 0.0
    for level in solver._iterative.blocks[0].hierarchy.levels:
        work += visits * level.matrix.nnz / matrix.nnz
        visits *= 2 if level.count <= linear_multigrid.TWICE * level.matrix.shape[0] else 1
    assert work < 7 and solver.report['iterations'] < (30 if decades == 0 else 50)


def test_refresh_gives_every_level_the_new_values():
    matrix = laplacian((18, 18, 18))
    solver = factorize(matrix, ITERATIVE)
    levels = solver._iterative.blocks[0].hierarchy.levels
    solver.refresh(3 * matrix)
    after = solver._iterative.blocks[0].hierarchy.levels
    assert len(after) == len(levels) > 1
    assert all(new.group is old.group and np.allclose(new.matrix.data, 3 * old.matrix.data) for old, new in zip(levels, after))


def test_who_gets_a_group():
    """The many neighbours of one hub join it, and an unknown that its own diagonal already decides joins nobody."""
    size = 3000
    hub = sparse.lil_matrix((size, size))
    hub[0, 1:] = hub[1:, 0] = -1.0
    hub.setdiag(np.append(size, np.full(size - 1, 1.001)))
    level = factorize(hub.tocsc(), ITERATIVE)._iterative.blocks[0].hierarchy.levels[0]
    assert level.count < 5
    alone = np.random.default_rng(1).random(14 ** 3) < 0.3
    level = factorize((laplacian((14, 14, 14)) + sparse.diags(1e3 * alone)).tocsc(), ITERATIVE)._iterative.blocks[0].hierarchy.levels[0]
    assert np.all(level.group[alone] == level.count) and np.count_nonzero(level.group == level.count) < 1.1 * np.count_nonzero(alone)


@pytest.mark.parametrize('method', [DIRECT, ITERATIVE])
@pytest.mark.parametrize('shape, sink', [((400,), 100.0), ((400,), 1e6), ((1500,), 1e3), ((40, 40), 1e6), ((20, 20, 20), 1e6)])
def test_a_strong_sink_through_the_finite_volumes(shape, sink, method, monkeypatch):
    """The corrections of a decaying field are tiny: 1e-300 is a right side like any other."""
    mesh = body(shape)
    sides, walls = len(mesh.owner) - mesh.inner, np.zeros((1, len(mesh.owner) - mesh.inner))
    held = (mesh.part == 0)[None]
    data = Coefficients(np.ones((1, mesh.cells)), np.zeros((1, mesh.cells)), np.full((1, 1, mesh.cells), -sink * shape[0] ** 2), np.where(held, 1.0, 0.0), np.where(held, 0.0, 1.0), np.where(held, 1.0, 0.0), np.ones((1, sides)))
    with monkeypatch.context() as patch:
        patch.setattr(linear, 'factorize', lambda matrix, original=linear.Solver: original(matrix, method))
        found = finite_volume.solve(mesh, data, ['u'])
    assert found.residual < 1e-10 and found.cell_balance[0] < 1e-13
    first = 2 / (sink + 1 + 2 - 1 / (1 + sink / 2 + np.sqrt(sink + sink ** 2 / 4)))      # half cell to the wall, then a power
    assert found.values[0][0] == pytest.approx(first, rel=1e-9)


def test_an_iteration_that_cannot_be_replaced_is_refused_every_time(monkeypatch):
    solver = factorize(indefinite(60), ITERATIVE)
    for _ in range(linear.ATTEMPTS + 2):
        with pytest.raises(SpatialError) as refused:
            solver(np.ones(3600))
        assert refused.value.code == 'not_converged'
    assert solver.refresh(laplacian((60, 60)))(np.ones(3600)) is not None and solver.report['method'] == ITERATIVE
    monkeypatch.setattr(linear.Solver, '_choice', lambda self: ITERATIVE)
    monkeypatch.setattr(linear, 'MEMORY', 0.1)
    monkeypatch.setattr(linear, 'splu', None)
    solver = factorize(indefinite(60))
    for _ in range(linear.ATTEMPTS + 2):
        with pytest.raises(SpatialError) as refused:
            solver(np.ones(3600))
        assert refused.value.code == 'not_converged'


def test_cancelling_at_any_moment_of_a_solution_leaves_a_solver_that_answers():
    along, across, right = laplacian((16, 16, 16), (1e4, 1, 1)), laplacian((16, 16, 16), (1, 1e4, 1)), np.random.default_rng(1).uniform(size=4096)
    exact, asked = splu(across).solve(right), []
    solver = factorize(along, ITERATIVE)
    solver(right)
    solver.refresh(across)
    with stoppable(lambda: asked.append(1)):
        solver(right)
    assert solver._iterative.blocks[0].inherited is False       # the groups were made again inside the solution
    for moment in range(1, len(asked) + 1, 5):
        solver, count = factorize(along, ITERATIVE), []
        solver(right)
        solver.refresh(across)
        with stoppable(lambda: count.append(1) or len(count) >= moment), pytest.raises(Cancelled):
            solver(right)
        assert np.allclose(solver(right), exact, rtol=1e-7)


def test_many_solutions_with_one_matrix_favour_the_factorization():
    matrix = laplacian((32, 32, 32))
    assert factorize(matrix).report['method'] == ITERATIVE and factorize(matrix, solutions=100).report['method'] == DIRECT


def test_what_is_not_a_number_is_never_a_good_solution():
    one = sparse.identity(2, format='csr')
    for wrong in (np.nan, np.inf, -np.inf):
        errors = linear_multigrid.defect(one, np.array([wrong, 1.0]), np.ones(2))[1]
        assert errors[0] == np.inf
    assert np.array_equal(linear_multigrid.defect(one, np.ones(2), np.ones(2))[1], [0, 0])


@pytest.mark.parametrize('method', [DIRECT, ITERATIVE])
def test_a_solution_too_large_for_a_number_is_refused(method):
    solver = factorize(sparse.diags([1e-200, 1.0], format='csc'), method)
    with pytest.raises(SpatialError) as refused:
        solver(np.array([1e200, 1.0]))
    assert refused.value.code == 'not_finite'
    assert np.allclose(solver(np.array([1e-200, 1.0])), [1.0, 1.0])


def test_a_refused_refresh_keeps_nothing_of_the_choice_for_the_earlier_matrix(monkeypatch):
    small, large = laplacian((10, 10, 10)), laplacian((30, 30, 30))
    with monkeypatch.context() as patch:
        patch.setattr(linear, 'MEMORY', 10)
        solver = factorize(small)
        assert solver.report['method'] == DIRECT
        patch.setattr(linear, 'splu', None)
        for attempt in (lambda: solver.refresh(large), lambda: solver(np.ones(27000)), lambda: solver.refresh(large)):
            with pytest.raises(SpatialError) as refused:
                attempt()
            assert refused.value.code == 'too_large'
    larger, solver = laplacian((36, 36, 36)), factorize(small)
    broken = larger.copy()
    broken.data[7] = np.nan
    with pytest.raises(SpatialError) as refused:
        solver.refresh(broken)
    assert refused.value.code == 'not_finite'
    assert solver.refresh(larger).report['method'] == factorize(larger).report['method'] == ITERATIVE


def test_the_report_is_of_the_latest_matrix(monkeypatch):
    monkeypatch.setattr(linear.Solver, '_choice', lambda self: ITERATIVE)
    solver = factorize(indefinite(60))
    solver(np.ones(3600))
    assert solver.report['unknowns'] == 3600 and 'did not converge' in solver.report['reason']
    monkeypatch.setattr(linear.Solver, '_choice', lambda self: DIRECT)
    solver.refresh(laplacian((10, 10, 10)))
    assert (solver.report['method'], solver.report['unknowns'], solver.report['reason'], solver.report['backwardError']) == (DIRECT, 1000, None, None)


@pytest.mark.parametrize('method', [DIRECT, ITERATIVE])
def test_threads_that_share_a_solver_wait_for_each_other(method):
    solver, sides = factorize(laplacian((14, 14, 14)), method), np.random.default_rng(1).uniform(size=(12, 14 ** 3))
    alone = [solver(side) for side in sides]
    with ThreadPoolExecutor(4) as pool:
        together = list(pool.map(solver, sides))
    assert all(np.array_equal(one, other) for one, other in zip(alone, together))


@pytest.mark.parametrize('method', [DIRECT, ITERATIVE])
@pytest.mark.parametrize('form', ['coo', 'dia', 'csr'])
def test_a_refresh_takes_any_sparse_format(method, form):
    matrix, right = laplacian((8, 8, 8)), np.ones(512)
    solver = factorize(matrix.asformat(form), method)
    for factor in (2.0, 4.0):
        found = solver.refresh(matrix=(factor * matrix).asformat(form))(right=right)
        assert np.max(linear_multigrid.defect(factor * matrix, found, right)[1]) <= linear.ACCURACY
    if method == ITERATIVE:
        with stoppable(lambda: True), pytest.raises(Cancelled):
            solver(right)
        assert np.allclose(solver(right), found, rtol=1e-8)


def test_the_error_of_a_solution_is_measured_without_warnings():
    with warnings.catch_warnings():
        warnings.simplefilter('error')
        for wrong in (np.nan, np.inf, 1e308):
            assert linear_multigrid.defect(sparse.diags([1e10, 1.0], format='csc'), np.array([wrong, 1.0]), np.ones(2))[1][0] == np.inf


# --- the calculation in time -------------------------------------------------------------------------------------

def heated(shape, seed=3):
    """A body of random materials that is heated from one side: (mesh, data, start)."""
    mesh, random = body(shape), np.random.default_rng(seed)
    k, walls = 10 ** random.uniform(-1, 1, (1, mesh.cells)), np.zeros((1, len(mesh.owner) - mesh.inner))
    alpha, beta, gamma = walls.copy(), walls + 1, walls.copy()
    alpha[:, mesh.on('0lower')], beta[:, mesh.on('0lower')], gamma[:, mesh.on('0lower')] = 1, 0, 350
    data = Coefficients(k, np.full((1, mesh.cells), 5.0), np.zeros((1, 1, mesh.cells)), alpha, beta, gamma, k[:, mesh.owner[mesh.inner:]], 10 ** random.uniform(-1, 1, (1, mesh.cells)))
    return mesh, data, np.full((1, mesh.cells), 300.0)


def forced(monkeypatch, method):
    original = linear.Solver
    monkeypatch.setattr(linear, 'factorize', lambda matrix, asked=None, solutions=3: original(matrix, method, solutions))


def test_steps_in_time_are_the_same_with_the_iteration(monkeypatch):
    mesh, data, start = heated((9, 8, 7))
    runs = []
    for method in (DIRECT, ITERATIVE):
        with monkeypatch.context() as patch, linear.observed() as reports:
            forced(patch, method)
            frames = []
            record = transient.march(mesh, data, start, np.array([0, 0.01, 0.1]), 1e-6, lambda n, frame: frames.append(frame))
        assert [row['method'] for row in linear.used(reports)] == [method]
        assert record.residual < 1e-13 and max(record.balance[0], record.cell_balance[0], record.accumulated[0]) < 1e-13
        runs.append((record, frames))
    (one, exact), (other, found) = runs
    assert (one.steps, one.rejected) == (other.steps, other.rejected) and np.array_equal(one.path[1], other.path[1])
    for a, b in zip(exact, found):
        assert np.max(np.abs(a.solution.values - b.solution.values)) < 1e-10 * 50


def test_the_iteration_keeps_order_four(monkeypatch):
    mesh, data, start = heated((7, 6, 5))
    data = Coefficients(np.ones((1, mesh.cells)), 0 * data.source, data.reaction, data.alpha, data.beta, 0 * data.gamma, np.ones_like(data.alpha), np.ones((1, mesh.cells)))
    start = 50 * np.sin(np.pi * mesh.centres[:, 0] / 2)[None]     # it decays without a layer at the start

    def end(steps):
        walk = transient._Walk(mesh, data, start, None)
        walk.begin()
        for n in range(steps):
            walk.accept(0.4 / steps, walk.attempt(n * 0.4 / steps, 0.4 / steps, 0, 1.0)[1])
        assert walk.cell_balance[0] < 1e-13
        return walk.values
    with monkeypatch.context() as patch:
        forced(patch, DIRECT)
        exact = end(256)
    forced(monkeypatch, ITERATIVE)
    errors = [np.max(np.abs(end(steps) - exact)) for steps in (4, 8, 16)]
    assert all(np.log2(a / b) == pytest.approx(4, abs=0.1) for a, b in zip(errors, errors[1:])), errors


@pytest.mark.parametrize('together, kept', [(1e9, transient.KEPT), (0.0, 1)])
def test_the_matrices_kept_in_time_have_a_bound_together(monkeypatch, together, kept):
    monkeypatch.setattr(transient, 'TOGETHER', together)
    mesh, data, start = heated((5, 5, 5))
    walk, most = transient._Walk(mesh, data, start, None), []
    asked, original = [], linear.factorize
    monkeypatch.setattr(linear, 'factorize', lambda matrix, method=None, solutions=3: (asked.append(solutions), most.append(len(walk.factors)), original(matrix, method, solutions))[2])
    for level in range(6):
        walk._factor(level, 0.1 / 2 ** level)
        assert next(reversed(walk.factors)) == level
    assert len(walk.factors) == kept and max(most) == kept - 1 and set(asked) == {transient.SERVED}


def test_a_direct_solution_above_two_gigabytes_only_replaces_a_failure(monkeypatch):
    monkeypatch.setattr(linear, 'cost', lambda matrix: ((0.5, 3000.0), (20.0, 100.0)))
    solver = factorize(laplacian((15, 15, 15)))
    assert solver.report['method'] == ITERATIVE and solver.memory == 100 and solver._replaceable()


def test_what_was_used_is_counted_for_each_method(monkeypatch):
    monkeypatch.setattr(linear.Solver, '_choice', lambda self: ITERATIVE)
    with linear.observed() as reports:
        solver = factorize(indefinite(60))
        solver(np.ones(3600))
        good = factorize(laplacian((12, 12, 12)))
        good(np.ones(1728)), good(np.ones(1728))
    direct, iterative = linear.used(reports)
    assert (direct['method'], direct['matrices'], direct['solutions'], direct['iterations']) == (DIRECT, 1, 1, 0)
    assert len(direct['reasons']) == 1 and 'did not converge' in direct['reasons'][0]
    assert (iterative['method'], iterative['solutions'], iterative['reasons']) == (ITERATIVE, 2, []) and iterative['iterations'] == good.report['iterations'] > 0
