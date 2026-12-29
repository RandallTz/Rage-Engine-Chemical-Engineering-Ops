"""A reacting package volume is compared with its declared streams, sources and masses before it runs.

Each altered row below keeps every balance valid and the structure solvable, and used to return a wrong
result as solved, or a refusal that did not name the row. Independent review of F5, 28 December 2026.
"""
import copy

import pytest
import sympy as sp

import coupled_equilibrium_inputs as C
import second_law_inputs
from core.compilador import stream_relations
from core.compilador.derived import DerivedSystem
from core.compilador.derived_graph import LoweringError
from derived_closure_inputs import SharedAuthor

FEED, OUTLET, ENTHALPY = 'Prescribed feed rate', 'The outlet draws', 'Stream specific enthalpy'
SOURCE, MASS = 'Uniform stoichiometric source density', 'Mass from the amount'


def altered(monkeypatch, author, reason, position, change):
    """Record the same deduction with the right side of one declared relation changed."""
    original, seen = author.append, []

    def append(self, kind, family='matter', **fields):
        if kind == 'declare_relation' and reason in fields.get('reason', ''):
            seen.append(fields['right'])
            if len(seen) == position:
                fields['right'] = change(fields['right'], seen)
        return original(self, kind, family, **fields)
    monkeypatch.setattr(author, 'append', append)
    return seen


def compiled(case):
    return DerivedSystem(copy.deepcopy(C.author(case)[0]))


def refusal(case):
    with pytest.raises(LoweringError) as error:
        compiled(case)
    return error.value.diagnostics[0]


@pytest.fixture(scope='module')
def opened():
    case = C.vapour(1, False, horizon=.05, samples=2, rtol=1e-7)
    case['feed'] = C.feed_of(case, [.1, .6, .3, 0.], 390., .6, .5)
    return C.with_trajectory_boxes(case, C.open_reference(case), width=.05)


def fraction(row):
    return row.split('*')[1]


@pytest.mark.parametrize('reason, position, change, code', [
    (ENTHALPY, 1, lambda s, _: '0*' + s, 'stream_enthalpy_mismatch'),
    (ENTHALPY, 1, lambda s, _: '1.1*' + s, 'stream_enthalpy_mismatch'),
    (ENTHALPY, 1, lambda s, _: s + '*(1+feedRate/(10^8*feedRate))', 'stream_enthalpy_mismatch'),
    (ENTHALPY, 2, lambda s, _: '2*' + s, 'stream_enthalpy_mismatch'),
    (FEED, 2, lambda s, seen: s.replace(fraction(s), fraction(seen[0])), 'stream_composition_mismatch'),
    (FEED, 2, lambda s, _: '0*' + s, 'stream_composition_mismatch'),
    (OUTLET, 3, lambda s, _: '0*' + s, 'stream_composition_mismatch'),
    (OUTLET, 2, lambda s, _: '-' + s, 'stream_composition_mismatch'),
    (OUTLET, 1, lambda s, _: '2*' + s, 'stream_composition_mismatch'),
    (OUTLET, 2, lambda s, _: s + '+feedRate*10^(-6)', 'stream_composition_mismatch'),
    (MASS, 2, lambda s, _: '2*' + s, 'reaction_mass_relation_mismatch'),
    (SOURCE, 6, lambda s, _: s.replace('2*', '1*', 1), 'reaction_source_mismatch'),
], ids=['feed enthalpy zero', 'feed enthalpy x1.1', 'feed enthalpy offset', 'outlet enthalpy x2', 'feed 2 with fraction 1', 'feed 2 zero',
        'outlet 3 zero', 'outlet 2 reversed', 'outlet 1 x2', 'outlet 2 offset', 'mass relation x2', 'source coefficient'])
def test_an_altered_relation_of_an_open_region_is_refused_and_named(opened, reason, position, change, code, monkeypatch):
    seen = altered(monkeypatch, second_law_inputs.PinnedAuthor, reason, position, change)
    found = refusal(opened)
    assert len(seen) >= position and found['code'] == code
    assert found['equationId'].startswith('operation.')
    if code.startswith('stream_'):
        assert found['streamId'] == ('product' if reason == OUTLET or (reason, position) == (ENTHALPY, 2) else 'feed')


@pytest.mark.parametrize('missing', ['the formation reference', 'the flow work'])
def test_an_enthalpy_of_another_reference_or_property_is_refused(opened, missing, monkeypatch):
    original = C._energy

    def energy(d, *arguments):
        d.add('declare_symbol', name='feedEnthalpy', unit='J/kg')
        internal = d.q(C.f('phase_u__region__V'))
        change = ((lambda s, _: 'feedEnthalpy') if missing == 'the formation reference' else (lambda s, _: internal + '/' + s.split('/')[1]))
        altered(monkeypatch, second_law_inputs.PinnedAuthor, ENTHALPY, 1 if missing == 'the formation reference' else 2, change)
        return original(d, *arguments)
    monkeypatch.setattr(C, '_energy', energy)
    assert refusal(opened)['code'] == 'stream_enthalpy_mismatch'


def test_the_energy_balance_uses_the_flows_of_the_component_balances(opened, monkeypatch):
    original = C._energy

    def energy(d, case, flows):
        other = d.author.relation(d.q(C.f('q__feed__1')), '2*feedRate*' + d.q(C.f('inlet_mass_fraction_1__feed')), 'Another law', kind='constitutive')
        return original(d, case, {**flows, ('feed', 1): other})
    monkeypatch.setattr(C, '_energy', energy)
    assert refusal(opened)['code'] == 'stream_law_conflict'


def leaking(monkeypatch):
    original = C._balances

    def balances(d, *arguments):
        d.add('declare_symbol', name='leakRate', unit='kg/s')
        return original(d, *arguments)
    monkeypatch.setattr(C, '_balances', balances)
    altered(monkeypatch, second_law_inputs.PinnedAuthor, SOURCE, 1, lambda s, _: s + '+leakRate/' + s.split('/')[-1])


def test_a_closed_region_cannot_create_mass(monkeypatch):
    case = C.vapour(1, True)
    case = C.with_boxes(case, C.equilibrium_reference(case)[0])
    leaking(monkeypatch)
    model, _, _ = C.author(case)
    code = lambda: pytest.raises(LoweringError, DerivedSystem, copy.deepcopy(model)).value.diagnostics[0]['code']
    assert code() == 'reaction_source_mismatch'
    # The executed rates are compared too, whatever the recorded source rows say.
    laws = stream_relations.Probe.laws
    monkeypatch.setattr(stream_relations.Probe, 'laws', lambda self, q: [] if str(q).startswith(('g__', 'c__')) else laws(self, q))
    assert code() == 'reaction_coordinate_not_conserved'


@pytest.mark.parametrize('phase, reason, change, code', [
    ('liquid', 'Define mass from molar amount', lambda s, _: '2*' + s, 'reaction_mass_relation_mismatch'),
    ('gas', 'Define mass from molar amount', lambda s, _: '2*' + s, 'reaction_source_mismatch'),
    ('gas', SOURCE, lambda s, _: s + '+leakRate/' + s.split('/')[-1], 'reaction_source_mismatch'),
], ids=['mass relation x2, package liquid', 'mass relation x2, ideal gas', 'created mass'])
def test_a_region_with_prescribed_temperature_and_pressure_has_the_same_material_checks(phase, reason, change, code, monkeypatch):
    """Its molar masses are data of the Model, possibly rounded: more than 1 % from the package is refused.
    The ideal_gas provider has no molar masses; there the unbalanced source shows the error."""
    import equilibrium_reaction_inputs as inputs
    import equilibrium_reaction_liquid_inputs as liquid_inputs
    from derived_closure_inputs import _datum
    from core.compilador.derived_graph import source_signature
    from core.modelo import leer_modelo_comun

    def compiled_region():
        model = inputs.author() if phase == 'gas' else liquid_inputs.esterification()
        model = model if isinstance(model, dict) else model[0]
        if 'leakRate' in str(model['motores']['equationWorkbench']):
            model['motores']['derivedExecution']['parameters']['leakRate'] = _datum(model, 'leak', .005, 'kg/s')
            model['motores']['derivedExecution']['sourceSignature'] = source_signature(model)
        return DerivedSystem(leer_modelo_comun(model))
    compiled_region()
    author = inputs.SharedAuthor
    original, seen = author.relation, []

    def relation(self, left, right, why, *arguments, **keywords):
        if reason in why:
            seen.append(right)
            if len(seen) == 1:
                if 'leakRate' in change(right, seen):
                    self.append('declare_symbol', name='leakRate', unit='kg/s')
                right = change(right, seen)
        return original(self, left, right, why, *arguments, **keywords)
    monkeypatch.setattr(author, 'relation', relation)
    with pytest.raises(LoweringError) as error:
        compiled_region()
    assert error.value.diagnostics[0]['code'] == code


# --- open kinetic volumes: the same comparison -----------------------------------------------------------------
KINETIC_FEED, KINETIC_ENTHALPY = 'Prescribed feed rate', 'Inlet stream specific enthalpy'


@pytest.mark.parametrize('reason, position, change, code', [
    (KINETIC_ENTHALPY, 1, lambda s, _: '1.001*' + s, 'stream_enthalpy_mismatch'),
    ('draws the donor liquid', 1, lambda s, _: '1.001*' + s, 'stream_enthalpy_mismatch'),
    (KINETIC_FEED, 2, lambda s, _: '1.01*' + s, 'stream_composition_mismatch'),
], ids=['feed enthalpy', 'outlet enthalpy', 'feed 2'])
def test_an_open_kinetic_reactor_is_compared_with_its_streams(reason, position, change, code, monkeypatch):
    """Before this check the first row was solved, with T(600 s) = 333.01 K in place of 333.94 K."""
    from demo02_cstr import author_demo_cstr
    altered(monkeypatch, SharedAuthor, reason, position, change)
    model, _ = author_demo_cstr()
    with pytest.raises(LoweringError) as error:
        DerivedSystem(model)
    assert error.value.diagnostics[0]['code'] == code


def test_the_steady_route_makes_the_same_comparison(monkeypatch):
    from core.compilador.steady import SteadySystem
    from core.modelo.steady_transform import prepare_steady_transform
    from demo02_cstr import author_demo_cstr
    altered(monkeypatch, SharedAuthor, KINETIC_ENTHALPY, 1, lambda s, _: '1.001*' + s)
    model, _ = author_demo_cstr()
    with monkeypatch.context() as patch:
        patch.setattr(stream_relations, 'check_kinetic_streams', lambda system: None)
        steady = prepare_steady_transform(model)
        steady = steady.get('model', steady) if isinstance(steady, dict) else steady
        SteadySystem(copy.deepcopy(steady))
    with pytest.raises(LoweringError) as error:
        SteadySystem(copy.deepcopy(steady))
    assert error.value.diagnostics[0]['code'] == 'stream_enthalpy_mismatch'


def test_component_flows_given_as_data_must_have_the_declared_composition():

    generic = [(None, sp.Float(2)), (None, sp.Float(3))]
    weights = [sp.Float('.3'), sp.Float('.7')]
    stream_relations.check_composition('feed', generic, weights, 'w', ([2., 3.], [.4, .6]))
    with pytest.raises(LoweringError):
        stream_relations.check_composition('feed', generic, weights, 'w', ([2., 3.], [.5, .5]))
