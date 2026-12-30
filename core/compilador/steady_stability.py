"""Linear stability of a steady point with rigid rotors (F6), from the rates that a dynamic run integrates.

A torque balance can have several roots: a motor curve that crosses its load three times has one unstable crossing
between two stable ones, and Newton returns whichever its seed reaches. The eigenvalues of the rate Jacobian at the root
decide it. The verdict is local. An eigenvalue inside the error of the numerical Jacobian is not judged.
"""
import numpy as np

RELATIVE_ERROR = 1e-8       # of a central-difference Jacobian, relative to its norm in scaled variables


def assess(jacobian, scales, names):
    """`jacobian` holds the derivatives of the rates d(state)/dt by the states, in SI."""
    matrix = np.asarray(jacobian.toarray() if hasattr(jacobian, 'toarray') else jacobian, dtype=float)
    scales = np.asarray(scales, dtype=float)
    scaled = matrix * scales / scales[:, None]
    values, vectors = np.linalg.eig(scaled)
    k = int(np.argmax(values.real))
    largest, tolerance = float(values[k].real), RELATIVE_ERROR * float(np.linalg.norm(scaled, 2))
    verdict = 'unstable' if largest > tolerance else 'stable' if largest < -tolerance else 'undecided'
    name = names[int(np.argmax(np.abs(vectors[:, k])))]
    message = {
        'unstable': f'This steady point is unstable: a small disturbance, mainly of {name}, grows at the rate {largest:.6g} 1/s, so a dynamic run leaves it. '
                    'Another initial speed can lead to a stable steady point.',
        'stable': f'This steady point is linearly stable: the slowest disturbance decays at the rate {-largest:.6g} 1/s. Other steady points are not excluded.',
        'undecided': f'The linear stability of this steady point is not decided: the largest growth rate, {largest:.3g} 1/s, is within the numerical error of the Jacobian.'}[verdict]
    return {'version': 1, 'verdict': verdict, 'largestGrowthRateSI': largest, 'state': name, 'message': message}


def eliminated(jacobian, coefficients, count):
    """Rate Jacobian of rows c dx/dt + r(x, z) = 0 and 0 = g(x, z), with the algebraic unknowns z eliminated.

    The first `count` rows and columns belong to the states x; `coefficients` are their constants c.
    """
    matrix = np.asarray(jacobian, dtype=float)
    states = matrix[:count, :count]
    if len(matrix) > count:
        states = states - matrix[:count, count:] @ np.linalg.solve(matrix[count:, count:], matrix[count:, :count])
    return -states / np.asarray(coefficients, dtype=float)[:, None]
