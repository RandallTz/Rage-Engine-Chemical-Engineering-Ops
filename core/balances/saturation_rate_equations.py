"""Deduction of the saturation rate factor from a catalytic site balance.

Version 3 of `rage.kinetic-reactions` lets a declared reaction carry dimensionless factors. The
saturation factor is not written as a finished formula: every row here is produced by the shared graph
operations (substitute, isolate) from four recorded roots,

    total site concentration      E_tot = E + ES + ESS
    substrate complex             K_S ES = E S            (rapid equilibrium)
    inhibited complex             K_I ESS = ES S          (rapid equilibrium, dead end)
    productive step               r = k_cat ES (remaining orders, other factors, Arrhenius)

and the rate constant of the declaration, k = k_cat E_tot. The balance is written in the free site and
solved for it, so every step divides by a declared positive constant and an empty reactor (S = 0) stays
inside the recorded domain; the productive complex follows from the free site. What
`S/(K_S + S + S^2/K_I)` is, is whatever the last substitution returns. Without the inhibited complex the
same rows give `S/(K_S + S)`.

`record` writes those rows into the kinetic graph itself and returns the key of the row that *is* the
kinetic law of the declaration, so `core.balances.reaction_equations.declarations` never writes a
saturation factor by hand: remove or tamper with a step here and the kinetic row cannot be built at all
(`tests/test_saturation_kinetics.py`). The remaining orders, the product-inhibition factors and the
Arrhenius ratio travel through the chain inside the productive step, with their own units.

The premises are declared, not deduced: the total site concentration is constant (the catalyst is not a
component of the balance), the two complexes are in rapid equilibrium with the free enzyme, and the
productive step is first order in the productive complex. `K_S` and `K_I` are the declared half-saturation
and substrate-inhibition concentrations of the factor; they are dissociation constants of this mechanism,
so a measured pair fitted to another mechanism does not transfer.

The linear product-inhibition factor `1 - c/Cm` has no such mechanism here: it is a declared empirical
closure with its source and its domain `c < Cm`, recorded as a premise of the productive step and not
derived. A second saturation factor in the same reaction is refused by the contract reader, because the
mechanism of two substrates binding the same site is not recorded here.
"""
import sympy as sp

from core.modelo.equation_manipulation import EquationGraph


class SaturationRateError(ValueError):
    """A located refusal: `code` is stable, `path` names the declaration to review."""

    def __init__(self, code, message, path='motores.kineticReactions'):
        super().__init__(message)
        self.code, self.path = code, path
        self.diagnostics = [{'code': code, 'path': path, 'message': message}]


def factor_of(entry, rid, component):
    """The declared saturation factor of one reaction and component, or a refusal."""
    rows = {reaction['id']: reaction for reaction in entry['reactions']}
    if rid not in rows:
        raise SaturationRateError('reaction_missing', 'Reaction '+str(rid)+' is not declared in this volume.')
    for factor in rows[rid].get('factors', ()):
        if factor['kind'] == 'saturation' and factor['componentId'] == component:
            return factor
    raise SaturationRateError('factor_missing', 'Reaction '+str(rid)+' declares no saturation factor in component '+str(component)+'.')


def record(graph, units, owner, rid, component, quantities, target, sources):
    """Write the mechanism of one saturation factor into `graph` and return the key of the kinetic row.

    `quantities` carries the symbols the declaration already owns: the rate `rate`, its constant `constant`,
    the concentration `concentration` of the saturating component, the half-saturation `half_saturation`, the
    optional `substrate_inhibition`, the sum `order` of the declared mass-action orders and `rest`, everything
    the law carries besides the saturation (the remaining orders, the other factors and the Arrhenius ratio).
    `target` is the key the kinetic row must have, and `sources` the inputs it must keep besides this chain.
    """
    prefix = 'reaction.'+owner+'.saturation.'+rid+'.'+component+'.'
    rate = quantities['rate']; k = quantities['constant']; S = quantities['concentration']
    Ks = quantities['half_saturation']; Ki = quantities.get('substrate_inhibition')
    rest = quantities.get('rest', sp.S.One); order = quantities.get('order', 0)

    def named(name, unit, label, **assume):
        quantity = sp.Symbol(name+'__'+owner, **assume)
        units[quantity] = unit; graph.names[quantity] = label
        return quantity

    def root(name, lhs, rhs, title, rule, kind, assumptions=(), predicates=(), inputs=()):
        graph.add(prefix+name, lhs, rhs, title, rule, tuple(inputs), tuple(assumptions),
                  family='matter', kind=kind, predicates=tuple(predicates))
        return prefix+name

    def substitute(name, source, relations, title, key=None, inputs=()):
        mapping, guards = {}, []
        for relation, quantity in relations:
            equation = graph.nodes[relation].equation
            if equation.lhs == quantity and not equation.rhs.has(quantity):
                value, conditions = equation.rhs, ()
            else:
                from core.mathematics.graph import solve_unique
                value, conditions = solve_unique(equation, quantity, graph.names)
            mapping[quantity] = value; guards.extend(conditions)
        name = key or prefix+name
        graph.substitute(name, source, mapping, title, tuple(guards),
                         inputs=tuple(r for r, _ in relations)+tuple(inputs))
        return name

    total = named('site_concentration_'+rid, 'mol/m3', r'E_{\mathrm{tot}}', positive=True)
    free = named('free_site_'+rid, 'mol/m3', r'E', positive=True)
    bound = named('substrate_complex_'+rid, 'mol/m3', r'ES', positive=True)
    dead = named('inhibited_complex_'+rid, 'mol/m3', r'ESS', positive=True) if Ki is not None else None
    turnover = named('turnover_'+rid, f'(mol/m3)^{-order}/s', r'k_{\mathrm{cat}}', positive=True)

    balance = root('site-balance', total, free+bound+(dead if dead is not None else 0),
                   'Declared total catalytic site concentration', 'declared_condition', 'constraint',
                   ('The catalyst is declared at a constant concentration and is not a component of the balance; '
                    'sites are free, bound to the substrate, or bound twice',),
                   (sp.Gt(total, 0),))
    complex_equilibrium = root('substrate-complex', Ks*bound, free*S,
                               'Rapid equilibrium of the substrate complex; K_S is its dissociation concentration',
                               'declared_law', 'constraint',
                               ('Declared kinetic premise: the binding steps are fast against the productive step, '
                                'so the complexes stay at their equilibrium with the free site',),
                               (sp.Gt(Ks, 0), sp.Ge(S, 0)))
    productive = root('productive-step', rate, turnover*bound*rest,
                      'The rate is first order in the productive complex', 'declared_law', 'constitutive',
                      quantities.get('assumptions', ()) +
                      ('Declared mechanism: only the substrate complex turns over, and the step is irreversible',),
                      (sp.Gt(turnover, 0),)+tuple(quantities.get('predicates', ())), inputs=sources)
    # The balance is written in the FREE site and solved for it, never for the complex: every step here
    # divides by a declared positive constant, so no row needs the substrate concentration to be nonzero and
    # an empty reactor (c = 0) stays inside the recorded domain (review of 59836739, N2). Solving instead for
    # the free site out of `K_S ES = E S` would divide by S and exclude that state from the whole chain.
    dead_row = None if Ki is None else root('inhibited-complex', Ki*dead, bound*S,
                                            'Rapid equilibrium of the dead-end complex; K_I is its dissociation concentration',
                                            'declared_law', 'constraint',
                                            ('Declared mechanism: the second substrate binds the complex and does not turn over',),
                                            (sp.Gt(Ki, 0), sp.Ge(S, 0)))
    source = balance
    if dead_row is not None:
        source = substitute('site-balance-in-complex', source, [(dead_row, dead)],
                            'Replace the dead-end complex by what its equilibrium says about it')
    in_free = substitute('site-balance-in-free', source, [(complex_equilibrium, bound)],
                         'Replace the substrate complex by what its equilibrium says about it')
    graph.isolate(prefix+'free-site', in_free, free, 'Isolate the free site')
    graph.nodes[prefix+'free-site'].dependent = True
    in_free_complex = substitute('complex-in-free', complex_equilibrium, [(prefix+'free-site', free)],
                                 'Write the substrate complex with the free site the balance gives')
    graph.isolate(prefix+'complex', in_free_complex, bound, 'Isolate the productive complex')
    graph.nodes[prefix+'complex'].dependent = True
    in_substrate = substitute('rate-in-substrate', productive, [(prefix+'complex', bound)],
                              'Substitute the productive complex into the rate')
    constant = root('rate-constant', turnover, k/total,
                    'The turnover follows from the declared rate constant and the declared catalyst concentration',
                    'definition', 'definition',
                    ('The catalyst concentration is declared, not solved; the declared rate constant holds it '
                     'together with the turnover, k = k_cat E_tot',))
    return substitute('rate-factor', in_substrate, [(constant, turnover)],
                      'Express the rate with the declared rate constant', key=target)


def deduce(model, owner, rid, component):
    """The recorded deduction as (graph, units, key), read from the kinetic graph the Model actually builds."""
    from core.balances.reaction_equations import declarations
    entry = model['motores']['kineticReactions']['volumes'][owner]
    factor_of(entry, rid, component)
    graph, units, _, _ = declarations(model, owner)
    key = 'reaction.'+owner+'.kinetics.'+rid
    if not any(node.startswith('reaction.'+owner+'.saturation.'+rid+'.'+component+'.') for node in graph.nodes):
        raise SaturationRateError('deduction_missing', 'The mechanism of the saturation factor is not in the graph.')
    return graph, units, key


def factor_expression(graph, key, rate):
    """The deduced factor itself: the isolated rate divided by its declared rate constant."""
    equation = graph.nodes[key].equation
    if equation.lhs != rate:
        raise SaturationRateError('deduction_incomplete', 'The last row does not give the declared rate.')
    return equation.rhs
