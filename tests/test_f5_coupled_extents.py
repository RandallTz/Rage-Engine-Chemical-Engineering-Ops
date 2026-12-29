"""F5: thermally coupled equilibrium with several reaction extents (28 December 2026).

The runtime solves all extents and the closure temperature together, and the certificate proves the whole matrix
dg/dxi nonsingular on the declared box. References share no code with the Engine: 50-digit mpmath ideal gas, and
mpmath pure liquids with thermo's UNIFAC (`coupled_equilibrium_inputs.equilibrium_reference`).
"""
import copy

import pytest

from core.compilador.derived import DerivedSystem
from core.compilador.derived_graph import LoweringError, source_signature
import coupled_equilibrium_inputs as C


@pytest.mark.parametrize('case, tolerance', [(C.vapour(rigid=True), 1e-11), (C.vapour(rigid=False), 1e-11), (C.liquid(), 1e-9)],
                         ids=['rigid-vapour', 'isobaric-vapour', 'isobaric-unifac-liquid'])
def test_two_extents_and_the_temperature_match_the_independent_root(case, tolerance):
    extents, T, P, n = C.equilibrium_reference(case)
    case = C.with_boxes(case, extents)
    series, system, _, _, _ = C.run(case)
    assert len(system.algebraic_quantities) == 2
    for r, x in enumerate(extents, 1):
        assert series[f'extent{r}(t)'][-1] == pytest.approx(float(x), rel=tolerance)
    assert series['T__region(t)'][-1] == pytest.approx(float(T), rel=tolerance)
    if 'volume' in case:
        assert series['P__region(t)'][-1] == pytest.approx(float(P), rel=tolerance)
    amounts = [series[f'n_{i}__region(t)'][-1] for i in range(1, len(n) + 1)]
    assert amounts == pytest.approx([float(v) for v in n], rel=10 * tolerance)
    fed, left = C.element_amounts(case['species'], case['n0']), C.element_amounts(case['species'], amounts)
    assert left == pytest.approx(fed, rel=1e-12)
    # The certificate covers a two-by-two matrix over the whole box, not the solution point only.
    proof = system.algebraic_block.extent_proof
    assert proof['certified'] is True and len(proof['jacobianBounds']) == 2
    low, high = proof['determinantBounds']
    assert low > 0 or high < 0


def test_each_affinity_needs_the_potentials_of_its_own_species_only():
    """Water and acetone do not take part in the second reaction: their potentials are recorded once, in the first."""
    case = C.vapour()
    case = C.with_boxes(case, C.equilibrium_reference(case)[0])
    model, ids, d = C.author(case)
    functions = lambda row: {f.func.__name__ for f in d.author.result.graph.nodes[row].equation.atoms(C.sp.core.function.AppliedUndef)}
    assert 'standardPotential1' in functions(ids['rows'][0]) and 'standardPotential1' not in functions(ids['rows'][1])
    assert DerivedSystem(copy.deepcopy(model)).algebraic_block.potential_rows.keys() == set(range(6))
    # The affinity of a species that does react is still required with its potential.
    broken = copy.deepcopy(model)
    entry = broken['motores']['equilibriumReactions']['volumes']['region']['reactions']
    entry[0]['stoichiometry'], entry[1]['stoichiometry'] = entry[1]['stoichiometry'], entry[0]['stoichiometry']
    broken['motores']['derivedExecution']['sourceSignature'] = source_signature(broken)
    with pytest.raises(LoweringError) as error:
        DerivedSystem(broken)
    assert error.value.diagnostics[0]['code'] in ('reaction_constraint_not_deduced', 'reaction_coordinate_mismatch')


def test_a_box_without_the_equilibrium_is_reported_not_clipped():
    case = C.vapour()
    extents = C.equilibrium_reference(case)[0]
    case = C.with_boxes(case, [extents[0], extents[1] - .3])
    model, _, _ = C.author(case)
    with pytest.raises(LoweringError) as error:
        DerivedSystem(model)
    assert error.value.diagnostics[0]['code'] == 'nonlinear_domain'
    assert 'declared extent box' in str(error.value)
