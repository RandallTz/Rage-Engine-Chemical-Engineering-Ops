"""Small, reusable equation graph. Physics supplies laws; operations manipulate them.

Expressions stay as SymPy objects on the server. No persisted text is evaluated.
Each derived node retains its input equations, rule and explicit assumptions.
"""
from dataclasses import dataclass,replace
import re
from functools import lru_cache
import sympy as sp
from sympy.printing.latex import LatexPrinter
from core.cancellation import check as check_cancelled
from .constants import si_magnitude
from .errors import MathematicsError as JournalError
from .preparation import proof_reuse, symbolic_context
from .proofs import exact, pure
from .validity import finite, expression_guards, calculus_premise, validate


def solve_unique(equation,unknown,names=None):
    """One polynomial solution, retaining factors lost by cancellation.

    Nonpolynomial inversions need domain/branch machinery before admission.
    A single expression returned by solve is not proof of that machinery.
    The names are display data; the result never depends on them.
    """
    return _solve_unique(equation,unknown)


def _solve_exponent(residual,target):
    """The one real solution of k exp(c u + b) + d = 0, or None for another form.

    The real exponential is one-to-one, so there is no branch to select. The
    solution exists only for a positive ratio -d/k, which stays as a condition.
    """
    exponentials=[e for e in residual.atoms(sp.exp) if e.has(target)]
    if len(exponentials)!=1:return None
    marker=sp.Dummy('exponential')
    linear=residual.xreplace({exponentials[0]:marker})
    if linear.has(target):return None
    try:outer,inner=sp.Poly(linear,marker),sp.Poly(exponentials[0].exp,target)
    except sp.PolynomialError:return None
    if outer.degree()!=1 or inner.degree()!=1:return None
    (k,d),(c,b)=outer.all_coeffs(),inner.all_coeffs()
    if any(q.is_real is False for q in (k,d,c,b)):return None
    ratio=sp.cancel(-d/k)
    conditions=[sp.Ne(-q if q.could_extract_minus_sign() else q,0,evaluate=False) for q in (k,c) if q.is_nonzero is not True]
    if ratio.is_positive is not True:conditions.append(sp.Gt(ratio,0,evaluate=False))
    return sp.factor((sp.log(ratio)-b)/c),tuple(dict.fromkeys(conditions))


# An explicit transcendental relation at least this large is used as recorded. Smaller ones keep the simplified
# form, because recorded histories carry signatures of it.
EXPLICIT_OPERATIONS=200


def _large_explicit(equation,unknown):
    """unknown = R with R free of the unknown is its own unique solution. Simplifying a large R with logarithms or roots, such as
    a derivative of a residual Helmholtz energy, takes minutes. Only the simplification is skipped: `_explicit_domain` keeps
    the conditions of R."""
    return (isinstance(equation,sp.Equality) and equation.lhs==unknown and not equation.rhs.has(unknown)
            and (equation.rhs.has(sp.log) or any(p.exp.is_Rational and not p.exp.is_Integer for p in equation.rhs.atoms(sp.Pow)))
            and sp.count_ops(equation.rhs)>=EXPLICIT_OPERATIONS)


def _vanishes(expression):
    """True when the expression is zero to 30 digits at every generic point where it is real: a denominator that simplification
    would have cancelled to zero. One nonzero value proves that it is not identically zero. Quantities without a positive
    assumption take both signs, and each factor is compared by itself, because a product has no terms to measure a zero against."""
    expression=si_magnitude(expression)
    atoms=sorted((a for a in expression.atoms(sp.Symbol,sp.core.function.AppliedUndef,sp.Derivative,sp.Integral)),key=sp.srepr)
    names={a:sp.Dummy('v',positive=True) if a.is_positive else sp.Dummy('v',real=True) for a in atoms}
    replaced=expression.xreplace(names)
    signs=((1,1),(-1,-1),(1,-1),(-1,1))
    points=[{v:sp.Rational(7*i+shift+13,3*i+shift+4)*(1 if v.is_positive else pair[i%2]) for i,v in enumerate(names.values())}
            for shift,pair in zip((2,5,11,17),signs)]
    def zero(part):
        if part.is_zero is not None and part.is_number or part.is_number and part.is_Atom:
            return part.is_zero is True
        if part.is_Mul:
            return any(zero(factor) for factor in part.args)
        if part.is_Pow and part.exp.is_number:
            return part.exp.is_positive is True and zero(part.base)
        if isinstance(part,sp.exp):
            return False
        verdicts=[_small(part.xreplace(point)) for point in (points if part.free_symbols else points[:1])]
        return False not in verdicts and True in verdicts
    return zero(replaced)


def _small(number):
    """Whether a number is zero: a sum, to 30 digits of its largest term; another expression, when it is 0 or only rounding
    noise, which changes between 60 and 120 digits. A small value alone is no evidence. None without a real value."""
    terms=[sp.N(term,60) for term in sp.Add.make_args(number)]
    if not all(term.is_number and term.is_finite and term.is_real for term in terms):
        return None
    if len(terms)>1:
        return bool(abs(sp.Add(*terms))<=sp.Float('1e-30')*max(abs(term) for term in terms))
    return bool(terms[0]==0 or abs(terms[0]-sp.N(number,120))>sp.Float('1e-20')*abs(terms[0]))


def _explicit_domain(expression):
    """The conditions of an expression that is used as recorded: nonzero denominators, and the domains of roots and logarithms."""
    guards=expression_guards(expression)
    if any(isinstance(guard,sp.Unequality) and _vanishes(guard.lhs) for guard in guards):
        raise JournalError('A denominator of this relation is zero for every state; it does not determine the quantity.')
    return guards


@pure(4096, expressions=True)
def _solve_unique(equation,unknown):
    if _large_explicit(equation,unknown):
        return equation.rhs,_explicit_domain(equation.rhs)
    target=sp.Dummy('isolated')
    changed=equation.xreplace({unknown:target}) if isinstance(equation,sp.Equality) else equation
    if not isinstance(changed,sp.Equality):
        # Kernel audit A-2: rebuilding an identity or a contradiction yields a
        # Boolean, never an equation that determines the selected quantity.
        error=JournalError('This relation is an identity; it does not determine a unique quantity.' if changed is sp.true
                           else 'This relation is inconsistent; it has no solutions.' if changed is sp.false
                           else 'Isolation requires an equation.')
        error.code='identity_relation' if changed is sp.true else 'contradictory_relation' if changed is sp.false else 'not_an_equation'
        raise error
    residual=changed.lhs-changed.rhs
    conditions=[]
    try:
        polynomial=sp.Poly(residual,target)
        if polynomial.degree()>0:
            coefficient=polynomial.LC()
            if coefficient.is_nonzero is not True:
                conditions.append(sp.Ne(coefficient,0,evaluate=False))
    except sp.PolynomialError as error:
        exponential=_solve_exponent(residual,target)
        if exponential is not None:return exponential
        raise JournalError('Nonpolynomial isolation requires explicit domain and branch support; this inversion is not yet admitted.') from error
    solutions=sp.solve(changed,target)
    if len(solutions)!=1:
        raise JournalError('Isolation needs one unambiguous branch; declare its domain first.')
    solution=sp.simplify(solutions[0])
    denominator=sp.denom(sp.factor(solution))
    if denominator.is_nonzero is not True:
        conditions.append(sp.Ne(denominator,0,evaluate=False))
    return solution,tuple(dict.fromkeys(conditions))


# Commands that style the one letter or group after them; it is still a single base.
_STYLES={'dot','ddot','bar','hat','tilde','vec','overline','mathbf','mathrm','mathsf','mathit','mathcal','mathbb','boldsymbol','operatorname','text'}


def _one_base(name):
    r"""True when an exponent can follow this display name without parentheses.

    That is one letter, number, command letter, styled letter or group, with at most
    one subscript: \dot m_{s1}, but not F(t), n^{L}, \Delta p or a fraction.
    """
    tokens=re.findall(r'\\[A-Za-z]+|\\.|\d+|\S',name)
    def atom(i):
        """Index after one atom, or None."""
        if i>=len(tokens):return None
        token=tokens[i]
        if token=='{':
            depth=0
            for j in range(i,len(tokens)):
                depth+=(tokens[j]=='{')-(tokens[j]=='}')
                if depth==0:return j+1
            return None
        if token[0]=='\\':
            if token[1:] in _STYLES:return atom(i+1)
            return i+1 if token[1:].isalpha() and token not in (r'\left',r'\right') else None
        return i+1 if token.isalnum() else None
    end=atom(0)
    if end is not None and end<len(tokens) and tokens[end]=='_':end=atom(end+1)
    return end==len(tokens)


def _powered(name,exponent):
    return (name if _one_base(name) else r'\left('+name+r'\right)')+'^{'+exponent+'}'


def math_latex(expression,names=None):
    """LaTeX with display names. A named quantity keeps its exponent (finding N-1).

    SymPy hands the exponent of a function power to the printer of the function, as the
    argument `exp`. Neither a display name nor an operator's own `_latex` can print it,
    so it is written here.
    """
    check_cancelled()
    # The printer looks up the subexpressions of its argument, so when every name belongs to a symbol
    # or an applied function the text depends on the expression and the names of its own atoms only.
    if proof_reuse() and exact(expression) and all(isinstance(q,(sp.Symbol,sp.core.function.AppliedUndef)) for q in names or ()):
        return _latex(expression,frozenset((q,names[q]) for q in _named(expression) if q in names) if names else frozenset(),symbolic_context())
    return _render(expression,names)


@lru_cache(maxsize=32768)
def _named(expression):
    return frozenset(expression.atoms(sp.Symbol,sp.core.function.AppliedUndef)) if isinstance(expression,sp.Basic) else frozenset()


@lru_cache(maxsize=32768)
def _latex(expression,names,context):
    return _render(expression,dict(names))


def _render(expression,names):
    names=names or {}
    class NamedPrinter(LatexPrinter):
        def _print(self,expr,**kwargs):
            named=bool(names) and expr in names
            if kwargs.get('exp') is not None and (named or hasattr(expr,'_latex')):
                return _powered(names[expr] if named else super()._print(expr),kwargs['exp'])
            return names[expr] if named else super()._print(expr,**kwargs)
        def _helper_print_standard_power(self,expr,template):
            # Powers of a named symbol or derivative take this path instead.
            if expr.base in names:return _powered(names[expr.base],self._print(expr.exp))
            return super()._helper_print_standard_power(expr,template)
    return NamedPrinter({'symbol_names':names}).doprint(expression)


@dataclass
class EquationNode:
    equation: sp.Basic
    title: str
    rule: str
    inputs: tuple
    assumptions: tuple
    family: str
    kind: str = 'balance'
    dependent: bool = False
    branches: tuple = ()
    predicates: tuple = ()
    source: object = None


class EquationGraph:
    def __init__(self, names=None):
        self.nodes={}
        self.names=names or {}
        self.domains={}
        self.spatial_domains={}

    def __deepcopy__(self,memo):
        # SymPy expressions are immutable. Reconstructing an unevaluated Eq
        # during deepcopy can instead collapse it to True/False, losing the law.
        result=type(self)(dict(self.names));memo[id(self)]=result
        result.nodes={key:replace(node) for key,node in self.nodes.items()}
        result.domains=dict(self.domains)
        result.spatial_domains=dict(self.spatial_domains)
        return result

    def declare_spatial_domain(self,id_,source,domain,reason):
        """Record a typed spatial domain (PDE-1) on a field equation.

        Each coordinate interval becomes an ordinary domain premise node, so the
        existing membership machinery applies; the domain node carries the
        chart and oriented boundary parts. Nothing is discretized here.
        """
        from .domains import SpatialDomain,validate_domains
        if not isinstance(domain,SpatialDomain):raise JournalError('A spatial domain declaration requires a typed spatial domain.')
        if id_ in self.nodes or source not in self.nodes:raise JournalError('A spatial domain has a repeated ID or missing input.')
        equation=self.nodes[source].equation
        if not isinstance(equation,sp.Equality):raise JournalError('Declare a spatial domain on a field equation, not on a condition.')
        absent=[str(c) for c in domain.coordinates if not equation.has(c)]
        # PDE-3: in a cylindrical or spherical chart a field on the full Cartesian
        # placeholder (x, y, z) depends on every chart coordinate through the
        # coordinate map; expand_spatial_operators records its restatement.
        placeholder={sp.Symbol(n,real=True) for n in ('x','y','z')}
        if domain.chart!='cartesian' and any(placeholder<=set(f.args) for f in equation.atoms(sp.core.function.AppliedUndef)):absent=[]
        if absent:raise JournalError('The spatial domain coordinates must occur in the selected field equation: '+', '.join(absent)+'.')
        validate_domains([*self.domains.values(),*domain.intervals])
        family=self.nodes[source].family;interval_ids=[]
        for coordinate,premise in zip(domain.coordinates,domain.intervals):
            key=id_+'.interval.'+str(coordinate)
            if key in self.nodes:raise JournalError('A spatial domain interval has a repeated ID.')
            self.nodes[key]=EquationNode(premise.expression,'Coordinate interval of '+str(coordinate),'spatial_interval',(source,),
                                         (reason,math_latex(premise.expression,self.names)),family,'constraint')
            self.domains[key]=premise;interval_ids.append(key)
        self.nodes[id_]=EquationNode(domain.expression,'Declare spatial domain','spatial_domain',tuple(interval_ids),
                                     (reason,*domain.describe()),family,'constraint')
        self.spatial_domains[id_]=domain
        return id_

    def declare_domain(self,id_,source,quantity,domain,reason,declaration=None,**bounds):
        from .domains import DomainPremise,validate_domains
        premise=DomainPremise(quantity,domain,**bounds)
        validate_domains([*self.domains.values(),premise])
        validate(tuple(p for node in self.nodes.values() for p in node.predicates), [*self.domains.values(),premise])
        if id_ in self.nodes or source not in self.nodes:
            raise JournalError('A domain condition has a repeated ID or missing input.')
        inputs=(source,)
        if declaration is not None:
            original,title=declaration
            declared=id_+'.declared'
            if declared in self.nodes:raise JournalError('A domain declaration has a repeated ID.')
            self.nodes[declared]=EquationNode(original.expression,title,'domain_declaration',(source,),
                                             (reason,),self.nodes[source].family,'constraint')
            inputs=(declared,)
        self.nodes[id_]=EquationNode(premise.expression,'Convert interval endpoints to SI' if declaration else 'Declare '+domain+' domain','domain_assumption',inputs,
                                    (reason,math_latex(premise.expression,self.names)),self.nodes[source].family,'constraint')
        self.domains[id_]=premise

    def specialize_signs(self,id_,source,domain_ids):
        """Record |q| = q or -q on the recorded sign of q (for example a stated flow direction).

        The sign premises stay typed predicates of the new row, so Solve enforces
        them; outside them the reduced row is not the source law.
        """
        from .domains import sign_substitutions
        if any(key not in self.domains for key in domain_ids):raise JournalError('Select recorded domain conditions, not arbitrary equations.')
        equation=self.nodes[source].equation
        replacements,used=sign_substitutions(equation,[self.domains[key] for key in domain_ids])
        if not replacements:return source
        inputs=tuple(key for key in domain_ids if self.domains[key] in used)
        self.add(id_,equation.lhs.xreplace(replacements),equation.rhs.xreplace(replacements),
                 'Apply the recorded sign of '+', '.join(math_latex(p.quantity,self.names) for p in used),'domain_case',(source,*inputs),
                 family=self.nodes[source].family,predicates=tuple(p.expression for p in used))
        self.nodes[id_].dependent=True
        return id_

    def specialize_domains(self,id_,source,unknown,domain_ids):
        from .domains import singleton_substitutions
        if any(key not in self.domains for key in domain_ids):raise JournalError('Select recorded domain conditions, not arbitrary equations.')
        equation=self.nodes[source].equation
        replacements={quantity:value for quantity,value in singleton_substitutions(unknown,[self.domains[key] for key in domain_ids]).items() if equation.has(quantity)}
        if not replacements:return source
        conditions=self.specialized_predicates((source,),replacements)
        self.add(id_,equation.lhs.xreplace(replacements),equation.rhs.xreplace(replacements),
                 'Apply the recorded singleton parameter case','domain_case',(source,*domain_ids),
                 family=self.nodes[source].family,predicates=conditions)
        self.nodes[id_].dependent=True
        return id_

    def solve_in_domains(self,equation,unknown,domain_ids):
        from .domains import select_polynomial_branch
        if any(key not in self.domains for key in domain_ids):
            raise JournalError('Select recorded domain conditions, not arbitrary equations.')
        solution,conditions,branches=select_polynomial_branch(equation,unknown,[self.domains[key] for key in domain_ids])
        return solution,conditions,branches

    def add(self, id_, lhs, rhs, title, rule='declared_law', inputs=(), assumptions=(), family='mathematics',kind=None,dependent=False,predicates=()):
        check_cancelled()
        if id_ in self.nodes or any(i not in self.nodes for i in inputs):
            raise JournalError('Equation operation has a repeated ID or missing input.')
        if kind is None:kind=self.nodes[inputs[0]].kind if inputs else ('definition' if rule in ('definition','geometry') else 'balance')
        equation=sp.Eq(lhs,rhs,evaluate=False);finite(equation)
        reasons=tuple(a for a in assumptions if isinstance(a,str))
        typed=tuple(dict.fromkeys((*predicates,*(a for a in assumptions if not isinstance(a,str)),*expression_guards(equation))))
        validate((*typed,*(p for source in inputs for p in self.predicates_for(source))),self.domains.values())
        self.nodes[id_]=EquationNode(equation,title,rule,tuple(inputs),reasons,family,kind,dependent,predicates=typed)
        return self.nodes[id_].equation

    def substitute(self, id_, source, substitutions, title, assumptions=(), inputs=()):
        equation=self.nodes[source].equation
        conditions=self.specialized_predicates((source,*inputs),substitutions)
        def apply(expression):
            # Replace typed subexpressions simultaneously. SymPy's .subs can
            # differentiate a temporary substitution for an inventory function,
            # spuriously introducing dm/drho when replacing an integral by m(t).
            changed=sp.sympify(expression.xreplace(substitutions))
            return changed if changed.has(sp.Derivative) else sp.simplify(changed.doit())
        return self.add(id_,apply(equation.lhs),apply(equation.rhs),
                        title,'substitution',(source,*inputs),assumptions,self.nodes[source].family,predicates=conditions)

    def isolate(self, id_, source, unknown, title, assumptions=()):
        equation=self.nodes[source].equation
        solution,nonzero=solve_unique(equation,unknown,self.names)
        conditions=tuple(assumptions)+nonzero
        return self.add(id_,unknown,solution,title,'isolate',(source,),conditions,self.nodes[source].family)

    def integrate(self, id_, source, variable, constant, title, assumptions=()):
        equation=self.nodes[source].equation
        premise=calculus_premise(equation,variable)
        left,right=sp.integrate(equation.lhs,variable),sp.integrate(equation.rhs,variable)+constant
        # SymPy's log(x) antiderivative assumes a complex branch. On a real
        # interval use log|x|, retaining the excluded zero explicitly.
        guards=[]
        def real_logs(expression):
            replacements={}
            for term in sorted(expression.atoms(sp.log),key=sp.srepr):
                argument=term.args[0]
                if argument.is_real is not True:
                    raise JournalError('Integration needs a proved real logarithm argument and its domain.')
                guards.append(sp.Ne(argument,0,evaluate=False))
                replacements[term]=sp.log(sp.Abs(argument))
            return expression.xreplace(replacements)
        left,right=real_logs(left),real_logs(right)
        for expression in (left,right):
            for power in sorted(expression.atoms(sp.Pow),key=sp.srepr):
                if power.exp.is_Rational and power.exp.q%2==0 and power.base.is_nonnegative is not True:
                    guards.append(sp.Ge(power.base,0,evaluate=False))
        return self.add(id_,left,right,title,'integrate',(source,),assumptions,self.nodes[source].family,predicates=(premise,*guards))

    def differentiate(self, id_, source, variable, title):
        equation=self.nodes[source].equation
        premises=[calculus_premise(equation,variable)]
        sides=[]
        for side in (equation.lhs,equation.rhs):
            if side.has(sp.Abs,sp.sign):
                from .magnitudes import along
                side,kinks=along(side,variable)
                premises.extend(sp.Ne(q,0,evaluate=False) for q in kinks)
            else:side=sp.diff(side,variable)
            sides.append(side)
        return self.add(id_,*sides,title,'differentiate',(source,),(),self.nodes[source].family,predicates=tuple(dict.fromkeys(premises)))

    def transform(self,id_,source,function,title,rule,assumptions=()):
        equation=self.nodes[source].equation
        return self.add(id_,function(equation.lhs),function(equation.rhs),title,rule,(source,),assumptions,self.nodes[source].family)

    def combine(self,id_,sources,title,weights=None):
        if not sources or len(set(sources))!=len(sources):raise JournalError('Select distinct input equations.')
        if any(i not in self.nodes for i in sources):raise JournalError('A combined equation references an absent input.')
        families={self.nodes[i].family for i in sources}
        weights=weights or [sp.S.One]*len(sources)
        if len(weights)!=len(sources):raise JournalError('Each equation needs one weight.')
        equations=[self.nodes[i].equation for i in sources]
        return self.add(id_,sp.expand(sum(w*e.lhs for w,e in zip(weights,equations))),sp.expand(sum(w*e.rhs for w,e in zip(weights,equations))),
                        title,'linear_combination',sources,('Derived combination; independence is not established',),families.pop() if len(families)==1 else 'mathematics',dependent=True)

    def conditions_for(self,id_):
        """Transitive validity premises, without promoting a premise to a proof."""
        visited=set();conditions=[]
        def visit(key):
            if key in visited:return
            visited.add(key);node=self.nodes[key]
            for input_id in node.inputs:visit(input_id)
            conditions.extend(node.assumptions)
            conditions.extend(math_latex(predicate) for predicate in node.predicates)
        visit(id_)
        return tuple(dict.fromkeys(conditions))

    def predicates_for(self,id_):
        visited=set();predicates=[]
        def visit(key):
            if key in visited:return
            visited.add(key);node=self.nodes[key]
            for source in node.inputs:visit(source)
            predicates.extend(node.predicates)
        visit(id_)
        return tuple(dict.fromkeys(predicates))

    def specialized_predicates(self,sources,substitutions):
        predicates=tuple(dict.fromkeys(p for source in sources for p in self.predicates_for(source)))
        memberships=tuple(sp.Contains(p.quantity/p.scale,p.allowed,evaluate=False)
                          for p in self.domains.values() if p.quantity in substitutions)
        predicates=(*predicates,*memberships)
        validate(predicates,self.domains.values(),substitutions)
        from .validity import HoldsOnInterval
        # Interval identities remain attached to their original coordinate,
        # even when evaluating their consequence at a boundary point.
        return tuple(p.xreplace(substitutions) for p in predicates if not isinstance(p,HoldsOnInterval))

    def rows(self):
        def latex(eq):return math_latex(eq,self.names)
        return [{'id':id_,'title':node.title,'family':node.family,'latex':latex(node.equation),'kind':node.kind,'dependent':node.dependent,
                 'derivation':{'rule':node.rule,'inputIds':list(node.inputs),
                               'beforeLatex':[latex(self.nodes[i].equation) for i in node.inputs],
                               'assumptions':[*node.assumptions,*(latex(p) for p in node.predicates)],
                               **({'branches':[{'latex':latex(eq),'admitted':admitted} for eq,admitted in node.branches]} if node.branches else {})}} for id_,node in self.nodes.items()]
