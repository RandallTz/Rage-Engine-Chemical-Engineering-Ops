"""Admissibility of named process rates under a recorded equation graph (F5).

An equilibrium condition needs rates that may take both signs independently. That is established here
by construction, not by a list of forbidden cases.

At one instant the state (T, P, V, amounts, potentials) is given and its time derivatives, the
boundary integrals and the rates are the unknowns. Every recorded equation is written at that level:
an equation between state quantities enters through its time derivative, and dX of a differential
relation becomes dX/dt. The unknowns other than the named rates are then eliminated one by one.
The rates are admissible only if every equation becomes an identity or loses the named rates: any
values of the rates can then be completed to a solution of everything recorded. An equation in which
a named rate remains is refused, whether it contradicts the rate or is only not supported.

Two kinds of statement cannot be eliminated and are accepted only from a closed list: premises about
position-dependent fields linked to the rates, and sign premises.

Limits. The elimination is exact for a generic state: a pivot is a number, a constant or a sum of
products of T, P, V, m, n and mean densities with one sign, taken as nonzero. The state is interior to the recorded
sign domains of state quantities. Only recorded statements count: a restriction known to the user but
not recorded, conservation of elements or charge beyond total mass, and relations between integrals
that no recorded step relates are not detected.
"""
import sympy as sp
from sympy.core.function import AppliedUndef

from .errors import MathematicsError
from .operators import BoundaryFlux, Divergence, StateDifferential, VolumeIntegral, is_coordinate

INTEGRALS = (VolumeIntegral, BoundaryFlux)
# Fields whose boundary integral is a normal component. A uniform vector has zero net flux.
VECTORS = ('velocity_energy__', 'boundary_velocity_energy__', 'heat_flux_energy__', 'entropy_flux__', 'stress_power_flux__',
           'viscous_power_flux__', 'j__', 'v__', 'v_b__')
# Operations whose result follows from their inputs; they add no premise.
DERIVED = ('declare_symbol', 'declare_function', 'combine', 'multiply', 'divide', 'expand', 'factor', 'volume_integrate', 'gauss', 'reynolds',
           'isolate', 'substitute', 'differentiate', 'integrate', 'factor_uniform', 'substitute_integral', 'integrate_inequality',
           'apply_inequality', 'expand_normal_derivative', 'expand_spatial_operators', 'restrict_to_boundary')
# Operations whose premises on fields are part of the second-law deduction itself.
STRUCTURAL = ('declare_entropy_balance', 'close_boundary', 'partition_boundary', 'process_rate', 'equilibrium_condition')
# Field premises of the physical journals that leave the sources and inventories free.
JOURNAL_RULES = ('declared_law', 'definition', 'constitutive_relation', 'mass_average_identity', 'boundary_partition', 'transport_theorem',
                 'uniform_volume_integral', 'uniform_surface_integral', 'constitutive_choice')
JOURNAL_ZERO = ('kinetic_specific__', 'viscous_power_flux__', 'body_power_density__', 'energy_source_density__', 'boundary_velocity_energy__')
JOURNAL_UNIFORM = (('p', 'P'), ('u_specific', 'u_mean'))
# State fields whose sign premise is satisfied by an interior state.
SIGNED_FIELDS = ('T__', 'p__', 'rho__', 'rho_mixture__')
POSITIVE = ('T__', 'P__', 'V__', 'm__', 'n_', 'm_total__', 'rho_mean__', 'rho_mean_mixture__')


def reject(key, code, message):
    error = MathematicsError(key + ': ' + message)
    error.code = code
    error.location = key
    raise error


def name(quantity):
    return quantity.func.__name__ if isinstance(quantity, AppliedUndef) else str(quantity)


def is_field(function):
    return any(is_coordinate(s) for s in function.free_symbols)


def states(graph):
    """Quantities that describe the state: those of a differential state relation, and every inventory with a rate."""
    found = set()
    for node in graph.nodes.values():
        if node.equation.has(StateDifferential) and node.rule == 'declared_law':
            found |= node.equation.atoms(AppliedUndef)
        for derivative in node.equation.atoms(sp.Derivative):
            if isinstance(derivative.args[0], AppliedUndef) and len(derivative.args[0].args) == 1:
                found.add(derivative.args[0])
    return found


def sides(node):
    return node.equation.lhs, node.equation.rhs


def operation_kind(id_, operations):
    parts = id_.split('.')
    return operations[int(parts[1]) - 1]['kind'] if parts[0] == 'operation' else None


def uniformity(node):
    """f(x, t) = f(t) for a scalar: the only field premise that adds no restriction in time."""
    if node.rule != 'assumption' or not isinstance(node.equation, sp.Equality):
        return False
    field, uniform = sides(node)
    return isinstance(field, AppliedUndef) and isinstance(uniform, AppliedUndef) and field.func == uniform.func and is_field(field) \
        and field.args[-1] in uniform.args and set(uniform.args) < set(field.args) and not name(field).startswith(VECTORS)


def not_premises(graph, operations):
    """Results of a virtual variation or of an equilibrium condition: neither describes the process.

    A premise recorded on such a row is still a premise."""
    found = set()
    for id_, node in graph.nodes.items():
        kind = operation_kind(id_, operations)
        if node.rule == 'two_sided_inequality' or kind == 'state_variation' \
                or (kind in DERIVED or node.rule == 'substitution') and found.intersection(node.inputs):
            found.add(id_)
    return found


class RateLevel:
    """The recorded equations at one instant, with every unknown except the named rates eliminated."""

    def __init__(self, graph, key, rates, time, operations):
        self.graph, self.key, self.rates, self.time, self.operations = graph, key, tuple(rates), time, operations
        self.states = states(graph)
        self.physical = {f for k, n in graph.nodes.items() if not k.startswith('operation.') for f in n.equation.atoms(AppliedUndef)}
        self.values, self.constants, self.rows = {}, {}, []
        self.uniform = {n.equation.lhs: n.equation.rhs for n in graph.nodes.values() if uniformity(n)}
        self.skipped = not_premises(graph, operations)
        self.local = []
        for id_, node in graph.nodes.items():
            if id_ in self.skipped or not isinstance(node.equation, sp.Equality):
                continue
            row = self.lumped(node.equation.lhs - node.equation.rhs)
            if row is None and not node.equation.has(*INTEGRALS):
                row = self.lumped((node.equation.lhs - node.equation.rhs).xreplace(self.uniform))
            if row is None:
                self.local.append(id_)
            elif row != 0:
                self.rows.append([id_, row, sides(node)])
        self.fix_constants()
        self.name_values()
        self.eliminate()

    # -- expressions at the level of rates

    def opaque(self, expression):
        """Outermost integrals and derivatives, each one unknown."""
        found = set()

        def visit(node):
            if isinstance(node, INTEGRALS) or isinstance(node, sp.Derivative):
                found.add(node)
            else:
                for item in node.args:
                    visit(item)
        visit(expression)
        return found

    def lumped(self, expression):
        """The expression with dX read as dX/dt, or None when it is not a relation at one instant."""
        differentials = expression.atoms(StateDifferential)
        if any(not isinstance(d.args[0], AppliedUndef) or d.args[0].args != (self.time,) for d in differentials):
            return None
        expression = expression.xreplace({d: sp.Derivative(d.args[0], self.time) for d in differentials})
        rest = expression.xreplace({a: sp.Dummy() for a in self.opaque(expression)})
        if rest.has(Divergence, sp.Integral, sp.Subs, StateDifferential) or any(is_field(f) for f in rest.atoms(AppliedUndef)) \
                or any(is_coordinate(s) for s in rest.free_symbols):
            return None
        return None if any(isinstance(a, sp.Derivative) and a.variable_count != ((self.time, 1),) for a in self.opaque(expression)) else expression

    def reduced(self, expression):
        """Numerator of the expression after every known value; zero when the equation is an identity."""
        for _ in range(60):
            atoms = {a: self.values[a] for a in self.opaque(expression) if a in self.values}
            changed = expression.xreplace(atoms) if atoms else expression
            functions = {f: self.values[f] for f in self.free(changed) if f in self.values}
            if functions:
                changed = self.replace_functions(changed, functions)
            if self.constants:
                changed = changed.xreplace(self.constants)
            if changed == expression:
                break
            expression = changed
        return expression

    def replace_functions(self, expression, functions):
        """Replace values outside integrals, and the derivative of a replaced quantity by the derivative of its value."""
        held = {}
        for atom in self.opaque(expression):
            if isinstance(atom, sp.Derivative) and atom.args[0] in functions:
                held[atom] = self.rate_of(functions[atom.args[0]])
            else:
                held[atom] = atom
        masks = {atom: sp.Dummy() for atom in held}
        return expression.xreplace(masks).xreplace(functions).xreplace({masks[a]: v for a, v in held.items()})

    def free(self, expression):
        """Applied functions of the expression outside its integrals and derivatives, and those that are differentiated."""
        opaque = self.opaque(expression)
        found = expression.xreplace({a: sp.Dummy() for a in opaque}).atoms(AppliedUndef)
        return found | {a.args[0] for a in opaque if isinstance(a, sp.Derivative) and isinstance(a.args[0], AppliedUndef)}

    def rate_of(self, expression):
        """Total time derivative of an expression of the state."""
        functions = sorted((f for f in expression.atoms(AppliedUndef) if f.args == (self.time,)), key=str)
        masks = {f: sp.Dummy(real=True) for f in functions}
        masked = expression.xreplace(masks)
        back = {m: f for f, m in masks.items()}
        return sp.Add(sp.diff(masked, self.time).xreplace(back), *(sp.diff(masked, masks[f]).xreplace(back) * sp.Derivative(f, self.time) for f in functions))

    @staticmethod
    def numerator(expression):
        return sp.expand(sp.fraction(sp.together(expression))[0])

    def process(self, expression):
        """Whether the expression contains an unknown at the level of rates."""
        return bool(self.opaque(expression)) or expression.has(*self.rates)

    # -- known values

    def fix_constants(self):
        """Relations between constants, such as M_1 = 2 M_2."""
        for _, row, _ in self.rows:
            if self.opaque(row) or row.atoms(AppliedUndef) or self.time in row.free_symbols:
                continue
            row = self.numerator(row.xreplace(self.constants))
            for symbol in sorted(row.free_symbols, key=str):
                coefficient = sp.diff(row, symbol)
                if not coefficient.has(symbol) and self.definite(coefficient):
                    value = sp.cancel(symbol - row / coefficient)
                    self.constants = {k: v.xreplace({symbol: value}) for k, v in self.constants.items()}
                    self.constants[symbol] = value
                    break

    def name_values(self):
        """x = expression, with x alone on one side, gives the value of x.

        A quantity of the state takes a value only from a linear relation with other
        state quantities; it never takes a value that contains a rate."""
        for _ in range(4):
            before = len(self.values)
            for _, _, pair in self.rows:
                for x, other in (pair, pair[::-1]):
                    if not isinstance(x, AppliedUndef) or x.args != (self.time,) or x in self.rates or x in self.values:
                        continue
                    value = self.reduced(self.lumped(other) if self.lumped(other) is not None else x)
                    if x in self.free(value) or value.has(sp.nan, sp.zoo) or any(x in self.free(self.values[f]) for f in self.free(value) if f in self.values):
                        continue
                    if x in self.states and (self.process(value) or not self.linear(value)):
                        continue
                    self.values[x] = value
                    self.values = {k: self.reduced(v) if x in self.free(v) else v for k, v in self.values.items()}
                    break
            if len(self.values) == before:
                break

    def linear(self, value):
        functions = sorted(value.atoms(AppliedUndef), key=str)
        return all(f.args == (self.time,) for f in functions) and self.time not in value.xreplace({f: sp.Dummy() for f in functions}).free_symbols \
            and not any(sp.diff(value.xreplace({f: sp.Symbol('_p_' + str(i)) for i, f in enumerate(functions)}), sp.Symbol('_p_' + str(j))).free_symbols
                        & {sp.Symbol('_p_' + str(i)) for i in range(len(functions))} for j in range(len(functions)))

    def definite(self, coefficient):
        """A sum of products of positive quantities and constants with one sign: nonzero at a generic state."""
        numerator, denominator = sp.fraction(sp.together(coefficient))
        for part in (sp.expand(numerator), sp.expand(denominator)):
            signs = set()
            for term in sp.Add.make_args(part):
                number, rest = term.as_coeff_Mul()
                if not number.is_real or number == 0:
                    return False
                signs.add(number > 0)
                for factor in sp.Mul.make_args(rest):
                    base = factor.base if factor.is_Pow and factor.exp.is_number else factor
                    if base.is_number or isinstance(base, sp.Symbol) and base != self.time and not is_coordinate(base):
                        continue
                    if isinstance(base, AppliedUndef) and base in self.physical and name(base).startswith(POSITIVE):
                        continue
                    return False
            if len(signs) != 1:
                return False
        return True

    # -- elimination

    def eliminate(self):
        """Solve for state derivatives and integrals; keep the equations that still hold a named rate."""
        pending, seen = [], set()

        def enter(id_, expression, depth):
            pending.append((id_, expression, depth))
        for id_, row, _ in self.rows:
            enter(id_, row, 0)
        for _ in range(12):
            progress, waiting = False, []
            for id_, original, depth in pending:
                row = self.numerator(self.reduced(original))
                if row == 0:
                    continue
                unknowns = self.opaque(row)
                if not unknowns and not row.has(*self.rates):
                    # A relation of the state holds at every instant: its time derivative also holds.
                    if row not in seen and row.atoms(AppliedUndef):
                        seen.add(row)
                        if depth > 3:
                            reject(self.key, 'rate_not_established', 'The consequences of the recorded relation ' + id_ + ' could not be completed.')
                        waiting.append((id_, self.rate_of(row), depth + 1))
                        progress = True
                    continue
                pivot = self.pivot(row, unknowns)
                if pivot is None:
                    waiting.append((id_, original, depth))
                    continue
                unknown, value = pivot
                self.values[unknown] = value
                self.values = {k: sp.cancel(self.reduced(v)) if unknown in self.opaque(v) else v for k, v in self.values.items()}
                progress = True
            pending = waiting
            if not progress:
                break
        else:
            reject(self.key, 'rate_not_established', 'The recorded relations could not be reduced to the named rates.')
        self.remaining = [(id_, row) for id_, original, _ in pending for row in [self.numerator(self.reduced(original))] if row != 0]

    def pivot(self, row, unknowns):
        for unknown in sorted(unknowns, key=lambda u: (isinstance(u, INTEGRALS), str(u))):
            mark = sp.Dummy()
            masked = row.xreplace({unknown: mark})
            coefficient = sp.diff(masked, mark)
            if coefficient.has(mark) or self.process(coefficient) or not self.definite(coefficient):
                continue
            return unknown, sp.cancel(-masked.xreplace({mark: sp.S.Zero}) / coefficient)
        return None

    def written(self, expression):
        return sp.cancel(self.reduced(expression))

    # -- premises

    def require_relations(self):
        for id_, row in self.remaining:
            restricted = [str(rate) for rate in self.rates if row.has(rate)]
            if restricted:
                reject(self.key, 'rate_restricted', 'With the recorded relation ' + id_ + ' (' + str(self.graph.nodes[id_].equation) + '), both signs of '
                       + ', '.join(restricted) + ' are not established independently of the state and of the other rates. This case is not supported: the relation may still be '
                       'compatible with equilibrium. If it couples several rates, substitute it in the entropy production and name the remaining ones.')

    def linked_fields(self):
        """Position-dependent quantities connected with the named rates by the recorded laws and definitions."""
        groups = []
        for id_, node in self.graph.nodes.items():
            if id_ in self.skipped:
                continue
            functions = node.equation.atoms(AppliedUndef)
            fields = {name(f) for f in functions if is_field(f)}
            if fields:
                driven = any(f.args == (self.time,) and (self.written(f).has(*self.rates) or self.written(sp.Derivative(f, self.time)).has(*self.rates))
                             for f in functions if not is_field(f))
                groups.append((fields, driven))
        linked = set().union(*(fields for fields, driven in groups if driven))
        while True:
            grown = linked.union(*(fields for fields, _ in groups if fields & linked))
            if grown == linked:
                return linked
            linked = grown

    def require_fields(self):
        """Every premise on a linked field belongs to the closed list; anything else is not understood."""
        linked = self.linked_fields()
        for id_ in self.local:
            node = self.graph.nodes[id_]
            fields = {f for f in node.equation.atoms(AppliedUndef) if is_field(f)}
            if not {name(f) for f in fields} & linked or uniformity(node):
                continue
            kind = operation_kind(id_, self.operations)
            if kind is None:
                understood = node.rule in JOURNAL_RULES or node.rule != 'assumption' and bool(node.inputs) \
                    or node.rule == 'assumption' and (node.equation.rhs == 0 and name(node.equation.lhs).startswith(JOURNAL_ZERO)
                                                      or (name(node.equation.lhs).split('__')[0], name(node.equation.rhs).split('__')[0]) in JOURNAL_UNIFORM)
            else:
                understood = kind in DERIVED or kind in STRUCTURAL or node.rule == 'substitution'
            if not understood:
                reject(self.key, 'field_not_supported', 'The recorded premise ' + id_ + ' (' + str(node.equation) + ') restricts a position-dependent field connected with '
                       + ', '.join(map(str, self.rates)) + '. Its effect on the rates is not established, so the condition is refused.')
        return linked

    def require_signs(self, production, linked):
        """A sign premise may restrict the state, never a quantity that a named rate changes."""
        for id_, premise in self.graph.domains.items():
            quantity = premise.quantity
            if quantity == production and premise.domain == 'nonnegative' or premise.domain == 'real':
                continue
            if isinstance(quantity, AppliedUndef) and is_field(quantity):
                if name(quantity).startswith('entropy_production__') and id_.endswith('.second-law') or name(quantity).startswith(SIGNED_FIELDS) and premise.domain in ('positive', 'nonnegative'):
                    continue
                if quantity not in self.uniform:
                    if name(quantity) in linked:
                        reject(self.key, 'one_sided_direction', 'The recorded domain ' + id_ + ' restricts the field ' + str(quantity)
                               + ', which is connected with the named rates; both signs are not established.')
                    continue
                quantity = self.uniform[quantity]
            value = self.written(quantity)
            if isinstance(premise.allowed, sp.FiniteSet) or premise.domain == 'interval' and premise.allowed.is_finite_set:
                fixed = next(iter(premise.allowed))
                if value.has(*self.rates) or quantity in self.states:
                    reject(self.key, 'rate_restricted', 'The recorded domain ' + id_ + ' fixes ' + str(quantity) + ' = ' + str(fixed) + '. Both signs of the rates are not established; this case is not supported.')
                continue
            if not value.has(*self.rates):
                continue
            centred = self.numerator(value.xreplace({rate: sp.S.Zero for rate in self.rates})) == 0
            around = premise.domain == 'nonzero' or premise.domain == 'interval' and bool(premise.allowed.start < 0) and bool(premise.allowed.end > 0)
            if not (centred and around):
                reject(self.key, 'one_sided_direction', 'The recorded domain ' + id_ + ' restricts the sign of ' + str(quantity) + ' = ' + str(value) + '.')
        for id_, node in self.graph.nodes.items():
            if id_ in self.skipped:
                continue
            for predicate in node.predicates:
                if isinstance(predicate, (sp.Ge, sp.Gt, sp.Le, sp.Lt)):
                    value = self.lumped(predicate.lhs - predicate.rhs)
                    if value is not None and self.written(value).has(*self.rates):
                        reject(self.key, 'one_sided_direction', 'The validity condition ' + str(predicate) + ' of ' + id_ + ' restricts the sign of a named rate.')

    def require_mass(self):
        """The sources of a closed region create no mass: sum_i M_i nu_i = 0 for every named rate."""
        owners = {}
        for quantity in self.states:
            text = name(quantity)
            if text.startswith('n_') and '__' in text and text[2:].split('__', 1)[0].isdigit():
                component, owner = text[2:].split('__', 1)
                owners.setdefault(owner, {})[component] = quantity
        rate = lambda quantity: self.written(sp.Derivative(quantity, self.time))
        for owner, amounts in sorted(owners.items()):
            masses = {name(q).split('__')[2]: q for q in self.states if name(q).startswith('m__' + owner + '__')}
            driven = [c for c, q in amounts.items() if rate(q).has(*self.rates)]
            if not driven and not any(rate(q).has(*self.rates) for q in masses.values()):
                continue
            missing = [c for c in driven if c not in masses or not rate(masses[c]).has(*self.rates)]
            total = self.numerator(sp.Add(*(rate(q) for q in masses.values())))
            if missing or total.has(*self.rates):
                reject(self.key, 'mass_not_conserved', 'The sources of region ' + owner + ' are not shown to conserve mass' + (': the amounts of components ' + ', '.join(missing)
                       + ' are not related to their masses' if missing else '; the total source is proportional to ' + str(sp.factor(total)))
                       + '. Record the relation between the molar masses, sum_i M_i nu_i = 0 for each rate, or correct the stoichiometry.')


def establish(graph, key, production, rates, operations):
    """Refuse unless both signs of every named rate are established independently. Returns the reduced relations."""
    time = production.args[0]
    for rate in rates:
        if not isinstance(rate, AppliedUndef) or rate.args != (time,):
            reject(key, 'process_direction', str(rate) + ' is not a function of time only; a constant or a function of the state is not the rate of a process.')
    level = RateLevel(graph, key, rates, time, operations)
    level.require_relations()
    level.require_signs(production, level.require_fields())
    level.require_mass()
    return level


def implied(graph, first, second, factor=1):
    """Whether recorded linear relations between quantities at one instant imply factor * first = second."""
    rows = []
    for node in graph.nodes.values():
        if node.rule == 'two_sided_inequality' or not isinstance(node.equation, sp.Equality):
            continue
        terms = sp.expand(node.equation.lhs - node.equation.rhs).as_coefficients_dict()
        if terms and all(isinstance(term, (AppliedUndef, sp.Symbol)) and value.is_Rational for term, value in terms.items()):
            rows.append(terms)
    unknowns = sorted({term for row in rows for term in row} | {first, second}, key=str)
    matrix = sp.Matrix([[row.get(u, 0) for u in unknowns] for row in rows]) if rows else sp.zeros(1, len(unknowns))
    target = sp.Matrix([[factor * int(u == first) - int(u == second) for u in unknowns]])
    return matrix.col_join(target).rank() == matrix.rank()
