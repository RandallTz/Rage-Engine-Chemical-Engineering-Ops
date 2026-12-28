"""F8b: kinetic reactions in deduced one-phase volumes with the cubic EOS packages, and their chemical-equilibrium limit.

The reference (`eos_reaction_reference.py`) writes Peng-Robinson and PSRK again from the published equations: only parameters are
read from the package. Transalkylation benzene + ethanol = toluene + methanol has ln K near 1, so both directions matter;
2 ethyl acetate = acetone + carbon dioxide + 1-butanol changes the number of moles and involves CO2.
"""

import copy
import json
import os
import sys
import unittest
from unittest import mock

import numpy as np
import sympy as sp

sys.path[:0] = [os.path.abspath(os.path.join(os.path.dirname(__file__), '..')), os.path.dirname(os.path.abspath(__file__))]

import derived_reactor_inputs as inputs                                            # noqa: E402
from core.compilador.assessment import certification                               # noqa: E402
from core.compilador.derived import DerivedSystem, LoweringError, resolve_system   # noqa: E402
from core.compilador.indexed_network import IndexedDerivedSystem                    # noqa: E402
from core.modelo.steady_transform import prepare_steady_transform                  # noqa: E402
from core.reactions import chemical_equilibrium as ce                              # noqa: E402
from core.resultados.formato import ErrorResultados, leer_resultados               # noqa: E402
from core.termodinamica import derivation, derived_bridge as bridge                # noqa: E402
from core.termodinamica.eos_closure import EOSPhase, EOSSystem                     # noqa: E402
from eos_reaction_reference import (FIXED, ISOBARIC, NEGLECTED, ReactingPhase, deduction_premises, energy_premises,
                                    matter_premises)                               # noqa: E402

PR, PSRK = 'peng-robinson-vdw1f', 'psrk-unifac'
SPECIES, NU = ('71-43-2', '64-17-5', '108-88-3', '67-56-1'), np.array([-1.0, -1.0, 1.0, 1.0])
ELEMENTS = {'C': (6, 2, 7, 1), 'H': (6, 6, 8, 4), 'O': (0, 1, 0, 1)}
KETO, NU_KETO = ('141-78-6', '67-64-1', '124-38-9', '71-36-3'), np.array([-2.0, 1.0, 1.0, 1.0])
KIND = {'liquid': 'liquido', 'vapor': 'vapor'}
R = 8.314462618


class Potentials(unittest.TestCase):
    """`derived_bridge.reaction_equilibrium` and `EOSPhase`."""

    def test_potentials_equilibrium_and_heat_against_reference(self):
        n = np.array([1.0, 2.0, 0.5, 0.7])
        for package in (PR, PSRK):
            system = EOSSystem(package, SPECIES)
            for anchor, digits in (('gas', 1e-9), ('liquid', 1e-4)):       # the reference differences its liquid anchor
                for kind, T, P in (('liquid', 400.0, 3e6), ('vapor', 480.0, 8e5)):
                    with self.subTest(package=package, anchor=anchor, kind=kind):
                        reference = ReactingPhase(system.package, kind, anchor)
                        mu = EOSPhase(system, KIND[kind], anchor=anchor).mu(T, P, n)
                        self.assertLess(np.max(abs(mu - reference.mu(T, P, n))), digits)
                        r = bridge.reaction_equilibrium(package, SPECIES, [NU], n, n, T, P, phase=kind, anchor=anchor,
                                                        elements=list(ELEMENTS.values()))
                        self.assertLess(np.max(abs(reference.equilibrium(NU, n, T, P) - r['moles'])), 1e-9)
                        self.assertAlmostEqual(r['affinity_RT'][0], float(NU @ reference.mu(T, P, n)) / (R * T), delta=1e-8)
                        self.assertAlmostEqual(r['lnK'][0], -float(NU @ reference.standard(T)) / (R * T), delta=1e-8)
                        self.assertAlmostEqual(r['dH'][0], float(NU @ reference.enthalpies(T, P, n)), delta=1e-4)
                        self.assertFalse(r['state_certified'])
                        self.assertTrue(r['certificate']['certified'] and r['stability']['stable'])
                        self.assertEqual(r['standard_state'], 'ideal_gas_P0')

    def test_one_reference_for_heat_and_equilibrium(self):
        """-T^2 d(sum nu mu / T)/dT is the reaction enthalpy of the energy balance, and the equilibrium moves with it
        (d ln K_f / dT = Delta_r H / RT^2 along the reaction), for both formation references and a reaction with CO2."""
        cases = [(PR, SPECIES, NU, 'liquid', 400.0, 3e6, anchor) for anchor in ('gas', 'liquid')]
        cases += [(PSRK, SPECIES, NU, 'liquid', 400.0, 3e6, 'liquid'), (PSRK, KETO, NU_KETO, 'vapor', 480.0, 1e6, 'gas')]
        n, h = np.array([1.0, 1.5, 0.5, 0.7]), 2e-2
        for package, species, nu, kind, T, P, anchor in cases:
            with self.subTest(package=package, anchor=anchor):
                phase = EOSPhase(EOSSystem(package, species), KIND[kind], anchor=anchor)
                slope = lambda f: (8 * (f(T + h) - f(T - h)) - f(T + 2 * h) + f(T - 2 * h)) / (12 * h)
                dH = bridge.reaction_enthalpy(package, species, nu, T, P, phase=kind, n=n, anchor=anchor)['dH'][0]
                self.assertAlmostEqual(-T * T * slope(lambda t: float(nu @ phase.mu(t, P, n)) / t), dH, delta=1e-3)
                ideal = float(nu @ (np.array([e.h_ig(T) for e in phase.sistema.ideal]) + phase.Hf))
                self.assertAlmostEqual(-T * T * slope(lambda t: float(nu @ phase.mu_standard(t, P)) / t), ideal, delta=1e-3)

    def test_ideal_gas_limit(self):
        """At low pressure the equilibrium tends to that of the separate ideal-gas phase, with an error of first order in P."""
        for package, species, nu, n0 in ((PR, SPECIES, NU, (1.0, 2.0, 0.1, 0.1)), (PSRK, SPECIES, NU, (1.0, 2.0, 0.1, 0.1)),
                                         (PSRK, KETO, NU_KETO, (1e-3, 1.0, 1.0, 1.0))):
            ideal, errors = ce.IdealGasPhase(species), []
            for P in (1e5, 1e4, 1e3):
                exact = ce.solve_extents(ideal, nu, n0, 480.0, P)['moles']
                r = bridge.reaction_equilibrium(package, species, [nu], n0, n0, 480.0, P, phase='vapor')
                errors.append(np.max(abs(np.array(r['moles']) / exact - 1)))
            with self.subTest(package=package, species=species):
                self.assertLess(errors[2], 1e-3)
                for a, b in zip(errors, errors[1:]):
                    self.assertAlmostEqual(a / b, 10.0, delta=1.0)

    def test_change_of_moles_with_carbon_dioxide(self):
        n0, T, P = np.array([1e-3, 1.0, 1.0, 1.0]), 480.0, 1e6
        A, names = ce.element_matrix(list(KETO))
        r = bridge.reaction_equilibrium(PSRK, KETO, [NU_KETO], n0, n0, T, P, phase='vapor', elements=A)
        reference = ReactingPhase(EOSSystem(PSRK, KETO).package, 'vapor')
        self.assertLess(np.max(abs(reference.equilibrium(NU_KETO, n0, T, P) / r['moles'] - 1)), 1e-8)
        self.assertLess(np.max(abs(A @ (np.array(r['moles']) - n0))), 1e-12)

    def test_zero_amounts_and_rejections(self):
        r = bridge.reaction_equilibrium(PR, SPECIES, [NU], (1, 1, 0, 0), (1, 1, 0, 0), 400.0, 3e6)
        self.assertEqual((r['affinity_RT'], r['state_certified'], r['certificate']['certified']), (None, False, True))

        def rejected(code, *args, **kwargs):
            with self.assertRaises(bridge.DerivedThermoError) as caught:
                bridge.reaction_equilibrium(*args, **kwargs)
            self.assertEqual(caught.exception.code, code)
        one = (1.0,) * 4
        rejected('INVALID_INPUT', PR, SPECIES, [NU], one, one, 400.0, 3e6, anchor=None)
        rejected('UNSUPPORTED_PACKAGE', 'unifac-dortmund-public', SPECIES, [NU], one, one, 350.0, 1e5)
        rejected('OUT_OF_DOMAIN', PR, SPECIES, [NU], one, one, 400.0, 6e7)
        rejected('FORMATION_DATA_MISSING', PSRK, KETO, [NU_KETO], one, one, 480.0, 1e6, phase='vapor', anchor='liquid')
        rejected('ELEMENTS_NOT_CONSERVED', PR, SPECIES, [[-1, 0, 1, 0]], one, one, 400.0, 3e6, elements=list(ELEMENTS.values()))


UNIFORM_SOURCES = ('uniform-generacion', 'uniform-consumo', 'integrate-generacion', 'integrate-consumo')
JACKET = 'Eq(energy_heat_rate__cell(t), jacketConductance*(jacketTemperature - T__cell(t)))'
FURTHER = {'matter.cell.total-definition', *(f'thermodynamics.cell.component-{k}-{i}' for k in ('amount', 'mass') for i in (1, 2, 3, 4))}


def reaction_premises(c):
    """Declared kinetics and stoichiometry that component c's balance uses."""
    return {f'reaction.cell.{name}' for name in (
        f'amount.{c}', f'generation.{c}', f'consumption.{c}', *(f'concentration.{i}' for i in (1, 2, 3, 4)),
        *(f'{kind}.{r}' for r in ('esterification', 'hydrolysis') for kind in ('kinetics', 'element.C', 'element.H', 'element.O')))}


def author(package, kind, anchor, data):
    journal = ('liquid_formation_reference' if anchor == 'liquid' else 'gas_formation_reference',)
    with mock.patch.multiple(inputs, SPECIES=SPECIES, ELEMENTS=ELEMENTS, PACKAGE_ID=package):
        model = inputs.author_reactor(data, journal_extra=journal, policy=dict(inputs.LIQUID_POLICY, tiposPermitidos=[KIND[kind]]))
    model['estudio'].update(muestras=9, rtol=1e-8)
    return model


def isobaric_author(package, kind, anchor, data, species=SPECIES, elements=ELEMENTS):
    """The closed isobaric reactor: component balances with a moving boundary and dH/dt from the local laws, with the
    volume of the package in the concentrations and in the integrated sources (kinetic declaration version 2)."""
    from core.balances import energy_derivation as energy, material_derivation as material
    from core.balances.reaction_equations import declarations
    from core.compilador.derived import source_signature
    from core.mathematics.dimensions import catalog
    from core.modelo.equation_workbench import build
    from core.modelo.operation_journal import replay
    from derived_closure_inputs import T, _datum
    from m1_acceptance import SharedAuthor
    o = inputs.OWNER
    journal = ('liquid_formation_reference' if anchor == 'liquid' else 'gas_formation_reference',)
    with mock.patch.multiple(inputs, SPECIES=species, ELEMENTS=elements, PACKAGE_ID=package):
        model = inputs.reactor_model(data, journal, dict(inputs.LIQUID_POLICY, tiposPermitidos=[KIND[kind]]))
    volume, motores = model['volumenes'][0], model['motores']
    for key, module, actions in (
            ('material', material, ('start', 'integrate', 'total', 'impermeable_remainder', 'uniform_generation', 'uniform_consumption')),
            ('energy', energy, ('start', 'pressure_stress', 'no_kinetic', 'no_viscous_work', 'no_body_work', 'no_volume_source', 'integrate',
                                'reynolds', 'total', 'enthalpy', 'uniform_state', 'uniform_pressure', 'prescribed_pressure'))):
        entry = {'format': f'rage.{key}-derivation', 'version': 1, 'volumes': {}}
        for action in actions:
            entry = module.edit_journal(entry, o, {'kind': action})
        motores[key + 'Derivation'] = entry
    volume['supuestos']['materia'] = material.replay_volume(motores['materialDerivation']['volumes'][o])[-1]
    states = [replay(motores[key + 'Derivation']['volumes'][o], module.fundamental, module.normalize)[-1]
              for key, module in (('energy', energy), ('thermodynamic', derivation))]
    volume['supuestos']['energia'] = {**states[0], **{k: v for k, v in states[1].items() if k != 'closure'}}
    volume['frontera'] = {'tipo': 'presion_prescrita', 'presionId': o + '.pressure'}
    config = motores['kineticReactions']
    config['version'] = 2
    config['volumes'][o].pop('volumeDataId')
    config['volumes'][o]['volumeSource'] = {'kind': 'control_volume'}
    volume['inicial']['cantidades'] = {'base': 'masica', 'datoIds': {
        str(i): _datum(model, f'{o}.mass{i}', n * M, 'kg', 'inicial')
        for i, (n, M) in enumerate(zip(data['n0'], bridge.molar_masses(package, species)), 1)}}

    author = SharedAuthor(model)
    f = lambda name: sp.Function(name + '__' + o)(T)
    row = lambda family, q: next(k for k in author.selected if k.startswith(f'{family}.{o}.') and author.source.nodes[k].equation.lhs == sp.diff(q, T))
    masses, rows, amounts = [sp.Function(f'm__{o}__{i}')(T) for i in (1, 2, 3, 4)], [], []
    for i, m in enumerate(masses, 1):
        key = row('matter', m)
        for source, stem in (('generation', 'g'), ('consumption', 'c')):
            key = author.append('substitute', sources=[key], relation=f'reaction.{o}.{source}.{i}',
                                symbol=author.quantity(sp.Function(f'{stem}__{o}__{i}')(T)))
        rows.append(key)
        amounts.append(author.append('isolate', sources=[f'reaction.{o}.amount.{i}'], symbol=author.quantity(f(f'amount_{i}'))))
    for name, unit in (('jacketConductance', 'W/K'), ('jacketTemperature', 'K')):
        author.append('declare_symbol', family='energy', name=name, unit=unit)
    jacket = author.relation(author.quantity(f('energy_heat_rate')), f"jacketConductance*(jacketTemperature-{author.quantity(f('T'))})",
                             'Jacket heat transfer with a declared overall conductance', 'energy', 'constitutive')
    rows.append(author.substitute(row('energy', f('H')), jacket, f('energy_heat_rate'), 'energy'))
    model, _, _ = author.finish({})

    replayed = build(model)
    quantities = {**catalog(replayed.graph, replayed.units), **replayed.introduced}
    qid = lambda q: next(k for k, v in quantities.items() if v == q)
    bindings = declarations(model, o)[2]
    model['motores']['derivedExecution'] = {
        'format': 'rage.derived-execution', 'version': 1, 'sourceSignature': source_signature(model, replayed), 'timeId': qid(T),
        'states': [{'quantityId': qid(q), 'equationId': k} for q, k in zip((*masses, f('H')), rows)],
        'parameters': {**{qid(q): d for q, d in bindings.items()}, qid(f('P')): o + '.pressure',
                       qid(replayed.introduced['jacketConductance']): _datum(model, 'jacket.UA', data['UA'], 'W/K'),
                       qid(replayed.introduced['jacketTemperature']): _datum(model, 'jacket.T', data['Tj'], 'K')},
        'initialValues': {**{qid(m): f'{o}.mass{i}' for i, m in enumerate(masses, 1)}, qid(f('T')): o + '.temperature'}, 'initialEquations': [],
        'reconstructions': [{'quantityId': qid(q), 'equationId': k} for q, k in (
            *((f(f'n_{i}'), f'thermodynamics.{o}.component-amount-{i}') for i in (1, 2, 3, 4)),
            *((f(f'amount_{i}'), k) for i, k in enumerate(amounts, 1)), (f('m_total'), f'matter.{o}.total-definition'))],
        'checks': [{'equationId': f'matter.{o}.total', 'scaleDataId': _datum(model, 'massScale', 1, 'kg')}]}
    model['estudio'] = {'tipo': 'temporal', 'tiempoId': _datum(model, 'duration', data['tf'], 's', 'estudio'), 'metodoSolicitado': 'rk45',
                        'muestras': 9, 'rtol': 1e-8, 'atol': {'cantidad': 1e-10, 'energia': 1e-4}}
    return model


def reactor(package, kind, anchor):
    """(data, reference, equilibrium): rates in detailed balance with the reference equilibrium at the jacket temperature."""
    liquid = kind == 'liquid'
    data = dict(inputs.REACTOR, n0=(5.0, 5.0, 0.1, 0.1), P=3e6 if liquid else 1e5, T0=390.0 if liquid else 440.0,
                Tj=400.0 if liquid else 450.0, UA=5.0, E=5e4, tf=1500.0)
    data['Tref'] = data['Tj']
    reference, n0 = ReactingPhase(EOSSystem(package, SPECIES).package, kind, anchor), np.array(data['n0'])
    data['V'] = float(reference.volume(data['T0'], data['P'], n0))
    data['kf'] = 5e-3 * data['V'] / n0[0]
    end = reference.equilibrium(NU, n0, data['Tj'], data['P'])
    data['kr'] = float(data['kf'] * end[0] * end[1] / (end[2] * end[3]))
    data['Er'] = data['E'] - float(NU @ reference.enthalpies(data['Tj'], data['P'], end))
    return data, reference, end


class JacketedReactor:
    """One-phase batch reactor deduced through the shared operations: trajectory, conservation and equilibrium limit."""

    isobaric = False                     # True: dH/dt, V of the package; False: dU/dt at a declared volume and pressure

    def test_trajectory_and_equilibrium_limit(self):
        data, reference, end = reactor(self.package, self.kind, self.anchor)
        model = (isobaric_author if self.isobaric else author)(self.package, self.kind, self.anchor, data)
        system = DerivedSystem(model)
        self.assertEqual(system.closures[0].describe()['mode'], 'single_phase')
        result = resolve_system(system)
        self.assertEqual(result['estado'], 'resuelto')
        values = {row['id']: np.array(row['valores']) for row in result['series']}
        ids = [row['quantityId'] for row in model['motores']['derivedExecution']['states']]
        times = np.array(result['ejes'][0]['valores'])
        states, T_reference = reference.batch(data, times, NU, isobaric=self.isobaric)
        n = np.array([values['campo.' + i] for i in ids[:4]])
        if self.isobaric:                                                       # the states are the component masses
            n = n / np.array(system.closures[0].molar_masses)[:, None]
        T = values[f'closure.{inputs.OWNER}.{system.ids[system.closures[0].T]}']
        self.assertLess(np.max(abs(n - states[:4])), 1e-6)
        self.assertLess(np.max(abs(values['campo.' + ids[4]] - states[4])), 1e-7 * abs(states[4][0]))
        self.assertLess(np.max(abs(T - T_reference)), 1e-4)
        self.assertGreater(n[2][-1], 3.0)                                       # the reaction really advances
        # elements, and the energy inventory of the published states recomputed by the reference potentials
        for row in ELEMENTS.values():
            self.assertLess(np.max(abs(np.array(row) @ (n - n[:, :1]))), 1e-9)
        for k in range(len(times)):
            energy = reference.internal_energy(T[k], data['P'], n[:, k])
            if self.isobaric:
                volume = values[f'closure.{inputs.OWNER}.{system.ids[system.closures[0].V]}'][k]
                self.assertAlmostEqual(volume / reference.volume(T[k], data['P'], n[:, k]), 1.0, delta=1e-9)
                energy += data['P'] * volume
            self.assertAlmostEqual(energy / values['campo.' + ids[4]][k], 1.0, delta=1e-9)
        # approach to the equilibrium of the package at the final state
        row = next(v for v in result['verificaciones'] if v['id'] == 'reactions.equilibrium_limit.' + inputs.OWNER)
        detail = result['procedencia']['reactionEquilibrium'][0]
        exact = reference.equilibrium(NU, np.array(data['n0']), detail['T'], detail['P'])
        self.assertLess(np.max(abs(exact - detail['equilibriumAmounts'])), 1e-8)
        self.assertLess(np.max(abs(exact - end)), 2e-2)
        self.assertLessEqual(row['valor'], row['tolerancia'])
        self.assertAlmostEqual(row['valor'], np.max(abs(n[:, -1] - exact)) / sum(data['n0']), delta=1e-9)
        self.assertLess(abs(detail['affinityRT'][0]), 1e-2)
        self.assertAlmostEqual(detail['reactionEnthalpy'][0], float(NU @ reference.enthalpies(T[-1], data['P'], n[:, -1])), delta=1e-3)
        self.assertEqual((detail['phase'], detail['standardState'], detail['equilibriumPhaseStable']), (self.kind, 'ideal_gas_P0', True))
        self.assertLess(detail['elementResidual'], 1e-10)


class PengRobinsonLiquid(JacketedReactor, unittest.TestCase):
    package, kind, anchor = PR, 'liquid', 'liquid'


class PSRKVapour(JacketedReactor, unittest.TestCase):
    package, kind, anchor, isobaric = PSRK, 'vapor', 'gas', True

    def test_premises_are_exactly_the_declared_ones(self):
        data = reactor(self.package, self.kind, self.anchor)[0]
        rows, further, journals = deduction_premises(isobaric_author(self.package, self.kind, self.anchor, data))
        for c, row in enumerate(rows[:4], 1):
            self.assertEqual(row, matter_premises('cell', c, *UNIFORM_SOURCES) | reaction_premises(c))
        self.assertEqual(rows[4], energy_premises('cell', *ISOBARIC) | {JACKET})
        self.assertEqual(further, FURTHER)
        self.assertEqual(journals, {'material': {'restoImpermeable', 'generacionUniforme', 'consumoUniforme'},
                                    'energy': NEGLECTED | {'entalpia', 'presionPrescrita', 'presionUniforme'},
                                    'thermodynamic': {'monofasico', 'sinCambioFase'}})


class CarbonDioxideVapour(unittest.TestCase):
    """2 ethyl acetate = acetone + CO2 + 1-butanol, isobaric PSRK vapour: a species outside the catalog and a change of moles."""

    def test_trajectory(self):
        reference = ReactingPhase(EOSSystem(PSRK, KETO).package, 'vapor', 'gas')
        data = dict(n0=(3.0, 0.2, 0.3, 0.1), P=1e5, T0=460.0, Tj=475.0, UA=4.0, E=5e4, Tref=470.0, V=1.0, tf=600.0, kf=2e-4,
                    nu=[int(v) for v in NU_KETO], masses=list(bridge.molar_masses(PSRK, KETO)))
        lnK = -float(NU_KETO @ reference.standard(data['Tref'])) / (R * data['Tref'])
        data['kr'] = data['kf'] / (np.exp(lnK) * 1e5 / (R * data['Tref']))
        data['Er'] = data['E'] - float(NU_KETO @ reference.enthalpies(data['Tref'], data['P'], np.ones(4)))
        elements = {'C': (4, 3, 1, 4), 'H': (8, 6, 0, 10), 'O': (2, 1, 2, 1)}
        model = isobaric_author(PSRK, 'vapor', 'gas', data, KETO, elements)
        model['estudio']['muestras'] = 5
        system = DerivedSystem(model)
        result = resolve_system(system)
        self.assertEqual(result['estado'], 'resuelto')
        values = {row['id']: np.array(row['valores']) for row in result['series']}
        ids, closure = [row['quantityId'] for row in model['motores']['derivedExecution']['states']], system.closures[0]
        n = np.array([values['campo.' + i] for i in ids[:4]]) / np.array(closure.molar_masses)[:, None]
        states, T = reference.batch(data, np.array(result['ejes'][0]['valores']), NU_KETO, isobaric=True)
        self.assertLess(np.max(abs(n - states[:4])), 1e-6)
        self.assertLess(np.max(abs(values[f'closure.{inputs.OWNER}.{system.ids[closure.T]}'] - T)), 1e-4)
        self.assertGreater(n[2][-1], 1.0)
        for row in elements.values():
            self.assertLess(np.max(abs(np.array(row) @ (n - n[:, :1]))), 1e-9)


class DeclaredVolume(unittest.TestCase):
    """A volume datum beside the pressure: refused for a vapour, measured for a liquid, refused where no row can show it."""

    def rejected(self, call, code):
        with self.assertRaises(LoweringError) as caught:
            call()
        diagnostic = caught.exception.diagnostics[0]
        self.assertEqual((diagnostic['code'], diagnostic['dataIds']), (code, ['reactingVolume']))
        self.assertIn('version 2 of the kinetic declaration', diagnostic['message'])
        return diagnostic

    def test_vapour_is_refused_at_compilation(self):
        data = dict(n0=(5.0, 4.0, 0.3, 0.2), P=1e5, T0=435.0, Tj=455.0, UA=4.0, E=5e4, Tref=450.0, V=0.034, tf=800.0, kf=2e-4, kr=8e-5, Er=4.9e4)
        for package in (PR, PSRK):
            model = author(package, 'vapor', 'gas', data)
            self.assertEqual(self.rejected(lambda: DerivedSystem(model), 'vapour_volume_and_pressure')['path'], 'motores.kineticReactions.volumes.cell')
            del model['motores']['derivedExecution']['parameters'][self.volume_quantity(model)]      # the kinetic datum alone
            self.rejected(lambda: DerivedSystem(model), 'vapour_volume_and_pressure')

    @staticmethod
    def volume_quantity(model):
        from core.mathematics.dimensions import catalog
        from core.modelo.equation_workbench import build
        replayed = build(model)
        t = sp.Symbol('t', real=True)
        return next(k for k, v in {**catalog(replayed.graph, replayed.units), **replayed.introduced}.items() if v == sp.Function('V__cell')(t))

    def test_liquid_publishes_the_difference(self):
        data = dict(n0=(5.0, 4.0, 0.3, 0.2), P=3e6, T0=385.0, Tj=405.0, UA=6.0, E=5e4, Tref=400.0, V=8.5e-4, tf=200.0, kf=1e-6, kr=5e-7, Er=4.7e4)
        reference = ReactingPhase(EOSSystem(PR, SPECIES).package, 'liquid', 'liquid')
        for V, passes in ((8.5e-4, True), (1.2e-3, False)):
            model = author(PR, 'liquid', 'liquid', dict(data, V=V))
            model['estudio']['muestras'] = 5
            system = DerivedSystem(model)
            result = resolve_system(system)
            values = {row['id']: np.array(row['valores']) for row in result['series']}
            n = np.array([values['campo.' + row['quantityId']] for row in model['motores']['derivedExecution']['states'][:4]])
            T = values[f'closure.cell.{system.ids[system.closures[0].T]}']
            exact = max(abs(V - reference.volume(t, data['P'], n[:, k])) / V for k, t in enumerate(T))
            row = next(v for v in result['verificaciones'] if v['id'] == 'thermodynamics.declared_volume.cell')
            self.assertAlmostEqual(row['valor'], exact, delta=1e-9)
            self.assertEqual((row['tolerancia'], row['valor'] <= row['tolerancia']), (0.05, passes))
            self.assertEqual(certification(result, {})['status'], 'not_evaluable' if passes else 'failed')

    def test_steady_and_network_routes_refuse_it(self):
        model = author(PR, 'liquid', 'liquid', reactor(PR, 'liquid', 'liquid')[0])
        self.assertIn('steady', self.rejected(lambda: prepare_steady_transform(model), 'declared_volume_route')['message'])
        network = object.__new__(IndexedDerivedSystem)                          # the assembly step alone, with one lowered stage
        network.stages, network.location = [DerivedSystem(model)], 'indexSet'
        self.assertEqual(self.rejected(lambda: network._assemble(None), 'declared_volume_route')['path'], 'indexSet.stages.1')


def flow_reactor():
    """(model, data, reference): the recorded continuous reactor of Demo 0.2 (feed, jacket, outlet momentum, version 2 of the
    kinetic declaration) as a Peng-Robinson liquid. Package, species and data change; the recorded operations are replayed."""
    from core.compilador.derived import source_signature
    from core.modelo.equation_workbench import build
    from core.modelo.operation_journal import replay
    from demo02_cstr import DEMO, frozen_model
    data = dict(DEMO, P=3e6, PF=3e6, Pout=3e6, TF=390.0, T0=398.0, Tj=400.0, Tref=400.0, n0=(6.0, 6.0, 6.0, 6.0), kf=2e-7)
    reference = ReactingPhase(EOSSystem(PR, SPECIES).package, 'liquid', 'liquid')
    end = reference.equilibrium(NU, np.array(data['n0']), data['Tj'], data['P'])
    data['kr'] = float(data['kf'] * end[0] * end[1] / (end[2] * end[3]))
    data['Er'] = data['E'] - float(NU @ reference.enthalpies(data['Tj'], data['P'], end))
    model, owner, M = frozen_model(), inputs.OWNER, bridge.molar_masses(PR, SPECIES)
    volume = model['volumenes'][0]
    for component, cas in zip(model['componentes'], SPECIES):
        component.update(nombre=cas, identidadQuimica={'cas': cas})
    model['termodinamica']['paquetes'][0]['modelo']['id'] = PR
    journal = {'format': derivation.FORMAT, 'version': 1, 'volumes': {}}
    journal = derivation.edit_journal(journal, owner, {'kind': 'start'})
    journal = derivation.edit_journal(journal, owner, {'kind': 'select_closure'}, derivation.expected_closure(model, volume))
    journal = derivation.edit_journal(journal, owner, {'kind': 'liquid_formation_reference'})
    model['motores']['thermodynamicDerivation']['volumes'][owner] = journal['volumes'][owner]
    state = replay(journal['volumes'][owner], derivation.fundamental, derivation.normalize)[-1]
    volume['supuestos']['energia'].pop('soloLiquido')
    volume['supuestos']['energia'].update({k: v for k, v in state.items() if k != 'closure'})
    model['motores']['kineticReactions']['volumes'][owner]['elements'] = {
        e: {str(i): v for i, v in enumerate(row, 1)} for e, row in ELEMENTS.items()}
    values = {'activation': data['E'], 'reverseActivation': data['Er'], 'forwardRate': data['kf'], 'reverseRate': data['kr'],
              'rateTemperature': data['Tref'], 'cell.pressure': data['P'], 'cell.temperature': data['T0'], 'feed.P': data['PF'],
              'feed.T': data['TF'], 'solve.Pout': data['Pout'], 'jacket.T': data['Tj'], 'jacket.UA': data['UA']}
    for i, (n, m) in enumerate(zip(data['n0'], M), 1):
        values.update({f'molarMass{i}': m, f'{owner}.mass' + ('' if i == 1 else str(i)): n * m, f'initial{i}': n})
    for key, value in values.items():
        model['datos'][key]['declaracion']['texto'] = repr(float(value))
    model['motores']['derivedExecution']['sourceSignature'] = source_signature(model, build(model))
    return model, data, reference


class FlowReactors(unittest.TestCase):
    """The steady and network routes with a kinetic volume of a cubic EOS package."""

    def test_steady_reactor_and_train_against_reference(self):
        from core.compilador.indexed_steady import IndexedSteadySystem
        from core.compilador.indexed_publication import dynamic_result, steady_result
        from core.compilador.steady import SteadySystem, read_result
        from demo02_cstr import train_model
        model, data, reference = flow_reactor()
        M = np.array(bridge.molar_masses(PR, SPECIES))
        rows = reference.steady_train(data, 2, NU, M)
        solved = SteadySystem(prepare_steady_transform(model)['model']).solve()
        read_result(solved)
        ids = [row['quantityId'] for row in model['motores']['derivedExecution']['states'][:4]]
        values = {row['id']: row['valores'] for row in solved['series']}
        n = np.array([values['steady.' + i] for i in ids]) / M
        self.assertLess(np.max(abs(n / rows[0][0] - 1)), 1e-6)
        limit = [v for v in solved['verificaciones'] if v['id'] == 'reactions.equilibrium_limit.cell']
        exact = reference.equilibrium(NU, n, rows[0][1], data['P'])
        self.assertAlmostEqual(limit[0]['valor'], np.max(abs(n - exact)) / n.sum(), delta=1e-7)

        model['datos']['solve.tf']['declaracion']['texto'] = '50'
        model['estudio']['muestras'] = 3
        train = IndexedDerivedSystem(train_model(model, 2))
        steady = IndexedSteadySystem(train_model(model, 2), dynamic=train)
        root, _ = steady.solve()
        self.assertEqual(steady_result(steady)['estado'], 'resuelto')
        for j, (expected, _) in enumerate(rows):
            stage = root[sum(s.size for s in train.stages[:j]):][:4] / M
            self.assertLess(np.max(abs(stage / expected - 1)), 1e-6)
        transient = dynamic_result(train)
        self.assertEqual(transient['estado'], 'resuelto')
        self.assertEqual(sum('reactions.equilibrium_limit.' in v['id'] for v in transient['verificaciones']), 2)


class UnavailableLimit(unittest.TestCase):
    def test_trajectory_survives_a_limit_that_cannot_be_evaluated(self):
        data = dict(n0=(5.0, 0.0, 0.0, 0.2), P=1e5, T0=435.0, Tj=455.0, UA=4.0, E=5e4, Tref=450.0, V=1.0, tf=50.0, kf=2e-4, kr=8e-5, Er=4.9e4)
        result = resolve_system(DerivedSystem(isobaric_author(PSRK, 'vapor', 'gas', data)))
        self.assertEqual((result['estado'], len(result['ejes'][0]['valores'])), ('resuelto', 9))
        index, row = next((k, v) for k, v in enumerate(result['verificaciones']) if v['id'] == 'reactions.equilibrium_limit.cell')
        self.assertIsNone(row['valor'])
        self.assertIn('Not available', row['descripcion'])
        self.assertEqual(result['procedencia']['reactionEquilibrium'][0]['unavailable']['code'], 'reaction_limit_no_interior')
        result = json.loads(json.dumps(result))
        leer_resultados(result)
        verdict = certification(result, {})
        self.assertEqual(verdict['status'], 'not_evaluable')                    # it neither passes nor fails
        result['verificaciones'][index]['id'] = 'thermodynamics.closure.cell'   # a check without a value is not a valid result
        with self.assertRaises(ErrorResultados):
            leer_resultados(result)


class Admission(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = reactor(PR, 'liquid', 'liquid')[0]
        cls.model = author(PR, 'liquid', 'liquid', cls.data)

    def code(self, model):
        with self.assertRaises(LoweringError) as caught:
            DerivedSystem(model)
        return caught.exception.diagnostics[0]['code']

    def test_recorded_journal_admits_the_combination(self):
        self.assertTrue(derivation.validate_model_journal(copy.deepcopy(self.model)))

    def test_premises_are_exactly_the_declared_ones(self):
        """The balances are deduced by recorded operations; the rate laws enter as declared constitutive relations."""
        rows, further, journals = deduction_premises(self.model)
        for c, row in enumerate(rows[:4], 1):
            self.assertEqual(row, matter_premises('cell', c, 'fixed', 'fixed-volume', *UNIFORM_SOURCES) | reaction_premises(c))
        self.assertEqual(rows[4], energy_premises('cell', *FIXED) | {JACKET})
        self.assertEqual(further, FURTHER)
        self.assertEqual(journals, {'material': {'fija', 'restoImpermeable', 'generacionUniforme', 'consumoUniforme'}, 'energy': NEGLECTED,
                                    'thermodynamic': {'monofasico', 'sinCambioFase'}})

    def test_two_phase_policy_is_rejected_before_the_integration(self):
        policy = {'cantidad': 'sin_restriccion', 'cambioInterno': 'permitido', 'evaluacion': 'equilibrio_estable'}
        with mock.patch.multiple(inputs, SPECIES=SPECIES, ELEMENTS=ELEMENTS, PACKAGE_ID=PR):
            model = inputs.author_reactor(self.data, journal_extra=('liquid_formation_reference',), policy=policy)
        self.assertEqual(self.code(model), 'unsupported_reaction_phase')

    def test_formation_reference_is_required(self):
        with mock.patch.multiple(inputs, SPECIES=SPECIES, ELEMENTS=ELEMENTS, PACKAGE_ID=PR):
            model = inputs.author_reactor(self.data, journal_extra=())
        self.assertEqual(self.code(model), 'formation_reference_required')


if __name__ == '__main__':
    unittest.main()
