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
from functools import wraps
from threading import RLock

import numpy as np
import scipy.sparse as sparse
from scipy.optimize import linprog
from scipy.sparse.csgraph import breadth_first_order, connected_components
from scipy.sparse.linalg import splu

from .errors import SpatialError
from .linear_multigrid import Iterative, NotConverged, defect

DIRECT, ITERATIVE = 'sparse_lu', 'multigrid_krylov'
ACCURACY = 1e-10        # componentwise backward error of a solution
MEMORY = 4_000          # MB that one linear system may use
PREFERRED = 2_000       # MB above which the LU is not chosen for its speed, only to replace an iteration that failed
SHORT, LONGEST = 1.0, 120.0     # s: a direct solution predicted below SHORT is always taken; one above LONGEST never is
SMALL = 2_000           # unknowns solved directly without a prediction
ATTEMPTS = 3            # failures of the iteration in a row after which refreshed values are solved directly
REFINEMENTS = 3         # of a direct solution that is not accurate enough
EXCHANGES = 4           # times the memory of the LU that row exchanges may need, at most
REASONS = 3             # different reasons that ``used`` keeps
WALKED, BODIES = 500, 10         # cost: bodies with fewer unknowns are cheap; the largest ones stand for the rest
LOG = logging.getLogger(__name__)
_OBSERVED = ContextVar('linear_reports', default=None)


def matrix_of(size, rows, columns, values):
    """The sparse matrix of the coordinates; repeated entries are added."""
    return sparse.coo_matrix((values, (rows, columns)), shape=(size, size)).tocsc()


def used(reports):
    """One row for each method that solved the systems of these reports, with why it replaced another."""
    rows = []
    for method in (DIRECT, ITERATIVE):
        found = [r['used'][method] for r in reports if method in r['used']]
        if found:
            reasons = list(dict.fromkeys(text for r in reports for text in r['replaced'])) if method == DIRECT else []
            rows.append({'method': method, **{key: sum(row[key] for row in found) for key in ('matrices', 'solutions', 'iterations')}, 'reasons': reasons[:REASONS]})
    return rows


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

    The levels of a breadth-first walk show how wide each body is, and how many unknowns it takes to reach that width.
    A nested dissection has a dense block of that width in each piece of that size. The constants were fitted to SuperLU
    with bodies of one, two and three dimensions (tools/measure_spatial.py), so nothing asks for the dimension.
    """
    size, square, cube = matrix.shape[0], 0.0, 0.0
    count, label = connected_components(matrix, directed=False)
    members = np.bincount(label, minlength=count)
    wide = np.flatnonzero(members >= WALKED)
    firsts = np.unique(label, return_index=True)[1]
    for body in wide[np.argsort(-members[wide], kind='stable')][:BODIES]:
        area, volume = _walk(matrix, int(firsts[body]))
        square, cube = square + area, cube + volume
    if len(wide) > BODIES:
        square, cube = square * len(wide) / BODIES, cube * len(wide) / BODIES
    return (5e-9 * cube + 2e-6 * size, 2.6e-4 * square + 1e-3 * size), (1.7e-6 * matrix.nnz + 2e-6 * size, 7e-5 * matrix.nnz + 3e-4 * size)


def _walk(matrix, start):
    """(sum of width^2, sum of width^3) over the dense blocks expected in the body of one unknown."""
    order = breadth_first_order(matrix, start, directed=False)[0]
    order, before = breadth_first_order(matrix, int(order[-1]), directed=False)
    place = np.empty(matrix.shape[0], dtype=np.int64)
    place[order] = np.arange(len(order))
    parents, ends = place[before[order[1:]]], [1]
    while ends[-1] < len(order):
        ends.append(1 + int(np.searchsorted(parents, ends[-1])))
    ends = np.array(ends)
    widths = np.diff(ends, prepend=0)
    area, volume, width = 0.0, 0.0, widths.max() / 2
    while width >= 1:       # a thin part of the body must not hide a wide one, nor a short wide one a long narrower one
        reached, thin = int(np.argmax(widths >= width)), int(np.argmax(widths >= width / 10))
        piece = max(ends[reached] - (ends[thin - 1] if thin else 0), width)
        pieces = max(1.0, widths[widths >= width / 2].sum() / piece)
        area, volume, width = max(area, pieces * width ** 2), max(volume, pieces * width ** 3), width / 2
    return area, volume


def _alone(action):
    @wraps(action)
    def run(self, *args, **kwargs):
        with self._lock:
            return action(self, *args, **kwargs)
    return run


def _same_places(one, other):
    return one.format == other.format and one.shape == other.shape and np.array_equal(one.indptr, other.indptr) and np.array_equal(one.indices, other.indices)


class Solver:
    """``solver(right) -> solution`` for a vector. ``refresh(matrix)`` takes new values.

    A refresh with the same pattern costs a fraction of the preparation when the iteration is used; the LU is made again.
    The LU cannot be cancelled while it runs. ``solutions`` is how many are expected with each matrix: many favour the LU.
    A solution is accepted by its backward error. That cannot tell a singular matrix from one that is singular within
    rounding, so a problem without one solution must be refused before it comes here.

    Use one solver per thread. A lock keeps two threads from mixing their work, but one of them waits for the other, and is
    not cancelled until the other one ends; a refresh in one changes the matrix that the other one solves. ``report`` counts since the solver was made; its method,
    reason and backward error are those of the latest matrix. ``used`` in it counts for each method, and ``replaced`` holds the
    reasons of every iteration that failed.
    """

    def __init__(self, matrix, method=None, solutions=3):
        self.report = {'method': None, 'unknowns': matrix.shape[0], 'reason': None, 'solutions': 0, 'iterations': 0, 'backwardError': None, 'used': {}, 'replaced': []}
        if _OBSERVED.get() is not None:
            _OBSERVED.get().append(self.report)
        self._lock = RLock()
        self._asked, self._expected, self._choice_made, self._failures = method, solutions, None, 0
        self._ready, self._matrix, self._cost, self._solve, self._iterative = False, None, None, None, None
        self.refresh(matrix)

    @_alone
    def refresh(self, matrix):
        if matrix.format not in ('csc', 'csr'):
            matrix = matrix.tocsc()
        old, iterative, choice, predicted = self._matrix, self._iterative, self._choice_made, self._cost
        # Nothing of the earlier matrix answers if this one is refused or the preparation is cancelled.
        self._ready, self._matrix, self._solve, self._iterative = False, matrix, None, None
        self._choice_made = self._cost = None
        self.report.update(method=None, unknowns=matrix.shape[0], reason=None, backwardError=None)
        if not np.all(np.isfinite(matrix.data)):
            raise SpatialError('not_finite', 'spatial', 'The data give coefficients that are not finite numbers.')
        if choice is not None and _same_places(old, matrix):
            self._choice_made, self._cost = choice, predicted
        else:
            self._failures, iterative = 0, None
            self._choice_made = self._asked or self._choice()
        if self._choice_made == ITERATIVE and (self._failures < ATTEMPTS or not self._replaceable()):
            try:
                if iterative is None:
                    iterative = Iterative(matrix)
                else:
                    iterative.refresh(matrix)
                self._iterative = iterative
                self.report['method'], self.report['reason'] = ITERATIVE, None
                self._count(ITERATIVE, 'matrices')
            except NotConverged as error:
                self._fall_back(error)
            except MemoryError as error:
                raise self._too_large() from error
        elif self._choice_made == ITERATIVE:
            self.report['reason'] = 'The iterative solution failed ' + str(self._failures) + ' times in a row with the earlier values.'
            self.report['replaced'].append(self.report['reason'])
        if self._iterative is None:
            self._factorize()
        self._ready = True
        return self

    @_alone
    def __call__(self, right):
        """Solution of one right side, a vector."""
        right = np.asarray(right, dtype=float)
        if not np.all(np.isfinite(right)):
            raise SpatialError('not_finite', 'spatial', 'The data give amounts that are not finite numbers.')
        if not self._ready:
            self.refresh(self._matrix)
        self.report['solutions'] += 1
        if self._iterative is not None:
            self._ready = False     # until this ends: a cancellation can leave the groups half made
            try:
                found, count, error = self._iterative.solve(right, ACCURACY)
                self.report['iterations'] += count
                self._count(ITERATIVE, 'solutions')
                self._count(ITERATIVE, 'iterations', count)
                self.report['backwardError'] = max(error, self.report['backwardError'] or 0.0)
                self._ready, self._failures = True, 0
                return self._representable(found)
            except NotConverged as error:
                self._fall_back(error)
                self._factorize()
                self._ready = True
            except MemoryError as error:
                raise self._too_large() from error
        self._count(DIRECT, 'solutions')
        return self._direct(right)

    @property
    def memory(self):
        """Predicted MB of what is kept to solve with this matrix."""
        return self._predicted()[self._iterative is not None][1]

    def _count(self, method, what, amount=1):
        self.report['used'].setdefault(method, {'matrices': 0, 'solutions': 0, 'iterations': 0})[what] += amount

    def _predicted(self):
        if self._cost is None:
            self._cost = cost(self._matrix)
        return self._cost

    def _choice(self):
        if self._matrix.shape[0] <= SMALL:
            return DIRECT
        (seconds, space), (other_seconds, other_space) = self._predicted()
        each = other_seconds / 4        # the iteration takes about as long to prepare as to solve once
        if space <= min(MEMORY, PREFERRED) and seconds + 1e-4 * space * self._expected <= max(SHORT, each * (1 + self._expected)):
            return DIRECT
        if other_space > MEMORY:
            raise self._too_large()
        return ITERATIVE

    def _replaceable(self):
        seconds, space = self._predicted()[0]
        return self._asked != ITERATIVE and space <= MEMORY and seconds <= LONGEST

    def _fall_back(self, error):
        """A failed iteration is replaced by the direct solution where that is possible, and it is said."""
        seconds, space = self._predicted()[0]
        self._iterative = None
        self._failures += 1
        if not self._replaceable():
            raise SpatialError('not_converged', 'spatial', 'The iterative solution of the ' + format(self._matrix.shape[0], ',') + ' discrete balances did not converge (' + str(error)
                               + '), and a direct solution, which would need about ' + format(space / 1000, '.2g') + ' GB and ' + format(seconds, '.2g')
                               + ' s, does not replace it. Choose fewer cells or review the data.') from error
        self.report['reason'] = 'The iterative solution did not converge: ' + str(error) + '.'
        self.report['replaced'].append(self.report['reason'])
        self.report['backwardError'] = None
        LOG.warning('Direct solution of %d unknowns. %s', self._matrix.shape[0], self.report['reason'])

    def _too_large(self):
        return SpatialError('too_large', 'spatial', 'The ' + format(self._matrix.shape[0], ',') + ' discrete balances need about ' + format(min(row[1] for row in self._predicted()) / 1000, '.1f')
                            + ' GB of memory; at most ' + format(MEMORY / 1000, '.1f') + ' GB are used. Choose fewer cells.')

    def _factorize(self, pivots=False):
        """The balances give a structurally symmetric matrix whose diagonal blocks are M-matrices, so the pivots stay on the diagonal."""
        self.report['method'] = DIRECT
        how = {} if pivots else {'permc_spec': 'MMD_AT_PLUS_A', 'diag_pivot_thresh': 0.0, 'options': {'SymmetricMode': True}}
        self._pivots = pivots
        self._count(DIRECT, 'matrices')
        try:
            self._solve = splu(self._matrix.tocsc(), **how).solve
        except RuntimeError as error:
            raise SpatialError('singular_system', 'spatial', 'The discrete system is singular with these data.') from error
        except MemoryError as error:
            raise self._too_large() from error

    @staticmethod
    def _representable(found):
        """The solution back in the scale of the data, where it can be too large for a number."""
        if not np.all(np.isfinite(found)):
            raise SpatialError('not_finite', 'spatial', 'With these data the solution is too large to be represented; review their size and units.')
        return found

    def _direct(self, right):
        """Solution by the factors, corrected where it is not accurate; other matrices than balances may need row exchanges."""
        largest = float(np.max(np.abs(right), initial=0.0))
        if largest == 0:
            return np.zeros_like(right)
        scale = 2.0 ** min(max(np.frexp(largest)[1], -1020), 1020)      # a power of two changes no digit
        right = right / scale
        with np.errstate(all='ignore'):
            while True:
                found = self._solve(right)
                for turn in range(REFINEMENTS + 1):
                    rest, errors = defect(self._matrix, found, right)
                    error = float(np.max(errors, initial=0.0))
                    if error <= ACCURACY:
                        self.report['backwardError'] = max(error, self.report['backwardError'] or 0.0)
                        return self._representable(scale * found)
                    if turn < REFINEMENTS and np.isfinite(error):
                        found = found + self._solve(rest)
                if self._pivots or EXCHANGES * self._predicted()[0][1] > MEMORY:
                    raise SpatialError('singular_system', 'spatial', 'The discrete system is singular, or too close to it, with these data.')
                self._factorize(pivots=True)


def factorize(matrix, method=None, solutions=3):
    """A ``Solver``: a function ``right -> solution``. Raises a located refusal when the matrix is singular or too large.

    ``method`` (DIRECT or ITERATIVE) replaces the choice; an iteration that was asked for is not replaced when it fails.
    ``solutions`` is the number expected with each matrix.
    """
    return Solver(matrix, method, solutions)


def pieces(count, first, second):
    """Number of separate pieces that the joints (first, second) leave among ``count`` cells."""
    return connected_components(sparse.coo_matrix((np.ones(len(first)), (first, second)), shape=(count, count)), directed=False)[0]


def weights(rows):
    """w >= 0 with sum 1 and ``rows`` w <= 0, with the most slack; None when there is none."""
    size = rows.shape[1]
    found = linprog(rows.sum(axis=0), A_ub=rows, b_ub=np.zeros(len(rows)), A_eq=np.ones((1, size)), b_eq=[1.0], bounds=(0, 1), method='highs')
    return found.x if found.status == 0 else None
