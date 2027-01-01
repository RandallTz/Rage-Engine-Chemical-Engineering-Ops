"""Deduction of a reverse rate law's two constants from detailed balance and chemical equilibrium.

Every row is produced by the shared graph operations (substitute, isolate, differentiate, combine,
scale) from recorded roots: the two declared kinetic laws, the detailed-balance premise, the
chemical-equilibrium condition and thermodynamic definitions. No numerical value enters here and
no final formula is written: `kr` and `Er` are whatever the last two isolations return.

Notation, for the species of the reaction only (nu_i != 0). x*_i is the certified equilibrium composition of the
charge at Tref and C*_tot its total concentration: both are constants. mu*_i(theta) is the package potential of that
fixed mixture at the temperature theta, h_i(theta) its partial molar enthalpy, and
phi_i(theta) = mu*_i(theta) - R theta ln x*_i holds mu_i^0 and R theta ln gamma_i at x*.
C^_i(theta), x^_i(theta) and mu^_i(theta) belong to the frozen-coefficient equilibrium state: the state that satisfies
sum nu_i mu_i = 0 with the activity coefficients and the total concentration kept at the values of that mixture.
It is the equilibrium state of the charge at theta = Tref. At another temperature the equilibrium composition of the
charge moves, so it is not: K_c(theta) here is not the quotient along the charge.
"""
import sympy as sp

from core.balances.reaction_equations import declarations
from core.mathematics.constants import unit_basis
from core.mathematics.graph import solve_unique
from core.modelo.equation_manipulation import EquationGraph
from core.modelo.reaction_definition import coefficient
from core.unidades import interpretar

GAS_CONSTANT = sp.Rational('8.31446261815324')*unit_basis(interpretar('J/(mol*K)')['dimension'])


class ReverseRateError(ValueError):
    """A located refusal: `code` is stable, `path` names the declaration to review."""

    def __init__(self, code, message, path='motores.reverseRates', **detail):
        super().__init__(message)
        self.code, self.path, self.detail = code, path, detail
        self.diagnostics = [{'code': code, 'path': path, 'message': message, **({'detail': detail} if detail else {})}]


def concentration_unit(power):
    return '1' if power == 0 else f'(mol/m3)^{power}'


def check_pair(entry, forward, reverse):
    """Structural conditions for the mass-action quotient to be the equilibrium quotient; returns nu."""
    rows = {reaction['id']: reaction for reaction in entry['reactions']}
    for name in (forward, reverse):
        if name not in rows:
            raise ReverseRateError('reaction_missing', f'Reaction {name} is not declared in this volume.')
    if forward == reverse:
        raise ReverseRateError('reaction_pair', 'Select two different reactions: the forward law and its reverse.')
    f, r = rows[forward], rows[reverse]
    nu = {c: coefficient(v) for c, v in f['stoichiometry'].items()}
    if any(coefficient(r['stoichiometry'][c]) != -v for c, v in nu.items()):
        raise ReverseRateError('not_the_reverse', f'The stoichiometry of {reverse} is not the exact reverse of {forward}.')
    for row in (f, r):
        if row.get('factors'):
            raise ReverseRateError('rate_factors_present',
                'Reaction '+row['id']+' declares rate factors. Detailed balance then fixes the ratio of the two laws including those factors, '
                'so kf/kr is not the equilibrium quotient and this deduction does not hold. A reverse law written as a second reaction is not admitted either, '
                'because the zero of that pair is not the chemical equilibrium of the declared mechanism: extend the recorded mechanism instead.')
    difference = {c: r['orders'].get(c, 0)-f['orders'].get(c, 0) for c in nu}
    if any(difference[c] != nu[c] for c in nu):
        raise ReverseRateError('orders_not_mass_action',
            'The reverse minus forward concentration orders must equal the stoichiometric coefficients of the forward reaction, '
            'component by component. Otherwise zero net rate fixes a different product of concentrations from the equilibrium quotient, '
            'and kf/kr is not the equilibrium constant.', orderDifference={c: str(v) for c, v in difference.items()},
            stoichiometry={c: str(v) for c, v in nu.items()})
    if len(rows) != 2:
        raise ReverseRateError('coupled_reactions', 'The volume declares other reactions. The equilibrium composition then depends on all of them, '
                               'and this operation evaluates the composition of one reversible reaction only.')
    for row in (f, r):
        if 'arrhenius' not in row:
            raise ReverseRateError('arrhenius_required', f"Reaction {row['id']} needs its activation energy and reference temperature: "
                                   'the equilibrium constant is evaluated at that temperature.')
    return nu


def deduce(model, owner, forward, reverse):
    """The recorded deduction as (graph, units, names, results). Roots shared with the kinetic graph keep their ids."""
    entry = model['motores']['kineticReactions']['volumes'][owner]
    nu = check_pair(entry, forward, reverse)
    rows = {reaction['id']: reaction for reaction in entry['reactions']}
    kinetic, units, _, _ = declarations(model, owner)
    graph = EquationGraph(dict(kinetic.names)); units = dict(units)
    prefix = f'reaction.{owner}.reverse-rate.{reverse}.'

    def keep(key):
        """Copy a kinetic root with its own premises; the caller merges it by identity."""
        if key in graph.nodes: return key
        node = kinetic.nodes[key]
        for parent in node.inputs: keep(parent)
        graph.add(key, node.equation.lhs, node.equation.rhs, node.title, node.rule, node.inputs, node.assumptions,
                  node.family, node.kind, node.dependent, predicates=node.predicates)
        return key

    def key(name): return prefix+name

    def root(name, lhs, rhs, title, rule, kind, assumptions=(), inputs=(), family='thermodynamics', predicates=()):
        graph.add(key(name), lhs, rhs, title, rule, tuple(inputs), tuple(assumptions), family=family, kind=kind, predicates=predicates)
        return key(name)

    def substitute(name, source, relations, title):
        """Replace quantities by what the recorded relations themselves say about them."""
        mapping, guards = {}, []
        for relation, quantity in relations:
            value, conditions = _solve(graph.nodes[relation].equation, quantity, graph.names)
            mapping[quantity] = value; guards.extend(conditions)
        graph.substitute(key(name), source, mapping, title, tuple(guards), inputs=tuple(relation for relation, _ in relations))
        graph.nodes[key(name)].dependent = True
        return key(name)

    def derived(name): graph.nodes[key(name)].dependent = True; return key(name)

    t = sp.Symbol('t', real=True)
    symbol = lambda name, unit, **a: _declare(units, graph, sp.Symbol(name, **a), unit)
    Tref = next(q for q in units if str(q) == f'rate_reference_temperature_{forward}__{owner}')
    Tref_reverse = next(q for q in units if str(q) == f'rate_reference_temperature_{reverse}__{owner}')
    theta = symbol('T_equilibrium__'+owner, 'K', positive=True); graph.names[theta] = r'\theta'
    frozen = 'Activity coefficients and total concentration frozen at the equilibrium composition x* of the charge at the reference temperature'
    species = [c for c in nu if nu[c] != 0]
    change = sum(nu[c] for c in species)
    along = lambda name, c, unit, label: _declare(units, graph, sp.Function(f'{name}_{c}__{owner}', positive=True if name in ('frozen_state_concentration', 'frozen_state_fraction') else None, real=True)(theta), unit, label % c)
    ceq = {c: along('frozen_state_concentration', c, 'mol/m3', r'\hat C_{%s}') for c in species}
    x = {c: along('frozen_state_fraction', c, '1', r'\hat x_{%s}') for c in species}
    mu = {c: along('frozen_state_potential', c, 'J/mol', r'\hat\mu_{%s}') for c in species}
    held = {c: _declare(units, graph, sp.Symbol(f'reference_equilibrium_fraction_{c}__{owner}', positive=True), '1', r'x^{*}_{%s}' % c) for c in species}
    potential = {c: along('fixed_mixture_potential', c, 'J/mol', r'\mu^{*}_{%s}') for c in species}
    phi = {c: along('scale_potential', c, 'J/mol', r'\varphi_{%s}') for c in species}
    h = {c: along('partial_enthalpy', c, 'J/mol', r'\bar h_{%s}') for c in species}
    total = symbol('equilibrium_total_concentration__'+owner, 'mol/m3', positive=True); graph.names[total] = r'C^{*}_{\mathrm{tot}}'
    Kc = _declare(units, graph, sp.Function(f'equilibrium_quotient_{forward}__{owner}', positive=True)(theta), concentration_unit(change), r'K_c(\theta)')
    dH = _declare(units, graph, sp.Function(f'reaction_enthalpy_{forward}__{owner}', real=True)(theta), 'J/mol', r'\Delta_r H(\theta)')
    k = {}
    for name in (forward, reverse):
        order = sum(rows[name]['orders'].values())
        k[name] = _declare(units, graph, sp.Function(f'rate_function_{name}__{owner}', positive=True)(theta),
                           f'(mol/m3)^{1-order}/s', r'k_{\mathrm{%s}}(\theta)' % name.replace('_', r'\_'))

    # 1. Kinetics at the equilibrium state.
    laws = {name: keep(f'reaction.{owner}.kinetics.{name}') for name in (forward, reverse)}
    rate = {name: graph.nodes[laws[name]].equation.lhs for name in laws}
    balance = root('detailed-balance', rate[forward], rate[reverse], 'Detailed balance: zero net rate at the frozen-coefficient equilibrium state', 'declared_condition', 'constraint',
        ('Declared kinetic premise, not a consequence of conservation: the forward and reverse laws describe the same elementary path and cancel at the equilibrium state',
         'Imposed in value and in first temperature derivative at the reference temperature only; two constants cannot satisfy it at every temperature when the reaction enthalpy varies',
         frozen+'. The value condition is the equilibrium of the charge; the slope condition is not the slope along the charge, whose equilibrium composition moves with temperature'),
        inputs=tuple(laws.values()), family='matter')
    current = substitute('equal-laws', balance, [(laws[forward], rate[forward]), (laws[reverse], rate[reverse])], 'Substitute both declared rate laws')
    state = []
    T = sp.Function('T__'+owner)(t)
    state.append((root('state.temperature', T, theta, 'Evaluate at the equilibrium temperature', 'declared_condition', 'constraint', family='matter'), T))
    for c in species:
        concentration = sp.Function(f'concentration_{c}__{owner}')(t)
        state.append((root('state.concentration.'+c, concentration, ceq[c], 'Evaluate at the frozen-coefficient equilibrium state (the equilibrium composition of the charge at the reference temperature)', 'declared_condition', 'constraint', family='matter'), concentration))
    # An inert or catalyst with a concentration order enters both laws alike; its value cancels.
    present = [pair for pair in state if graph.nodes[current].equation.has(pair[1])]
    if Tref_reverse != Tref:
        same = root('state.reference', Tref_reverse, Tref, 'Both laws use one reference temperature', 'declared_condition', 'constraint', family='matter')
        present.append((same, Tref_reverse))
    current = substitute('equal-laws-at-equilibrium', current, present, 'Evaluate the equal rates at the frozen-coefficient equilibrium state')
    for name in (forward, reverse):
        constant = next(q for q in units if str(q) == f'rate_constant_{name}__{owner}')
        energy = next(q for q in units if str(q) == f'activation_energy_{name}__{owner}')
        definition = root('rate-function.'+name, k[name], constant*sp.exp(-energy/GAS_CONSTANT*(1/theta-1/Tref)), 'Define the temperature-dependent rate constant of '+name,
                          'definition', 'definition', family='matter')
        current = substitute('rate-function-form.'+name, current, [(definition, constant)], 'Express the law of '+name+' with its rate constant at the equilibrium temperature')
    forward_product = sp.prod([ceq.get(c, sp.Function(f'concentration_{c}__{owner}')(t))**n for c, n in rows[forward]['orders'].items()])
    graph.transform(key('mass-action-quotient'), current, lambda e: sp.powsimp(sp.cancel(e/(k[reverse]*forward_product))), 'Divide by the reverse constant and the forward concentration product',
                    'divide', (sp.Ne(forward_product, 0, evaluate=False),))
    quotient = derived('mass-action-quotient')

    # 2. The equilibrium quotient in the basis of the rate law.
    definition = root('equilibrium-quotient', Kc, sp.prod([ceq[c]**nu[c] for c in species]), 'Define the equilibrium quotient in molar concentrations (the basis of the rate law)', 'definition', 'definition', (frozen,))
    graph.combine(key('detailed-balance-quotient'), (quotient, definition), 'Subtract the quotient definition: the concentration products cancel only when the order difference equals the stoichiometry', weights=(sp.S.One, sp.S.NegativeOne))
    graph.nodes[key('detailed-balance-quotient')].family = 'matter'   # it constrains the two rate constants; its descendants inherit the panel
    if graph.nodes[key('detailed-balance-quotient')].equation.rhs != 0:
        raise ReverseRateError('orders_not_mass_action', 'The concentration products of the two rate laws do not cancel the equilibrium quotient.')
    graph.transform(key('kinetic-equilibrium'), key('detailed-balance-quotient'), lambda e: sp.expand(e*k[reverse]), 'Scale by the reverse rate constant', 'multiply')
    kinetic_equilibrium = derived('kinetic-equilibrium')
    definitions = [(key('rate-function.'+name), k[name]) for name in (forward, reverse)]
    explicit = substitute('explicit-constants', kinetic_equilibrium, definitions, 'Substitute the two temperature-dependent rate constants')

    # 3. Chemical equilibrium gives the quotient from the package potentials.
    condition = root('chemical-equilibrium', sum(nu[c]*mu[c] for c in species), 0, 'Chemical equilibrium at fixed temperature and pressure: the Gibbs energy is stationary along the extent',
                     'declared_law', 'constraint', ('Single stable liquid phase; one independent reaction on one charge', frozen))
    for c in species:
        root('reference-composition.'+c, held[c], x[c].xreplace({theta: Tref}), 'The fixed mixture is the equilibrium composition of the charge at the reference temperature', 'definition', 'definition')
    fractions = []
    for c in species:
        fractions.append((root('concentration.'+c, ceq[c], total*x[c], 'Molar concentration from mole fraction and the frozen total concentration n/V', 'definition', 'definition'), ceq[c]))
    potentials = []
    for c in species:
        potentials.append((root('potential-scale.'+c, x[c], sp.exp((mu[c]-phi[c])/(GAS_CONSTANT*theta)), 'Mole fraction from the potential and the mole-fraction-scale potential of the fixed mixture', 'definition', 'definition', (frozen,)), x[c]))
    value = substitute('quotient-in-fractions', definition, fractions, 'Change the quotient from concentrations to mole fractions')
    value = substitute('quotient-in-potentials', value, potentials, 'Express the mole fractions with chemical potentials')
    value = substitute('quotient-at-equilibrium', value, [(condition, mu[species[-1]])], 'Apply the chemical-equilibrium condition')

    # 4. Reverse constant: evaluate at the reference temperature and isolate.
    reference = root('reference-temperature', theta, Tref, 'Evaluate at the reference temperature of the rate laws', 'declared_condition', 'constraint', family='matter')
    at_reference = substitute('value-at-reference', explicit, [(reference, theta)], 'Evaluate detailed balance at the reference temperature')
    kr = next(q for q in units if str(q) == f'rate_constant_{reverse}__{owner}')
    Er = next(q for q in units if str(q) == f'activation_energy_{reverse}__{owner}')
    kf = next(q for q in units if str(q) == f'rate_constant_{forward}__{owner}')
    Ef = next(q for q in units if str(q) == f'activation_energy_{forward}__{owner}')
    graph.isolate(key('reverse-constant'), at_reference, kr, 'Isolate the reverse rate constant'); derived('reverse-constant')

    # 5. Reverse activation energy: first temperature derivative at the reference temperature.
    graph.differentiate(key('slope'), explicit, theta, 'Differentiate detailed balance with respect to temperature at frozen activity coefficients and total concentration'); derived('slope')
    slope = substitute('slope-value-eliminated', key('slope'), [(explicit, kf)], 'Eliminate the forward constant with the undifferentiated balance')
    slope = substitute('slope-quotient', slope, [(value, Kc)], 'Substitute the equilibrium quotient')
    graph.transform(key('slope-evaluated'), slope, lambda e: e.doit(), 'Evaluate the derivative at frozen equilibrium composition and total concentration', 'chain_rule',
                    ('Frozen-composition derivative: x* and C*_tot are constants, so the shift of the equilibrium composition of the charge with temperature is not included',))
    slope = derived('slope-evaluated')
    helmholtz = []
    for c in species:
        d, dmu = sp.Derivative(phi[c], theta), sp.Derivative(potential[c], theta)
        scale = root('scale-potential.'+c, phi[c], potential[c]-GAS_CONSTANT*theta*sp.log(held[c]), 'Define the mole-fraction-scale potential of the fixed mixture (standard potential plus R T ln gamma at x*)', 'definition', 'definition')
        law = root('gibbs-helmholtz.'+c, h[c], potential[c]-theta*dmu, 'Partial molar enthalpy from the potential (H = G + T S, S = -dG/dT)', 'declared_law', 'definition',
                   ('Derivative at fixed pressure and fixed composition x*, the equilibrium composition of the charge at the reference temperature',))
        graph.differentiate(key('scale-slope.'+c), scale, theta, 'Differentiate the mole-fraction-scale potential at fixed composition'); derived('scale-slope.'+c)
        row = substitute('scale-slope-enthalpy.'+c, key('scale-slope.'+c), [(law, dmu)], 'Substitute the Gibbs-Helmholtz relation')
        helmholtz.append((substitute('scale-slope-closed.'+c, row, [(scale, potential[c])], 'Return to the mole-fraction-scale potential'), d))
    slope = substitute('slope-enthalpies', slope, helmholtz, 'Replace the temperature derivatives by partial molar enthalpies')
    enthalpy = root('reaction-enthalpy', dH, sum(nu[c]*h[c] for c in species), 'Define the reaction enthalpy in the fixed equilibrium mixture x*', 'definition', 'definition')
    slope = substitute('van-t-hoff', slope, [(enthalpy, h[species[-1]])], 'Collect the reaction enthalpy (van \'t Hoff relation)')
    slope = substitute('slope-at-reference', slope, [(reference, theta)], 'Evaluate at the reference temperature')
    factor = kr*total**change*sp.exp(-sum(nu[c]*phi[c].xreplace({theta: Tref}) for c in species)/(GAS_CONSTANT*Tref))/(GAS_CONSTANT*Tref**2)
    graph.transform(key('slope-scaled'), slope, lambda e: sp.expand(sp.cancel(sp.expand(e)/factor)) if e != 0 else e, 'Divide by the common positive factor K_c kr/(R T^2)', 'divide', (sp.Ne(kr, 0, evaluate=False),))
    slope = derived('slope-scaled')
    graph.isolate(key('reverse-energy'), slope, Er, 'Isolate the reverse activation energy'); derived('reverse-energy')

    # 6. The same quotient in the activity basis, for the record of K_a, K_x and K_c.
    gamma = {c: along('activity_coefficient', c, '1', r'\gamma^{*}_{%s}') for c in species}
    activity = {c: along('activity', c, '1', r'a_{%s}') for c in species}
    Ka = _declare(units, graph, sp.Function(f'activity_quotient_{forward}__{owner}')(theta), '1', r'K_a(\theta)')
    source = root('activity-quotient', Ka, sp.prod([activity[c]**nu[c] for c in species]), 'Define the thermodynamic equilibrium constant in activities (pure liquid at T and P)', 'definition', 'definition')
    relations = [(root('activity.'+c, activity[c], gamma[c]*ceq[c]/total, 'Activity from the activity coefficient of the fixed mixture and the mole fraction', 'definition', 'definition'), activity[c]) for c in species]
    substitute('activity-basis', source, relations, 'Relate the activity and concentration bases')

    results = {'rateConstantId': key('reverse-constant'), 'energyId': key('reverse-energy'),
               'symbols': {'kf': kf, 'kr': kr, 'Ef': Ef, 'Er': Er, 'Kc': Kc.xreplace({theta: Tref}), 'dH': dH.xreplace({theta: Tref})}}
    return graph, units, results


def _solve(equation, quantity, names):
    """The shared unique-branch solver, with exponentials free of the unknown renamed as positive factors.

    The renaming is a bijection on subexpressions, so the solution and its conditions are exact; it only keeps the
    polynomial machinery from factoring inside exponents that carry the dimensioned gas constant."""
    if equation.lhs == quantity and not equation.rhs.has(quantity):
        return equation.rhs, ()
    opaque = {e: sp.Dummy('factor', positive=True) for e in equation.atoms(sp.exp) if not e.has(quantity)}
    value, conditions = solve_unique(equation.xreplace(opaque), quantity, names)
    back = {dummy: e for e, dummy in opaque.items()}
    return value.xreplace(back), tuple(c.xreplace(back) for c in conditions)


def _declare(units, graph, quantity, unit, label=None):
    units[quantity] = unit
    if label: graph.names[quantity] = label
    return quantity


def evaluate(graph, results, values):
    """kr and Er [SI] by evaluating the two isolated rows; the caller supplies kf, Ef, Kc and dH."""
    from core.mathematics.constants import si_magnitude
    symbols = results['symbols']; output = {}
    for name, key in (('kr', results['rateConstantId']), ('Er', results['energyId'])):
        expression = si_magnitude(graph.nodes[key].equation.rhs).xreplace({symbols[k]: sp.Float(v, 30) if not isinstance(v, sp.Rational) else v for k, v in values.items()})
        if expression.is_number is not True:
            raise ReverseRateError('deduction_incomplete', 'The isolated row still contains undetermined quantities: '+', '.join(sorted(map(str, expression.free_symbols))))
        output[name] = float(expression)
    return output
