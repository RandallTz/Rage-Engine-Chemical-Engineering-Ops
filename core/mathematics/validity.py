"""Typed operation guards; explanatory prose is never evaluated as mathematics."""
import sympy as sp
from sympy.logic.boolalg import Boolean, BooleanFunction
from .errors import MathematicsError
from .constants import si_magnitude
from .proofs import can_be_nonzero, pure


class HoldsOnInterval(BooleanFunction):
    """An explicit premise that an equation holds throughout a coordinate interval.

    This is a premise, not a theorem inferred from equality at one point.
    The interval excludes singularities identified by the other guards.
    """
    nargs = 2

    def _latex(self, printer):
        equation, coordinate = self.args
        return r'\operatorname{HoldsOnInterval}_{' + printer._print(coordinate) + '}(' + printer._print(equation) + ')'


class HoldsForState(HoldsOnInterval):
    """An explicit premise that a relation is an identity in independent state coordinates.

    The second argument lists the variable first and then the quantities held in one
    partial derivative. It does not say that any of them is constant in time.
    """
    nargs = 2

    def _latex(self, printer):
        equation, coordinates = self.args
        return r'\operatorname{HoldsForState}_{' + ',\\,'.join(printer._print(c) for c in coordinates) + '}(' + printer._print(equation) + ')'


def finite(expression):
    if expression.has(sp.zoo, sp.nan, sp.oo, -sp.oo):
        raise MathematicsError('The derived equation is not finite on its declared domain.')
    if any(node.is_number and node.is_real is False for node in sp.preorder_traversal(expression)):
        raise MathematicsError('The real-valued equation contains a non-real numeric expression.')


def expression_guards(expression):
    """Capture real-domain restrictions before a later operation cancels them."""
    guards=[]
    for power in sorted(expression.atoms(sp.Pow),key=sp.srepr):
        if power.exp.is_negative and power.base.is_nonzero is not True:
            guards.append(sp.Ne(power.base,0,evaluate=False))
        if power.exp.is_Rational and power.exp.q%2==0 and power.base.is_nonnegative is not True:
            guards.append(sp.Ge(power.base,0,evaluate=False))
    for logarithm in sorted(expression.atoms(sp.log),key=sp.srepr):
        if logarithm.args[0].is_positive is not True:
            guards.append(sp.Gt(logarithm.args[0],0,evaluate=False))
    return tuple(dict.fromkeys(guards))


def calculus_premise(equation, coordinate):
    if not isinstance(coordinate, sp.Symbol) or not any(
        coordinate in field.free_symbols for field in equation.atoms(sp.core.function.AppliedUndef)
    ):
        raise MathematicsError('Calculus requires a declared quantity depending on the selected coordinate; a constrained scalar is not an independent coordinate.')
    return HoldsOnInterval(equation, coordinate, evaluate=False)


def validate(predicates, domains=(), substitutions=None):
    """Reject proved contradictions, retaining unresolved guards explicitly.

    Singleton and sign reasoning is exact. General multivariate implication is
    deliberately not claimed. SI projection is used only for the proof.
    """
    from .domains import singleton_substitutions, validate_domains
    from .preparation import proof_reuse
    domains = tuple(domains)
    sets = validate_domains(domains)
    singleton = None if proof_reuse() else singleton_substitutions(None, domains)
    for predicate in predicates:
        if not isinstance(predicate, Boolean):
            raise MathematicsError('Validity conditions must be typed predicates.')
        if isinstance(predicate, HoldsOnInterval):
            continue
        changed = predicate.xreplace(substitutions or {})
        if proof_reuse():
            _validate(changed, domains)
        else:
            _check(changed, domains, sets, singleton)


@pure(16384)
def _validate(predicate, domains):
    from .domains import singleton_substitutions, validate_domains
    _check(predicate, domains, validate_domains(domains), singleton_substitutions(None, domains))


def _check(predicate, domains, sets, singleton):
    """One condition against the recorded domains; returns nothing, or raises the contradiction."""
    from .domains import _unsatisfiable, ask_once
    from .preparation import proof_reuse
    changed = predicate.xreplace(singleton)
    # A substitution into a guard can itself make its expression undefined.
    if changed.has(sp.zoo, sp.nan):
        raise MathematicsError('A substitution makes an inherited validity condition undefined.')
    changed = si_magnitude(changed).doit()
    if changed is sp.S.false:
        raise MathematicsError('The operation contradicts an inherited validity condition or recorded domain.')
    if changed is sp.S.true:
        return
    relevant = tuple(premise for premise in domains if changed.has(premise.quantity))
    if relevant and isinstance(changed, sp.Unequality):
        context = sp.And(*(premise.predicate for premise in relevant))
        difference = changed.lhs-changed.rhs
        # A point of the domains where the difference is nonzero settles the question without a proof search.
        if not (proof_reuse() and can_be_nonzero(difference, sets)) and ask_once(sp.Q.zero(difference), context) is True:
            raise MathematicsError('A required nonzero condition contradicts a recorded domain.')
    parameters = changed.free_symbols
    if len(parameters) == 1:
        parameter = next(iter(parameters))
        # reduce_inequalities accepts relations, not unevaluated Contains.
        # Passing a membership atom to it can falsely report unsatisfiable.
        relational=changed.replace(lambda node:isinstance(node,sp.Contains) and hasattr(node.args[1],'as_relational'),
                                   lambda node:node.args[1].as_relational(node.args[0]))
        if relational.has(sp.Contains):return
        if parameter in sets and _unsatisfiable(sp.And(sets[parameter].as_relational(parameter), relational), parameter) is True:
            raise MathematicsError('The validity condition contradicts the recorded interval.')


# Sample points that are admissible for every quantity of a recorded law: a ratio of two distinct primes, so
# each one is positive and is neither 0 nor 1, and no declared denominator vanishes at them by construction.
# Every atom of a round gets its OWN pair of primes: a table of 16 primes repeated itself every 16 atoms, so
# two atoms of a system with more than 16 of them were sampled alike and a denominator that cancels between
# them vanished, which made a duplicate row invisible (review of 02cdd892, R2).
_SAMPLE_POINTS = 8
_SAMPLE_PRECISION = 40
# A float coefficient is not the decimal it is written as, so a sum that cancels exactly in the decimals
# leaves about 1e-17 of the largest term behind. Below this ratio the samples decide nothing and the exact
# test has the word; above it the expression is not the zero (review of 02cdd892, R1).
_SAMPLE_FLOOR = sp.Float('1e-14', _SAMPLE_PRECISION)


def _sampled(expression, atoms, round_):
    values = {}
    for position, atom in enumerate(atoms):
        values[atom] = sp.Rational(sp.prime(2 + 2*position + round_), sp.prime(3 + 2*position + 3*round_))
    return values


def sampled_number(expression, values):
    """`expression` at one sample point as a SymPy number, or None where it has none there.

    Never through `float`: an Arrhenius rate at a sampled temperature of a few kelvin is around 1e-9000, which
    underflows to 0.0 and made every sample of a perfectly nonzero rate look like a zero (review of 02cdd892,
    R1). A point the expression has no value at -- a pole, a negative root -- returns None, and a caller that
    compares expressions with one another must treat that as "unknown", never as a value of its own.
    """
    try:
        value = expression.xreplace(values).evalf(_SAMPLE_PRECISION)
    except (ArithmeticError, ValueError, TypeError):
        return None
    if not (value.is_number and value.is_real and value.is_finite):
        return None
    return value


def vanishes(expression):
    """Whether `expression` is the exact zero, decided at a few admissible points before the exact test.

    Putting a rate over one common denominator is what `cancel` does, and for a saturation factor beside a
    second rational law that product exhausted the memory of the machine (review of 2056f3a4 H3, of 59836739
    N3). The number of operations is no measure of that cost. Evaluating the expression at a few positive
    rational points is cheap and decides every expression that is *not* zero: one point where it does not
    vanish is a proof, and `cancel` is then never called. Only when every sample vanishes -- which a nonzero
    rational function does not do at eight independent points -- is the exact test worth its cost, and it
    still has the last word, so nothing is ever called zero without proof.
    """
    expression = si_magnitude(sp.sympify(expression))
    if expression.is_zero:
        return True
    if expression.is_number:
        return bool(sp.simplify(expression) == 0)
    atoms = sorted(expression.atoms(sp.Symbol) | expression.atoms(sp.core.function.AppliedUndef), key=sp.srepr)
    terms = expression.as_ordered_terms() if expression.is_Add else [expression]
    for round_ in range(_SAMPLE_POINTS):
        values = _sampled(expression, atoms, round_)
        total = sampled_number(expression, values)
        sizes = [sampled_number(abs(term), values) for term in terms]
        if total is None or any(size is None for size in sizes):
            continue
        # Against the largest term of the sum, and with no floor under it: the terms of an Arrhenius rate are
        # all around 1e-9000 at a sampled temperature of a few kelvin, and a floor of one called every such
        # rate a zero and sent it to the exact test, where it did not finish (review of 02cdd892, R1).
        largest = max(sizes)
        if abs(total) > _SAMPLE_FLOOR*largest:
            return False                      # a point where it does not vanish: proved not zero
    # Every sample vanished, or none could be evaluated: the exact test decides, and it is reached only here.
    return bool(sp.cancel(expression) == 0)


def sample_rounds(atoms):
    """The sample dictionaries `vanishes` uses, for a caller that must sample several expressions alike.

    The sampled value of an atom depends on its place in the sorted order, so a caller comparing expressions
    with one another must build the dictionaries once over the union of their atoms, not expression by
    expression, or two equal expressions could be sampled differently.
    """
    atoms = sorted(atoms, key=sp.srepr)
    return [_sampled(None, atoms, round_) for round_ in range(_SAMPLE_POINTS)]
