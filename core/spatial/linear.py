"""The only place that calls a linear algebra library: coordinates and values in, a solution out.

Everything crosses this boundary as plain arrays, so another library or a
compiled backend can take the place of these functions without a change elsewhere.
"""
import numpy as np
import scipy.sparse as sparse
from scipy.optimize import linprog
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import splu

from .errors import SpatialError


def matrix_of(size, rows, columns, values):
    """The sparse matrix of the coordinates; repeated entries are added."""
    return sparse.coo_matrix((values, (rows, columns)), shape=(size, size)).tocsc()


def factorize(matrix):
    """A function ``right -> solution``. Raises a located refusal when the matrix is singular.

    The balances give a structurally symmetric matrix whose diagonal blocks are M-matrices, so the pivots stay on the diagonal.
    """
    if not np.all(np.isfinite(matrix.data)):
        raise SpatialError('not_finite', 'spatial', 'The data give coefficients that are not finite numbers.')
    try:
        return splu(matrix, permc_spec='MMD_AT_PLUS_A', diag_pivot_thresh=0.0, options={'SymmetricMode': True}).solve
    except RuntimeError as error:
        raise SpatialError('singular_system', 'spatial', 'The discrete system is singular with these data.') from error


def pieces(count, first, second):
    """Number of separate pieces that the joints (first, second) leave among ``count`` cells."""
    return connected_components(sparse.coo_matrix((np.ones(len(first)), (first, second)), shape=(count, count)), directed=False)[0]


def weights(rows):
    """w >= 0 with sum 1 and ``rows`` w <= 0, with the most slack; None when there is none."""
    size = rows.shape[1]
    found = linprog(rows.sum(axis=0), A_ub=rows, b_ub=np.zeros(len(rows)), A_eq=np.ones((1, size)), b_eq=[1.0], bounds=(0, 1), method='highs')
    return found.x if found.status == 0 else None
