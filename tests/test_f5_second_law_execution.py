"""F5: Solve executes the equilibrium condition deduced from the entropy balance (28 December 2026).

The condition c_r = 0 comes from Sigma = sum_r c_r r_r >= 0 with two-sided rates; no virtual variation and no
stationarity premise is recorded. References: 50-digit mpmath ideal gas, and dS = Q dt/T with an independent entropy.
"""
import copy

import numpy as np
import pytest
import sympy as sp

from core.compilador.derived import DerivedSystem
from core.compilador.derived_graph import LoweringError, source_signature
from core.mathematics.admissibility import phase_reader
from core.mathematics.errors import MathematicsError
import coupled_equilibrium_inputs as C
import equilibrium_reaction_liquid_inputs as L

HEAT, HORIZON = 40000., 1.


def entropy(species, n, T, P):
    """S = sum n_i s_i(T, x_i P) = (H - G)/T of the ideal gas, independent of the Engine."""
    mp = L.mp
    T, total = mp.mpf(T), mp.fsum(map(mp.mpf, n))
    return mp.fsum(mp.mpf(v) * (L.gas_enthalpy_molar(c, T) - L.gas_potential(c, T, mp.mpf(P), mp.mpf(v) / total)) for c, v in zip(species, n)) / T


@pytest.fixture(scope='module')
def heated():
    """Rigid region with a constant heater: the equilibrium moves with U."""
    case = C.vapour(reactions=1, route='second_law', heat=HEAT, horizon=HORIZON, samples=9, rtol=1e-9)
    ends = [C.equilibrium_reference(case, energy=case['energy'] + q) for q in (0, HEAT * HORIZON)]
    low, high = sorted(float(e[0][0]) for e in ends)
    case.update(extentBoxes=[(low - .03, high + .03)], seeds=[low - .01], temperatureBox=(385, float(ends[1][1]) + 3),
                energyBox=(case['energy'] - 1000, case['energy'] + HEAT * HORIZON + 1000))
    return case, ends, C.run(case)


def test_the_heated_region_follows_the_independent_equilibrium(heated):
    case, ends, (series, _, _, _, _) = heated
    for index, (extents, T, P, _) in zip((0, -1), ends):
        assert series['extent1(t)'][index] == pytest.approx(float(extents[0]), rel=1e-8)
        assert series['T__region(t)'][index] == pytest.approx(float(T), rel=1e-8)
        assert series['P__region(t)'][index] == pytest.approx(float(P), rel=1e-8)


def test_the_executed_path_satisfies_the_recorded_entropy_balance(heated):
    """At equilibrium Sigma = 0, so S(t1) - S(t0) = int Q/T dt although the composition changes."""
    case, _, (series, _, _, _, _) = heated
    T, P = np.array(series['T__region(t)']), np.array(series['P__region(t)'])
    n = np.array([series[f'n_{i}__region(t)'] for i in range(1, 5)])
    change = float(entropy(case['species'], n[:, -1], T[-1], P[-1]) - entropy(case['species'], n[:, 0], T[0], P[0]))
    weights = np.array([1, 4, 2, 4, 2, 4, 2, 4, 1]) * HORIZON / 24
    supplied = float(weights @ (HEAT / T))
    assert abs(n[3, -1] - n[3, 0]) > .01          # the reaction does advance along the path
    assert change == pytest.approx(supplied, rel=1e-6)


def test_the_deduction_has_no_virtual_variation_and_lists_its_premises(heated):
    _, _, (_, system, model, ids, d) = heated
    kinds = {op['kind'] for op in d.author.definition['operations']}
    assert {'declare_entropy_balance', 'equilibrium_condition'} <= kinds and 'state_variation' not in kinds
    block = system.algebraic_block
    assert ids['production'] in block.virtual_rows and ids['conditions'][0] in block.virtual_rows
    assert not block.virtual_rows & {*ids['balances'], ids['energy']}       # the balances keep the ordinary check
    sources = {row['sourceEquationId'] for row in system.report['derivedExecution']['proofConditions']}
    assert ids['sign'] in sources and ids['law'] + '.second-law' in sources


@pytest.mark.parametrize('rigid', [True, False], ids=['rigid', 'isobaric'])
def test_two_reactions_from_one_entropy_production(rigid):
    case = C.vapour(rigid=rigid, route='second_law')
    extents, T, _, _ = C.equilibrium_reference(case)
    series, _, _, ids, _ = C.run(C.with_boxes(case, extents))
    assert len(ids['conditions']) == 2
    assert [series[f'extent{r}(t)'][-1] for r in (1, 2)] == pytest.approx([float(x) for x in extents], rel=1e-11)
    assert series['T__region(t)'][-1] == pytest.approx(float(T), rel=1e-11)


def extended(model, d, *operations):
    """The same model with more recorded operations at the end of its history."""
    model = copy.deepcopy(model)
    for kind, fields in operations:
        d.add(kind, **fields)
    model['motores']['equationWorkbench'] = copy.deepcopy(d.author.definition)
    model['motores']['derivedExecution']['sourceSignature'] = source_signature(model)
    return model


def small(**options):
    case = C.vapour(reactions=1, route='second_law', **options)
    return C.with_boxes(case, C.equilibrium_reference(case)[0])


def test_a_recorded_restriction_of_the_entropy_is_not_ignored():
    """Rows of the entropy chain are virtual because they define S; another statement about S is a restriction."""
    model, _, d = C.author(small())
    q = d.q(C.f('S__region'))
    d.add('declare_symbol', family='thermodynamics', name='entropyDatum', unit='J/K')
    with pytest.raises((LoweringError, MathematicsError)):
        d.author.relation(q, 'entropyDatum', 'Constant entropy', family='thermodynamics', kind='constraint')
        DerivedSystem(extended(model, d))


@pytest.mark.parametrize('quantity, unit', [('T__region', 'K'), ('P__region', 'Pa'), ('phase_x_2__region__V', '1'), ('phase_v__region__V', 'm3/mol')])
def test_a_restricted_isolated_region_gives_no_condition(quantity, unit, monkeypatch):
    """U and V are fixed: one more state quantity, or one mole fraction read through the phase relations, fixes the rate."""
    original = C._second_law_conditions

    def restricted(d, *arguments):
        d.add('declare_symbol', family='thermodynamics', name='heldValue', unit=unit)
        d.author.relation(d.q(C.f(quantity)), 'heldValue', 'Held constant', family='thermodynamics', kind='constraint')
        return original(d, *arguments)
    monkeypatch.setattr(C, '_second_law_conditions', restricted)
    with pytest.raises(MathematicsError) as error:
        C.author(small())
    assert error.value.code == 'rate_restricted'


def test_an_affinity_that_is_not_the_condition_is_rejected():
    model, ids, d = C.author(small())
    doubled = d.thermo('multiply', ids['rows'][0], right='2')
    model = extended(model, d)
    selection = model['motores']['derivedExecution']
    selection['algebraic'][0]['equationId'] = doubled
    scales = selection['nonlinear']['residualScales']
    scales[doubled] = scales.pop(ids['rows'][0])
    model['motores']['equilibriumReactions']['volumes']['region']['reactions'][0]['equationId'] = doubled
    selection['sourceSignature'] = source_signature(model)
    with pytest.raises(LoweringError) as error:
        DerivedSystem(model)
    assert error.value.diagnostics[0]['code'] in ('reaction_gas_constant_mismatch', 'reaction_constraint_not_deduced')


def test_the_reader_writes_phase_sums_at_the_candidate_phase():
    """n = sum_k n_k x_k is read as n = N x, and the phase amount as the sum of the component amounts: nothing is left out."""
    _, _, d = C.author(small())
    graph = d.author.result.graph
    read = phase_reader(graph)
    prefix, t = 'thermodynamics.region.', C.TIME
    f = lambda name: sp.Function(name)(t)
    difference = lambda key: graph.nodes[prefix + key].equation.lhs - graph.nodes[prefix + key].equation.rhs
    N = f('phase_amount__region__V')
    assert sp.expand(read(difference('component-partition-1'))[0] - (C.f('n_1__region') - N * f('phase_x_1__region__V'))) == 0
    assert sp.expand(read(difference('phase-energy'))[0] - (C.f('U__region') - N * f('phase_u__region__V'))) == 0
    assert sp.expand(read(difference('phase-amount'))[0] - (N - sum(C.f(f'n_{i}__region') for i in range(1, 5)))) == 0
