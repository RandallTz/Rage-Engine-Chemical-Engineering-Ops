"""Prepare a steady selection through the existing dynamic/steady compilers.

No new law or steady solver lives here. Numerical defaults are editable data;
physical validity and zero-rate admission remain the compiler's responsibility.
"""
from copy import deepcopy
import math
import sympy as sp
from core.compilador.derived import DerivedSystem, LoweringError
from core.compilador.steady import SteadySystem, signature
from core.modelo.derived_execution import read_definition
from core import unidades
from core.mathematics.constants import si_magnitude

# Above this many operations a rate is not put over a common denominator to test it for an exact zero.
CANCEL_OPERATIONS = 400


# Editable placeholder meaning "no bound" (the v5 data must be finite), in SI units of
# any dimension. Recorded domains and positive inventories still set the lower bounds.
DEFAULT_BOUND_REACH = 1e12


def prepare_steady_transform(model):
    return steady_transform(model)[0]


def steady_transform(model, dynamic=None):
    """The Transform and its admitted system. `dynamic` is the lowering of this same document, if it exists."""
    selection = read_definition(model.get('motores', {}).get('derivedExecution'), model)
    if selection['version'] == 5:
        raise LoweringError('steady_transform_requires_dynamic', 'Select a dynamic formulation before applying zero accumulation.')
    if dynamic is None:
        dynamic = DerivedSystem(deepcopy(model))
    output = deepcopy(model)
    selected = {key: deepcopy(selection[key]) for key in
                ('format', 'sourceSignature', 'timeId', 'states', 'parameters', 'reconstructions', 'checks')}
    selected.update(version=5, algebraic=deepcopy(selection.get('algebraic', [])), invariants={}, unknowns=[])
    config = deepcopy(selection.get('nonlinear', dict(variables={}, residualScales={},
        residualTolerance=1e-10, stepTolerance=1e-12, maxIterations=30, maxBacktracks=20)))
    selected['nonlinear'] = config

    def datum(key, value, unit):
        if not math.isfinite(float(value)):
            raise LoweringError('steady_transform_missing_seed', 'A finite initialized value is required: '+key)
        base = 'steadyTransform.'+key
        identity = base
        index = 1
        while identity in output['datos'] and output['datos'][identity].get('origen') != {'propietarioId': 'estudio', 'ruta': base}:
            identity = base+'.'+str(index); index += 1
        output['datos'][identity] = {'magnitud': key, 'funcion': 'estudio',
            'declaracion': {'texto': str(float(value)), 'unidad': unit},
            'origen': {'propietarioId': 'estudio', 'ruta': 'steadyTransform.'+key}}
        return identity

    def occurring_magnitudes(expression, dimension):
        values = []
        occurring = expression.free_symbols
        for q, parameter in dynamic.parameter_symbols.items():
            if parameter in occurring and parameter in dynamic.parameter_values:
                try:
                    if dynamic._dim(q) == dimension:
                        values.append(abs(float(dynamic.parameter_values[parameter])))
                except (ValueError, LoweringError, TypeError):
                    continue
        return values

    def residual_scale(equation, divisor=1.):
        # divisor is |c| of a state row c*dq/dt = ...: the scale of the normalized row
        # does not change when the row is multiplied by a constant (RT-13).
        residual = (equation.lhs-equation.rhs)/sp.Float(divisor)
        dimension = dynamic._dim(residual)
        candidates = []
        # Keep separate terms so cancellation at the initial state cannot erase
        # the characteristic flow or power. All evaluation remains in Python.
        substitutions = {**dynamic.parameter_values, **dynamic.initial_values,
                         **getattr(dynamic, 'initial_algebraic', {}), **dynamic.initial_closure, dynamic.time: 0}
        expanded = dynamic._expand(residual)
        # Only data that occur in this row can set its scale (RT-6); an unrelated
        # datum of the same dimension never does.
        candidates.extend(occurring_magnitudes(expanded, dimension))
        expanded = expanded.xreplace({d: sp.S.Zero for d in expanded.atoms(sp.Derivative)})
        for term in sp.Add.make_args(sp.expand(expanded)):
            value = si_magnitude(term).subs(substitutions)
            if value.is_number and value.is_real and value.is_finite:
                candidates.append(abs(float(value)))
        scale = max(candidates, default=0.)
        if scale <= 0:
            raise LoweringError('steady_transform_missing_scale', 'Declare a nonzero characteristic magnitude for the residual.', str(equation))
        return scale

    mass_dimension = unidades.interpretar('kg')['dimension']
    mass_flow_dimension = unidades.interpretar('kg/s')['dimension']
    energy_dimension = unidades.interpretar('J')['dimension']
    # Residence-time scaling applies to extensive inventories (mass, energy) only: the
    # relaxation time of a flow or pressure state is not the residence time (RT-12).
    inventory_dimensions = (mass_dimension, energy_dimension)
    characteristic = {}

    def row_coefficient(q, equation):
        """|c| in c*dq/dt of a state row, or None when it is not a finite nonzero number."""
        try:
            c = si_magnitude(sp.diff(dynamic._expand(equation.lhs-equation.rhs), sp.Derivative(q, dynamic.time))).subs(
                {**dynamic.parameter_values, **dynamic.initial_values,
                 **getattr(dynamic, 'initial_algebraic', {}), **dynamic.initial_closure, dynamic.time: 0})
            if c.is_number and c.is_real and c.is_finite and c != 0:
                return abs(float(c))
        except (ValueError, LoweringError, TypeError):
            pass
        return None

    def normalized_scale(q, equation):
        return residual_scale(equation, row_coefficient(q, equation) or 1.)

    def characteristic_time():
        # tau = declared characteristic inventory / characteristic mass flow, both
        # model data: the check scale of a mass budget and the residual scale of
        # the mass-rate rows. Never the initial state (RT-11).
        if 'tau' not in characteristic:
            inventories = []
            for check in selection['checks']:
                key = check.get('scaleDataId')
                try:
                    inventories.append(abs(float(dynamic._datum(key, mass_dimension))))
                except (KeyError, ValueError, LoweringError, TypeError):
                    continue
            flows = []
            for state_row in selection['states']:
                equation = dynamic._equation(state_row['equationId']).equation
                if dynamic._dim(equation.lhs-equation.rhs) == mass_flow_dimension:
                    try:
                        flows.append(normalized_scale(dynamic._quantity(state_row['quantityId']), equation))
                    except LoweringError:
                        continue  # a conserved or zero-rate row has no characteristic flow
            characteristic['tau'] = max(inventories)/max(flows) if inventories and flows and max(inventories) > 0 else None
        return characteristic['tau']

    def variable_scale(q, equation, fallback):
        # The normalized row is dq/dt = (fluxes)/c; an inventory scales as the scale of
        # the normalized row times tau. Other states (flows, pressures) and rows with no
        # finite nonzero c take the state's own occurring data. Algebraic variables and
        # selections without a mass-budget check keep the seed-based fallback
        # max(|seed|, 1), reported as basis 'seed'. Returns (scale, basis).
        tau = characteristic_time()
        if tau and row_coefficient(q, equation) and dynamic._dim(q) in inventory_dimensions:
            return normalized_scale(q, equation)*tau, 'residence-time'
        own = occurring_magnitudes(dynamic._expand(equation.lhs-equation.rhs), dynamic._dim(q))
        if own and max(own) > 0:
            return max(own), 'own-data'
        return fallback, 'seed'

    def numerical_bounds(q, seed, scale, equation):
        # The reach never comes from the initial state (RT-7, RT-9): the root of a
        # steady selection must not depend on the initial holdup. It is the
        # documented numerical default DEFAULT_BOUND_REACH (SI units), widened
        # only by data of the quantity's own dimension that occur in its row
        # (RT-10). The result is written as editable lower/upper data, reported in Solve.
        reach = max([DEFAULT_BOUND_REACH, *occurring_magnitudes(dynamic._expand(equation.lhs-equation.rhs), dynamic._dim(q))])
        lower, upper = -reach, reach
        # These names identify inventories emitted by the physical producers;
        # an arbitrary mathematical quantity is never classified by its unit.
        name = q.func.__name__ if q.is_Function else str(q)
        inventory_names = {name for v in model['volumenes'] for name in
            [*(f'm__{v["id"]}__{cid}' for cid in v['componenteIds']),
             *(f'n_{cid}__{v["id"]}' for cid in v['componenteIds']),
             f'm__{v["id"]}', f'n__{v["id"]}', f'T__{v["id"]}', f'P__{v["id"]}', f'V__{v["id"]}']}
        if name in inventory_names or q.is_nonnegative:
            lower = min(seed, scale*1e-8) if seed >= 0 else 0.
        for premise in dynamic.graph.domains.values():
            if premise.quantity != q:
                continue
            allowed = premise.allowed
            if isinstance(allowed, sp.Interval):
                factor = float(si_magnitude(premise.scale))
                # An open-interval margin never excludes a valid seed (RT-12).
                if allowed.start.is_finite:
                    edge = float(allowed.start)*factor
                    margin = scale*1e-8 if allowed.left_open else 0.
                    if seed > edge: margin = min(margin, (seed-edge)/2)
                    lower = max(lower, edge + margin)
                if allowed.end.is_finite:
                    edge = float(allowed.end)*factor
                    margin = scale*1e-8 if allowed.right_open else 0.
                    if seed < edge: margin = min(margin, (edge-seed)/2)
                    upper = min(upper, edge - margin)
        return lower, upper

    scale_basis = []
    for row in selection['states']:
        qid = row['quantityId']; q = dynamic._quantity(qid)
        seed = float(dynamic.initial_values[q]); unit = dynamic._unit(q)
        seed_id = selection['initialValues'].get(qid) or datum(qid+'.seed', seed, unit)
        rate = si_magnitude(dynamic.rates[sp.Derivative(q, dynamic.time)]).subs(dynamic.parameter_values)
        # Only exact individually conserved states can be bound by v5. Coupled
        # conserved totals still receive the canonical structural rejection.
        # `cancel` puts the whole rate over one denominator: with a saturation factor beside a reversible law
        # that product of rational laws exhausted the memory of the machine (review of 2056f3a4, H3). A rate this
        # large is not an exact zero anyway, so it is not expanded: the state is treated as not conserved, which
        # is the conservative answer (a missed invariant only loses a binding, it never admits a wrong value).
        if (sp.count_ops(rate) <= CANCEL_OPERATIONS or rate.is_zero) and sp.cancel(rate) == 0:
            selected['invariants'][qid] = seed_id
            continue
        equation = dynamic._equation(row['equationId']).equation
        scale, basis = variable_scale(q, equation, max(abs(seed), 1.))
        scale_basis.append({'quantityId': qid, 'basis': basis})
        lower, upper = numerical_bounds(q, seed, scale, equation)
        bounds = selection.get('dae', {}).get('stateBounds', {}).get(qid)
        config['variables'][qid] = {'seedDataId': seed_id,
            'lowerDataId': bounds['lowerDataId'] if bounds else datum(qid+'.lower', lower, unit),
            'upperDataId': bounds['upperDataId'] if bounds else datum(qid+'.upper', upper, unit),
            'scaleDataId': datum(qid+'.scale', scale, unit)}
        equation = dynamic._equation(row['equationId']).equation
        coefficient = row_coefficient(q, equation) or 1.
        config['residualScales'][row['equationId']] = datum(row['equationId']+'.residualScale', residual_scale(equation, coefficient)*coefficient, dynamic._unit(equation.lhs-equation.rhs))
    # Affine blocks have no Newton settings; their initialized values seed v5.
    for row in selected['algebraic']:
        qid = row['quantityId']; q = dynamic._quantity(qid)
        if qid not in config['variables']:
            initial = getattr(dynamic, 'initial_algebraic', {}).get(q)
            if initial is None:
                initial = si_magnitude(dynamic._expand(q)).subs({**dynamic.parameter_values, **dynamic.initial_values, dynamic.time: 0})
            seed = float(initial); scale = max(abs(seed), 1.); unit = dynamic._unit(q)
            lower, upper = numerical_bounds(q, seed, scale, dynamic._equation(row['equationId']).equation)
            scale_basis.append({'quantityId': qid, 'basis': 'seed'})
            config['variables'][qid] = {key: datum(qid+'.'+key, value, unit) for key, value in
                [('seedDataId', seed), ('lowerDataId', lower), ('upperDataId', upper), ('scaleDataId', scale)]}
            equation = dynamic._equation(row['equationId']).equation
            config['residualScales'][row['equationId']] = datum(row['equationId']+'.residualScale', residual_scale(equation), dynamic._unit(equation.lhs-equation.rhs))
    for row in selected['checks']:
        equation = dynamic._equation(row['equationId']).equation
        # A transient budget uses an inventory scale; the steady check is a
        # rate residual. Preserve the original datum and declare a new SI scale.
        row['scaleDataId'] = datum(row['equationId']+'.checkScale', residual_scale(equation), dynamic._unit(equation.lhs-equation.rhs))
    selected['unknowns'] = [r['quantityId'] for r in [*selected['states'], *selected['algebraic']]
                            if r['quantityId'] not in selected['invariants']]
    output['motores']['derivedExecution'] = selected
    output['estudio'] = {'tipo': 'steady', 'version': 1, 'metodoSolicitado': 'damped_newton'}
    system = SteadySystem(output)
    report = system.report
    return {'format': 'rage.steady-transform', 'version': 1, 'model': output,
            'dynamicSelection': deepcopy(selection), 'dynamicSignature': signature(selection), 'report': report,
            'scaleBasis': scale_basis}, system
