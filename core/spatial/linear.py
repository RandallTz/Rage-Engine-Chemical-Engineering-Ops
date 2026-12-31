"""The only place that calls a linear algebra library: coordinates and values in, a solution out.

Everything crosses this boundary as plain arrays, so another library or a
compiled backend can take the place of these functions without a change elsewhere.

``factorize`` chooses between a sparse LU and an iteration with a multigrid preconditioner (``linear_multigrid``) from the
predicted time and memory of the LU. What was used, and why, is in ``report`` of the object it returns, and in every list
opened with ``observed``.
"""
import logging
from contextlib import contextmanager
from contextvars import ContextVar

import numpy as np
import scipy.sparse as sparse
from scipy.optimize import linprog
from scipy.sparse.csgraph import breadth_first_order, connected_components
from scipy.sparse.linalg import splu

from .errors import SpatialError
from .linear_multigrid import Iterative, NotConverged

DIRECT, ITERATIVE = 'sparse_lu', 'multigrid_krylov'
ACCURACY = 1e-10        # componentwise backward error of an iterative solution
MEMORY = 4_000          # MB that one linear system may use
SHORT, LONGEST = 1.0, 600.0     # s: a direct solution predicted below SHORT is always taken; one above LONGEST never is
SMALL = 2_000           # unknowns solved directly without a prediction
LOG = logging.getLogger(__name__)
_OBSERVED = ContextVar('linear_reports', default=None)


def matrix_of(size, rows, columns, values):
    """The sparse matrix of the coordinates; repeated entries are added."""
    return sparse.coo_matrix((values, (rows, columns)), shape=(size, size)).tocsc()


@contextmanager
def observed():
    """List of the reports of every system prepared inside the block."""
    reports = []
    token = _OBSERVED.set(reports)
    try:
        yield reports
    finally:
        _OBSERVED.reset(token)


def cost(matrix):
    """Predicted (seconds, MB) of the sparse LU and of the iteration, from the pattern only.

    The levels of a breadth-first walk show how wide the graph is, and how many unknowns it takes to reach that width.
    A nested dissection has a dense block of that width in each piece of that size. The constants were fitted to SuperLU
    with bodies of one, two and three dimensions (tools/measure_spatial.py), so nothing asks for the dimension.
    """
    size = matrix.shape[0]
    order, _ = breadth_first_order(matrix, 0, directed=False)
    order, before = breadth_first_order(matrix, int(order[-1]), directed=False)
    place = np.empty(size, dtype=np.int64)
    place[order] = np.arange(len(order))
    parents, ends = place[before[order[1:]]], [1]
    while ends[-1] < len(order):
        ends.append(1 + int(np.searchsorted(parents, ends[-1])))
    width = len(order) / len(ends)
    dense = size / ends[int(np.argmax(np.diff([0, *ends]) >= width))] * width ** 2
    return (5e-9 * dense * width + 2e-6 * size, 2.6e-4 * dense + 1e-3 * size), (1.7e-6 * matrix.nnz + 2e-6 * size, 7e-5 * matrix.nnz + 3e-4 * size)


class Solver:
    """``solver(right) -> solution``. ``refresh(matrix)`` takes new values, much faster when the pattern is the same."""

    def __init__(self, matrix, method=None):
        self.report = {'method': None, 'unknowns': matrix.shape[0], 'reason': None, 'solutions': 0, 'iterations': 0, 'backwardError': None}
        if _OBSERVED.get() is not None:
            _OBSERVED.get().append(self.report)
        self._asked, self._solve, self._iterative, self._matrix, self._cost = method, None, None, None, None
        self.refresh(matrix)

    def refresh(self, matrix):
        if not np.all(np.isfinite(matrix.data)):
            raise SpatialError('not_finite', 'spatial', 'The data give coefficients that are not finite numbers.')
        old, self._matrix, self._solve = self._matrix, matrix, None
        if old is None or old.shape != matrix.shape or old.nnz != matrix.nnz:
            self._cost, self._iterative, self.report['reason'] = None, None, None
            self.report['method'] = self._asked or self._choice()
        if self.report['method'] == ITERATIVE:
            try:
                if self._iterative is None:
                    self._iterative = Iterative(matrix)
                else:
                    self._iterative.refresh(matrix)
                return self
            except NotConverged as error:
                self._fall_back(error)
            except MemoryError as error:
                raise self._too_large() from error
        self._factorize()
        return self

    def __call__(self, right):
        """Solution of one right side, a vector."""
        self.report['solutions'] += 1
        if self._solve is None:
            try:
                found, count, error = self._iterative.solve(np.asarray(right, dtype=float), ACCURACY)
                self.report['iterations'] += count
                self.report['backwardError'] = max(error, self.report['backwardError'] or 0.0)
                return found
            except NotConverged as error:
                self._fall_back(error)
                self._factorize()
            except MemoryError as error:
                raise self._too_large() from error
        return self._solve(right)

    def _predicted(self):
        if self._cost is None:
            self._cost = cost(self._matrix)
        return self._cost

    def _choice(self):
        if self._matrix.shape[0] <= SMALL:
            return DIRECT
        (seconds, space), (other_seconds, other_space) = self._predicted()
        if space <= MEMORY and seconds <= max(SHORT, other_seconds):
            return DIRECT
        if other_space > MEMORY:
            raise self._too_large()
        return ITERATIVE

    def _fall_back(self, error):
        """A failed iteration is replaced by the direct solution where that is possible, and it is said."""
        seconds, space = self._predicted()[0]
        self._iterative = None
        if self._asked == ITERATIVE or space > MEMORY or seconds > LONGEST:
            raise SpatialError('not_converged', 'spatial', 'The iterative solution of the ' + format(self._matrix.shape[0], ',') + ' discrete balances did not converge (' + str(error)
                               + '), and a direct solution would need about ' + format(space / 1000, '.1f') + ' GB and ' + format(seconds / 60, '.0f') + ' min. Choose fewer cells.') from error
        self.report['method'], self.report['reason'] = DIRECT, 'The iterative solution did not converge: ' + str(error) + '.'
        LOG.warning('Direct solution of %d unknowns. %s', self._matrix.shape[0], self.report['reason'])

    def _too_large(self):
        return SpatialError('too_large', 'spatial', 'The ' + format(self._matrix.shape[0], ',') + ' discrete balances need about ' + format(min(row[1] for row in self._predicted()) / 1000, '.1f')
                            + ' GB of memory; at most ' + format(MEMORY / 1000, '.1f') + ' GB are used. Choose fewer cells.')

    def _factorize(self):
        """The balances give a structurally symmetric matrix whose diagonal blocks are M-matrices, so the pivots stay on the diagonal."""
        try:
            self._solve = splu(self._matrix.tocsc(), permc_spec='MMD_AT_PLUS_A', diag_pivot_thresh=0.0, options={'SymmetricMode': True}).solve
        except RuntimeError as error:
            raise SpatialError('singular_system', 'spatial', 'The discrete system is singular with these data.') from error
        except MemoryError as error:
            raise self._too_large() from error


def factorize(matrix, method=None):
    """A ``Solver``: a function ``right -> solution``. Raises a located refusal when the matrix is singular or too large.

    ``method`` (DIRECT or ITERATIVE) replaces the choice; an iteration that was asked for is not replaced when it fails.
    """
    return Solver(matrix, method)


def pieces(count, first, second):
    """Number of separate pieces that the joints (first, second) leave among ``count`` cells."""
    return connected_components(sparse.coo_matrix((np.ones(len(first)), (first, second)), shape=(count, count)), directed=False)[0]


def weights(rows):
    """w >= 0 with sum 1 and ``rows`` w <= 0, with the most slack; None when there is none."""
    size = rows.shape[1]
    found = linprog(rows.sum(axis=0), A_ub=rows, b_ub=np.zeros(len(rows)), A_eq=np.ones((1, size)), b_eq=[1.0], bounds=(0, 1), method='highs')
    return found.x if found.status == 0 else None
