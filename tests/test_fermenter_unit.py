"""The fermenter unit: its rate, its element balances, its steady state against an independent solution.

Every number here is checked against something written outside the recorded graph: the rate against an
expression written in this file, the stoichiometry against exact integer arithmetic, the steady state against a
SciPy solution of the same balances written from the physics, and the heat of fermentation against the published
value. What the checks cannot certify is recorded as a limit of the unit in `tools/templates/units.py`.
"""
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest
import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

import fermenter_unit as unit  # noqa: E402
from core.compilador.flowsheet_network import prepare, resolve, selection_for  # noqa: E402
from core.mathematics.dimensions import catalog  # noqa: E402
from core.modelo.equation_workbench import build  # noqa: E402
from tools.templates.publish import plant  # noqa: E402

PUBLISHED_FERMENTATION = -101.28e3       # J/mol, Gonzalez-Hernandez et al. 2024 (anaerobic fermentation of glucose)
GAS_CONSTANT = 8.31446261815324


@pytest.fixture(scope='module')
def document():
    model, out = unit.author_fermenter()
    return model, out


@pytest.fixture(scope='module')
def flowsheet(document):
    return plant({'model': document[0], 'ports': unit.template()['ports']})


@pytest.fixture(scope='module')
def steady(flowsheet):
    result = resolve(flowsheet, selection_for(flowsheet, 'steady'))
    assert result['estado'] == 'resuelto', result.get('procedencia')
    return result


@pytest.fixture(scope='module')
def reference():
    return unit.steady_reference()


@pytest.fixture(scope='module')
def dynamic(flowsheet):
    result = resolve(flowsheet, selection_for(flowsheet, 'dynamic'))
    assert result['estado'] == 'resuelto', result.get('procedencia')
    return result


def scalars(result):
    """The steady values of the flowsheet by quantity name; the network renames each instance's volume.

    A steady result carries one value per row in `series`, not a separate `escalares` list.
    """
    return {row['nombre']: row['valores'] for row in result.get('series', []) if row.get('valores') is not None}


def one(values, pattern):
    import re
    found = [value for name, value in values.items() if re.fullmatch(pattern, name)]
    assert len(found) == 1, '%s matched %d rows' % (pattern, len(found))
    return float(found[0])


def one_series(rows, pattern):
    """The one time series whose quantity name matches, with the time argument the names carry."""
    import re
    found = [values for name, values in rows.items() if re.fullmatch(pattern+r'\(t\)', name)]
    assert len(found) == 1, '%s matched %d rows' % (pattern, len(found))
    return found[0]


def test_the_stoichiometry_conserves_every_element_and_the_total_mass_exactly():
    """Exact integer and rational arithmetic, not a tolerance."""
    coefficients = [Fraction(unit.STOICHIOMETRY[str(i)]) for i in (1, 2, 3, 4)]
    assert coefficients == [Fraction(2), Fraction(0), Fraction(-1), Fraction(2)]
    for element, counts in unit.ELEMENTS.items():
        assert sum(Fraction(count) * nu for count, nu in zip(counts, coefficients)) == 0, element
    masses = [Fraction(repr(round(float(M), 12))) for M in unit.molar_masses()]
    assert sum(M * nu for M, nu in zip(masses, coefficients)) == 0


def test_the_theoretical_yield_is_the_published_0_511_grams_per_gram():
    masses = unit.molar_masses()
    # 2 M(ethanol) / M(glucose) = 92.1369 / 180.1559: the 0.511 g/g that the literature quotes, to its last figure.
    assert 2 * masses[0] / masses[2] == pytest.approx(0.511, abs=5e-4)
    assert 2 * masses[0] / masses[2] == pytest.approx(0.51143, abs=1e-5)


def test_the_rate_is_the_declared_law_and_not_a_terminal_formula(document):
    """The built kinetic row equals an expression written here, and its ancestry holds the declared roots."""
    model, _ = document
    replayed = build(model)
    graph = replayed.graph
    key = 'reaction.' + unit.OWNER + '.kinetics.fermentation'
    row = graph.nodes[key]
    symbol = lambda name: sp.Symbol(name + '__' + unit.OWNER, real=True)
    concentration = lambda i: sp.Function('concentration_%d__%s' % (i, unit.OWNER))(sp.Symbol('t', real=True))
    glucose, ethanol = concentration(3), concentration(1)
    half = symbol('half_saturation_fermentation_3')
    inhibition = symbol('substrate_inhibition_fermentation_3')
    maximum = symbol('inhibition_maximum_fermentation_1')
    rate = symbol('rate_constant_fermentation')
    expected = (rate * glucose / (half + glucose + glucose ** 2 / inhibition) * (1 - ethanol / maximum))
    assert sp.simplify(row.equation.rhs - expected) == 0
    # The row is the last substitution of the recorded mechanism, and the concentration rows are reached
    # through that chain: the rate is built on them, not written beside them.
    assert row.rule == 'substitution'
    reached, stack = set(), [key]
    while stack:
        current = stack.pop()
        if current in reached:
            continue
        reached.add(current); stack.extend(graph.nodes[current].inputs)
    assert reached >= {'reaction.%s.concentration.%d' % (unit.OWNER, i) for i in (1, 3)}
    mechanism = [node for node in reached if node.startswith('reaction.%s.saturation.' % unit.OWNER)]
    assert len(mechanism) >= 6, mechanism


def test_the_recorded_domain_of_the_rate_is_the_one_the_sources_require(document):
    """K_S, K_I and C_m positive, nonnegative concentrations, and the ethanol below the value where it stops."""
    model, _ = document
    graph = build(model).graph
    predicates = graph.nodes['reaction.' + unit.OWNER + '.kinetics.fermentation'].predicates
    text = {sp.srepr(p) for p in predicates}
    symbol = lambda name: sp.Symbol(name + '__' + unit.OWNER, real=True)
    concentration = lambda i: sp.Function('concentration_%d__%s' % (i, unit.OWNER))(sp.Symbol('t', real=True))
    for predicate in (sp.Gt(symbol('half_saturation_fermentation_3'), 0),
                      sp.Gt(symbol('substrate_inhibition_fermentation_3'), 0),
                      sp.Gt(symbol('inhibition_maximum_fermentation_1'), 0),
                      sp.Ge(concentration(3), 0), sp.Ge(concentration(1), 0),
                      sp.Lt(concentration(1), symbol('inhibition_maximum_fermentation_1'))):
        assert sp.srepr(predicate) in text, predicate


def test_the_published_kinetic_constants_are_the_printed_values_in_si():
    """kg/m3 of the sources converted with the molar masses of the package."""
    masses = unit.molar_masses()
    assert unit.HALF_SATURATION == pytest.approx(0.48 / masses[2], rel=1e-12)
    assert unit.SUBSTRATE_INHIBITION == pytest.approx(203.5 / masses[2], rel=1e-12)
    assert unit.ETHANOL_MAXIMUM == pytest.approx(114.0 / masses[0], rel=1e-12)
    assert unit.HALF_SATURATION == pytest.approx(2.664, abs=1e-3)
    assert unit.SUBSTRATE_INHIBITION == pytest.approx(1129.6, abs=0.1)
    assert unit.ETHANOL_MAXIMUM == pytest.approx(2474.6, abs=0.1)


def test_the_maximum_rate_is_the_measured_productivity_and_the_declared_cell_concentration():
    """10 kg cells per m3 at 2.0 g ethanol per g cell and hour, halved by the stoichiometry."""
    ethanol_per_second = 10.0 * 2.0 / 3600.0 / unit.molar_masses()[0]
    assert unit.MAXIMUM_RATE == pytest.approx(ethanol_per_second / 2, rel=1e-12)
    assert unit.MAXIMUM_RATE == pytest.approx(0.0603, abs=1e-4)
    assert unit.RATE_RANGE[0] < unit.MAXIMUM_RATE < unit.RATE_RANGE[1]


def test_the_steady_state_agrees_with_an_independent_scipy_solution(steady, reference):
    """The real service against balances written in this repository outside the graph."""
    assert reference['residual'] < 1e-8
    values = scalars(steady)
    for i, theirs in enumerate(reference['masses'], 1):
        assert one(values, r'm__volume_\w+__%d\(t\)' % i) == pytest.approx(theirs, rel=1e-5), 'component %d' % i
    assert one(values, r'T__volume_\w+\(t\)') == pytest.approx(reference['temperature'], abs=1e-3)
    assert one(values, r'liquidMassFlow\w*\(t\)') == pytest.approx(reference['flow'], rel=1e-5)


def test_the_steady_state_closes_the_carbon_balance_of_the_streams(steady, reference):
    """What enters as sugar leaves as ethanol, carbon dioxide and unreacted sugar."""
    data = unit.FERMENTER
    masses = np.asarray(unit.molar_masses())
    feed = np.asarray(data['zF'])
    carbon = np.array([2.0, 0.0, 6.0, 1.0])
    entering = data['feed'] * float(feed @ carbon) / float(feed @ masses)
    residual, state, system = unit.reference_residual(data)
    rows = np.asarray(residual([*reference['masses'], reference['enthalpy'], reference['flow']]))
    leaving = entering - float(rows[:4] @ (carbon / masses))
    assert leaving == pytest.approx(entering, rel=1e-7)


def test_the_cooling_duty_is_the_heat_of_fermentation_that_the_package_gives(reference):
    """The declared limit of the unit, at unit level: the duty per mole of sugar consumed.

    The package's own heat of fermentation, -86.9 kJ/mol against the published -101.28 kJ/mol, is certified in
    `tests/test_solvent_solute_package.py`; the whole gap is the partial excess enthalpy of ethanol in water.
    Here the duty also carries the sensible heat of the mash (it enters at 303.15 K and leaves at about 304.8 K)
    and the enthalpy of stripping the carbon dioxide into the vapour, so it is smaller than either figure.
    """
    data = unit.FERMENTER
    masses = np.asarray(unit.molar_masses())
    amounts = reference['masses'] / masses
    region = float(sum(phase.n * phase.v for phase in reference['state'].fases))
    rate = unit.rate_reference(amounts, region, data)
    per_mole = -data['Q'] / rate
    assert 60e3 < per_mole < 90e3, per_mole
    # Whatever the other terms are worth, the duty stays below the published heat of fermentation: the package
    # does not release it. Above 0.95 of the published value this limit would no longer hold.
    assert per_mole < 0.95 * abs(PUBLISHED_FERMENTATION)


def test_the_premise_of_the_reacting_volume_and_what_it_costs(reference):
    """What the unit would give if the concentrations were built on the liquid alone, as the physics intends.

    Measured at the published default, 31 December 2026: the vapour is 0.22 % of the volume of the region, which
    moves the ethanol and the water by less than 0.3 % and the temperature by less than 0.05 K. The leftover
    sugar moves by 1.7 %, because it is the small difference between what is fed and what reacts and therefore
    amplifies any change of the rate. That is the cost of the premise, and it is declared with the unit.
    """
    intended = unit.steady_reference(reacting='liquid',
                                     guess=[*reference['masses'], reference['enthalpy'], reference['flow']])
    # This solve only measures the size of a premise, so it is certified loosely: 1e-5 of the scaled rows is
    # about 1e-8 kg/s on a mass balance, three orders below the difference it is here to measure.
    assert intended['residual'] < 1e-5
    relative = [abs(a - b) / b for a, b in zip(reference['masses'], intended['masses'])]
    assert relative[0] < 0.005 and relative[1] < 0.005 and relative[3] < 0.01, relative
    assert 0.005 < relative[2] < 0.03, 'the sugar moved by %.4f' % relative[2]
    assert abs(reference['temperature'] - intended['temperature']) < 0.05
    assert abs(reference['flow'] - intended['flow']) / intended['flow'] < 0.005


def test_the_vapour_holdup_is_a_small_part_of_the_reacting_volume(reference):
    """The size of the premise that the concentrations are built on the volume of the whole region."""
    equilibrium = reference['state']
    liquid = next(phase for phase in equilibrium.fases if phase.tipo != 'vapor')
    liquid_volume = liquid.n * liquid.v
    total = sum(phase.n * phase.v for phase in equilibrium.fases)
    assert (total - liquid_volume) / total < 0.02, 'vapour share %.5f' % ((total - liquid_volume) / total)


def test_the_sugar_never_reaches_the_vapour(reference):
    for phase in reference['state'].fases:
        if phase.tipo == 'vapor':
            assert phase.x[2] == 0.0


def test_a_mash_already_at_the_ethanol_maximum_is_refused_by_the_recorded_domain(document):
    """The declared condition P < C_m is a run-time guard, not a comment."""
    import copy
    from core.compilador.derived_graph import LoweringError
    model = copy.deepcopy(document[0])
    total = sum(unit.FERMENTER['m0'])
    model['datos'][unit.OWNER + '.mass']['declaracion']['texto'] = repr(total * 0.2)
    case = plant({'model': model, 'ports': unit.template()['ports']})
    with pytest.raises(LoweringError) as raised:
        prepare(case, 'dynamic')[0].initial()
    assert raised.value.diagnostics[0]['code'] in ('invalid_initial_domain', 'derived_validity')


def test_the_transient_run_follows_an_independent_integration_of_the_same_balances(dynamic):
    """The saturated law solved in time, not only at the steady state (review of 2056f3a4, B1).

    The engine integrates the lowered document; the reference integrates the balances written in
    `fermenter_unit.reference_residual` with LSODA from SciPy. Both start from the same declared masses.
    """
    times = [axis['valores'] for axis in dynamic['ejes'] if axis.get('rol') == 'tiempo']
    assert len(times) == 1
    samples = times[0]
    rows = {row['nombre']: row['valores'] for row in dynamic['series'] if row.get('valores') is not None}
    masses = unit.molar_masses()
    solution, _ = unit.transient_reference(samples[-1], samples=samples)
    assert len(solution.t) == len(samples)
    for index, species in enumerate(unit.SPECIES):
        engine = one_series(rows, r'amount_%d__volume_.*' % (index + 1))
        assert len(engine) == len(samples)
        computed = np.array(engine)*float(masses[index])
        assert np.allclose(computed, solution.y[index], rtol=2e-4, atol=1e-6*max(solution.y[index]))
    # The run actually moves: the sugar is consumed and the ethanol grows over the horizon.
    sugar = one_series(rows, r'amount_3__volume_.*')
    ethanol = one_series(rows, r'amount_1__volume_.*')
    assert sugar[-1] < sugar[0] and ethanol[-1] > ethanol[0]


def test_a_mash_with_no_sugar_at_all_is_an_admitted_state():
    """Review N2: no step of the recorded mechanism needs a nonzero sugar, so an empty fermenter lowers.

    The document is authored afresh with the sugar emptied, which is the state the old chain refused through
    its recorded condition c != 0. Every runtime guard must hold there, and the rate must be exactly zero.
    """
    from core.compilador.derived import DerivedSystem
    from core.mathematics.constants import si_magnitude
    data = dict(unit.FERMENTER)
    data['m0'] = (data['m0'][0], data['m0'][1], 0.0, data['m0'][3])
    model, _ = unit.author_fermenter(data)
    system = DerivedSystem(model)
    state = system.initial_state
    for function, strict, *_ in system.runtime_guards:
        value = float(function(0.0, state))
        assert value > 0 if strict else value >= 0, (value, strict)
    # And the run can start there: the right-hand side of every state is finite at that state.
    derivatives = np.asarray(system.rhs(0.0, state), dtype=float)
    assert derivatives.shape == np.shape(state) and np.all(np.isfinite(derivatives))


def test_the_steady_result_says_what_it_does_not_prove(steady):
    """Reviews N5 and N6: the unit reports the root its seed reached, and a check it did not make.

    With substrate inhibition these balances can have more than one steady state, and this volume holds a
    vapour, so the equilibrium-limit diagnostic does not cover it. Both facts must be in the result.
    """
    checks = {row['id']: row for row in steady['verificaciones']}
    seed = checks['steady.root_depends_on_the_seed']
    assert seed['valor'] is None and 'not proved unique' in seed['descripcion'].lower()
    limits = [row for row in steady['verificaciones'] if row['id'].startswith('reactions.equilibrium_limit.')]
    assert len(limits) == 1, [row['id'] for row in limits]
    assert limits[0]['valor'] is None and limits[0]['descripcion'].startswith('Not measured.')
    assert all(row['valor'] is not None or row['id'] in (seed['id'], limits[0]['id']) for row in steady['verificaciones'])
