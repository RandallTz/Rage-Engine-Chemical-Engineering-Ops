"""Iterative solution of large balances: a Krylov method with an algebraic multigrid cycle as preconditioner.

Only the matrix is read; there is no notion of cells, rows or axes. The method is for irreducible matrices with a positive
diagonal and off-diagonal terms <= 0, or close to that (M-matrices, what conservative balances give).

* Unknowns are joined in pairs along their strongest connection, twice, so each level has about four times fewer unknowns.
  The value of a group is constant over its members, so every level is again a balance between groups (Notay, ETNA 37,
  2010; SIAM J. Sci. Comput. 34, 2012).
* Each coarse problem is solved approximately with two steps of the same method (K-cycle). This keeps the number of
  iterations independent of the mesh, also when the coefficients jump by many decades.
* A matrix that is not symmetric is balanced first with one weight per equation and one per unknown, so that constants
  nearly solve it and its transpose. The units of the fields then do not matter.
"""
import numpy as np
import scipy.sparse as sparse
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import splu

from core.cancellation import check

COARSEST = 1_000        # unknowns solved directly
SLOW = 0.65             # groups per unknown: above it, up to SETTLED unknowns are solved directly instead of adding levels
SETTLED = 10_000
STUCK = 0.9             # groups per unknown: above it there are no useful levels
PASSES = 2              # pairings per level
ROUNDS = 6              # of the pairing: a pair is made when both prefer each other
QUALITY = 0.16          # least connection between two unknowns or groups that may be joined, against their harmonic diagonal
WEAK = 0.25             # connections below this part of the strongest one of the unknown are not followed
TIE = 0.1               # equal connections are ordered by a fixed pseudorandom factor of this size
SWEEPS = 10             # of the balance of a matrix that is not symmetric
DOMINANT = 0.5          # an unknown left alone joins the group of a neighbour that holds this part of its diagonal
ENOUGH = 0.25           # a first coarse step that reduces the residual this much needs no second one
EQUAL = 1e-14           # relative difference of two terms that count as the same
MOST_BLOCKS = 64        # irreducible parts solved one after another
MOST_ITERATIONS = 200
DIRECTIONS = 12         # kept by the method for matrices that are not symmetric


class NotConverged(Exception):
    """The iteration cannot solve this system; the message says why."""


def _csr(data, columns, starts, size):
    return sparse.csr_matrix((data, columns, starts), shape=(size, size))


def _lines(matrix):
    return np.repeat(np.arange(matrix.shape[0], dtype=np.int32), np.diff(matrix.indptr))


def _noise(first, second):
    """A number in [0, 1) for each pair, the same in both directions and in every run."""
    low, high = np.minimum(first, second).astype(np.uint32), np.maximum(first, second).astype(np.uint32)
    mixed = low * np.uint32(0x9E3779B1) ^ high * np.uint32(0x85EBCA77)
    mixed ^= mixed >> np.uint32(15)
    mixed *= np.uint32(0xC2B2AE3D)
    return (mixed ^ (mixed >> np.uint32(13))) * 2.0 ** -32


def _starts(ordered):
    return np.flatnonzero(np.concatenate([[True], ordered[1:] != ordered[:-1]]))


def _pairs(size, first, second, strength):
    """Group number of each unknown and number of groups. The connections come in both directions, ordered by ``first``."""
    unknowns, mate = np.arange(size, dtype=np.int32), np.arange(size, dtype=np.int32)
    strength = strength * (1.0 + TIE * _noise(first, second))
    for turn in range(ROUNDS):
        if not len(first):
            break
        check()
        at = _starts(first)
        best = np.repeat(np.maximum.reduceat(strength, at), np.diff(np.append(at, len(first))))
        hit = np.flatnonzero(strength == best)[::-1]
        wish = np.full(size, -1, dtype=np.int32)
        wish[first[hit]] = second[hit]
        agreed = np.flatnonzero(wish >= 0)
        agreed = agreed[wish[wish[agreed]] == agreed]
        mate[agreed] = wish[agreed]
        free = mate == unknowns
        keep = free[first] & free[second]
        if turn == 0:
            keep &= strength >= WEAK * best
        first, second, strength = first[keep], second[keep], strength[keep]
    head = np.minimum(mate, unknowns)
    number = np.cumsum(head == unknowns, dtype=np.int32) - 1
    return number[head], int(number[-1]) + 1


def _joined(group, count, first, second, part):
    """The groups after each unknown left alone joins its dominant neighbour, where ``part`` (of the diagonal of ``first``) shows one."""
    alone = np.bincount(group, minlength=count)[group] == 1
    chosen = np.flatnonzero(part >= DOMINANT)
    chosen = chosen[alone[first[chosen]]]
    moving = np.zeros(len(group), dtype=bool)
    moving[first[chosen]] = True
    chosen = chosen[~moving[second[chosen]]]
    group = group.copy()
    group[first[chosen]] = group[second[chosen]]
    used = np.zeros(count, dtype=bool)
    used[group] = True
    number = np.cumsum(used, dtype=np.int32) - 1
    return number[group], int(number[-1]) + 1


def _grouped(matrix, group, count):
    """The balances of the groups: sum of the rows and columns of their members."""
    joined = sparse.coo_matrix((matrix.data, (group[_lines(matrix)], group[matrix.indices])), shape=(count, count)).tocsr()
    joined.sort_indices()
    return joined


def _groups(matrix, symmetric, quality):
    """Group number of each unknown after the passes, and number of groups.

    Two groups are joined only when their connection is not small against the diagonal of their members in ``matrix``: the
    smoother of the level acts with that diagonal, and it must remove the difference between the two.
    """
    total, current, mass = None, matrix, matrix.diagonal()
    for turn in range(PASSES):
        check()
        size, first, second = current.shape[0], _lines(current), current.indices
        strength = -current.data
        if not symmetric:
            strength = (strength - current.T.tocsr().data) / 2
        light = 1 / mass
        keep = (first != second) & (strength * (light[first] + light[second]) > quality)
        first, second, strength = first[keep], second[keep], strength[keep]
        scale = 1 / np.sqrt(current.diagonal())
        group, count = _pairs(size, first, second, strength * scale[first] * scale[second])
        group, count = _joined(group, count, first, second, strength * light[first])
        total = group if total is None else group[total]
        if turn < PASSES - 1:
            mass = np.bincount(group, mass, count)
            current = _grouped(current, group, count)
    return total, count


class _Level:
    def __init__(self, matrix):
        diagonal = matrix.diagonal()
        if not np.all(diagonal > 0):
            raise NotConverged('a diagonal term is not positive')
        size = _csr(np.abs(matrix.data), matrix.indices, matrix.indptr, matrix.shape[0]) @ np.ones(matrix.shape[0])
        self.matrix, self.inverse = matrix, 1 / diagonal
        self.smoother = self.inverse * (4 / 3) / max(2.0, float(np.max(size * self.inverse)))


class Hierarchy:
    """The levels of one matrix. ``refresh`` takes new values with the same pattern and keeps the groups."""

    def __init__(self, matrix, symmetric):
        self.symmetric, self.groups, self.levels = symmetric, [], []
        while matrix.shape[0] > COARSEST:
            size = matrix.shape[0]
            level = _Level(matrix)
            group, count = _groups(matrix, symmetric, QUALITY)
            if self.levels and count > SLOW * size and size <= SETTLED:
                break
            if count > STUCK * size:        # slow convergence is better than no levels
                group, count = _groups(matrix, symmetric, 0.0)
            if count > STUCK * size:
                raise NotConverged('the unknowns are too weakly connected to form groups')
            self.levels.append(level)
            self.groups.append((group, count))
            matrix = _grouped(matrix, group, count)
        self._close(matrix)

    def refresh(self, matrix):
        self.levels = []
        for group, count in self.groups:
            check()
            self.levels.append(_Level(matrix))
            matrix = _grouped(matrix, group, count)
        self._close(matrix)

    def _close(self, matrix):
        try:
            self.last = splu(matrix.tocsc())
        except RuntimeError as error:
            raise NotConverged('the coarsest balances are singular') from error

    def cycle(self, right, level=0):
        """Approximate solution of the problem of one level."""
        if level == len(self.levels):
            return self.last.solve(right)
        here, (group, count) = self.levels[level], self.groups[level]
        found = here.smoother * right
        coarse = np.bincount(group, right - here.matrix @ found, count)
        found += (self._twice(coarse, level + 1) if level + 1 < len(self.levels) else self.last.solve(coarse))[group]
        found += here.smoother * (right - here.matrix @ found)
        return found

    def _twice(self, right, level):
        """Up to two steps, combined so that the error is not visible from either of them."""
        here = self.levels[level]
        one = self.cycle(right, level)
        image = here.matrix @ one
        a = one @ image
        if not a > 0:
            return one
        step = (one @ right) / a
        rest = right - step * image
        if rest @ (here.inverse * rest) <= ENOUGH ** 2 * (right @ (here.inverse * right)):
            return step * one
        two = self.cycle(rest, level)
        second = here.matrix @ two
        b, c, d = one @ second, two @ image, two @ second
        if not a * d - b * c > 1e-14 * a * abs(d):
            return step * one
        more = (two @ rest) / (d - b * c / a)
        return (step - more * b / a) * one + more * two


def balance(matrix, turned, diagonal):
    """(row weights, column weights) for which constants nearly solve the matrix and its transpose; close to it, not exact."""
    found = []
    for table in (turned, matrix):
        weight = np.ones(len(diagonal))
        for _ in range(SWEEPS):
            check()
            weight = weight - 0.5 * (table @ weight) / diagonal
            weight = np.maximum(weight / np.max(weight), 1e-200)
        found.append(weight)
    return found


def iterate(matrix, inverse, hierarchy, right, goal, limit):
    """(solution, iterations) with the residual of the recurrence below ``goal`` times the right side."""
    x, rest = np.zeros_like(right), right.copy()
    start = np.sqrt(right @ (inverse * right))
    kept = []
    for count in range(1, limit + 1):
        check()
        step = hierarchy.cycle(rest)
        if hierarchy.symmetric:      # flexible conjugate gradients: least error in the energy norm
            if kept:
                step -= (step @ kept[0][1]) * kept[0][0]
            image = matrix @ step
            size = step @ image
            if not size > 0:
                raise NotConverged('the system is not positive')
            kept = [(step / np.sqrt(size), image / np.sqrt(size))]
            amount = kept[0][0] @ rest
        else:                        # generalized conjugate residuals: least residual
            image = matrix @ step
            for _ in range(2):
                for old, seen in kept:
                    part = seen @ (inverse * image)
                    step -= part * old
                    image -= part * seen
            size = np.sqrt(image @ (inverse * image))
            if not size > 0:
                raise NotConverged('the search direction vanished')
            kept = [*kept[-DIRECTIONS + 1:], (step / size, image / size)]
            amount = kept[-1][1] @ (inverse * rest)
        x += amount * kept[-1][0]
        rest -= amount * kept[-1][1]
        size = np.sqrt(rest @ (inverse * rest))
        if size <= goal * start:
            return x, count
        if not np.isfinite(size):
            break
    raise NotConverged(str(count) + ' iterations left ' + format(size / start, '.1e') + ' of the residual')


def _same_pattern(one, other):
    return np.array_equal(one.indptr, other.indptr) and np.array_equal(one.indices, other.indices)


def _paired(matrix):
    """(matrix with a place for both directions of every connection, its transpose)."""
    turned = matrix.T.tocsr()
    if not _same_pattern(matrix, turned):
        rows, columns = _lines(matrix), matrix.indices
        matrix = sparse.coo_matrix((np.concatenate([matrix.data, np.zeros(matrix.nnz)]), (np.concatenate([rows, columns]), np.concatenate([columns, rows]))), shape=matrix.shape).tocsr()
        matrix.sort_indices()
        turned = matrix.T.tocsr()
    return matrix, turned


class _Block:
    """One irreducible part of a system: every unknown depends on every other one."""

    def __init__(self, matrix, groups_of=None):
        matrix, turned = _paired(matrix)
        self.symmetric = bool(np.all(np.abs(matrix.data - turned.data) <= EQUAL * (np.abs(matrix.data) + np.abs(turned.data))))
        diagonal = matrix.diagonal()
        if not np.all(diagonal > 0):
            raise NotConverged('a diagonal term is not positive')
        self.rows = self.columns = None
        if not self.symmetric:
            self.rows, self.columns = balance(matrix, turned, diagonal)
            lines = _lines(matrix)
            matrix = _csr(matrix.data * self.rows[lines] * self.columns[matrix.indices], matrix.indices, matrix.indptr, len(diagonal))
            diagonal = diagonal * self.rows * self.columns
        self.matrix, self.inverse = matrix, 1 / diagonal
        if groups_of is not None and groups_of.symmetric == self.symmetric and _same_pattern(groups_of.matrix, matrix):
            self.hierarchy = groups_of.hierarchy
            self.hierarchy.refresh(matrix)
        else:
            self.hierarchy = Hierarchy(matrix, self.symmetric)

    def solve(self, right, goal, limit):
        if not np.any(right):
            return np.zeros_like(right), 0
        if self.symmetric:
            return iterate(self.matrix, self.inverse, self.hierarchy, right, goal, limit)
        found, count = iterate(self.matrix, self.inverse, self.hierarchy, self.rows * right, goal, limit)
        return self.columns * found, count


def _in_order(matrix):
    """Unknowns of each irreducible part, in the order in which the parts can be solved; one part when there are too many."""
    count, label = connected_components(matrix, connection='strong')
    if not 1 < count <= MOST_BLOCKS:
        return [slice(None)]
    row, column = label[_lines(matrix)], label[matrix.indices]
    needs = np.zeros((count, count), dtype=bool)
    needs[row, column] = True
    np.fill_diagonal(needs, False)
    order, left = [], list(range(count))
    while left:
        ready = next(k for k in left if not np.any(needs[k, left]))
        order.append(ready)
        left.remove(ready)
    return [np.flatnonzero(label == k) for k in order]


class Iterative:
    """``solve(right)`` for one matrix, with the residual of the matrix itself checked and corrected."""

    def __init__(self, matrix):
        self.matrix = self.parts = None
        self.blocks = []
        self.refresh(matrix)

    def refresh(self, matrix):
        """New values. The groups are kept where the pattern is the same."""
        matrix = matrix.tocsr()
        matrix.sort_indices()
        if self.matrix is None or not _same_pattern(matrix, self.matrix) or np.any((matrix.data == 0) != (self.matrix.data == 0)):
            present = matrix
            if np.any(matrix.data == 0):
                present = matrix.copy()
                present.eliminate_zeros()
            self.parts, self.blocks = _in_order(present), []
        self.matrix, old = matrix, self.blocks or [None] * len(self.parts)
        self.blocks = []        # nothing of the earlier matrix stays in use if this one fails
        whole = len(self.parts) == 1
        self.blocks = [_Block(matrix if whole else matrix[part][:, part], block) for part, block in zip(self.parts, old)]

    def _pass(self, right, goal, limit):
        found, count = np.zeros_like(right), 0
        for number, (part, block) in enumerate(zip(self.parts, self.blocks)):
            rest = right if number == 0 else right - self.matrix @ found
            found[part], more = block.solve(rest[part], goal, limit)
            count = max(count, more)
        return found, count

    def solve(self, right, accuracy):
        """(solution, iterations, componentwise backward error). Raises NotConverged when the error stays above ``accuracy``."""
        found, total, goal, error = np.zeros_like(right), 0, accuracy, np.inf
        rest = right
        while True:
            change, count = self._pass(rest, goal, MOST_ITERATIONS)
            found, total = found + change, total + count
            check()
            rest = right - self.matrix @ found
            size = abs(self.matrix) @ np.abs(found) + np.abs(right)
            before, error = error, float(np.max(np.divide(np.abs(rest), size, out=np.zeros_like(rest), where=size > 0)))
            if error <= accuracy:
                return found, total, error
            if not error < before / 2:
                raise NotConverged('the residual stops at ' + format(error, '.1e'))
            goal = max(accuracy, min(0.01, 0.1 * accuracy / error))
