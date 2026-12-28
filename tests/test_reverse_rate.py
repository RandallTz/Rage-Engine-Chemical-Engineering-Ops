"""Reverse rate constant and activation energy derived from the package equilibrium (review RD-1).

References that do not use the operation: the frozen Demo 0.1 data, the Gibbs minimiser, and finite
differences of the package potentials. The long-time run goes through the unchanged derived execution.
"""
import copy
import json
import math
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import sympy as sp

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.balances import reverse_rate_equations as deduction
from core.balances.reverse_rate_equations import ReverseRateError, deduce, evaluate
from core.modelo import ErrorModelo, leer_modelo_comun, reverse_rates
from core.reactions import reverse_rate as admission

ROOT = Path(__file__).resolve().parents[1]
DERIVE = {'kind': 'derive', 'volumeId': 'cell', 'forward': 'esterification', 'reverse': 'hydrolysis', 'pressureDataId': 'cell.pressure'}
UNDO, REDO = {'kind': 'undo', 'volumeId': 'cell'}, {'kind': 'redo', 'volumeId': 'cell'}


def demo():
    text = (ROOT/'frontend/testing/demo01/batchReactor.ts').read_text(encoding='utf-8')
    return json.loads(text[text.index(' = ')+3:text.rindex(';')])


def blank():
    """The Demo 0.1 forward data with placeholder reverse data."""
    model = demo()
    model['datos']['reverseRate']['declaracion']['texto'] = '1e-9'
    model['datos']['reverseActivation']['declaracion']['texto'] = '1000'
    return leer_modelo_comun(model)


def text(model, key): return model['datos'][key]['declaracion']['texto']
def reactions(model): return model['motores']['kineticReactions']['volumes']['cell']['reactions']


class Refusals(unittest.TestCase):
    """Located cases in which a constant reverse rate would not describe the equilibrium."""

    @classmethod
    def setUpClass(cls): cls.source = blank()

    def refuse(self, code, mutate):
        model = copy.deepcopy(self.source); mutate(model); before = copy.deepcopy(model)
        with self.assertRaises(ReverseRateError) as caught: reverse_rates.edit(model, DERIVE)
        self.assertEqual(caught.exception.code, code, str(caught.exception))
        self.assertEqual(caught.exception.diagnostics[0]['code'], code)
        self.assertEqual(model, before, 'A refused operation changes nothing.')

    def test_reaction_conditions(self):
        self.refuse('orders_not_mass_action', lambda m: reactions(m)[1].update(orders={'3': 1, '4': 2}))
        self.refuse('orders_not_mass_action', lambda m: reactions(m)[0].update(orders={'1': 1}))
        self.refuse('not_the_reverse', lambda m: reactions(m)[1].update(stoichiometry={'1': '2', '2': '2', '3': '-2', '4': '-2'}))
        self.refuse('coupled_reactions', lambda m: reactions(m).append({**copy.deepcopy(reactions(m)[0]), 'id': 'third'}))
        self.refuse('arrhenius_required', lambda m: reactions(m)[1].pop('arrhenius'))
        self.refuse('reaction_missing', lambda m: reactions(m).pop())
        self.refuse('kinetics_missing', lambda m: m['motores'].pop('kineticReactions'))
        self.refuse('zero_forward_rate', lambda m: m['datos']['forwardRate']['declaracion'].update(texto='0'))

    def test_reference_temperature_and_shared_data(self):
        def other(m):
            m['datos']['otherT'] = copy.deepcopy(m['datos']['rateTemperature']); m['datos']['otherT']['declaracion']['texto'] = '330'
            reactions(m)[1]['arrhenius']['temperatureDataId'] = 'otherT'
        self.refuse('reference_temperatures_differ', other)
        self.refuse('shared_datum', lambda m: reactions(m)[1]['arrhenius'].update(energyDataId='activation'))
        self.refuse('shared_datum', lambda m: reactions(m)[1].update(rateConstantDataId='forwardRate'))

    def test_volume_and_package_conditions(self):
        self.refuse('open_volume', lambda m: m['corrientes'].append({'id': 'feed', 'desde': None, 'hasta': 'cell'}))
        journal = lambda m: m['motores']['thermodynamicDerivation']['volumes']['cell']
        self.refuse('formation_reference_required', lambda m: journal(m)['operations'].pop())
        self.refuse('package_required', lambda m: m['motores'].pop('thermodynamicDerivation'))

        def closure(field, value):
            def change(m):
                for op in journal(m)['operations']:
                    if op['changes'].get('closure'): op['changes']['closure']['policy'][field] = value
                    op['changes'].pop('soloLiquido', None)
                journal(m)['operations'] = [op for op in journal(m)['operations'] if op['changes']]
            return change
        self.refuse('phase_not_liquid', closure('tiposPermitidos', ['vapor']))
        self.refuse('unsupported_package', lambda m: m['termodinamica']['paquetes'][0]['modelo'].update(id='peng-robinson-vdw1f'))
        self.refuse('package_evaluation_failed', lambda m: m['datos']['rateTemperature']['declaracion'].update(texto='500'))
        self.refuse('invalid_input', lambda m: m['datos']['cell.pressure']['declaracion'].update(texto='0'))

    def test_unstable_equilibrium_phase(self):
        from core.reactions.chemical_equilibrium import PackagePhase
        state = {'stable': False, 'vapour_assessed': False, 'min_tm': -0.1, 'trial_phase': 'L', 'trial_composition': None}
        with mock.patch.object(PackagePhase, 'stability', return_value=state):
            self.refuse('equilibrium_phase_unstable', lambda m: None)


class Deduction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = blank(); cls.graph, cls.units, cls.results = deduce(cls.model, 'cell', 'esterification', 'hydrolysis')

    def test_results_descend_from_the_declared_laws_and_premises(self):
        def ancestry(key, seen):
            if key not in seen:
                seen.add(key)
                for parent in self.graph.nodes[key].inputs: ancestry(parent, seen)
            return seen
        prefix = 'reaction.cell.reverse-rate.hydrolysis.'
        for key in (self.results['rateConstantId'], self.results['energyId']):
            roots = ancestry(key, set())
            self.assertLessEqual({'reaction.cell.kinetics.esterification', 'reaction.cell.kinetics.hydrolysis', prefix+'detailed-balance'}, roots)
            self.assertEqual(self.graph.nodes[key].rule, 'isolate'); self.assertTrue(self.graph.nodes[key].dependent)
        self.assertLessEqual({prefix+'chemical-equilibrium', prefix+'reaction-enthalpy', prefix+'gibbs-helmholtz.1'}, ancestry(self.results['energyId'], set()))
        s = self.results['symbols']
        self.assertEqual(sp.simplify(self.graph.nodes[self.results['rateConstantId']].equation.rhs-s['kf']/s['Kc']), 0)
        self.assertEqual(sp.simplify(self.graph.nodes[self.results['energyId']].equation.rhs-(s['Ef']-s['dH'])), 0)

    def test_every_row_is_dimensionally_consistent(self):
        from core.mathematics.dimensions import dimension
        from core.modelo.equation_workbench import _known_unit
        for key, node in self.graph.nodes.items():
            if 'reverse-rate' not in key: continue
            left, right = (dimension(side, self.units, _known_unit) for side in (node.equation.lhs, node.equation.rhs))
            if left is not None and right is not None: self.assertEqual(left, right, key)

    def test_algebra_itself_rejects_other_orders(self):
        model = copy.deepcopy(self.model); reactions(model)[1]['orders'] = {'3': 2}
        nu = {'1': sp.Integer(-1), '2': sp.Integer(-1), '3': sp.Integer(1), '4': sp.Integer(1)}
        with mock.patch.object(deduction, 'check_pair', return_value=nu), self.assertRaises(ReverseRateError) as caught:
            deduce(model, 'cell', 'esterification', 'hydrolysis')
        self.assertIn('do not cancel', str(caught.exception))

    def test_common_order_cancels(self):
        # Water catalyses both directions: the order difference is still the stoichiometry.
        model = copy.deepcopy(self.model)
        reactions(model)[0]['orders'] = {'1': 1, '2': 1, '4': 1}; reactions(model)[1]['orders'] = {'3': 1, '4': 2}
        for key in ('forwardRate', 'reverseRate'): model['datos'][key]['declaracion']['unidad'] = '(mol/m3)^-2/s'
        graph, units, results = deduce(model, 'cell', 'esterification', 'hydrolysis')
        self.assertEqual(units[results['symbols']['kr']], '(mol/m3)^-2/s')
        self.assertAlmostEqual(evaluate(graph, results, {'kf': 6.0, 'Ef': 10.0, 'Kc': 3.0, 'dH': 4.0})['kr'], 2.0, delta=1e-14)

    def test_rows_hold_literally_at_the_fixed_composition(self):
        # Reviewer finding F2: x* is a constant of the rows, and the Gibbs-Helmholtz derivative is taken there.
        prefix = 'reaction.cell.reverse-rate.hydrolysis.'
        for c in '1234':
            scale, law = self.graph.nodes[prefix+'scale-potential.'+c].equation, self.graph.nodes[prefix+'gibbs-helmholtz.'+c]
            fraction = next(q for q in scale.rhs.free_symbols if str(q).startswith('reference_equilibrium_fraction'))
            self.assertFalse(fraction.has(sp.Function)); self.assertIn('fixed composition', ' '.join(law.assumptions))
            closed = self.graph.nodes[prefix+'scale-slope-closed.'+c]
            self.assertEqual(closed.rule, 'substitution'); self.assertTrue(closed.dependent)
        for name in ('detailed-balance', 'slope-evaluated', 'chemical-equilibrium', 'equilibrium-quotient'):
            self.assertIn('frozen', ' '.join(self.graph.nodes[prefix+name].assumptions).lower(), name)


def mole_change():
    """3 acetone = benzene + 3 methanol: admitted species with sum(nu) = +1. An algebra case, not a chemical claim."""
    model = blank(); m = model['motores']
    model['componentes'] = [{**c, 'identidadQuimica': {'cas': cas}} for c, cas in zip(model['componentes'], ('67-64-1', '71-43-2', '67-56-1'))]
    volume = model['volumenes'][0]; volume['componenteIds'] = [1, 2, 3]; volume['inicial']['cantidades']['datoIds'].pop('4')
    entry = m['kineticReactions']['volumes']['cell']; entry['molarMassDataIds'].pop('4')
    entry['elements'] = {'C': {'1': 3, '2': 6, '3': 1}, 'H': {'1': 6, '2': 6, '3': 4}, 'O': {'1': 1, '2': 0, '3': 1}}
    entry['reactions'][0].update(stoichiometry={'1': '-3', '2': '1', '3': '3'}, orders={'1': 3})
    entry['reactions'][1].update(stoichiometry={'1': '3', '2': '-1', '3': '-3'}, orders={'2': 1, '3': 3})
    for key, value, unit in (('molarMass1', '0.05807914', None), ('molarMass2', '0.07811184', None), ('molarMass3', '0.03204186', None), ('rateTemperature', '310', None),
                             ('initial2', '0', None), ('forwardRate', '1e-9', '(mol/m3)^-2/s'), ('reverseRate', '1', '(mol/m3)^-3/s')):
        model['datos'][key]['declaracion'].update(texto=value, **({'unidad': unit} if unit else {}))
    for name in ('derivedExecution', 'equationWorkbench'): m.pop(name, None)
    return leer_modelo_comun(model)


class ChangingMoleNumber(unittest.TestCase):
    def test_package_equilibrium_with_a_mole_change(self):
        from core import mezclas
        from core.reactions import chemical_equilibrium as ce
        derived = leer_modelo_comun(reverse_rates.edit(mole_change(), DERIVE)); op = reverse_rates.active(derived, 'cell'); values = op['evaluation']
        self.assertEqual((values['KcUnit'], op['after']['rateConstant']['unidad'], op['notes']), ('(mol/m3)^1', '(mol/m3)^-3/s', [reverse_rates.NEGATIVE_ENERGY]))   # Delta_r H exceeds Ef here
        # Reference: Gibbs minimisation, then K_c from the moles and the declared 0.65 L.
        phase = ce.PackagePhase(mezclas.Sistema('unifac-dortmund-public', op['inputs']['species'], solo_liquido=True), 'liquido', anchor='liquid')
        nu, A = np.array([-3., 1, 3]), np.array(op['inputs']['elements'], dtype=float)
        n = np.array(ce.minimise_gibbs(phase, [nu], np.array([5., 0, 0]), 310., 101325., A)['moles']); V = 0.65e-3
        reference = float(np.prod((n/V)**nu))
        self.assertAlmostEqual(values['Kc']/reference, 1, delta=1e-6); self.assertAlmostEqual(values['Kc']/1.3957e-13, 1, delta=1e-4)
        kr = float(op['after']['rateConstant']['texto']); self.assertAlmostEqual(kr/7164.8, 1, delta=1e-4)
        self.assertAlmostEqual(kr*(n[1]/V)*(n[2]/V)**3/(1e-9*(n[0]/V)**3), 1, delta=1e-6)   # zero net rate
        self.assertAlmostEqual(float(op['after']['energy']['texto']), 50000-values['reactionEnthalpy'], delta=1e-8)
        self.assertEqual(reverse_rates.status(derived, 'cell', recompute=True), ('current', []))


class RecordedOperation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = blank(); cls.derived = leer_modelo_comun(reverse_rates.edit(cls.source, DERIVE))
        cls.values = reverse_rates.active(cls.derived, 'cell')['evaluation']

    def test_demo_reverse_data_are_reproduced(self):
        frozen = demo()
        self.assertLess(abs(float(text(self.derived, 'reverseRate'))/float(text(frozen, 'reverseRate'))-1), 1e-11)
        self.assertLess(abs(float(text(self.derived, 'reverseActivation'))-float(text(frozen, 'reverseActivation'))), 1e-6)
        changed = {k for k in self.source['datos'] if self.source['datos'][k] != self.derived['datos'][k]}
        self.assertEqual(changed, {'reverseRate', 'reverseActivation'})

    def test_values_against_independent_package_routes(self):
        from core import mezclas
        from core.reactions import chemical_equilibrium as ce
        inputs = reverse_rates.active(self.derived, 'cell')['inputs']
        phase = ce.PackagePhase(mezclas.Sistema('unifac-dortmund-public', inputs['species'], solo_liquido=True), 'liquido', anchor='liquid')
        nu, A, T, P = np.array([-1., -1, 1, 1]), np.array(inputs['elements'], dtype=float), 340.0, 101325.0
        n = np.array(ce.minimise_gibbs(phase, [nu], np.array([5., 5, 0, 0]), T, P, A)['moles'])
        self.assertAlmostEqual(self.values['Kc'], float(np.prod(n**nu)), delta=1e-8)
        self.assertAlmostEqual(self.values['Ka'], self.values['Kgamma']*self.values['Kx'], delta=1e-10)
        # Frozen composition: R T^2 d/dT[-sum nu (mu - R T ln x)/(R T)] is the reaction enthalpy, not the slope along the charge.
        x = n/n.sum(); log_quotient = lambda t: -float(nu @ (phase.mu(t, P, n)-ce.R*t*np.log(x)))/(ce.R*t)
        frozen = ce.R*T*T*(log_quotient(T+.05)-log_quotient(T-.05))/.1
        self.assertAlmostEqual(self.values['reactionEnthalpy'], frozen, delta=1e-2)
        self.assertGreater(abs(self.values['chargeLineEnthalpy']-self.values['reactionEnthalpy']), 5)
        self.assertLess(abs(self.values['chargeLineEnthalpy']-self.values['reactionEnthalpy']), 20)
        # The published Gibbs-Helmholtz rows, evaluated with the package potentials of the fixed mixture x*, give Delta_r H.
        graph, _, _ = deduce(self.derived, 'cell', 'esterification', 'hydrolysis'); enthalpies = []
        for i, c in enumerate('1234'):
            row = graph.nodes['reaction.cell.reverse-rate.hydrolysis.gibbs-helmholtz.'+c].equation.rhs
            slope = next(iter(row.atoms(sp.Derivative))); theta = slope.variables[0]
            at = lambda t: float(phase.mu(t, P, n)[i])
            enthalpies.append(float(row.xreplace({slope: sp.Float((at(T+.05)-at(T-.05))/.1)}).xreplace({slope.expr: sp.Float(at(T)), theta: sp.Float(T)})))
        self.assertAlmostEqual(float(nu @ enthalpies), self.values['reactionEnthalpy'], delta=1e-2)
        # K at Tref is exact; elsewhere the two constants leave a small error that grows with distance.
        kinetic = lambda t: math.log(self.values['Kc'])-self.values['reactionEnthalpy']/ce.R*(1/t-1/T)
        line = lambda t: float(nu @ np.log(np.array(ce.solve_extents(phase, [nu], np.array([5., 5, 0, 0]), t, P, A)['moles'])))
        errors = [abs(kinetic(t)-line(t)) for t in (340., 350., 380.)]
        self.assertLess(errors[0], 1e-10); self.assertGreater(errors[1], 1e-5); self.assertGreater(errors[2], errors[1]); self.assertLess(errors[2], 0.05)

    def test_a_different_charge_gives_a_different_constant(self):
        # RD-2: with activity coefficients, K_x and therefore kr belong to one charge.
        model = copy.deepcopy(self.source); model['datos']['initial1']['declaracion']['texto'] = '10'
        other = reverse_rates.edit(model, DERIVE)
        self.assertAlmostEqual(reverse_rates.active(other, 'cell')['evaluation']['Kx'], 3.417, delta=1e-3)
        self.assertGreater(abs(float(text(other, 'reverseRate'))/float(text(self.derived, 'reverseRate'))-1), 0.05)

    def test_history(self):
        undone = reverse_rates.edit(self.derived, UNDO)
        self.assertEqual(undone['datos'], self.source['datos'])
        self.assertEqual(leer_modelo_comun(reverse_rates.edit(undone, REDO)), self.derived)
        with self.assertRaises(ReverseRateError): reverse_rates.edit(undone, UNDO)
        with self.assertRaises(ReverseRateError): reverse_rates.edit(self.derived, REDO)
        # Changing the forward constant: stale, derived again, and both steps can be undone.
        faster = copy.deepcopy(self.derived); faster['datos']['forwardRate']['declaracion']['texto'] = '2e-7'
        self.assertEqual(reverse_rates.status(faster, 'cell')[0], 'stale')
        again = reverse_rates.edit(faster, DERIVE)
        self.assertEqual((reverse_rates.status(again, 'cell')[0], again['motores']['reverseRates']['volumes']['cell']['cursor']), ('current', 2))
        self.assertAlmostEqual(float(text(again, 'reverseRate'))/float(text(self.derived, 'reverseRate')), 2, delta=1e-12)
        back = reverse_rates.edit(again, UNDO)
        self.assertEqual(text(back, 'reverseRate'), text(self.derived, 'reverseRate'))
        self.assertEqual(reverse_rates.status(back, 'cell')[0], 'stale')
        # So does redo: it refuses instead of overwriting a value typed after the undo.
        typed = copy.deepcopy(undone); typed['datos']['reverseRate']['declaracion']['texto'] = '7e-8'
        with self.assertRaises(ReverseRateError) as caught: reverse_rates.edit(typed, REDO)
        self.assertEqual(caught.exception.code, 'stale_reverse_rate'); self.assertIn('edited by hand', str(caught.exception))
        self.assertEqual(text(typed, 'reverseRate'), '7e-8')
        # A later manual edit is user data; undo keeps it.
        manual = copy.deepcopy(self.derived); manual['datos']['reverseRate']['declaracion']['texto'] = '5e-8'
        kept = reverse_rates.edit(manual, UNDO)
        self.assertEqual((text(kept, 'reverseRate'), text(kept, 'reverseActivation')), ('5e-8', '1000'))

    def test_other_declared_unit(self):
        model = copy.deepcopy(self.source); model['datos']['reverseRate']['declaracion'].update(texto='1', unidad='L/(mol*min)')
        converted = reverse_rates.edit(model, DERIVE)
        self.assertAlmostEqual(float(text(converted, 'reverseRate'))/(float(text(self.derived, 'reverseRate'))*6e4), 1, delta=1e-12)
        self.assertEqual(reverse_rates.status(converted, 'cell', recompute=True), ('current', []))

    def test_stale_records_are_blocked(self):
        reverse_rates.require_current(self.derived, 'cell', 'cell.pressure')
        def tampered(m):
            op = m['motores']['reverseRates']['volumes']['cell']['operations'][0]
            op['evaluation']['reactionEnthalpy'] += 100; lower = repr(float(op['after']['energy']['texto'])-100)
            op['after']['energy']['texto'] = lower; m['datos']['reverseActivation']['declaracion']['texto'] = lower
        cases = [('forward rate constant', lambda m: m['datos']['forwardRate']['declaracion'].update(texto='3e-7')),
                 ('initial charge', lambda m: m['datos']['initial1']['declaracion'].update(texto='6')),
                 ('pressure', lambda m: m['datos']['cell.pressure']['declaracion'].update(texto='200000')),
                 ('reference temperature', lambda m: m['datos']['rateTemperature']['declaracion'].update(texto='345')),
                 ('edited by hand', lambda m: m['datos']['reverseRate']['declaracion'].update(texto='3e-8')),
                 ('installed package', tampered)]
        for message, mutate in cases:
            model = copy.deepcopy(self.derived); mutate(model)
            with self.subTest(message), self.assertRaises(ReverseRateError) as caught: reverse_rates.require_current(model, 'cell')
            self.assertEqual(caught.exception.code, 'stale_reverse_rate'); self.assertIn(message, str(caught.exception))
        with self.assertRaises(ReverseRateError): reverse_rates.require_current(self.derived, 'cell', 'anotherPressure')

    def test_displayed_evidence_is_protected(self):
        evidence = lambda m: m['motores']['reverseRates']['volumes']['cell']['operations'][0]['evaluation']
        def scaled(m): evidence(m).update(equilibriumAmounts=[2*v for v in evidence(m)['equilibriumAmounts']])
        def activity(m): evidence(m).update(Ka=2*evidence(m)['Ka'], Kgamma=2*evidence(m)['Kgamma'])
        for mutate in (lambda m: evidence(m).update(Kx=1.0), lambda m: evidence(m).update(Ka=2.0), activity, scaled, lambda m: evidence(m).update(chargeLineEnthalpy=0.0),
                       lambda m: evidence(m).update(chargeLineEnthalpy=None), lambda m: evidence(m).update(KcUnit='mol'), lambda m: evidence(m).update(vapourAssessed=True),
                       lambda m: evidence(m)['provenance'].update(fingerprint='other'), lambda m: evidence(m).update(affinityResidual=1.0),
                       lambda m: m['motores']['reverseRates']['volumes']['cell']['operations'][0].update(notes=[reverse_rates.NEGATIVE_ENERGY])):
            model = copy.deepcopy(self.derived); mutate(model); model = leer_modelo_comun(model)
            with self.assertRaises(ReverseRateError) as caught: reverse_rates.require_current(model, 'cell')
            self.assertEqual(caught.exception.code, 'stale_reverse_rate')

    def test_degenerate_evidence_is_stale_not_an_error(self):
        """Finding N3: admitted numbers whose quotient or sum leaves double precision."""
        for change in ({'equilibriumAmounts': [1e-320, 1e308, 1., 1.]}, {'equilibriumAmounts': [1e308]*4}, {'Ka': 1e-300, 'Kgamma': 1e300}, {'Ka': 1e300, 'Kgamma': 1e-300}):
            model = copy.deepcopy(self.derived); model['motores']['reverseRates']['volumes']['cell']['operations'][0]['evaluation'].update(change)
            model = leer_modelo_comun(model)
            with self.subTest(change):
                self.assertEqual(reverse_rates.status(model, 'cell')[0], 'stale')
                with self.assertRaises(ReverseRateError) as caught: reverse_rates.require_current(model, 'cell')
                self.assertEqual(caught.exception.code, 'stale_reverse_rate')

    def test_run_charge(self):
        charge = {'1': 5, '2': 5.0, '3': 0, '4': sp.Integer(0)}
        reverse_rates.require_charge(self.derived, 'cell', charge); reverse_rates.require_charge(self.source, 'cell', None)
        for amounts in ({**charge, '1': 10}, {**charge, '4': 1e-6}, {'1': 5, '2': 5, '3': 0}, None):
            with self.assertRaises(ReverseRateError) as caught: reverse_rates.require_charge(self.derived, 'cell', amounts)
            self.assertEqual(caught.exception.code, 'stale_reverse_rate')

    def test_negative_activation_energy_is_noted_not_refused(self):
        model = copy.deepcopy(self.source); model['datos']['activation']['declaracion']['texto'] = '-5000'
        derived = leer_modelo_comun(reverse_rates.edit(model, DERIVE)); op = reverse_rates.active(derived, 'cell')
        self.assertLess(float(op['after']['energy']['texto']), 0); self.assertEqual(op['notes'], [reverse_rates.NEGATIVE_ENERGY])
        self.assertEqual(reverse_rates.active(self.derived, 'cell')['notes'], [])
        reverse_rates.require_current(derived, 'cell')

    def test_worksheet_keeps_laws_and_history_when_the_pair_changes(self):
        from core.modelo.equation_workbench import describe_for_authoring
        report = describe_for_authoring(self.derived)
        self.assertTrue(any('.reverse-rate.' in row['id'] for row in report['equations'])); self.assertEqual(report['findings'], [])
        self.assertEqual({row['family'] for row in report['equations'] if '.reverse-rate.' in row['id']}, {'matter', 'thermodynamics'})
        model = copy.deepcopy(self.derived); reactions(model).pop()
        changed = describe_for_authoring(leer_modelo_comun(model))
        self.assertFalse(any('.reverse-rate.' in row['id'] for row in changed['equations']))
        self.assertTrue(any('reverse-rate derivation no longer matches' in f['message'] for f in changed['findings']))
        self.assertEqual(changed['definition'], self.derived['motores']['equationWorkbench'])
        self.assertTrue(any(row['id'] == 'reaction.cell.kinetics.esterification' for row in changed['equations']))

    def test_strict_reader(self):
        record = lambda m: m['motores']['reverseRates']
        entry = lambda m: record(m)['volumes']['cell']
        for mutate in (lambda m: record(m).update(version=2), lambda m: record(m).update(extra=1), lambda m: entry(m).update(cursor=2), lambda m: entry(m).update(cursor=True),
                       lambda m: entry(m)['operations'][0].update(kind='formula'), lambda m: entry(m)['operations'][0]['evaluation'].update(Kc=-1.0),
                       lambda m: entry(m)['operations'][0]['evaluation'].update(Kx='3'),
                       lambda m: entry(m)['operations'][0]['evaluation'].update(Kx=10**400), lambda m: entry(m)['operations'][0]['after']['energy'].update(texto='1e400'),
                       lambda m: entry(m)['operations'][0]['evaluation'].update(equilibriumAmounts='junk'), lambda m: entry(m)['operations'][0]['evaluation'].update(provenance='junk'),
                       lambda m: entry(m)['operations'][0]['evaluation'].update(KcUnit=7), lambda m: entry(m)['operations'][0]['evaluation'].update(vapourAssessed='yes'),
                       lambda m: entry(m)['operations'][0]['before']['rateConstant'].update(texto='junk'), lambda m: entry(m)['operations'][0].update(title='Other'),
                       lambda m: entry(m)['operations'][0].update(notes=['anything']), lambda m: entry(m)['operations'][0]['after']['energy'].update(dataId='other'),
                       lambda m: record(m)['volumes'].update(missing=entry(m))):
            model = copy.deepcopy(self.derived); mutate(model)
            with self.assertRaises(ErrorModelo) as caught: leer_modelo_comun(model)
            self.assertIn('motores.reverseRates', str(caught.exception))

    def test_number_beyond_double_precision_is_located(self):
        """Finding N2: a JSON integer has no size limit."""
        from fastapi import HTTPException
        from backend.api_modelo import reverse_rate
        model = copy.deepcopy(self.derived); model['motores']['reverseRates']['volumes']['cell']['operations'][0]['evaluation']['Kx'] = 10**400
        with self.assertRaises(HTTPException) as caught: reverse_rate({'modelo': model, 'action': UNDO})
        self.assertEqual(caught.exception.status_code, 422); self.assertIn('Kx', str(caught.exception.detail)); self.assertIn('motores.reverseRates', str(caught.exception.detail))

    def test_http_handler(self):
        from fastapi import HTTPException
        from backend.api_modelo import reverse_rate
        report = reverse_rate({'modelo': self.source, 'action': DERIVE})
        self.assertEqual((report['model'], report['derivation']['state'], len(report['derivation']['results'])), (self.derived, 'current', 2))
        with self.assertRaises(HTTPException) as caught: reverse_rate({'modelo': self.source, 'action': {**DERIVE, 'reverse': 'esterification'}})
        self.assertEqual(caught.exception.detail['diagnostics'][0]['code'], 'reaction_pair')


def equipment_template():
    """The derived closed reactor as recorded equipment: no stream crosses it, and its jacket heat is a port."""
    from core.compilador.derived import source_signature
    model = reverse_rates.edit(blank(), DERIVE)
    model['motores']['derivedExecution']['sourceSignature'] = source_signature(model)
    model['template'] = {
        'format': 'rage.model-template', 'version': 1, 'id': 'batch-reactor', 'templateVersion': '1', 'equipment': True,
        'recipe': {'journals': [k for k in model['motores'] if k in ('materialDerivation', 'energyDerivation', 'thermodynamicDerivation', 'equationWorkbench')]},
        'momentumPremise': {'kind': 'prescribed_flows', 'reason': 'Closed charge: no stream crosses the vessel.'},
        'ports': [{'id': 'jacket', 'volumeId': 'cell', 'direction': 'inlet', 'kind': 'heat', 'boundary': {'type': 'term', 'id': 'calor'},
                   'variables': {'power': {'unitSI': 'W'}}}]}
    return leer_modelo_comun(model)


def two_reactors(template, second, horizon='40000', samples=21, method='bdf'):
    """Two instances of one template in a flowsheet; `second` holds the data values of the second instance."""
    time = template['estudio']['tiempoId']; model = copy.deepcopy(template); model.pop('template')
    datum = model['datos'][time]; datum['declaracion']['texto'] = horizon
    model.update(id='two-reactors', nombre='Two reactors', volumenes=[], corrientes=[], intercambios=[], motores={}, matematico=None, datos={time: datum})
    model['estudio'].update(muestras=samples, metodoSolicitado=method)
    data = {key: {'texto': value, 'unidad': template['datos'][key]['declaracion']['unidad']} for key, value in second.items()}
    model['flowsheet'] = {'format': 'rage.flowsheet', 'version': 1, 'id': 'plant', 'templates': {'batch': template},
                          'instances': [{'id': 'A', 'template': 'batch', 'data': {}}, {'id': 'B', 'template': 'batch', 'data': data}],
                          'connections': [], 'exposures': [{'id': 'heat'+i, 'instance': i, 'port': 'jacket'} for i in 'AB'], 'recycles': []}
    return leer_modelo_comun(model)


class TemplateInstances(unittest.TestCase):
    """Finding N1: renaming evaluated the premise C_1 C_2 != 0 to true, so the instance differed from its own replay."""

    @classmethod
    def setUpClass(cls): cls.template = equipment_template()

    def test_instance_keeps_the_premise_and_the_record(self):
        from core.modelo.equation_workbench import build
        from core.modelo.template_instance import instantiate_template
        response = instantiate_template(self.template); model = response['model']; maps = response['provenance']['identityMap']
        owner = maps['volumes']['cell']
        self.assertNotEqual(owner, 'cell'); self.assertEqual(list(model['motores']['reverseRates']['volumes']), [owner])
        self.assertEqual(reverse_rates.status(model, owner, recompute=True), ('current', []))
        key = maps['equations']['reaction.cell.reverse-rate.hydrolysis.mass-action-quotient']
        premises = [p for p in build(model).graph.nodes[key].predicates if isinstance(p, sp.Ne)]
        self.assertEqual(len(premises), 1); self.assertIn('frozen_state_concentration_1__'+owner, str(premises[0]))

    def test_network_refuses_another_charge_or_forward_rate(self):
        from core.compilador.derived import LoweringError
        from core.compilador.flowsheet_network import prepare
        for data, message in (({'initial1': '10'}, 'initial charge'), ({'forwardRate': '2e-7'}, 'forward rate constant')):
            with self.subTest(message), self.assertRaises(LoweringError) as caught: prepare(two_reactors(self.template, data), 'dynamic')
            self.assertEqual(caught.exception.diagnostics[0]['code'], 'stale_reverse_rate'); self.assertIn(message, str(caught.exception))

    def test_network_run_ends_at_the_package_equilibrium(self):
        """Two instances that start at different temperatures end at the recorded equilibrium amounts of their common charge.

        The bound 1e-6 mol is 1e-7 of the 10 mol charge, the bound of the single-vessel run below."""
        from core.compilador.flowsheet_network import resolve, selection_for
        model = two_reactors(self.template, {'cell.temperature': '330'})
        result = resolve(model, selection_for(model, 'dynamic'))
        self.assertEqual(result['estado'], 'resuelto')
        series = {row['id']: row for row in result['series']}
        expected = reverse_rates.active(self.template, 'cell')['evaluation']['equilibriumAmounts']
        starts = []
        for stage in result['indexedNetwork']['stages']:
            rows = [series[key] for key in stage['seriesIds']]
            amounts = {row['nombre'].split('__')[0]: row['valores'] for row in rows if row['nombre'].startswith('amount_')}
            self.assertEqual(sorted(amounts), [f'amount_{c}' for c in (1, 2, 3, 4)], [row['nombre'] for row in rows])
            for c, value in enumerate(expected, 1): self.assertAlmostEqual(amounts[f'amount_{c}'][-1], value, delta=1e-6)
            starts.append(next(row['valores'][0] for row in rows if row['nombre'].startswith('T__')))
        self.assertAlmostEqual(starts[1], 330, delta=1e-6); self.assertNotAlmostEqual(starts[0], 330, delta=1)


class LongTimeEquilibrium(unittest.TestCase):
    def test_run_ends_at_the_package_equilibrium(self):
        """The jacket holds Tref, where the derived rates are exact, so the only distance left is relaxation and integration.

        Linearised relaxation rate 2 (kf n_A + kr n_E)/V = 8.0e-4 1/s: after 40000 s it leaves e^-32 of the initial distance.
        The bound 1e-7 (relative to 10 mol) is 100 times the requested relative tolerance 1e-9 and 10^4 below the 1e-3 row."""
        from core.compilador.derived import DerivedSystem, LoweringError, resolve_system, source_signature
        source = blank(); model = reverse_rates.edit(source, DERIVE)
        self.assertEqual(source_signature(reverse_rates.edit(model, UNDO)), source['motores']['derivedExecution']['sourceSignature'])
        model['datos']['duration']['declaracion']['texto'] = '40000'; model['estudio'].update(muestras=21, metodoSolicitado='bdf')
        with self.assertRaises(LoweringError) as caught: DerivedSystem(model)
        self.assertEqual(caught.exception.diagnostics[0]['code'], 'stale_formulation')   # the deduction is new source: review it in Solve
        model['motores']['derivedExecution']['sourceSignature'] = source_signature(model)
        edited = copy.deepcopy(model); edited['datos']['forwardRate']['declaracion']['texto'] = '2e-7'
        with self.assertRaises(LoweringError) as caught: DerivedSystem(edited)
        self.assertEqual(caught.exception.diagnostics[0]['code'], 'stale_reverse_rate')
        # Finding F1: the run may select other initial data than the declared charge; it is compared by value.
        rebound = copy.deepcopy(model); initial = rebound['motores']['derivedExecution']['initialValues']
        quantity = next(q for q, key in initial.items() if key == 'initial1')
        for amount, admitted in (('10', False), ('5.0', True)):
            rebound['datos']['newcharge'] = copy.deepcopy(rebound['datos']['initial1']); rebound['datos']['newcharge']['magnitud'] = 'newcharge'
            rebound['datos']['newcharge']['declaracion']['texto'] = amount; initial[quantity] = 'newcharge'
            if admitted: DerivedSystem(rebound); continue
            with self.assertRaises(LoweringError) as caught: DerivedSystem(rebound)
            self.assertEqual(caught.exception.diagnostics[0]['code'], 'stale_reverse_rate'); self.assertIn('10 mol of component 1', str(caught.exception))
        result = resolve_system(DerivedSystem(model))
        self.assertEqual(result['estado'], 'resuelto')
        row = next(r for r in result['verificaciones'] if r['id'] == 'reactions.equilibrium_limit.cell')
        self.assertLess(row['valor'], 1e-7)
        detail = result['procedencia']['reactionEquilibrium'][0]
        self.assertAlmostEqual(detail['T'], 340.0, delta=1e-5)
        self.assertLess(abs(detail['affinityRT'][0]), 1e-6)


if __name__ == '__main__':
    import sys
    if sys.argv[1:] == ['--publish']:
        from core.modelo.equation_workbench import describe_for_authoring
        model = leer_modelo_comun(reverse_rates.edit(blank(), DERIVE))
        print(json.dumps({'source': blank(), 'model': model, 'development': describe_for_authoring(model), 'note': reverse_rates.NEGATIVE_ENERGY}))
    else: unittest.main()
