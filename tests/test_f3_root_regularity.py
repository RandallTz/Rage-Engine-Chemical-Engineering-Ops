"""F3-V1: a double root is never published as a regular root, and regular roots are not lost.

Every reference root is prescribed (a, or a and a + gap), so no value comes from the Engine. The accepted
iterate must satisfy the Newton-Kantorovich condition at its own round-off (core/solvers/nonlinear.py).
"""
import sys
import unittest
from pathlib import Path

import numpy as np
from scipy.sparse import csc_matrix

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from core.solvers.nonlinear import NonlinearError, evaluation_error, solve


def attempt(f, d, seed, bounds, xs=(1.,), rs=(1.,), **settings):
    try:
        return solve(lambda z: np.atleast_1d(f(z)), lambda z: np.atleast_2d(d(z)), seed, bounds, xs, rs, **settings)
    except NonlinearError as error:
        return error


def random_cases(count, seed=1):
    rng = np.random.default_rng(seed)
    for _ in range(count):
        a = rng.uniform(.5, 5)
        yield a, a + rng.uniform(-.9, .9)


class DoubleRoots(unittest.TestCase):
    def none_published(self, cases):
        for label, outcome in cases:
            self.assertIsInstance(outcome, NonlinearError, label)
            self.assertIn(outcome.code, ('nonlinear_ill_conditioned', 'nonlinear_singular_jacobian', 'nonlinear_multiple_roots'), label)

    def test_expanded_square(self):
        # 285 of the 1500 cases of this sequence were published before the repair; the first 200 hold tens of them.
        self.none_published(((a, s), attempt(lambda z: z[0]*z[0] - 2*a*z[0] + a*a, lambda z: 2*z[0] - 2*a, [s], [[a-1, a+1]]))
                            for a, s in random_cases(200))

    def test_turning_value_whose_rounding_hides_in_a_constant(self):
        # z (2 a - z) keeps the same last bits near a: only a segment longer than sqrt(eps) exercises them.
        self.none_published(((a, s), attempt(lambda z: z[0]*(2*a - z[0]) - a*a, lambda z: 2*a - 2*z[0], [s], [[a-1, a+1]]))
                            for a, s in random_cases(200, 11))

    def test_si_units_do_not_hide_it(self):
        for unit in (1e-9, 1e-3, 1e6):
            self.none_published(((unit, a, s), attempt(lambda z: z[0]*z[0] - 2*a*unit*z[0] + (a*unit)**2, lambda z: 2*z[0] - 2*a*unit,
                [s*unit], [[(a-1)*unit, (a+1)*unit]], [unit], [unit**2])) for a, s in random_cases(40, 3))

    def test_weaker_linear_row_does_not_hide_it(self):
        # The smallest singular vector belongs to the regular unknown y; the double root is along x.
        self.none_published(((a, s), attempt(lambda z: np.array([z[0]*z[0] - 2*a*z[0] + a*a, 5e-8*(z[1] - 1)]),
            lambda z: np.array([[2*z[0] - 2*a, 0], [0, 5e-8]]), [s, 1.5], [[a-1, a+1], [-3, 3]], [1, 1], [1, 1])) for a, s in random_cases(100, 5))

    def test_rejection_is_located(self):
        errors = [attempt(lambda z: np.array([z[1] - 1, z[0]*z[0] - 2*a*z[0] + a*a]), lambda z: np.array([[0, 1], [2*z[0] - 2*a, 0]]),
                          [s, 1.5], [[a-1, a+1], [-3, 3]], [1, 1], [1, 1]) for a, s in random_cases(100)]
        located = [e for e in errors if 'not regular at its own round-off' in str(e)]
        self.assertTrue(located)
        for error in located:
            self.assertEqual((error.code, error.variable), ('nonlinear_ill_conditioned', 0))
            self.assertIn('unknown 1 of 2', str(error))
            self.assertEqual(error.diagnostic['terminationReason'], 'nonlinear_ill_conditioned')
            self.assertLessEqual(error.diagnostic['residualNorm'], 1e-10)


class RegularRoots(unittest.TestCase):
    def test_close_pairs_above_the_round_off_separation(self):
        for gap in (1e-2, 1e-4, 1e-6, 3e-7):
            for a, _ in random_cases(25, 9):
                outcome = attempt(lambda z: (z[0]-a)*(z[0]-a-gap), lambda z: 2*z[0] - 2*a - gap, [a-.3], [[a-1, a+gap/2]])
                self.assertNotIsInstance(outcome, NonlinearError, (gap, a, str(outcome)))
                self.assertLess(abs(outcome[0][0] - a), 1e-3*gap)

    def test_badly_scaled_regular_systems(self):
        rng = np.random.default_rng(4)
        for _ in range(40):
            n = int(rng.integers(1, 6))
            unit, row = 10**rng.uniform(-6, 6, n), 10**rng.uniform(-4, 4, n)
            xs, rs = unit*10**rng.uniform(-3, 3, n), row*10**rng.uniform(-2, 2, n)
            matrix, root = np.eye(n)*3 + rng.uniform(-.3, .3, (n, n)), rng.uniform(.5, 2, n)
            constant = matrix @ root**2 + root
            args = (lambda z: row*(matrix @ (z/unit)**2 + z/unit - constant),
                    lambda z: row[:, None]*(matrix*(2*z/unit)[None, :] + np.eye(n))/unit[None, :],
                    1.05*root*unit, np.c_[.1*unit, 4*unit], xs, rs)
            outcome = attempt(*args)
            if isinstance(outcome, NonlinearError):
                # Only the earlier gates, which depend on the declared scales, or a second real root may reject.
                self.assertNotIn('round-off', str(outcome))
            else:
                np.testing.assert_allclose(outcome[0], root*unit, rtol=1e-6)

    def test_linear_and_exponential_rows(self):
        root, _ = attempt(lambda z: 1e-7*(z[0]-2), lambda z: 1e-7, [1.], [[0, 3]])
        self.assertAlmostEqual(root[0], 2, delta=1e-8)
        energy = 9e4/8.314; reference = np.exp(-energy/350)
        root, _ = attempt(lambda z: np.exp(-energy/z[0]) - reference, lambda z: np.exp(-energy/z[0])*energy/z[0]**2,
                          [357.], [[200, 1200]], [300.], [reference])
        self.assertAlmostEqual(root[0], 350, delta=1e-7)

    def test_root_on_active_bounds(self):
        # The weak direction (1, -1) leaves the box on both sides from the corner (1, 0).
        f = lambda z: np.array([z[0] + z[1] - 1, 1e-3*(z[0] - z[1] - 1) + (z[0]-1)*z[1]])
        d = lambda z: np.array([[1., 1.], [1e-3 + z[1], -1e-3 + z[0] - 1]])
        root, _ = attempt(f, d, [1., 0.], [[0, 1], [0, 1]], [1, 1], [1, 1])
        np.testing.assert_allclose(root, [1, 0], atol=1e-12)

    def test_kink_beside_the_root_is_not_rounding(self):
        # The slope changes from 1 to 21 at a distance inside the sampled segment, on either side of the root 1.
        for distance in (1e-6, 1e-8, 1e-10, -1e-6, -1e-8, -1e-10):
            kink = 1 + distance
            f = lambda z: z[0] - 1 + 20*(max(z[0] - kink, 0.) if distance > 0 else min(z[0] - kink, 0.))
            d = lambda z: 1. + 20.*(z[0] > kink if distance > 0 else z[0] < kink)
            outcome = attempt(f, d, [1.3], [[0, 3]])
            self.assertNotIsInstance(outcome, NonlinearError, (distance, str(outcome)))
            self.assertAlmostEqual(outcome[0][0], 1, delta=1e-12)

    def test_cleaner_branch_beyond_a_double_root_is_not_a_kink(self):
        # The row changes branch at the double root and the far branch rounds less. Published as 3.05000002 by the
        # rule that compared both sides only; the second case couples the row to another unknown.
        def branches(a):
            return (lambda x: x*x - 2*a*x + a*a if x >= a else .01*(x - a)**2,
                    lambda x: 2*x - 2*a if x >= a else .02*(x - a))
        cases = [(3.05, 3.1701843120848405)]
        rng = np.random.default_rng(15)
        for _ in range(60):
            a = float(round(rng.uniform(.5, 5), 2))
            cases.append((a, a + rng.uniform(.1, .9)))
        for a, s in cases:
            f, d = branches(a)
            one = attempt(lambda z: f(z[0]), lambda z: d(z[0]), [s], [[a-1, a+1]])
            two = attempt(lambda z: [f(z[0]), z[1] - z[0]], lambda z: [[d(z[0]), 0], [-1, 1]], [s, s], [[a-1, a+1]]*2, (1., 1.), (1., 1.))
            for outcome in (one, two):
                self.assertIsInstance(outcome, NonlinearError, (a, s))

    def none_published(self, build, cases):
        """No double root a is published, alone or coupled to a second unknown."""
        for a, s, *data in cases:
            f, d = build(a, *data)
            box = [max(a - 1, .1*a), a + 1]
            one = attempt(lambda z: f(z[0]), lambda z: d(z[0]), [s], [box])
            two = attempt(lambda z: [f(z[0]), z[1] - z[0]], lambda z: [[d(z[0]), 0], [-1, 1]], [s, s], [box]*2, (1., 1.), (1., 1.))
            for outcome in (one, two):
                self.assertIsInstance(outcome, NonlinearError, (a, s, *data))

    def test_double_root_whose_terms_are_far_above_the_row_scale(self):
        # The rounding of H shows as one step of the samples, or as none. The first case was published 2.2e-6 off.
        def build(a, H):
            return lambda x: (H + (x - a)**2) - H, lambda x: 2*(x - a)
        rng = np.random.default_rng(6)
        cases = [(0.5238212906514849, 0.8324807711527011, 201971.58782287958)]
        for H in (3e5, 1e6, 1e7, 1e8, 1e10):
            for a in rng.uniform(.5, 5, 15):
                cases.append((a, a + rng.choice([-1, 1])*rng.uniform(.1, .4), H*rng.uniform(.5, 2)))
        self.none_published(build, cases)

    def test_double_root_that_rounds_on_one_side_only(self):
        # The noisy branch lies below or above the root. The first two cases, one of each, were published.
        def build(a, side, kappa, H=None):
            noisy = (lambda x: x*x - 2*a*x + a*a) if H is None else (lambda x: (H + (x - a)**2) - H)
            return (lambda x: noisy(x) if (x - a)*side >= 0 else kappa*(x - a)**2,
                    lambda x: 2*x - 2*a if (x - a)*side >= 0 else 2*kappa*(x - a))
        rng = np.random.default_rng(8)
        cases = [(2.4275961747919124, 1.8810093893054631, -1, .01),
                 (1.4962975346912495, 1.6700948171388, 1, .01, 901559.2574317965)]
        for side in (-1, 1):
            for kappa in (0., .01, .5):
                for a in rng.uniform(.5, 5, 15):
                    cases.append((a, a + side*rng.uniform(.1, .4), side, kappa))
        self.none_published(build, cases)

    def test_double_root_in_the_difference_of_two_equal_unknowns(self):
        # Moving both unknowns together leaves the row constant and hides the rounding of H: 195 of 200 were published.
        rng = np.random.default_rng(21)
        for H in (1e3, 1e5):
            for a in rng.uniform(.5, 5, 20):
                h, u = H*rng.uniform(.5, 2), rng.uniform(.1, .4)*min(a, 1)
                outcome = attempt(lambda z: [(h + (z[0] - z[1])**2) - h, z[0] + z[1] - 2*a],
                                  lambda z: [[2*(z[0] - z[1]), -2*(z[0] - z[1])], [1, 1]],
                                  [a + u, a - .7*u], [[.1*a, a + 1]]*2, (1., 1.), (1., 1.))
                self.assertIsInstance(outcome, NonlinearError, (a, h))

    def test_regular_roots_keep_their_certificate(self):
        # Terms far above the row scale and kinks that almost touch the root, on either side.
        rng = np.random.default_rng(5)
        for a in rng.uniform(.5, 5, 40):
            H = 1e5*rng.uniform(.5, 2)
            outcome = attempt(lambda z: (H + 2*(z[0] - a) + .3*(z[0] - a)**2) - H, lambda z: 2 + .6*(z[0] - a), [a + .2], [[a-.4, a+.4]])
            self.assertNotIsInstance(outcome, NonlinearError, (a, H, str(outcome)))
            distance = rng.choice([-1, 1])*10**rng.uniform(-9, -6)*a
            beyond = lambda x: (x - a - distance)*np.sign(distance) > 0
            outcome = attempt(lambda z: z[0] - a + 4*(z[0] - a - distance)*beyond(z[0]), lambda z: 1. + 4*beyond(z[0]), [a + .02], [[a-.4, a+.4]])
            self.assertNotIsInstance(outcome, NonlinearError, (a, distance, str(outcome)))

    def test_sparse_and_dense_agree(self):
        f = lambda z: np.array([z[0]**2 + z[1] - 6, z[0] - z[1]])
        d = lambda z: np.array([[2*z[0], 1], [1, -1]])
        dense, _ = solve(f, d, [1, 1], [[.1, 4]]*2, [1, 1], [1, 1])
        sparse, _ = solve(f, lambda z: csc_matrix(d(z)), [1, 1], [[.1, 4]]*2, [1, 1], [1, 1], linear_solver='sparse')
        np.testing.assert_allclose(sparse, dense, atol=1e-12)


class RootsOnGuards(unittest.TestCase):
    """The declared domain is a guard inside a wider numerical box, and the root is on its closed limit."""

    def published(self, f, d, seed, bounds, admissible, root):
        n = len(root)
        outcome = attempt(f, d, seed, bounds, np.ones(n), np.ones(n), admissible=admissible)
        self.assertNotIsInstance(outcome, NonlinearError, str(outcome))
        np.testing.assert_allclose(outcome[0], root, atol=1e-10)

    def test_upper_and_lower_limit_of_one_unknown(self):
        self.published(lambda z: z[0]**2 + z[0] - 2, lambda z: 2*z[0] + 1, [.5], [[0, 2]], lambda z: z[0] <= 1, [1.])
        self.published(lambda z: z[0]**2 + z[0] - 2, lambda z: 2*z[0] + 1, [1.5], [[0, 2]], lambda z: z[0] >= 1, [1.])

    def test_vertex_needs_one_direction_per_coordinate(self):
        # x <= 1 and y >= 0 at (1, 0): neither (+, +) nor (-, -) stays inside.
        self.published(lambda z: np.array([z[0]**2 + z[0] - 2, z[1] + z[0] - 1]), lambda z: np.array([[2*z[0] + 1, 0], [1, 1]]),
                       [1., 0.], [[-1, 2]]*2, lambda z: z[0] <= 1 and z[1] >= 0, [1., 0.])

    def test_guards_that_couple_coordinates(self):
        f = lambda z: np.array([z[0]**2 - 3*z[0] + z[1] - .0625, z[1] - 3*z[0]])
        d = lambda z: np.array([[2*z[0] - 3, 1], [-3, 1]])
        self.published(f, d, [.2, .5], [[0, 2]]*2, lambda z: z[0] + z[1] <= 1, [.25, .75])
        # The cone |x| <= 3 y at its vertex (0, 1): x cannot move before y has.
        g = lambda z: np.array([z[0] + (z[1] - 1)**2, z[1] - 1 + z[0]])
        dg = lambda z: np.array([[1, 2*(z[1] - 1)], [1, 1]])
        self.published(g, dg, [0., 1.], [[-1, 2]]*2, lambda z: abs(z[0]) <= .3*(z[1] - 1), [0., 1.])

    def test_multiple_roots_on_a_limit_are_still_rejected(self):
        for power in (2, 3, 4, 5):
            for a, _ in random_cases(25, power):
                f = lambda z: np.array([np.polyval(np.poly([a]*power), z[0]), z[1] - z[0]])
                d = lambda z: np.array([[np.polyval(np.polyder(np.poly([a]*power)), z[0]), 0], [-1, 1]])
                for guard, seed in ((lambda z: z[0] <= a, a - .3), (lambda z: z[0] >= a, a + .3), (lambda z: z[0] + z[1] <= 2*a, a - .3)):
                    outcome = attempt(f, d, [seed, seed], [[a - 1, a + 1]]*2, [1, 1], [1, 1], admissible=guard)
                    self.assertIsInstance(outcome, NonlinearError, (power, a))


class EvaluationError(unittest.TestCase):
    bounds = np.array([[0., 10.]])

    def test_measures_a_known_quantization_and_no_smooth_trend(self):
        grid = 1e-9
        noisy = evaluation_error(lambda z: np.array([np.round(z[0]/grid)*grid]), np.array([3.]), np.array([1.2345678e-5]), self.bounds)[0]
        self.assertTrue(.3*grid < noisy[0] < 1.5*grid)
        smooth = evaluation_error(lambda z: np.array([np.exp(z[0])/20]), np.array([3.]), np.array([1.2345678e-5]), self.bounds)[0]
        self.assertLess(smooth[0], 10*np.finfo(float).eps)

    def test_unsampled_domain_is_reported_not_assumed(self):
        self.assertIsNone(evaluation_error(lambda z: None if z[0] != 3. else np.zeros(1), np.array([3.]), np.array([1e-5]), self.bounds)[0])
        outcome = attempt(lambda z: z[0] - 3, lambda z: 1., [3.], [[0, 10]], admissible=lambda z: z[0] == 3.)
        self.assertEqual(outcome.code, 'nonlinear_ill_conditioned')
        self.assertIn('not established', str(outcome))


class Publication(unittest.TestCase):
    def test_turning_value_of_a_model_is_not_published(self):
        """u = b (4 - b) with target 4 has the double root b = 2; seed 1/2 published b = 2 - 2.5e-8."""
        from test_f3_inverse_specifications import InverseSteadySystem, LoweringError, parameter_case, specification
        messages = []
        for seed in ('1/2', '1', '3/2', '19/10', '5/2', '3', '4'):
            model, name = parameter_case([('u-b*(4-b)', '1')], {'u': ('1', 3, -50, 50, 1)}, {'b': ('1', 1)}, 'fold')
            request = specification(model, [('p', name('u'), 4, '1', 1)], [(name('b'), seed, 0, 5, 1, '1')])
            with self.subTest(seed=seed), self.assertRaises(LoweringError) as caught:
                InverseSteadySystem(model, request).solve()
            messages.append((str(caught.exception), caught.exception.diagnostics[0], name('b')))
        located = [(row, b) for text, row, b in messages if 'round-off' in text]
        self.assertTrue(located)
        for row, b in located:
            self.assertEqual(row['code'], 'nonlinear_ill_conditioned')
            self.assertEqual(row['quantityIds'], [b])


if __name__ == '__main__':
    unittest.main()
