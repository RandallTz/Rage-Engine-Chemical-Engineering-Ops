"""Shared deduction tool `state_derivative`: (df/dq)_h with the held set h named explicitly.

References are independent of the kernel: the van der Waals pressure and ideal-gas formulas are written
here by hand, and the partial derivative is compared with a central difference in 40-digit arithmetic.
"""
import copy

import mpmath as mp
import pytest
import sympy as sp

from core.mathematics import replay_prefix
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
X, Y, Z, H = [sp.Function(name)(t) for name in 'X Y Z H'.split()]
tau, theta, T0 = sp.Symbol('tau'), sp.Symbol('theta', positive=True), sp.Symbol('T0', positive=True)
UNITS.update({tau: 's', theta: 'K', T0: 'K', X: '1', Y: '1', Z: '1', H: 'J'})


def _graph(names):
    """One consistent Model: only the named laws, because every recorded relation takes part in the independence proof."""
    graph, laws = EquationGraph(), {}
    def add(key, left, right, kind='definition'):
        laws[key] = (left, right, kind)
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
    add('clipped', pkg, n * (g0 + R * T * sp.Max(P / P0, 1)), 'constitutive')
    # One law V = n b P/P0 in several recorded forms, and chains of relations.
    add('g', pkg, V * P0 + n * g0, 'constitutive')
    add('v-form', V, n * b * P / P0, 'constitutive')
    add('p-form', P, V * P0 / (n * b), 'constitutive')
    add('n-form', n, V * P0 / (P * b), 'constitutive')
    add('implicit', V * P0, n * b * P, 'constitutive')
    add('condition', V * P0, n * b * P, 'constraint')
    add('scaled', V * P0 / (n * b * P), 1, 'constitutive')
    add('ideal-p', P, n * R * T / V, 'constitutive')
    add('compressibility', P * V, Z * n * R * T, 'constitutive')
    add('chain-1', V, Y * n * b)
    add('chain-2', P, Y * P0)
    add('chain-3', X * P0, P)
    add('chain-4', Y, X)
    add('work', G, W + n * g0)
    add('work-law', W, V * P0)
    add('choice-g', G, pkg, 'constitutive')
    add('potential', mu, g0 + R * T * sp.log(P / P0), 'constitutive')
    add('second-potential', mu, g0 + b * P, 'constitutive')
    add('potential-law', mu, b * P, 'constitutive')
    add('reference', g0, a * n / T * R / R * T0 / b, 'constitutive')
    add('reference-slope', mu, sp.Derivative(pkg, n))
    add('enthalpy', H, G + T * S)
    add('entropy', S, -sp.Derivative(pkg, T))
    add('work-chain', P, X * P0)
    add('work-inverse', X, W / (n * b * P0))
    add('full', pkg, V * P0 + n * g0 + n * R * T * sp.log(P / P0), 'constitutive')
    add('full-work', G, W + n * g0 + n * R * T * sp.log(P / P0))
    add('work-rate', sp.Derivative(W, t), n * b * sp.Derivative(P, t))
    add('work-balance', sp.Derivative(W, t), n * b * sp.Derivative(P, t), 'balance')
    add('work-scale', W, X * n * b * P0)
    add('scale-rate', sp.Derivative(P, t), P0 * sp.Derivative(X, t))
    add('free-rate', sp.Derivative(W, t), n * b * sp.Derivative(P, t) + R * T * Y * n / tau)
    add('scale-balance', sp.Derivative(P, t), P0 * sp.Derivative(X, t), 'balance')
    for kind in ('definition', 'balance'):
        add('work-by-' + kind, sp.Derivative(W, t), X * n * b * P0 / tau, kind)
        add('pressure-by-' + kind, sp.Derivative(P, t), X * P0 / tau, kind)
    add('scale-other', sp.Derivative(X, t), Y / tau, 'balance')
    add('energy-balance', sp.Derivative(U, t), -P * sp.Derivative(V, t), 'balance')
    add('pressure-slope', H, tau * n * b * sp.Derivative(P, t))
    add('history', pkg, P * sp.Integral(W, t) / (tau * P0) + n * g0 + n * R * T * sp.log(P / P0), 'constitutive')
    add('state-integral', pkg, n * R * sp.Integral(theta / T0, (theta, T0, T)) + n * R * T * sp.log(P / P0), 'constitutive')
    for name in names.split():
        graph.add(name, *laws[name][:2], name, family='thermodynamics', kind=laws[name][2])
    return graph




class Author:
    def __init__(self, names='ideal volume'):
        self.source = _graph(names); self.owners = {key: 'region' for key in self.source.nodes}
        self.definition = {'format': 'rage.equation-workbench', 'version': 1, 'operations': [], 'cursor': 0}
        self.replay()

    def replay(self):
        self.result = replay_operations(self.source, list(self.source.nodes), self.owners, UNITS, self.definition, require_same_family=True)

    def id(self, quantity):
        return next(k for k, q in {**catalog(self.result.graph, self.result.units), **self.result.introduced}.items() if q == quantity)

    def edit(self, action):
        self.definition = edit_history(self.source, list(self.source.nodes), self.owners, UNITS, self.definition, action, require_same_family=True)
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
    assert dict(receipt.before) == {'ideal': author.source.nodes['ideal'].equation} and dict(receipt.after) == {derivative: author.equation(derivative)}
    assert set(receipt.input_signatures) == {'ideal'} and receipt.signature_status == 'pinned'
    node = author.result.graph.nodes[derivative]
    assert node.rule == 'state_derivative' and node.inputs == ('ideal',) and node.dependent
    premise, = [p for p in node.predicates if isinstance(p, HoldsForState)]
    assert premise.args == (author.source.nodes['ideal'].equation, sp.Tuple(P, *CLOSED))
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
    author = Author('waals pressure')
    derivative = author.partial('waals', V, CLOSED)
    pressure = author.append('substitute', sources=['pressure'], relation=derivative, symbol=author.id(sp.Derivative(helm, V)))
    by_hand = n * R * T / (V - n * b) - a * n ** 2 / V ** 2
    assert sp.simplify(author.equation(pressure).rhs - by_hand) == 0
    mp.mp.dps = 40
    x = sp.symbols('x0:8', positive=True)
    names = [T, V, n, g0, R, a, b]
    lower = lambda e: sp.lambdify(x[:7], e.xreplace(dict(zip(names, x))), 'mpmath')
    energy, slope = lower(author.source.nodes['waals'].equation.rhs), lower(author.equation(derivative).rhs)
    point = [mp.mpf(v) for v in ('350', '0.03', '2.5', '-1200', '8.314462618', '0.55', '3e-5')]
    h = mp.mpf('1e-12'); up, down = list(point), list(point); up[1] += h; down[1] -= h
    assert abs((energy(*up) - energy(*down)) / (2 * h) / slope(*point) - 1) < mp.mpf('1e-18')


def test_a_declared_state_function_with_energy_and_volume_coordinates():
    """declare_function accepts state quantities as arguments: a residual energy A(T, V, n) can be authored and differentiated."""
    author = Author('waals pressure')
    author.append('declare_function', name='Ares', unit='J', dependencies=[author.id(q) for q in (T, V, n)])
    relation = author.append('declare_relation', left='Ares', right=f'-{author.id(a)}*{author.id(n)}^2/{author.id(V)}', relationKind='constitutive', reason='Attractive residual term')
    row = author.partial(relation, V, [T, n])   # T is an argument of Ares although the law does not contain it elsewhere
    assert author.equation(row).rhs == a * n ** 2 / V ** 2 and author.equation(row).lhs == sp.Derivative(sp.Function('Ares')(T, V, n), V)


def test_partial_derivative_with_respect_to_an_amount():
    author = Author()
    row = author.partial('ideal', n, [T, P, g0])
    assert sp.simplify(author.equation(row).rhs - (g0 + R * T * sp.log(P / P0))) == 0


@pytest.mark.parametrize('source,variable,held,code,named,recorded', [
    ('ideal', P, [T, n], 'state_derivative_incomplete', 'g0(t)', 'ideal volume law'),
    ('ideal', P, [], 'state_derivative_incomplete', 'T(t), g0(t), n(t)', 'ideal volume law'),
    ('ideal', P, [P, *CLOSED], 'state_derivative_held_variable', 'P(t)', 'ideal volume law'),
    ('ideal', P, [V, *CLOSED], 'state_derivative_ambiguous', 'V(t)', 'ideal volume law'),
    ('ideal', P, [pkg, *CLOSED], 'state_derivative_held_kind', 'G_pkg', 'ideal volume law'),
    ('ideal', P, [R, *CLOSED], 'state_derivative_held_kind', 'R', 'ideal volume law'),
    ('ideal', t, CLOSED, 'state_derivative_variable', 'Differentiate', 'ideal volume law'),
    ('ideal', pkg, CLOSED, 'state_derivative_variable', 'state function', 'ideal volume law'),
    ('ideal', V, CLOSED, 'state_derivative_no_state_function', 'V(t)', 'ideal volume law'),
    ('choice', P, [T, n, G], 'state_derivative_dependent', 'G(t) is linked to P(t) by choice', 'choice volume'),
    ('choice', P, [T, n], 'state_derivative_dependent', 'Substitute that relation first', 'choice volume'),
    ('hidden', P, [W, *CLOSED], 'state_derivative_dependent', 'W(t) is linked to P(t) by chained, law', 'hidden chained law'),
    ('legendre', P, [T, n, V], 'state_derivative_dependent', 'V(t)', 'legendre volume'),
    ('mixed', T, [P, V, n], 'state_derivative_ambiguous', 'different coordinates', 'mixed volume'),
    ('law', P, [V, n, T], 'state_derivative_no_state_function', 'would constrain them', 'law ideal'),
    ('equilibrium', P, [T, n, mu], 'state_derivative_not_a_state_relation', 'a condition', 'equilibrium'),
    ('balance', P, [T, n, U, g0], 'state_derivative_not_a_state_relation', 'a balance', 'balance'),
    ('rate', P, [T, n, U, g0], 'state_derivative_rate', 'not constant in time', 'rate'),
    ('clipped', P, CLOSED, 'state_derivative_unsupported', 'min/max', 'clipped'),
    ('history', P, [W, *CLOSED], 'state_derivative_not_a_state_relation', 'integral over the coordinate t', 'history'),
])
def test_located_rejections(source, variable, held, code, named, recorded):
    author = Author(recorded); before = copy.deepcopy(author.definition)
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
    changed = copy.deepcopy(author.source); changed.nodes['ideal'].equation = sp.Eq(pkg, n * g0 + n * R * T * P / P0, evaluate=False)
    with pytest.raises(MathematicsError):
        replay_operations(changed, list(changed.nodes), author.owners, UNITS, author.definition, require_same_family=True)


# --- independence of a held quantity is decided from every recorded relation (review S-1) ------------------
@pytest.mark.parametrize('laws,named', [
    ('v-form', 'v-form'), ('p-form', 'p-form'), ('n-form', 'n-form'), ('implicit', 'implicit'), ('scaled', 'scaled'), ('condition', 'condition'),
    ('ideal-p', 'ideal-p'), ('law', 'law'),
    ('compressibility', 'compressibility'),                  # an unresolved third quantity does not prove independence
    ('chain-1 chain-2', 'chain-1, chain-2'), ('chain-1 chain-4 chain-3', 'chain-1, chain-4, chain-3'),
])
def test_one_law_in_any_form_refuses_the_false_independence(laws, named):
    author = Author('g ' + laws)
    with pytest.raises(MathematicsError) as caught:
        author.partial('g', P, [V, *CLOSED])
    assert caught.value.code == 'state_derivative_dependent' and 'V(t) is linked to P(t) by ' + named + ',' in str(caught.value)


def test_a_zero_derivative_that_rests_only_on_the_held_quantity_is_refused():
    with pytest.raises(MathematicsError) as caught:
        Author('g').partial('g', P, [V, *CLOSED])
    assert caught.value.code == 'state_derivative_dependent' and 'only inside its state function' in str(caught.value) and 'V(t)' in str(caught.value)


def _substituted(laws):
    """G_pkg = mu n with the recorded mu substituted: the definitions used are resolved, not a chain."""
    author = Author('choice-g euler potential ' + laws)
    row = author.append('substitute', sources=['euler'], relation='choice-g', symbol=author.id(G))
    return author, author.append('substitute', sources=[row], relation='potential', symbol=author.id(mu))


@pytest.mark.parametrize('laws', ['', 'enthalpy entropy volume', 'reference-slope'])
def test_a_substituted_potential_leaves_its_reference_independent(laws):
    author, row = _substituted(laws)
    if laws == 'reference-slope':   # mu = dG_pkg/dn repeats the substituted law, so it restricts nothing
        assert author.result.graph.nodes['reference-slope']
    derivative = author.partial(row, P, CLOSED)
    assert sp.simplify(author.equation(derivative).rhs - n * R * T / P) == 0


@pytest.mark.parametrize('law', ['second-potential', 'potential-law'])
def test_a_second_law_of_a_substituted_quantity_restricts_the_held_one(law):
    author, row = _substituted(law)
    with pytest.raises(MathematicsError) as caught:
        author.partial(row, P, CLOSED)
    assert caught.value.code == 'state_derivative_dependent' and law in str(caught.value)


def test_a_chain_through_a_substituted_quantity_is_followed():
    author = Author('choice-g work work-law work-chain work-inverse')   # G_pkg = V P0 + n g0 by substitution, and P = V P0/(n b)
    row = author.append('substitute', sources=['work'], relation='choice-g', symbol=author.id(G))
    row = author.append('substitute', sources=[row], relation='work-law', symbol=author.id(W))
    with pytest.raises(MathematicsError) as caught:
        author.partial(row, P, [V, *CLOSED])
    assert caught.value.code == 'state_derivative_dependent' and 'V(t) is linked to P(t)' in str(caught.value) and 'work-' in str(caught.value)


def _resolved_work(laws):
    author = Author('choice-g full-work work-law ' + laws)
    row = author.append('substitute', sources=['full-work'], relation='choice-g', symbol=author.id(G))
    return author, author.append('substitute', sources=[row], relation='work-law', symbol=author.id(W))


@pytest.mark.parametrize('laws,named', [('work-rate', 'work-rate'), ('work-balance', 'work-balance'), ('work-scale scale-rate', 'scale-rate'),
                                         ('work-scale scale-balance', 'scale-balance'), ('work-by-definition pressure-by-definition', 'by-definition'),
                                         ('work-by-definition pressure-by-balance', 'pressure-by-balance'), ('work-by-balance pressure-by-definition', 'work-by-balance'),
                                         ('work-by-balance pressure-by-balance', 'work-by-balance, pressure-by-balance')])
def test_a_rate_of_a_substituted_quantity_is_a_link(laws, named):
    author, row = _resolved_work(laws)
    with pytest.raises(MathematicsError) as caught:
        author.partial(row, P, [V, *CLOSED])
    assert caught.value.code == 'state_derivative_dependent' and 'V(t) is linked to P(t) by ' in str(caught.value) and named in str(caught.value)


@pytest.mark.parametrize('laws', ['', 'free-rate', 'work-scale scale-other', 'energy-balance'])
def test_a_rate_that_only_determines_another_quantity_is_not_a_link(laws):
    if laws == 'energy-balance':   # no substituted definition occurs in it, and nothing joins g0 to P
        author, row = _substituted(laws)
        assert author.partial(row, P, CLOSED)
        return
    author, row = _resolved_work(laws)
    assert sp.simplify(author.equation(author.partial(row, P, [V, *CLOSED])).rhs - n * R * T / P) == 0


@pytest.mark.parametrize('extra', ['', 'rate'])
def test_a_declared_rate_of_a_later_quantity_is_a_link(extra):
    """W = V P0 is substituted; W = fill n b P0 and d(fill)/dt = (dP/dt)/P0 then tie V to P."""
    author = Author('choice-g full-work work-law scale-other pressure-slope'); i = author.id
    author.append('declare_function', name='fill', unit='1', dependencies=[i(t)]); fill = sp.Function('fill')(t)
    _declare(author, i(W), '*'.join((i(fill), i(n), i(b), i(P0))))
    if extra:
        author.append('declare_rate', symbol=i(fill), right=i(sp.Derivative(P, t)) + '/' + i(P0), reason='Recorded rate')
    row = author.append('substitute', sources=['full-work'], relation='choice-g', symbol=i(G))
    row = author.append('substitute', sources=[row], relation='work-law', symbol=i(W))
    if not extra:
        assert author.partial(row, P, [V, *CLOSED])
        return
    with pytest.raises(MathematicsError) as caught:
        author.partial(row, P, [V, *CLOSED])
    assert caught.value.code == 'state_derivative_dependent' and 'V(t) is linked to P(t) by ' in str(caught.value) and 'operation.2, operation.3' in str(caught.value)


def _declare(author, left, right):
    return author.append('declare_relation', left=left, right=right, relationKind='constitutive', reason='Recorded after the derivative')


def test_a_relation_recorded_after_the_derivative_is_checked():
    author = Author('full'); i = author.id
    ideal = lambda: (i(P), '*'.join((i(n), i(R), i(T))) + '/' + i(V))
    author.partial('full', P, [V, *CLOSED])
    kept = copy.deepcopy(author.definition)
    with pytest.raises(MathematicsError) as caught:
        _declare(author, *ideal())
    assert caught.value.code == 'state_derivative_dependent' and caught.value.location == 'operation.2'
    assert 'operation.1 is a partial derivative' in str(caught.value) and 'links V(t) with P(t)' in str(caught.value)
    assert author.definition == kept
    # The same history, saved or reached by Redo, is refused; Undo stays available.
    law = Author('full'); _declare(law, *ideal())
    saved = {**kept, 'operations': kept['operations'] + law.definition['operations'], 'cursor': 2}
    with pytest.raises(MathematicsError, match='operation.2: This relation links'):
        replay_operations(author.source, list(author.source.nodes), author.owners, UNITS, saved, require_same_family=True)
    history = lambda action, definition: edit_history(author.source, list(author.source.nodes), author.owners, UNITS, definition, {'kind': action}, require_same_family=True)
    undone = history('undo', saved)
    assert undone['cursor'] == 1
    with pytest.raises(MathematicsError, match='operation.2: This relation links'):
        history('redo', undone)


def test_a_derivative_inside_a_reused_prefix_is_still_checked():
    author = Author('full'); i = author.id
    replay_prefix.clear()
    author.partial('full', P, [V, *CLOSED])
    hits = replay_prefix.evidence()['hits']
    for _ in range(2):
        with pytest.raises(MathematicsError) as caught:
            _declare(author, i(P), '*'.join((i(n), i(R), i(T))) + '/' + i(V))
        assert caught.value.code == 'state_derivative_dependent' and caught.value.location == 'operation.2'
    assert replay_prefix.evidence()['hits'] > hits, 'the refusal must come from a replay that continued the kept prefix'


def test_the_first_later_relation_that_completes_a_chain_is_named():
    author = Author('full'); i = author.id
    author.partial('full', P, [V, *CLOSED])
    author.append('declare_function', name='fill', unit='1', dependencies=[i(t)]); fill = sp.Function('fill')(t)
    _declare(author, i(V), i(fill) + '*' + i(n) + '*' + i(b))          # determines fill: harmless
    with pytest.raises(MathematicsError) as caught:
        _declare(author, i(P), i(fill) + '*' + i(P0))
    assert caught.value.location == 'operation.4' and 'operation.1 is a partial derivative' in str(caught.value) and 'operation.3, operation.4' in str(caught.value)


def test_the_proof_is_repeated_only_for_a_relation_that_reaches_a_held_quantity(monkeypatch):
    from core.mathematics import state_derivative
    calls, proof = [], state_derivative._links
    monkeypatch.setattr(state_derivative, '_links', lambda *a: calls.append(1) or proof(*a))
    author = Author('full'); i = author.id
    author.partial('full', P, [V, *CLOSED])
    count = lambda: (replay_prefix.clear(), calls.clear(), author.replay(), len(calls))[-1]
    assert count() == 1
    author.append('differentiate', sources=['full'], symbol=i(t)); assert count() == 1   # a consequence
    author.append('declare_function', name='fill', unit='1', dependencies=[i(t)]); fill = sp.Function('fill')(t)
    _declare(author, i(fill), i(T) + '*' + i(R) + '/(' + i(R) + '*' + i(T) + ')*2'); assert count() == 1   # no held parameter
    _declare(author, i(V), i(fill) + '*' + i(n) + '*' + i(b)); assert count() == 2


def test_a_reference_that_depends_only_on_held_coordinates_is_consistent():
    author = Author('ideal reference')   # g0 = g0(n): n is held, so P cannot move it
    assert author.equation(author.partial('ideal', P, CLOSED)).rhs == n * R * T / P
    with pytest.raises(MathematicsError) as caught:
        author.partial('ideal', n, [T, P, g0])
    assert 'g0(t) is linked to n(t) by reference' in str(caught.value)


def test_an_integral_over_a_bound_variable_is_a_state_relation():
    author = Author('state-integral')
    row = author.partial('state-integral', T, [P, n])
    assert sp.simplify(author.equation(row).rhs - (n * R * T / T0 + n * R * sp.log(P / P0))) == 0
