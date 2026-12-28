"""Declared long-digit data must reach numpy evaluation as floats (post-solve defect).

A declared 0.0007000000000000001 became an exact rational whose integers exceed int64 inside sqrt;
lambdify printed Python ints and numpy rejected the object array. The rounded 0.0007 solved.
"""
import copy
import re
import unittest
from pathlib import Path

import numpy as np
import pytest
import sympy as sp

from core.compilador.steady import SteadySystem
from core.mathematics.numeric_lowering import UnboundQuantity, float_constants
from core.mathematics import numeric_lowering
from core.compilador.derived_graph import LoweringError, lambdify_checked, lambdify_numeric
from test_steady_package_closure import steady_selection


class FloatConstants(unittest.TestCase):
    def test_big_exact_numbers_become_floats_and_small_ones_stay_exact(self):
        x = sp.Symbol('x')
        big = sp.Integer(21991148575128554141592653589793)
        expression = sp.sqrt(big) * x + sp.Rational(1, 3) * x
        lowered = float_constants(expression)
        self.assertFalse(any(abs(n.p) > 2 ** 62 for n in lowered.atoms(sp.Rational)))
        self.assertAlmostEqual(lambdify_numeric([x], expression, modules='numpy')(2.0),
                               float(expression.subs(x, 2)), delta=1e-9 * float(expression.subs(x, 2)))
        with self.assertRaises(TypeError):
            sp.lambdify([x], expression, modules='numpy')(np.float64(2.0))


class LongDigitDatumOnShippedFixture(unittest.TestCase):
    def test_long_digit_pipe_area_agrees_with_rounded_datum(self):
        from derived_momentum_inputs import author_outlet, select_outlet
        author, out = author_outlet()
        dynamic = select_outlet(author, out)
        ids = [row['quantityId'] for row in dynamic['motores']['derivedExecution']['states']]
        seeds = {ids[0]: (8.0, 0.0, 200.0, 10.0, 'kg'), ids[1]: (90.0, 1.0, 2000.0, 100.0, 'kg'),
                 ids[2]: (-1.6e8, -5e9, -1e6, 1e8, 'J'), ids[3]: (0.45, 1e-3, 5.0, 0.1, 'kg/s')}
        base = steady_selection(dynamic, seeds, [(0.01, 'kg/s'), (0.01, 'kg/s'), (1000.0, 'W'), (1e-4, 'kg/s2')])
        roots = {}
        for text in ('0.0007', '0.0007000000000000001'):
            model = copy.deepcopy(base)
            model['datos']['solve.pipeArea']['declaracion']['texto'] = text
            result = SteadySystem(model).solve()
            self.assertEqual(result['estado'], 'resuelto')
            values = {row['id']: row['valores'] for row in result['series']}
            roots[text] = np.array([values['steady.' + q] for q in ids])
        np.testing.assert_allclose(roots['0.0007000000000000001'], roots['0.0007'], rtol=1e-7, atol=1e-9)


if __name__ == '__main__':
    unittest.main()


X = sp.Symbol("x")
PAYLOAD = "v[0]if(ran.append(1)or(1))else(0)"


@pytest.mark.parametrize("make", [lambda name: sp.Symbol(name), lambda name: sp.Function(name)(X),
                                  lambda name: sp.exp(X + sp.Symbol(name)) + sp.Function("exp2")(X)])
@pytest.mark.parametrize("name", [PAYLOAD, "exp", "missing"])
@pytest.mark.parametrize("nest", [lambda e: e, lambda e: [X, [e]], lambda e: sp.Matrix([X, e])])
def test_an_unbound_name_never_reaches_generated_source(make, name, nest):
    """A name of the model document that is not an argument is refused, never written into executed source."""
    with pytest.raises(LoweringError, match="without a value or an equation") as error:
        lambdify_numeric([X], nest(make(name)), "numpy")
    assert error.value.diagnostics[0]["code"] == "unbound_quantity"
    with pytest.raises(UnboundQuantity):
        numeric_lowering.lambdify_checked([X], nest(make(name)), "numpy")


def test_a_sum_index_is_a_plain_name():
    index, odd = sp.Symbol("k"), sp.Symbol("v[ran.append(1)]")
    assert lambdify_checked([X], sp.Sum(X * index, (index, 0, 2)), "math")(2.0) == 6.0
    with pytest.raises(LoweringError):
        lambdify_checked([X], sp.Sum(X * odd, (odd, 0, 2)), "math")


def test_arguments_may_have_any_name():
    t = sp.Symbol("t")
    state, odd = sp.Function(PAYLOAD)(t), sp.Symbol(PAYLOAD)
    assert lambdify_checked([[state], odd], state + 2 * odd, "math")([1.0], 2.0) == 5.0


def test_core_has_one_unchecked_call():
    root = Path(__file__).resolve().parents[1] / "core"
    calls = [p.name for p in sorted(root.rglob("*.py")) for line in p.read_text(encoding="utf-8").splitlines()
             if re.search(r"(?<!`)\b(sp|sympy)\.lambdify\(|import .*\blambdify\b", line)]
    assert calls == ["numeric_lowering.py"]
