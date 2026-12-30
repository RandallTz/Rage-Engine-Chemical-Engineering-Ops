"""F5: closed, adiabatic, rigid reaction regions of one Peng-Robinson phase (vapour or liquid) at fixed U and V.

T follows from U(T, V, n) and P = P(T, V, n) from the residual Helmholtz energy that the Model records. The reference maximizes the
entropy S(xi) at fixed U and V in mpmath, from the pressure equation integrated numerically and the published ideal-gas data
(tests/rigid_eos_inputs.py): it uses no chemical potential, affinity or closed form of the engine."""
import copy
import dataclasses
import json
from pathlib import Path

import mpmath as mp
import numpy as np
import pytest
import sympy as sp
from scipy.optimize import brentq

import equilibrium_reaction_liquid_inputs as L
import rigid_eos_inputs as E
from equilibrium_reaction_inputs import author as isothermal_gas
import test_f5_rigid_region as RIGID_IDEAL
from core.compilador.derived import DerivedSystem, resolve_system
from core.compilador.derived_graph import LoweringError, source_signature
from core.compilador.reaction_eos import RecordedPhase, certify_at_volume
from core.compilador.reaction_extent import certify_extent
from core.mathematics.errors import MathematicsError
from core.mathematics.graph import solve_unique
from core.modelo import leer_modelo_comun
from core.reactions import chemical_equilibrium as ce
from core.reactions import helmholtz_bounds as hb
from core.resultados.formato import leer_resultados
from core.termodinamica import derived_bridge as bridge
from core.termodinamica.eos_closure import EOSPhase
from derived_closure_inputs import _datum

LIQUID, LIQUID_NU = ['67-56-1', '108-88-3', '64-17-5', '71-43-2'], [-1, -1, 1, 1]   # methanol + toluene = ethanol + benzene
CASES = {
    # species, nu, feed, phase, volume, feed temperature, T interval, extent box, seed, elements (C, H, O)
    'vapor': (L.RIGID, L.RIGID_NU, (1, 8, 4, 0), 'vapor', .03, 520., (528, 558), (.55, .95), .7, [[0, 7, 1, 3], [2, 8, 4, 6], [1, 0, 1, 1]]),
    'liquido': (LIQUID, LIQUID_NU, (2, 3, 1, 0), 'liquid', 4.99e-4, 350., (348.9, 349.9), (.6, .7), .67, [[1, 7, 2, 6], [4, 8, 6, 6], [1, 0, 1, 0]]),
}
PATH = 'motores.equilibriumReactions.volumes.region'


def _provider(species, kind):
    return EOSPhase(bridge._system(E.PACKAGE, species), kind, anchor='gas')


def _energy(species, feed, volume, temperature):
    return bridge.energy_at_volume(E.PACKAGE, species, feed, volume, temperature, anchor='gas')


def _equilibrium(species, nu, feed, kind, volume, temperature, start, stop):
    """Root of the affinity along U(T, V, n) = U0 in binary64 (a plain bracketed search, for limits and controls)."""
    provider, U = _provider(species, kind), _energy(species, feed, volume, temperature)
    def state(xi):
        n = np.array(feed, float) + np.array(nu) * xi
        T = brentq(lambda t: hb.internal_energy(provider.sistema.full, provider.Hf, t, volume, n)[0] - U, 250, 900, xtol=1e-12, rtol=1e-15)
        return hb.state_at_volume(provider, [nu], T, volume, n)
    xi = brentq(lambda x: state(x)['affinity_RT'][0], start, stop, xtol=1e-14, rtol=1e-15)
    return xi, state(xi)


def _series(result, name):
    return next(s['valores'] for s in result['series'] if s['nombre'] == name)


@pytest.fixture(scope='module', params=CASES)
def case(request):
    species, nu, feed, phase, volume, temperature, T_box, xi_box, seed, elements = CASES[request.param]
    U = _energy(species, feed, volume, temperature)
    model, ids = E.author(species, nu, feed, phase, volume, U, T_box, xi_box, seed)
    model = L.feed_temperature(model, 'region', temperature, (U - 1e6, U + 1e6))
    system = DerivedSystem(copy.deepcopy(model))
    return {'kind': request.param, 'model': model, 'ids': ids, 'system': system, 'result': resolve_system(system), 'U': U,
            'species': species, 'nu': nu, 'feed': feed, 'V': volume, 'Tf': temperature, 'elements': np.array(elements)}


# --- the solution -------------------------------------------------------------------------------------------
def test_the_run_is_the_independent_entropy_maximum(case):
    result = case['result']
    assert result['estado'] == 'resuelto'
    xi, T, P = (_series(result, name)[-1] for name in ('extent(t)', 'T__region(t)', 'P__region(t)'))
    reference = E.entropy_maximum(case['species'], case['nu'], case['feed'], case['V'], case['Tf'], (round(xi, 3), round(T, 1)))
    assert abs(xi - float(reference[0])) < 1e-9
    assert abs(T - float(reference[1])) < 1e-7
    assert abs(P / float(reference[2]) - 1) < 1e-8
    with mp.workdps(30):      # a maximum, not another stationary point
        entropy, top = reference[3], reference[3](reference[0])
        assert all(entropy(reference[0] + d) < top for d in (mp.mpf('-0.2'), mp.mpf('-0.01'), mp.mpf('0.01'), mp.mpf('0.2')))


def test_energy_elements_volume_and_history_hold(case):
    result = case['result']
    n = np.array([_series(result, f'n_{i}__region(t)') for i in range(1, 5)])
    feed = np.array(case['feed'], float)
    assert np.max(np.abs(case['elements'] @ n - (case['elements'] @ feed)[:, None])) < 1e-12
    T, P = _series(result, 'T__region(t)'), _series(result, 'P__region(t)')
    U = _energy(case['species'], n[:, -1], case['V'], T[-1])
    assert abs(U - case['U']) <= 1e-11 * abs(case['U'])
    # Independent pressure equation at the published state: a rigid liquid determines its pressure.
    with mp.workdps(40):
        exact = E.PengRobinson(case['species']).pressure(mp.mpf(T[-1]), mp.mpf(case['V']), [mp.mpf(v) for v in n[:, -1]])
        assert abs(P[-1] / float(exact) - 1) < 1e-11
    ideal = n[:, -1].sum() * float(L.R) * T[-1] / case['V']
    assert abs(P[-1] / ideal - 1) > .1      # far from the ideal gas


def test_the_report_names_the_proof_the_pressure_relation_and_the_provider(case):
    system, result = case['system'], case['result']
    derived = result['procedencia']['compilation']['derivedExecution']
    dae = derived['dae']
    assert '/ C_v)' in dae['determinant'] and dae['determinant'] == 'det((dg/dn|_{T,V}) N + R T^2 (dg/dT|_V)(dg/dT|_V)^T / C_v)'
    lo, hi = dae['pressureBox']
    assert 1e3 <= lo < _series(result, 'P__region(t)')[-1] < hi <= 5e7 and dae['heatCapacityBounds'][0] > 0
    assert 'A_nn positive definite' in dae['proof'] and 'Peng-Robinson' in dae['proof'] and 'P(T, V, n) of the equation of state' in dae['proof']
    assert system.closures[0].describe()['pressureRelationId'] == case['ids']['pressure']
    assert leer_resultados(copy.deepcopy(result)) == result
    Path('.tmp').mkdir(exist_ok=True)
    Path('.tmp/f5-rigid-eos-' + case['kind'] + '-result.json').write_text(json.dumps(result), encoding='utf-8')   # frontend/verificar_equilibrium_reactions.mjs


# --- the recorded deduction -----------------------------------------------------------------------------------
def test_potentials_and_pressure_descend_from_partial_derivatives_of_one_potential(case):
    graph, ids = case['system'].graph, case['ids']
    block = case['system'].algebraic_block
    rules = {k: block.phase._kind(k) for k in graph.nodes}
    def ancestry(key):
        found, pending = set(), [key]
        while pending:
            k = pending.pop()
            if k not in found:
                found.add(k); pending.extend(graph.nodes[k].inputs)
        return found
    for name in ('pressure', 'mu1', 'mu4'):
        members = ancestry(ids[name])
        assert ids['residual'] in members and [rules[k] for k in members].count('state_derivative') == 1
        assert not graph.nodes[ids[name]].equation.has(sp.Derivative)
    assert set(block.phase.rows) >= set(ids.values())


def _again(system):
    block = system.algebraic_block
    mu = [sp.Function(f'mu_{i}__region')(system.time) for i in range(1, 5)]
    amounts = [sp.Function(f'n_{i}__region')(system.time) for i in range(1, 5)]
    return RecordedPhase(system, 'region', block.provider, amounts, mu, PATH)


@pytest.mark.parametrize('name', ['attraction1', 'coVolume2', 'alphaSlope3', 'criticalTemperature4', 'gasConstant', 'standardPressure'])
def test_a_wrong_datum_is_refused_at_a_recorded_row(case, name):
    system = case['system']
    parameter = next(p for q, p in system.parameter_symbols.items() if str(q) == name)
    kept = system.parameter_values[parameter]
    system.parameter_values[parameter] = kept * (1 + sp.Float('1e-9'))
    try:
        with pytest.raises(LoweringError) as caught:
            _again(system)
    finally:
        system.parameter_values[parameter] = kept
    row = caught.value.diagnostics[0]
    assert row['code'] == 'package_relation_mismatch' and row['equationId'].startswith('operation.')


@pytest.mark.parametrize('name', ['mu1', 'pressure'])
def test_a_wrong_row_is_refused_where_it_is_recorded(case, name):
    system, key = case['system'], case['ids'][name]
    node = system.graph.nodes[key]
    system.graph.nodes[key] = dataclasses.replace(node, equation=sp.Eq(node.equation.lhs, -node.equation.rhs, evaluate=False))
    try:
        with pytest.raises(LoweringError) as caught:
            _again(system)
    finally:
        system.graph.nodes[key] = node
    assert caught.value.diagnostics[0]['code'] == 'package_relation_mismatch' and caught.value.diagnostics[0]['equationId'] == key


# (left, right, options): `N` is the total amount; the wrong rows are smooth and have the right units.
FALSE = {
    'U': ('{U}', '{N}*3*gasConstant*{T}', {}), 'H': ('{H}', '{N}*3*gasConstant*{T}', {}),
    'G': ('{G}', '{N}*3*gasConstant*{T}', {}), 'S': ('{S}', '{N}*gasConstant', {}),
    'H, energy family': ('{H}', '{N}*3*gasConstant*{T}', {'family': 'energy'}),
    'constant standard potential': ('{standardPotential1}', 'muRef', {}),
    'constant standard potential, energy family': ('{standardPotential1}', 'muRef', {'family': 'energy', 'kind': 'definition'}),
    'equal standard potentials': ('{standardPotential1}', '{standardPotential2}', {}),
    'entropy per mole': ('{S}/{N}', 'gasConstant', {}),
}
TRUE = {
    'G': ('{G}', '{n_1}*{mu_1}+{n_2}*{mu_2}+{n_3}*{mu_3}+{n_4}*{mu_4}', {}), 'H': ('{H}', '{U}+{P}*{V}', {}),
    'S': ('{S}', '({U}+{P}*{V}-{G})/{T}', {'kind': 'definition'}), 'U': ('{U}', '{G}+{T}*{S}-{P}*{V}', {'family': 'energy'}),
}


def _recorded(model, owner, left, right, family='thermodynamics', kind='constitutive', names=()):
    """The model with one more recorded relation; names: (name, unit, right-hand side) of quantities introduced before it."""
    model, t = copy.deepcopy(model), sp.Symbol('t', real=True)
    a = L._SharedAuthor(model); a.definition = copy.deepcopy(model['motores']['equationWorkbench']); a.refresh()
    if 'muRef' in right:
        a.append('declare_symbol', name='muRef', unit='J/mol')
        model['motores']['derivedExecution']['parameters']['muRef'] = _datum(model, 'muRef', -12345., 'J/mol')
    ids = {n: a.quantity(sp.Function(n + '__' + owner)(t)) for n in ('T', 'V', 'P', 'U', 'S', 'H', 'G', *(q + str(i) for q in ('n_', 'mu_') for i in range(1, 5)))}
    known = {str(q.func): q for q in a.result.introduced.values() if isinstance(q, sp.core.function.AppliedUndef)}
    ids.update({n: a.quantity(known[n]) for n in ('standardPotential1', 'standardPotential2', 'standardPotential3', 'activityCoefficient1') if n in known})
    ids.update({'standardPotential' + str(i): a.quantity(known['pureLiquidPotential' + str(i)]) for i in (1, 2) if 'pureLiquidPotential1' in known})
    ids['N'] = '(' + '+'.join(ids['n_' + str(i)] for i in range(1, 5)) + ')'
    for name, unit, body in names:
        a.append('declare_function', family='thermodynamics', name=name, unit=unit, dependencies=[a.quantity(t)])
        a.relation(name, body.format(**ids), 'A name for a combination of the state', 'thermodynamics', 'definition')
    a.relation(left.format(**ids), right.format(**ids), 'One more relation', family, kind)
    model['motores']['equationWorkbench'] = a.definition
    model['motores']['derivedExecution']['sourceSignature'] = source_signature(model)
    return leer_modelo_comun(model)


def _rigid_models(case):
    """The equation-of-state region and, once, the ideal-gas rigid region of tests/test_f5_rigid_region.py."""
    yield case['model'], 'region'
    if case['kind'] == 'vapor':
        yield RIGID_IDEAL._author(), 'gas'


@pytest.mark.parametrize('name', FALSE)
def test_a_false_relation_for_a_state_function_or_a_standard_potential_is_refused(case, name):
    left, right, options = FALSE[name]
    for model, owner in _rigid_models(case):
        altered = _recorded(model, owner, left, right, **options)
        with pytest.raises(LoweringError) as caught:
            DerivedSystem(altered)
        row = caught.value.diagnostics[0]
        expected = ('unsupported_operation' if '/' in left else
                    'reaction_standard_potential_fixed' if 'standard' in name and owner == 'region' else 'package_relation_mismatch')
        assert row['code'] == expected
        assert row['equationId'] == 'operation.' + str(altered['motores']['equationWorkbench']['cursor'])


@pytest.mark.parametrize('name', TRUE)
def test_a_true_relation_for_a_state_function_is_admitted_in_another_form(case, name):
    left, right, options = TRUE[name]
    for model, owner in _rigid_models(case):
        altered = _recorded(model, owner, left, right, **options)
        key = 'operation.' + str(altered['motores']['equationWorkbench']['cursor'])
        assert key in DerivedSystem(altered).algebraic_block.virtual_rows


FLOW, MOLAR = ('flowWork', 'J', '{P}*{V}'), ('molarEntropy', 'J/(mol*K)', '({U}+{P}*{V}-{G})/({T}*{N})')


@pytest.mark.parametrize('names, left, right, true', [
    ([FLOW], '{H}', '{U}+flowWork', True), ([MOLAR], '{S}', '{N}*molarEntropy', True),
    ([('flowWork', 'J', '2*{P}*{V}')], '{H}', '{U}+flowWork', False), ([('molarEntropy', 'J/(mol*K)', '3*gasConstant')], '{S}', '{N}*molarEntropy', False),
    ([('part', 'J', '{N}*gasConstant*{T}'), ('rest', 'J', '2*part')], '{H}', 'part+rest', False),
])
def test_a_name_of_the_author_is_expanded_in_the_proof(case, names, left, right, true):
    for model, owner in _rigid_models(case):
        altered = _recorded(model, owner, left, right, names=names)
        if true:
            DerivedSystem(altered)
            continue
        with pytest.raises(LoweringError) as caught:
            DerivedSystem(altered)
        row = caught.value.diagnostics[0]
        assert (row['code'], row['equationId']) == ('package_relation_mismatch', 'operation.' + str(altered['motores']['equationWorkbench']['cursor']))


# --- the same proof at fixed H and P -------------------------------------------------------------------------
def _isobaric(kind, **options):
    """The two adiabatic isobaric regions of tests/test_equilibrium_reaction_thermal.py."""
    if kind == 'gas':
        species, nu, feed, P = L.VAPOUR, L.VAPOUR_NU, L.VAPOUR_REFERENCE, 2e4
        H = float(L.gas_enthalpy(species, feed, 360.))
        xi, T = L.coupled_gas_reference(species, nu, feed, H, P, (.99, 400))
        model = L.thermal_author('gas', species, nu, feed, 'unifac-original', 'vapor', 'gas', P, H, (370, 430), (float(xi) - 5e-4, float(xi) + 4e-4),
                                 float(xi), state_width=1e-6, step_tolerance=1e-15, **options)
    else:
        species, nu, feed, P = L.SPECIES, L.NU, (1, 1, 0, 0), 101325.
        H = float(L.liquid_enthalpy(species, feed, 340., P, 'original'))
        xi, T = L.coupled_liquid_reference(species, nu, feed, H, P, 'original', (.63, 350))
        model = L.thermal_author('liquid', species, nu, feed, 'unifac-original', 'liquid', 'liquid', P, H, (330, 370), (float(xi) - .02, float(xi) + .02),
                                 float(xi) + .005, **options)
    return {'model': model, 'owner': kind, 'P': P, 'H': H, 'xi': float(xi), 'T': float(T)}


@pytest.fixture(scope='module', params=['gas', 'liquid'])
def isobaric(request):
    return _isobaric(request.param)


def _peng_robinson(kind):
    species, nu, feed, phase, volume, temperature, T_box, xi_box, seed, _ = CASES[kind]
    return E.author(species, nu, feed, phase, volume, _energy(species, feed, volume, temperature), T_box, xi_box, seed)[0]


REGIONS = {      # model builder, volume
    'isobaric vapour': (lambda: _isobaric('gas')['model'], 'gas'), 'isobaric liquid': (lambda: _isobaric('liquid')['model'], 'liquid'),
    'isobaric vapour with a heat law': (lambda: _isobaric('gas', heat=2., energy_width=20.)['model'], 'gas'),
    'ideal rigid vapour': (RIGID_IDEAL._author, 'gas'), 'ideal gas at T and P': (isothermal_gas, 'gas'), 'liquid at T and P': (L.esterification, 'liquid'),
    'Peng-Robinson vapour': (lambda: _peng_robinson('vapor'), 'region'), 'Peng-Robinson liquid': (lambda: _peng_robinson('liquido'), 'region'),
}


@pytest.mark.parametrize('order', ['before', 'before, selected', 'before, energy family', 'after', 'after, the same relation'])
@pytest.mark.parametrize('region', REGIONS)
def test_a_second_relation_of_a_reacting_potential_is_refused(monkeypatch, region, order):
    """mu_1 = 3 R T recorded before the true relation was the one that the run read and published. With the heat law the
    heater also reads it: Q = W mu_1/(3 R T)."""
    build, owner = REGIONS[region]
    if 'heat' in region and not order.startswith('before'):
        pytest.skip('The heat law reads the first relation.')
    record, t, false, true = L._SharedAuthor.relation, sp.Symbol('t', real=True), [], []

    def relation(self, left, right, reason, *rest, **options):
        q = self.quantity
        mu, wrong = q(sp.Function('mu_1__' + owner)(t)), '3*gasConstant*' + q(sp.Function('T__' + owner)(t))
        add = lambda body: record(self, mu, body, 'A second relation', 'energy' if 'energy' in order else 'thermodynamics', 'constitutive')
        if order.startswith('before') and not false and (left == mu or reason == 'Constant heater power'):
            false.append(add(wrong))
        if 'heat' in region and reason == 'Constant heater power':
            right = f'heaterPower*{mu}/({wrong})'
        key = record(self, left, right, reason, *rest, **options)
        if left == mu and not true:
            true.append(key)
            if order.startswith('after'):
                false.append(add(right if 'same' in order else wrong))
        return key
    monkeypatch.setattr(L._SharedAuthor, 'relation', relation)
    model = copy.deepcopy(build())
    monkeypatch.undo()
    if 'selected' in order:
        a = L._SharedAuthor(model); a.definition = copy.deepcopy(model['motores']['equationWorkbench']); a.refresh()
        model['motores']['derivedExecution']['reconstructions'].append({'quantityId': a.quantity(sp.Function('mu_1__' + owner)(t)), 'equationId': false[0]})
        model['motores']['derivedExecution']['sourceSignature'] = source_signature(model)
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(model)
    row = caught.value.diagnostics[0]
    assert row['code'] == 'reaction_chemical_potential_ambiguous'
    assert false[0] in row['message'] and true[0] in row['message']


@pytest.mark.parametrize('name', [n for n in FALSE if n != 'entropy per mole'])
def test_a_false_relation_is_refused_in_an_isobaric_region(isobaric, name):
    left, right, options = FALSE[name]
    if name == 'equal standard potentials' and isobaric['owner'] == 'gas':
        right = '{standardPotential3}'      # species 2 is inert there and has no recorded standard potential
    altered = _recorded(isobaric['model'], isobaric['owner'], left, right, **options)
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(altered)
    row = caught.value.diagnostics[0]
    assert (row['code'], row['equationId']) == ('package_relation_mismatch', 'operation.' + str(altered['motores']['equationWorkbench']['cursor']))


def test_a_false_activity_coefficient_and_a_false_name_are_refused_in_an_isobaric_region(isobaric):
    rows = [('{H}', '{U}+flowWork', [('flowWork', 'J', '2*{P}*{V}')])] + ([('{activityCoefficient1}', '1', [])] if isobaric['owner'] == 'liquid' else [])
    for left, right, names in rows:
        with pytest.raises(LoweringError) as caught:
            DerivedSystem(_recorded(isobaric['model'], isobaric['owner'], left, right, names=names))
        assert caught.value.diagnostics[0]['code'] == 'package_relation_mismatch'


def test_an_unprovable_relation_is_refused_with_its_cause(isobaric):
    """`undefinedHeat` has no relation, so nothing in the region can compare U with it."""
    model = copy.deepcopy(isobaric['model'])
    a = L._SharedAuthor(model); a.definition = copy.deepcopy(model['motores']['equationWorkbench']); a.refresh()
    a.append('declare_function', family='thermodynamics', name='undefinedHeat', unit='J', dependencies=[a.quantity(sp.Symbol('t', real=True))])
    model['motores']['equationWorkbench'] = a.definition
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(_recorded(model, isobaric['owner'], '{U}', 'undefinedHeat'))
    assert caught.value.diagnostics[0]['code'] == 'package_relation_unsupported'


@pytest.mark.parametrize('name', TRUE)
def test_a_true_relation_is_admitted_in_an_isobaric_region(isobaric, name):
    left, right, options = TRUE[name]
    DerivedSystem(_recorded(isobaric['model'], isobaric['owner'], left, right, **options))
    if name == 'H':
        DerivedSystem(_recorded(isobaric['model'], isobaric['owner'], left, '{U}+flowWork', names=[FLOW]))


def test_a_published_internal_energy_is_that_of_the_phase(isobaric):
    """U = H - P V selected as a reconstruction: the run publishes the proved value; a false row never reaches the run."""
    owner, t = isobaric['owner'], sp.Symbol('t', real=True)
    def published(right):
        model = _recorded(isobaric['model'], owner, '{U}', right)
        a = L._SharedAuthor(copy.deepcopy(model)); a.definition = copy.deepcopy(model['motores']['equationWorkbench']); a.refresh()
        model['motores']['derivedExecution']['reconstructions'].append(
            {'quantityId': a.quantity(sp.Function('U__' + owner)(t)), 'equationId': 'operation.' + str(a.definition['cursor'])})
        model['motores']['derivedExecution']['sourceSignature'] = source_signature(model)
        return resolve_system(DerivedSystem(model))
    result = published('{H}-{P}*{V}')
    assert result['estado'] == 'resuelto'
    n = [float(a) + c * _series(result, 'extent(t)')[-1] for a, c in zip(*((L.VAPOUR_REFERENCE, L.VAPOUR_NU) if owner == 'gas' else ((1, 1, 0, 0), L.NU)))]
    T = _series(result, f'T__{owner}(t)')[-1]
    exact = bridge.phase_caloric('unifac-original', L.VAPOUR if owner == 'gas' else L.SPECIES, T, isobaric['P'], n,
                                 phase='vapor' if owner == 'gas' else 'liquid', anchor='gas' if owner == 'gas' else 'liquid', liquid_only=owner == 'liquid')['U']
    assert abs(_series(result, f'U__{owner}(t)')[-1] / exact - 1) < 1e-9
    with pytest.raises(LoweringError, match='is false for the executed'):
        published('3*{N}*gasConstant*{T}')


def test_a_large_explicit_row_keeps_its_conditions_and_refuses_a_hidden_zero_denominator(case):
    """From 200 operations a substituted relation is not simplified; its denominators must still be checked."""
    if case['kind'] != 'vapor':
        pytest.skip('independent of the phase')
    def substituted(last):
        a = L._SharedAuthor(copy.deepcopy(case['model'])); a.definition = copy.deepcopy(case['model']['motores']['equationWorkbench']); a.refresh()
        for name in ('p1', 'p2', 'p3', 'w1', 'w2', 'w3', 'w4', 'w5', 'w6'):
            a.append('declare_symbol', name=name, unit='1')
        s = lambda name: a.result.introduced[name]
        relation = lambda left, right: a.relation(left, right, 'Test relation', 'thermodynamics', 'definition')
        terms = lambda k: '+'.join(f'{k + i}*p1^{i}*p2' for i in range(2, 26))
        parts = [(name, relation(name, right)) for name, right in (
            ('w1', terms(1)), ('w2', terms(40)), ('w3', terms(90)), ('w5', 'p1+p2'), ('w6', 'p1-p2'))]
        row = relation('p3', f'w1*w2*w3+log(p1)+1/(w5*w6-{last})')
        for name, key in parts:
            row = a.substitute(row, key, s(name), 'thermodynamics')
        use = a.substitute(relation('w4', '2*p3'), row, s('p3'), 'thermodynamics')
        return a.result.graph, row, use
    graph, row, use = substituted('(p1^2-2*p2^2)')
    assert sp.count_ops(graph.nodes[row].equation.rhs) >= 200
    assert any(isinstance(p, sp.Unequality) and p.lhs.has(sp.Symbol) for p in graph.predicates_for(use))
    with pytest.raises(MathematicsError):
        substituted('(p1^2-p2^2)')


def test_the_unsimplified_solution_refuses_a_hidden_zero_and_returns_its_domain():
    x, y, u = sp.symbols('x y u', real=True)
    large = sum(sp.log(x + k) / (x - y + k) for k in range(1, 40))
    solution, conditions = solve_unique(sp.Eq(u, large, evaluate=False), u)
    assert solution == large and {sp.Ne(x - y + k, 0, evaluate=False) for k in range(1, 40)} <= set(conditions)
    with pytest.raises(MathematicsError, match='zero for every state'):
        solve_unique(sp.Eq(u, large + 1 / ((x + y) ** 2 - x ** 2 - 2 * x * y - y ** 2), evaluate=False), u)


def test_a_hidden_zero_is_found_in_a_product_and_never_from_one_sign_only():
    x, y, u = sp.symbols('x y u', real=True)
    large = sum(sp.log(x + k) / (x - y + k) for k in range(1, 40))
    hidden = (sp.sqrt(x) + y) ** 2 - x - 2 * y * sp.sqrt(x) - y ** 2
    with pytest.raises(MathematicsError, match='zero for every state'):
        solve_unique(sp.Eq(u, large + 1 / sp.sqrt(y * hidden, evaluate=False), evaluate=False), u)
    _, conditions = solve_unique(sp.Eq(u, large + 1 / (sp.Abs(x) - x), evaluate=False), u)      # nonzero for x < 0
    assert sp.Ne(sp.Abs(x) - x, 0, evaluate=False) in conditions
    p = sp.Symbol('p', positive=True)
    for small in (p / 10 ** 50, sp.exp(-500) * p, sp.exp(-500) * sp.log(p), sp.sin(sp.Rational(1, 10 ** 50)) * p):      # small, not zero
        solve_unique(sp.Eq(u, large + 1 / small, evaluate=False), u)
    zero = sp.sqrt(2) + sp.sqrt(3) - sp.sqrt(5 + 2 * sp.sqrt(6))
    with pytest.raises(MathematicsError, match='zero for every state'):
        solve_unique(sp.Eq(u, large + 1 / (zero * p), evaluate=False), u)


def test_premises_are_discharged_only_when_they_follow_from_the_domain(case):
    phase = case['system'].algebraic_block.phase
    t = case['system'].time
    q = lambda name: sp.Function(name + '__region')(t)
    B = sum(sp.Symbol('b' + str(i), real=True) * q('n_' + str(i)) for i in range(1, 5))
    data = {sp.Symbol('b' + str(i), real=True): sp.Rational(float(b)) for i, b in enumerate(phase.provider.sistema.full.b, 1)}
    B = B.xreplace(data)
    assert phase.positive_at_volume(sp.Gt(1 - B / q('V'), 0, evaluate=False))
    assert phase.positive_at_volume(sp.Ne(q('V') + (1 - sp.sqrt(2)) * B, 0, evaluate=False))
    assert not phase.positive_at_volume(sp.Gt(1 - 2 * B / q('V'), 0, evaluate=False))
    assert not phase.positive_at_volume(sp.Gt(q('n_1') - q('n_2'), 0, evaluate=False))
    assert not phase.positive_at_volume(sp.Gt(q('T') - 300, 0, evaluate=False))


# --- the certificate -------------------------------------------------------------------------------------------
def _certify(kind, extent, temperature, volume=None):
    species, nu, feed, _, V = CASES[kind][:5]
    volume = V if volume is None else volume
    return certify_at_volume(_provider(species, kind), [nu], [(v, v) for v in feed], [extent], temperature, [volume, volume], phase_id=kind)


def test_leaf_enclosures_contain_the_jacobian_at_random_states():
    """dg/dxi at fixed U and V by central differences along U(T, V, n) = const, inside the certified determinant."""
    species, nu, feed, _, V = CASES['vapor'][:5]
    proof = _certify('vapor', (.55, .95), (528, 558))
    eos = E.PengRobinson(species)
    draw = np.random.default_rng(3)
    with mp.workdps(30):
        for _ in range(3):
            xi, T = mp.mpf(draw.uniform(.55, .95)), mp.mpf(draw.uniform(528, 558))
            amounts = lambda x: [mp.mpf(a) + c * x for a, c in zip(feed, nu)]
            U = eos.energy_entropy(T, mp.mpf(V), amounts(xi))[0]
            def slope(x):      # g = -(1/R) dS/dxi at fixed U and V
                S = lambda y: eos.energy_entropy(eos.temperature(U, mp.mpf(V), amounts(y), T), mp.mpf(V), amounts(y))[1]
                h = mp.mpf('1e-7')
                return -(S(x + h) - S(x - h)) / (2 * h * L.R)
            step = mp.mpf('1e-5')
            J = (slope(xi + step) - slope(xi - step)) / (2 * step)
            assert proof['determinantBounds'][0] < J < proof['determinantBounds'][1]


@pytest.mark.parametrize('kind, extent, temperature, codes', [
    ('liquido', (.6, .7), (300, 400), {'OUT_OF_DOMAIN', 'reaction_index_not_certified'}),   # a rigid liquid heated by 50 K leaves the pressure window
    ('liquido', (.02, 1.98), (348, 351), {'OUT_OF_DOMAIN', 'reaction_index_not_certified'}),
    ('vapor', (.55, .95), (210, 558), {'PHASE_STABILITY_NOT_PROVED', 'MECHANICAL_STABILITY_NOT_PROVED', 'reaction_index_not_certified'}),   # unstable vapour when cold
    ('vapor', (.55, 1.2), (528, 558), {'reaction_amount_not_positive'}),
])
def test_a_box_with_inadmissible_states_is_rejected(kind, extent, temperature, codes):
    with pytest.raises(LoweringError) as caught:
        _certify(kind, extent, temperature)
    assert caught.value.diagnostics[0]['code'] in codes


# --- the ideal-gas limit --------------------------------------------------------------------------------------
def test_the_dilute_limit_is_the_rigid_ideal_gas_case():
    """At 4 and 40 m3 the solution tends to the 50-digit ideal-gas reference of the existing rigid vapour case as 1/V."""
    errors = []
    for volume in (4., 40.):
        U = float(L.gas_internal_energy(L.RIGID, L.RIGID_REFERENCE, L.RIGID_FEED_T))
        xi, T, P = L.coupled_rigid_reference(L.RIGID, L.RIGID_NU, L.RIGID_REFERENCE, U, volume)
        found, state = _equilibrium(L.RIGID, L.RIGID_NU, L.RIGID_REFERENCE, 'vapor', volume, L.RIGID_FEED_T, .01, .99)
        errors.append([abs(found - float(xi)), abs(state['T'] - float(T)), abs(state['P'] / float(P) - 1)])
    assert max(errors[0][0], errors[0][2]) < 1e-2 and errors[0][1] < .5
    assert all(8 < a / b < 12 for a, b in zip(*errors))


def test_the_dilute_certificate_agrees_with_the_ideal_gas_certificate():
    box = [(.68, .69)], (398, 401)
    ideal = ce.PackagePhase(bridge._system('unifac-original', L.RIGID), 'vapor', anchor='gas')
    reference = [(v, v) for v in L.RIGID_REFERENCE]
    old = certify_extent(ideal, [L.RIGID_NU], reference, box[0], box[1], None, phase_id='vapor', standard_state='ideal_gas_P0', thermal=True, volume=[4., 4.])
    new = certify_at_volume(_provider(L.RIGID, 'vapor'), [L.RIGID_NU], reference, box[0], box[1], [4., 4.], phase_id='vapor')
    for key in ('determinantBounds', 'pressureBox', 'heatCapacityBounds'):
        (a, b), (c, d) = old[key], new[key]
        assert max(a, c) < min(b, d) and abs((c + d) / (a + b) - 1) < 1e-2


# --- closure at fixed U and V, and refusals ---------------------------------------------------------------------
@pytest.mark.parametrize('kind', CASES)
def test_closure_inverts_the_energy_and_refuses_other_branches(kind):
    species, nu, feed, phase, V, T = CASES[kind][:6]
    n = np.array(feed, float) + .5 * np.array(nu)
    U = _energy(species, n, V, T)
    out = bridge.phase_at_volume(E.PACKAGE, species, n, V, U, phase=phase, anchor='gas')
    assert abs(out['T'] - T) < 1e-9 and out['single_phase_stable'] and out['residual'] < 1e-12
    assert abs(out['H'] - out['U'] - out['P'] * V) <= 1e-9 * abs(out['H'])
    derivative = (_energy(species, n, V, T + 1e-3) - _energy(species, n, V, T - 1e-3)) / 2e-3
    assert abs(out['Cv'] / derivative - 1) < 1e-7
    refused = lambda **k: pytest.raises(bridge.DerivedThermoError, match=k['match'])
    with refused(match='co-volume'):
        bridge.phase_at_volume(E.PACKAGE, species, n, 1e-5, U, phase=phase, anchor='gas')
    with refused(match='is not the volume|absent|[Pp]ressure|P ='):
        bridge.phase_at_volume(E.PACKAGE, species, n, V, U, phase='liquid' if phase == 'vapor' else 'vapor', anchor='gas')
    with refused(match='Peng-Robinson'):
        bridge.phase_at_volume('psrk-unifac', species, n, V, U, phase=phase, anchor='gas')


def _refusal(model):
    model['motores']['derivedExecution']['sourceSignature'] = source_signature(model)
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(model)
    return caught.value.diagnostics[0]


def test_a_recorded_psrk_region_stays_refused():
    species, nu, feed, phase, volume, temperature, T_box, xi_box, seed, _ = CASES['vapor']
    model, _ = E.author(species, nu, feed, phase, volume, _energy(species, feed, volume, temperature), T_box, xi_box, seed, package='psrk-unifac', with_pressure=False)
    row = _refusal(model)
    assert row['code'] == 'PROVIDER_UNSUPPORTED' and row['path'] == PATH + '.packageId'


def test_the_pure_liquid_standard_state_is_refused(case):
    model = copy.deepcopy(case['model'])
    model['motores']['equilibriumReactions']['volumes']['region']['standardState'] = 'pure_liquid_TP'
    assert _refusal(model)['code'] == 'STANDARD_STATE_MISMATCH'
