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
import sympy as sp
from sympy.core.function import AppliedUndef
from .errors import MathematicsError
from .validity import HoldsForState

# Recorded operations whose result holds only for the state or motion they impose.
RESTRICTED = {'zero': 'a zero condition', 'apply_zero': 'a zero condition', 'change_dependencies': 'removed dependencies',
              'state_variation': 'an imposed virtual variation', 'declare_rate': 'a declared rate', 'declare_condition': 'an initial or boundary condition',
              'restrict_to_boundary': 'a boundary restriction'}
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


def _depends_on(graph, quantity, variable, independent):
    """The recorded relation that makes a bare quantity a function of the variable, if any.

    Follows relations with the quantity alone on one side, through other quantities
    that are not independent coordinates of the state function."""
    relations = {}
    for item, node in graph.nodes.items():
        equation = node.equation
        if not isinstance(equation, sp.Equality) or any(isinstance(v, sp.Symbol) for d in equation.atoms(sp.Derivative) for v in d.variables):
            continue
        for left, right in ((equation.lhs, equation.rhs), (equation.rhs, equation.lhs)):
            if is_state_quantity(left) and not right.has(left):
                relations.setdefault(left, []).append((item, state_quantities(right)))
    visited, pending = {quantity}, [(quantity, None)]
    while pending:
        current, first = pending.pop()
        for item, others in relations.get(current, ()):
            if variable in others:
                return first or item
            for other in others - visited - independent:
                visited.add(other)
                pending.append((other, first or item))
    return None


def differentiate_state(graph, key, source, variable, held, reason, family, operations):
    """Record (d source / d variable) at the named held quantities as one graph node."""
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
    if any(isinstance(v, sp.Symbol) for d in equation.atoms(sp.Derivative) for v in d.variables):
        reject(key, 'state_derivative_rate', 'The selected equation contains a rate. A held quantity is not constant in time, so a rate has no partial derivative here.')
    # Typed operators (state differentials, integrals over the region, gradients) are not state algebra.
    typed = {type(f).__name__ for f in equation.atoms(sp.Function) if not isinstance(f, AppliedUndef) and type(f).__module__.startswith('core.')}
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
    for quantity in parameters:
        relation = _depends_on(graph, quantity, variable, independent)
        if relation:
            reject(key, 'state_derivative_dependent', str(quantity) + ' depends on ' + str(variable) + ' through ' + relation
                   + ', so it cannot be held. Substitute that relation first.')
    missing = present - set(held) - {variable}
    if missing:
        reject(key, 'state_derivative_incomplete', 'The held set is incomplete. Name every other state quantity of the equation: ' + _names(missing) + '.')
    # Independent placeholders: the partial derivative cannot see time or a trajectory.
    placeholder = {q: sp.Dummy(q.func.__name__, real=True, positive=True if q.is_positive else None) for q in present}
    restore = {d: q for q, d in placeholder.items()}
    sides = [sp.diff(side.xreplace(placeholder), placeholder[variable]).xreplace(restore) for side in equation.args]
    if any(side.has(sp.sign, sp.Heaviside, sp.DiracDelta, sp.Subs) for side in sides):
        reject(key, 'state_derivative_unsupported', 'The derivative is not smooth or not explicit on the declared domain.')
    if sides[0] == sides[1]:
        reject(key, 'state_derivative_trivial', 'Both sides have the same derivative; the result states nothing.')
    conditions = [reason, 'Partial derivative with respect to ' + str(variable) + '; held only in this derivative, at one instant and not constant in time: '
                  + (', '.join(str(q) for q in held) if held else 'nothing else')]
    if parameters:
        conditions.append('Not an argument of the state function; taken as independent of ' + str(variable) + ' because no recorded relation gives a dependence: ' + _names(parameters))
    graph.add(key, *sides, 'Partial derivative at the named held quantities', 'state_derivative', (source,), conditions, family,
              predicates=(HoldsForState(equation, sp.Tuple(variable, *held), evaluate=False),))
