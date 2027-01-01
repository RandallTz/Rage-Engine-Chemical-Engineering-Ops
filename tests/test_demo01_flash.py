"""Demo 0.1 flash drum fixture (frontend/testing/demo01/flashDrum.ts).

The frozen fixture must equal a fresh authoring through the shared tools and solve through derived execution
in agreement with an independent DOP853 integration that calls core.mezclas directly (no bridge, no graph):
states, temperature, level and the located vapour-appearance event.
"""
import unittest
import unittest.mock

import numpy as np

from demo01_flash import DEMO, FIXTURE, author_demo_flash, frozen_model, publication
from derived_closure_inputs import OWNER, reference_drum
from core.compilador.derived import DerivedSystem, LoweringError, resolve_system


class DemoFlashDrum(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = frozen_model()
        cls.system = DerivedSystem(cls.model)
        cls.result = resolve_system(cls.system)
        cls.times = np.array(cls.result['ejes'][0]['valores'])
        cls.reference, cls.reference_T = reference_drum(cls.times, DEMO)
        cls.values = {row['id']: np.array(row['valores']) for row in cls.result['series']}

    def _closure(self, quantity):
        return self.values['closure.' + OWNER + '.' + self.system.ids[quantity]]

    def test_fixture_is_the_shared_authoring(self):
        self.assertEqual(FIXTURE.read_text(encoding='utf-8'), publication(author_demo_flash()))

    def test_states_temperature_and_level_against_direct_package_integration(self):
        from core import mezclas
        self.assertEqual(self.result['estado'], 'resuelto')
        package = mezclas.Sistema('unifac-dortmund-public', ['64-17-5', '7732-18-5'])
        M = np.asarray(package.M)
        level = []
        for y in self.reference.y.T:
            state = package.equilibrio_PH(DEMO['P'], y[2], np.asarray(y[:2]) / M)
            level.append(sum(f.n * f.v for f in state.fases if f.tipo != 'vapor') / DEMO['area'])
        execution = self.model['motores']['derivedExecution']
        ids = [row['quantityId'] for row in execution['states']]
        for index in range(2):
            self.assertLess(np.max(abs(self.values['campo.' + ids[index]] - self.reference.y[index])), 2e-6)
        self.assertLess(np.max(abs(self.values['campo.' + ids[2]] - self.reference.y[2])) / abs(self.reference.y[2][0]), 1e-8)
        T = self._closure(self.system.closures[0].T)
        self.assertLess(np.max(abs(T - self.reference_T)), 2e-5)
        level_id = next(row['quantityId'] for row in execution['reconstructions']
                        if str(self.system._quantity(row['quantityId'])) == 'level(t)')
        self.assertLess(np.max(abs(self.values['observable.' + level_id] - np.asarray(level))), 1e-7)
        # Subcooled start, two-phase steady state near the mixture bubble point at 1 atm, rising level.
        self.assertAlmostEqual(T[0], DEMO['T0'], delta=1e-8)
        self.assertAlmostEqual(T[-1], 362.54, delta=0.05)
        self.assertGreater(level[-1], level[0])
        checks = {row['id']: row for row in self.result['verificaciones']}
        self.assertLessEqual(checks['thermodynamics.closure.' + OWNER]['valor'], checks['thermodynamics.closure.' + OWNER]['tolerancia'])
        self.assertLess(checks['conservation.matter.' + OWNER + '.total']['valor'], 1e-9)

    def test_vapour_appears_once_at_the_independent_bubble_point(self):
        from core import mezclas
        events = [e for e in self.result['eventos'] if e['codigo'] == 'aparicion_fase']
        self.assertEqual(len(events), 1)
        self.assertIn('vapor-1', events[0]['descripcion'])
        package = mezclas.Sistema('unifac-dortmund-public', ['64-17-5', '7732-18-5'])
        M = np.asarray(package.M)

        def vapour(index):
            y = self.reference.y[:, index]
            return any(f.tipo == 'vapor' and f.n > 0 for f in package.equilibrio_PH(DEMO['P'], y[2], np.asarray(y[:2]) / M).fases)
        first = next(i for i in range(len(self.times)) if vapour(i))
        self.assertLess(self.times[first - 1], events[0]['valor'])
        self.assertLessEqual(events[0]['valor'], self.times[first])
        # RD-3: the output grid brackets only to 37.5 s; refine the reference to 0.05 s inside that interval.
        fine = np.linspace(self.times[first - 1], self.times[first], 751)
        refined, _ = reference_drum(np.concatenate([[0.0], fine]), DEMO)
        crossing = next(i for i in range(1, refined.y.shape[1]) if any(
            f.tipo == 'vapor' and f.n > 0 for f in package.equilibrio_PH(DEMO['P'], refined.y[2, i], refined.y[:2, i] / M).fases))
        self.assertGreater(crossing, 1)
        self.assertLess(abs(events[0]['valor'] - refined.t[crossing]), 0.5)
        closure = self.system.closures[0]
        present = self._closure(closure.output_map[next(i for i, (_, key) in enumerate(closure.output_map) if key == ('present', 'V'))][0])
        self.assertEqual((present[0], present[-1]), (0., 1.))
        # The vent draws a vapour richer in ethanol than the liquid it leaves.
        vapour_x = self._closure(closure.output_map[next(i for i, (_, key) in enumerate(closure.output_map) if key == ('x', 'V', 0))][0])
        liquid_x = self._closure(closure.output_map[next(i for i, (_, key) in enumerate(closure.output_map) if key == ('x', 'L', 0))][0])
        self.assertGreater(vapour_x[-1], 5 * liquid_x[-1])


    def test_a_vapour_the_package_returns_in_two_pieces_is_one_vapour(self):
        """Reviews V1 and V1a: a phase the package returns in pieces must change nothing the volume publishes.

        Two vapour phases were admitted without a word and the publication kept only the last of them, so an
        amount of the volume was lost. Two vapours that really differ are refused, as two liquids are.
        """
        import dataclasses

        from core import mezclas
        from core.termodinamica import derived_bridge as bridge
        closure = self.system.closures[0]
        masses = np.asarray(mezclas.Sistema('unifac-dortmund-public', ['64-17-5', '7732-18-5']).M)
        amounts = list(np.asarray(self.reference.y[:2, -1])/masses)
        energy = float(self.reference.y[2, -1])
        whole, values = closure._equilibrium(amounts, energy, DEMO['P'], 'initialization')
        self.assertIn('V', values['phases'])
        state = closure.seed
        vapour = next(p for p in state.phases if p.kind == 'vapor')

        def split(pieces):
            def stub(*arguments, **named):
                return dataclasses.replace(state, phases=tuple(p for p in state.phases if p.kind != 'vapor') + pieces)
            return stub

        def pieces_of(*shares):
            return tuple(dataclasses.replace(vapour, id='vapor-%d' % (i+1), amount=share*vapour.amount, beta=share*vapour.beta)
                         for i, share in enumerate(shares))

        def through(pieces):
            closure.cache.clear(); closure.seed = None
            with unittest.mock.patch.object(bridge, 'close_state', split(pieces)):
                return closure._equilibrium(amounts, energy, DEMO['P'], 'initialization')

        halves = pieces_of(0.5, 0.5)
        row, _ = through(halves)
        self.assertEqual(list(row), list(whole))     # two equal halves add back to the bit of the whole amount
        uneven = pieces_of(0.08, 0.92)
        pieces, split_values = through(uneven)
        # Uneven pieces add back to the same amount up to the rounding of the addition itself (0.08a + 0.92a
        # is not the bit pattern of a), and to nothing else.
        self.assertTrue(np.allclose(pieces, whole, rtol=1e-15, atol=0))

        # Review V1a: adding the amounts where the closure reads them is not enough. The phase set is the ids
        # of the state's own phases, and the policy, the event signature and the event functions of the
        # package all read it, so the pieces must be joined in the state itself.
        self.assertEqual(split_values['phase_set'], values['phase_set'])
        self.assertEqual(sorted(p.kind for p in split_values['state'].phases), sorted(p.kind for p in state.phases))
        joined = next(p for p in split_values['state'].phases if p.kind == 'vapor')
        self.assertAlmostEqual(joined.amount/vapour.amount, 1., places=14)
        self.assertAlmostEqual(joined.beta/vapour.beta, 1., places=14)
        self.assertIsNone(closure.admits(split_values['phase_set']))
        policy, signature = closure.policy, closure.initial_signature
        try:    # a volume that forbids an internal phase change keeps its initial set through the pieces
            closure.policy = {**policy, 'cantidad': 'sin_restriccion', 'cambioInterno': 'prohibido'}
            closure.initial_signature = values['phase_set']
            self.assertIsNone(closure.admits(split_values['phase_set']))
            closure.policy = {**policy, 'cantidad': 'monofasico'}
            self.assertIn('single phase', closure.admits(('vapor-1', 'vapor-2')))    # the guard itself still speaks
        finally:
            closure.policy, closure.initial_signature = policy, signature
        events = lambda state: {row['phase']: row['value'] for row in bridge.phase_indicators(state, None)['event_functions']}
        ours, theirs = events(split_values['state']), events(values['state'])
        self.assertEqual(sorted(ours), sorted(theirs))
        for phase, value in theirs.items():
            if value is None:
                self.assertIsNone(ours[phase])
            else:
                self.assertAlmostEqual(ours[phase], value, places=12)
        self.assertAlmostEqual(ours['vapor-1'],          # the whole fraction, not a piece's
                               values['phases']['V']['amount']/sum(amounts), places=9)

        other = dataclasses.replace(uneven[1], x=tuple(reversed(uneven[1].x)), h=uneven[1].h*1.5)
        closure.cache.clear(); closure.seed = None
        with unittest.mock.patch.object(bridge, 'close_state', split((uneven[0], other))):
            with self.assertRaises(LoweringError) as caught:
                closure._equilibrium(amounts, energy, DEMO['P'], 'initialization')
        self.assertEqual(caught.exception.diagnostics[0]['code'], 'unsupported_phase_set')
        closure.cache.clear(); closure.seed = None


if __name__ == '__main__':
    unittest.main()
