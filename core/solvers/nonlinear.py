"""Dense damped Newton with explicit scales, bounded trials and typed failures.

The primary solve always starts from the declared seed. Additional deterministic
probes detect competing roots; finite probing is not a global uniqueness proof.
No probe result replaces a failed primary solve.

Termination is scaled to the attainable resolution of the iterate (F5 item 1).
In declared scaled units a coordinate z_i cannot move by less than one unit in
the last place, spacing(z_i) / x_i, so ``RESOLUTION_ULPS`` such units bound the
step component that binary64 can still realise in that coordinate. The test is
per coordinate (repair of the 16 November 2026 review): the coarsest coordinate
never hides a step that still resolves, and is large, in a small one. A Newton
step smaller than the declared step tolerance whose components still change the
iterate is taken: near-complete conversion, where d(ln a)/d(xi) ~ 1/n is large,
needs such steps before the residual meets its tolerance. Stagnation is reported
only when every step component is within its own coordinate's resolution while
the residual still exceeds its tolerance; the residual tolerance is then finer
than the residual can be resolved at the root. The convergence step test is
||step||_inf <= step_tolerance, or every step component within its own
coordinate's resolution. The published evidence keys are a
versioned Results contract and are unchanged; the resolution appears only in
the stagnation message.

Termination at the residual's round-off (F5 item 1 follow-up, 17 November 2026).
Near a root the evaluated residual is dominated by its own rounding error; the
Newton step is then that error amplified by the inverse Jacobian, and its size
depends on the CPU kernel (CI group-9: scaled residual 2.4e-14 against 1e-10,
step 4.45e-9, cond_inf 9e4 on Cooperlake; converged on Zen). Such a step is
above the step tolerance and the coordinate resolution, and no backtracked trial
can lower a merit already at round-off. An iterate is therefore also converged
when (1) its scaled residual meets the residual tolerance, (2) every backtracked
trial was evaluated and none gave sufficient decrease (a domain or nonfinite
failure never counts), and (3) ||step||_inf <= roundoff_step(n, ||r||_inf,
sigma_min), the bound that any Newton step J^-1 r obeys and that a reader can
check from the published residual norm and smallest singular value. A finite
residual that is not round-off always admits a sufficient-decrease trial along
the Newton direction, so (2) is the evidence that (1) is reached at round-off.
The tolerances are unchanged; the step is the root's position uncertainty and is
used as its floor in the probe comparison.

Regularity at the root's own round-off (F3-V1, 27 December 2026). The gates on
eps / sigma_min and cond_inf hold at the computed point only. Close to a double
root (x - a)^2 the evaluated residual is already zero or round-off at a distance
d ~ sqrt(eps), where sigma_min = 2 d still passes them. The accepted iterate must
therefore also satisfy the Newton-Kantorovich condition with the residual known
only to its evaluation error:

- rho_i bounds the scaled residual that may really be present in row i at z: the
  evaluated |r_i|, one rounding of the declared row scale and of each coordinate,
  eps (1 + sum_j |J_ij| |z_j| / x_j), and twice the evaluation error measured on
  both sides of z (see ``sampled_side`` and ``row_errors``);
- eta = |J^-1| rho is the displacement of the root that this error permits. The
  theorem places the root in the ball of radius 2 eta, and its condition
  2 beta K eta < 1 says that the Jacobian changes over that ball by less than what
  makes it singular;
- the condition is evaluated, not bounded: E = J(z)^-1 (J(z + d) - J(z)) for
  displacements d of that radius. J + t (J(z + d) - J(z)) is singular for some
  |t| <= 1 only if E has an eigenvalue of modulus >= 1, so the root is accepted
  when the spectral radius of E is below 1. The spectral radius is unchanged by
  any row or variable scaling, and it is 0 for a linear system with an exact
  Jacobian.

The declared scales still enter through rho: its term eps * 1 is one rounding of
the declared row scale. A row scale much larger than the terms of its row (1e3 or
more) raises that floor above the real rounding, and close regular pairs are then
rejected earlier. Matched row scales make the test independent of the units.

For an exact root of multiplicity m >= 2 the condition fails at every distance:
f = (x - a)^2 gives E = 1 with rho = |r| alone. Two simple roots a gap g apart are
separated from a double root when g exceeds about 2 sqrt(rho), which is when the
evaluated residual can tell them apart. No tolerance enters the condition. Two
displacements are examined, each in both directions: along the weakest singular
vector, and the sum over all of them, so that a singular direction hidden behind
a weaker linear row is also seen. This is numerical evidence and not an interval
proof: rho is measured and the displacements are samples.

What the test does not do:
- A double root that Newton does not reach within its budget (a distant seed, a
  very small row scale) ends as nonlinear_iteration_limit or nonlinear_line_search
  and not as an irregular root. It is not published either way.
- The measured error is an estimate from 13 samples on each side of z along one
  line, about 6e-6 |z| long (up to 256 times longer when the samples do not follow
  the Jacobian). Its thresholds are judgements and not bounds: a tenth of the spread
  and six samples for a kink, 12 spreads or one per cent for the Jacobian. The line
  follows the signs of the weakest direction. Rounding that it does not show is not
  counted: a large term that is almost constant along it, a noisy patch narrower
  than a few samples, or a kink inside the samples of a double root.
- A double root at which an unknown is zero, or far below its declared scale, is
  often certified when the terms of its row are 1e3 or more times the row scale,
  because the sampled line scales with the unknown. Measured: 252 of 640 constructed
  cases, for example (H + x^2) - H, y - 1 - x with H = 683.3356492604006 from the seed
  (0.22326728857069186, 1.223267288570692) in the box [-1, 1] x [-1, 3].
- The rows are assumed to be smooth over the sampled segment. A kink on one side of
  z (a phase boundary of a package closure) is recognised, and the smooth side is
  used. A regular root at a kink itself, between two kinks that
  close, or beside a cusp can still be rejected, because there the Jacobian does
  change by its own size within the round-off displacement.
- The Jacobian is taken as exact. A finite-difference Jacobian with noise of about
  1e-10 at cond 1e4, or 1e-12 at cond 1e6, contributes to E and can reject a root
  of a linear system.
"""
import numpy as np

from core.cancellation import check as check_cancelled

RESOLUTION_ULPS = 4


class NonlinearError(Exception):
    def __init__(self, code, message, **evidence):
        super().__init__(message)
        self.code = code
        self.variable = None  # position of the unknown that locates the failure, when one does
        self.diagnostic = {'code': code, 'message': message, 'terminationReason': code,
                           'iterations': 0, 'evaluations': 0, 'backtracks': 0,
                           'residualNorm': None, 'stepNorm': None, 'conditionInfinity': None,
                           **evidence, 'terminationReason': code}


def roundoff_step(n, residual_norm, smallest_singular_value):
    """Largest scaled Newton step ||J^-1 r||_inf that a residual of infinity norm residual_norm can produce:
    ||c||_inf <= ||c||_2 <= ||r||_2 / sigma_min <= sqrt(n) ||r||_inf / sigma_min, with a factor 2 for the
    rounding of sigma_min itself. Mirrored by core/compilador/steady.py::read_result. A nonpositive sigma_min
    gives no bound (inf); both callers reject such a Jacobian by their own regularity gates."""
    if not smallest_singular_value > 0:
        return np.inf
    return 2 * np.sqrt(n) * residual_norm / smallest_singular_value


# Irregular fractions of the sampling interval, so that the samples do not repeat one rounding pattern.
SAMPLES = np.array([0., .0713, .1429, .2237, .3011, .3819, .4603, .5387, .6197, .6971, .7793, .8609, 1.])
CUBIC, _ = np.linalg.qr(np.vander(SAMPLES, 4))
SLOPE = np.linalg.pinv(np.vander(SAMPLES, 4))[2]  # derivative at z of the fitted cubic


def _inward(admitted, z, span):
    """A displacement of about ``span`` that ``admitted`` accepts, with the direction chosen per coordinate.

    Each coordinate moves from the point already reached, forwards or backwards, by the longest halved step that
    is admitted; the remaining ones are tried again after the others have moved. On a convex domain the whole
    segment from z is then admitted, also at a vertex of guards that couple coordinates."""
    point, pending = z.copy(), [i for i in range(len(z)) if span[i] != 0]
    progress = True
    while pending and progress:
        progress = False
        for i in list(pending):
            trials = (point[i] + sign * span[i] / 2**k for k in range(20) for sign in (1, -1))
            for value in trials:
                trial = point.copy(); trial[i] = value
                if value != point[i] and admitted(trial):
                    point = trial; pending.remove(i); progress = True
                    break
    return point - z


def _sample(evaluate, z, segment):
    """Rows of ``evaluate`` at z + SAMPLES * segment, or None. The far end first: it is the likeliest one outside the domain."""
    end = evaluate(z + segment)
    if end is None:
        return None
    rows = []
    for fraction in SAMPLES[:-1]:
        row = evaluate(z + fraction * segment)
        if row is None:
            return None
        rows.append(row)
    return np.array([*rows, end])


def _spread(rows):
    """Peak-to-peak remainder of each row after a cubic fit."""
    return np.ptp(rows - CUBIC @ (CUBIC.T @ rows), axis=0)


def evaluation_error(evaluate, z, span, bounds, admitted=None, start=None):
    """Spread of the rounding error of ``evaluate`` near z, per row, on one side of z, and the sampled segment;
    (None, None) when it cannot be sampled. ``row_errors`` measures both sides."""
    segment, rows = sampled_side(evaluate, z, span, bounds, admitted, start)
    return (None, None) if segment is None else (_spread(rows), segment)


def sampled_side(evaluate, z, span, bounds, admitted=None, start=None):
    """An admitted segment from z and the rows sampled on it; (None, None) when there is none.

    The rows are sampled on a segment of length ``span`` that starts at z and points into the domain. A cubic fit
    removes the smooth part; what is left is evaluation error. With span = eps^(1/3) |z| the fourth-order
    remainder is of order eps^(4/3), below one rounding, while the quadratic part spans many units in the last
    place, so that rounding is exercised. ``evaluate`` returns None outside its domain. The segment then follows
    the directions that ``admitted`` accepts (``_inward``) or points towards ``start``, a point known to be
    admitted, and is halved while it is not evaluable.
    """
    candidates = [np.where((z + span > bounds[:, 1]) | (z + span < bounds[:, 0]), -span, span)]
    rows = _sample(evaluate, z, candidates[0])
    if rows is not None:
        return candidates[0], rows
    candidates.append(_inward(admitted or (lambda point: evaluate(point) is not None), z, span))
    if start is not None:
        active = (span != 0) & (start != z)
        if np.any(active):
            ratio = float(np.min(np.abs(span[active]) / np.abs(start - z)[active]))
            candidates.append(min(1., ratio) * (start - z))
    for halving in range(20):
        for segment in candidates:
            segment = segment / 2**halving
            if np.any(segment != 0):
                rows = _sample(evaluate, z, segment)
                if rows is not None:
                    return segment, rows
    return None, None


def _broken_remainder(values):
    """Smallest remainder of one sampled row when it is split once and each part has its own cubic. Rounding scatters
    over the segment and survives any split; one kink does not. A part of fewer than six samples is not judged,
    because a cubic nearly interpolates it."""
    best = np.inf
    for cut in range(1, len(SAMPLES)):
        worst = 0.
        for part in (slice(None, cut), slice(cut, None)):
            if len(SAMPLES[part]) >= 6:
                basis, _ = np.linalg.qr(np.vander(SAMPLES[part], 4))
                worst = max(worst, float(np.ptp(values[part] - basis @ (basis.T @ values[part]))))
        best = min(best, worst)
    return best


def _jumps(evaluate, z, segment, values, row, size):
    """Whether one row steps by more than ``size`` between neighbouring points of the segment.

    The interval of the samples with the most unusual slope is bisected towards the larger change, down to the
    resolution of binary64. The change of a continuous row, kinks included, vanishes with the interval; a rounding
    step keeps its height."""
    slopes = np.diff(values) / np.diff(SAMPLES)
    k = int(np.argmax(np.abs(slopes - np.median(slopes))))
    low, high, first, last = SAMPLES[k], SAMPLES[k + 1], values[k], values[k + 1]
    for _ in range(45):
        if abs(last - first) <= size:
            return False
        middle = (low + high) / 2
        value = evaluate(z + middle * segment)
        if value is None:
            return True  # not shown to be continuous
        if abs(value[row] - first) >= abs(last - value[row]):
            high, last = middle, value[row]
        else:
            low, first = middle, value[row]
    return True


def row_errors(evaluate, z, segment, rows, jacobian, floor):
    """Evaluation error of each row near z from both sides of it. ``rows`` are the samples along ``segment``,
    ``jacobian`` is dF/dz at z and ``floor`` the rounding already counted for each row.

    The larger spread of the two sides counts, because a row can change branch at z and round less on one side. Two
    properties of an exact residual separate rounding from shape:

    - it is continuous. A side is discounted as a kink (a phase boundary, for example) only when the other side is
      more than ten times smoother and follows the Jacobian, one break explains its samples, and bisection finds no step;
    - it follows its Jacobian at z. When the samples do not, although their spread is too small to explain it, the
      rounding step is longer than the segment (terms far above the row scale) or lies outside the samples. The
      segment is then lengthened by 4, up to 256 times, until a step is seen or the row follows the Jacobian. If
      neither happens on any side, the disagreement itself is the error.
    """
    sides = [(segment, rows)]
    for halving in range(8):
        opposite = _sample(evaluate, z, -segment / 2**halving)
        if opposite is not None:
            sides.append((-segment / 2**halving, opposite))
            break

    def follows(part, sampled):
        # A step or scatter of the measured spread moves the fitted slope by at most about 12 spreads. One per cent
        # is left to an approximate Jacobian.
        predicted = jacobian @ part
        disagreement = np.abs(SLOPE @ sampled - predicted)
        return disagreement, disagreement <= np.maximum(np.maximum(12 * _spread(sampled), 12 * floor), .01 * np.abs(predicted))

    spreads = np.array([_spread(sampled) for _, sampled in sides])
    agrees = np.array([follows(*side)[1] for side in sides])
    errors = np.max(spreads, axis=0)
    if len(sides) == 2 and np.array_equal(sides[1][0], -segment):
        for i in np.flatnonzero(10 * np.min(spreads, axis=0) < errors):
            low = int(np.argmin(spreads[:, i]))
            part, sampled = sides[1 - low]
            smooth = max(spreads[low, i], _broken_remainder(sampled[:, i]))
            if agrees[low, i] and 10 * smooth < errors[i] and not _jumps(evaluate, z, part, sampled[:, i], i, errors[i] / 10):
                errors[i] = smooth
    longer = {}
    for side, i in zip(*np.nonzero(~agrees)):
        part, sampled = sides[side]
        disagreement = follows(part, sampled)[0][i]
        for power in range(1, 5):
            if (side, power) not in longer:
                longer[side, power] = _sample(evaluate, z, 4**power * part)
            sampled = longer[side, power]
            if sampled is None:
                break
            spread = _spread(sampled)[i]
            if spread > errors[i] and _jumps(evaluate, z, 4**power * part, sampled[:, i], i, spread / 10):
                errors[i] = spread
                break
            missed, agreed = follows(4**power * part, sampled)
            if agreed[i]:
                break
            disagreement = missed[i]
        else:
            if not np.any(agrees[:, i]):
                errors[i] = max(errors[i], disagreement)
    return errors


def solve(residual, jacobian, seed, bounds, variable_scales, residual_scales, *,
          residual_tolerance=1e-10, step_tolerance=1e-12, max_iterations=30,
          max_backtracks=20, admissible=None, linear_solver='dense', root_jacobian=None):
    # ``root_jacobian`` judges the regularity of the accepted root; the search reads ``jacobian`` (see ``centered``).
    root_jacobian = root_jacobian or jacobian
    seed = np.asarray(seed, dtype=float)
    bounds = np.asarray(bounds, dtype=float)
    xs = np.asarray(variable_scales, dtype=float)
    rs = np.asarray(residual_scales, dtype=float)
    n = len(seed)
    if (not n or seed.shape != (n,) or bounds.shape != (n, 2) or xs.shape != (n,) or rs.shape != (n,)
            or not all(np.all(np.isfinite(v)) for v in (seed, bounds, xs, rs))
            or np.any(xs <= 0) or np.any(rs <= 0) or np.any(bounds[:, 0] >= bounds[:, 1])
            or not np.isfinite(residual_tolerance) or residual_tolerance <= 0
            or not np.isfinite(step_tolerance) or step_tolerance <= 0
            or type(max_iterations) is not int or not 1 <= max_iterations <= 30
            or type(max_backtracks) is not int or not 1 <= max_backtracks <= 20):
        raise NonlinearError('nonlinear_invalid_settings', 'Finite positive scales/tolerances and ordered finite bounds are required; iteration limits cannot exceed 30/20.')

    def inside(z):
        if not np.all(np.isfinite(z)) or np.any(z < bounds[:, 0]) or np.any(z > bounds[:, 1]):
            return False
        try:
            return admissible is None or bool(admissible(z))
        except (ArithmeticError, ValueError):
            return False

    def resolution(z):
        # Smallest realisable scaled step of each coordinate at z (a few units in the last place).
        return RESOLUTION_ULPS * np.spacing(np.abs(z)) / xs

    def iterate(start):
        evidence = dict(iterations=0, evaluations=0, backtracks=0,
                        residualNorm=None, stepNorm=None, conditionInfinity=None)
        def fail(code, message):
            raise NonlinearError(code, message, **evidence)
        def evaluate(z):
            check_cancelled()
            evidence['evaluations'] += 1
            try:
                with np.errstate(over='raise', invalid='raise', divide='raise'):
                    value = np.asarray(residual(z), dtype=float) / rs
                if value.shape != (n,) or not np.all(np.isfinite(value)):
                    raise ValueError('Nonfinite residual or incompatible shape.')
                return value
            except (ArithmeticError, ValueError) as error:
                fail('nonlinear_nonfinite', str(error))

        cached = (None, None)
        z = np.array(start, copy=True)
        if not inside(z):
            fail('nonlinear_invalid_seed', 'The declared seed is outside the admitted domain.')
        r = evaluate(z)
        for iteration in range(max_iterations + 1):
            evidence['iterations'] = iteration
            evidence['residualNorm'] = float(np.linalg.norm(r, ord=np.inf))
            try:
                from .sparse_blocks import factor_step
                matrix = cached[1] if cached[0] is not None and np.array_equal(cached[0], z) else jacobian(z)
                correction, condition, smallest = factor_step(matrix, r, xs, rs, linear_solver)
                evidence['conditionInfinity'] = condition if np.isfinite(condition) else None
                if not np.isfinite(condition):
                    fail('nonlinear_singular_jacobian', 'The scaled algebraic Jacobian is singular.')
                if condition * np.finfo(float).eps > 1e-8:
                    fail('nonlinear_ill_conditioned', 'Scaled Jacobian cond_inf * epsilon exceeds 1e-8.')
                # Relative conditioning alone cannot detect a uniformly small
                # Jacobian (in particular cond([j]) == 1 for every j != 0).
                # Bound absolute inverse amplification in declared scaled units.
                if smallest <= 0 or np.finfo(float).eps / smallest > 1e-8:
                    fail('nonlinear_ill_conditioned',
                         f'Scaled Jacobian epsilon / sigma_min exceeds 1e-8 (sigma_min={smallest:.12g}); review the root regularity and declared scales.')
            except np.linalg.LinAlgError:
                fail('nonlinear_singular_jacobian', 'The algebraic Jacobian cannot be factored.')
            except (ArithmeticError, ValueError) as error:
                fail('nonlinear_nonfinite', str(error))
            if not np.all(np.isfinite(correction)):
                fail('nonlinear_nonfinite', 'The scaled Newton correction is not representable.')
            evidence['stepNorm'] = float(np.linalg.norm(correction, ord=np.inf))
            attainable = resolution(z)
            unresolvable = bool(np.all(np.abs(correction) <= attainable))
            if (evidence['residualNorm'] <= residual_tolerance
                    and (evidence['stepNorm'] <= step_tolerance or unresolvable)):
                return z, {**evidence, 'terminationReason': 'converged'}, float(np.max(attainable))
            if iteration == max_iterations:
                fail('nonlinear_iteration_limit', 'The Newton iteration budget was exhausted without convergence.')
            if unresolvable:
                fail('nonlinear_stagnation', 'Every Newton step component is below the attainable binary64 resolution of its '
                     f'coordinate (at most {float(np.max(attainable)):.3g} scaled) but the scaled residual exceeds its tolerance; the residual tolerance is '
                     'finer than the residual can be resolved at this root.')
            with np.errstate(over='ignore'):
                merit = float(np.dot(r, r))
            if not np.isfinite(merit):
                fail('nonlinear_nonfinite', 'The scaled merit function is not representable.')
            # Start within the declared box even when the full Newton step
            # crosses a boundary. Backtracking alone can exhaust its budget
            # when the admissible interval is much smaller than the step.
            direction = xs * correction
            factor, blocked = 1., None
            for index, delta in enumerate(direction):
                room = bounds[index, 1] - z[index] if delta > 0 else z[index] - bounds[index, 0]
                if abs(delta) > room and .99 * room / abs(delta) < factor:
                    factor, blocked = .99 * room / abs(delta), (index, 'upper' if delta > 0 else 'lower')
            if factor <= 0 or not np.isfinite(factor) or np.array_equal(z + factor * direction, z):
                try:
                    fail('nonlinear_domain', 'The Newton direction cannot advance inside the declared bounds.' + ('' if blocked is None else
                         f' Unknown {blocked[0]+1} of {n} is at its {blocked[1]} bound {bounds[blocked[0], int(blocked[1] == "upper")]:.12g}.'))
                except NonlinearError as error:
                    error.blocked = blocked  # (unknown index, side): the caller knows the quantity and its recorded domains.
                    raise
            last_failure = 'nonlinear_line_search'
            for backtrack in range(max_backtracks):
                trial = z + factor * direction
                if not inside(trial):
                    last_failure = 'nonlinear_domain'
                else:
                    try:
                        candidate = evaluate(trial)
                    except NonlinearError as error:
                        if error.code != 'nonlinear_nonfinite':
                            raise
                        last_failure = error.code
                    else:
                        last_failure = 'nonlinear_line_search'
                        if float(np.dot(candidate, candidate)) <= (1 - 2e-4 * factor) * merit:
                            # An iterate is admitted only where the Jacobian is also
                            # evaluable; a domain error there rejects this trial like
                            # a residual-domain error (RT-11).
                            try:
                                cached = (trial, jacobian(trial))
                            except (ArithmeticError, ValueError):
                                last_failure = 'nonlinear_nonfinite'
                            else:
                                z, r = trial, candidate
                                break
                evidence['backtracks'] += 1
                factor *= .5
            else:
                if (last_failure == 'nonlinear_line_search' and evidence['residualNorm'] <= residual_tolerance
                        and evidence['stepNorm'] <= roundoff_step(n, evidence['residualNorm'], smallest)):
                    # The residual meets its tolerance and no trial lowers a merit already at round-off.
                    return z, {**evidence, 'terminationReason': 'converged'}, max(float(np.max(attainable)), evidence['stepNorm'])
                fail(last_failure, 'No admissible sufficient-decrease Newton step within the backtracking budget.')
        raise AssertionError('Unreachable Newton termination')

    def certify(z, evidence):
        """Newton-Kantorovich regularity of an accepted iterate at its own round-off (module docstring)."""
        eps = np.finfo(float).eps

        def reject(message, variable=None):
            error = NonlinearError('nonlinear_ill_conditioned', message, **evidence)
            error.variable = variable
            raise error

        def scaled_residual(point):
            if not inside(point):
                return None
            evidence['evaluations'] += 1
            try:
                with np.errstate(over='raise', invalid='raise', divide='raise'):
                    value = np.asarray(residual(point), dtype=float) / rs
            except (ArithmeticError, ValueError):
                return None
            return value if value.shape == (n,) and np.all(np.isfinite(value)) else None

        def scaled_jacobian(point):
            matrix = root_jacobian(point)
            matrix = matrix.toarray() if hasattr(matrix, 'toarray') else np.asarray(matrix, dtype=float)
            matrix = matrix * xs[None, :] / rs[:, None]
            if not np.all(np.isfinite(matrix)):
                raise ValueError('Nonfinite Jacobian.')
            return matrix

        def spectral(change):
            return float(np.max(np.abs(np.linalg.eigvals(np.linalg.solve(j, change)))))

        def relative_change(displacement, segment):
            """Spectral radius of J^-1 (J(z + d) - J(z)), the larger of both directions; None when unevaluable."""
            values = []
            for d in (displacement, -displacement):
                if inside(z + d):
                    try:
                        values.append(spectral(scaled_jacobian(z + d) - j))
                    except (ArithmeticError, ValueError, np.linalg.LinAlgError):
                        pass
            if values:
                return max(values)
            # Both directions leave the domain (z is at a vertex of its limits). The change is linear in d at this
            # radius, so it is taken from a base point moved into the domain along the sampled segment, with d
            # halved, and scaled back, while it does not fit.
            for halving in range(12):
                d = displacement / 2**halving
                moving = (segment != 0) & (d != 0)
                if not np.any(moving):
                    break
                reach = float(np.max(np.abs(d[moving] / segment[moving])))
                for multiple in (2, 8, 32):
                    base = z + min(1., multiple * reach) * segment
                    for sign in (1, -1):
                        if inside(base) and inside(base + sign * d):
                            try:
                                values.append(2**halving * spectral(scaled_jacobian(base + sign * d) - scaled_jacobian(base)))
                            except (ArithmeticError, ValueError, np.linalg.LinAlgError):
                                pass
                    if values:
                        return max(values)
            return None

        j = scaled_jacobian(z)
        left, sigma, right = np.linalg.svd(j)
        def amplitudes(rho):
            # Largest displacement along each right singular vector for |r_i| <= rho_i.
            return np.abs(left).T @ rho / sigma
        base = np.abs(scaled_residual(z)) + eps * (1 + np.abs(j) @ (np.abs(z) / xs))
        span = np.maximum(np.cbrt(eps) * np.abs(z), xs * (np.abs(right).T @ amplitudes(base)))
        # The line follows the signs of the weakest direction, in which a multiple root is flat, and its lengths are
        # irregular: with equal ones, a row in the difference of two equal unknowns would be constant along it.
        weakest = right[-1] * np.sign(right[-1][np.argmax(np.abs(right[-1]))])
        span = span * np.where(weakest < 0, -1., 1.) * (1 - .4 * (np.arange(n) * .6180339887 % 1))
        segment, rows = sampled_side(scaled_residual, z, span, bounds, inside, seed)
        if segment is None:
            reject('The evaluation error of the residual cannot be sampled inside the admitted domain, so the regularity of this root is not established.')

        def failure(spread):
            """The reason why the root is not certified with this evaluation error, or None."""
            radii = 2 * amplitudes(base + 2 * spread)
            for d in [radii[-1] * right[-1]] + ([right.T @ radii] if n > 1 else []):
                change = relative_change(xs * d, segment)
                variable = int(np.argmax(np.abs(d)))
                if change is None:
                    return (f'The Jacobian cannot be evaluated within the round-off displacement of this root (unknown {variable + 1} of {n}), '
                            'so its regularity is not established.', variable)
                if not change < 1:
                    return (f'The root is not regular at its own round-off: the residual evaluation error (at most {float(np.max(base + 2 * spread)):.3g} scaled) '
                            f'moves unknown {variable + 1} of {n} by up to {float(np.abs(d[variable])):.3g} scaled, and over that displacement the scaled Jacobian '
                            f'(sigma_min={float(sigma[-1]):.3g}) changes by {change:.3g} times what makes it singular. A double root, or two roots that '
                            'binary64 cannot separate, is not excluded.', variable)
            return None

        reason = failure(row_errors(scaled_residual, z, segment, rows, j / xs, base))
        if reason is not None:
            reject(*reason)

    root, evidence, root_floor = iterate(seed)
    certify(root, evidence)
    midpoint = (bounds[:, 0] + bounds[:, 1]) / 2
    probes = [midpoint, bounds[:, 0], bounds[:, 1]]
    for k in range(n):
        for edge in bounds[k]:
            probe = midpoint.copy(); probe[k] = edge; probes.append(probe)
    completed = 0
    for probe in probes:
        if np.array_equal(probe, seed) or not inside(probe):
            continue
        try:
            other, detail, other_floor = iterate(probe)
        except NonlinearError as error:
            # A failed diagnostic probe is neither a root nor a fallback.
            evidence['evaluations'] += error.diagnostic['evaluations']
            continue
        completed += 1
        evidence['evaluations'] += detail['evaluations']
        distance = float(np.linalg.norm((other-root)/xs, ord=np.inf))
        uncertainty = max(100*max(step_tolerance, root_floor, other_floor),
                          10*residual_tolerance*max(evidence['conditionInfinity'], detail['conditionInfinity']))
        if distance > uncertainty:
            raise NonlinearError('nonlinear_multiple_roots', 'Deterministic probes found distinct admissible roots; select an unambiguous domain.', **evidence)
    return root, {**evidence, 'completedProbes': completed,
                  'uniqueness': 'local_root_only; finite probes do not prove global uniqueness'}
