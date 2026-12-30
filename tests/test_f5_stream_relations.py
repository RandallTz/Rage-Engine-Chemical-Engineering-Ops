"""A reacting package volume is compared with its declared streams, sources and masses before it runs.

Each altered row below keeps every balance valid and the structure solvable, and used to return a wrong
result as solved, or a refusal that did not name the row. Independent review of F5, 28 December 2026.
"""
import copy

import numpy as np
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
    (FEED, 2, lambda s, _: '0', 'stream_composition_mismatch'),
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


# --- correct relations in another form, closed streams, more feeds and reversed streams ------------------------
X = lambda q, i: q(C.f(f'phase_x_{i}__region__V'))
M = lambda q, i: q(sp.Symbol(f'molar_mass_{i}__region', real=True))
N = lambda q, i: q(C.f(f'n_{i}__region'))
CONTENTS = lambda q: '(' + '+'.join(N(q, j) for j in range(1, 5)) + ')'


def rates(case):
    system = compiled(case)
    return np.array(system.rhs(0., system.initial()), float)[:len(system.states)]


@pytest.fixture(scope='module')
def usual(opened):
    return rates(opened)


def restated(monkeypatch, laws):
    """Record other expressions {(stream, component or 'h'): right(q, i)} for the same stream relations."""
    original = second_law_inputs.PinnedAuthor.relation
    seen = []

    def relation(self, left, right, reason, *arguments, **keywords):
        for (stream, item), law in laws.items():
            for i in range(1, 5):
                if left == self.quantity(C.f(f'q__{stream}__{i}')) and item in ('q', i) or item == 'h' and left == self.quantity(C.f('energy_average_0__' + stream)):
                    right = law(self.quantity, i)
                    seen.append(right)
                    break
        return original(self, left, right, reason, *arguments, **keywords)
    monkeypatch.setattr(second_law_inputs.PinnedAuthor, 'relation', relation)
    return seen


@pytest.mark.parametrize('laws', [
    {('feed', 4): lambda q, i: '0'},
    {('product', 'q'): lambda q, i: f'{N(q, i)}*productRate/{CONTENTS(q)}*{M(q, i)}',
     ('product', 'h'): lambda q, i: q(C.f('phase_h__region__V')) + '/(' + '+'.join(f'{X(q, j)}*{M(q, j)}' for j in range(1, 5)) + ')'},
    {('product', 'q'): lambda q, i: f'0.25*productRate*{X(q, i)}*{M(q, i)}+0.75*{N(q, i)}*{M(q, i)}*productRate/{CONTENTS(q)}'},
    {('feed', 'h'): lambda q, i: q(C.f('inlet_molar_enthalpy__feed')) + '/' + q(C.f('inlet_molar_mass__feed'))},
], ids=['absent species with flow 0', 'outlet by n over the total', 'outlet in two terms', 'molar feed enthalpy'])
def test_a_correct_relation_in_another_form_gives_the_same_rates(opened, usual, laws, monkeypatch):
    seen = restated(monkeypatch, laws)
    assert np.allclose(rates(opened), usual, rtol=1e-9, atol=1e-12) and seen


def closed_outlet(enthalpy=None):
    return {'id': 'bypass', 'law': lambda q, i: '0', 'enthalpy': enthalpy}


def test_a_closed_outlet_needs_no_enthalpy_law(opened, usual):
    assert np.allclose(rates({**opened, 'moreStreams': [closed_outlet()]}), usual, rtol=1e-12)


def test_an_enthalpy_that_stays_without_a_flow_is_refused(opened, monkeypatch):
    average = C.f('energy_average_0__bypass')
    original = second_law_inputs.PinnedAuthor.relation

    def relation(self, left, right, reason, *arguments, **keywords):
        if reason == 'Adiabatic boundary':
            right = 'feedRate*' + self.quantity(average)
        return original(self, left, right, reason, *arguments, **keywords)
    monkeypatch.setattr(second_law_inputs.PinnedAuthor, 'relation', relation)
    found = refusal({**opened, 'moreStreams': [closed_outlet()]})
    assert (found['code'], found['streamId']) == ('stream_law_unverified', 'bypass')


def test_two_feeds_add_their_own_material_and_enthalpy(opened, usual):
    feed = {'T': 450., 'P': 1e4, 'z': [.2, .5, .2, .1]}
    second = {'id': 'feed2', 'feed': feed, 'data': {'secondRate': (.03, 'kg/s')},
              'law': lambda q, i: 'secondRate*' + q(C.f(f'inlet_mass_fraction_{i}__feed2')), 'enthalpy': lambda q: q(C.f('inlet_specific_enthalpy__feed2'))}
    # Independent: b = n_others + C n_K with C = -nu_others/nu_K, and the ideal-gas enthalpy with formation reference.
    masses = [C.L.data.especie(c).M for c in opened['species']]
    flow = .03 / np.dot(feed['z'], masses) * np.array(feed['z'])
    (k,), nu = opened['extentSpecies'], np.array(opened['nu'][0], float)
    expected = [flow[j] - nu[j] / nu[k] * flow[k] for j in range(4) if j != k]
    enthalpy = sum(n * float(C.L.gas_enthalpy_molar(c, C.L.mp.mpf(feed['T']))) for n, c in zip(flow, opened['species']))
    assert np.allclose(rates({**opened, 'moreStreams': [second]}) - usual, [*expected, enthalpy], rtol=1e-7, atol=1e-10)


@pytest.mark.parametrize('stream, key', [('feed', 'rate'), ('product', 'product')])
def test_data_that_reverse_a_stream_are_refused(opened, stream, key):
    found = refusal({**opened, 'feed': {**opened['feed'], key: -.05}})
    assert (found['code'], found['streamId']) == ('stream_direction_reversed', stream)
    if key == 'rate':
        compiled({**opened, 'feed': {**opened['feed'], key: 0.}})      # a rate of zero is not reversed


def second_feed(case, rates_, law='rA-rB-rC', unit='kg/s'):
    """A second feed in the state of the first one, with a rate written in data (and in the pressure P, a datum here)."""
    pressure = lambda q: q(C.f('P__region'))
    feed = {key: case['feed'][key] for key in 'TPz'}
    return {**case, 'moreStreams': [{'id': 'feed2', 'feed': feed, 'data': {name: (value, unit) for name, value in zip(('rA', 'rB', 'rC'), rates_)},
                                     'law': lambda q, i: '(' + law.replace('PP', pressure(q)) + ')*' + q(C.f(f'inlet_mass_fraction_{i}__feed2')),
                                     'enthalpy': lambda q: q(C.f('inlet_specific_enthalpy__feed2'))}]}


@pytest.mark.parametrize('data', [(.34, .01, .33), (.17, .04, .13)])
def test_a_rate_that_is_zero_in_decimals_is_not_reversed(opened, usual, data):
    assert np.allclose(rates(second_feed(opened, data)), usual, rtol=1e-12)


def test_a_rate_of_zero_is_admitted_for_the_only_feed(opened):
    compiled({**second_feed(opened, (.34, .01, .33)), 'feed': {**opened['feed'], 'rate': 0.}})


def one_way(rate, shift, function):
    """A second feed that only enters; `shift` = 1 gives every component the fraction of the next one."""
    flow = {'max': f'max({rate},0*rA)', 'abs': f'(({rate}+abs({rate}))/2)'}[function]
    return lambda q, i: flow + '*' + q(C.f(f'inlet_mass_fraction_{(i - 1 + shift) % 4 + 1}__feed2'))


def with_law(case, law, rA, rB):
    feed = {k: case['feed'][k] for k in 'TPz'}
    return {**case, 'moreStreams': [{'id': 'feed2', 'feed': feed, 'data': {'rA': (rA, 'kg/s'), 'rB': (rB, 'kg/s')}, 'law': law,
                                     'enthalpy': lambda q: q(C.f('inlet_specific_enthalpy__feed2'))}]}


# The same flow of 0.03 kg/s written as rA - rB and as rB - rA: one of them is negative at any generic state.
@pytest.mark.parametrize('rate, rA, rB', [('(rA-rB)', .05, .02), ('(rB-rA)', .02, .05)])
@pytest.mark.parametrize('function', ['max', 'abs'])
def test_a_one_way_feed_is_compared_where_it_flows(opened, rate, rA, rB, function):
    assert refusal(with_law(opened, one_way(rate, 1, function), rA, rB))['code'] == 'stream_composition_mismatch'


def test_a_correct_one_way_feed_is_admitted_however_its_rate_is_written(opened):
    plain = rates(with_law(opened, lambda q, i: '(rA-rB)*' + q(C.f(f'inlet_mass_fraction_{i}__feed2')), .05, .02))
    for rate, rA, rB in (('(rA-rB)', .05, .02), ('(rB-rA)', .02, .05)):
        assert rates(with_law(opened, one_way(rate, 0, 'abs'), rA, rB)) == pytest.approx(plain, rel=1e-12)


@pytest.mark.parametrize('rate, rA, rB', [('(rA-rB)', .05, .02), ('(rB-rA)', .02, .05)])
def test_a_feed_that_would_return_with_the_state_of_the_region_is_admitted(opened, rate, rA, rB):
    def law(q, i):
        back = f"{q(C.f(f'phase_x_{i}__region__V'))}*{M(q, i)}/{q(C.f('phase_M__region__V'))}"
        return f"(({rate}+abs({rate}))/2)*{q(C.f(f'inlet_mass_fraction_{i}__feed2'))}+(({rate}-abs({rate}))/2)*{back}"
    compiled(with_law(opened, law, rA, rB))


def fraction_of(shift=0):
    return lambda q, i: q(C.f(f'inlet_mass_fraction_{(i - 1 + shift) % 4 + 1}__feed2'))


# A regime that needs a large ratio of the data: also when the bound data do not select it, because the data can change.
@pytest.mark.parametrize('rA, rB', [(.05, .01), (.05, .04)])
def test_a_wrong_part_of_a_law_with_several_regimes_is_refused(opened, rA, rB):
    right, wrong = fraction_of(), fraction_of(1)
    for second in ('max(rA-4*rB,0*rA)', '((rA-4*rB)+((rA-4*rB)^2)^(1/2))'):
        law = lambda q, i: f'max(rA-rB,0*rA)*{right(q, i)}+{second}*{wrong(q, i)}'
        assert refusal(with_law(opened, law, rA, rB))['code'] == 'stream_composition_mismatch'


@pytest.mark.parametrize('rate', ['max(rA-4*rB,0*rA)', '(rA-4*rB)', '(max(rA-rB,0*rA)+max(rA-4*rB,0*rA))'])
def test_a_correct_law_that_needs_a_large_ratio_of_the_data_is_admitted(opened, rate):
    assert np.isfinite(rates(with_law(opened, lambda q, i: rate + '*' + fraction_of()(q, i), .05, .01))).all()
    assert refusal(with_law(opened, lambda q, i: rate + '*' + fraction_of(1)(q, i), .05, .01))['code'] == 'stream_composition_mismatch'


def test_a_feed_that_never_flows_is_not_admitted_unchecked(opened):
    law = lambda q, i: '((rA+rB)-abs(rA+rB))*' + q(C.f(f'inlet_mass_fraction_{i}__feed2'))
    assert refusal(with_law(opened, law, .05, .02))['code'] == 'stream_law_unverified'


def test_a_small_reversal_is_still_refused(opened):
    found = refusal(second_feed(opened, (.34, .01, .3300001)))
    assert (found['code'], found['streamId']) == ('stream_direction_reversed', 'feed2')


def test_a_flow_that_is_not_real_is_refused_at_its_stream(opened):
    """The root law of a valve with the source pressure rA below the pressure of the region, both given by data."""
    law = 'rC*(rB*(rA-PP))^(1/2)/rB'
    case = second_feed(opened, (5e3, 1e5, 1e-5), law, 'Pa')
    case['moreStreams'][0]['data']['rC'] = (1e-5, 'kg/s')
    found = refusal(case)
    assert (found['code'], found['streamId']) == ('stream_rate_undefined', 'feed2')
    case['moreStreams'][0]['data']['rA'] = (2e4, 'Pa')
    compiled(case)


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


def prescribed_region(inputs, monkeypatch, flows, declared, rate):
    """The ideal-gas region at prescribed T and P with one feed of `flows` mol/mol and an outlet that draws the contents."""
    from core.compilador.derived_graph import source_signature
    from derived_closure_inputs import _datum
    source, original, seen, isolated = inputs.thermal_source, SharedAuthor.append, [], []

    def thermal_source(owners):
        model = source(owners)
        for name in ('feed', 'product'):
            stream = {'id': name, 'desde': None if name == 'feed' else 'gas', 'hasta': 'gas' if name == 'feed' else None, 'componenteIds': [1, 2, 3, 4],
                      'mecanismo': 'convectivo', 'constante': False, 'materia': {'modo': 'por_componente', 'base': 'masica', 'caudalIds': {}}}
            if name == 'feed' and declared:
                stream['estadoExterior'] = {
                    'temperaturaId': _datum(model, 'feed.T', 800, 'K', 'frontera'), 'presion': {'tipo': 'dato', 'datoId': _datum(model, 'feed.P', 1e5, 'Pa', 'frontera')},
                    'composicion': {'base': 'molar', 'fracciones': {str(i): x for i, x in enumerate(declared, 1)}}}
            model['corrientes'].append(stream)
        return model

    def append(self, kind, family='matter', **fields):
        q = self.quantity
        if kind == 'divide' and len(seen) < 4:
            i = len(seen) + 1
            if i == 1:
                original(self, 'declare_symbol', name='feedMolar', unit='mol/s')
                original(self, 'declare_symbol', name='productRate', unit='1/s')
            mass, key = fields['right'], fields['sources'][0]
            for name, law in [('feed', f'feedMolar*{flows[i - 1]}*{mass}'), ('product', f"productRate*{q(C.f(f'n_{i}__gas'))}*{mass}")]:
                flow = q(C.f(f'q__{name}__{i}'))
                relation = original(self, 'declare_relation', left=flow, right=law, reason='Component flow', relationKind='constitutive')
                key = original(self, 'substitute', sources=[key], relation=relation, symbol=flow)
            seen.append(original(self, 'expand', sources=[original(self, 'divide', sources=[key], right=mass)]))
            return seen[-1]
        if kind == 'declare_relation' and 'integrated reaction rate' in fields['reason']:      # r is isolated from the balance of the extent species
            isolated.append({'quantityId': fields['left'], 'equationId': original(self, 'isolate', sources=[seen[3]], symbol=fields['left'])})
            return isolated[0]['equationId']
        key = original(self, kind, family, **fields)
        return original(self, 'expand', sources=[key]) if kind == 'combine' and len(seen) == 4 else key
    with monkeypatch.context() as patch:
        patch.setattr(inputs, 'thermal_source', thermal_source)
        patch.setattr(SharedAuthor, 'append', append)
        model = inputs.author(state_width=.12)
    model = model if isinstance(model, dict) else model[0]
    selection = model['motores']['derivedExecution']
    selection['reconstructions'] += isolated
    selection['parameters'].update(feedMolar=_datum(model, 'feedMolar', rate, 'mol/s'), productRate=_datum(model, 'productRate', .025, '1/s'))
    selection['sourceSignature'] = source_signature(model)
    return model


@pytest.mark.parametrize('flows, declared, rate, code', [
    ([.5, .5, 0, 0], (.5, .5, 0., 0.), .1, None),
    ([.8, .2, 0, 0], (.5, .5, 0., 0.), .1, 'stream_composition_mismatch'),
    ([.5, .4, .1, 0], (.5, .5, 0., 0.), .1, 'stream_composition_mismatch'),
    ([.8, .2, 0, 0], None, .1, None),
    ([.5, .5, 0, 0], (.5, .5, 0., 0.), -.1, 'stream_direction_reversed'),
], ids=['declared', 'another composition', 'a species declared absent', 'nothing declared', 'reversed'])
def test_a_feed_at_prescribed_temperature_and_pressure_has_its_declared_composition(flows, declared, rate, code, monkeypatch):
    import equilibrium_reaction_inputs as inputs
    from core.modelo import leer_modelo_comun
    model = leer_modelo_comun(prescribed_region(inputs, monkeypatch, flows, declared, rate))
    if code is None:
        DerivedSystem(model)
        return
    with pytest.raises(LoweringError) as error:
        DerivedSystem(model)
    assert (error.value.diagnostics[0]['code'], error.value.diagnostics[0]['streamId']) == (code, 'feed')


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
        patch.setattr(stream_relations, 'check_package_streams', lambda system: None)
        steady = prepare_steady_transform(model)
        steady = steady.get('model', steady) if isinstance(steady, dict) else steady
        SteadySystem(copy.deepcopy(steady))
    with pytest.raises(LoweringError) as error:
        SteadySystem(copy.deepcopy(steady))
    assert error.value.diagnostics[0]['code'] == 'stream_enthalpy_mismatch'


def test_a_product_absent_from_the_feed_may_have_the_flow_zero(monkeypatch):
    from demo02_cstr import author_demo_cstr
    system = DerivedSystem(author_demo_cstr()[0])
    expected = np.array(system.rhs(0., system.initial()), float)
    original, seen = SharedAuthor.append, []

    def append(self, kind, family='matter', **fields):
        if kind == 'declare_relation' and KINETIC_FEED in fields.get('reason', ''):
            seen.append(fields['right'])
            if len(seen) > 2:
                fields['right'] = '0'
        return original(self, kind, family, **fields)
    monkeypatch.setattr(SharedAuthor, 'append', append)
    system = DerivedSystem(author_demo_cstr()[0])
    assert len(seen) == 4 and np.array_equal(np.array(system.rhs(0., system.initial()), float), expected)


def test_a_negative_feed_of_a_kinetic_reactor_is_refused_in_both_routes(monkeypatch):
    from core.compilador.steady import SteadySystem
    from core.modelo.steady_transform import prepare_steady_transform
    from demo02_cstr import author_demo_cstr, demo_data
    model, _ = author_demo_cstr(dict(demo_data(), feed=-1e-3))
    code = lambda route, m: pytest.raises(LoweringError, route, copy.deepcopy(m)).value.diagnostics[0]['code']
    assert code(DerivedSystem, model) == 'stream_direction_reversed'
    steady = prepare_steady_transform(author_demo_cstr()[0])['model']
    SteadySystem(copy.deepcopy(steady))
    rate = next(d for d in steady['motores']['derivedExecution']['parameters'].values() if d.endswith('.F'))
    steady['datos'][rate]['declaracion']['texto'] = '-0.001'
    assert code(SteadySystem, steady) == 'stream_direction_reversed'


def two_phase_reactor(monkeypatch, factor):
    """Toluene + methanol = ethanol + benzene with vapour and liquid; the outlet draws the whole contents."""
    import derived_reactor_inputs as R
    from core.modelo import leer_modelo_comun
    from core.modelo.equation_workbench import build
    from core.compilador.derived_graph import source_signature
    from core.mathematics.dimensions import catalog
    owner, f = R.OWNER, lambda name: sp.Function(name)(R.T)
    monkeypatch.setattr(R, 'SPECIES', ('108-88-3', '67-56-1', '64-17-5', '71-43-2'))
    monkeypatch.setattr(R, 'ELEMENTS', {'C': (7, 1, 2, 6), 'H': (8, 4, 6, 6), 'O': (0, 1, 1, 0)})
    source, original = R.reactor_model, SharedAuthor.append

    def opened_model(*arguments, **keywords):
        model = source(*arguments, **keywords)
        model['corrientes'] = [{'id': 'out', 'desde': owner, 'hasta': None, 'componenteIds': [1, 2, 3, 4], 'mecanismo': 'convectivo', 'constante': False,
                                'materia': {'modo': 'por_componente', 'base': 'masica', 'caudalIds': {}}}]
        return leer_modelo_comun(model)
    laws, last = {}, []

    def append(self, kind, family='matter', **fields):
        key = original(self, kind, family, **fields)
        q = self.quantity
        mass = lambda i: f"{q(f(f'amount_{i}__{owner}'))}*{q(sp.Symbol(f'molar_mass_{i}__{owner}', real=True))}"
        apply = lambda key, relation, name, family: original(self, 'substitute', family, sources=[key], relation=relation, symbol=q(f(name)))
        declare = lambda name, right, family, reason: original(self, 'declare_relation', family, left=q(f(name)), right=right, reason=reason, relationKind='constitutive')
        if kind == 'substitute' and '.amount.' in fields['relation']:
            last[:] = [int(fields['relation'][-1])]
        elif kind == 'expand' and last:
            i = last.pop()
            if i == 1:
                original(self, 'declare_symbol', 'matter', name='outRate', unit='1/s')
            laws[i] = declare(f'q__out__{i}', f'outRate*{mass(i)}', 'matter', 'Outlet with the overall composition')
            key = apply(key, laws[i], f'q__out__{i}', 'matter')
        elif kind == 'substitute' and family == 'energy':
            total = '(' + '+'.join(map(mass, laws)) + ')'
            for i in laws:
                key = apply(key, laws[i], f'q__out__{i}', 'energy')
            for k, right in enumerate([factor + q(f('U__' + owner)), q(f('P__' + owner)) + '*' + q(f('V__' + owner))]):
                name = f'energy_average_{k}__out'
                key = apply(key, declare(name, right + '/' + total, 'energy', 'Enthalpy of the contents'), name, 'energy')
        return key
    with monkeypatch.context() as patch:
        patch.setattr(R, 'reactor_model', opened_model)
        patch.setattr(SharedAuthor, 'append', append)
        model = R.author_reactor(dict(R.REACTOR, n0=(5., 2., 2., 2.), T0=340., V=.01), journal_extra=('liquid_formation_reference',),
                                 policy={'cantidad': 'sin_restriccion', 'cambioInterno': 'permitido', 'evaluacion': 'equilibrio_estable'})
    model = model[0] if isinstance(model, tuple) else model
    graph, selection = build(model), model['motores']['derivedExecution']
    names = {str(v): k for k, v in {**catalog(graph.graph, graph.units), **graph.introduced}.items()}
    selection['parameters'].pop(names[f'P__{owner}(t)'])
    selection['parameters'][names['outRate']] = R._datum(model, 'outRate', .001, '1/s')
    selection['sourceSignature'] = source_signature(model)
    return leer_modelo_comun(model)


def test_an_outlet_may_draw_the_whole_contents_of_a_two_phase_reactor(monkeypatch):
    """Admission only: the equilibrium-limit check of a kinetic result still covers one phase."""
    DerivedSystem(two_phase_reactor(monkeypatch, ''))


def test_the_contents_of_a_two_phase_reactor_leave_with_their_own_enthalpy(monkeypatch):
    with pytest.raises(LoweringError) as error:
        DerivedSystem(two_phase_reactor(monkeypatch, '1.01*'))
    assert error.value.diagnostics[0]['code'] == 'stream_enthalpy_mismatch'


def test_component_flows_given_as_data_must_have_the_declared_composition():

    generic = [(None, sp.Float(2)), (None, sp.Float(3))]
    weights = [sp.Float('.3'), sp.Float('.7')]
    stream_relations.check_composition('feed', generic, weights, 'w', ([2., 3.], [.4, .6]))
    with pytest.raises(LoweringError):
        stream_relations.check_composition('feed', generic, weights, 'w', ([2., 3.], [.5, .5]))
