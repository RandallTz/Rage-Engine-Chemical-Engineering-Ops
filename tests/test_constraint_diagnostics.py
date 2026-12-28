"""Located diagnostics of incompatible and underdetermined algebraic systems (F6), on neutral polynomials."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np
import sympy as sp

from core.compilador import nonlinear_block, resolver
from core.compilador.constraint_diagnostics import conflicting_rows, null_directions, structural_blocks
from core.compilador.dae import certify_index
from core.compilador.derived import DerivedSystem, resolve_system
from core.compilador.derived_graph import LoweringError
from core.solvers.nonlinear import NonlinearError
from matter_lowering_inputs import matter_case
from test_f3_steady_state import polynomial_case


class SubsetTests(unittest.TestCase):
    def test_structural_blocks_separate_excess_rows_from_free_unknowns(self):
        # Rows 0-2 share unknowns 0 and 1; row 3 alone holds unknowns 2 and 3.
        self.assertEqual(structural_blocks([[0, 1], [0], [1], [2, 3]], 4), (False, [0, 1, 2], [0, 1], [3], [2, 3]))
        self.assertEqual(structural_blocks([[0, 1], [1]], 2), (True, [], [], [], []))

    def test_conflicting_rows_are_minimal(self):
        x, y, z = symbols = sp.symbols('x y z')
        rows = [z - 4, x + y - 3, x * z - 1, x - y - 1, x - 5]
        found = conflicting_rows(rows, symbols)
        self.assertEqual(list(sp.groebner([rows[i] for i in found], *symbols)), [1])
        for removed in found:
            self.assertNotEqual(list(sp.groebner([rows[i] for i in found if i != removed], *symbols)), [1])
        self.assertEqual(conflicting_rows(rows[:2], symbols), [])

    def test_null_directions_name_only_the_members(self):
        a, b, c = symbols = sp.symbols('a b c')
        # a - b appears twice; c is determined.
        rows = sp.Matrix([a - b, 2 * a - 2 * b, c**2 - 1])
        self.assertEqual(null_directions(rows.jacobian(symbols), symbols, (1, 2, 1)), ([0, 1], [0, 1]))


class LocatedRejectionTests(unittest.TestCase):
    def diagnostic(self, code, *case, **options):
        with self.assertRaises(LoweringError) as caught:
            resolver(polynomial_case(*case, **options))
        diagnostic = caught.exception.diagnostics[0]
        self.assertEqual(diagnostic['code'], code)
        return diagnostic

    def rows(self, count, *indices):
        # clock and `count` unknowns are declared before the relations.
        return ['operation.' + str(count + 2 + i) for i in indices]

    def test_inconsistent_rows_are_a_minimal_subset(self):
        three = dict(names=('u', 'v', 'w'), seed=(1, 1, 1), bounds=((.1, 4),) * 3)
        found = self.diagnostic('steady_constraint_conflict', ('w+u-2', 'u-v', 'u-v-1'), **three)
        self.assertEqual(found['equationIds'], self.rows(3, 1, 2))
        self.assertEqual(len(found['quantityIds']), 2)

    def test_structural_mismatch_names_both_sides(self):
        three = dict(names=('u', 'v', 'w'), seed=(1, 1, 1), bounds=((.1, 4),) * 3)
        found = self.diagnostic('steady_structure_mismatch', ('u-1', 'u^2-1', 'u+v+w-3'), **three)
        self.assertEqual(found['equationIds'], self.rows(3, 0, 1))
        self.assertEqual(len(found['quantityIds']), 2)
        self.assertIn('v, w', found['message'])

    def test_duplicate_rows_are_named(self):
        found = self.diagnostic('steady_structure_mismatch', ('u-v', 'u-v'))
        self.assertEqual(found['equationIds'], self.rows(2, 0, 1))

    def test_dependent_rows_name_the_undetermined_unknowns(self):
        three = dict(names=('u', 'v', 'w'), seed=(1, 1, 1), bounds=((.1, 4),) * 3)
        found = self.diagnostic('nonlinear_singular_jacobian', ('u-v', '2*v-2*u', 'w-2'), **three)
        self.assertEqual(found['equationIds'], self.rows(3, 0, 1))
        self.assertIn('u, v', found['message'])
        self.assertIn('missing relation', found['message'])

    def test_isolated_singular_point_is_not_called_underdetermined(self):
        found = self.diagnostic('nonlinear_singular_jacobian', ('u^2-1',), ('u',), (0,), ((-2, 2),))
        self.assertIn('not throughout', found['message'])

    def test_index_certificate_carries_the_dependent_members(self):
        x, u, v = sp.symbols('x u v')
        box = {q: (sp.S.One, sp.Integer(3)) for q in (x, u, v)}
        with self.assertRaises(NonlinearError) as caught:
            certify_index([u - v - x, v - u + x], [u, v], box)
        self.assertEqual(caught.exception.code, 'dae_index_unsupported')
        self.assertEqual(caught.exception.dependent, ([0, 1], [0, 1]))


class RecordedDomainExecutionTests(unittest.TestCase):
    def test_a_positive_domain_never_displaces_the_datum_of_a_typed_positive_quantity(self):
        # The volume is typed positive, bound to a datum and carries a recorded positive domain.
        for version, exact in ((3, 3/(1+.1*3*5)), (4, 3/(1+.1*3*5)), (5, 1.)):  # d(rho)/dt = -k rho^2; k V rho^2 = supply
            with self.subTest(version=version):
                result = resolver(matter_case('decay', solved_sink=version))
                self.assertEqual(result['estado'], 'resuelto')
                density = next(row for row in result['series'] if row['nombre'].startswith('rho_mean'))
                self.assertAlmostEqual(float(np.ravel(density['valores'])[-1])/exact, 1, delta=1e-6)

    def test_a_datum_outside_its_recorded_domain_is_named(self):
        for version, code in ((3, 'nonlinear_domain'), (4, 'nonlinear_domain'), (5, 'steady_constraint_conflict')):
            with self.subTest(version=version):
                model = matter_case('decay', solved_sink=version)
                model['datos']['volume']['declaracion']['texto'] = '-2'
                with self.assertRaises(LoweringError) as caught:
                    resolver(model)
                found = caught.exception.diagnostics[0]
                self.assertEqual(found['code'], code)
                self.assertIn('violates its recorded domain ' + found['equationId'], found['message'])

    def test_reused_roots_never_replace_the_published_evidence(self):
        model = matter_case('decay', solved_sink=3)
        result = resolver(model)
        evidence, times = result['procedencia']['nonlinearDiagnostics'], result['ejes'][0]['valores']
        self.assertEqual(evidence['lastEvaluation']['time'], times[-1])
        system = DerivedSystem(model); solved, before = [], system.algebraic_block.calls  # Compilation solves the initial point.
        original = nonlinear_block.solve
        with patch.object(nonlinear_block, 'solve', side_effect=lambda *a, **k: solved.append(1) or original(*a, **k)):
            result = resolve_system(system)
            evidence = result['procedencia']['nonlinearDiagnostics']
        self.assertEqual(evidence['evaluatedSolves'], len(solved) + before)
        self.assertGreaterEqual(len(solved), len(times))


if __name__ == '__main__':
    unittest.main()
