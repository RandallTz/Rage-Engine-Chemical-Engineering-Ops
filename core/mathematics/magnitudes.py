"""Magnitudes and roots inside the rational solvers: |q| and b^(p/n) as generators of an exact algebra.

A friction law keeps its own sign, dp = r F |F|, when a branch can flow in both directions. The rational
solvers prove consequences of their rows with polynomials, so each magnitude and each root enters those
polynomials as one independent real generator. That is sound in one direction only: what is proved for
every value of a generator holds for the magnitude; what is not proved stays undecided.

Nothing here rewrites a recorded equation. A recorded direction (`domains.recorded_signs`) still removes a
magnitude where the author stated one.
"""
import sympy as sp


def irrational(expression):
    """The magnitudes and non-integer powers of an expression, in a fixed order."""
    found = [e for e in expression.atoms(sp.Abs, sp.Pow) if isinstance(e, sp.Abs) or e.exp.is_Rational and not e.exp.is_Integer]
    return sorted(found, key=sp.srepr)


def generic(expression, generators):
    """Replace |q| and b^(p/n) by g and g^p, with g one generator for |q| and for b^(1/n). `generators` is extended."""
    replacements = {}
    for term in irrational(expression):
        root, power = (term, 1) if isinstance(term, sp.Abs) else (sp.Pow(term.base, sp.Rational(1, term.exp.q), evaluate=False), term.exp.p)
        key = sp.srepr(root)
        if key not in generators:
            generators[key] = sp.Dummy('generator' + str(len(generators)), real=True)
        replacements[term] = generators[key]**power
    return expression.xreplace(replacements) if replacements else expression


def admitted(expression):
    """The argument that a rational solver must still examine, or None when this is not a magnitude or a defined root.

    A root is defined only when its base cannot be negative whatever the unknowns are, as for |q| times a
    positive number. The base of a negative power is also a recorded nonzero guard of its row.
    """
    if isinstance(expression, sp.Abs):
        return expression.args[0]
    if expression.is_Pow and expression.exp.is_Rational and not expression.exp.is_Integer:
        # Every quantity is a real number here, whatever its declaration says.
        real = {q: sp.Dummy(real=True) for q in expression.base.atoms(sp.Symbol, sp.core.function.AppliedUndef)}
        if expression.base.xreplace(real).is_nonnegative:
            return expression.base
    return None


def derivative(expression, variable):
    """d/dq with the real rule d|q|/dq = sign(q), and q sign(q) = |q|."""
    real = {q: sp.Dummy(real=True) for q in expression.atoms(sp.core.function.AppliedUndef, sp.Symbol) | {variable}
            if isinstance(q, sp.core.function.AppliedUndef) or q.is_real is not True}
    back = {dummy: q for q, dummy in real.items()}
    value = sp.diff(expression.xreplace(real), real.get(variable, variable))
    value = sp.expand(value).replace(lambda e: e.is_Mul and any(isinstance(a, sp.sign) for a in e.args), _signed)
    return value.xreplace(back)


def along(expression, variable):
    """(d/dt of an expression in functions of t, the arguments of the signs that remain).

    A sign that remains is the slope of a magnitude alone, which does not exist where its argument is zero; that of
    F |F| does, and holds no sign.
    """
    real = {f: sp.Function(f.func.__name__ + '_real', real=True)(*f.args) for f in expression.atoms(sp.core.function.AppliedUndef)}
    back = {g: f for f, g in real.items()}
    value = sp.expand(sp.diff(expression.xreplace(real), variable))
    value = value.replace(lambda e: e.is_Mul and any(isinstance(a, sp.sign) for a in e.args), _signed)
    value = value.xreplace(back).doit()
    return value, sorted({s.args[0] for s in value.atoms(sp.sign)}, key=sp.srepr)


def _signed(product):
    """x^n sign(x) = x^(n-1) |x|, for one product."""
    powers = product.as_powers_dict()
    for factor in sorted((b for b in powers if isinstance(b, sp.sign)), key=sp.srepr):
        argument = factor.args[0]
        if powers[factor] == 1 and powers.get(argument, 0) >= 1:
            return product/factor/argument*sp.Abs(argument)
    return product


def numerator(expression):
    """A polynomial that vanishes wherever a rational expression is defined and vanishes, and nowhere else where it is defined.

    `cancel` finds the greatest common divisor of polynomials with long rational coefficients, which takes minutes
    for the mixing of three streams. Here a denominator stays a product of its recorded factors. A factor left in the
    numerator is one of the denominator, which the recorded guards keep different from zero.
    """
    symbols = sorted(expression.free_symbols, key=lambda s: (s.name, sp.srepr(s)))
    if not symbols:
        return expression
    ring = sp.ring(symbols, sp.QQ)[0]
    values = dict(zip(symbols, ring.gens))
    def joined(factors):
        product = ring.one
        for factor, power in factors.items():
            product *= factor**power
        return product
    def fraction(e):                                            # polynomial, {denominator factor: power}
        if e.is_Rational:
            return ring(sp.QQ(e.p, e.q)), {}
        if e.is_Symbol:
            return values[e], {}
        if e.is_Add:
            parts = [fraction(a) for a in e.args]
            common = {}
            for _, below in parts:
                for factor, power in below.items():
                    common[factor] = max(power, common.get(factor, 0))
            return sum((top*joined({f: p - below.get(f, 0) for f, p in common.items()}) for top, below in parts), ring.zero), common
        if e.is_Mul:
            top, below = ring.one, {}
            for part, factors in map(fraction, e.args):
                top *= part
                for factor, power in factors.items():
                    below[factor] = below.get(factor, 0) + power
            return top, below
        if e.is_Pow and e.exp.is_Integer:
            top, below = fraction(e.base)
            if e.exp > 0:
                return top**int(e.exp), {f: p*int(e.exp) for f, p in below.items()}
            if not top:
                raise ZeroDivisionError('A denominator is identically zero.')
            return joined(below)**int(-e.exp), {} if top.is_ground and top == 1 else {top: int(-e.exp)}
        raise sp.PolynomialError('Not a rational expression: ' + str(e))
    return fraction(expression)[0].as_expr()


def jacobian(expressions, variables):
    if not any(irrational(e) for e in expressions):
        return sp.Matrix(expressions).jacobian(variables)
    return sp.Matrix([[derivative(e, q) for q in variables] for e in expressions])


def rational_power(value, exponent, upward):
    """A rational bound of value^(p/n) for a nonnegative rational value, verified by exact integer powers."""
    p, n = exponent.p, exponent.q
    if value == 0:
        if p < 0:
            raise ValueError('A denominator interval includes zero.')
        return sp.S.Zero
    exact = sp.Rational(value)**p
    guess = sp.Rational(float(exact)**(1/n))
    margin = sp.Rational(1, 10**12)
    for _ in range(40):
        bound = guess*(1 + margin if upward else 1 - margin)
        if (bound**n >= exact) if upward else (bound**n <= exact):
            return bound
        margin *= 2
    raise ValueError('No rational bound of a root was found.')
