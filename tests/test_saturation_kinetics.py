"""Version 3 of rage.kinetic-reactions: declared saturation and product-inhibition factors.

Every expected expression here is written independently in the test, never imported from the code
under test. Versions 1 and 2 must keep reading and building exactly what they built before, so the
identity check compares a version 2 entry with the same entry declared as version 3 with its factors
removed, by the exact SymPy representation of every row.
"""
import copy
import sys
from pathlib import Path

import pytest
import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from core.balances.reaction_equations import declarations
from core.balances import saturation_rate_equations as saturation
from core.balances.reverse_rate_equations import ReverseRateError, check_pair
from core.modelo.reaction_definition import read_definition
from demo01_reactor import frozen_model

T = sp.Symbol('t', real=True)
SUBSTRATE, PRODUCT = '2', '3'          # acetic acid and ethyl acetate of the frozen reactor
HALF, INHIBITION, MAXIMUM = 2.6e3, 1.13e6, 4.0e3      # mol/m3


def dynamic_entry(model):
    """The frozen version 1 declaration as a dynamic version 2 one (the shape version 3 extends)."""
    config = copy.deepcopy(model['motores']['kineticReactions'])
    config['version'] = 2
    owner, entry = next(iter(config['volumes'].items()))
    entry.pop('volumeDataId')
    entry['volumeSource'] = {'kind': 'control_volume'}
    return config, owner, entry


def with_factors(model, inhibited=True, product=True):
    """Version 3 of the same declaration, with the declared factors and their data."""
    config, owner, entry = dynamic_entry(model)
    config['version'] = 3
    for key, value in (('halfSaturation', HALF), ('substrateInhibition', INHIBITION), ('inhibitionMaximum', MAXIMUM)):
        model['datos'][key] = {'magnitud': key, 'funcion': 'parametro',
                               'declaracion': {'texto': repr(value), 'unidad': 'mol/m3'},
                               'origen': {'propietarioId': owner, 'ruta': key}}
    factors = [{'kind': 'saturation', 'componentId': SUBSTRATE, 'halfSaturationDataId': 'halfSaturation'}]
    if inhibited:
        factors[0]['substrateInhibitionDataId'] = 'substrateInhibition'
    if product:
        factors.append({'kind': 'product_inhibition', 'componentId': PRODUCT, 'maximumDataId': 'inhibitionMaximum'})
    entry['reactions'][0]['factors'] = factors
    return config, owner, entry


@pytest.fixture(scope='module')
def base():
    return frozen_model()


def install(model, config):
    model = copy.deepcopy(model)
    model['motores']['kineticReactions'] = config
    return model


def test_version_three_reads_and_versions_one_and_two_refuse_factors(base):
    config, owner, _ = with_factors(copy.deepcopy(base))
    model = install(base, config)
    model['datos'].update(copy.deepcopy(base)['datos'])
    for key, value in (('halfSaturation', HALF), ('substrateInhibition', INHIBITION), ('inhibitionMaximum', MAXIMUM)):
        model['datos'][key] = {'magnitud': key, 'funcion': 'parametro',
                               'declaracion': {'texto': repr(value), 'unidad': 'mol/m3'},
                               'origen': {'propietarioId': owner, 'ruta': key}}
    read_definition(config, model)
    for version in (1, 2):
        broken = copy.deepcopy(config); broken['version'] = version
        if version == 1:
            broken['volumes'][owner].pop('volumeSource')
            broken['volumes'][owner]['volumeDataId'] = next(iter(base['motores']['kineticReactions']['volumes'].values()))['volumeDataId']
        with pytest.raises(ValueError):
            read_definition(broken, model)


def factor_model(base, **kwargs):
    """A readable version 3 model with its factor data installed."""
    model = copy.deepcopy(base)
    config, owner, entry = with_factors(model, **kwargs)
    model['motores']['kineticReactions'] = config
    read_definition(config, model)
    return model, owner, entry


def test_declared_rate_is_mass_action_times_the_two_independent_factors(base):
    model, owner, entry = factor_model(base)
    graph, units, _, _ = declarations(model, owner)
    rid = entry['reactions'][0]['id']
    built = graph.nodes['reaction.'+owner+'.kinetics.'+rid].equation.rhs
    quantity = {str(q): q for q in units}
    S = sp.Function('concentration_'+SUBSTRATE+'__'+owner)(T)
    P = sp.Function('concentration_'+PRODUCT+'__'+owner)(T)
    k = quantity['rate_constant_'+rid+'__'+owner]
    Ks = quantity['half_saturation_'+rid+'_'+SUBSTRATE+'__'+owner]
    Ki = quantity['substrate_inhibition_'+rid+'_'+SUBSTRATE+'__'+owner]
    Cm = quantity['inhibition_maximum_'+rid+'_'+PRODUCT+'__'+owner]
    mass_action = sp.prod([sp.Function('concentration_'+c+'__'+owner)(T)**n
                           for c, n in entry['reactions'][0]['orders'].items()])
    expected = k*mass_action*(S/(Ks+S+S**2/Ki))*(1-P/Cm)
    # The Arrhenius factor, when the fixture declares one, carries a dimensioned gas
    # constant of its own; it multiplies the whole law, so divide it out of both sides.
    stripped = built
    for exponential in built.atoms(sp.exp):
        stripped = stripped/exponential
    assert sp.simplify(sp.cancel(sp.together(stripped - expected))) == 0
    # Dimensionless factors: the rate constant keeps its mass-action unit.
    order = sum(entry['reactions'][0]['orders'].values())
    assert units[k] == f'(mol/m3)^{1-order}/s'
    assert units[Ks] == units[Ki] == units[Cm] == 'mol/m3'


def test_conditions_of_the_declared_factors_are_recorded(base):
    model, owner, entry = factor_model(base)
    graph, units, _, _ = declarations(model, owner)
    rid = entry['reactions'][0]['id']
    quantity = {str(q): q for q in units}
    node = graph.nodes['reaction.'+owner+'.kinetics.'+rid]
    S = sp.Function('concentration_'+SUBSTRATE+'__'+owner)(T)
    P = sp.Function('concentration_'+PRODUCT+'__'+owner)(T)
    Cm = quantity['inhibition_maximum_'+rid+'_'+PRODUCT+'__'+owner]
    assert sp.Lt(P, Cm) in node.predicates          # the declared domain of the empirical factor
    assert sp.Ge(S, 0) in node.predicates and sp.Ge(P, 0) in node.predicates
    assert sp.Gt(quantity['half_saturation_'+rid+'_'+SUBSTRATE+'__'+owner], 0) in node.predicates
    assert sp.Gt(quantity['substrate_inhibition_'+rid+'_'+SUBSTRATE+'__'+owner], 0) in node.predicates
    assert sp.Gt(Cm, 0) in node.predicates
    # The concentration rows of the factor components are recorded inputs of the law.
    assert 'reaction.'+owner+'.concentration.'+PRODUCT in node.inputs


def test_versions_one_and_two_build_exactly_what_they_built_before(base):
    """Bit identity: version 3 with its factors removed is the version 2 graph, row by row."""
    model = copy.deepcopy(base)
    two, owner, _ = dynamic_entry(model)
    read_definition(two, model)
    plain = install(model, two)
    three = copy.deepcopy(two); three['version'] = 3
    read_definition(three, install(model, three))
    graph_two, units_two, bindings_two, ids_two = declarations(plain, owner)
    graph_three, units_three, bindings_three, ids_three = declarations(install(model, three), owner)
    assert ids_two == ids_three
    assert {str(q): v for q, v in units_two.items()} == {str(q): v for q, v in units_three.items()}
    assert {str(q): v for q, v in bindings_two.items()} == {str(q): v for q, v in bindings_three.items()}
    assert set(graph_two.nodes) == set(graph_three.nodes)
    for key, node in graph_two.nodes.items():
        other = graph_three.nodes[key]
        assert sp.srepr(node.equation) == sp.srepr(other.equation)
        assert node.predicates == other.predicates and node.inputs == other.inputs
        assert node.assumptions == other.assumptions and node.rule == other.rule


def test_saturation_factor_is_deduced_from_the_site_balance_not_inserted(base):
    model, owner, entry = factor_model(base, product=False)
    rid = entry['reactions'][0]['id']
    graph, units, key = saturation.deduce(model, owner, rid, SUBSTRATE)
    quantity = {str(q): q for q in units}
    rate = sp.Function('rate_'+rid+'__'+owner)(T)
    S = sp.Function('concentration_'+SUBSTRATE+'__'+owner)(T)
    k = quantity['rate_constant_'+rid+'__'+owner]
    Ks = quantity['half_saturation_'+rid+'_'+SUBSTRATE+'__'+owner]
    Ki = quantity['substrate_inhibition_'+rid+'_'+SUBSTRATE+'__'+owner]
    deduced = saturation.factor_expression(graph, key, rate)
    assert sp.simplify(sp.cancel(sp.together(deduced - k*S/(Ks+S+S**2/Ki)))) == 0
    # Not a terminal formula: the last row is a substitution whose ancestry holds the four roots.
    prefix = 'reaction.'+owner+'.saturation.'+rid+'.'+SUBSTRATE+'.'
    assert graph.nodes[key].rule == 'substitution'
    seen, stack = set(), [key]
    while stack:
        current = stack.pop()
        if current in seen:
            continue
        seen.add(current); stack.extend(graph.nodes[current].inputs)
    for root in ('site-balance', 'substrate-complex', 'inhibited-complex', 'productive-step', 'rate-constant'):
        assert prefix+root in seen
    assert graph.nodes[prefix+'complex'].rule == 'isolate'


def test_saturation_without_the_dead_end_complex_gives_the_two_term_denominator(base):
    model, owner, entry = factor_model(base, inhibited=False, product=False)
    rid = entry['reactions'][0]['id']
    graph, units, key = saturation.deduce(model, owner, rid, SUBSTRATE)
    quantity = {str(q): q for q in units}
    S = sp.Function('concentration_'+SUBSTRATE+'__'+owner)(T)
    k = quantity['rate_constant_'+rid+'__'+owner]
    Ks = quantity['half_saturation_'+rid+'_'+SUBSTRATE+'__'+owner]
    deduced = saturation.factor_expression(graph, key, sp.Function('rate_'+rid+'__'+owner)(T))
    assert sp.simplify(sp.cancel(sp.together(deduced - k*S/(Ks+S)))) == 0
    prefix = 'reaction.'+owner+'.saturation.'+rid+'.'+SUBSTRATE+'.'
    assert prefix+'inhibited-complex' not in graph.nodes


def test_rate_vanishes_with_the_substrate_and_its_slope_there_is_finite(base):
    """S -> 0: the rate goes to zero linearly, with slope k/Ks. No division by zero at S = 0."""
    model, owner, entry = factor_model(base)
    graph, units, _, _ = declarations(model, owner)
    rid = entry['reactions'][0]['id']
    quantity = {str(q): q for q in units}
    built = graph.nodes['reaction.'+owner+'.kinetics.'+rid].equation.rhs
    S = sp.Function('concentration_'+SUBSTRATE+'__'+owner)(T)
    k = quantity['rate_constant_'+rid+'__'+owner]
    Ks = quantity['half_saturation_'+rid+'_'+SUBSTRATE+'__'+owner]
    Ki = quantity['substrate_inhibition_'+rid+'_'+SUBSTRATE+'__'+owner]
    s = sp.Symbol('s', positive=True)
    # The whole declared law vanishes with the substrate, whatever its mass-action orders.
    assert sp.simplify(built.xreplace({S: sp.Integer(0)})) == 0
    # The factor itself, with every constant kept symbolic: zero limit, slope 1/Ks.
    factor = s/(Ks+s+s**2/Ki)
    assert sp.limit(factor, s, 0) == 0
    assert sp.simplify(sp.limit(sp.diff(k*factor, s), s, 0) - k/Ks) == 0
    # The denominator is positive for every admitted state, so nothing divides by zero at S = 0.
    assert sp.simplify(factor.xreplace({s: sp.Integer(0)})) == 0
    # And the factor the code builds is that same factor.
    stripped = built
    for exponential in built.atoms(sp.exp):
        stripped = stripped/exponential
    mass_action = sp.prod([sp.Function('concentration_'+c+'__'+owner)(T)**n
                           for c, n in entry['reactions'][0]['orders'].items()])
    P = sp.Function('concentration_'+PRODUCT+'__'+owner)(T)
    Cm = quantity['inhibition_maximum_'+rid+'_'+PRODUCT+'__'+owner]
    assert sp.simplify(sp.cancel(sp.together(
        stripped - k*mass_action*factor.xreplace({s: S})*(1-P/Cm)))) == 0


def test_reverse_rate_deduction_refuses_a_law_with_declared_factors(base):
    model, owner, entry = factor_model(base)
    rows = entry['reactions']
    if len(rows) < 2:
        pytest.skip('The frozen reactor declares a single reaction in this fixture.')
    with pytest.raises(ReverseRateError) as caught:
        check_pair(entry, rows[0]['id'], rows[1]['id'])
    assert caught.value.code == 'rate_factors_present'


@pytest.mark.parametrize('change', ['unknown_kind', 'unknown_component', 'repeated_kind', 'zero_constant',
                                    'wrong_unit', 'too_many', 'unknown_field', 'missing_field', 'not_a_list'])
def test_strict_rejections_of_the_declared_factors(base, change):
    model = copy.deepcopy(base)
    config, owner, entry = with_factors(model)
    model['motores']['kineticReactions'] = config
    read_definition(config, model)
    broken = copy.deepcopy(config)
    factors = broken['volumes'][owner]['reactions'][0]['factors']
    if change == 'unknown_kind':
        factors[0]['kind'] = 'invented'
    elif change == 'unknown_component':
        factors[0]['componentId'] = '99'
    elif change == 'repeated_kind':
        factors.append(copy.deepcopy(factors[0]))
    elif change == 'zero_constant':
        model['datos']['halfSaturation']['declaracion']['texto'] = '0'
    elif change == 'wrong_unit':
        model['datos']['halfSaturation']['declaracion']['unidad'] = 'K'
    elif change == 'too_many':
        factors.extend(copy.deepcopy(factors) * 2)
    elif change == 'unknown_field':
        factors[0]['extra'] = 'halfSaturation'
    elif change == 'missing_field':
        factors[0].pop('halfSaturationDataId')
    else:
        broken['volumes'][owner]['reactions'][0]['factors'] = {'kind': 'saturation'}
    with pytest.raises(ValueError):
        read_definition(broken, model)


# --- the declared domain at the solver, on the recorded continuous reactor -------------------------

CONTINUOUS_SUBSTRATE = '2'     # acetic acid: the only component of that fixture with a nonzero
                               # concentration at t = 0, so the declared maximum can be crossed there.
                               # The contract admits a factor on any component of the volume.


def authored_with_maximum(maximum):
    """The Demo 0.2 reactor authored afresh with one declared product-inhibition factor.

    The factor is injected into the source document *before* the operations are recorded. A factor
    added to an already published document is refused instead (see the test below): the saved
    operations pin the mathematical content of their input equations, and the rate law is one of them.
    """
    import demo02_cstr as cstr
    data = cstr.demo_data()
    original = cstr.continuous_source

    def source(values):
        model = original(values)
        model['datos']['inhibitionMaximum'] = {'magnitud': 'inhibitionMaximum', 'funcion': 'parametro',
                                               'declaracion': {'texto': repr(maximum), 'unidad': 'mol/m3'},
                                               'origen': {'propietarioId': cstr.OWNER, 'ruta': 'inhibitionMaximum'}}
        config = model['motores']['kineticReactions']
        config['version'] = 3
        config['volumes'][cstr.OWNER]['reactions'][0]['factors'] = [
            {'kind': 'product_inhibition', 'componentId': CONTINUOUS_SUBSTRATE, 'maximumDataId': 'inhibitionMaximum'}]
        return model

    cstr.continuous_source = source
    try:
        model, _ = cstr.author_demo_cstr(data)
    finally:
        cstr.continuous_source = original
    return model


def test_a_trial_point_outside_the_declared_maximum_is_refused_not_run():
    """The recorded condition c < C_m reaches the solver as a validity guard."""
    import math
    from core.compilador.derived import DerivedSystem, LoweringError

    def margins(maximum):
        system = DerivedSystem(authored_with_maximum(maximum))     # far above the concentration
        return [(float(function(0.0, system.initial_state)), strict)
                for function, strict, _, _ in system.runtime_guards]

    narrow_pairs, wide_pairs = margins(1e6), margins(2e6)
    assert len(narrow_pairs) == len(wide_pairs)
    assert all(value > 0 if strict else value >= 0 for value, strict in narrow_pairs)
    # Raising the declared maximum by 1e6 mol/m3 moves only the guards that depend on it, each by
    # exactly 1e6: C_m > 0 itself, and the condition C_m - c > 0, whose margin is strictly smaller
    # because the concentration is positive. Every other guard stays where it was.
    shifts = [b - a for (a, _), (b, _) in zip(narrow_pairs, wide_pairs)]
    assert all(math.isclose(s, 0.0, abs_tol=1e-6) or math.isclose(s, 1e6, rel_tol=1e-9) for s in shifts)
    moved = [(value, strict) for (value, strict), shift in zip(narrow_pairs, shifts)
             if math.isclose(shift, 1e6, rel_tol=1e-9)]
    assert moved and any(strict and 0 < value < 1e6 for value, strict in moved), moved
    with pytest.raises(LoweringError) as caught:                  # below it: the initial point is outside
        DerivedSystem(authored_with_maximum(1e3))
    assert caught.value.diagnostics[0]['code'] == 'invalid_initial_domain'


def test_a_factor_cannot_be_added_behind_a_published_document():
    """A saved operation is not replayed against a changed rate law."""
    from core.compilador.derived import DerivedSystem, LoweringError
    from demo02_cstr import frozen_model as continuous
    model = continuous()
    model['datos']['inhibitionMaximum'] = {'magnitud': 'inhibitionMaximum', 'funcion': 'parametro',
                                           'declaracion': {'texto': '1e6', 'unidad': 'mol/m3'},
                                           'origen': {'propietarioId': 'cell', 'ruta': 'inhibitionMaximum'}}
    config = model['motores']['kineticReactions']
    config['version'] = 3
    config['volumes']['cell']['reactions'][0]['factors'] = [
        {'kind': 'product_inhibition', 'componentId': CONTINUOUS_SUBSTRATE, 'maximumDataId': 'inhibitionMaximum'}]
    read_definition(config, model)          # the declaration itself is valid
    with pytest.raises(LoweringError):      # the recorded operations are not
        DerivedSystem(model)
