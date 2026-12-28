"""Partial derivative of a recorded state relation with respect to a state quantity.

The typed operation `state_derivative` turns F = R, a relation that names one
state function f(q, h1, h2, ...), into (dF/dq)_h = (dR/dq)_h. The author names
the variable q and every held quantity h explicitly. "Held" has a meaning only
inside this partial derivative: the quantities are independent coordinates of
one state at one instant. Nothing here states or implies d(h)/dt = 0.

Equality along one trajectory does not justify the step: the relation has to be
an identity in the state coordinates. That is why only state relations are
admitted (no balance, condition, imposed variation or rate in the ancestry) and
why the identity is recorded as a typed premise of the result.
"""
from dataclasses import dataclass

import sympy as sp
from sympy.core.function import AppliedUndef
from .errors import MathematicsError
from .validity import HoldsForState

# Recorded operations whose result holds only for the state or motion they impose.
RESTRICTED = {'zero': 'a zero condition', 'apply_zero': 'a zero condition', 'change_dependencies': 'removed dependencies',
              'state_variation': 'an imposed virtual variation', 'declare_rate': 'a declared rate', 'declare_condition': 'an initial or boundary condition',
              'restrict_to_boundary': 'a boundary restriction'}
# Rules and operations whose result follows from their input equations and adds no relation of its own.
CONSEQUENCES = {'substitution', 'substitute', 'combine', 'linear_combination', 'add_to_both_sides', 'subtract_from_both_sides', 'isolate', 'expand', 'factor',
                'collect_derivatives', 'multiply', 'divide', 'differentiate', 'total_differential', 'integrate', 'state_derivative'}
DOMAIN_RULES = ('domain_assumption', 'domain_declaration')


def reject(key, code, message):
    error = MathematicsError(key + ': ' + message)
    error.code = code
    error.location = key
    raise error


def is_state_quantity(expression):
    """A quantity whose arguments are only independent coordinates, such as P(t)."""
    return isinstance(expression, AppliedUndef) and all(isinstance(a, sp.Symbol) for a in expression.args)


def state_functions(expression):
    """Functions of state quantities, such as G(T(t), P(t), n(t))."""
    return {f for f in expression.atoms(AppliedUndef) if not is_state_quantity(f)}


def state_quantities(expression):
    return {f for f in expression.atoms(AppliedUndef) if is_state_quantity(f)}


def _names(quantities):
    return ', '.join(sorted(str(q) for q in quantities))


def _ancestry(graph, source):
    visited = set()

    def visit(key):
        if key not in visited:
            visited.add(key)
            for item in graph.nodes[key].inputs:
                visit(item)
    visit(source)
    return visited


def _require_state_relation(graph, key, source, operations):
    for item in sorted(_ancestry(graph, source)):
        node = graph.nodes[item]
        if node.rule in DOMAIN_RULES:
            continue
        parts = item.split('.')
        kind = operations[int(parts[1]) - 1]['kind'] if parts[0] == 'operation' and len(parts) > 1 and parts[1].isdigit() else None
        restriction = RESTRICTED.get(kind) or ('a recorded singleton case' if node.rule == 'domain_case' else None)
        if restriction is None and node.kind in ('balance', 'constraint'):
            restriction = 'a balance' if node.kind == 'balance' else 'a condition'
        if restriction:
            reject(key, 'state_derivative_not_a_state_relation',
                   'The selected equation depends on ' + item + ', which is ' + restriction + '. It holds only for the states it selects, so it cannot be '
                   'differentiated with respect to an independent state quantity. Select a definition or constitutive relation.')


def _alone(equation):
    """(quantity, other side) for each side that is one quantity or state function."""
    return [(left, right) for left, right in ((equation.lhs, equation.rhs), (equation.rhs, equation.lhs))
            if isinstance(left, AppliedUndef) and not right.has(left)]


def _path(rows, start, goal, fixed):
    """The first chain of relations that joins two quantities without passing through a fixed one.

    A row is (key, quantities, determined). A relation that merely determines some quantities
    (`determined` is not None) says nothing about the others among themselves: every step through
    it starts or ends at a determined quantity."""
    visited, pending = set(), [(start, ())]
    while pending:
        current, path = pending.pop(0)
        for key, quantities, determined in rows:
            if current not in quantities or key in path:
                continue
            reached = quantities if determined is None or current in determined else determined
            if goal in reached:
                return path + (key,)
            for other in sorted(reached - fixed - {start, current}, key=str):
                if (other, key) not in visited:
                    visited.add((other, key))
                    pending.append((other, path + (key,)))
    return None


def _has_rate(equation):
    return any(isinstance(v, sp.Symbol) for d in equation.atoms(sp.Derivative) for v in d.variables)


def _typed(equation):
    return {type(f).__name__ for f in equation.atoms(sp.Function) if not isinstance(f, AppliedUndef) and type(f).__module__.startswith('core.')}


def _recorded(graph, source, operations):
    """Relations that carry information of their own; an algebraic consequence repeats its inputs."""
    for key, node in graph.nodes.items():
        parts = key.split('.')
        kind = operations[int(parts[1]) - 1]['kind'] if parts[0] == 'operation' and len(parts) > 1 and parts[1].isdigit() else None
        if key == source or not isinstance(node.equation, sp.Equality) or node.inputs and (node.rule in CONSEQUENCES or kind in CONSEQUENCES):
            continue
        yield key, node.equation, kind


def _reduced(rows, first, function, definition, variable, kept):
    """Eliminate every quantity that is free to follow the variable; return (what remains, determining rows).

    A relation that is the only one to contain such a quantity merely determines it. When the
    quantity occurs elsewhere, its definition is substituted there: first the definitions named in
    `first`, then other explicit ones, then relations linear in it. What remains restricts the kept
    quantities (coordinates and held parameters) themselves. A used relation is returned with the
    quantities it determines, because a balance may restrict those."""
    def follows(q):
        return q != function and q not in kept and (is_state_quantity(q) or any(
            a == variable or isinstance(a, sp.Symbol) or isinstance(a, AppliedUndef) and follows(a) for a in q.args))

    used = []
    residual = {key: equation.lhs - equation.rhs for key, equation in rows}
    if definition is not None:
        residual = {key: expression.xreplace({function: definition}).doit() for key, expression in residual.items()}

    def definitions():
        # A definition holds along the motion, so it may be substituted inside a rate, but not as the coordinate of a partial derivative.
        partial = {q for expression in residual.values() for d in expression.atoms(sp.Derivative)
                   if not all(isinstance(v, sp.Symbol) for v in d.variables) for q in d.atoms(AppliedUndef)}
        inside = partial | {a for expression in residual.values() for f in expression.atoms(AppliedUndef) for a in f.args}
        for key, expression in residual.items():
            rated = {q for d in expression.atoms(sp.Derivative) for q in d.atoms(AppliedUndef)}
            for q in sorted(expression.atoms(AppliedUndef) - inside - rated, key=str):
                if follows(q):
                    slope = sp.diff(expression, q)
                    if slope != 0 and not slope.has(q):
                        explicit = slope in (sp.S.One, sp.S.NegativeOne)
                        yield (0 if explicit and key in first else 1 if explicit else 2, key, str(q)), q, expression, slope
    while True:
        occurs = {}
        for key, expression in residual.items():
            for q in expression.atoms(AppliedUndef):
                occurs.setdefault(q, []).append(key)
        single = {q: keys[0] for q, keys in occurs.items() if len(keys) == 1 and follows(q)}
        if single:
            # One at a time: two relations may each hold the only occurrence of a different quantity.
            key = min(single.values())
            used.append((key, residual.pop(key).atoms(AppliedUndef), {q for q, where in single.items() if where == key}))
            continue
        choice = min(definitions(), key=lambda item: item[0], default=None)
        if choice is None:
            return residual, used
        (_, key, _), q, expression, slope = choice
        value = q - expression / slope
        value = value.xreplace({q: sp.S.Zero}) if not slope.has(q) else value
        used.append((key, residual.pop(key).atoms(AppliedUndef), {q}))
        residual = {other: item.xreplace({q: value}).doit() if item.has(q) else item for other, item in residual.items()}


def _varies(expression, quantity):
    """Whether an expression really changes with a quantity or its rate: exact derivatives, evaluated in 60 digits at three points.

    A derivative that vanishes at three unrelated points is an identity here, because piecewise terms are refused as varying."""
    if expression.has(sp.Min, sp.Max, sp.Piecewise, sp.Heaviside, sp.sign, sp.Abs, sp.Sum, sp.Integral):
        return expression.has(quantity)
    slots = {q: sp.Dummy('slot%04d' % k) for k, q in enumerate(sorted(expression.atoms(AppliedUndef, sp.Derivative), key=str))}
    plain = expression.xreplace(slots)
    return any(_nonzero(sp.diff(plain, slot)) for q, slot in slots.items() if q == quantity or isinstance(q, sp.Derivative) and q.has(quantity))


def _nonzero(slope):
    names = sorted(slope.free_symbols, key=lambda s: s.name)
    terms = sp.Add.make_args(slope)
    for index in range(1, 4):
        point = {s: sp.N(sp.sqrt(sp.prime(7 * k + 11 * index)) / (3 + k % 5), 60) for k, s in enumerate(names, 1)}
        values = [sp.N(term.xreplace(point), 60) for term in terms]
        scale = sum((abs(v) for v in values), sp.S.Zero)
        if scale != 0 and not abs(sum(values, sp.S.Zero)) <= scale * sp.Float('1e-40', 60):
            return True
    return False


def _links(graph, source, variable, independent, parameters, function, operations):
    """For each held parameter, the recorded relations that can make it follow the variable.

    An empty result proves independence. The held coordinates are fixed, so a chain through them
    carries nothing. Definitions already substituted into the selected equation are resolved: they
    are not a chain by themselves, but they are eliminated from every other relation, and what then
    restricts a parameter together with the variable is a link. A definition or law between rates takes
    part in that elimination like the relation it differentiates. A balance only restricts the motion, so
    nothing is eliminated with it. It stays a link, and the relations used in the elimination stay
    in the same set of rows, each joined only through the quantities that it determines."""
    fixed = independent - {variable}
    ancestry = _ancestry(graph, source)
    selected = graph.nodes[source].equation
    present = selected.atoms(AppliedUndef)
    rows = list(_recorded(graph, source, operations))
    resolved = {key for key, equation, _ in rows if key in ancestry and any(q == function or q not in present for q, _ in _alone(equation))}
    recorded = [(key, equation.atoms(AppliedUndef), None) for key, equation, _ in rows if key not in resolved]
    found = {q: path for q in parameters if (path := _path(recorded, q, variable, fixed))}
    if found or not resolved or not parameters:
        return found
    definition = next((right for left, right in _alone(selected) if left == function), None)
    motion = {key for key, equation, kind in rows if _has_rate(equation) and not _typed(equation) and (kind in RESTRICTED or graph.nodes[key].kind == 'balance')}
    state = [(key, equation) for key, equation, kind in rows if key not in motion and kind not in RESTRICTED and not _typed(equation)]
    residual, remaining = _reduced(state, resolved, function, definition, variable, independent | parameters)
    remaining += [(key, equation.atoms(AppliedUndef), None) for key, equation, _ in rows if key in motion]
    if definition is not None:
        remaining.append((source, present, {function}))
    for key, expression in residual.items():
        # Dependent relations cancel here, so a consistent model leaves no parameter.
        cancelled = {q for q in parameters if expression.has(q) and not _varies(expression, q)}
        remaining.append((key, expression.atoms(AppliedUndef) - cancelled, None))
    return {q: path for q in parameters if (path := _path(remaining, q, variable, fixed))}


@dataclass(frozen=True)
class Independence:
    """The independence that one recorded partial derivative rests on, to be proved again when relations are added."""
    key: str
    source: str
    variable: object
    independent: frozenset
    parameters: tuple
    function: object
    recorded: frozenset

    def _touched(self, graph, operations):
        """Whether a relation recorded after the proof shares a chain with a held parameter."""
        rows = [(key, equation.atoms(AppliedUndef) - self.independent) for key, equation, _ in _recorded(graph, self.source, operations)]
        if all(key in self.recorded for key, _ in rows):
            return False
        reached, size = {self.function, *self.parameters}, 0
        while size != len(reached):
            size = len(reached)
            for _, quantities in rows:
                if quantities & reached:
                    reached |= quantities
        return any(key not in self.recorded and quantities & reached for key, quantities in rows)

    def recheck(self, graph, operations):
        """Refuse the later relation that makes a quantity held by this derivative follow its variable."""
        if not self.parameters or not self._touched(graph, operations):
            return
        prove = lambda shown: _links(shown, self.source, self.variable, self.independent, set(self.parameters), self.function, operations)
        if not prove(graph):
            return
        # Only a refusal pays for this search: the first relation after which the proof fails.
        for later in [key for key, _, _ in _recorded(graph, self.source, operations) if key not in self.recorded]:
            keys = list(graph.nodes)
            shown = _Prefix({k: graph.nodes[k] for k in keys[:keys.index(later) + 1]})
            links = prove(shown)
            if links:
                break
        quantity, relation = min(links.items(), key=lambda item: str(item[0]))
        # A recorded row belongs to its operation: `operation.7.condition` was recorded by operation 7.
        location = '.'.join(later.split('.')[:2]) if later.startswith('operation.') else later
        reject(location, 'state_derivative_dependent', 'This relation links ' + str(quantity) + ' with ' + str(self.variable) + ' (' + ', '.join(relation) + '), but '
               + self.key + ' is a partial derivative with respect to ' + str(self.variable) + ' that holds ' + str(quantity) + ' as independent of it. '
               'Undo ' + self.key + ' first, then record the relation and substitute it before differentiating.')


@dataclass(frozen=True)
class _Prefix:
    """The graph as it stood after one of its rows."""
    nodes: dict


def differentiate_state(graph, key, source, variable, held, reason, family, operations):
    """Record (d source / d variable) at the named held quantities as one graph node.

    Returns the independence it rests on; the replay proves it again on its final graph."""
    if isinstance(variable, sp.Symbol):
        reject(key, 'state_derivative_variable', 'The selected variable is an independent coordinate or a constant. Use Differentiate for a coordinate; a partial derivative needs a state quantity.')
    if not is_state_quantity(variable):
        reject(key, 'state_derivative_variable', 'Select a state quantity, not a derivative or a state function, as the variable.')
    if variable in held:
        reject(key, 'state_derivative_held_variable', 'The variable ' + str(variable) + ' cannot also be held.')
    if len(set(held)) != len(held):
        reject(key, 'state_derivative_ambiguous', 'A held quantity is named twice.')
    wrong = [q for q in held if not is_state_quantity(q)]
    if wrong:
        reject(key, 'state_derivative_held_kind', 'Hold state quantities only; these are constants, derivatives or state functions: ' + _names(wrong) + '.')
    equation = graph.nodes[source].equation
    if not isinstance(equation, sp.Equality):
        reject(key, 'state_derivative_not_a_state_relation', 'Select an equation, not a domain condition.')
    if _has_rate(equation):
        reject(key, 'state_derivative_rate', 'The selected equation contains a rate. A held quantity is not constant in time, so a rate has no partial derivative here.')
    # Typed operators (state differentials, integrals over the region, gradients) are not state algebra.
    typed = _typed(equation)
    coordinates_of_motion = {a for node in graph.nodes.values() for q in node.equation.atoms(AppliedUndef) if is_state_quantity(q) for a in q.args}
    integral = next((i for i in equation.atoms(sp.Integral) if {limit[0] for limit in i.limits} & coordinates_of_motion), None)
    if integral is not None:
        reject(key, 'state_derivative_not_a_state_relation', 'The selected equation contains an integral over the coordinate ' + str(integral.limits[0][0])
               + '. It depends on a whole history or region, not on the state at one instant, so it is not a state relation.')
    if typed or equation.has(sp.Sum, sp.Min, sp.Max, sp.Piecewise, sp.Subs):
        reject(key, 'state_derivative_unsupported', 'This operation covers algebraic relations between state quantities, without '
               + (', '.join(sorted(typed)) if typed else 'sums over an index, min/max or piecewise terms') + '.')
    _require_state_relation(graph, key, source, operations)
    functions = state_functions(equation)
    if any(not (isinstance(a, sp.Symbol) or is_state_quantity(a)) for f in functions for a in f.args):
        reject(key, 'state_derivative_unsupported', 'The arguments of a state function must be state quantities.')
    coordinates = {f: {a for a in f.args if is_state_quantity(a)} for f in functions}
    dependent = [f for f in functions if variable in coordinates[f]]
    if not dependent:
        reject(key, 'state_derivative_no_state_function', 'No function in the selected equation has ' + str(variable) + ' as an argument. A relation between '
               'independent quantities only would constrain them; it does not define a partial derivative.')
    independent = max((coordinates[f] for f in dependent), key=len)
    other = next((f for f in dependent if not coordinates[f] <= independent), None)
    if other is not None:
        reject(key, 'state_derivative_ambiguous', 'State functions of ' + str(variable) + ' use different coordinates (' + _names(independent) + '; ' + _names(coordinates[other])
               + '), so what is held is ambiguous. Substitute until one coordinate set remains.')
    present = state_quantities(equation)
    absent = set(held) - present
    if absent:
        reject(key, 'state_derivative_ambiguous', 'These held quantities do not occur in the selected equation: ' + _names(absent) + '.')
    # Checked before completeness, so that adding a dependent quantity to the held set is never the way out.
    parameters = sorted((present - independent), key=str)
    links = _links(graph, source, variable, independent, set(parameters), dependent[0], operations)
    for quantity in parameters:
        own = any(left == quantity and right.has(variable) for left, right in _alone(equation))
        relation = (source,) if own else links.get(quantity)
        if relation:
            reject(key, 'state_derivative_dependent', str(quantity) + ' is linked to ' + str(variable) + ' by ' + ', '.join(relation)
                   + ', so its independence is not proved and it cannot be held. Substitute that relation first. If ' + str(quantity)
                   + ' occurs in several laws, substitution does not remove it: declare it as a function of the state quantities that determine it '
                   '(a standard potential, of the temperature) and use that function in every law.')
    missing = present - set(held) - {variable}
    if missing:
        reject(key, 'state_derivative_incomplete', 'The held set is incomplete. Name every other state quantity of the equation: ' + _names(missing) + '.')
    # Independent placeholders: the partial derivative cannot see time or a trajectory.
    placeholder = {q: sp.Dummy(q.func.__name__, real=True, positive=True if q.is_positive else None) for q in present}
    restore = {d: q for q, d in placeholder.items()}
    sides = [sp.diff(side.xreplace(placeholder), placeholder[variable]).xreplace(restore) for side in equation.args]
    if any(side.has(sp.sign, sp.Heaviside, sp.DiracDelta, sp.Subs) for side in sides):
        reject(key, 'state_derivative_unsupported', 'The derivative is not smooth or not explicit on the declared domain.')
    if parameters and sp.S.Zero in sides and sides[0] != sides[1]:
        reject(key, 'state_derivative_dependent', 'The selected equation ' + source + ' contains ' + str(variable) + ' only inside its state function, so a zero derivative would follow '
               'only from holding ' + _names(parameters) + '. Record how they depend on the state, or substitute that relation first.')
    if sides[0] == sides[1]:
        reject(key, 'state_derivative_trivial', 'Both sides have the same derivative; the result states nothing.')
    conditions = [reason, 'Partial derivative with respect to ' + str(variable) + '; held only in this derivative, at one instant and not constant in time: '
                  + (', '.join(str(q) for q in held) if held else 'nothing else')]
    if parameters:
        conditions.append('Not an argument of the state function; taken as independent of ' + str(variable) + ' because no recorded relation gives a dependence: ' + _names(parameters))
    graph.add(key, *sides, 'Partial derivative at the named held quantities', 'state_derivative', (source,), conditions, family,
              predicates=(HoldsForState(equation, sp.Tuple(variable, *held), evaluate=False),))
    return Independence(key, source, variable, frozenset(independent), tuple(parameters), dependent[0],
                        frozenset(item for item, _, _ in _recorded(graph, source, operations)))
