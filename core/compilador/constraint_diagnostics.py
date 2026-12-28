"""Locate which rows and quantities make an algebraic system incompatible or underdetermined.

Explanations only: nothing here solves, drops or repairs a row, and the caller has
already decided to reject the system. Three exact questions are answered.

* `structural_blocks`: which rows have too few unknowns and which unknowns have too few
  rows, from the bipartite row/unknown incidence (Dulmage-Mendelsohn coarse blocks).
* `conflicting_rows`: a minimal subset of polynomial rows without a common solution
  (deletion filter on the Groebner basis; removing any member leaves it consistent over
  the complex numbers, so the subset is minimal but need not be the only one).
* `null_directions`: the unknowns that can move without changing any row to first order,
  and the rows that are linearly dependent, from the exact null spaces of the Jacobian.
"""
import sympy as sp

from core.mathematics.graph import math_latex


def structural_blocks(edges, columns):
    """edges[row] lists its unknown indices. Returns (matching complete, over rows, over columns, under rows, under columns)."""
    matched = {}
    def augment(row, seen):
        for column in edges[row]:
            if column in seen:
                continue
            seen.add(column)
            if column not in matched or augment(matched[column], seen):
                matched[column] = row
                return True
        return False
    free_rows = {row for row in range(len(edges)) if not augment(row, set())}
    free_columns = set(range(columns)) - set(matched)
    # Alternating paths from the unmatched rows, then from the unmatched unknowns.
    over_rows, over_columns, pending = set(free_rows), set(), list(free_rows)
    while pending:
        for column in edges[pending.pop()]:
            if column not in over_columns:
                over_columns.add(column)
                if matched[column] not in over_rows:
                    over_rows.add(matched[column]); pending.append(matched[column])
    of_row = {row: column for column, row in matched.items()}
    under_rows, under_columns, pending = set(), set(free_columns), list(free_columns)
    while pending:
        column = pending.pop()
        for row in range(len(edges)):
            if column in edges[row] and row not in under_rows:
                under_rows.add(row)
                if of_row[row] not in under_columns:
                    under_columns.add(of_row[row]); pending.append(of_row[row])
    return (not free_rows and not free_columns, sorted(over_rows), sorted(over_columns), sorted(under_rows), sorted(under_columns))


def conflicting_rows(polynomials, symbols):
    """Indices of a minimal subset of rows without a common (complex) solution, or [] when they are consistent."""
    inconsistent = lambda rows: bool(rows) and list(sp.groebner([polynomials[i] for i in rows], *symbols, domain='QQ')) == [1]
    kept = list(range(len(polynomials)))
    if not inconsistent(kept):
        return []
    for index in list(kept):
        trial = [i for i in kept if i != index]
        if inconsistent(trial):
            kept = trial
    return kept


def null_directions(jacobian, symbols, point):
    """(dependent row indices, undetermined unknown indices) of the exact Jacobian at a rational point."""
    matrix = jacobian.subs({symbol: sp.Rational(str(value)) for symbol, value in zip(symbols, point)})
    support = lambda vectors: sorted({i for vector in vectors for i, value in enumerate(vector) if value != 0})
    return support(matrix.T.nullspace()), support(matrix.nullspace())


def describe(rows, quantities):
    return ('' if not rows else ' Rows: ' + ', '.join(rows) + '.') + ('' if not quantities else ' Quantities: ' + ', '.join(map(str, quantities)) + '.')


def annotate(diagnostic, message, rows, quantities, names):
    """Point an existing diagnostic at a subset. Keys and code stay those of the published contract."""
    diagnostic['message'] = message + describe(rows, names)
    if quantities:
        diagnostic['quantityIds'] = list(quantities)
    if rows:
        diagnostic['equationIds'] = list(rows)
        diagnostic['equationId'] = rows[0]
    return diagnostic


def recorded_origin(key, label, graph):
    """The recorded domain behind a condition that `key` carries after substituting a relation q = value.

    A substitution turns the domain of q into a predicate of the new row. The origin is
    named only when the same substitution reproduces that exact predicate; otherwise the row stays.
    """
    if key in graph.domains or key not in graph.nodes:
        return key
    for source in graph.nodes[key].inputs:
        equation = graph.nodes[source].equation
        if not isinstance(equation, sp.Equality):
            continue
        for domain, premise in graph.domains.items():
            if premise.quantity == equation.lhs:
                membership = sp.Contains(premise.quantity/premise.scale, premise.allowed, evaluate=False).xreplace({equation.lhs: equation.rhs})
                if membership in graph.nodes[key].predicates and math_latex(membership, graph.names) == label:
                    return domain
    return key


def explain_domain(error, blocked, violated, unknowns, graph, located, lead='Violated recorded condition'):
    """Name the bound and the recorded domain that stopped a solve; `located` also points the row identity at them."""
    rows, text = [], ''
    if blocked is not None:
        quantity = unknowns[blocked[0]]
        rows = [key for key, premise in graph.domains.items() if premise.quantity == quantity]
        text = f' The solution leaves the {blocked[1]} bound declared for {quantity}.'
        if rows:
            text += ' Recorded domain of this quantity: ' + '; '.join(key + ': ' + math_latex(graph.domains[key].expression, graph.names) for key in rows) + '.'
    elif violated:
        rows = [recorded_origin(*violated[0], graph)]
        label = math_latex(graph.domains[rows[0]].expression, graph.names) if rows[0] in graph.domains else violated[0][1]
        text = f' {lead} {rows[0]}: {label}.'
    error.diagnostic['message'] += text
    error.args = (error.diagnostic['message'],)
    error.located = rows
    if located and rows:
        error.diagnostic['equationIds'] = list(rows)
        error.diagnostic['equationId'] = rows[0]
    return error


def explain_singular(diagnostic, jacobian, symbols, point, bounds, row_ids, quantity_ids, names):
    """Say which unknowns a singular Jacobian leaves undetermined, at this point only or throughout the box."""
    # Primes spread the interior probe so that it meets no accidental symmetry of the seed.
    primes = [sp.prime(i + 5) for i in range(len(symbols))]
    interior = [lo + (hi - lo) * float(sp.Rational(p % 97 + 1, 101)) for p, (lo, hi) in zip(primes, bounds)]
    try:
        rows, columns = null_directions(jacobian, symbols, point)
        general = bool(null_directions(jacobian, symbols, interior)[1])
    except (ArithmeticError, ValueError, TypeError):
        return diagnostic
    if not columns or any(value.has(sp.zoo, sp.nan) for value in jacobian.subs(dict(zip(symbols, map(sp.Float, point))))):
        return diagnostic
    message = ('The selected rows are dependent and leave quantities undetermined; record the missing relation or reference value.' if general
               else 'The algebraic Jacobian is singular at the current point, not throughout the declared bounds.')
    return annotate(diagnostic, diagnostic['message'] + ' ' + message, [row_ids[i] for i in rows], [quantity_ids[i] for i in columns], [names[i] for i in columns])
