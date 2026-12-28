"""Operations change equations; geometry/configuration alone cannot inject laws."""
import copy
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import sympy as sp
from core.modelo.equation_manipulation import EquationGraph,math_latex
from core.mathematics.operators import BoundaryTrace
from core.modelo.operation_journal import JournalError
from core.balances import momentum_derivation as momentum
from core.balances.momentum_reductions import WALL_FLAGS,reduction_graphs


def recorded(flags):
    journal={'format':momentum.FORMAT,'version':1,'volumes':{}}
    journal=momentum.edit_journal(journal,'node',{'kind':'start'})
    for flag in flags:journal=momentum.edit_journal(journal,'node',{'kind':'set_assumption','name':flag,'value':True})
    return journal


class EquationManipulationTests(unittest.TestCase):
    def test_generic_algebra_and_differentiation_are_not_equipment_rules(self):
        x,y,t,a,b=sp.symbols('x y t a b',real=True);graph=EquationGraph()
        graph.add('input',a*x+b,y,'Arbitrary affine equation')
        result=graph.isolate('isolated','input',x,'Isolate an arbitrary unknown')
        self.assertEqual(sp.simplify(result.rhs-(y-b)/a),0)
        self.assertTrue(graph.nodes['isolated'].predicates)
        # The unknown must be declared dependent before differentiating this
        # identity. Treating x as a constant would falsely derive 0 = t.
        graph.substitute('specialized','isolated',{x:sp.Function('x')(t),a:2,b:3,y:t**2},'Substitute independent inputs')
        derivative=graph.differentiate('rate','specialized',t,'Differentiate the result')
        self.assertEqual(derivative.rhs,t)
        with self.assertRaises(JournalError):graph.add('bad',x,y,'Missing source',inputs=('missing',))

    def test_unknown_branches_are_not_silently_selected(self):
        x,y=sp.symbols('x y',real=True);graph=EquationGraph();graph.add('square',x*x,y,'Square relation')
        with self.assertRaises(JournalError):graph.isolate('branch','square',x,'Needs a branch')

    def test_profile_is_integrated_and_boundary_constants_are_actually_solved(self):
        state=momentum.fundamental();state.update({k:True for k in WALL_FLAGS})
        graph,relations,_,_=reduction_graphs(state);profile=relations['profile']
        r=next(s for s in profile.rhs.free_symbols if str(s)=='r');R=next(s for s in profile.rhs.free_symbols if str(s)=='R')
        s,_,_=momentum.reduced_relations()
        self.assertEqual(sp.simplify(profile.rhs.subs(r,R)),0)
        ode=sp.diff(r*sp.diff(profile.rhs,r),r)/r+s['loss']/(s['mu']*s['L'])
        self.assertEqual(sp.simplify(ode),0)
        independent_flux=sp.integrate(2*sp.pi*r*profile.rhs,(r,0,R))
        self.assertEqual(sp.simplify(independent_flux-sp.pi*R**4*s['loss']/(8*s['mu']*s['L'])),0)
        self.assertIn('wall.boundary-constant',graph.nodes)

    def test_missing_wall_condition_leaves_an_undetermined_constant(self):
        state=momentum.fundamental();state.update({k:True for k in WALL_FLAGS});state['noSlipWall']=False
        graph,relations,_,_=reduction_graphs(state)
        self.assertNotIn('loss',relations)
        self.assertIn('C_2',str(graph.nodes['wall.velocity-general'].equation))
        # The same generic operations handle a moving boundary: no second
        # prewritten profile is selected by a scenario name.
        R,U=sp.symbols('R U',positive=True);r=next(v for v in graph.nodes['wall.velocity-general'].equation.free_symbols if str(v)=='r')
        graph.substitute('moving-eval','wall.velocity-general',{r:R},'Evaluate at another boundary')
        graph.substitute('moving-data','moving-eval',{sp.Function('u')(R):U},'Declare a nonzero wall velocity')
        C=sp.Symbol('C_2',real=True);constant=graph.isolate('moving-constant','moving-data',C,'Solve the same boundary constant')
        profile=graph.substitute('moving-profile','wall.velocity-general',{C:constant.rhs},'Reconstruct the changed profile')
        self.assertEqual(sp.simplify(profile.rhs.subs(r,R)-U),0)

    def test_pressure_and_inventory_require_their_own_recorded_operations(self):
        flags=['pressureStress','negligibleConvection','negligibleViscousStress','zeroLocalAccumulation','uniformGravity','referenceDensity','verticalGravity']
        journal=recorded(flags);before=copy.deepcopy(journal)
        development=momentum.describe_volume(journal,'node')
        self.assertNotIn('storage.pressure',str(development['finalSteps']))
        self.assertEqual(before,journal)
        journal=momentum.edit_journal(journal,'node',{'kind':'set_assumption','name':'pressureReference','value':True})
        development=momentum.describe_volume(journal,'node')
        self.assertIn('storage.pressure',str(development['finalSteps']))
        self.assertNotIn('storage.height',str(development['couplingSteps']))
        journal=momentum.edit_journal(journal,'node',{'kind':'set_assumption','name':'prismaticStorage','value':True})
        self.assertIn('storage.height',str(momentum.describe_volume(journal,'node')['couplingSteps']))
        journal=momentum.edit_journal(journal,'node',{'kind':'undo'})
        self.assertNotIn('storage.height',str(momentum.describe_volume(journal,'node')['couplingSteps']))

    def test_each_graph_operation_publishes_actual_inputs_and_conditions(self):
        state=momentum.fundamental();state.update({k:True for k in WALL_FLAGS})
        graph,_,_,_=reduction_graphs(state)
        rows=graph.rows();self.assertGreater(len(rows),12)
        for row in rows:
            node=graph.nodes[row['id']]
            self.assertEqual(len(node.inputs),len(row['derivation']['beforeLatex']))
            self.assertTrue(all(source in graph.nodes for source in node.inputs))


class NamedPowerTests(unittest.TestCase):
    # Finding N-1: SymPy passes the exponent of a function power to the function printer, and a display name dropped it.
    t,n,k=sp.symbols('t n k')
    F=sp.Function('F')(t)

    def printed(self,expression,name):
        return math_latex(expression,{self.F:name})

    def test_a_named_function_keeps_every_kind_of_exponent(self):
        F,n,t=self.F,self.n,self.t
        for expression,expected in (
                (F**2,r'\dot m^{2}'),(F**-2,r'\frac{1}{\dot m^{2}}'),(1/F,r'\frac{1}{\dot m}'),(sp.sqrt(F),r'\sqrt{\dot m}'),
                (F**sp.Rational(3,2),r'\dot m^{\frac{3}{2}}'),(F**sp.Rational(-2,3),r'\frac{1}{\dot m^{\frac{2}{3}}}'),
                (F**n,r'\dot m^{n}'),(F**-n,r'\dot m^{- n}'),((F**n)**self.k,r'\left(\dot m^{n}\right)^{k}'),
                (sp.Derivative(F,t)**2,r'\left(\frac{d}{d t} \dot m\right)^{2}'),(sp.Derivative(F**2,t),r'\frac{d}{d t} \dot m^{2}'),
                (sp.sin(F)**2,r'\sin^{2}{\left(\dot m \right)}'),(self.k*F**2,r'k \dot m^{2}')):
            with self.subTest(expression=str(expression)):
                self.assertEqual(self.printed(expression,r'\dot m'),expected)

    def test_parentheses_only_where_the_name_needs_them(self):
        for name in ('m',r'\rho',r'\dot m_{s1}','p_1',r'\tau_{\mathrm{motor}}',r'\overline{p/\rho}_{s}',r'\bar u_k',r'\mathbf 1'):
            for base in (self.F,sp.Symbol('F')):
                self.assertEqual(math_latex(base**2,{base:name}),name+'^{2}')
        for name in ('F(t)',r'n^{L}(t)','x^k_{1}',r'\Delta p_{\mathrm{drive}}',r'\frac{d\omega}{dt}',"r'"):
            for base in (self.F,sp.Symbol('F')):
                self.assertEqual(math_latex(base**2,{base:name}),r'\left('+name+r'\right)^{2}')

    def test_an_operator_with_its_own_printer_can_be_raised(self):
        # Before N-1 this raised TypeError.
        x=sp.Symbol('x');field=sp.Function('u')(x)
        self.assertEqual(math_latex(BoundaryTrace(field,x,sp.S.Zero)**2,{field:'u'}),r'\left(\left.u\right|_{x=0}\right)^{2}')

    def test_expressions_without_names_print_as_sympy_does(self):
        # Signed conditions contain the nameless text, so it must not change.
        F,n=self.F,self.n
        for expression in (F**2,F**-n,sp.Ne(F**2,0,evaluate=False),sp.Contains(F/3,sp.Interval.open(0,1),evaluate=False),sp.Symbol('a^b')**2):
            self.assertEqual(math_latex(expression),sp.latex(expression))

    def test_a_recorded_law_and_its_solution_show_the_square(self):
        loss,resistance=sp.Function('loss')(self.t),sp.Symbol('R',positive=True)
        graph=EquationGraph({self.F:r'\dot m(t)',loss:r'\Delta p(t)'})
        graph.add('law',loss,resistance*self.F**2,'Quadratic loss')
        graph.isolate('resistance','law',resistance,'Solve the resistance')
        rows={row['id']:row for row in graph.rows()}
        self.assertEqual(rows['law']['latex'],r'\Delta p(t) = R \left(\dot m(t)\right)^{2}')
        self.assertEqual(rows['resistance']['latex'],r'R = \frac{\Delta p(t)}{\left(\dot m(t)\right)^{2}}')
        self.assertEqual(rows['resistance']['derivation']['beforeLatex'],[rows['law']['latex']])


if __name__=='__main__':unittest.main()
