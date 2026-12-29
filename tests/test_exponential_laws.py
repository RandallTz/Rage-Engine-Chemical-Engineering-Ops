"""Exponential constitutive laws as flowsheet instances and in steady mode (F4 findings W-1 and W-3).

W-3: renaming the identities of a recorded template keeps every signed validity condition exactly as recorded.
W-1: the steady path admits exp. Independent references: the Lambert W function, a stationary enthalpy balance with
package enthalpies from the chemical potential (flowsheet_work_inputs.water_enthalpy; no engine expression), and the
long-time limit of the dynamic path.

    python -m pytest -q tests/test_exponential_laws.py
"""
import copy
import math
import sys
from pathlib import Path

import numpy as np
import pytest
import sympy as sp

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from core.compilador.steady import LoweringError, SteadySystem  # noqa: E402
from core.modelo import leer_modelo_comun  # noqa: E402
from core.modelo.equation_workbench import build  # noqa: E402
from core.modelo.template_instance import TemplateInstanceError, instantiate_template  # noqa: E402
from core.modelo.template_replay import rename_structure  # noqa: E402
from flowsheet_work_inputs import (BRAKE_DATA, EXPONENTIAL, MOTOR_DATA, authored, authored_exponential,  # noqa: E402
                                   water_enthalpy, work_flowsheet)
from test_f3_steady_state import polynomial_case  # noqa: E402

DATA = {**BRAKE_DATA, **EXPONENTIAL}


def exponential_power(temperature):
    speed = DATA['omega'] * DATA['R']
    viscosity = DATA['mu0'] * math.exp(-DATA['b'] * (temperature - DATA['T0']))
    return viscosity * speed / DATA['delta'] * speed * DATA['area']


@pytest.fixture(scope='module')
def brake():
    return authored_exponential()


@pytest.fixture(scope='module')
def steady_reference():
    """Stationary roots of the two enthalpy balances; the brake does not depend on the motor."""
    from scipy.optimize import brentq
    h, liquid = water_enthalpy()
    b, m = DATA, MOTOR_DATA
    hot = brentq(lambda v: b['coolantFlow'] * (h(b['Tin'], b['Pin']) - liquid(v)) + exponential_power(v), 291., 344., xtol=1e-11)
    drive = brentq(lambda v: m['coolantFlow'] * (h(m['Tin'], m['Pin']) - liquid(v)) - exponential_power(hot), 291., 344., xtol=1e-11)
    return drive, hot


def temperatures(result):
    return [np.atleast_1d(np.array(r['valores'], dtype=float)) for r in result['series'] if r['nombre'].startswith('T__')]


# ---------------------------------------------------------------- W-3: identities

def test_renaming_never_evaluates_a_recorded_condition():
    x, y, b = sp.symbols('x y b', real=True)
    kept = [sp.Ne(sp.exp(b * x), 0, evaluate=False), sp.Gt(sp.exp(x), 0, evaluate=False), sp.Eq(x, x, evaluate=False),
            sp.Contains(sp.exp(x), sp.Interval(0, sp.oo), evaluate=False),
            sp.And(sp.Ge(sp.exp(x), 0, evaluate=False), sp.Ne(x, 0, evaluate=False), evaluate=False)]
    for condition in kept:
        renamed = rename_structure(condition, {x: y})
        assert sp.srepr(renamed) == sp.srepr(condition).replace("Symbol('x'", "Symbol('y'")
    assert sp.Ne(sp.exp(b * x), 0, evaluate=False).xreplace({x: y}) is sp.true   # the cause of W-3
    assert rename_structure(sp.true, {x: y}) is sp.true


def test_an_exponential_law_and_an_owner_named_premise_instantiate(brake):
    first = instantiate_template(brake, identity_namespace='a')
    again = instantiate_template(brake, identity_namespace='a')
    other = instantiate_template(brake, identity_namespace='b')
    assert first == again and first['model']['id'] != other['model']['id']
    # The published instance replays from its own journals, with its pinned signatures, in a cold process state.
    from core.mathematics.preparation import preparation_policy
    with preparation_policy(cached=False):
        replayed = build(copy.deepcopy(first['model']))
    assert all(r.signature_status != 'legacy/unsigned' for r in replayed.receipts)
    owner = first['model']['volumenes'][0]['id']
    guard = [p for node in replayed.graph.nodes.values() for p in node.predicates if isinstance(p, sp.Ne) and p.lhs.func == sp.exp]
    assert guard and all(owner in str(p) for p in guard)
    stream = first['provenance']['identityMap']['streams']['coolantOut']
    premises = [text for node in replayed.graph.nodes.values() if node.rule == 'domain_assumption' for text in node.assumptions]
    assert any(stream in text.replace('\\', '') for text in premises)


def test_a_bound_stage_keeps_every_guard_of_a_direct_compilation(brake):
    """The compiled-stage binding uses the same renaming: conditions and rates equal those of compiling the instance."""
    from core.compilador.derived import DerivedSystem
    from core.compilador.template_lowering import bind_stage, compile_template
    instance = instantiate_template(brake, identity_namespace='stage')
    bound, direct = bind_stage(compile_template(brake), instance), DerivedSystem(copy.deepcopy(instance['model']))
    conditions = lambda s: {k: [sp.srepr(p) for p in n.predicates] for k, n in s.graph.nodes.items()}
    premises = lambda s: {k: n.assumptions for k, n in s.graph.nodes.items() if n.rule == 'domain_assumption'}
    assert conditions(bound) == conditions(direct) and premises(bound) == premises(direct)
    assert bound.margins == direct.margins and bound.premises == direct.premises and any(not p[4] for p in direct.premises.values())  # p[4]: depletion
    y = np.array(direct.initial(), dtype=float)
    assert np.allclose(bound.rhs(0., y), direct.rhs(0., y), rtol=1e-12, atol=0.)


def test_tampering_is_still_rejected(brake):
    law = next(i for i, op in enumerate(brake['motores']['equationWorkbench']['operations']) if 'exp(' in op.get('right', ''))

    def sign(model):
        op = model['motores']['equationWorkbench']['operations'][law]
        op['right'] = op['right'].replace('exp(-', 'exp(')

    def unit(model):
        op = next(o for o in model['motores']['equationWorkbench']['operations'] if o.get('name') == 'wettedArea')
        op['unit'] = 'cm2'

    def pinned(model):
        op = next(o for o in model['motores']['equationWorkbench']['operations'][law + 1:] if o.get('sourceSignatures'))
        op['sourceSignatures'][next(iter(op['sourceSignatures']))] = '0' * 64
    instance = instantiate_template(brake, identity_namespace='tamper')['model']
    for change in (sign, unit, pinned):
        source, published = copy.deepcopy(brake), copy.deepcopy(instance)
        change(source)
        change(published)
        with pytest.raises(TemplateInstanceError):
            instantiate_template(source, identity_namespace='tamper')
        with pytest.raises(ValueError, match='changed behind the same ID'):
            build(published)


# ---------------------------------------------------------------- W-1: steady admission

def root(expressions, names, seed, bounds):
    system = SteadySystem(polynomial_case(expressions, names, seed, bounds))
    result = system.solve()
    assert result['estado'] == 'resuelto'
    return system, [float(np.ravel(next(r for r in result['series'] if r['nombre'] == n)['valores'])[0]) for n in names]


def test_steady_roots_match_the_lambert_function():
    from scipy.special import lambertw
    _, [u, v] = root(('v-exp(-u)', 'u-v'), ('u', 'v'), (.2, .2), ((0, 2), (0, 2)))
    assert u == pytest.approx(float(lambertw(1).real), abs=1e-10) and v == pytest.approx(u, abs=1e-10)
    # u exp(u) = 3 through a guarded denominator exponent.
    _, [w] = root(('w-3*exp(-1/(1/w))',), ('w',), (.5,), ((.1, 4),))
    assert w == pytest.approx(float(lambertw(3).real), abs=1e-10)


def test_split_exponentials_and_unrepresentable_exponents():
    # exp(50*u) alone overflows near u = 300; the merged exponent does not.
    system, [u] = root(('exp(50*u)*exp(-15000)-2',), ('u',), (300.1,), ((299, 301),))
    assert u == pytest.approx(300 + math.log(2) / 50, abs=1e-10)
    assert [c['kind'] for c in system.report['runtimeConditions'] if '700' in c['latex']] == ['nonnegative']
    # Outside |exponent| <= 700 a point is inadmissible: never an overflow and never a term rounded to zero.
    for value, admitted in ((299, True), (314.1, False), (285.9, False)):
        wide = SteadySystem(polynomial_case(('exp(50*u-15000)-2',), ('u',), (300.1,), ((280, 320),)))
        assert wide.admissible([value]) is admitted
    with pytest.raises(LoweringError) as caught:
        SteadySystem(polynomial_case(('exp(50*u-15000)-2',), ('u',), (280,), ((270, 320),)))
    assert caught.value.diagnostics[0]['code'] == 'nonlinear_invalid_seed'


def test_contradictions_and_other_functions_stay_rejected():
    for expressions, code in ((('exp(u)-v', 'exp(u)-v-1'), 'steady_constraint_conflict'), (('log(u)-v', 'u-v'), 'steady_unsupported_structure'),
                              (('u^(1/2)-v', 'u-v'), 'steady_unsupported_structure')):
        with pytest.raises(LoweringError) as caught:
            SteadySystem(polynomial_case(expressions, ('u', 'v'), (1, 1), ((.1, 4), (.1, 4))))
        assert caught.value.diagnostics[0]['code'] == code, expressions


def test_an_undecided_consequence_is_checked_at_the_root():
    """A recorded constraint that the generic exponentials cannot decide holds or fails at the root, never by assumption."""
    from core.compilador.derived import source_signature
    from m1_acceptance import SharedAuthor

    def constrained(right):
        model = polynomial_case(('u-exp(-v)', 'v-1'), ('u', 'v'), (.3, .9), ((.01, 4), (.01, 4)))
        author = SharedAuthor(model)
        author.definition = copy.deepcopy(model['motores']['equationWorkbench'])
        author.refresh()
        author.relation('u*u', right, 'Independently recorded constraint', kind='constraint')
        model, replayed, _ = author.finish({})
        model['motores']['derivedExecution']['sourceSignature'] = source_signature(model, replayed)
        return SteadySystem(model)
    assert constrained('exp(-2*v)').solve()['estado'] == 'resuelto'
    with pytest.raises(LoweringError) as caught:
        constrained('exp(-3*v)').solve()
    assert caught.value.diagnostics[0]['code'] == 'steady_original_residual'


def recorded_case(rows, *relations, symbols=(), reconstruct=None):
    """v = 1 and one more row, with further recorded relations; symbols = (name, unit, value)."""
    from core.compilador.derived import source_signature
    from m1_acceptance import SharedAuthor
    model = polynomial_case(rows, ('u', 'v'), (.3, .9), ((.01, 4), (.01, 4)))
    execution = model['motores']['derivedExecution']
    author = SharedAuthor(model)
    author.definition = copy.deepcopy(model['motores']['equationWorkbench'])
    author.refresh()
    for name, unit, value in symbols:
        author.append('declare_symbol', name=name, unit=unit)
        if value is not None:
            model['datos'][name] = {'magnitud': name, 'funcion': 'parametro', 'declaracion': {'texto': value, 'unidad': unit},
                                    'origen': {'propietarioId': 'estudio', 'ruta': name}}
            execution['parameters'][author.quantity(sp.Symbol(name, real=True))] = name
    keys = [author.relation(left, right, 'Independently recorded', kind='constitutive' if reconstruct else 'constraint') for left, right in relations]
    if reconstruct:
        execution['reconstructions'] = [{'quantityId': author.quantity(sp.Symbol(reconstruct, real=True)), 'equationId': keys[-1]}]
    model, replayed, _ = author.finish({})
    execution['sourceSignature'] = source_signature(model, replayed)
    return SteadySystem(model)


EXPONENTIAL_ROWS, RATIONAL_ROWS = ('u-exp(-v)', 'v-1'), ('u-v/2', 'v-1')


@pytest.mark.parametrize('rows', [EXPONENTIAL_ROWS, RATIONAL_ROWS])
@pytest.mark.parametrize('left, right, code', [
    ('v*1e-12', '2e-12*v', 'steady_constraint_conflict'), ('v', '2*v', 'steady_constraint_conflict'),
    ('1e-12*exp(-2*v)', '2e-12*u', 'steady_original_residual'), ('exp(-40*v)', '2*exp(-39*v)', 'steady_original_residual'),
    ('exp(-1000*v)', '3*exp(-2000*v)', 'nonlinear_invalid_seed')])
def test_a_false_constraint_is_rejected_whatever_its_size(rows, left, right, code):
    """R-1 and R-3: a proven contradiction is not undecided, and a small magnitude is not a small residual."""
    with pytest.raises(LoweringError) as caught:
        recorded_case(rows, (left, right)).solve()
    assert caught.value.diagnostics[0]['code'] == code


@pytest.mark.parametrize('rows', [EXPONENTIAL_ROWS, RATIONAL_ROWS])
def test_two_values_of_one_small_quantity_conflict(rows):
    def case(second):
        return recorded_case(rows, ('Dfirst', 'Dsecond'), symbols=[('Dfirst', 'm2/s', '1e-12'), ('Dsecond', 'm2/s', second)])
    assert case('1e-12').solve()['estado'] == 'resuelto'
    with pytest.raises(LoweringError) as caught:
        case('9e-12')
    assert caught.value.diagnostics[0]['code'] == 'steady_constraint_conflict'


def test_true_undecided_constraints_hold_at_any_magnitude():
    for left, right in (('1e-12*exp(-2*v)', '1e-12*u*u'), ('exp(-40*v)', 'exp(-39*v)*u'), ('1e9*exp(-v)', '1e9*u'),
                        ('exp(v)-exp(1)', '0'), ('1e-12*(exp(2*v)-exp(2))', '0')):
        assert recorded_case(EXPONENTIAL_ROWS, (left, right)).solve()['estado'] == 'resuelto', left


def test_an_exponential_in_an_earlier_consequence_leaves_a_later_one_to_the_root():
    """R-6 of the F6 review: v = 1 is not a consequence of v^2 = 1, and it holds at the root that is found."""
    assert recorded_case(('u-v/2', 'v^2-1'), ('exp(v)-exp(1)', '0'), ('v', '1')).solve()['estado'] == 'resuelto'
    with pytest.raises(LoweringError):
        recorded_case(('u-v/2', 'v^2-1'), ('exp(v)-exp(1)', '0'), ('v', '-1')).solve()


@pytest.mark.parametrize('size', ['1', '1e6', '1.3e7', '1.5e7', '1e9'])
def test_a_large_consistent_constraint_is_accepted_and_a_false_one_is_not(size):
    """Terms of 1e7 Pa cannot close to 1e-10 Pa: the residual is relative to the terms, proved or undecided."""
    rational, exponential = ('u-v/3', 'v^2-2'), ('u-exp(-v)', 'v^2-2')
    for rows, left, right in ((rational, size+'*v*u*3', size+'*2'), (exponential, size+'*exp(-2*v)', size+'*u*u')):
        assert recorded_case(rows, (left, right)).solve()['estado'] == 'resuelto', left
        with pytest.raises(LoweringError) as caught:
            recorded_case(rows, (left, right+'*1.0000001')).solve()
        assert caught.value.diagnostics[0]['code'] in ('steady_constraint_conflict', 'steady_original_residual')


def test_a_constraint_whose_terms_all_vanish_admits_only_an_exact_zero():
    system = recorded_case(RATIONAL_ROWS)
    system.extra_checks = [('operation.1', sp.S.Zero, (sp.S.Zero, sp.S.Zero))]
    system.final_check([.5, 1.])
    assert system._constraint_scale(sp.S.Zero, [sp.S.Zero], [.5, 1.]) == 0
    system.extra_checks = [('unlisted', sp.Float(1e-30), ())]
    with pytest.raises(LoweringError) as caught:
        system.final_check([.5, 1.])
    assert caught.value.diagnostics[0]['code'] == 'steady_original_residual'


COMMON = [('1e3*v', '1e3*v'), ('1.5e7*v', '1.5e7*v'), ('1.5e7*(v+1)', '1.5e7*v+1.5e7'), ('0.1*v*1.5e8', '3*v*0.5e7'),
          ('1.5e7*v', '1e7*v+5e6*v'), ('1.5e7*(u+v)^2', '1.5e7*u^2+3e7*u*v+1.5e7*v^2'), ('1.5e7*exp(v+1)', '1.5e7*exp(v)*exp(1)'),
          ('1.5e7/3*v', '0.5e7*v')]


@pytest.mark.parametrize('left, right', COMMON)
@pytest.mark.parametrize('tolerance', [None, 1e-14])
def test_a_common_term_neither_hides_a_contradiction_nor_refuses_a_true_constraint(left, right, tolerance):
    """S-1: P on both sides, in any expanded or numeric form, says nothing about the size of what is left."""
    def solved(extra):
        system = recorded_case(EXPONENTIAL_ROWS, (left+'+1e-12*exp(-2*v)', right+extra))
        if tolerance: system.config['residualTolerance'] = tolerance
        return system.solve()
    if not tolerance: assert solved('+1e-12*u^2')['estado'] == 'resuelto'
    with pytest.raises(LoweringError) as caught:
        solved('+2e-12*u')
    assert caught.value.diagnostics[0]['code'] == 'steady_original_residual'


NEARLY_COMMON = [
    ('15000000.0001*v+1e-4*exp(-2*v)', '1.5e7*v', '+1e-4+1e-4*u^2', '+9e-4*u'),
    ('(P+dP)*v+dP*exp(-2*v)', 'P*v', '+dP+dP*u^2', '+2*dP*u'),
    ('1.5e7*exp(-v)*exp(-v)+1e-12*exp(-2*v)', '1.5e7*exp(-2*v)', '+1e-12*u^2', '+2e-12*u')]


@pytest.mark.parametrize('left, right, true, false', NEARLY_COMMON)
def test_a_nearly_common_term_does_not_hide_a_contradiction(left, right, true, false):
    """N-1: exact coefficients of one monomial leave their difference, not two terms of 1.5e7."""
    symbols = [('P', 'Pa', '15000000'), ('dP', 'Pa', '1e-3')] if 'P' in left else ()
    assert recorded_case(EXPONENTIAL_ROWS, (left, right+true), symbols=symbols).solve()['estado'] == 'resuelto'
    with pytest.raises(LoweringError) as caught:
        recorded_case(EXPONENTIAL_ROWS, (left, right+false), symbols=symbols).solve()
    assert caught.value.diagnostics[0]['code'] == 'steady_original_residual'


def test_binary_coefficients_cancel_to_round_off_and_a_changed_one_does_not():
    x, y = sp.symbols('x y', real=True)
    common = SteadySystem._without_common_terms
    third = sp.Float(1.5e7, 17)/3
    assert common([third*3*x, -sp.Float(1.5e7, 17)*x*(1+sp.Float(1e-16)), y]) == [y]
    assert common([sp.Float(1.5e7)*x, -sp.Float(1.5e7+1e-3)*x]) == [sp.Float(1.5e7)*x, -sp.Float(1.5e7+1e-3)*x]
    assert common([(x-1)**2, y, -y]) == [(x-1)**2]


def test_the_declared_scale_sets_the_resolution_of_an_unknown():
    """u = 1e-11 with scale 1 is not resolved: a wrong value of that size passes until the scale is declared."""
    def solved(scale):
        system = recorded_case(('u-1e-11*v', 'v-1'), symbols=())
        system.bounds[0] = [-1., 1.]; system.scales[0] = system.residual_scales[0] = scale
        u, v = system.unknowns
        system.extra_checks = [('unlisted', u*sp.exp(-3*v)-sp.Rational(2, 10**11)*sp.exp(-3*v), (u*sp.exp(-3*v), sp.Rational(2, 10**11)*sp.exp(-3*v)))]
        return system.final_check([1e-11, 1.])
    solved(1.)
    with pytest.raises(LoweringError):
        solved(1e-11)


def test_the_row_numerators_stay_available_with_their_generators():
    """The rows named in a contradiction are searched over these polynomials and generators."""
    system = recorded_case(EXPONENTIAL_ROWS)
    generators = [*system.symbols, *system.exponentials.values()]
    assert len(system.polynomials) == len(system.rows) and len(generators) == 3
    assert list(sp.groebner(system.polynomials, *generators, domain='QQ')) == list(system.basis)


def test_every_evaluated_exponent_is_conditioned():
    """R-3: a reconstruction never publishes zero for an exponential that binary64 cannot represent."""
    zed = [('zed', '1', None)]
    system = recorded_case(RATIONAL_ROWS, ('zed', 'exp(-3*v)'), symbols=zed, reconstruct='zed')
    assert any('700' in c['latex'] for c in system.report['runtimeConditions'])
    value = next(r['valores'] for r in system.solve()['series'] if r['nombre'] == 'zed')
    assert float(np.ravel(value)[0]) == pytest.approx(math.exp(-3), rel=1e-12)
    for right in ('exp(-1000*v)', 'exp(800*v)'):
        with pytest.raises(LoweringError) as caught:
            recorded_case(RATIONAL_ROWS, ('zed', right), symbols=zed, reconstruct='zed').solve()
        assert caught.value.diagnostics[0]['code'] == 'nonlinear_invalid_seed'
    # One exponent after merging: representable although each factor alone is not.
    assert recorded_case(RATIONAL_ROWS, ('zed', 'exp(-1000*v)*exp(999*v)'), symbols=zed, reconstruct='zed').solve()['estado'] == 'resuelto'


def test_steady_brake_matches_the_enthalpy_balance_and_the_dynamic_limit(brake, steady_reference):
    from core.compilador.derived import DerivedSystem, resolve_system
    from core.modelo.steady_transform import prepare_steady_transform
    steady = SteadySystem(prepare_steady_transform(copy.deepcopy(brake))['model']).solve()
    [value] = [float(t[-1]) for t in temperatures(steady)]
    assert abs(value - steady_reference[1]) < 2e-6
    # Residence time 500 s: after 40 of them the transient is below exp(-40).
    model = copy.deepcopy(brake)
    model['datos'][model['estudio']['tiempoId']]['declaracion']['texto'] = '20000'
    model['estudio'].update(muestras=5, rtol=1e-11, atol={'cantidad': 1e-9, 'energia': 1e-5})
    [limit] = [float(t[-1]) for t in temperatures(resolve_system(DerivedSystem(leer_modelo_comun(model))))]
    print('steady %.9f, reference %.9f, dynamic limit %.9f K' % (value, steady_reference[1], limit))
    assert abs(limit - value) < 2e-6


def test_the_connected_pair_solves_in_both_modes(brake, steady_reference):
    from core.compilador.flowsheet_network import resolve, selection_for
    model = leer_modelo_comun(work_flowsheet(authored()[0], brake, tf=300., samples=4))
    steady = resolve(model, selection_for(model, 'steady'))
    values = sorted(float(t[-1]) for t in temperatures(steady))
    assert values == pytest.approx(sorted(steady_reference), abs=2e-6)
    dynamic = resolve(model, selection_for(model, 'dynamic'))
    assert dynamic['estado'] == 'resuelto'
    hot = max(temperatures(dynamic), key=lambda t: abs(t[-1] - MOTOR_DATA['Tj0']))
    assert BRAKE_DATA['Tj0'] < hot[-1] < steady_reference[1]
