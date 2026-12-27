"""Shared deduction tool `state_derivative`: (df/dq)_h with the held set h named explicitly.

References are independent of the kernel: the van der Waals pressure and ideal-gas formulas are written
here by hand, and the partial derivative is compared with a central difference in 40-digit arithmetic.
"""
import copy

import mpmath as mp
import pytest
import sympy as sp

from core.mathematics.contract import read_definition
from core.mathematics.dimensions import catalog
from core.mathematics.errors import MathematicsError
from core.mathematics.graph import EquationGraph
from core.mathematics.session import edit_history, replay_operations
from core.mathematics.validity import HoldsForState

t = sp.Symbol('t', real=True)
T, P, V, n, G, A, S, U, mu, g0, W = [sp.Function(name)(t) for name in 'T P V n G A S U mu g0 W'.split()]
R, P0, a, b = sp.symbols('R P0 a b', positive=True)
pkg, helm, other = sp.Function('G_pkg')(T, P, n), sp.Function('A_pkg')(T, V, n), sp.Function('B_pkg')(T, V, n)
UNITS = {t: 's', T: 'K', P: 'Pa', V: 'm^3', n: 'mol', G: 'J', A: 'J', S: 'J/K', U: 'J', mu: 'J/mol', g0: 'J/mol', W: 'J', pkg: 'J', helm: 'J', other: 'J',
         R: 'J/(mol*K)', P0: 'Pa', a: 'Pa*m^6/mol^2', b: 'm^3/mol'}
CLOSED = [T, n, g0]


def _graph():
    graph = EquationGraph()
    def add(key, left, right, kind='definition'):
        graph.add(key, left, right, key, family='thermodynamics', kind=kind)
    add('ideal', pkg, n * (g0 + R * T * sp.log(P / P0)), 'constitutive')
    add('choice', G, pkg, 'constitutive')
    add('euler', G, mu * n)
    add('volume', V, sp.Derivative(pkg, P))
    add('waals', helm, n * g0 - n * R * T * sp.log((V - n * b) / (n * b)) - a * n ** 2 / V, 'constitutive')
    add('pressure', P, -sp.Derivative(helm, V))
    add('legendre', pkg, other + P * V)
    add('mixed', pkg, helm + P * V)
    add('law', P * V, n * R * T, 'constitutive')
    add('equilibrium', pkg, n * mu, 'constraint')
    add('balance', pkg, U + n * g0, 'balance')
    add('rate', pkg, n * g0 + sp.Derivative(U, t) * P / P0 * sp.Symbol('tau'), 'definition')
    add('chained', W, V * P0)
    add('hidden', pkg, W + n * g0)
    add('free', pkg, n * g0)
    add('clipped', pkg, n * R * T * sp.Max(P / P0, 1), 'constitutive')
    return graph


UNITS[sp.Symbol('tau')] = 's'
SOURCE = _graph()
OWNERS = {key: 'region' for key in SOURCE.nodes}


class Author:
    def __init__(self):
        self.definition = {'format': 'rage.equation-workbench', 'version': 1, 'operations': [], 'cursor': 0}
        self.replay()

    def replay(self):
        self.result = replay_operations(SOURCE, list(SOURCE.nodes), OWNERS, UNITS, self.definition, require_same_family=True)

    def id(self, quantity):
        return next(k for k, q in {**catalog(self.result.graph, self.result.units), **self.result.introduced}.items() if q == quantity)

    def edit(self, action):
        self.definition = edit_history(SOURCE, list(SOURCE.nodes), OWNERS, UNITS, self.definition, action, require_same_family=True)
        self.replay()

    def append(self, kind, **fields):
        self.edit({'kind': 'append', 'operation': {'kind': kind, 'family': 'thermodynamics', **fields}})
        return 'operation.' + str(self.definition['cursor'])

    def partial(self, source, variable, held, reason='State function of independent coordinates'):
        return self.append('state_derivative', sources=[source], symbol=self.id(variable), held=[self.id(q) for q in held], reason=reason)

    def equation(self, key):
        return self.result.graph.nodes[key].equation


def test_ideal_gas_pressure_is_deduced_with_its_conditions_and_reversible_history():
    author = Author()
    derivative = author.partial('ideal', P, CLOSED)
    assert author.equation(derivative) == sp.Eq(sp.Derivative(pkg, P), n * R * T / P, evaluate=False)
    receipt = author.result.receipts[-1]
    assert dict(receipt.before) == {'ideal': SOURCE.nodes['ideal'].equation} and dict(receipt.after) == {derivative: author.equation(derivative)}
    assert set(receipt.input_signatures) == {'ideal'} and receipt.signature_status == 'pinned'
    node = author.result.graph.nodes[derivative]
    assert node.rule == 'state_derivative' and node.inputs == ('ideal',) and node.dependent
    premise, = [p for p in node.predicates if isinstance(p, HoldsForState)]
    assert premise.args == (SOURCE.nodes['ideal'].equation, sp.Tuple(P, *CLOSED))
    text = ' '.join(node.assumptions)
    assert 'not constant in time: T(t), n(t), g0(t)' in text and 'taken as independent of P(t)' in text and 'g0(t)' in text.split('taken as')[1]
    volume = author.append('substitute', sources=['volume'], relation=derivative, symbol=author.id(sp.Derivative(pkg, P)))
    assert author.equation(volume) == sp.Eq(V, n * R * T / P, evaluate=False)
    product = author.append('multiply', sources=[volume], right=author.id(P))
    pressure = author.append('isolate', sources=[product], symbol=author.id(P))
    assert sp.simplify(author.equation(pressure).rhs - n * R * T / V) == 0
    predicates = author.result.graph.predicates_for(pressure)
    assert premise in predicates and sp.Ne(V, 0) in predicates and sp.Ne(P, 0) in predicates
    # Undo removes only the last row; redo restores the identical expression and signature.
    full = copy.deepcopy(author.definition); rows = {k: sp.srepr(v.equation) for k, v in author.result.graph.nodes.items()}
    author.edit({'kind': 'undo'})
    assert pressure not in author.result.graph.nodes and product in author.result.graph.nodes
    author.edit({'kind': 'redo'})
    assert author.definition == full and {k: sp.srepr(v.equation) for k, v in author.result.graph.nodes.items()} == rows


def test_held_quantities_are_not_constant_in_time():
    author = Author()
    volume = author.append('substitute', sources=['volume'], relation=author.partial('ideal', P, CLOSED), symbol=author.id(sp.Derivative(pkg, P)))
    rate = author.append('differentiate', sources=[volume], symbol=author.id(t))
    expected = R * (n.diff(t) * T / P + n * T.diff(t) / P - n * T * P.diff(t) / P ** 2)
    assert sp.simplify(author.equation(rate).rhs - expected) == 0


def test_van_der_waals_pressure_and_central_difference():
    author = Author()
    derivative = author.partial('waals', V, CLOSED)
    pressure = author.append('substitute', sources=['pressure'], relation=derivative, symbol=author.id(sp.Derivative(helm, V)))
    by_hand = n * R * T / (V - n * b) - a * n ** 2 / V ** 2
    assert sp.simplify(author.equation(pressure).rhs - by_hand) == 0
    mp.mp.dps = 40
    x = sp.symbols('x0:8', positive=True)
    names = [T, V, n, g0, R, a, b]
    lower = lambda e: sp.lambdify(x[:7], e.xreplace(dict(zip(names, x))), 'mpmath')
    energy, slope = lower(SOURCE.nodes['waals'].equation.rhs), lower(author.equation(derivative).rhs)
    point = [mp.mpf(v) for v in ('350', '0.03', '2.5', '-1200', '8.314462618', '0.55', '3e-5')]
    h = mp.mpf('1e-12'); up, down = list(point), list(point); up[1] += h; down[1] -= h
    assert abs((energy(*up) - energy(*down)) / (2 * h) / slope(*point) - 1) < mp.mpf('1e-18')


def test_a_declared_state_function_with_energy_and_volume_coordinates():
    """declare_function accepts state quantities as arguments: a residual energy A(T, V, n) can be authored and differentiated."""
    author = Author()
    author.append('declare_function', name='Ares', unit='J', dependencies=[author.id(q) for q in (T, V, n)])
    relation = author.append('declare_relation', left='Ares', right=f'-{author.id(a)}*{author.id(n)}^2/{author.id(V)}', relationKind='constitutive', reason='Attractive residual term')
    row = author.partial(relation, V, [T, n])   # T is an argument of Ares although the law does not contain it elsewhere
    assert author.equation(row).rhs == a * n ** 2 / V ** 2 and author.equation(row).lhs == sp.Derivative(sp.Function('Ares')(T, V, n), V)


def test_partial_derivative_with_respect_to_an_amount():
    author = Author()
    row = author.partial('ideal', n, [T, P, g0])
    assert sp.simplify(author.equation(row).rhs - (g0 + R * T * sp.log(P / P0))) == 0


@pytest.mark.parametrize('source,variable,held,code,named', [
    ('ideal', P, [T, n], 'state_derivative_incomplete', 'g0(t)'),
    ('ideal', P, [], 'state_derivative_incomplete', 'T(t), g0(t), n(t)'),
    ('ideal', P, [P, *CLOSED], 'state_derivative_held_variable', 'P(t)'),
    ('ideal', P, [V, *CLOSED], 'state_derivative_ambiguous', 'V(t)'),
    ('ideal', P, [pkg, *CLOSED], 'state_derivative_held_kind', 'G_pkg'),
    ('ideal', P, [R, *CLOSED], 'state_derivative_held_kind', 'R'),
    ('ideal', t, CLOSED, 'state_derivative_variable', 'Differentiate'),
    ('ideal', pkg, CLOSED, 'state_derivative_variable', 'state function'),
    ('ideal', V, CLOSED, 'state_derivative_no_state_function', 'V(t)') ,
    ('choice', P, [T, n, G], 'state_derivative_dependent', 'G(t) depends on P(t) through choice'),
    ('choice', P, [T, n], 'state_derivative_dependent', 'Substitute that relation first'),
    ('hidden', P, [W, *CLOSED], 'state_derivative_dependent', 'W(t) depends on P(t) through chained'),
    ('legendre', P, [T, n, V], 'state_derivative_dependent', 'V(t)'),
    ('mixed', T, [P, V, n], 'state_derivative_ambiguous', 'different coordinates'),
    ('law', P, [V, n, T], 'state_derivative_no_state_function', 'would constrain them'),
    ('equilibrium', P, [T, n, mu], 'state_derivative_not_a_state_relation', 'a condition'),
    ('balance', P, [T, n, U, g0], 'state_derivative_not_a_state_relation', 'a balance'),
    ('rate', P, [T, n, U, g0], 'state_derivative_rate', 'not constant in time'),
    ('clipped', P, [T, n], 'state_derivative_unsupported', 'min/max'),
])
def test_located_rejections(source, variable, held, code, named):
    author = Author(); before = copy.deepcopy(author.definition)
    with pytest.raises(MathematicsError) as caught:
        author.partial(source, variable, held)
    assert caught.value.code == code and caught.value.location == 'operation.1' and named in str(caught.value)
    assert author.definition == before


@pytest.mark.parametrize('kind,fields', [('apply_zero', {'reason': 'case'}), ('change_dependencies', {'dependencies': [], 'reason': 'case'})])
def test_a_relation_reduced_by_a_condition_is_not_a_state_relation(kind, fields):
    author = Author()
    reduced = author.append(kind, sources=['ideal'], symbol=author.id(g0), **fields)
    with pytest.raises(MathematicsError) as caught:
        author.partial(reduced, P, [T, n])
    assert caught.value.code == 'state_derivative_not_a_state_relation' and caught.value.location == 'operation.2'


def test_strict_record():
    record = {'kind': 'state_derivative', 'family': 'thermodynamics', 'sources': ['ideal'], 'symbol': 'x', 'held': ['y'], 'reason': 'r'}
    read = lambda op: read_definition({'format': 'rage.equation-workbench', 'version': 1, 'operations': [op], 'cursor': 1})
    read(record); read({**record, 'held': []})
    for bad in ({k: v for k, v in record.items() if k != 'held'}, {k: v for k, v in record.items() if k != 'reason'}, {**record, 'held': ['y', 'y']},
                {**record, 'held': 'y'}, {**record, 'held': ['']}, {**record, 'sources': ['ideal', 'choice']}, {**record, 'dependencies': ['y']},
                {'kind': 'differentiate', 'family': 'thermodynamics', 'sources': ['ideal'], 'symbol': 'x', 'held': ['y']}):
        with pytest.raises(MathematicsError):
            read(bad)
    author = Author(); author.partial('ideal', P, CLOSED)
    author.definition['operations'][0]['held'][0] = 'x0000000000'
    with pytest.raises(MathematicsError) as caught:
        author.replay()
    assert caught.value.code == 'unknown_quantity' and caught.value.location == 'operation.1'


def test_an_edited_source_law_invalidates_the_recorded_derivative():
    author = Author(); author.partial('ideal', P, CLOSED)
    changed = copy.deepcopy(SOURCE); changed.nodes['ideal'].equation = sp.Eq(pkg, n * g0 + n * R * T * P / P0, evaluate=False)
    with pytest.raises(MathematicsError):
        replay_operations(changed, list(changed.nodes), OWNERS, UNITS, author.definition, require_same_family=True)
