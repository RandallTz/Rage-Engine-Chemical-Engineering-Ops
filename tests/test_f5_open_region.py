"""F5: thermally coupled equilibrium in a region with a feed and an outlet (28 December 2026).

The rates of the reactions are unknown: each one is isolated, by recorded operations, from the balance of its extent
species, and it cancels in the balances of the conserved coordinates. The equilibrium row keeps the recorded premise
dG = 0 at T, P (or dS = 0 at U, V) of the contents. References: a SciPy integration that shares no code with the
Engine, and the invariance of the adiabatic equilibrium of the feed.
"""
import numpy as np
import pytest

from core.compilador.derived import DerivedSystem
from core.compilador.derived_graph import LoweringError
from core.mathematics.errors import MathematicsError
import coupled_equilibrium_inputs as C
import equilibrium_reaction_liquid_inputs as L

SIMPSON = np.array([1, 4, 2, 4, 2, 4, 2, 4, 1]) / 24


def opened(reactions, rigid, **options):
    case = C.vapour(reactions, rigid, horizon=2., samples=9, rtol=1e-8, **options)
    z = [.1, .6, .3] + [0.] * (len(case['species']) - 3)
    case['feed'] = C.feed_of(case, z, 390., .6, .5)
    if reactions == 2:
        z[5], z[1] = .1, .5
        case['feed'] = C.feed_of(case, z, 390., .6, .5)
    reference = C.open_reference(case)
    return C.with_trajectory_boxes(case, reference), reference


@pytest.fixture(scope='module', params=[(1, False), (2, True)], ids=['one-isobaric', 'two-rigid'])
def region(request):
    case, reference = opened(*request.param)
    return case, reference, C.run(case)


def test_the_contents_match_the_independent_integration(region):
    case, reference, (series, _, _, _, _) = region
    count = len(case['species'])
    n = [series[f'n_{i}__region(t)'][-1] for i in range(1, count + 1)]
    assert n == pytest.approx(list(reference['n']), rel=2e-6)
    assert series['T__region(t)'][-1] == pytest.approx(reference['T'], rel=1e-7)
    if 'volume' in case:
        assert series['P__region(t)'][-1] == pytest.approx(reference['P'], rel=1e-7)
    # The run is a transient: the contents are not at their initial state.
    assert abs(series['T__region(t)'][-1] - series['T__region(t)'][0]) > .5


def test_elements_and_energy_are_conserved(region):
    """Accumulation = feed - outlet, for every element and for the energy, from the published series alone."""
    case, _, (series, _, _, _, _) = region
    species, feed, H = case['species'], case['feed'], case['horizon']
    n = np.array([series[f'n_{i}__region(t)'] for i in range(1, len(species) + 1)])
    T = np.array(series['T__region(t)'])
    molar = feed['rate'] / sum(x * L.data.especie(c).M for x, c in zip(feed['z'], species))
    drawn = feed['product'] * H * (n / n.sum(axis=0)) @ SIMPSON
    change = C.element_amounts(species, n[:, -1] - n[:, 0])
    net = C.element_amounts(species, molar * H * np.array(feed['z']) - drawn)
    assert change == pytest.approx(net, abs=1e-6)
    enthalpy = np.array([[float(L.gas_enthalpy_molar(c, L.mp.mpf(float(t)))) for t in T] for c in species])
    outlet = feed['product'] * H * float((n * enthalpy).sum(axis=0) / n.sum(axis=0) @ SIMPSON)
    inlet = molar * H * float(sum(x * L.gas_enthalpy_molar(c, L.mp.mpf(feed['T'])) for x, c in zip(feed['z'], species)))
    stored = (n * enthalpy).sum(axis=0) - (n.sum(axis=0) * float(L.R) * T if 'volume' in case else 0)
    assert stored[-1] - stored[0] == pytest.approx(inlet - outlet, abs=2e-6 * abs(inlet))


def test_the_rates_are_isolated_from_the_balances_and_not_declared(region):
    case, _, (series, system, _, _, d) = region
    graph = d.author.result.graph
    assert len(system.implied_rates) == len(case['nu'])
    for row in system.implied_rates:
        assert graph.nodes[row['equationId']].rule != 'declared_relation'
    # No numerical series is published for them; the report still lists each one with its equation.
    assert not any(name.startswith('reactionRate') for name in series)
    listed = [row['equationId'] for row in system.report['derivedExecution']['reconstructions']]
    assert all(row['equationId'] in listed for row in system.implied_rates)


def test_the_equilibrium_of_the_feed_is_invariant_in_a_unifac_liquid():
    """Contents that are the adiabatic equilibrium of the feed keep T and x, whatever the outlet rate: only N grows."""
    case = C.liquid(horizon=2.)
    extents, T, _, n = C.equilibrium_reference(case)
    total = sum(case['n0'])
    feed = C.feed_of(case, [v / total for v in case['n0']], 340., .5, .25)
    growth = 1 + (.5 - .25) * case['horizon'] / total
    case = C.with_boxes({**case, 'feed': feed}, extents, width=.12)
    others = [i for i in range(len(n)) if i not in case['extentSpecies']]
    case.update(conservedBoxes=[(case['n0'][i] - 1e-3, case['n0'][i] * growth + 1e-2) for i in others],
                energyBox=(case['energy'] * growth - 1e4, case['energy'] + 1e4))
    series, _, _, _, _ = C.run(case)
    amounts = [series[f'n_{i}__region(t)'][-1] for i in range(1, len(n) + 1)]
    assert amounts == pytest.approx([float(v) * growth for v in n], rel=1e-6)
    assert series['T__region(t)'][-1] == pytest.approx(float(T), rel=1e-7)


def test_the_entropy_route_and_the_feed_temperature_stay_refused():
    """The entropy carried by streams is not recorded, and a feed temperature initializes an isolated region only."""
    case, _ = opened(1, False)
    with pytest.raises(MathematicsError) as error:
        C.author({**case, 'route': 'second_law'})
    assert error.value.code == 'open_region'
    model, _, _ = C.author(case)
    with pytest.raises(LoweringError):
        DerivedSystem(L.feed_temperature(model, 'region', 370., (-4e6, 4e6)))


def test_a_rate_law_beside_the_equilibrium_is_rejected():
    """A finite rate law fixes the rate that the equilibrium already determines."""
    case, _ = opened(1, False)
    original = C._energy

    def with_rate(d, *arguments):
        d.add('declare_symbol', name='rateDatum', unit='mol/s')
        d.author.relation(d.q(C.f('reactionRate1')), 'rateDatum', 'Constant rate', kind='constitutive')
        return original(d, *arguments)
    C._energy = with_rate
    try:
        model, _, _ = C.author(case)
    finally:
        C._energy = original
    with pytest.raises(LoweringError):
        DerivedSystem(model)
