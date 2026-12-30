"""Admission of a gas outlet whose flow is deduced from the momentum balance.

The deduced mass flux must carry the balances of its volume. Publishing it beside another, prescribed flow would be
silently wrong, so a reconstruction alone is not enough: a selected balance has to depend on it. A flow that differs
between the matter and the energy balance is refused before, by the check of every active balance (`uncovered_balance`).
"""
from .derived_graph import LoweringError


def _occurs(system, quantity):
    """Whether a selected row still depends on `quantity` after the other recorded relations are applied."""
    others = {q: value for q, value in system.replacements.items() if q != quantity}
    rows = [*system.selection['states'], *system.selection.get('algebraic', [])]
    return any(system._expand(side, others).has(quantity) for row in rows
               for side in system.graph.nodes[row['equationId']].equation.args)


def check(system, owner, used):
    """`used`: ids of the equations behind the selected state and algebraic rows."""
    key = 'momentum.' + owner + '.expansion.mass-flux'
    selected = any(row['equationId'] == key for row in system.selection['reconstructions'])
    if key not in used and not (selected and _occurs(system, system.graph.nodes[key].equation.lhs)):
        raise LoweringError('unsupported_momentum_regime', 'Use the outlet flow deduced from the momentum balance of ' + owner +
                            ' in its balances; the flow of a pressure-driven outlet is not prescribed.', key)
