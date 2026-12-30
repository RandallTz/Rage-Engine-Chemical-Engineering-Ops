"""F5: whatever takes the place of a thermodynamic quantity of a reaction region is compared with the executed phase.

The run reads `DerivedSystem.replacements`. These tests put a false or a true expression there through every route that the
Model offers (a row in any arrangement, an operation on it, a name of the author, a fundamental row, a datum), in every
kind of region, and check the refusal or the published value."""
import copy
import functools

import numpy as np
import pytest
import sympy as sp

import equilibrium_reaction_liquid_inputs as L
import standard_potential_inputs as S
import test_f5_rigid_eos as R
from core.compilador.derived import DerivedSystem, resolve_system
from core.compilador.derived_graph import LoweringError, source_signature
from derived_closure_inputs import _datum

t = sp.Symbol('t', real=True)
RT = 'gasConstant*{T}'
VALUES = {      # quantity: a false expression, unit
    'mu_1': ('3*' + RT, 'J/mol'), 'S': ('{N}*gasConstant', 'J/K'), 'G': ('3*{N}*' + RT, 'J'), 'U': ('3*{N}*' + RT, 'J'), 'H': ('3*{N}*' + RT, 'J'),
    'standard': ('3*' + RT, 'J/mol'), 'gamma': ('2*{T}/{T}', '1'), 'u_mean': ('3*{N}*' + RT + '/{M}', 'J/kg'), 'mu_phase_1': ('3*' + RT, 'J/mol')}
NAMES = ('T', 'P', 'V', 'U', 'H', 'S', 'G', 'u_mean', *(p + str(i) for p in ('n_', 'mu_', 'mu_phase_') for i in range(1, 5)))
REGIONS = {k: v for k, v in R.REGIONS.items() if 'heat' not in k}
OWNED = {'isobaric': {'H'}, 'rigid': {'U'}, 'Peng': {'U'}}      # the energy coordinate that the run integrates


@functools.lru_cache(maxsize=None)
def _model(region):
    return REGIONS[region][0]()


class Author:
    def __init__(self, model, owner):
        self.model = copy.deepcopy(model)
        self.a = L._SharedAuthor(self.model); self.a.definition = copy.deepcopy(self.model['motores']['equationWorkbench']); self.a.refresh()
        self.execution, self.ids = self.model['motores']['derivedExecution'], {}
        for name in NAMES:
            try:
                self.ids[name] = self.a.quantity(sp.Function(name + '__' + owner)(t))
            except StopIteration:
                pass
        known = {str(q.func): q for q in self.a.result.introduced.values() if isinstance(q, sp.core.function.AppliedUndef)}
        for name, functions in {'standard': ('standardPotential1', 'pureLiquidPotential1'), 'gamma': ('activityCoefficient1',)}.items():
            self.ids.update({name: self.a.quantity(known[f]) for f in functions if f in known})
        self.ids['N'] = '(' + '+'.join(self.ids['n_' + str(i)] for i in range(1, 5)) + ')'
        self.ids['M'] = '(' + '+'.join(self.a.quantity(sp.Function(f'm__{owner}__{i}')(t)) for i in range(1, 5)) + ')'
        self.ids['EULER'] = '(' + '+'.join(self.ids['n_' + str(i)] + '*' + self.ids['mu_' + str(i)] for i in range(1, 5)) + ')'

    def relation(self, left, right, family='thermodynamics', kind='constitutive'):
        return self.a.relation(left.format(**self.ids), right.format(**self.ids), 'One more relation', family, kind)

    def name(self, name, unit):
        self.a.append('declare_function', family='thermodynamics', name=name, unit=unit, dependencies=[self.a.quantity(t)])
        self.ids[name] = self.a.quantity(sp.Function(name)(t))

    def select(self, quantity, key):
        quantity = self.ids.get(quantity, quantity)
        rows = self.execution['reconstructions']
        rows[:] = [row for row in rows if row['quantityId'] != quantity] + [{'quantityId': quantity, 'equationId': key}]

    def finish(self):
        self.model['motores']['equationWorkbench'] = self.a.definition
        self.execution['sourceSignature'] = source_signature(self.model)
        return self.model


def _shape(author, shape, name, value, unit):
    """Record `name = value` in one arrangement and select it as the reconstruction of `name`."""
    q = '{' + name + '}'
    if shape == 'alone':
        key = author.relation(q, value)
    elif shape == 'on the right':
        key = author.relation(value, q)
    elif shape == 'doubled':
        key = author.relation('2*' + q, '2*(' + value + ')')
    elif shape == 'doubled in the energy family':
        key = author.relation('2*' + q, '2*(' + value + ')', 'energy', 'definition')
    elif shape == 'isolated':
        key = author.a.append('isolate', family='thermodynamics', sources=[author.relation('2*' + q, '2*(' + value + ')')], symbol=author.ids[name])
    elif shape == 'substituted':
        author.name('other', unit)
        body = author.relation('{other}', value)
        key = author.a.append('substitute', family='thermodynamics', sources=[author.relation('2*' + q, '2*{other}')], relation=body, symbol=author.ids['other'])
    else:
        author.name('named', unit)
        author.relation('{named}', '2*(' + value + ')')
        key = author.relation('{named}', '2*' + q)
    author.select(name, key)


SHAPES = ('on the right', 'doubled', 'doubled in the energy family', 'isolated', 'substituted', 'named')


def _quantities(region):
    skip = set().union(*(owned for word, owned in OWNED.items() if word in region))
    return [q for q in VALUES if q not in skip and (q != 'gamma' or 'liquid' in region and 'Peng' not in region)
            and (q != 'mu_phase_1' or 'at T and P' not in region)]


def _true_shapes(region):
    """Every shape in the fastest regions; the slower ones repeat the three that are not covered by a declared relation.
    A Peng-Robinson region admits one relation of a name, so `named` does not apply there."""
    return ('alone', *SHAPES) if region in ('isobaric vapour', 'ideal gas at T and P') else ('on the right', 'doubled', 'isolated')


def _refusal(model):
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(model)
    return caught.value.diagnostics[0]


@pytest.mark.parametrize('shape', SHAPES)
@pytest.mark.parametrize('region, name', [(r, q) for r in REGIONS for q in _quantities(r)])
def test_a_false_replacement_is_refused_in_every_shape(region, name, shape):
    author = Author(_model(region), REGIONS[region][1])
    _shape(author, shape, name, *VALUES[name])
    row = _refusal(author.finish())
    codes = ('package_relation_mismatch', 'reaction_standard_potential_fixed')
    if shape == 'named' and 'Peng' in region:      # there a second relation of a name is already refused
        codes += ('reaction_chemical_potential_ambiguous',)
    assert row['code'] in codes, row['message']
    assert 'operation.' in str(row.get('equationId', '')) or row['code'] == 'reaction_chemical_potential_ambiguous'


@pytest.mark.parametrize('region', REGIONS)
def test_a_true_replacement_is_proved_in_every_shape(region):
    """S = (H - G)/T and G = sum mu_i n_i are proved. The run may still have no number for them, and says so."""
    for name, value in {'S': '({H}-{G})/{T}', 'G': '{EULER}'}.items():
        for shape in _true_shapes(region):
            author = Author(_model(region), REGIONS[region][1])
            _shape(author, shape, name, value, VALUES[name][1])
            try:
                DerivedSystem(author.finish())
            except LoweringError as error:
                assert error.diagnostics[0]['code'] == 'unsupported_expression', (name, shape, str(error))


@pytest.mark.parametrize('region, shape', [(r, s) for r in REGIONS if 'at T and P' not in r for s in _true_shapes(r)])
def test_a_true_energy_in_any_shape_is_published(region, shape):
    """U = H - P V at fixed H and P, H = U + P V at fixed U and V: the run has every term, so it publishes the energy."""
    owner = REGIONS[region][1]
    name, value = ('U', '{H}-{P}*{V}') if 'isobaric' in region else ('H', '{U}+{P}*{V}')
    author = Author(_model(region), owner)
    _shape(author, shape, name, value, 'J')
    system = DerivedSystem(author.finish())
    if shape not in ('on the right', 'named'):
        return
    result = resolve_system(system)
    assert result['estado'] == 'resuelto'
    last = {s['nombre']: s['valores'][-1] for s in result['series']}
    phase = next(k for k in last if k.startswith('phase_' + name.lower() + '__'))      # the molar value that the closure executes
    assert abs(last[f'{name}__{owner}(t)'] / (last[phase] * sum(last[f'n_{i}__{owner}(t)'] for i in range(1, 5))) - 1) < 1e-9


@pytest.mark.parametrize('region', REGIONS)
def test_a_name_for_a_quantity_is_not_a_replacement_of_it(region):
    """w = mu_1 alone is admitted; w = mu_1 with w = 3 R T is not, in either order."""
    def run(rows, select=None):
        author = Author(_model(region), REGIONS[region][1])
        author.name('named', 'J/mol')
        keys = [author.relation('{named}', r) for r in rows]
        if select is not None:
            author.select('named', keys[select])
        return author.finish()
    DerivedSystem(run(['{mu_1}']))
    for rows in (['{mu_1}', '3*' + RT], ['3*' + RT, '{mu_1}']):
        for select in (None, 0, 1):
            _refusal(run(rows, select))


def test_an_inert_potential_is_compared_too():
    region = 'isobaric vapour'
    for shape in ('alone', *SHAPES):
        author = Author(_model(region), 'gas')
        _shape(author, shape, 'mu_2', '3*' + RT, 'J/mol')
        _refusal(author.finish())
    inert = L.esterification(inert=True)
    author = Author(inert, 'liquid')
    author.ids['mu_5'] = author.a.quantity(sp.Function('mu_5__liquid')(t))
    _shape(author, 'doubled', 'mu_5', '3*' + RT, 'J/mol')
    assert _refusal(author.finish())['code'] == 'package_relation_mismatch'


@pytest.mark.parametrize('region', REGIONS)
def test_a_datum_cannot_take_the_place_of_a_state_function(region):
    author = Author(_model(region), REGIONS[region][1])
    author.execution['parameters'][author.ids['S']] = _datum(author.model, 'entropy', 12., 'J/K')
    row = _refusal(author.finish())
    assert (row['code'], row['path']) == ('package_relation_mismatch', 'motores.derivedExecution.parameters')


@pytest.mark.parametrize('region', REGIONS)
def test_a_recorded_zero_domain_cannot_take_the_place_of_a_state_function(region):
    author = Author(_model(region), REGIONS[region][1])
    key = author.relation('2*{S}', '2*{N}*gasConstant')
    author.a.append('declare_domain', family='thermodynamics', sources=[key], symbol=author.ids['S'], domain='zero', reason='A zero entropy')
    _refusal(author.finish())


def test_the_caloric_assumption_is_not_the_energy_of_the_reacting_phase():
    """At prescribed T and P the volume keeps the row U = m c (T - T_ref) of its caloric assumption: no reaction heat."""
    for region in ('ideal gas at T and P', 'liquid at T and P'):
        owner = REGIONS[region][1]
        author = Author(_model(region), owner)
        author.select('U', f'thermodynamics.{owner}.caloric-inventory')
        _refusal(author.finish())


@pytest.mark.parametrize('shape', ('on the right', 'doubled', 'isolated', 'named'))
def test_a_heat_law_cannot_read_a_false_potential(monkeypatch, shape):
    """Q = W mu_1/(3 R T) with a false mu_1 = 3 R T gave dH = +2 J; the true potential gives about -76 J."""
    build, owner = R.REGIONS['isobaric vapour with a heat law']
    record = L._SharedAuthor.relation
    def relation(self, left, right, reason, *rest, **options):
        if reason == 'Constant heater power':
            right = 'heaterPower*{}/(3*gasConstant*{})'.format(*(self.quantity(sp.Function(n + '__' + owner)(t)) for n in ('mu_1', 'T')))
        return record(self, left, right, reason, *rest, **options)
    monkeypatch.setattr(L._SharedAuthor, 'relation', relation)
    model = build()
    monkeypatch.undo()
    author = Author(model, owner)
    _shape(author, shape, 'mu_1', '3*' + RT, 'J/mol')
    assert _refusal(author.finish())['code'] == 'package_relation_mismatch'


@pytest.mark.parametrize('variable, value', [('T', '-{N}*gasConstant'), ('P', '2*{V}'), ('n_1', '3*' + RT)])
def test_a_false_partial_derivative_of_the_package_potential_is_refused(variable, value):
    for region in ('isobaric vapour', 'Peng-Robinson vapour'):
        owner = REGIONS[region][1]
        author = Author(_model(region), owner)
        f = lambda name: sp.Function(name + '__' + owner)(t)
        potential = sp.Function('G_package__' + owner)(f('T'), f('P'), *(f('n_' + str(i)) for i in range(1, 5)))
        author.ids['partial'] = author.a.quantity(sp.Derivative(potential, f(variable)))
        author.select('partial', author.relation('2*{partial}', '2*(' + value + ')'))
        assert _refusal(author.finish())['code'] == 'package_relation_mismatch'


def test_a_name_that_the_helmholtz_proof_expands_keeps_its_relation():
    for factor, admitted in ((2, True), (4, False)):
        author = Author(_model('Peng-Robinson vapour'), 'region')
        author.ids['name'] = author.a.quantity(sp.Function('mixtureCoVolume')(t))
        body = '+'.join(f'coVolume{i}*{author.ids["n_" + str(i)]}' for i in range(1, 5))
        author.select('name', author.relation('2*{name}', f'{factor}*({body})'))
        if admitted:
            DerivedSystem(author.finish())
        else:
            assert _refusal(author.finish())['code'] == 'package_relation_mismatch'


def test_the_vessel_volume_is_not_the_phase_volume():
    for region in ('ideal gas at T and P', 'liquid at T and P'):
        author = Author(_model(region), REGIONS[region][1])
        _shape(author, 'doubled', 'U', '{H}-{P}*{V}', 'J')
        assert _refusal(author.finish())['code'] == 'package_relation_volume_mismatch'


def test_a_deduced_standard_potential_is_compared_through_its_reduced_temperature():
    """mu_10 = g(T/T_ref) deduced from cp (tests/standard_potential_inputs.py): the model is admitted, a false g selected in its place is not."""
    base = S.deduced_author()
    DerivedSystem(copy.deepcopy(base))
    author = Author(base, 'gas')
    known = [q for q in author.a.result.introduced.values() if isinstance(q, sp.core.function.AppliedUndef) and q.func.__name__ == 'standardGibbs1']
    region = [q for node in author.a.result.graph.nodes.values() for q in node.equation.atoms(sp.core.function.AppliedUndef) if q.func == known[0].func and q.has(sp.Function('T__gas')(t))]
    for function in (known[0], region[0]):
        author = Author(base, 'gas')
        author.ids['g'] = author.a.quantity(function)
        author.select('g', author.relation('2*{g}', '6*' + RT))
        _refusal(author.finish())
