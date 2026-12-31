"""Admissibility of named process rates under a recorded equation graph (F5).

An equilibrium condition needs rates that may take both signs independently. That is established here
by construction, not by a list of forbidden cases.

At one instant the state (T, P, V, amounts, potentials) is given. Its time derivatives, the integrals
of sources and fluxes, the rates, and declared functions of time that no relation differentiates are
the unknowns. Relations between state quantities are solved first; each one also holds for the time
derivatives, and dX of a differential relation becomes dX/dt. The unknowns other than the named rates
are then eliminated one by one. The rates are admissible only if every equation becomes an identity or
loses the named rates: any values of the rates can then be completed to a solution of everything
recorded. An equation in which a named rate remains is refused, whether it contradicts the rate or is
only not supported.

No recorded equation is left out in silence. One that cannot be read at this level (a relation between
position-dependent fields, a derivative with respect to a constant) is accepted only if it belongs to a
closed list of journal laws, follows exactly from read equations, or has no connection with the rates or
with the state of a region that they change.

Divisors. A pivot or a denominator must be nonzero: a number, a power, or a sum of terms of one sign,
in T, P, V, m, n, mean densities, quantities with a recorded sign, and constants. A constant
whose recorded domain does not exclude zero becomes a stated premise of the result ("k is nonzero");
one that is zero is refused. A sign may add such a premise too, so the relations and the unread rows are
compared with the premises until none is added. The state at which the coefficients of the rates vanish is substituted in
the recorded relations, premises and divisors, and the condition is refused if one of them fails there.

State freedom. At given amounts a uniform region has two independent state quantities, recorded or not.
If the recorded facts fix more than two of T, P, V, U, S and mu_i, such as U, V and T of an isolated
region, the state cannot change in general and the condition is refused. If they fix exactly two, a flux
that changes the state, such as the heat at constant T and P, is determined by the rates, and the recorded
signs must let it take both signs.

Property packages. Relations over the phase index are read at the candidate phases, exactly. The
equation of state G = G_package(T, P, n) is not eliminated: its content is the state freedom above. A
product that a quantity used nowhere else satisfies at zero restricts nothing.

Limits. The elimination holds for a generic state, interior to the recorded sign domains. A
relation of the state is recognized as an equation of state when it contains an amount and two state
quantities, one state quantity and amounts that the rates change, or one potential and two of T, P, V, U
and S. A declared function of time that no relation differentiates is a free quantity: if it is
meant as a property of the state (a catalyst area), record the relation that says so. The check of the
equilibrium state finds a contradiction only where a sign decides it. A reversible rate law of the state and
a difference of two such laws are refused, although they are compatible with equilibrium. Only
recorded statements count: a restriction that is not recorded, conservation of elements or charge beyond
total mass, and relations between integrals that no recorded step relates are not detected.
"""
import re

import sympy as sp
from sympy.core.function import AppliedUndef

from .constants import si_magnitude
from .errors import MathematicsError
from .operators import BoundaryFlux, Divergence, StateDifferential, VolumeIntegral, is_coordinate
from .preparation import proof_reuse, reused, symbolic_context
from .validity import HoldsOnInterval

INTEGRALS = (VolumeIntegral, BoundaryFlux)
# Fields whose boundary integral is a normal component. A uniform vector has zero net flux.
VECTORS = ('velocity_energy__', 'boundary_velocity_energy__', 'heat_flux_energy__', 'entropy_flux__', 'stress_power_flux__',
           'viscous_power_flux__', 'j__', 'v__', 'v_b__')
# Operations whose result holds whenever their inputs hold.
EXACT = ('combine', 'multiply', 'expand', 'factor', 'volume_integrate', 'gauss', 'reynolds', 'substitute', 'factor_uniform',
         'substitute_integral', 'expand_spatial_operators', 'reduce_advection')
# Operations whose results are left out when they descend from a virtual variation or an equilibrium condition.
DERIVED = (*EXACT, 'declare_symbol', 'declare_function', 'divide', 'isolate', 'differentiate', 'integrate', 'integrate_inequality',
           'apply_inequality', 'expand_normal_derivative', 'restrict_to_boundary')
# Rows that are not equations: typed domains, spatial domains and the inequality of the second law.
PREMISES = ('domain_assumption', 'domain_declaration', 'spatial_interval', 'spatial_domain', 'inequality_substitution', 'integral_of_nonnegative')
# Operations whose premises on fields are part of the second-law deduction itself.
STRUCTURAL = ('declare_entropy_balance', 'close_boundary', 'partition_boundary', 'process_rate', 'equilibrium_condition')
# Field premises of the physical journals that leave the sources and inventories free.
JOURNAL_RULES = ('declared_law', 'definition', 'constitutive_relation', 'mass_average_identity', 'boundary_partition', 'transport_theorem',
                 'uniform_volume_integral', 'uniform_surface_integral', 'constitutive_choice')
JOURNAL_ZERO = ('kinetic_specific__', 'viscous_power_flux__', 'body_power_density__', 'energy_source_density__', 'boundary_velocity_energy__')
JOURNAL_UNIFORM = (('p', 'P'), ('u_specific', 'u_mean'))
# State fields whose sign premise is satisfied by an interior state.
SIGNED_FIELDS = ('T__', 'p__', 'rho__', 'rho_mixture__')
NONZERO = sp.Union(sp.Interval.open(-sp.oo, 0), sp.Interval.open(0, sp.oo))
# Functions of time of the physical journals that describe the process; every other one describes the state.
PROCESS = re.compile(r'[GCgc]__.+__\d+$|Phi__|energy_remainder_|energy_heat_rate__|entropy_production_rate__|energy_work|q__')
# Local fields that describe the process. An integral of any other field of the journals is a value of the state.
PROCESS_FIELDS = VECTORS + ('entropy_production__', 'g__', 'c__', 'energy_source_density__', 'body_power_density__')
STATE_FIELDS = ('s_specific__', 'mass_potential_', 'T__', 'p__', 'rho')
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


# Algebra of one expression, independent of the graph. Each recorded step repeats the elimination on mostly the
# same expressions, so these results are kept between steps.
@reused(30000)
def tidy(expression):
    """Cancel inside logarithms and exponentials, so that equal arguments are recognized."""
    found = [n for n in expression.atoms(sp.log, sp.exp)]
    return expression.xreplace({n: n.func(sp.cancel(n.args[0])) for n in found}) if found else expression


@reused(30000)
def cancelled(expression):
    return sp.cancel(tidy(expression))


@reused(30000)
def numerator(expression):
    expression = tidy(expression)
    divided = any(power.exp.could_extract_minus_sign() for power in expression.atoms(sp.Pow))
    return sp.expand(sp.fraction(sp.together(expression))[0] if divided else expression)


@reused(30000)
def factors(expression):
    """(number, factors) of the numerator and of the denominator, or None where they cannot be factored."""
    try:
        return tuple(sp.factor_list(sp.expand(part)) if not part.is_number else (part, []) for part in sp.fraction(sp.together(expression)))
    except sp.PolynomialError:
        return None


@reused(30000)
def opaque_atoms(expression):
    """Outermost integrals and derivatives."""
    if isinstance(expression, INTEGRALS) or isinstance(expression, sp.Derivative):
        return frozenset((expression,))
    return frozenset().union(*(opaque_atoms(item) for item in expression.args))


@reused(30000)
def time_rate(expression, time):
    """Total time derivative of an expression."""
    atoms = sorted(opaque_atoms(expression), key=str)
    masks = {a: sp.Dummy(real=True) for a in atoms}
    masked = expression.xreplace(masks)
    functions = sorted((f for f in masked.atoms(AppliedUndef) if f.args == (time,)), key=str)
    masks.update({f: sp.Dummy(real=True) for f in functions})
    masked = masked.xreplace({f: masks[f] for f in functions})
    back = {m: a for a, m in masks.items()}
    return sp.Add(sp.diff(masked, time).xreplace(back), *(sp.diff(masked, m).xreplace(back) * sp.Derivative(a, time, evaluate=False) for a, m in masks.items()))


def differentiated(graph, operations):
    """Rows obtained by differentiating a recorded equation, and their consequences.

    A derivative that appears there does not make its quantity an inventory of the state."""
    found = set()
    for id_, node in graph.nodes.items():
        kind = operation_kind(id_, operations)
        if kind == 'differentiate' or (kind in DERIVED or node.rule == 'substitution') and found.intersection(node.inputs):
            found.add(id_)
    return found


def states(graph, operations):
    """Quantities that describe the state: those of a differential state relation, and every inventory with a rate."""
    found, consequences = set(), differentiated(graph, operations)
    for id_, node in graph.nodes.items():
        if node.equation.has(StateDifferential) and node.rule == 'declared_law':
            found |= node.equation.atoms(AppliedUndef)
        if id_ in consequences:
            continue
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


def package_potential(node):
    """G(t) = G_package(T, P, n): the equation of state of a selected package, as a function without a recorded form.

    Its partial derivatives are S, V and mu_i, so its rate is the recorded Gibbs differential and adds no other equation.
    What it does state, that the region has two independent state quantities at given amounts, is required by `require_state_freedom`."""
    if node.rule != 'constitutive_choice' or not isinstance(node.equation, sp.Equality):
        return False
    potential, value = sides(node)
    if not isinstance(potential, AppliedUndef) or not isinstance(value, AppliedUndef) or not name(potential).startswith('G__'):
        return False
    names = [name(q).split('__')[0] for q in value.args]
    return name(value) == name(potential).replace('G__', 'G_package__', 1) and names[:2] == ['T', 'P'] \
        and all(isinstance(q, AppliedUndef) and q.args == potential.args for q in value.args) and all(re.fullmatch(r'n_\d+', n) for n in names[2:])


def phase_reader(graph):
    """Read the relations over a generic phase index k at the candidate phases of their region.

    n_i = sum_k n_k x_ik and its companions describe each candidate phase, whose quantities are named in the graph
    (phase_amount__region__V, phase_x_1__region__V). With one candidate phase the amount of a component in it is the
    amount of the component in the region. The reading is exact: no relation is left out."""
    named = {name(f): f for node in graph.nodes.values() for f in node.equation.atoms(AppliedUndef)}
    phases = {}
    for text in sorted(named):
        found = re.fullmatch(r'phase_amount__(.+)__([VL])', text)
        if found:
            phases.setdefault(found[1], []).append(found[2])
    properties = {'phase_energy': 'phase_u', 'phase_enthalpy': 'phase_h', 'phase_volume': 'phase_v', 'phase_total': 'phase_amount'}

    def at(function, label):
        """The quantity of one candidate phase, or None."""
        stem, owner = name(function).split('__', 1)
        found = re.fullmatch(r'phase_(amount|composition)_(\d+)', stem)
        if found and found[1] == 'amount' and phases[owner] == [label]:
            return named.get('n_' + found[2] + '__' + owner)
        if found:
            fraction = named.get('phase_x_' + found[2] + '__' + owner + '__' + label)
            total = named.get('phase_amount__' + owner + '__' + label)
            return fraction if fraction is None or found[1] == 'composition' else fraction * total
        return named.get(properties.get(stem, '') + '__' + owner + '__' + label)

    def read(expression):
        """The expression at each candidate phase, or itself when it has no phase index."""
        indexed = sorted((f for f in expression.atoms(AppliedUndef) if len(f.args) == 2 and isinstance(f.args[0], sp.Symbol) and f.args[0].is_integer
                          and '__' in name(f) and name(f).split('__', 1)[1] in phases), key=str)
        owners = {name(f).split('__', 1)[1] for f in indexed}
        if len(owners) != 1:
            return (expression,)
        labels = phases[owners.pop()]
        maps = {label: {f: at(f, label) for f in indexed} for label in labels}
        if any(value is None for found in maps.values() for value in found.values()):
            return (expression,)
        summed = expression.replace(lambda n: isinstance(n, sp.Sum) and n.has(*indexed) and len(n.args) == 2,
                                    lambda n: sp.Add(*(n.function.xreplace(maps[label]) for label in labels)))
        return tuple(summed.xreplace(maps[label]) for label in labels) if summed.has(*indexed) else (summed,)
    return read if phases else lambda expression: (expression,)


class RateLevel:
    """The recorded equations at one instant, with every unknown except the named rates eliminated."""

    def __init__(self, graph, key, rates, time, operations, omit=()):
        self.graph, self.key, self.rates, self.time, self.operations = graph, key, tuple(rates), time, operations
        functions = {k: n.equation.atoms(AppliedUndef) for k, n in graph.nodes.items()}
        self.physical = {f for k, found in functions.items() if not k.startswith('operation.') for f in found}
        # Quantities of the state relations and inventories; an auxiliary name equal to one of them is solved for first.
        self.described = states(graph, operations)
        self.states = self.described | {f for f in self.physical if f.args == (time,) and not PROCESS.match(name(f))}
        # A symbol is a position only where a field, a derivative or an integral uses it: a constant may be named s or r.
        self.axes = {a for found in functions.values() for f in found for a in f.args if is_coordinate(a)} \
            | {a for n in graph.nodes.values() for i in n.equation.atoms(VolumeIntegral) if len(i.args) == 2 for a in i.args[1]}
        self.recorded = {}
        for premise in graph.domains.values():
            self.recorded[premise.quantity] = sp.Intersection(self.recorded.get(premise.quantity, sp.S.Reals), premise.allowed)
        self.nonzero_symbols = {s for k, n in graph.nodes.items() if not k.startswith('operation.') for s in n.equation.free_symbols if name(s).startswith(POSITIVE)}
        self.uniform = {n.equation.lhs: n.equation.rhs for n in graph.nodes.values() if uniformity(n)}
        self.skipped = not_premises(graph, operations)
        self.values, self.needs, self.cache, self.final = {}, {}, {}, None
        self.rows, self.local, self.unread = [], [], []
        phases = phase_reader(graph)
        for id_, node in graph.nodes.items():
            if id_ in self.skipped or id_ in omit:
                continue
            if isinstance(node.equation, sp.Equality):
                if package_potential(node) or self.free_of_restriction(id_, node.equation):
                    continue
                for difference in phases(node.equation.lhs - node.equation.rhs):
                    self.read(id_, difference, str(node.equation))
            elif not (id_ in graph.domains or node.rule in PREMISES):
                self.unread.append(id_)
        for id_, premise in graph.domains.items():
            if isinstance(premise.allowed, sp.FiniteSet) and len(premise.allowed) == 1:
                value = next(iter(premise.allowed))
                self.read(id_, premise.quantity - value, str(premise.quantity) + ' = ' + str(value))
        self.solve_state()
        self.eliminate()

    def free_of_restriction(self, id_, equation):
        """A relation that a private quantity satisfies at zero, whatever the others are: beta TPD = 0 for a phase fraction used nowhere else."""
        difference = equation.lhs - equation.rhs
        if not difference.is_Mul:
            return False
        private = [q for q in difference.args if isinstance(q, AppliedUndef) and q.args == (self.time,) and q not in self.rates and q not in self.recorded]
        return any(not any(k != id_ and node.equation.has(q) or any(p.has(q) for p in node.predicates) for k, node in self.graph.nodes.items()) for q in private)

    def read(self, id_, difference, text):
        """Write one recorded equation at the level of rates, or keep it as not read."""
        # One integral for each term, so that the same term is recognized in every equation.
        difference = si_magnitude(difference).replace(lambda n: isinstance(n, INTEGRALS), lambda n: n.func(sp.expand(n.args[0]), *n.args[1:]))
        row = self.lumped(difference)
        if row is None and not difference.has(*INTEGRALS):
            row = self.lumped(difference.xreplace(self.uniform))
        if row is None:
            self.local.append(id_)
        elif row != 0:
            self.rows.append((id_, row, text))

    # -- expressions at the level of rates

    @staticmethod
    def opaque(expression):
        return opaque_atoms(expression)

    def unknown(self, atom):
        """Whether the state at the instant leaves the atom free.

        The time derivative of a state quantity; an integral that is linear in a source, a flux or a velocity;
        and a declared function of time that no recorded relation differentiates. Any other
        derivative, and the integral of state fields, are values of the state."""
        if isinstance(atom, sp.Derivative):
            return atom.variable_count == ((self.time, 1),) and (isinstance(atom.args[0], INTEGRALS) or getattr(atom.args[0], 'args', None) == (self.time,))
        if isinstance(atom, INTEGRALS):
            return self.linear_in_process(atom.args[0])
        return isinstance(atom, AppliedUndef) and atom.args == (self.time,) and atom not in self.states and atom not in self.rates

    def is_process(self, atom):
        if isinstance(atom, sp.Derivative):
            return self.time in atom.variables
        text = name(atom)
        return text.startswith(PROCESS_FIELDS) or isinstance(atom, AppliedUndef) and is_field(atom) and atom not in self.physical and not text.startswith(STATE_FIELDS)

    def linear_in_process(self, integrand):
        marks = {}

        def visit(node):
            if isinstance(node, Divergence):
                if self.linear_in_process(node.args[0]):
                    marks[node] = sp.Dummy()
            elif isinstance(node, (sp.Derivative, AppliedUndef, sp.Symbol)):
                if self.is_process(node):
                    marks[node] = sp.Dummy()
            else:
                for item in node.args:
                    visit(item)
        visit(integrand)
        masked = integrand.xreplace(marks)
        slopes = [sp.diff(masked, m) for m in marks.values()]
        return bool(marks) and not any(slope.has(*marks.values()) for slope in slopes) and masked.xreplace({m: sp.S.Zero for m in marks.values()}) == 0

    def lumped(self, expression):
        """The expression with dX read as dX/dt, or None when it is not a relation at one instant."""
        differentials = expression.atoms(StateDifferential)
        if any(not isinstance(d.args[0], AppliedUndef) or d.args[0].args != (self.time,) for d in differentials):
            return None
        expression = expression.xreplace({d: sp.Derivative(d.args[0], self.time) for d in differentials})
        opaque = self.opaque(expression)
        rest = expression.xreplace({a: sp.Dummy() for a in opaque})
        if rest.has(Divergence, sp.Integral, sp.Subs, StateDifferential) or any(is_field(f) for f in rest.atoms(AppliedUndef)) or rest.free_symbols & self.axes:
            return None
        return None if any(isinstance(a, sp.Derivative) and a.variable_count != ((self.time, 1),) for a in opaque) else expression

    def functions(self, expression):
        """Applied functions outside integrals and derivatives, and those that are differentiated."""
        opaque = self.opaque(expression)
        found = expression.xreplace({a: sp.Dummy() for a in opaque}).atoms(AppliedUndef)
        return found | {a.args[0] for a in opaque if isinstance(a, sp.Derivative)}

    def reduced(self, expression):
        """The expression after every known value."""
        for _ in range(60):
            held = {}
            for atom in self.opaque(expression):
                if atom in self.values:
                    held[atom] = self.values[atom]
                elif isinstance(atom, sp.Derivative) and atom.variable_count == ((self.time, 1),) and atom.args[0] in self.values:
                    held[atom] = self.rate_of(self.values[atom.args[0]])
                else:
                    held[atom] = atom
            masks = {atom: sp.Dummy() for atom in held}
            changed = expression.xreplace(masks)
            known = {q: self.values[q] for q in changed.atoms(AppliedUndef, sp.Symbol) if q in self.values}
            changed = changed.xreplace(known).xreplace({masks[a]: v for a, v in held.items()})
            if changed == expression:
                return expression
            expression = changed
        reject(self.key, 'rate_not_established', 'The recorded definitions could not be reduced.')

    def rate_of(self, expression):
        """Total time derivative of an expression."""
        if not expression.atoms(AppliedUndef, sp.Derivative) and self.time not in expression.free_symbols:
            return sp.S.Zero
        return time_rate(expression, self.time)

    def written(self, expression):
        if self.final is None:
            return cancelled(self.reduced(expression))
        if expression not in self.final:
            self.final[expression] = cancelled(self.reduced(expression))
        return self.final[expression]

    def unknowns(self, expression):
        opaque = self.opaque(expression)
        outside = expression.xreplace({a: sp.Dummy() for a in opaque}).atoms(AppliedUndef)
        return {a for a in opaque | outside if self.unknown(a)}

    def process(self, expression):
        """Whether the expression contains a rate, or an atom that the state leaves free."""
        return expression.has(*self.rates) or bool(self.unknowns(expression))

    def set_value(self, quantity, value):
        self.values = {k: cancelled(v.xreplace({quantity: value}) if not isinstance(quantity, (AppliedUndef, sp.Symbol)) else self.replaced(v, quantity, value))
                       if v.has(quantity) else v for k, v in self.values.items()}
        self.values[quantity] = value
        if self.is_positive(quantity):
            # A sum may now be recognized as the value of this quantity.
            self.cache = {k: v for k, v in self.cache.items() if v is not None}

    def is_positive(self, quantity):
        """Masses, amounts, temperature, pressure, volume and mean densities of the journals at an interior state."""
        return isinstance(quantity, AppliedUndef) and quantity in self.physical and name(quantity).startswith(POSITIVE)

    def solved_positive(self, expression):
        """Sign of a sum that is the value of a positive quantity already solved for, up to a number.

        m = sum_i M_i n_i stays positive after the relation sum_i M_i nu_i = 0 removes one molar mass and mixes the signs of the terms."""
        atoms = expression.free_symbols | expression.atoms(AppliedUndef)
        for quantity in sorted((q for q in self.values if self.is_positive(q)), key=str):
            value = sp.fraction(sp.together(self.values[quantity]))
            for part, other in (value, value[::-1]):
                if part.is_Add and part.free_symbols | part.atoms(AppliedUndef) == atoms:
                    ratio = sp.cancel(expression / part)
                    # The other part of the fraction must have a sign of its own.
                    held = self.sign(other, strict=True) if ratio.is_number and ratio != 0 else None
                    if held and held[0] and not held[1]:
                        return held[0] * (1 if ratio > 0 else -1)
        return None

    def replaced(self, expression, quantity, value):
        held = {a: sp.Dummy() for a in self.opaque(expression)}
        back = {m: self.rate_of(value) if isinstance(a, sp.Derivative) and a.args[0] == quantity and a.variable_count == ((self.time, 1),) else a for a, m in held.items()}
        return expression.xreplace(held).xreplace({quantity: value}).xreplace(back)

    # -- factors that are not zero

    def sign(self, expression, chosen=None, strict=False):
        """(sign, premises) of a nonzero expression at an interior state, or None when it is not shown to be nonzero.

        The sign is 1, -1 or 0 (nonzero, sign unknown). The premises are the constants that must be nonzero or positive;
        `strict` asks for positive constants, which gives the sign of a single constant too."""
        cached = (expression, tuple(sorted(chosen.items(), key=str)) if chosen else None, strict)
        if cached not in self.cache:
            self.cache[cached] = self.find_sign(expression, chosen or {}, strict)
        return self.cache[cached]

    def find_sign(self, expression, chosen, strict):
        needs, total = {}, 1
        if expression == 0 or expression.has(sp.nan, sp.zoo, sp.oo):
            return None
        for number, found_factors in factors(expression) or ((sp.nan, ()),):
            if number == 0 or not number.is_real:
                return None
            total *= 1 if number > 0 else -1
            for base, power in found_factors:
                found = (self.sum_sign(base, needs, chosen) or self.solved_positive(base)) if base.is_Add else self.atom_sign(base, needs, chosen, strict)
                if found is None:
                    return None
                total *= found ** power if found else (1 if power % 2 == 0 else 0)
        return total, needs

    def sum_sign(self, expression, needs, chosen):
        """A sum is nonzero when all its terms have one sign."""
        signs = set()
        for term in expression.args:
            sign = 1
            for factor in sp.Mul.make_args(term):
                found = self.atom_sign(factor, needs, chosen, True)
                if not found:
                    return None
                sign *= found
            signs.add(sign)
        return signs.pop() if len(signs) == 1 else None

    def atom_sign(self, atom, needs, chosen, strict):
        if atom.is_number:
            return None if atom == 0 or not atom.is_real else 1 if atom > 0 else -1
        if atom.is_Pow and atom.exp.is_number:
            found = self.atom_sign(atom.base, needs, chosen, strict)
            if found is None or atom.exp.is_integer is not True and found != 1:
                return None
            return 1 if atom.exp.is_even else found
        if isinstance(atom, sp.exp):
            return 1
        if atom in chosen:
            return chosen[atom]
        if atom in self.nonzero_symbols or isinstance(atom, AppliedUndef) and atom in self.physical and name(atom).startswith(POSITIVE):
            return 1
        constant = isinstance(atom, sp.Symbol) and not isinstance(atom, sp.Dummy) and atom != self.time and atom not in self.axes and not name(atom).startswith(VECTORS)
        if not constant and atom not in self.states:
            return None
        allowed = self.recorded.get(atom, sp.S.Reals)
        if allowed.is_subset(sp.Interval.open(0, sp.oo)):
            return 1
        if allowed.is_subset(sp.Interval.open(-sp.oo, 0)):
            return -1
        excluded = allowed.contains(0) == sp.false
        if not constant:
            return 0 if excluded and not strict else None
        possible = sp.Intersection(allowed, sp.Interval.open(0, sp.oo))
        if strict:
            if possible is sp.S.EmptySet:
                return None
            needs[atom] = 'positive'
            return 1
        if isinstance(allowed, sp.FiniteSet) and not excluded:
            return None
        if not excluded:
            needs.setdefault(atom, 'nonzero')
        return 0

    def nonzero(self, expression, strict=False):
        """Use the expression as a divisor; its premises on constants become premises of the result."""
        found = self.sign(expression, strict=strict)
        if found is None:
            return False
        self.add_needs(found[1])
        return True

    def add_needs(self, needs):
        for symbol, need in needs.items():
            if need == 'positive' or symbol not in self.needs:
                self.needs[symbol] = need

    def settled(self, expression):
        """Sign of an expression that is nonzero under the recorded facts and the premises stated so far, or None."""
        for strict in (True, False):
            found = self.sign(expression, strict=strict)
            if found and all(self.needs.get(symbol) in ('positive', need) for symbol, need in found[1].items()):
                return found[0]
        return None

    # -- elimination

    def linear_pivot(self, row, quantity):
        """Value of a quantity in which the row is linear with a coefficient of the state that is not zero."""
        held = {a: sp.Dummy() for a in self.opaque(row) if a != quantity and a.has(quantity)}
        if any(isinstance(a, sp.Derivative) and a.args[0] == quantity for a in held):
            return None
        back = {m: a for a, m in held.items()}
        slope, rest = [], []
        for term in sp.Add.make_args(row.xreplace(held) if held else row):
            (slope if term.has(quantity) else rest).append(term)
        slope = [term / quantity for term in slope]
        coefficient = sp.Add(*slope).xreplace(back)
        if coefficient == 0 or any(term.has(quantity) for term in slope) or self.process(coefficient) or not self.sign(coefficient):
            return None
        return coefficient, lambda: cancelled(-sp.Add(*rest).xreplace(back) / coefficient)

    def solve_state(self, keep=()):
        """Solve the relations between state quantities and constants. Each one then also holds for the time derivatives.

        T, V and the amounts stay independent unless their value has a definite sign, because their positivity is used later.
        The quantities in `keep` are not solved for."""
        pending = list(dict.fromkeys(row for _, row, _ in self.rows))
        while True:
            progress, waiting = False, []
            for original in pending:
                row = numerator(self.reduced(original))
                if row == 0:
                    continue
                if row.has(*self.rates) or any(self.unknown(a) for a in self.opaque(row)):
                    waiting.append(row)
                    continue
                outside = row.xreplace({a: sp.Dummy() for a in self.opaque(row)}).atoms(AppliedUndef)
                candidates = [f for f in outside if f.args == (self.time,) and f not in keep] + [a for a in self.opaque(row) if isinstance(a, INTEGRALS)]
                if not candidates and not outside:
                    candidates = [s for s in row.free_symbols if s not in self.nonzero_symbols]
                for quantity in sorted(candidates, key=lambda q: (self.rank(q), q in self.described, str(q))):
                    pivot = self.linear_pivot(row, quantity)
                    if pivot is None:
                        continue
                    value = pivot[1]()
                    if self.rank(quantity) >= 5:
                        found = self.sign(value, strict=True)
                        if found is None or found[0] != 1:
                            continue
                        self.nonzero(value, strict=True)
                    self.nonzero(pivot[0])
                    self.set_value(quantity, value)
                    progress = True
                    break
                else:
                    waiting.append(row)
            pending = waiting
            if not progress:
                return

    def rank(self, quantity):
        """Order of elimination: declared functions, potentials and energies first; T, V and the amounts last."""
        if isinstance(quantity, INTEGRALS) or quantity not in self.physical:
            return 0
        text = name(quantity)
        return 5 if text.startswith(('T__', 'V__', 'n_')) else 4 if text.startswith('P__') else 3 if text.startswith('m_') and not text.startswith('mu_') else 1

    def eliminate(self):
        """Solve for the unknowns of the instant, then require every recorded equation to hold for all values of the named rates."""
        entered = [(id_, row, text) for id_, row, text in self.rows]
        count = {}
        for _, row, _ in entered:
            for atom in self.unknowns(row):
                count[atom] = count.get(atom, 0) + 1
        pending, seen = [(id_, row, text, 0) for row, (id_, text) in {row: (id_, text) for id_, row, text in reversed(entered)}.items()], set()

        def order(atom):
            base = atom.args[0] if isinstance(atom, sp.Derivative) else atom
            return (isinstance(atom, sp.Derivative), self.rank(base) if isinstance(atom, sp.Derivative) else 0, count.get(atom, 0), str(atom))
        progress = True
        while progress:
            progress, waiting = False, []
            for id_, original, text, depth in pending:
                row = numerator(self.reduced(original))
                if row == 0:
                    continue
                unknowns = self.unknowns(row)
                if not unknowns and not row.has(*self.rates):
                    # A relation of the state holds at every instant: its time derivative also holds.
                    if row not in seen and row.atoms(AppliedUndef):
                        seen.add(row)
                        if depth > 3:
                            reject(self.key, 'rate_not_established', 'The consequences of the recorded relation ' + id_ + ' could not be completed.')
                        entered.append((id_, self.rate_of(row), text))
                        waiting.append((*entered[-1], depth + 1))
                        progress = True
                    continue
                for unknown in sorted(unknowns, key=order):
                    pivot = self.linear_pivot(row, unknown)
                    if pivot is not None:
                        self.nonzero(pivot[0])
                        self.set_value(unknown, pivot[1]())
                        progress = True
                        break
                else:
                    waiting.append((id_, row, text, depth))
            pending = waiting
        self.final = {}
        # Every equation again, with the final values: an identity, or a relation without the named rates.
        final = {row: numerator(self.reduced(row)) for _, row, _ in entered}
        rest = [(id_, final[row], text) for id_, row, text in entered]
        self.remaining = [item for item in rest if item[1] != 0]

    # -- premises

    def refuse(self, id_, text, restricted):
        reject(self.key, 'rate_restricted', 'With the recorded relation ' + id_ + ' (' + text + '), both signs of ' + ', '.join(map(str, restricted))
               + ' are not established independently of the state and of the other rates. This case is not supported: the relation may still be '
               'compatible with equilibrium. If it couples several rates, substitute it in the entropy production and name the remaining ones. '
               'If the rate is a difference of two rate laws of the state, the condition follows from the laws at equal rates, not from here.')

    def driven(self, function):
        """Whether a function of time, or its rate of change, depends on the named rates."""
        return function in self.rates or function.args == (self.time,) and any(self.written(e).has(*self.rates) for e in (function, sp.Derivative(function, self.time)))

    def require_relations(self):
        for id_, row, text in self.remaining:
            restricted = [rate for rate in self.rates if row.has(rate)]
            if restricted:
                self.refuse(id_, text, restricted)

    def require_consistency(self):
        """The relations left without a named rate do not contradict the premises, and no divisor may vanish."""
        for id_, row, text in self.remaining:
            if not self.process(row) and self.settled(row) is not None:
                reject(self.key, 'rate_not_established', 'The recorded relation ' + id_ + ' (' + text + ') contradicts the recorded signs of its quantities.')
            # A relation between constants that was not solved may contradict the premises on them.
            if not row.atoms(AppliedUndef) and not self.opaque(row) and (row.is_number or row.free_symbols & set(self.needs)):
                reject(self.key, 'rate_not_established', 'The recorded relation ' + id_ + ' (' + text + ') between constants could not be reconciled with the premises on them.')
        zero = {rate: sp.S.Zero for rate in self.rates}
        for symbol in list(self.needs):
            value = self.written(symbol)
            if value == symbol:
                continue
            positive = self.needs[symbol] == 'positive'
            if positive and (self.sign(value, strict=True) or (None,))[0] != 1 or not self.nonzero(value, strict=positive):
                reject(self.key, 'rate_not_established', 'The elimination divides by ' + str(symbol) + ', which the recorded relations do not keep away from zero.')
        for id_, row, text in self.rows:
            involved = [a for a in self.opaque(row) | row.atoms(AppliedUndef) | set(self.rates) if row.has(a) and self.written(a).has(*self.rates)]
            if not involved:
                continue
            for power in row.xreplace({a: sp.Dummy() for a in self.opaque(row)}).atoms(sp.Pow):
                if power.exp.could_extract_minus_sign() and not self.nonzero(self.written(power.base).xreplace(zero)):
                    self.refuse(id_, text + ', which divides by ' + str(power.base), self.rates)

    def linked_fields(self):
        """Quantities outside the elimination that the recorded relations connect with the named rates."""
        groups = []
        for id_, node in self.graph.nodes.items():
            if id_ in self.skipped:
                continue
            functions = node.equation.atoms(AppliedUndef)
            names = {name(f) for f in functions if f.args != (self.time,)}
            if names:
                groups.append((names, any(self.driven(f) for f in functions)))
        linked = set().union(*(names for names, driven in groups if driven))
        while True:
            grown = linked.union(*(names for names, _ in groups if names & linked))
            if grown == linked:
                return linked
            linked = grown

    def regions(self):
        """State quantities of each region whose state changes with the named rates."""
        found = {}
        for id_ in self.graph.nodes:
            if re.fullmatch(r'thermodynamics\..+\.fundamental', id_):
                owner = id_[len('thermodynamics.'):-len('.fundamental')]
                own = {q for q in self.states if owner in name(q).split('__')[1:]}
                if any(self.driven(q) for q in own if q.args == (self.time,)):
                    found[owner] = own
        return found

    def connected_names(self, linked):
        """Quantities related to the state of a region that changes with the named rates, directly or through other recorded relations.

        A fixed pressure or potential takes one of the two degrees of freedom of the state, even where the rates do not change it yet."""
        found = linked | {name(q) for own in self.regions().values() for q in own}
        groups = [{name(f) for f in node.equation.atoms(AppliedUndef)} for id_, node in self.graph.nodes.items() if id_ not in self.skipped]
        while True:
            grown = found.union(*(names for names in groups if names & found))
            if grown == found:
                return found
            found = grown

    def differentiated_in_time(self, id_, kind):
        """d(lhs)/dt = d(rhs)/dt follows from a recorded equation, which holds at every instant and is examined itself."""
        node = self.graph.nodes[id_]
        if kind != 'differentiate' or len(node.inputs) != 1:
            return False
        source = self.graph.nodes[node.inputs[0]].equation
        return isinstance(source, sp.Equality) and all(sp.expand(sp.diff(a, self.time) - b) == 0 for a, b in zip(source.args, node.equation.args))

    def require_fields(self):
        """Every equation that the elimination did not read is a journal law, or has no connection with the named rates."""
        linked = self.linked_fields()
        connected = self.connected_names(linked)
        divisors = set(self.needs).union(*(self.written(symbol).free_symbols for symbol in self.needs))
        for id_ in self.local + self.unread:
            node = self.graph.nodes[id_]
            kind = operation_kind(id_, self.operations)
            if kind is None:
                pair = (name(node.equation.lhs).split('__')[0], name(node.equation.rhs).split('__')[0]) if isinstance(node.equation, sp.Equality) else ()
                understood = node.rule in JOURNAL_RULES or node.rule != 'assumption' and bool(node.inputs) or uniformity(node) \
                    or node.rule == 'assumption' and bool(pair) and (node.equation.rhs == 0 and name(node.equation.lhs).startswith(JOURNAL_ZERO) or pair in JOURNAL_UNIFORM)
            else:
                understood = kind in STRUCTURAL or self.differentiated_in_time(id_, kind)
            if understood:
                continue
            functions = node.equation.atoms(AppliedUndef)
            direct = any(self.driven(f) for f in functions) or bool(set().union(*(self.written(symbol).free_symbols | {symbol} for symbol in node.equation.free_symbols - self.axes)) & divisors)
            if uniformity(node) and not direct:
                continue
            exact = kind in EXACT or node.rule == 'substitution'
            if direct or not exact and {name(f) for f in functions} & connected:
                reject(self.key, 'field_not_supported', 'The recorded relation ' + id_ + ' (' + str(node.equation) + ') could not be reduced to the rates of the region, and it contains quantities connected with '
                       + ', '.join(map(str, self.rates)) + '. Its effect on them is not established, so the condition is refused.')
        return linked

    def admits(self, value, allowed, chosen):
        """Whether small rates of both signs keep the value in the allowed set. Returns the free quantities that were chosen, or None."""
        centre = sp.cancel(value.xreplace({rate: sp.S.Zero for rate in self.rates}))
        if centre == 0:
            return set() if allowed.contains(0) == sp.true and sp.Interval.open(-1, 1).is_subset(allowed) or allowed == NONZERO \
                or isinstance(allowed, sp.Interval) and bool(allowed.start < 0) and bool(allowed.end > 0) else None
        found = self.sign(centre, chosen)
        if found and not found[0]:
            # A single constant of unknown sign: its positivity becomes a stated premise.
            found = self.sign(centre, chosen, strict=True)
        if not found or not found[0] or not (sp.Interval.open(0, sp.oo) if found[0] > 0 else sp.Interval.open(-sp.oo, 0)).is_subset(allowed) or not self.regular(value, chosen):
            return None
        self.add_needs(found[1])
        return self.unknowns(value) & set(chosen)

    def regular(self, value, chosen):
        """The value is continuous in the rates at zero rates."""
        denominator = sp.fraction(sp.together(value))[1].xreplace({rate: sp.S.Zero for rate in self.rates})
        return self.sign(denominator, chosen) is not None

    def choices(self):
        """One sign for each quantity that stays free, within its own premises."""
        chosen = {}
        for f in {f for v in self.values.values() for f in self.unknowns(v)} | {f for _, row, _ in self.remaining for f in self.unknowns(row)}:
            if isinstance(f, AppliedUndef) and not any(row.has(f) for _, row, _ in self.remaining):
                allowed = self.recorded.get(f, sp.S.Reals)
                sign = next((s for s, half in ((1, sp.Interval.open(0, sp.oo)), (-1, sp.Interval.open(-sp.oo, 0))) if half.is_subset(allowed)), None)
                if sign:
                    chosen[f] = sign
        return chosen

    def require_signs(self, production, linked):
        """A sign premise may restrict the state, never a quantity that a named rate changes.

        Quantities that stay free after the elimination, such as a backward rate, are given one sign that satisfies their own premises."""
        chosen = self.choices()
        used, postponed, self.directions = set(), [], []
        for id_, premise in self.graph.domains.items():
            quantity = premise.quantity
            if quantity == production and premise.domain == 'nonnegative' or premise.domain == 'real' or isinstance(premise.allowed, sp.FiniteSet) and len(premise.allowed) == 1:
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
            self.directions.append((quantity, premise.allowed, 'The recorded domain ' + id_ + ' restricts the sign of ' + str(quantity)))
            postponed.append((self.written(quantity), premise.allowed, 'The recorded domain ' + id_ + ' restricts the sign of ' + str(quantity)))
        for id_, node in self.graph.nodes.items():
            if id_ in self.skipped:
                continue
            for predicate in node.predicates:
                allowed = {sp.Ge: sp.Interval(0, sp.oo), sp.Gt: sp.Interval.open(0, sp.oo), sp.Le: sp.Interval(-sp.oo, 0), sp.Lt: sp.Interval.open(-sp.oo, 0), sp.Ne: NONZERO}.get(type(predicate))
                sides = (predicate.lhs, predicate.rhs) if allowed is not None else ()
                if isinstance(predicate, sp.Contains):
                    allowed, sides = predicate.args[1], (predicate.args[0], sp.S.Zero)
                    if allowed == sp.S.Reals:
                        continue
                text = 'The validity condition ' + str(predicate) + ' of ' + id_ + ' restricts the sign of a quantity'
                if allowed is not None:
                    value = self.lumped(si_magnitude(sides[0] - sides[1]))
                    if value is not None:
                        self.directions.append((value, allowed, text))
                        postponed.append((self.written(value), allowed, text))
                    elif predicate.has(*self.rates):
                        reject(self.key, 'one_sided_direction', text + '.')
                elif predicate.has(*self.rates) and not isinstance(predicate, HoldsOnInterval):
                    reject(self.key, 'one_sided_direction', text + '.')
        for value, allowed, text in postponed:
            if value.has(*self.rates):
                found = self.admits(value, allowed, chosen)
                if found is None:
                    reject(self.key, 'one_sided_direction', text + ' = ' + str(value) + '.')
                used |= found
            elif not self.process(value):
                found = self.settled(value) if value != 0 else None
                contradicted = value == 0 and allowed.contains(0) == sp.false or bool(found) \
                    and sp.Intersection(allowed, sp.Interval.open(0, sp.oo) if found > 0 else sp.Interval.open(-sp.oo, 0)) is sp.S.EmptySet
                if contradicted:
                    reject(self.key, 'rate_not_established', text + ' = ' + str(value) + ', which the recorded relations contradict.')
        for value, allowed, text in postponed if used else ():
            if not value.has(*self.rates) and self.unknowns(value) and self.admits(value, allowed, chosen) is None:
                reject(self.key, 'one_sided_direction', text + ' = ' + str(value) + '; it is not shown to be compatible with both signs of the named rates.')

    def amounts(self):
        """Molar amounts of each region, by component."""
        owners = {}
        for quantity in self.states:
            text = name(quantity)
            if text.startswith('n_') and '__' in text and text[2:].split('__', 1)[0].isdigit():
                component, owner = text[2:].split('__', 1)
                owners.setdefault(owner, {})[component] = quantity
        return owners

    def require_state_freedom(self):
        """At given amounts, a uniform region has two independent state quantities, whether or not its equations of state are recorded.

        T, P, V, U, S and the potentials are functions of the amounts and of two of them. If the recorded facts fix more
        than two, such as U, V and T of an isolated region, the amounts cannot change in general."""
        regions, amounts_of = self.regions(), self.amounts()
        checked = []
        for owner in sorted(regions):
            amounts = amounts_of.get(owner, {})
            state = [f for f in self.states if name(f) in {q + '__' + owner for q in 'TPVUS'} or re.fullmatch(r'mu_\d+__' + re.escape(owner), name(f))]
            if amounts and state:
                checked.append((owner, amounts, state))
        if not checked:
            return
        laws = self.state_laws(checked)
        # The same relations, without the equations of state of the regions.
        level = RateLevel(self.graph, self.key, self.rates, self.time, self.operations, omit=laws)
        leftover = [row for _, row, _ in level.remaining if level.unknowns(row)]
        for owner, amounts, state in checked:
            changes = [level.written(sp.Derivative(f, self.time)) for f in state]
            free = sorted({a for e in (*changes, *leftover) for a in level.unknowns(e)}, key=str)
            count, least = level.freedom(changes, leftover, free), len(amounts) + 1
            if count < least:
                reject(self.key, 'rate_restricted', 'The recorded facts fix more than two of the state quantities T, P, V, U, S and mu_i of region ' + owner
                       + ' while its state changes. A uniform region has two independent state quantities at given amounts, so both signs of '
                       + ', '.join(map(str, self.rates)) + ' are not established. This case is not supported; an example is a temperature held constant in an isolated region.')
            if count == least:
                self.require_flux_signs(level, owner, changes + [row for row in leftover if row.has(*self.rates, *(sp.Derivative(q, self.time) for q in state))], {*state, *amounts.values()})

    def require_flux_signs(self, level, owner, rows, state):
        """With two state quantities fixed, the state changes follow from the rates, and a flux that produces them takes both signs too.

        At zero rates the state does not change. The recorded signs must hold there for the fluxes that remain free, as for the rates
        themselves: Q = Qa - Qb with both positive is possible, Q = Qa + Qb and Q = R I^2 are not."""
        still = {rate: sp.S.Zero for rate in self.rates}
        still.update({sp.Derivative(q, self.time): sp.S.Zero for q in state})

        def at_rest(expression, solved):
            return cancelled(cancelled(expression.xreplace(still)).xreplace(solved))

        def solve(row, unknown, solved):
            """The solutions with one more unknown taken from the row, or None."""
            pivot = level.linear_pivot(row, unknown)
            if pivot is None:
                return None
            self.nonzero(pivot[0])
            value = pivot[1]()
            return {**{k: cancelled(v.xreplace({unknown: value})) for k, v in solved.items()}, unknown: value}

        def failed(solved, chosen, depth):
            """Text of a sign that does not hold, or None. A flux solved for may change places with another one: Q = Qa + Qb - Qc gives Qc."""
            for quantity, allowed, text in self.directions:
                value = level.written(quantity)
                if not self.one_sided(allowed) or not value.has(*still, *solved):
                    continue
                value = at_rest(value, solved)
                if self.admits(value, allowed, chosen) is not None:
                    continue
                if depth and isinstance(quantity, AppliedUndef) and level.unknown(quantity) and quantity in level.values:
                    sign = 1 if sp.Interval.open(0, sp.oo).is_subset(allowed) else -1
                    for other in sorted(level.unknowns(value), key=str):
                        exchanged = solve(numerator(quantity - value), other, solved)
                        if exchanged is not None and failed(exchanged, {**chosen, quantity: sign}, depth - 1) is None:
                            return None
                return text
            return None

        def refuse(text):
            reject(self.key, 'one_sided_direction', text + '. The recorded facts fix two state quantities of region ' + owner
                   + ', so its fluxes are determined by ' + ', '.join(map(str, self.rates)) + ' and both signs are not established.')
        solved = {}
        for original in rows:
            row = numerator(at_rest(original, solved))
            if row == 0 or not level.unknowns(row):
                continue
            solved = next((found for found in (solve(row, unknown, solved) for unknown in sorted(level.unknowns(row), key=str)) if found is not None), None)
            if solved is None:
                refuse('The flux in ' + str(row) + ' = 0 at zero rates cannot be shown to take both signs')
        text = failed(solved, level.choices(), 2)
        if text:
            refuse(text)

    @staticmethod
    def one_sided(allowed):
        return not (allowed == NONZERO or isinstance(allowed, sp.Interval) and bool(allowed.start < 0) and bool(allowed.end > 0))

    def state_laws(self, regions):
        """Rows that are equations of state: they relate state quantities and amounts of one region.

        A relation with one state quantity whose amount part does not change, such as T = Tb (2 n_1 + n_2)/N0 for A = 2 B, fixes that quantity.
        One potential as a function of two or more of T, P, V, U and S, such as mu(T, P), is an equation of state without amounts."""
        kept = {q for _, amounts, state in regions for q in (*amounts.values(), *state)}
        # Only the auxiliary quantities are solved here, so that T = Tb does not hide T in the other relations.
        plain = RateLevel.__new__(RateLevel)
        plain.__dict__.update(self.__dict__)
        plain.values, plain.needs, plain.final = {}, {}, None
        plain.solve_state(kept)

        def is_law(factor, amounts, state):
            functions = factor.atoms(AppliedUndef)
            present = functions & set(amounts.values())
            potentials = {f for f in functions & set(state) if name(f).startswith('mu_')}
            if len(potentials) == 1 and len(functions & set(state)) > 2:
                return True
            if not present or not functions & set(state):
                return False
            change = sp.Add(*(sp.diff(factor, n) * self.written(sp.Derivative(n, self.time)) for n in sorted(present, key=str)))
            return len(functions & set(state)) > 1 or self.written(change).has(*self.rates)
        laws = set()
        for id_, row, _ in self.rows:
            if self.process(row) or any(isinstance(a, sp.Derivative) for a in self.opaque(row)):
                continue
            reduced = numerator(plain.reduced(row))
            if reduced == 0:
                continue
            parts = [b for part in factors(reduced) or () for b, _ in part[1] if not self.sign(b)]
            if parts and any(all(is_law(b, amounts, state) for b in parts) for _, amounts, state in regions):
                laws.add(id_)
        return laws

    def freedom(self, changes, leftover, free):
        """Dimension of the state changes that the free quantities can still produce, at a generic numerical state."""
        if not free:
            return 0
        marks = {a: sp.Dummy() for a in free}
        prime = 2

        def numbers(expression):
            nonlocal prime
            masked = expression.xreplace({a: m for a, m in marks.items()})
            slopes = [sp.diff(masked, m) for m in marks.values()]
            for atom in sorted(set().union(*(s.atoms(AppliedUndef, sp.Symbol, sp.log, sp.Derivative, *INTEGRALS) for s in slopes)), key=str):
                if atom not in values:
                    prime = sp.nextprime(prime * 2 + 1)
                    values[atom] = sp.Rational(prime, 97)
            result = []
            for slope in slopes:
                for kind in ((sp.log, sp.Derivative, *INTEGRALS), (AppliedUndef, sp.Symbol)):
                    slope = slope.xreplace({a: v for a, v in values.items() if isinstance(a, kind)})
                result.append(sp.nsimplify(slope) if slope.is_Rational else sp.Rational(str(sp.N(slope, 30))))
            return result
        values = {m: sp.Rational(3 + 2 * i, 89) for i, m in enumerate(marks.values())}
        below = [numbers(e) for e in leftover]
        rows = [numbers(e) for e in changes]
        rank = lambda matrix: sp.Matrix(matrix).rank() if matrix else 0
        return rank(rows + below) - rank(below)

    def require_equilibrium(self, coefficients):
        """The state at which every coefficient vanishes must satisfy the recorded relations and premises, including nonzero divisors."""
        solution = {}

        def at(expression):
            for quantity, value in solution.items():
                expression = expression.xreplace({quantity: value})
            return cancelled(expression)
        for coefficient in coefficients:
            row = numerator(at(self.written(si_magnitude(coefficient))))
            if row == 0:
                continue
            if self.settled(row) is not None:
                reject(self.key, 'equilibrium_excluded', 'With the recorded relations and premises the coefficient ' + str(coefficient) + ' cannot vanish: no state is an equilibrium state.')
            candidates = [q for q in row.atoms(AppliedUndef, sp.Symbol) if q in self.states or isinstance(q, sp.Symbol) and q not in self.axes and q != self.time]
            for quantity in sorted(candidates, key=lambda q: (isinstance(q, sp.Symbol), self.rank(q) if q in self.physical else 0, str(q))):
                pivot = self.linear_pivot(row, quantity)
                if pivot is not None:
                    value = pivot[1]()
                    solution = {k: v.xreplace({quantity: value}) for k, v in solution.items()}
                    solution[quantity] = value
                    break
        if not solution:
            return
        checks = [(row, NONZERO, 'relation', text) for _, row, text in self.remaining if not self.process(row)]
        checks += [(self.written(symbol), NONZERO if need == 'nonzero' else sp.Interval.open(0, sp.oo), 'premise', str(symbol) + ' is ' + need) for symbol, need in sorted(self.needs.items(), key=str)]
        checks += [(self.written(p.quantity), p.allowed, 'premise', str(p.quantity) + ' is ' + p.domain) for p in self.graph.domains.values()
                   if not (isinstance(p.quantity, AppliedUndef) and is_field(p.quantity))]
        for id_, node in self.graph.nodes.items():
            for predicate in node.predicates if id_ not in self.skipped else ():
                allowed = {sp.Gt: sp.Interval.open(0, sp.oo), sp.Lt: sp.Interval.open(-sp.oo, 0), sp.Ne: NONZERO}.get(type(predicate))
                value = self.lumped(predicate.lhs - predicate.rhs) if allowed is not None else None
                if value is not None:
                    checks.append((self.written(value), allowed, 'premise', str(predicate)))
        for value, allowed, sort, text in checks:
            if self.process(value) or not value.has(*solution):
                continue
            there = at(value)
            found = self.settled(there) if there != 0 else None
            if sort == 'relation':
                excluded = found is not None
            else:
                excluded = there == 0 and allowed.contains(0) == sp.false or bool(found) \
                    and sp.Intersection(allowed, sp.Interval.open(0, sp.oo) if found > 0 else sp.Interval.open(-sp.oo, 0)) is sp.S.EmptySet
            if excluded:
                reject(self.key, 'equilibrium_excluded', 'The state at which the coefficients of the rates vanish contradicts a recorded fact or a premise of the elimination (' + text + ').')

    def premises(self):
        """Premises of the elimination on constants, in words."""
        return tuple(str(symbol) + ' is ' + need for symbol, need in sorted(self.needs.items(), key=lambda item: str(item[0])))

    def require_mass(self):
        """The sources of a closed region create no mass: sum_i M_i nu_i = 0 for every named rate."""
        rate = lambda quantity: self.written(sp.Derivative(quantity, self.time))
        for owner, amounts in sorted(self.amounts().items()):
            masses = {name(q).split('__')[2]: q for q in self.states if name(q).startswith('m__' + owner + '__')}
            driven = [c for c, q in amounts.items() if rate(q).has(*self.rates)]
            if not driven and not any(rate(q).has(*self.rates) for q in masses.values()):
                continue
            missing = [c for c in driven if c not in masses or not rate(masses[c]).has(*self.rates)]
            total = numerator(sp.Add(*(rate(q) for q in masses.values())))
            if missing or total.has(*self.rates):
                reject(self.key, 'mass_not_conserved', 'The sources of region ' + owner + ' are not shown to conserve mass' + (': the amounts of components ' + ', '.join(missing)
                       + ' are not related to their masses' if missing else '; the total source is proportional to ' + str(sp.factor(total)))
                       + '. Record the relation between the molar masses, sum_i M_i nu_i = 0 for each rate, or correct the stoichiometry.')


def establish(graph, key, production, rates, operations, coefficients=()):
    """Refuse unless both signs of every named rate are established independently. Returns the reduced relations.

    `coefficients` are those of the rates in the production: the state at which they vanish must be a possible state."""
    signature = (production, tuple(rates), tuple(coefficients), tuple(op['kind'] for op in operations), tuple(graph.domains.items()),
                 tuple((id_, n.equation, n.rule, n.inputs, n.predicates) for id_, n in graph.nodes.items()), symbolic_context())
    if not proof_reuse():
        return _establish(graph, key, production, rates, operations, coefficients)
    # One read: another request may empty the table at any moment.
    found = ESTABLISHED.get(signature)
    if found is not None:
        if isinstance(found, tuple):
            reject(key, *found)
        return found
    try:
        found = result = _establish(graph, key, production, rates, operations, coefficients)
    except MathematicsError as error:
        found, result = (getattr(error, 'code', 'rate_not_established'), str(error).split(': ', 1)[-1]), error
    if len(ESTABLISHED) > 64:
        ESTABLISHED.clear()
    ESTABLISHED[signature] = found
    if isinstance(result, MathematicsError):
        raise result
    return result


# A history is replayed after each step; the same recorded graph gives the same result.
ESTABLISHED = {}


def _establish(graph, key, production, rates, operations, coefficients):
    time = production.args[0]
    for rate in rates:
        if not isinstance(rate, AppliedUndef) or rate.args != (time,):
            reject(key, 'process_direction', str(rate) + ' is not a function of time only; a constant or a function of the state is not the rate of a process.')
    level = RateLevel(graph, key, rates, time, operations)
    level.require_relations()
    level.require_mass()
    while True:
        # A sign may add a premise on a constant; the relations and the unread rows are then compared with it.
        stated = dict(level.needs)
        level.require_consistency()
        level.require_signs(production, level.require_fields())
        if level.needs == stated:
            level.require_state_freedom()
        if level.needs == stated:
            break
    if not any(c.has(*rates) for c in coefficients):
        level.require_equilibrium(coefficients)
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
