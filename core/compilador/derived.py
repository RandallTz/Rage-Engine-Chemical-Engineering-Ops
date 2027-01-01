"""Lower selected, replayed equations to the common explicit ODE runtime.

Selections contain identities and data bindings only. No equipment names,
fixture identities, client RHS expressions or earlier physical RHS are used.
"""
import copy
import hashlib
import json
import math

import numpy as np
import sympy as sp

from core import unidades as units
from core.mathematics.constants import UnitBasis, si_magnitude
from core.mathematics.dimensions import catalog, dimension, parse_expression
from core.mathematics.graph import math_latex, solve_unique
from core.mathematics.linear_system import ConstantAffineBlock, AffineBlockError
from core.mathematics.validity import HoldsForState, HoldsOnInterval
from core.solvers.nonlinear import NonlinearError
from .data_agreement import data_agree
from .derived_closure import undisturbed
from .nonlinear_block import NonlinearBlock, NonlinearRuntime
from core.modelo import leer_modelo_comun
from core.modelo.derived_execution import read_definition
from core.modelo.equation_workbench import build, _known_unit, SOURCE_REVISION
from core.resultados import conjunto, eje, evento, serie
from core.solvers import Detencion, Trayectoria, integrar
from .compilador import NoSoportado
from .explicito import SistemaExplicito
from .derived_graph import DerivedGraph, LoweringError, source_signature


def validate_selected_data(model):
    """Diagnose missing numerical bindings before the strict model reader."""
    if (not isinstance(model, dict) or not isinstance(model.get('motores'), dict)
            or not isinstance(model.get('datos'), dict) or not selected(model)):
        return
    if model['motores']['derivedExecution'].get('version') == 5:
        from .steady import validate_selected_data as validate_steady_data
        return validate_steady_data(model)
    try:
        selection = read_definition(model['motores']['derivedExecution'])
    except (ValueError, KeyError, TypeError) as error:
        raise LoweringError('invalid_derived_formulation', str(error)) from error
    bindings = [data for field in ('parameters', 'initialValues', 'scaling', 'timeInputs', 'feedTemperatures')
                for data in selection.get(field, {}).values()]
    bindings += [row['scaleDataId'] for row in selection['checks']]
    for key in bindings:
        if key not in model.get('datos', {}):
            raise LoweringError('missing_data', 'Missing selected numerical datum: ' + key)


def selected(model):
    return model.get('motores', {}).get('derivedExecution') is not None


def _dimension_json(value):
    return {base: {'n': int(sp.Rational(power).p), 'd': int(sp.Rational(power).q)}
            for base, power in value.items() if power}


def _symbol(identity, role, dim):
    return {'id': identity, 'nombre': identity, 'rol': role,
            'dimension': _dimension_json(dim), 'unidad': units.unidad_SI(dim),
            'constante': role in ('parametro', 'constante'),
            'dependeDe': [], 'signo': 'desconocido'}


class DerivedSystem(DerivedGraph):
    def __init__(self, model):
        try:
            if 'indexSet' in model:
                error = LoweringError('index_set_not_lowered',
                    'Indexed stage networks require network lowering; the generic stage cannot execute in their place.')
                error.diagnostics[0]['path'] = 'indexSet'
                raise error
            self._initialize(model)
        except LoweringError as error:
            self._locate_failure(model, error)
            raise
        except (NonlinearError, Detencion) as error:
            failure = LoweringError(getattr(error, 'code', getattr(error, 'codigo', 'nonlinear_initialization')), str(error))
            failure.diagnostics = getattr(error, 'diagnostics', failure.diagnostics)
            self._locate_failure(model, failure, 'initialization')
            raise failure from error
        except (ValueError, NotImplementedError, KeyError) as error:
            failure = LoweringError('invalid_derived_formulation', str(error))
            self._locate_failure(model, failure)
            raise failure from error

    @staticmethod
    def _reject_spatial(graph, selection, states, time):
        """Located rejection of field rows; spatial discretization is deferred (F7).

        Runs before the nonspatial state checks, which keep their own codes.
        """
        from core.mathematics.operators import field_coordinates, requires_discretization, discretization_message
        for row, q in zip(selection['states'], states):
            coordinates = field_coordinates(q, time)
            if coordinates:
                finding = {'equationId': row['equationId'], 'coordinates': [str(c) for c in coordinates],
                           'fields': [str(q)], 'operators': []}
                break
        else:
            rows = [row['equationId'] for field in ('states', 'algebraic') for row in selection.get(field, [])]
            findings = requires_discretization(graph, rows, time)
            finding = findings[0] if findings else None
        if finding is not None:
            error = LoweringError('requires_discretization', discretization_message(finding), finding['equationId'])
            error.diagnostics[0].update({'coordinates': finding['coordinates'], 'fields': finding['fields'],
                                         'operators': finding['operators'], 'deferredTo': 'F7'})
            raise error

    @staticmethod
    def _locate_failure(model, error, stage='admission'):
        selection = model.get('motores', {}).get('derivedExecution', {})
        if selection.get('version') not in (3, 4):
            return
        for row in error.diagnostics:
            if row['code'] in ('invalid_initialization', 'missing_initialization', 'invalid_initial_domain', 'dae_initial_states_required'):
                stage = 'initialization'
            defaults = {'stage': stage, 'path': 'motores.derivedExecution.nonlinear',
                        'modelId': model.get('id'), 'sourceSignature': selection.get('sourceSignature'),
                        'formulationSignature': hashlib.sha256(json.dumps([SOURCE_REVISION, selection,
                            {key: value.get('declaracion') for key, value in model.get('datos', {}).items()},
                            model.get('estudio')], sort_keys=True).encode()).hexdigest(),
                        'equationIds': [r.get('equationId') for r in selection.get('algebraic', [])],
                        'quantityIds': [r.get('quantityId') for r in selection.get('algebraic', [])],
                        'time': 0. if stage == 'initialization' else None, 'iterations': 0,
                        'evaluations': 0, 'backtracks': 0, 'residualNorm': None,
                        'stepNorm': None, 'conditionInfinity': None, 'terminationReason': row['code']}
            for key, value in defaults.items():
                row.setdefault(key, value)

    def _initialize(self, model):
        validate_selected_data(model)
        self.model = leer_modelo_comun(model)
        self.selection = read_definition(model['motores']['derivedExecution'], model)
        self.nonlinear = self.selection['version'] in (3, 4)
        self.dae = None
        self.is_dae = self.selection['version'] == 4
        if model['motores'].get('equilibriumReactions') and not self.is_dae:
            from .reaction_extent import reject
            reject('reaction_formulation_unsupported','Equilibrium extents require the recorded index-one selection (version 4).','motores.derivedExecution')
        if self.is_dae and model['estudio']['metodoSolicitado'].lower() != 'bdf':
            raise LoweringError('dae_method_unsupported', 'Semi-explicit index-1 execution requires BDF; no method substitution is allowed.')
        if model.get('matematico') is not None or model['motores'].get('adimensionalizacion') is not None:
            raise LoweringError('competing_formulation', 'Select the derived graph alone; cached mathematical trees and competing scaling selections are not execution inputs.')
        equilibrium = [v for v in model['volumenes'] if v['termodinamica']['tipo'] != 'supuesto']
        # B3 part 2: a version-4 selection admits package closures when every
        # package volume is the region of its own equilibrium-extent block; the
        # reaction block then supplies the closure amounts n = n_ref + N xi.
        reacting = set((model['motores'].get('equilibriumReactions') or {}).get('volumes', {}))
        self.thermal_reaction = bool(equilibrium) and self.is_dae and all(v['id'] in reacting for v in equilibrium)
        if equilibrium and not self.thermal_reaction and (self.selection['version'] != 1 or self.selection.get('scaling') or self.selection.get('algebraic')):
            raise LoweringError('closure_formulation_unsupported', 'Package closures are lowered in the identity explicit selection (version 1) without scaling or algebraic blocks, '
                                'or in a version-4 selection whose package volumes are all equilibrium-extent regions.')
        if self.thermal_reaction and self.selection.get('scaling'):
            raise LoweringError('closure_formulation_unsupported', 'A thermally coupled equilibrium-extent block is lowered without scaling.')
        for volume in model['volumenes']:
            for balance, journal in [('materia', 'materialDerivation'), ('energia', 'energyDerivation')]:
                if volume['balances'][balance] and volume['id'] not in model['motores'].get(journal, {}).get('volumes', {}):
                    raise LoweringError('unrecorded_source', 'Numerical graph execution requires the recorded physical journal for this active balance.')
        from core.modelo.dynamic_definition import ensure_executable
        ensure_executable(model)
        # Replaying the source validates the actual physical journals and pins.
        self.replayed = build(model)
        if any(r.signature_status == 'legacy/unsigned' for r in self.replayed.receipts):
            raise LoweringError('unsigned_operation', 'Legacy/unsigned operations cannot be compiled. Undo/Rewind and record reviewed inputs.')
        if source_signature(model, self.replayed) != self.selection['sourceSignature']:
            raise LoweringError('stale_formulation', 'The selected Transform graph changed. Review its current rows before selecting numerical execution.')
        self.graph = self.replayed.graph
        self.quantities = {**catalog(self.graph, self.replayed.units), **self.replayed.introduced}
        self.time = self._quantity(self.selection['timeId'])
        if not isinstance(self.time, sp.Symbol) or self._dim(self.time) != {'T': 1}:
            raise LoweringError('invalid_time', 'Select one independent time quantity with time dimension.')
        self.states = [self._quantity(row['quantityId']) for row in self.selection['states']]
        self._reject_spatial(self.graph, self.selection, self.states, self.time)
        if any(not isinstance(q, sp.core.function.AppliedUndef) or q.args != (self.time,) for q in self.states):
            raise LoweringError('unsupported_state', 'Retained states must depend only on the selected time coordinate.')
        self.ids = {q: row['quantityId'] for q, row in zip(self.states, self.selection['states'])}
        self.ids[self.time] = self.selection['timeId']
        self.parameter_symbols = {}; self.parameter_values = {}; self.parameter_records = []
        for qid, data_id in self.selection['parameters'].items():
            q = self._quantity(qid)
            if not isinstance(q, (sp.Symbol, sp.core.function.AppliedUndef)) or isinstance(q, sp.core.function.AppliedUndef) and q.args != (self.time,):
                raise LoweringError('unsupported_parameter', 'A numerical datum binds a scalar or prescribed time-only boundary quantity: ' + qid)
            parameter = sp.Symbol('datum_' + hashlib.sha256(data_id.encode()).hexdigest()[:12], real=True)
            self.parameter_symbols[q] = parameter
            # The datum stands for a physical quantity, and `_dim` below reads its unit from that quantity, so
            # every expression the binding reaches keeps a readable dimension. It is NOT written into the
            # replayed workbench: those declarations are the replayed mathematics, they are pinned by
            # `source_signature` and published as the quantity list, and `build` may hand the same workbench to
            # the next run, so writing a binding there made a cached replay publish a different document from a
            # cold one (review of 59836739, found while repairing it).
            self.parameter_values[parameter] = self._datum(data_id, self._dim(q))
            self.ids[parameter] = str(parameter)
            self.parameter_records.append({'id': qid, 'dataId': data_id,
                'value': float(self.parameter_values[parameter]), 'unit': self._unit(q)})
        self.replacements = dict(self.parameter_symbols)
        self._time_inputs(equilibrium)
        self._bind_recorded_zeros()
        self._package_closures(equilibrium)
        self.algebraic_rows = self.selection.get('algebraic', [])
        self.algebraic_quantities = [self._quantity(row['quantityId']) for row in self.algebraic_rows]
        if any(not isinstance(q, sp.core.function.AppliedUndef) or q.args != (self.time,) for q in self.algebraic_quantities):
            raise LoweringError('invalid_algebraic_block', 'Algebraic unknowns must depend only on the selected time.')
        self.ids.update({q: row['quantityId'] for q, row in zip(self.algebraic_quantities, self.algebraic_rows)})
        self.guards = []
        for row in self.selection['reconstructions']:
            q = self._quantity(row['quantityId']); node = self._equation(row['equationId'])
            value, conditions = self._reconstruction(node.equation, q)
            self.replacements[q] = value
            self.guards.extend((condition, row['equationId']) for condition in conditions)
        # Declared, oriented definitions/closures are expressions in the source,
        # not a second collection of equations supplied by this compiler.
        declared_constants = {q for q in self.replayed.introduced.values() if isinstance(q, sp.Symbol)}
        for index, operation in enumerate(self.replayed.definition['operations'][:self.replayed.definition['cursor']], 1):
            if operation['kind'] != 'declare_relation':
                continue
            key = 'operation.' + str(index); equation = self.graph.nodes[key].equation
            target = equation.lhs
            if isinstance(target, sp.Symbol) and target in declared_constants and self._time_dependent(equation.rhs):
                # Demo 0.3 C1 (DR-4, narrowed after review finding C1-R1): a
                # constant declared by declare_symbol in this history cannot
                # receive a value that changes in time; declare a function of
                # time instead. Symbols introduced by a physical journal (for
                # example the hydrostatic density rho, uniform over the column
                # at each instant) are evaluated by their recorded constitutive
                # relation with its own premise and are not rejected here.
                raise LoweringError('constant_time_join', 'A declared constant symbol is joined to a time-dependent expression: ' + str(target), key)
            if any(target in closure.proved_outputs for closure in self.closures):
                continue   # the closure executes this quantity and the reaction block proves the recorded relation
            if isinstance(target, (sp.Symbol, sp.core.function.AppliedUndef)) and target not in self.states and target not in self.replacements and target not in self.algebraic_quantities:
                self.replacements[target] = equation.rhs
        self._admit_powers()
        self._kinetic_declarations()
        if self.closures and not self.thermal_reaction:      # the equilibrium block compares its own regions
            from .stream_relations import check_package_streams
            check_package_streams(self)
        for q in self.closure_quantities:
            if q in self.replacements or q in self.states or q in self.algebraic_quantities:
                raise LoweringError('competing_closure', 'A package closure output cannot also be a state, datum or authored reconstruction: ' + str(q))
        if self.nonlinear and not self.model['motores'].get('equilibriumReactions'):
            self._record_signs()
        self.runtime_replacements = dict(self.replacements)
        self.algebraic_block = None
        if self.algebraic_rows:
            if self.selection.get('scaling'):
                raise LoweringError('unsupported_algebraic_scaling', 'Affine-block execution currently requires the identity formulation.')
            equations = [self._equation(row['equationId']).equation for row in self.algebraic_rows]
            for row, equation in zip(self.algebraic_rows, equations):
                self._dim(equation.lhs-equation.rhs)
                if equation.has(sp.Derivative):
                    raise LoweringError('dae_implicit_unsupported' if self.is_dae else 'unsupported_algebraic_derivative', 'An algebraic block cannot contain derivatives. IDA is a future option for fully implicit systems.', row['equationId'])
            residuals = [self._expand(e.lhs-e.rhs, self.runtime_replacements) for e in equations]
            try:
                from .reaction_block import ReactionBlock
                block_type = ReactionBlock if self.model['motores'].get('equilibriumReactions') else NonlinearBlock
                self.algebraic_block = (block_type(self, residuals) if self.nonlinear else
                                        ConstantAffineBlock(residuals, self.algebraic_quantities, self.parameter_values))
            except (AffineBlockError, NonlinearError) as error:
                diagnostic = LoweringError(error.code, str(error), self.algebraic_rows[0]['equationId'])
                if isinstance(error, NonlinearError):
                    diagnostic.diagnostics[0].update(error.diagnostic)
                diagnostic.diagnostics[0].update(path='motores.derivedExecution.algebraic',
                    equationIds=[row['equationId'] for row in self.algebraic_rows])
                raise diagnostic from error
            if not self.nonlinear:
                self.replacements.update(self.algebraic_block.reconstruction)
                self.guards.append((sp.Ne(self.algebraic_block.matrix.det(), 0, evaluate=False), self.algebraic_rows[0]['equationId']))
        if self.is_dae:
            from .dae import IndexOne
            try:
                self.dae = IndexOne(self)
            except NonlinearError as error:
                failure = LoweringError(error.code, str(error))
                if getattr(error, 'dependent', None):
                    from .constraint_diagnostics import annotate
                    rows, columns = error.dependent
                    annotate(failure.diagnostics[0], str(error) + ' The selected rows are dependent and leave quantities undetermined.',
                             [self.algebraic_rows[i]['equationId'] for i in rows], [self.algebraic_rows[i]['quantityId'] for i in columns],
                             [self.algebraic_quantities[i] for i in columns])
                raise failure from error
        self.rates = {}
        self.runtime_rates = []
        for row, q in zip(self.selection['states'], self.states):
            equation = self._equation(row['equationId']).equation
            derivative = sp.Derivative(q, self.time, evaluate=False)
            if self.is_dae:
                from .dae import FUTURE, cancel_rates, retained_rates
                residual = cancel_rates(self._expand(equation.lhs-equation.rhs, self.runtime_replacements).doit(), derivative)
                if residual.atoms(sp.Derivative) != {derivative}:
                    raise LoweringError('dae_implicit_unsupported', (self.model['motores'].get('equilibriumReactions') and retained_rates(residual, derivative, self.algebraic_quantities)) or 'Select semi-explicit first-order differential rows. '+FUTURE, row['equationId'])
                coefficient = sp.diff(residual, derivative)
                bound = si_magnitude(coefficient).subs(self.parameter_values)
                if coefficient.has(derivative) or bound.is_number is not True or bound == 0:
                    raise LoweringError('dae_implicit_unsupported', 'Only a nonzero constant scalar derivative coefficient is admitted. '+FUTURE, row['equationId'])
            if self.algebraic_block is not None:
                runtime_equation = sp.Eq(self._expand(equation.lhs, self.runtime_replacements).doit(),
                                         self._expand(equation.rhs, self.runtime_replacements).doit(), evaluate=False)
                if self.is_dae:
                    runtime_equation = cancel_rates(runtime_equation, derivative)
                if runtime_equation.atoms(sp.Derivative) != {derivative}:
                    raise LoweringError('unsupported_rate', 'Affine-block RHS rows must isolate one first derivative without differentiating algebraic unknowns.', row['equationId'])
                rate, guards = solve_unique(runtime_equation, derivative, self.graph.names)
                self.runtime_rates.append(rate)
                self.guards.extend((guard, row['equationId']) for guard in guards)
            # Apply the selected algebraic reconstructions and product rule
            # before isolating a regular, first-order scalar rate. This admits
            # density-volume balances without inserting a replacement law.
            rate, guards = self._explicit_rate(equation, derivative, row['equationId'])
            self.rates[derivative] = rate
            self.guards.extend((guard, row['equationId']) for guard in guards)
        for q in self.time_input_quantities:
            # Demo 0.3 C2: held constant between actions; it jumps only at a
            # restart, so its rate is exactly zero in the integrated system.
            self.rates[sp.Derivative(q, self.time)] = sp.S.Zero
            if self.algebraic_block is not None:
                # C2-R1: the block RHS is indexed like self.states, so each
                # pseudo-state carries its zero rate there too.
                self.runtime_rates.append(sp.S.Zero)
        self.reconstructed =[(row, self._expand(self._quantity(row['quantityId']))) for row in self.selection['reconstructions']]
        if self.model['motores'].get('equilibriumReactions'):
            # A reaction rate solved from the balance of its extent species holds the time derivative of an algebraic
            # extent. It enters the operation checks; it has no runtime value, so it is reported and not published.
            self.implied_rates = [row for row, e in self.reconstructed if any(d.args[0].has(*self.algebraic_quantities) for d in e.atoms(sp.Derivative))]
            self.reconstructed = [(row, e) for row, e in self.reconstructed if row not in self.implied_rates]
        for closure in self.closures:
            closure.bind_inputs(self.algebraic_quantities if self.thermal_reaction else ())
        self._initial_conditions()
        self.proof_conditions = []
        self._inactive_branches()
        bound_coordinates ={p.args[1] for node in self.graph.nodes.values() for p in node.predicates if isinstance(p, HoldsOnInterval) and p.args[1] != self.time}
        self.bound_coordinates = bound_coordinates
        self._collect_conditions()
        if self.nonlinear:
            self.algebraic_block.set_conditions(self.margins)
        self._check_operations()
        self.checks = self._conservation_checks()
        self.lowered = self._lower_model()
        from core.adimensionalizacion.dimensional import analizar_modelo
        analysis = analizar_modelo(self.lowered['matematico'])
        if analysis['estado'] != 'compatible':
            raise LoweringError('incompatible_lowering', 'The lowered AST does not preserve the declared equation dimensions: ' + str(analysis))
        try:
            if self.closures:
                from .derived_closure import ClosureRuntime, ReactionClosureRuntime
                self.numeric = ReactionClosureRuntime(self) if self.thermal_reaction else ClosureRuntime(self)
            else:
                self.numeric = NonlinearRuntime(self) if self.nonlinear else SistemaExplicito(self.lowered)
        except NoSoportado as error:
            self._name_initial_violation(error)
            raise
        if self.algebraic_block is not None and not self.nonlinear:
            evaluator = copy.copy(self.numeric)
            evaluator.indice = {**self.numeric.indice, **{self.ids[q]: len(self.numeric.campos)+i for i, q in enumerate(self.algebraic_quantities)}}
            self.algebraic_forcing = [self.numeric._compilar(self._ast(e), 'affine block forcing') for e in self.algebraic_block.forcing]
            self.algebraic_rates = [evaluator._compilar(self._ast(e), 'affine block RHS') for e in self.runtime_rates]
        self.scaled = None
        if 'scaling' in self.selection:
            self._select_scaling()
        self.size = len(self.states)
        self.state_ids = [row['quantityId'] for row in self.state_rows]
        self.initial_state = self.numeric.inicial()
        self.tf = self.numeric.tf
        self.method = self.numeric.metodo
        self.runtime_guards = [(self.numeric._compilar(self._ast(expression), 'derived validity'), strict, key, label)
                               for expression, strict, key, label in self.margins]
        self._physical_admission()
        self._validate_initial()
        self._closure_admission()
        self._regime_admission()
        self.configure_jacobian()
        self.report = self._report()
        if self.dae:
            self.validate_accepted = self._validate_dae_accepted

    def _reconstruction(self, equation, q):
        return solve_unique(equation, q, self.graph.names)

    def _explicit_rate(self, equation, derivative, key):
        """The selected row solved for its first time derivative, with the conditions of that inversion."""
        expanded = sp.Eq(self._expand(equation.lhs).doit(), self._expand(equation.rhs).doit(), evaluate=False)
        if self.is_dae:
            from .dae import cancel_rates
            expanded = cancel_rates(expanded, derivative)
        if expanded.atoms(sp.Derivative) != {derivative}:
            raise LoweringError('unsupported_rate', 'The selected row must determine one first time derivative; coupled derivative constraints need another lowering.', key)
        if expanded.lhs == derivative:
            return expanded.rhs, ()
        try:
            residual = expanded.lhs-expanded.rhs
            if sp.Poly(residual, derivative).degree() != 1:
                raise ValueError('The selected rate is not linear in its first derivative.')
            return solve_unique(expanded, derivative, self.graph.names)
        except (ValueError, sp.PolynomialError) as error:
            raise LoweringError('unsupported_rate', str(error), key) from error

    def configure_jacobian(self, requested='auto'):
        """Assemble the lowered explicit RHS incidence, including budget rows."""
        if self.nonlinear or self.scaled is not None:
            return  # Nested algebraic/scaled adapters retain their existing Jacobian path.
        from core.solvers.sparse_blocks import ExpressionJacobian
        variables = [*self.states, *[sp.Dummy('budget_'+str(i)) for i in range(len(self.checks))]]
        expressions = [si_magnitude(e).subs(self.parameter_values) for e in
                       [*self.rates.values(), *(rate for _, _, rate, _ in self.checks)]]
        blocks = []
        for closure in self.closures:
            columns = {i for i, q in enumerate(self.states) if any(e.has(q) for e in closure.input_expressions)}
            blocks.append((closure.outputs, columns, lambda t, y, closure=closure: closure.evaluate(t, y)[0]))
        scales = np.maximum(np.abs(self.initial_state), np.asarray(self.numeric.atol))
        self.block_jacobian = ExpressionJacobian(expressions, variables, self.time, scales, blocks, requested)
        self.linear_policy = self.block_jacobian.policy
        # Preserve the dense finite-difference default for small existing systems.
        self.jacobian = self.block_jacobian if self.linear_policy['selected'] == 'sparse' else None

    def _time_inputs(self, equilibrium):
        """Demo 0.3 C2: declared time inputs become zero-rate pseudo-states.

        A time input is a quantity of the Model that depends on time only (a
        set point r(t), a feed rate F(t)); Solve holds it constant between
        actions. It is appended after the selected states, so the selected
        rows keep their order and a selection without the key is unchanged.
        The value reaches every compiled function through the state vector.
        """
        self.state_rows = list(self.selection['states'])
        self.time_input_quantities = []
        inputs = self.selection.get('timeInputs', {})
        if not inputs:
            return
        if self.selection.get('scaling'):
            raise LoweringError('time_input_scaling', 'Declared time inputs are lowered in the identity formulation; a scaled formulation is not supported.', 'motores.derivedExecution.timeInputs')
        specified = set()
        for volume in equilibrium:
            for name in ('P', 'V'):
                specified.add(sp.Function(name + '__' + volume['id'])(self.time))
        for qid, data_id in inputs.items():
            q = self._quantity(qid)
            path = 'motores.derivedExecution.timeInputs.' + qid
            if isinstance(q, sp.Symbol):
                error = LoweringError('time_input_constant', 'A declared constant symbol cannot be a time input; the deduction assumed it constant. Declare a quantity that depends on time.')
                error.diagnostics[0]['path'] = path; raise error
            if not isinstance(q, sp.core.function.AppliedUndef) or q.args != (self.time,):
                error = LoweringError('time_input_unsupported', 'A time input must depend only on the selected time coordinate: ' + qid)
                error.diagnostics[0]['path'] = path; raise error
            if q in specified:
                error = LoweringError('time_input_closure', 'The pressure or volume of a package-closure volume is its closure specification datum; a time input on it is not supported.')
                error.diagnostics[0]['path'] = path; raise error
            if q in self.states or q in self.parameter_symbols:
                error = LoweringError('time_input_competing', 'A time input cannot also be a state or a datum: ' + qid)
                error.diagnostics[0]['path'] = path; raise error
            self.states.append(q); self.ids[q] = qid; self.time_input_quantities.append(q)
            self.state_rows.append({'quantityId': qid, 'equationId': 'timeInput.' + qid})

    def _time_dependent(self, expression):
        return expression.has(self.time)

    def _recorded_operations(self, kind):
        for index, operation in enumerate(self.replayed.definition['operations'][:self.replayed.definition['cursor']], 1):
            if operation['kind'] == kind:
                yield 'operation.' + str(index), operation

    def _bind_recorded_zeros(self):
        """Demo 0.3 C1 (DR-3): a recorded zero on a declared symbol binds it.

        `apply_zero` on a symbol declared in this history (for example the
        derivative time of a PID law reduced to PI) is a recorded assumption,
        so the symbol lowers as exactly zero. A datum for it must be absent or
        zero; a nonzero datum contradicts the recorded deduction.
        """
        self.zero_bindings = []
        declared = set(self.replayed.introduced.values())
        for key, operation in self._recorded_operations('apply_zero'):
            q = self.quantities.get(operation['symbol'])
            if not isinstance(q, sp.Symbol) or q not in declared:
                continue
            if q in self.parameter_symbols:
                value = self.parameter_values[self.parameter_symbols[q]]
                if value != 0:
                    raise LoweringError('zero_datum_conflict', 'A nonzero datum contradicts the recorded zero of ' + str(q) + '; remove the datum or undo the zero.', key)
            self.replacements[q] = sp.S.Zero
            self.zero_bindings.append({'equationId': key, 'quantity': str(q)})

    def _inactive_branches(self):
        """Demo 0.3 C1 (DR-3, CR-1): declared rates and premises left out of the run.

        A declared rate whose quantity is not a selected state and occurs in no
        lowered expression is an inactive branch (for example the derivative
        filter of a PID reduced to PI). Rows and premises that involve only such
        quantities, or declared symbols bound to no datum and absent from the
        lowered expressions, are excluded from numerical enforcement and listed
        in the compilation report. A declared rate whose quantity does occur
        must be selected as a state.
        """
        expressions = [*self.rates.values(), *(e for _, e in self.reconstructed), *self.runtime_rates]
        expressions += [self._expand(self._equation(row['equationId']).equation.lhs - self._equation(row['equationId']).equation.rhs, self.runtime_replacements)
                        for row in self.algebraic_rows]
        if self.algebraic_block is not None and hasattr(self.algebraic_block, 'forcing'):
            expressions += list(self.algebraic_block.forcing)
        for closure in self.closures:
            expressions += list(getattr(closure, 'input_expressions', ()))
        lowered = set()
        for expression in expressions:
            expression = self._expand(expression)
            lowered.update(expression.atoms(sp.Symbol, sp.core.function.AppliedUndef))
        self.inactive = []
        inactive = set()
        for key, operation in self._recorded_operations('declare_rate'):
            q = self.graph.nodes[key].equation.lhs.expr
            if q in self.states:
                continue
            if q in lowered:
                raise LoweringError('unselected_rate', 'A declared rate quantity occurs in the lowered model; select its rate row as a state: ' + str(q), key)
            inactive.add(q)
            self.inactive.append({'equationId': key, 'kind': 'inactive_rate', 'latex': math_latex(self.graph.nodes[key].equation, self.graph.names)})
        bound = set(self.parameter_symbols) | set(self.replacements)
        inactive.update(q for q in self.replayed.introduced.values()
                        if isinstance(q, sp.Symbol) and q not in bound and q not in lowered)
        self.inactive_quantities = inactive

    def _inactive(self, expression):
        quantities = getattr(self, 'inactive_quantities', set())
        return bool(quantities) and bool(self._expand(expression).atoms(sp.Symbol, sp.core.function.AppliedUndef) & quantities)

    def _normalize(self, expression):
        expression = self._expand(expression).doit()
        for _ in range(len(self.rates) + 2):
            current = self._expand(expression.xreplace(self.rates)).doit()
            if current == expression:
                value = sp.cancel(current)
                if self.nonlinear and self.algebraic_block.is_consequence(value):
                    return sp.S.Zero
                return value
            expression = current
        raise LoweringError('unsupported_derivative', 'A derivative cannot be lowered to the selected explicit states.')

    def _dim(self, expression):
        # SI-bound parameters still carry their original dimensions in
        # reconstructed inventories (for example sum_i M_i*n_i).
        declared = dict(self.replayed.units)
        for quantity, parameter in getattr(self, 'parameter_symbols', {}).items():
            unit = _known_unit(quantity, self.replayed.units)
            if unit is not None:declared[parameter] = unit
        return dimension(expression, declared, _known_unit) or {}

    def _current_reverse_rates(self):
        """Block a run whose reverse data no longer follow from the recorded equilibrium derivation."""
        record = self.model['motores'].get('reverseRates')
        if not record:
            return
        from core.balances.reverse_rate_equations import ReverseRateError
        from core.modelo.reverse_rates import require_charge, require_current
        for owner in record['volumes']:
            pressure = next((self.selection['parameters'].get(qid) for qid, q in self.quantities.items()
                             if q == sp.Function('P__'+owner)(self.time)), None)
            try:
                require_current(self.model, owner, pressure)
                if 'initialValues' not in self.selection:  # steady selection
                    require_charge(self.model, owner, None)
            except ReverseRateError as error:
                raise LoweringError(error.code, str(error)) from error

    def _reverse_rate_charge(self, initial):
        """The derived reverse data belong to one charge: compare the amounts this run starts from."""
        from core.balances.reverse_rate_equations import ReverseRateError
        from core.modelo.reverse_rates import require_charge
        components = {v['id']: v['componenteIds'] for v in self.model['volumenes']}
        for owner in (self.model['motores'].get('reverseRates') or {}).get('volumes', {}):
            values = {str(c): si_magnitude(self._expand(sp.Function(f'amount_{c}__{owner}')(self.time))).xreplace(initial) for c in components[owner]}
            try:
                require_charge(self.model, owner, {c: value for c, value in values.items() if value.is_number is True})
            except ReverseRateError as error:
                raise LoweringError(error.code, str(error)) from error

    def _kinetic_declarations(self):
        """Lower declared roots only after recorded source substitutions.

        This is an explicit constitutive evaluator, not another balance/RHS.
        Source identities must occur in the selected conservation ancestry.
        """
        DerivedSystem._current_reverse_rates(self)
        config = self.model['motores'].get('kineticReactions')
        if not config:
            return
        if (self.selection['version'] not in (1, 5) or self.selection.get('scaling')
                or self.selection.get('algebraic')):
            raise LoweringError('kinetic_formulation_unsupported', 'Kinetic declarations require the identity explicit selection or its zero-accumulation specialization.')
        from core.balances.reaction_equations import declarations
        used = set()
        def visit(key):
            if key in used:return
            used.add(key)
            for parent in self.graph.nodes[key].inputs:visit(parent)
        for row in self.selection['states']:visit(row['equationId'])
        for volume in self.model['volumenes']:
            owner = volume['id']
            if owner not in config['volumes']:continue
            state = volume['supuestos']['materia']
            if state.get('vista') != 'cantidad' or bool(state.get('fija')) != (config['version'] == 1):
                raise LoweringError('kinetic_geometry_unsupported', 'Kinetic version 1 requires fixed-volume total balances; version 2 requires the recorded dynamic control volume.')
            graph, _, bindings, source_ids = declarations(self.model, owner)
            if any(key not in used for key in source_ids):
                raise LoweringError('kinetic_source_not_deduced', 'Apply every stoichiometric generation/consumption definition to its component law through recorded substitutions; zero-source and no-reaction flags cannot bypass this deduction.')
            for quantity, data in bindings.items():
                qid = next(key for key, q in self.quantities.items() if q == quantity)
                if self.selection['parameters'].get(qid) != data:
                    raise LoweringError('kinetic_binding_mismatch', 'Bind the declared kinetic quantity to its configured datum: '+data)
            mechanism = 'reaction.'+owner+'.saturation.'
            for key, node in graph.nodes.items():
                # The recorded mechanism of a saturation factor is a chain of steps, not a set of closures: its
                # intermediate rows repeat the same left-hand sides (the complex, the rate) on purpose, and its
                # result is the kinetic row below, which this check still reads. Only `record` writes under this
                # reserved prefix, and the deduction tests check the chain itself (review of 2056f3a4, B3).
                if key.startswith(mechanism):
                    continue
                target = node.equation.lhs
                if target in self.parameter_symbols or target in self.states or target in self.algebraic_quantities:
                    # Component amounts are states; source/rate definitions
                    # must not be replaced by independent numerical data.
                    if not key.startswith('reaction.'+owner+'.amount.'):
                        raise LoweringError('kinetic_competing_binding', 'A kinetic source/closure cannot be an independent state or datum.', key)
                    continue
                if target in self.replacements:
                    if sp.simplify(self.replacements[target]-node.equation.rhs) != 0:
                        raise LoweringError('kinetic_competing_closure', 'A second relation competes with the declared kinetic definition.', key)
                else:self.replacements[target] = node.equation.rhs

    def _initial_conditions(self):
        feeds = self._feed_temperatures()
        self.feed_initialization = []
        if self.is_dae and self.thermal_reaction:
            # The amounts at t0 are n_ref + N xi(0), and xi(0) depends on T(0):
            # a temperature datum would be the coupled equilibrium temperature,
            # not a feed state. Require the conserved energy inventory, given as a
            # datum or deduced from the declared feed temperature (F5 item 3).
            for closure in self.closures:
                energy_id = next((qid for qid, q in self.quantities.items() if q == closure.energy), None)
                if closure.owner not in feeds and energy_id not in self.selection['initialValues']:
                    from .reaction_extent import reject
                    reject('reaction_initial_energy_required', 'A thermally coupled equilibrium volume is initialized by its energy inventory '
                           + str(closure.energy) + ' (a datum, or the feed temperature of the unreacted inventory in feedTemperatures); a datum of the closure temperature is not admitted.',
                           'motores.derivedExecution.initialValues')
        if self.is_dae:
            deduced = {self.ids[closure.energy] for closure in self.closures if closure.owner in feeds and closure.energy in self.states}
            missing = {r['quantityId'] for r in self.selection['states']} - set(self.selection['initialValues']) - deduced
            if missing:
                raise LoweringError('dae_initial_states_required', 'Provide each differential state at t0; free-state initialization is deferred. Missing: '+', '.join(sorted(missing)))
        initial = {self._quantity(qid): self._datum(data, self._dim(self._quantity(qid)))
                   for qid, data in self.selection['initialValues'].items()}
        initial.update(self.parameter_values)
        initial.update({q: self._datum(self.selection['timeInputs'][self.ids[q]], self._dim(q)) for q in self.time_input_quantities})
        initial.update({q: initial[p] for q, p in self.parameter_symbols.items()})
        pending = [q for q in self.states if q not in initial]
        # Chain the selected initial relations through intermediate quantities
        # (for example H = U + P V with U(m, T) and V(m)): each pass solves every
        # relation left with exactly one undetermined time-dependent quantity.
        relations = [(key, self._equation(key).equation.xreplace(self.parameter_symbols)) for key in self.selection['initialEquations']]
        progress = True
        while pending and progress:
            progress = False
            for key, relation in relations:
                equation = relation.xreplace(initial)
                unknowns = [a for a in equation.atoms(sp.core.function.AppliedUndef) if a.args == (self.time,)]
                if len(unknowns) != 1:
                    continue
                q = unknowns[0]
                value, guards = solve_unique(equation, q, self.graph.names)
                value = si_magnitude(value).subs(initial)
                if value.is_number is True and value.is_real is True and value.is_finite is True:
                    if any(sp.simplify(si_magnitude(p).subs({**initial, q: value})) is sp.S.false for p in guards):
                        raise LoweringError('invalid_initialization', 'Initialization violates an algebraic inversion condition.', key)
                    initial[q] = value; progress = True
                    if q in pending:
                        pending.remove(q)
        for closure in self.closures:
            if closure.owner in feeds:
                self._feed_initialization(closure, feeds[closure.owner], initial, pending)
        if pending and self.closures:
            self._closure_initialization(initial, pending)
        if pending:
            raise LoweringError('missing_initialization', 'Initial data and selected algebraic identities do not determine: ' + ', '.join(map(str, pending)))
        for q in self.replacements:
            if q not in initial:
                value = si_magnitude(self._expand(q)).xreplace(initial)
                if value.is_number is True:
                    initial[q] = value
        initial[self.time] = sp.S.Zero
        if self.dae:
            self.dae.state_domain(0., [float(initial[q]) for q in self.states], 'initialization')
        if self.nonlinear:
            try:
                z, _ = self.algebraic_block.evaluate(0., [float(initial[q]) for q in self.states], 'initialization')
            except NonlinearError as error:
                failure = LoweringError(error.code, str(error))
                failure.diagnostics = error.diagnostics
                raise failure from error
            self.initial_algebraic = dict(zip(self.algebraic_quantities, map(sp.Float, z)))
            for q, solved in self.initial_algebraic.items():
                if q in initial and not math.isclose(float(initial[q]), float(solved), rel_tol=self.selection['nonlinear']['residualTolerance'], abs_tol=self.selection['nonlinear']['stepTolerance']):
                    raise LoweringError('invalid_initialization', 'Fixed algebraic initial data contradict the solved constraints: '+str(q))
                initial[q] = solved
        for key in self.selection['initialEquations']:
            equation = self._equation(key).equation
            residual = si_magnitude((equation.lhs-equation.rhs).xreplace(self.parameter_symbols)).xreplace(initial)
            if residual.is_number is not True or abs(float(residual)) > 1e-9:
                raise LoweringError('invalid_initialization', 'The selected initial relation is inconsistent or underdetermined.', key)
        self.initial_values = {q: initial[q] for q in self.states}
        self.initial_closure = {}
        for closure in self.closures:
            self.initial_closure.update(closure.initial_outputs(initial))
        for qid, data in self.selection['initialValues'].items():
            q = self._quantity(qid)
            if q in self.closure_quantities:
                continue  # Reproduced by the package closure in _closure_admission.
            value = si_magnitude(self._expand(q)).xreplace(initial)
            expected = self._datum(data, self._dim(q))
            if value.is_number is not True or not math.isclose(float(value), float(expected), rel_tol=1e-10, abs_tol=1e-10):
                raise LoweringError('invalid_initialization', 'Initial reconstruction disagrees with its numerical datum: ' + qid)
        self._reverse_rate_charge(initial)

    def _collect_conditions(self):
        self.margins = []
        self.premises = {}
        selected_keys = {r['equationId'] for r in [*self.selection['states'], *self.selection['reconstructions'], *self.selection['checks'], *self.algebraic_rows]}
        selected_keys.update(key for key in self.graph.nodes if key.startswith('operation.'))
        predicates = [(p, key) for key in sorted(selected_keys) for p in self.graph.predicates_for(key)] + self.guards
        predicates += [(premise.expression, key) for key, premise in self.graph.domains.items()]
        seen = set()
        graph_equalities = {sp.srepr(node.equation): key for key, node in self.graph.nodes.items()}
        physical_predicates = {p: key for key, node in self.graph.nodes.items() if not key.startswith('operation.') for p in node.predicates}
        for predicate, key in predicates:
            if predicate in seen or predicate is sp.S.true:
                continue
            seen.add(predicate)
            # A premise on an eliminated virtual coordinate (for example the
            # nonzero virtual extent of an equilibrium constraint) is discharged
            # by the elimination and recorded as a proof condition. The
            # coordinate is declared, unbound and absent from the lowered
            # expressions, so it must be classified before the CR-1 rule below,
            # which would otherwise list it as an inactive premise.
            virtual_source = (self.algebraic_block.virtual_condition(predicate)
                              if self.nonlinear and hasattr(self.algebraic_block,'virtual_condition') else None)
            if virtual_source is not None:
                self.proof_conditions.append({'equationId': key, 'sourceEquationId': virtual_source,
                    'kind': 'eliminated_coordinate_premise', 'latex': math_latex(predicate, self.graph.names)})
                continue
            if not isinstance(predicate, HoldsOnInterval) and self._inactive(predicate):
                # CR-1: a premise of an inactive or reduced-away row concerns
                # quantities that take no part in this run; listed, not enforced.
                self.inactive.append({'equationId': key, 'kind': 'inactive_premise', 'latex': math_latex(predicate, self.graph.names)})
                continue
            if isinstance(predicate, HoldsOnInterval):
                equation, coordinate = predicate.args
                source = graph_equalities.get(sp.srepr(equation))
                if source is None:
                    raise LoweringError('unsupported_identity_premise', 'An interval identity has no replayed source equation.', key)
                self.proof_conditions.append({'equationId': key, 'sourceEquationId': source,
                    'kind': 'state_identity' if isinstance(predicate, HoldsForState) else 'interval_identity', 'latex': math_latex(predicate, self.graph.names)})
                continue
            value = si_magnitude(self._expand(predicate))
            # Local-coordinate premises belong to the already replayed physical
            # reduction. They remain explicit conditional proof obligations;
            # they are not new numerical states or a claimed spatial solver.
            spatial_fields = [f for f in value.atoms(sp.core.function.AppliedUndef) if f.args != (self.time,)]
            if value.free_symbols & self.bound_coordinates or spatial_fields:
                if predicate not in physical_predicates:
                    raise LoweringError('unsupported_spatial_condition', 'A newly recorded condition on an unretained spatial field/coordinate has no numerical lowering.', key)
                self.proof_conditions.append({'equationId': key, 'sourceEquationId': physical_predicates[predicate],
                    'kind': 'eliminated_coordinate_premise', 'latex': math_latex(predicate, self.graph.names)})
                continue
            first_margin = len(self.margins)
            self._predicate_margin(value, key)
            # Evaluate expanded expressions, but name the recorded physical
            # condition rather than its substituted internal datum symbols.
            for index in range(first_margin, len(self.margins)):
                expression, strict, source, _ = self.margins[index]
                self.margins[index] = (expression, strict, source, math_latex(predicate, self.graph.names))
            self.premises.update(zip(range(first_margin, len(self.margins)), self._premise_bounds(predicate)))
        for volume in self.model['volumenes']:
            closure = volume['termodinamica']
            if closure.get('supuesto') != 'u_lineal' or not volume['balances']['energia']:
                continue
            parameters = closure.get('parametros', {})
            if not all(key in parameters for key in ('cId', 'uRefId', 'TRefId', 'TMinId', 'TMaxId')):
                raise LoweringError('missing_closure_data', 'The declared caloric closure needs its numerical coefficient, references and validity interval.')
            owner = volume['id']
            temperatures = [(row, expression) for row, expression in self.reconstructed if self.replayed.owners[row['equationId']] == owner and self._dim(self._quantity(row['quantityId'])) == {'Theta': 1}]
            if self.is_dae:
                temperatures.extend((row, q) for row, q in zip(self.algebraic_rows, self.algebraic_quantities)
                                    if row['equationId'] == 'thermodynamics.'+owner+'.caloric-inventory'
                                    and self._dim(q) == {'Theta': 1})
            if len(temperatures) != 1:
                raise LoweringError('missing_caloric_reconstruction', 'Select the temperature reconstruction of the declared caloric inventory.')
            row, expression = temperatures[0]
            lower = self._datum(parameters['TMinId'], {'Theta': 1})
            upper = self._datum(parameters['TMaxId'], {'Theta': 1})
            if lower >= upper:
                raise LoweringError('invalid_caloric_interval', 'The declared caloric validity interval is empty or reversed.')
            q = self._quantity(row['quantityId'])
            self.premises.update({len(self.margins): (q, q, lower, False, False, 1), len(self.margins)+1: (q, q, upper, True, False, 1)})
            self.margins.extend([(expression-lower, False, row['equationId'], 'Declared caloric lower temperature'),
                                 (upper-expression, False, row['equationId'], 'Declared caloric upper temperature')])
        hydraulic = self.model['motores'].get('hydraulicNetwork')
        if hydraulic:
            for storage in hydraulic['storages']:
                for q, row in zip(self.states, self.selection['states']):
                    if self.replayed.owners[row['equationId']] == storage['volumeId'] and self._dim(q) == {'M': 1}:
                        self.margins.append((q, False, row['equationId'], 'Nonnegative material inventory'))

    def _premise_bounds(self, predicate):
        """(quantity, expression with its dimension, bound, is upper bound, depletion, margin per SI unit of the quantity) of each margin of a recorded premise, in margin order.

        Depletion is an amount, a mass or their concentration reaching a zero lower bound or an excluded zero: the
        material runs out. Every other bound is a limit of the recorded premise. The fourth entry is None for an excluded value."""
        # A constant-density inventory is integrated as a volume: its zero is also depletion.
        matter_states = {q for q, state in zip(self.states, self.selection['states'])
                         if self.graph.nodes[state['equationId']].family == 'matter'}
        def row(original, bound, upper):
            # Recorded domains compare a pure number (quantity over its unit); name the quantity itself, in SI.
            factor, quantity = si_magnitude(original).as_coeff_Mul()
            if factor.is_positive and quantity != 1:
                bound = si_magnitude(bound)/factor
            else:
                quantity, bound, factor = factor*quantity, si_magnitude(bound), 1
            measured = quantity if quantity.is_Symbol or quantity.is_Function else original
            # A difference of two amounts can vanish without running out of either.
            total = all(term.as_coeff_Mul()[0].is_positive for term in sp.Add.make_args(quantity))
            # The dimension only says whether reaching this bound is depletion of material. It is read from the
            # recorded quantities, so a premise whose dimensions do not agree is a real error and still refuses
            # the lowering: `SteadySystem._denominators` keeps every guard written in those quantities instead of
            # in the numbers the selected data put in their place.
            dimension = self._dim(measured) if bound == 0 and upper is not True and total else {}
            material = ({k: v for k, v in dimension.items() if (k, v) != ('L', -3)} in ({'M': 1}, {'N': 1})
                        or bool(dimension) and quantity in matter_states)
            return (quantity, measured, bound, upper, material, factor)
        if isinstance(predicate, sp.Contains) and isinstance(predicate.args[1], sp.Interval):
            q, allowed = predicate.args
            return [row(q, bound, upper) for bound, upper in ((allowed.start, False), (allowed.end, True)) if bound.is_finite]
        if isinstance(predicate, sp.Unequality):
            return [row(predicate.lhs, predicate.rhs, None)]
        if isinstance(predicate, (sp.GreaterThan, sp.StrictGreaterThan, sp.LessThan, sp.StrictLessThan)):
            low = isinstance(predicate, (sp.GreaterThan, sp.StrictGreaterThan))
            # `0 < q` bounds q from below, like `q > 0`.
            return [row(predicate.rhs, predicate.lhs, low) if predicate.lhs.is_number else row(predicate.lhs, predicate.rhs, not low)]
        return []

    def _name_initial_violation(self, error):
        """Add the violated condition and its equation to an initial-domain rejection; its code is unchanged."""
        [row, *_] = getattr(error, 'diagnostics', None) or [{}]
        if row.get('code') != 'INITIALIZATION_OUT_OF_DOMAIN':
            return
        values = {**self.parameter_values, **self.initial_values, **getattr(self, 'initial_algebraic', {}),
                  **getattr(self, 'initial_closure', {}), self.time: sp.S.Zero}
        for expression, _, key, condition in self.margins:
            margin = expression.xreplace(values)
            if margin.is_number and margin.is_negative:
                row.update(message=row['message'] + ' Violated condition: ' + condition + ' (equation ' + key + ').', equationId=key)
                error.args = (row['message'],)
                return

    def domain_stop(self, index, t, owner=''):
        """Name the recorded premise of margin `index`; None when it is depletion or not a recorded premise."""
        quantity, measured, bound, upper, depletion, _ = self.premises.get(index, (*[None]*4, True, 1))
        if depletion:
            return None
        _, strict, key, condition = self.margins[index]
        side = 'excluded' if upper is None else 'upper' if upper else 'lower'
        name, unit, value = math_latex(quantity, self.graph.names), self._unit(measured), bound
        limit = f'{float(value):.12g} {unit}' if value.is_number else math_latex(bound, self.graph.names)
        if side == 'excluded':
            limit = 'value ' + limit
        else:
            limit = 'bound ' + limit
        stop = Detencion('derived_validity', f'{owner}Recorded domain limit reached at t = {t:.12g} s: {condition} (equation {key}). '
                         f'{name} is at its {side} {limit}; the run stops there.')
        stop.premise = {'equationId': key, 'condition': condition, 'quantity': name, 'side': side, 'strict': strict, 'unit': unit,
                        **({'boundSI': float(value)} if value.is_number else {})}
        return stop

    def _predicate_margin(self, predicate, key):
        if predicate is sp.S.true:
            return
        if predicate is sp.S.false:
            raise LoweringError('contradictory_condition', 'A selected validity condition is false.', key)
        if isinstance(predicate, sp.Contains):
            q, allowed = predicate.args
            if allowed == sp.S.Reals:
                return  # Every compiled arithmetic evaluator is real and finite.
            if isinstance(allowed, sp.Interval):
                if allowed.start != -sp.oo:
                    self.margins.append((q-allowed.start, bool(allowed.left_open), key, math_latex(predicate)))
                if allowed.end != sp.oo:
                    self.margins.append((allowed.end-q, bool(allowed.right_open), key, math_latex(predicate)))
                return
            if allowed == sp.FiniteSet(0):
                if self._normalize(q) == 0:
                    return
                raise LoweringError('unsupported_constraint', 'A zero-domain constraint is not an explicit reconstruction.', key)
            raise LoweringError('unsupported_condition', 'This domain needs unsupported numerical enforcement.', key)
        if isinstance(predicate, (sp.GreaterThan, sp.StrictGreaterThan, sp.LessThan, sp.StrictLessThan, sp.Unequality)):
            delta = predicate.lhs-predicate.rhs
            if isinstance(predicate, sp.Unequality):
                # A continuous nonzero expression stays in the connected sign
                # branch selected by its initial data. A signed margin makes
                # a crossing visible to the existing nonnegative-domain stop;
                # abs(expression) would hide a jump across the excluded zero.
                initial = delta.xreplace({**self.parameter_values, **self.initial_values, **getattr(self, 'initial_algebraic', {}),
                                          **getattr(self, 'initial_closure', {}), self.time: sp.S.Zero})
                if initial.is_number is not True or initial.is_real is not True or initial.is_finite is not True:
                    raise LoweringError('unsupported_condition', 'The nonzero condition needs a finite initial sign.', key)
                if initial == 0:
                    raise LoweringError('invalid_initial_domain', 'Initial data violate a nonzero condition.', key)
                delta = delta if initial > 0 else -delta
                strict = True
            else:
                if isinstance(predicate, (sp.LessThan, sp.StrictLessThan)):
                    delta = -delta
                strict = isinstance(predicate, (sp.StrictGreaterThan, sp.StrictLessThan))
            self.margins.append((delta, strict, key, math_latex(predicate)))
            return
        if isinstance(predicate, sp.Equality) and self._normalize(predicate.lhs-predicate.rhs) == 0:
            return
        raise LoweringError('unsupported_condition', 'The selected predicate cannot be compiled by this explicit runtime.', key)

    def _data_agree(self, left, tolerance=1e-12, *, expected=sp.S.Zero):
        """Whether the bound data make `left` equal `expected`; None while a quantity of the run remains.

        A small enough relative change of each datum must make the two equal (`data_agreement`): the size of the two
        sides is not used, so writing the relation differently rarely changes the verdict (limits in that module).
        """
        return data_agree(si_magnitude(left), si_magnitude(sp.sympify(expected)), self.parameter_values, tolerance)

    def _recorded_agree(self, equation, residual):
        """The same for a recorded equation, whose normalized residual decides when its sides keep a quantity of the run."""
        sides = []
        for side in equation.args:
            side = self._expand(side).doit()
            for _ in range(len(self.rates) + 2):
                following = self._expand(side.xreplace(self.rates)).doit()
                if following == side:
                    break
                side = following
            sides.append(side)
        verdict = self._data_agree(sides[0], expected=sides[1])
        return self._data_agree(residual) if verdict is None else verdict

    def _check_operations(self):
        active = {v['id']: v['balances'] for v in self.model['volumenes']}
        for key in self.replayed.selected:
            node = self.graph.nodes[key]; owner = self.replayed.owners.get(key)
            physical = {'matter': 'materia', 'energy': 'energia'}.get(node.family)
            if physical and owner in active and active[owner][physical] and node.kind in ('balance', 'constraint') and not node.dependent:
                if self._normalize(node.equation.lhs-node.equation.rhs) != 0:
                    raise LoweringError('uncovered_balance', 'An active conservation balance is not represented by the selected rates and reconstructions.', key)
        # Check evaluable parameter/geometry premises in the used ancestry too;
        # data binding is not permission to contradict a declared constitutive
        # premise (for example, independently supplied area and radius).
        used = set()
        def visit(key):
            if key in used:
                return
            used.add(key)
            for parent in self.graph.nodes[key].inputs:
                visit(parent)
        for row in [*self.selection['states'], *self.selection['reconstructions'], *self.algebraic_rows]:
            visit(row['equationId'])
        for key in self.graph.nodes:
            if key not in used or key in getattr(self.algebraic_block, 'proved_rows', ()):
                continue
            equation = self.graph.nodes[key].equation
            if not isinstance(equation, sp.Equality) or equation.has(sp.Derivative):
                continue
            if self._data_agree(self._expand(equation.lhs), 1e-9, expected=self._expand(equation.rhs)) is False:
                raise LoweringError('inconsistent_parameter_premise', 'Numerical data contradict a replayed algebraic or geometric premise.', key)

        self._check_declared_port_relations(used)

        for key, node in self.graph.nodes.items():
            if not key.startswith('operation.') or not isinstance(node.equation, sp.Equality):
                continue
            # Virtual composition differentials are a certified constraint
            # derivation, not additional temporal equations. The reaction
            # adapter checks their exact final affinity and full source chain.
            if key in getattr(self.algebraic_block,'virtual_rows',set()):
                continue
            residual = self._normalize(node.equation.lhs-node.equation.rhs)
            if residual == 0 or self._closure_identity(residual):
                continue
            # A row that keeps the derivative of an equilibrium extent restricts a reaction rate: it is never inactive.
            implied = bool(getattr(self, 'implied_rates', None)) and any(d.args[0].has(*self.algebraic_quantities) for d in residual.atoms(sp.Derivative))
            if not implied and self._inactive(residual):
                # Demo 0.3 C1: a row of an inactive declared rate (or a row
                # reduced to it) is listed, never lowered nor enforced.
                if not any(row['equationId'] == key for row in getattr(self, 'inactive', [])):
                    self.__dict__.setdefault('inactive', []).append({'equationId': key, 'kind': 'inactive_row', 'latex': math_latex(node.equation, self.graph.names)})
                continue
            if self._recorded_agree(node.equation, residual):
                continue
            raise LoweringError('unsupported_operation', 'The recorded operation is not an identity, explicit closure or consequence of the selected rates. General constraints and integral/spatial operators are not lowered.', key)

    def _check_declared_port_relations(self, used):
        """A substituted physical flow remains a datum, not a free premise.

        Read the producer's physical bindings and the actual constitutive rows
        in the selected conservation ancestry. Never reconstruct a port formula
        from configuration flags or replace the selected differential equations.
        """
        from core.balances.material_equations import equation_graph
        relations = {key: self.graph.nodes[key] for key in used
                     if self.graph.nodes[key].family == 'matter'
                     and self.graph.nodes[key].rule == 'constitutive_relation'}
        if not relations:
            return
        bindings = {}
        for volume in self.model['volumenes']:
            if any(self.replayed.owners.get(key) == volume['id'] for key in relations):
                _, _, physical = equation_graph(self.model, volume['id'], volume['supuestos']['materia'])
                bindings.update(physical)
        streams = {stream['id']: stream for stream in self.model['corrientes']}
        for key, node in relations.items():
            quantity = node.equation.lhs
            binding = bindings.get(quantity)
            if binding is None or binding[0] != 'stream':
                continue
            matter = streams[binding[1]]['materia']
            if matter['modo'] == 'por_componente' and str(binding[2]) not in matter['caudalIds']:
                continue  # A constitutive flow law (for example a phase donor) without a prescribed flow datum.
            if matter['modo'] != 'por_componente' or matter['base'] != 'masica':
                raise LoweringError('unsupported_physical_binding',
                    'A substituted component port relation currently requires a declared component mass-flow datum.', key)
            data_id = matter['caudalIds'][str(binding[2])]
            expected = self._datum(data_id, self._dim(quantity))
            actual = si_magnitude(self._normalize(node.equation.rhs)).subs(self.parameter_values)
            if actual.is_number is not True:
                raise LoweringError('unsupported_physical_binding',
                    'The substituted port relation must resolve to a constant before its declared datum can be certified: '+data_id, key)
            if not self._data_agree(self._expand(node.equation.rhs), expected=expected):
                raise LoweringError('inconsistent_physical_binding',
                    'The declared stream datum contradicts the replayed port relation: '+data_id, key)

    def _conservation_checks(self):
        checks = []
        for row in self.selection['checks']:
            key = row['equationId']; equation = self._equation(key).equation
            left = self._expand(equation.lhs).doit()
            derivatives = {sp.Derivative(q, self.time): q for q in self.states}
            inventory = left.xreplace(derivatives)
            if inventory.has(sp.Derivative) or self._normalize(equation.lhs-equation.rhs) != 0:
                raise LoweringError('unsupported_conservation', 'Select a sum of retained inventory rates consistent with the ODE.', key)
            for q in self.states:
                if sp.diff(inventory, q).has(*self.states, self.time):
                    raise LoweringError('unsupported_conservation', 'Integrated budget checks require a constant linear combination of inventories.', key)
            scale = self._datum(row['scaleDataId'], self._dim(inventory))
            if scale <= 0:
                raise LoweringError('invalid_scale', 'A conservation scale must be positive.', key)
            checks.append((row, inventory, self._expand(equation.rhs).doit(), scale))
        return checks

    def _ast(self, expression):
        if expression in self.ids:
            return {'tipo': 'simbolo', 'id': self.ids[expression]}
        if expression.is_Integer:
            return {'tipo': 'numero', 'valor': int(expression)}
        if expression.is_Rational:
            return {'tipo': 'cociente', 'numerador': self._ast(sp.Integer(expression.p)), 'denominador': self._ast(sp.Integer(expression.q))}
        if expression.is_number and expression.is_real and expression.is_finite:
            return {'tipo': 'numero', 'valor': float(expression)}
        if expression.is_Add or expression.is_Mul:
            return {'tipo': 'suma' if expression.is_Add else 'producto', 'argumentos': [self._ast(arg) for arg in expression.args]}
        if expression.is_Pow:
            return {'tipo': 'potencia', 'base': self._ast(expression.base), 'exponente': self._ast(expression.exp)}
        supported = {sp.exp: 'exp', sp.log: 'log', sp.sin: 'sin', sp.cos: 'cos', sp.Abs: 'abs', sp.Min: 'min', sp.Max: 'max'}
        if expression.func in supported:
            return {'tipo': 'funcion', 'nombre': supported[expression.func], 'argumentos': [self._ast(arg) for arg in expression.args]}
        raise LoweringError('unsupported_expression', 'No numerical lowering for the retained expression: ' + str(expression))

    def _lower_model(self):
        study = self.model['estudio']
        if study is None or study['tipo'] != 'temporal':
            raise LoweringError('missing_study', 'Declare the numerical temporal study in Solve.')
        data = copy.deepcopy(self.model['datos'])
        symbols = [_symbol(self.ids[self.time], 'tiempo', {'T': 1})]
        equations = []; conditions = []; observables = []
        def datum(key, value, unit):
            data[key] = {'magnitud': 'compiled value', 'funcion': 'parametro',
                'declaracion': {'texto': str(value), 'unidad': unit},
                'origen': {'propietarioId': 'matematico', 'ruta': key}}
        expressions = [*self.rates.values(), *(e for _, e in self.reconstructed),
                       *(e for _, inventory, rate, _ in self.checks for e in (inventory, rate))]
        if self.algebraic_block is not None:
            expressions.extend([*self.runtime_rates, *self.algebraic_block.forcing])
        for atom in sorted(set().union(*(e.atoms(UnitBasis) for e in expressions)), key=sp.srepr):
            identity = 'si_unit_' + atom.base
            self.ids[atom] = identity
            dim = {atom.base: 1}
            symbols.append(_symbol(identity, 'constante', dim))
            datum('matematico.'+identity, 1, units.unidad_SI(dim))
        for q, symbol in self.parameter_symbols.items():
            identity = self.ids[symbol]
            if any(s['id'] == identity for s in symbols):
                continue
            symbols.append(_symbol(identity, 'parametro', self._dim(q)))
            datum('matematico.'+identity, self.parameter_values[symbol], self._unit(q))
        if self.nonlinear:
            for q in self.algebraic_quantities:
                symbols.append(_symbol(self.ids[q], 'campo', self._dim(q)))
                symbols[-1]['dependeDe'] = [self.ids[self.time]]
        for q in self.closure_quantities:
            # Evaluated by the package closure at every RHS call; never integrated.
            symbols.append(_symbol(self.ids[q], 'campo', self._dim(q)))
            symbols[-1]['dependeDe'] = [self.ids[self.time]]
        symbols.append(_symbol('final_time', 'parametro', {'T': 1}))
        datum('matematico.final_time', self._datum(study['tiempoId'], {'T': 1}), 's')
        for index, q in enumerate(self.states):
            identity = self.ids[q]; symbols.append(_symbol(identity, 'campo', self._dim(q)))
            symbols[-1]['dependeDe'] = [self.ids[self.time]]
            initial_id = 'initial_' + identity
            symbols.append(_symbol(initial_id, 'parametro', self._dim(q)))
            datum('matematico.'+initial_id, self.initial_values[q], self._unit(q))
            equations.append({'id': self.state_rows[index]['equationId'],
                'izquierda': {'tipo': 'derivada', 'expresion': {'tipo': 'simbolo', 'id': identity}, 'respecto': self.ids[self.time], 'orden': 1},
                'derecha': self._ast(self.rates[sp.Derivative(q, self.time)])})
            conditions.append({'id': initial_id, 'tipo': 'inicial', 'dominioId': 'time',
                'ecuacion': {'id': initial_id, 'izquierda': {'tipo': 'simbolo', 'id': identity},
                            'derecha': {'tipo': 'simbolo', 'id': initial_id}}})
        for index, (row, inventory, rate, _) in enumerate(self.checks):
            identity = 'budget_' + str(index)
            symbols.append(_symbol(identity, 'campo', self._dim(inventory))); symbols[-1]['dependeDe'] = [self.ids[self.time]]
            equations.append({'id': identity, 'izquierda': {'tipo': 'derivada', 'expresion': {'tipo': 'simbolo', 'id': identity}, 'respecto': self.ids[self.time], 'orden': 1}, 'derecha': self._ast(rate)})
            conditions.append({'id': 'initial_'+identity, 'tipo': 'inicial', 'dominioId': 'time', 'ecuacion': {'id': 'initial_'+identity, 'izquierda': {'tipo': 'simbolo', 'id': identity}, 'derecha': {'tipo': 'numero', 'valor': 0}}})
        for row, expression in self.reconstructed:
            q = self._quantity(row['quantityId'])
            observables.append({'id': row['quantityId'], 'nombre': str(q), 'unidadSI': self._unit(q), 'expresion': self._ast(expression)})
        restrictions = [{'expresion': self._ast(expression), 'tipo': 'no_negativo', 'descripcion': label}
                        for expression, _, _, label in self.margins]
        mathematical = {'id': self.model['id']+'.derived', 'revision': 1, 'simbolos': symbols,
            'funciones': [], 'ecuaciones': equations, 'dominios': [{'id': 'time', 'variableId': self.ids[self.time], 'desde': {'tipo': 'numero', 'valor': 0}, 'hasta': {'tipo': 'simbolo', 'id': 'final_time'}}], 'condiciones': conditions}
        return {'formato': 'rage.modelo', 'version': 0, 'id': self.model['id'], 'nombre': self.model['nombre'],
            'componentes': [], 'termodinamica': {'paquetes': []}, 'volumenes': [], 'corrientes': [], 'intercambios': [],
            'datos': data, 'matematico': mathematical, 'estudio': copy.deepcopy(study), 'motores': {},
            'procedencia': {'tipo': 'nuevo'}, 'restricciones': restrictions, 'observables': observables}

    def _select_scaling(self):
        from core.adimensionalizacion.nucleo import procesar
        from .transformed import TransformedSystem
        mat = self.lowered['matematico']; retained = {self.ids[self.time], *(self.ids[q] for q in self.states)}
        # Auxiliary budget states use the same positive scale as their declared
        # inventory reference; they remain diagnostics, never dependent totals.
        scale_data = dict(self.selection['scaling'])
        for index, (row, _, _, _) in enumerate(self.checks):
            scale_data['budget_'+str(index)] = row['scaleDataId']; retained.add('budget_'+str(index))
        form = {'id': 'derived-scaling', 'nombre': 'Multiplicative derived formulation', 'padreId': None,
            'modeloRevision': mat['revision'], 'presentacion': 'factorizada', 'objetivos': [],
            'escalas': [{'simboloId': s['id'], 'transformar': True, 'nuevoNombre': 'scaled_'+s['id'],
                        'dimension': s['dimension'], 'valor': {'tipo': 'libre'}} for s in mat['simbolos'] if s['id'] in retained]}
        document = {'formato': 'adimensionalizacion', 'version': 2, 'id': self.model['id'], 'nombre': self.model['nombre'], 'modelo': mat, 'formas': [form], 'activaId': form['id']}
        response = procesar({'formato': 'adimensionalizacion.solicitud', 'version': 1, 'operacion': 'adimensionalizar',
            'documento': document, 'formaId': form['id'], 'opciones': {'presupuesto': 20}})
        if response['estado'] != 'correcto':
            raise LoweringError('unsupported_scaling', 'The existing multiplicative scaling engine did not certify this derived ODE.')
        body = response['formulaciones'][0]; free = {}
        for scale_id in body['libres']:
            declaration = next(s for s in body['simbolos'] if s['id'] == scale_id)
            source = declaration['variableId']; data = self.model['datos'][scale_data[source]]['declaracion']
            spec = units.interpretar(data['unidad'])
            value = self._datum(scale_data[source], spec['dimension'])
            if value <= 0:
                raise LoweringError('invalid_scale', 'Multiplicative scales must be positive.')
            free[scale_id] = {'value': float(parse_expression(data['texto'], {})), 'unit': data['unidad']}
        self.lowered['motores']['adimensionalizacion'] = {'version': 2, 'formas': [form], 'activaId': form['id'],
            'execution': {'version': 1, 'objectives': [], 'freeScales': free}}
        self.scaled = TransformedSystem(self.lowered)
        self.scaled.domain_stop = lambda index, tau: self.domain_stop(index, tau*self.scaled.time_scale)
        self.scaled.interior_margins = self.interior_margins
        def margins_inside(tau, state):
            with undisturbed(self.closures):
                return self.scaled.dominio(tau, state)
        def rhs_inside(tau, state):
            with undisturbed(self.closures):
                return self.scaled.rhs(tau, state)
        self.scaled.margins_inside, self.scaled.rhs_inside = margins_inside, rhs_inside

    def _validate_initial(self):
        try:
            for function, strict, key, label in self.runtime_guards:
                value = float(function(0.0, self.initial_state))
                if not math.isfinite(value) or value < 0 or strict and value == 0:
                    raise LoweringError('invalid_initial_domain', 'Initial data violate a selected validity condition: ' + label + ' (equation ' + key + ').', key)
            self.rhs(0.0, self.initial_state)
        except Detencion as error:
            failure = LoweringError(error.codigo, str(error))
            if self.nonlinear and getattr(error, 'diagnostics', None):
                rows = getattr(error, 'located', [])  # Recorded domains that the initial point leaves.
                failure.diagnostics = [{**row, 'stage': 'initialization', **({'equationIds': rows, 'equationId': rows[0]} if rows else {})} for row in error.diagnostics]
            raise failure from error

    def _physical_admission(self):
        self.hydraulic_guards = []
        def physical_quantity(name):
            matches = {q for q in self.quantities.values() if str(q) == name}
            if len(matches) != 1:
                raise LoweringError('missing_physical_binding', 'The declared physical quantity is not unique in the replayed graph: ' + name)
            return matches.pop()
        def check_binding(expression, data_id):
            expression = physical_quantity(str(expression))
            expected = self._datum(data_id, self._dim(expression))
            if not self._data_agree(self._expand(expression), expected=expected):
                raise LoweringError('inconsistent_physical_binding', 'The graph parameter must use the same declared physical datum: ' + str(expression))
        for volume in self.model['volumenes']:
            closure = volume['termodinamica']
            if closure.get('supuesto') != 'u_lineal' or not volume['balances']['energia']:
                continue
            owner = volume['id']; parameters = closure['parametros']
            for symbol, key in [('caloric_capacity', 'cId'), ('T_reference', 'TRefId'), ('u_reference', 'uRefId')]:
                check_binding(sp.Symbol(symbol+'__'+owner, real=True), parameters[key])
        from .provider_admission import check as check_providers
        if self.model['motores'].get('hydraulicNetwork') is None:
            self._reduced_momentum_admission()
            check_providers(self)
            return
        from .hydraulics import validate_admission
        config = validate_admission(self.model)
        medium = config['medium']
        viscosity = float(self._datum(medium['viscosityId'], {'M': 1, 'L': -1, 'T': -1}))
        density = self._datum(medium['densityId'], {'M': 1, 'L': -3})
        minimum = float(self._datum(medium['minimumPressureId'], {'M': 1, 'L': -1, 'T': -2}))
        if viscosity <= 0 or density <= 0 or minimum < 0:
            raise LoweringError('invalid_medium', 'The admitted medium needs positive density/viscosity and a nonnegative absolute-pressure limit.')
        for storage in config['storages']:
            owner = storage['volumeId']
            inventories = [i for i, row in enumerate(self.selection['states']) if self.replayed.owners[row['equationId']] == owner and self._dim(self.states[i]) == {'M': 1}]
            if len(inventories) != 1 or self.initial_state[inventories[0]] <= 0:
                raise LoweringError('invalid_initial_inventory', 'Each storage requires its retained positive initial material inventory.')
            for symbol, key in [('A_v', storage['areaId']), ('rho', medium['densityId']), ('g', config['gravityId'])]:
                check_binding(sp.Symbol(symbol+'__'+owner, real=True), key)
            check_binding(sp.Symbol('z_0__'+owner, real=True), storage['floorElevationId'])
            check_binding(sp.Function('p_r__'+owner)(self.time), storage['surfacePressureId'])
        for path in config['paths']:
            owner = path['volumeId']
            for symbol, key in [('A', path['areaId']), ('L', path['lengthId']), ('rho', medium['densityId']), ('mu', medium['viscosityId'])]:
                check_binding(sp.Symbol(symbol+'__'+owner, real=True), key)
            check_binding(sp.Symbol('z1__'+owner, real=True), path['inletElevationId'])
            check_binding(sp.Symbol('z2__'+owner, real=True), path['outletElevationId'])
            check_binding(sp.Function('drive__'+owner)(self.time), path['driveId'])
            if path['flow']['kind'] != 'dynamic':
                raise LoweringError('unsupported_hydraulic_selection', 'This derived selection requires the retained dynamic path flow; prescribed-flow pressure recovery is a separate adapter.')
            flows = [i for i, row in enumerate(self.selection['states']) if self.replayed.owners[row['equationId']] == owner and self._dim(self.states[i]) == {'M': 1, 'T': -1}]
            if len(flows) != 1:
                raise LoweringError('unsupported_hydraulic_selection', 'Select the derived path-flow state identified by the momentum graph.')
            pressures = []
            for end in ('inletPressure', 'outletPressure'):
                boundary = path[end]
                if boundary['kind'] != 'storage':
                    raise LoweringError('unsupported_pressure_boundary', 'Derived hydraulic execution currently uses the selected storage-pressure reconstructions.')
                storage = next(s for s in config['storages'] if s['volumeId'] == boundary['volumeId'])
                port_id = path['inletElevationId' if end == 'inletPressure' else 'outletElevationId']
                if self._datum(port_id, {'L': 1}) != self._datum(storage['floorElevationId'], {'L': 1}):
                    raise LoweringError('unsupported_pressure_boundary', 'This selected reduced graph evaluates material ports at their storage floors; another port needs its corresponding derived pressure reconstruction.')
                candidates = [(row, expression) for row, expression in self.reconstructed if self.replayed.owners[row['equationId']] == boundary['volumeId'] and self._dim(self._quantity(row['quantityId'])) == {'M': 1, 'L': -1, 'T': -2}]
                if len(candidates) != 1:
                    raise LoweringError('missing_pressure_reconstruction', 'Select one absolute port-pressure reconstruction per storage.')
                pressures.append(self.numeric._compilar(self._ast(candidates[0][1]), 'derived port pressure'))
            diameter = float(self._datum(path['diameterId'], {'L': 1}))
            area = float(self._datum(path['areaId'], {'L': 2}))
            if diameter <= 0 or not math.isclose(area, math.pi*diameter**2/4, rel_tol=1e-8):
                raise LoweringError('inconsistent_geometry', 'The circular diameter and area must agree.')
            radius = self._expand(physical_quantity('R__'+owner)).subs(self.parameter_values)
            if radius.is_number is not True or radius <= 0 or not math.isclose(2*float(radius), diameter, rel_tol=1e-8):
                raise LoweringError('inconsistent_geometry', 'The positive outer-radius datum must agree with the circular diameter.')
            self.hydraulic_guards.append((flows[0], pressures, diameter, viscosity, minimum))
        check_providers(self)

    def _reduced_momentum_admission(self):
        """Active momentum without a hydraulic-network definition (demo-02-momentum).

        Only the reduced journals are admitted: a straight hydraulic path whose path balance is in
        the ancestry of a selected differential row (its flow is integrated, inertia retained), a
        rigid rotor whose rotor equation is in that ancestry (its speed is integrated), and
        a vertical-gravity storage whose static pressure is integrated from a declared reference.
        Density, port pressures and losses enter as recorded relations of the selected graph, never
        as network data; their domains are enforced at run time like any other selected condition.
        """
        active = [v for v in self.model['volumenes'] if v['balances']['momento']]
        if not active:
            return
        from core.balances import momentum_derivation as momentum
        from core.modelo.operation_journal import replay
        journal = self.model['motores'].get('momentumDerivation', {}).get('volumes', {})
        used = set()
        def visit(key):
            if key in used:
                return
            used.add(key)
            for parent in self.graph.nodes[key].inputs:
                visit(parent)
        # A quasi-steady path (recorded zero inertia) is an algebraic row of the same path balance.
        for row in [*self.selection['states'], *self.selection.get('algebraic', [])]:
            visit(row['equationId'])
        self.momentum_paths = []
        for volume in active:
            owner = volume['id']; entry = journal.get(owner)
            if not entry:
                raise LoweringError('unsupported_momentum_regime', 'Record the momentum journal of ' + owner + ' before executing its active balance.')
            state = replay(entry, momentum.fundamental, momentum.normalize)[-1]
            if state['form'] == 'hydraulic':
                key = 'momentum.' + owner + '.path.pressure-form'
                if key not in used:
                    raise LoweringError('unsupported_momentum_regime', 'Select the row deduced from the path momentum balance of ' + owner + '; the flow of a reduced path is solved, not prescribed.', key)
                self.momentum_paths.append(owner)
            elif state['contactTorques']:
                key = 'momentum.' + owner + '.rigid.rotor'
                if key not in used:
                    raise LoweringError('unsupported_momentum_regime', 'Select the differential row deduced from the rotor equation of ' + owner + '; the speed of a rigid rotor is integrated, not prescribed.', key)
                from .rotor_admission import check as check_rotor_energy
                check_rotor_energy(self, owner, state)
            elif state.get('subsonicOutlet'):
                from .outlet_admission import check as check_gas_outlet
                check_gas_outlet(self, owner, used)
            elif not (state['form'] == 'local' and state['verticalGravity'] and state['pressureReference']):
                raise LoweringError('unsupported_momentum_regime', 'Active momentum of ' + owner + ' needs the reduced hydraulic path or the hydrostatic storage reduction; general momentum/DAE execution is not supported.')

    def _report(self):
        from .presentation import solution_strategy
        rows = [{**row, 'ownerId': self.replayed.owners.get(row['id'], 'system'), 'current': row['id'] in self.replayed.selected} for row in self.graph.rows()]
        quantities = {**catalog(self.graph, self.replayed.units), **self.replayed.introduced}
        development = {'format': 'rage.equation-workbench-report', 'version': 1, 'modelId': self.model['id'],
            'definition': self.replayed.definition, 'findings': [], 'equations': rows,
            'quantities': [{'id': key, 'input': 'q_'+str(index+1), 'latex': math_latex(q, self.graph.names),
                           'unit': _known_unit(q, self.replayed.units), 'coordinate': isinstance(q, sp.Symbol), 'name': str(q)}
                          for index, (key, q) in enumerate(quantities.items())],
            'execution': {'supported': True, 'reason': 'The selected derived graph has an explicit numerical lowering with runtime validity checks.'}}
        report = {'format': 'rage.compilation', 'version': 1, 'formulation': 'physical',
            'sourceModelId': self.model['id'], 'sourceRevision': 1,
            'signature': hashlib.sha256(json.dumps([SOURCE_REVISION, self.selection,
                {key: value['declaracion'] for key, value in self.model['datos'].items()}, self.model['estudio']]
                + ([[c.fingerprint for c in self.closures]] if self.closures else []), sort_keys=True).encode()).hexdigest(),
            'method': self.method, 'closureStrategy': 'package_closure' if self.closures else 'declared_assumption',
            'variables': [{'id': self.ids[q], 'sourceId': self.ids[q], 'role': 'differential', 'unit': self._unit(q),
                'physicalUnit': self._unit(q), 'scaleSI': 1, 'absoluteTolerance': float(self.numeric.atol[i])} for i, q in enumerate(self.states)],
            'equations': self.lowered['matematico']['ecuaciones'][:len(self.states)],
            'domains': self.lowered['restricciones'], 'conditions': self.lowered['matematico']['condiciones'],
            'direct': [], 'inverse': [], 'eliminatedVariables': [row['quantityId'] for row in self.selection['reconstructions']],
            'auxiliaryStates': len(self.checks), 'auxiliaryPurpose': 'Integrated net-rate budgets; dependent totals are reconstructed, never integrated as physical states.',
            'time': {'id': self.ids[self.time], 'sourceId': self.ids[self.time], 'scaleSI': 1, 'finalTime': self.tf, 'physicalFinalTime': self.tf},
            'matrix': 'The existing common RK45/BDF runtime integrates the lowered explicit AST; BDF estimates its time-step Jacobian.',
            'limits': 'Execution is conditional on the retained interval identities and local-field premises of the replayed reduction. Runtime inequalities are enforced on explicit states and data; pointwise certification of eliminated spatial fields, general DAE and phase-equilibrium execution are outside this adapter.',
            'parameters': [{k: v for k, v in p.items() if k != 'dataId'} for p in self.parameter_records],
            'systemEquations': [{'id': row['id'], 'family': row['family'].title(), 'latex': row['latex']} for row in rows if row['id'] in {s['equationId'] for s in self.selection['states']}],
            'equationWorkbench': development,
            'derivedExecution': {'version': self.selection['version'], 'sourceSignature': self.selection['sourceSignature'],
                'selection': self.selection, 'proofConditions': self.proof_conditions,
                'runtimeConditions': [{'equationId': key, 'strict': strict, 'latex': label} for _, strict, key, label in self.margins],
                'reconstructions': self.selection['reconstructions']}}
        if getattr(self, 'inactive', None) or getattr(self, 'zero_bindings', None):
            # Demo 0.3 C1: only reports that use the reduction rules carry it,
            # so every earlier compilation report is unchanged.
            report['derivedExecution']['inactiveBranches'] = {'zeroBindings': getattr(self, 'zero_bindings', []), 'rows': getattr(self, 'inactive', [])}
        if self.algebraic_block is not None and not self.nonlinear:
            block = self.algebraic_block
            report['derivedExecution']['algebraicBlock'] = {
                'rows': self.algebraic_rows, 'matrixSI': block.numeric.tolist(),
                'determinantSI': block.determinant, 'equilibratedConditionInfinity': block.condition,
                'conditionTest': 'Exact nonzero SI-bound determinant; row/column-equilibrated cond_inf * machine epsilon <= 1e-8.',
                'solve': 'numpy.linalg.solve at every RHS evaluation; componentwise backward error <= 64 machine epsilons.'}
            report['equations'] = [{**row, 'derecha': self._ast(rate)} for row, rate in zip(report['equations'], self.runtime_rates)]
            report['systemEquations'].extend({'id': row['equationId'], 'family': 'Algebraic',
                'latex': math_latex(self._equation(row['equationId']).equation, self.graph.names)} for row in self.algebraic_rows)
            report['matrix'] = 'Constant affine algebraic block solved in SI inside every RHS; common RK45/BDF advances the differential states. Symbolic elimination is used only for equivalence, initialization, guards and ordinary reconstructions.'
        if self.nonlinear:
            report['derivedExecution']['nonlinearBlock'] = {
                'rows': self.algebraic_rows, 'method': 'damped_newton',
                'settings': self.selection['nonlinear'],
                'initialization': {**self.algebraic_block.last, 'stage': 'initialization'},
                'scope': 'Local regular root only; deterministic finite probes reject detected multiple roots, not a global uniqueness certificate.'}
            report['systemEquations'].extend({'id': row['equationId'], 'family': 'Algebraic',
                'latex': math_latex(self._equation(row['equationId']).equation, self.graph.names)} for row in self.algebraic_rows)
            report['matrix'] = 'Damped Newton solves the retained nonlinear block at each RK45/BDF evaluation, including BDF Jacobian probes; no symbolic inverse or fallback.'
        if self.dae:
            report['derivedExecution']['dae'] = self.dae.proof
            report['matrix'] = 'Semi-explicit index-1 DAE: SciPy BDF integrates fixed-initial differential states; the existing damped Newton solves algebraic variables inside every RHS and BDF probe. No residual DAE backend or new dependency.'
        if self.closures:
            report['derivedExecution']['thermodynamicClosures'] = [closure.describe() for closure in self.closures]
            report['matrix'] = ('The common RK45/BDF runtime integrates the lowered explicit AST; the package closure of each equilibrium volume is evaluated '
                                'through core.termodinamica.derived_bridge at every RHS evaluation, BDF Jacobian probe and event probe, seeded with its previous state.')
            report['limits'] = ('Package closures cover one vapour and one liquid candidate phase (a second liquid stops execution), the identity explicit selection '
                                'and a prescribed pressure or rigid volume. Phase-set changes are located by the shared signature events.')
        if getattr(self, 'contact_powers', None):
            report['derivedExecution']['contactPowers'] = self.contact_powers
        if getattr(self, 'flow_laws', None) or getattr(self, 'unverified_streams', None):
            from .provider_admission import notices
            report['derivedExecution']['flowLaws'] = notices(self)
        if self.feed_initialization:
            report['derivedExecution']['feedInitialization'] = self.feed_initialization
        if self.hydraulic_guards:
            report['derivedExecution']['runtimeConditions'].extend([
                {'equationId': self.selection['states'][index]['equationId'], 'strict': False,
                 'latex': r'\mathrm{Re}\leq2100,\quad p_{\mathrm{port}}\geq p_{\min}'}
                for index, _, _, _, _ in self.hydraulic_guards])
        if self.scaled is not None:
            scaling = self.scaled.report
            report.update({key: scaling[key] for key in ('formulation', 'selection', 'direct', 'inverse', 'equivalence', 'time')})
            by_source = {v['sourceId']: v for v in scaling['variables']}
            report['variables'] = [by_source[self.ids[q]] for q in self.states]
            report['equations'] = scaling['equations']
            report['auxiliaryStates'] = len(self.checks) + self.scaled.size
            report['auxiliaryPurpose'] += ' The existing scaling path also integrates the original RHS as independent reconstruction diagnostics.'
        labels = {key: math_latex(q, self.graph.names) for key, q in quantities.items()}
        for q, parameter in self.parameter_symbols.items():
            labels[str(parameter)] = math_latex(q, self.graph.names)
        for atom, identity in self.ids.items():
            if isinstance(atom, UnitBasis):
                labels[identity] = math_latex(atom, self.graph.names)
        for index in range(len(self.checks)):
            labels['budget_'+str(index)] = r'B_{'+str(index+1)+'}'
        if self.scaled is not None:
            for variable in self.scaled.report['variables']:
                labels[variable['id']] = r'\widehat{' + labels[variable['sourceId']] + '}'
            labels[report['time']['id']] = r'\widehat{' + labels[self.ids[self.time]] + '}'
            for symbol in self.scaled.formulation['simbolos']:
                source = symbol.get('variableId')
                if source in labels and symbol['id'] not in labels:
                    labels[symbol['id']] = r'\left(' + labels[source] + r'\right)_{\mathrm{ref}}'
        report['symbolLabels'] = labels
        if hasattr(self, 'linear_policy'):
            report['matrix'] += ' BDF linear algebra policy: '+json.dumps(self.linear_policy, sort_keys=True)
        report['strategy'] = solution_strategy(report, self.model)
        return report

    def _validate_dae_accepted(self, t, state, publication=False):
        try:
            if publication:
                self.dae.conservation(t, state, 'publication')
            else:
                self.dae.accepted(t, state)
        except NonlinearError as error:
            stop = Detencion(error.code, str(error))
            stop.diagnostics = error.diagnostics
            raise stop from error

    def _admit_time_inputs(self, state):
        """Demo 0.3 C2-N4: a held time input must stay in its declared index-one box.

        Called from `dominio`, which the integrator evaluates first on a
        (re)started state, before any algebraic solve. A held input has a zero
        rate, so between actions this never trips; it rejects an action's new
        value at the restart admission, before the run is changed (the timeline
        reports `state_outside_domain`), and names the input and its Solve path
        instead of a generic differential state.
        """
        for q in getattr(self, 'time_input_quantities', ()):
            value = float(state[self.states.index(q)])
            lo, hi = self.dae.bounds[q]
            if not (math.isfinite(value) and float(lo) <= value <= float(hi)):
                qid = self.ids[q]
                raise ValueError(f'The time input {qid} = {value:.12g} lies outside its declared index-one box [{lo}, {hi}] '
                                 f'(motores.derivedExecution.timeInputs.{qid}); the value is rejected before the restart.')

    def initial(self):
        return self.initial_state.copy()

    def inicial(self):
        return self.initial()

    def rhs(self, t, state):
        if self.nonlinear:
            z, _ = self.solve_algebraic(t, state)
            extended = self.numeric.extended(t, state, z) if self.thermal_reaction else np.concatenate([state, z])
            try:
                value = np.array([f(t, extended) for f in self.numeric.f])
                if not np.all(np.isfinite(value)):
                    raise ValueError('A retained differential rate is nonfinite.')
            except (ArithmeticError, ValueError) as error:
                failure = NonlinearError('nonlinear_nonfinite', str(error), **self.algebraic_block.location(t, 'runtime'))
                stop = Detencion(failure.code, str(failure))
                stop.diagnostics = [failure.diagnostic]
                raise stop from error
            return value
        for index, (function, strict, key, label) in enumerate(self.runtime_guards):
            if strict:
                margin = float(function(t, state))
                if not math.isfinite(margin) or margin <= 0:
                    raise (self.domain_stop(index, t) if math.isfinite(margin) else None) or Detencion('derived_validity', key + ': ' + label)
        if self.algebraic_block is None:
            value = self.numeric.rhs(t, state)
        else:
            algebraic, _ = self.solve_algebraic(t, state)
            extended = np.concatenate([state, algebraic])
            try:
                value = np.array([f(t, extended) for f in self.algebraic_rates] +
                                 [f(t, state) for f in self.numeric.f[len(self.states):]], dtype=float)
            except (ArithmeticError, ValueError) as error:
                raise Detencion('algebraic_rhs_failed', str(error)) from error
        if not np.all(np.isfinite(value)):
            raise Detencion('derived_nonfinite', 'A selected derived rate is non-finite.')
        if self.hydraulic_guards:
            from .hydraulics import check_medium_domain
            for index, pressures, diameter, viscosity, minimum in self.hydraulic_guards:
                check_medium_domain(state[index], value[index], pressures[0](t, state), pressures[1](t, state), diameter, viscosity, minimum)
        return value

    def solve_algebraic(self, t, state):
        if self.nonlinear:
            try:
                if self.dae:
                    self.dae.state_domain(t, state)
                z, norm = self.algebraic_block.evaluate(t, state)
                if self.dae:
                    norm = self.dae.residual(t, state, z)
                return z, norm
            except NonlinearError as error:
                stop = Detencion(error.code, str(error))
                stop.diagnostics = error.diagnostics
                stop.located = getattr(error, 'located', [])
                raise stop from error
        try:
            return self.algebraic_block.solve([f(t, state) for f in self.algebraic_forcing])
        except (AffineBlockError, ArithmeticError, ValueError) as error:
            raise Detencion(getattr(error, 'code', 'algebraic_solve_failed'), str(error)) from error

    def stop_from_exception(self, error):
        # Preserve the common integrator's accepted prefix if a block stop
        # escapes a restart/initial-stage evaluation. Do not classify bugs.
        return error if self.algebraic_block is not None and isinstance(error, Detencion) else None

    def firma(self, t, state):
        if getattr(self, 'regimes', None):
            return self._regime_event_state(t, state)[0]
        if getattr(self, 'closures', None):
            return self._closure_event_state(t, state)[0]
        return None

    # --- regime events (Demo 0.3 C6) ------------------------------------------------------------------
    def _regime_admission(self):
        """Each lowered min/max node becomes one entry of the discrete signature.

        The entry is the index of the active argument (the least for min, the
        greatest for max) and its margin is the gap to the next argument divided
        by the largest argument magnitude. A model with no min/max keeps the
        earlier signature and event protocol exactly: nothing is attached.
        """
        self.regimes = []
        expressions = [(row['equationId'], self.rates[sp.Derivative(q, self.time)]) for row, q in zip(self.state_rows, self.states)]
        expressions += [(row['equationId'], expression) for row, expression in self.reconstructed]
        expressions += [(row['equationId'], rate) for row, _, rate, _ in self.checks]
        # An affine block's reconstruction is already substituted into self.rates;
        # a nonlinear block's unknowns are evaluated by the runtime's own _compilar.
        nodes = {}
        for equation_id, expression in expressions:
            for node in sp.preorder_traversal(expression):
                if node.func in (sp.Min, sp.Max):
                    nodes.setdefault(node, [])
                    if equation_id not in nodes[node]:
                        nodes[node].append(equation_id)
        if not nodes:
            return
        if self.scaled is not None:
            raise LoweringError('regime_scaling', 'Saturating min/max branches are located as regime events in the identity formulation; a scaled formulation is not supported.', 'motores.derivedExecution.scaling')
        reverse = {parameter: q for q, parameter in self.parameter_symbols.items()}
        label = lambda e: math_latex(e.xreplace(reverse), self.graph.names)
        for index, (node, equation_ids) in enumerate(nodes.items()):
            self.regimes.append({'id': 'regime.' + str(index + 1), 'function': 'min' if node.func is sp.Min else 'max',
                'latex': label(node), 'arguments': [label(argument) for argument in node.args], 'equationIds': equation_ids,
                'evaluate': [self.numeric._compilar(self._ast(argument), 'regime branch') for argument in node.args]})
        signature, _ = self._regime_event_state(0., self.initial_state)
        for regime, (_, _, active) in zip(self.regimes, signature[len(self.closures):]):
            regime['initialBranch'] = active
        self.event_state = self._regime_event_state
        # C6-R1: place each located change on the integrated path, not on one step's interpolant
        # (core/solvers/integrador.py, _refine_change). Opt-in, so models without min/max are unchanged.
        self.refine_signature_events = True

    def _regime_event_state(self, t, state):
        signature, margins = (self._closure_event_state(t, state) if self.closures else ((), []))
        signature, margins = list(signature), list(margins)
        for regime in self.regimes:
            values = [float(function(t, state)) for function in regime['evaluate']]
            if not all(math.isfinite(value) for value in values):
                raise Detencion('derived_nonfinite', 'A branch of ' + regime['id'] + ' is non-finite.')
            order = sorted(range(len(values)), key=lambda k: values[k], reverse=regime['function'] == 'max')
            scale = max(abs(value) for value in values)
            gap = abs(values[order[1]] - values[order[0]])
            signature.append(('regime', regime['id'], order[0]))
            margins.append(gap / scale if scale > 0 else 0.)
        return tuple(signature), margins

    def regime_publication(self):
        return [{key: value for key, value in regime.items() if key != 'evaluate'} for regime in self.regimes]

    # --- package closures (FD-1 to FD-4, F5-C2) -----------------------------------------------------
    def _package_closures(self, volumes):
        from .derived_closure import PackageClosure, RigidVapourClosure
        self.closures = [(RigidVapourClosure.of if self.thermal_reaction and RigidVapourClosure.applies(self, volume) else PackageClosure)(self, volume)
                         for volume in volumes]
        self.closure_quantities = [q for closure in self.closures for q in closure.outputs]
        reverse = {value: key for key, value in self.quantities.items()}
        kinetic = (self.model['motores'].get('kineticReactions') or {}).get('volumes', {})
        for closure in self.closures:
            if closure.owner in kinetic and closure.anchor is None:
                raise LoweringError('formation_reference_required', 'Reacting package volumes need a recorded formation reference so that caloric energies carry the reaction heat.')
            values = dict(closure.constants)
            for inlet in closure.inlets.values():
                values.update(inlet['values'])
            for q, value in values.items():
                if q in self.parameter_symbols:
                    # A declared molar mass (for example a kinetic datum) must agree with the package.
                    if q in closure.constants and math.isclose(float(self.parameter_values[self.parameter_symbols[q]]), value, rel_tol=1e-9):
                        continue
                    code = 'inconsistent_molar_mass' if q in closure.constants else 'package_value_bound'
                    raise LoweringError(code, 'This quantity is supplied by the selected package; a datum cannot replace or contradict it: ' + str(q))
                parameter = sp.Symbol('package_' + hashlib.sha256(sp.srepr(q).encode()).hexdigest()[:12], real=True)
                self.parameter_symbols[q] = parameter
                self.parameter_values[parameter] = sp.Float(value, 17)
                self.ids[parameter] = str(parameter)
                self.parameter_records.append({'id': reverse.get(q, str(q)), 'dataId': 'package:' + closure.package,
                                               'value': float(value), 'unit': self._unit(q), 'source': 'package'})
                self.replacements[q] = parameter
            for q in closure.outputs:
                if q not in reverse:
                    raise LoweringError('missing_quantity', 'The thermodynamic graph lacks the closure quantity ' + str(q))
                self.ids[q] = reverse[q]

    def _closure_identity(self, residual):
        """True when a residual vanishes through the recorded definitions among closure outputs.

        The instantiated phase molar mass M^k = sum_i x_i^k M_i and liquid volume V^L = n^L v^L are
        graph definitions that every package state satisfies; an operation that relies on them (for
        example the sum of phase-donor relations) is a consequence, not a new constraint.
        """
        identities = {}
        for closure in getattr(self, 'closures', []):
            prefix = 'thermodynamics.' + closure.owner + '.'
            for key in [prefix + 'phase-molar-mass-' + label for label in closure.phases] + [prefix + 'liquid-volume']:
                if key in self.graph.nodes:
                    equation = self.graph.nodes[key].equation
                    identities[equation.lhs] = self._expand(equation.rhs)
        if not identities:
            return False
        return sp.cancel(sp.together(self._normalize(residual.xreplace(identities)))) == 0

    def closure_values(self, t, state):
        return np.concatenate([closure.evaluate(t, state)[0] for closure in self.closures])

    def _closure_initialization(self, initial, pending):
        from .derived_closure import numeric_value
        for closure in self.closures:
            if closure.energy not in pending:
                continue
            temperature_id = next((qid for qid, q in self.quantities.items() if q == closure.T), None)
            data = self.selection['initialValues'].get(temperature_id)
            if data is None:
                raise LoweringError('missing_initialization', 'Give the initial energy inventory or the initial temperature of package volume ' + closure.owner + '.')
            amounts = [numeric_value(self, q, initial) for q in closure.amounts]
            mechanical = numeric_value(self, closure.mechanical, initial)
            if None in amounts or mechanical is None:
                raise LoweringError('missing_initialization', 'The initial package amounts and mechanical datum must be determined before the energy inventory of ' + closure.owner + '.')
            energy = closure.initial_energy(amounts, mechanical, float(self._datum(data, {'Theta': 1})))
            initial[closure.energy] = sp.Float(energy, 17)
            pending.remove(closure.energy)

    @staticmethod
    def _reject_feed(owner, code, message):
        error = LoweringError(code, message)
        error.diagnostics[0].update(path='motores.derivedExecution.feedTemperatures.' + owner, stage='initialization')
        raise error

    def _feed_temperatures(self):
        """F5 item 3: the declared feed-temperature data, admitted for coupled equilibrium regions only.

        A feed temperature replaces the energy datum. Both together, or a datum of
        the closure temperature (the coupled equilibrium temperature at t0, not the
        feed), would overdetermine the initial state."""
        feeds = self.selection.get('feedTemperatures', {})
        regions = {closure.owner: closure for closure in self.closures} if self.is_dae and self.thermal_reaction else {}
        fixed = {self._quantity(qid) for qid in self.selection['initialValues']}
        for owner in feeds:
            if owner not in regions:
                self._reject_feed(owner, 'reaction_feed_temperature_unsupported', 'A feed temperature initializes a thermally coupled '
                                  'equilibrium region (its own package closure and energy balance); ' + owner + ' is not one.')
            competing = [str(q) for q in (regions[owner].energy, regions[owner].T) if q in fixed]
            if competing:
                self._reject_feed(owner, 'reaction_feed_temperature_competing', 'The feed temperature determines the initial energy and, through the '
                                  'coupled equilibrium, the initial temperature; remove the initial datum of ' + ', '.join(competing) + '.')
        return feeds

    def _feed_initialization(self, closure, data, initial, pending):
        """H(0) = H(T_f, P, n_ref), or U(0) = U(T_f, V, n_ref) in a rigid region, of the
        region's recorded closure (F5 items 3 and 4).

        The recorded balances of a closed, adiabatic region, dH/dt = 0 (isobaric) or
        dU/dt = 0 (rigid) and db/dt = 0, carry the unreacted feed's energy into the
        equilibrated state at t0. The extents and T(0) then follow from the coupled solve."""
        from .derived_closure import numeric_value
        owner = closure.owner
        entry = self.model['motores']['equilibriumReactions']['volumes'][owner]
        references = [self._quantity(qid) for qid in entry['referenceIds']]
        if closure.energy not in pending:
            self._reject_feed(owner, 'reaction_feed_temperature_competing', 'A selected initial relation already determines ' + str(closure.energy) + '.')
        coordinates = {closure.energy}.union(*(self._expand(q).atoms(sp.core.function.AppliedUndef) for q in references))
        for q in sorted(coordinates, key=str):
            rate = self.rates.get(sp.Derivative(q, self.time))
            if rate is None or sp.simplify(si_magnitude(self._expand(rate)).subs(self.parameter_values)) != 0:
                self._reject_feed(owner, 'reaction_feed_region_not_isolated', 'The feed energy is carried into the initial state only by a closed, adiabatic, '
                                  'isobaric or rigid region; the recorded balance of ' + str(q) + ' does not reduce to a zero rate.')
        amounts = [numeric_value(self, q, initial) for q in references]
        mechanical = numeric_value(self, closure.mechanical, initial)
        if None in amounts or mechanical is None:
            self._reject_feed(owner, 'missing_initialization', 'The unreacted reference inventory and the pressure (or rigid volume) must be determined at t0.')
        if any(n < 0 for n in amounts) or not sum(amounts) > 0:
            self._reject_feed(owner, 'reaction_feed_inventory_invalid', 'The unreacted reference inventory must be nonnegative with a positive total: '
                              + ', '.join('%.9g' % n for n in amounts) + ' mol.')
        try:
            temperature = float(self._datum(data, {'Theta': 1}))
            self._declared_feed(closure, amounts, temperature)
            energy = closure.initial_energy(amounts, mechanical, temperature)
            # Same admission as a run state: the declared phase must be the stable
            # state of the feed, and the closure must return the declared T_f.
            _, values = closure._single(amounts, energy, mechanical, 'initialization')
        except LoweringError as error:
            for row in error.diagnostics:
                row.update(path='motores.derivedExecution.feedTemperatures.' + owner, stage='initialization')
            raise
        if abs(values['T'] - temperature) > 1e-6:
            self._reject_feed(owner, 'invalid_initialization', 'The package closure does not reproduce the feed temperature of ' + owner + '.')
        initial[closure.energy] = sp.Float(energy, 17)
        pending.remove(closure.energy)
        rigid = closure.mechanical == closure.V   # the feed pressure is then n_ref R T_f / V, not a datum
        self.feed_initialization.append({
            'volumeId': owner, 'temperatureDataId': data, 'feedTemperatureSI': temperature,
            'pressureSI': float(values['P'] if rigid else mechanical), **({'rigidVolumeSI': float(mechanical)} if rigid else {}),
            'referenceInventory': [{'quantityId': qid, 'species': cas, 'amountSI': float(n)}
                                   for qid, cas, n in zip(entry['referenceIds'], entry['species'], amounts)],
            'energyQuantityId': self.ids[closure.energy], 'initialEnergySI': float(energy),
            'premise': 'The reference inventory n_ref(0) (zero extent) is taken as the actual feed at T_f. A feed that already contains '
                       'product has another ' + ('U' if rigid else 'H') + '(0): record it in the reference amounts of the Model.'})

    def _declared_feed(self, closure, amounts, temperature):
        """Compare n_ref(0) and T_f with the volume's own declared initial state, when the Model has one.

        The conserved coordinates alone cannot distinguish the unreacted inventory from a
        partly reacted feed. `inicial: {tipo: "por_datos"}` declares no state. The caller
        locates a missing or invalid datum at the feed temperature."""
        volume = next(v for v in self.model['volumenes'] if v['id'] == closure.owner)
        initial = volume.get('inicial', {})
        text = lambda values: ', '.join('%.9g' % n for n in values)
        declared = initial.get('cantidades')
        if declared is not None:
            molar = declared['base'] == 'molar'
            masses = [1.] * len(closure.molar_masses) if molar else closure.molar_masses
            feed = []
            for component, molar_mass in zip(volume['componenteIds'], masses):
                data = declared['datoIds'].get(str(component))
                if data is None:
                    self._reject_feed(closure.owner, 'missing_initialization', 'The declared initial amounts of the volume do not include component '
                                      + str(component) + '.')
                feed.append(float(self._datum(data, {'N': 1} if molar else {'M': 1})) / molar_mass)
            # A mass is usually typed with four or five figures (0.06005 kg of acetic acid is 1 mol within 4e-5).
            if any(abs(a - b) > (1e-6 if molar else 1e-4) * sum(amounts) for a, b in zip(feed, amounts)):
                self._reject_feed(closure.owner, 'reaction_feed_inventory_mismatch', 'The declared initial amounts of the volume, [' + text(feed)
                                  + '] mol' + ('' if molar else ' (from the declared masses and the package molar masses [' + text(masses) + '] kg/mol)')
                                  + ', are not the reference inventory [' + text(amounts) + '] mol whose temperature is T_f. Record the actual feed in '
                                  'the reference amounts (n_k = n_k0 + xi for the extent species), or correct the declared amounts.')
        energy = initial.get('energia')
        if energy is not None and energy['tipo'] == 'T':
            value = float(self._datum(energy['datoId'], {'Theta': 1}, absolute=False))
            if abs(value - temperature) > 1e-6:
                self._reject_feed(closure.owner, 'reaction_feed_temperature_mismatch', 'The declared initial temperature of the volume, %.9g K, is not the '
                                  'feed temperature %.9g K of the same inventory. Correct one of the two data.' % (value, temperature))

    def _closure_admission(self):
        if not self.closures:
            return
        state = self.initial_state
        for closure in self.closures:
            row, values = closure.evaluate(0., state, 'initialization')
            temperature_id = next((qid for qid, q in self.quantities.items() if q == closure.T), None)
            data = self.selection['initialValues'].get(temperature_id)
            if data is not None and abs(values['T'] - float(self._datum(data, {'Theta': 1}))) > 1e-6:
                raise LoweringError('invalid_initialization', 'The package closure does not reproduce the initial temperature datum of ' + closure.owner + '.')
            reason = closure.admits(values['phase_set'])
            if reason:
                raise LoweringError('invalid_initial_domain', reason)
            closure.initial_signature = tuple(values['phase_set'])
            closure.event_margins(0., state)
        self.event_state = self._closure_event_state
        self.admite = self._closure_admite

    def _closure_event_state(self, t, state):
        signature, margins = [], []
        for closure in self.closures:
            phase_set, rows = closure.event_margins(t, state)
            signature.append((closure.owner, tuple(phase_set)))
            margins.extend(rows)
        return tuple(signature), margins

    def _closure_admite(self, signature):
        for (owner, phase_set), closure in zip(signature, self.closures):
            reason = closure.admits(phase_set)
            if reason:
                return reason
        return None

    def dominio(self, t, state):
        if getattr(self, 'dae', None) is not None:
            # The integrator's first check of a (re)started state; see _admit_time_inputs.
            self._admit_time_inputs(state)
        return self.numeric.dominio(t, state)

    def describir_dominio(self, index):
        return self.numeric.describir_dominio(index)

    @property
    def interior_margins(self):
        """The margins of recorded premises, which the integrator also reads inside each accepted step."""
        return sorted(self.premises)

    def margins_inside(self, t, state):
        """`dominio` for a reading that the run itself does not need: later evaluations are not affected."""
        with undisturbed(self.closures):
            return self.dominio(t, state)

    def rhs_inside(self, t, state):
        with undisturbed(self.closures):
            return self.rhs(t, state)

    def prescribed_boundary(self):
        """First excluded zero of a prescribed polynomial validity margin.

        This locates a boundary of the replayed condition, independently of the
        ODE state. State-dependent/nonpolynomial margins retain runtime checks.
        Prefer explicit domains (collected last) over duplicate algebraic guards.
        """
        boundaries = []
        for expression, strict, key, label in reversed(self.margins):
            expression = expression.subs(self.parameter_values)
            if not strict or expression.free_symbols != {self.time} or not expression.is_polynomial(self.time):
                continue
            roots = sp.solveset(expression, self.time, domain=sp.Interval(0, self.tf))
            if not isinstance(roots, sp.FiniteSet):
                continue
            boundaries.extend((float(root), key, label) for root in roots
                              if root.is_real is True and root.is_finite is True and 0 < root <= self.tf)
        return min(boundaries, key=lambda row: row[0]) if boundaries else None


def resolve(model):
    system = DerivedSystem(model)
    return resolve_system(system)


def _closure_publication(system, times, values):
    """Closure outputs and fresh package certificates at the published samples."""
    rows = [[closure.evaluate(t, row, 'publication') for closure in system.closures] for t, row in zip(times, values)]
    series, verifications = [], []
    for index, closure in enumerate(system.closures):
        for position, q in enumerate(closure.outputs):
            series.append(serie('closure.' + closure.owner + '.' + system.ids[q], str(q), system._unit(q), ['t'],
                                [float(sample[index][0][position]) for sample in rows]))
        certificates = [sample[index][1]['certificate'] for sample in rows]
        if closure.single:
            value = max([c['residual'] / c['scale'] for c in certificates] or [0.])
            verifications.append({'id': 'thermodynamics.closure.' + closure.owner, 'valor': value, 'tolerancia': 1e-9,
                'descripcion': 'Single-phase package temperature reconstruction: |E(T) - E| / max(|E|, 1 J) at published samples; stability of the declared phase was tested at every evaluation.'})
            from .derived_closure import declared_volume_row
            row = declared_volume_row(closure, [sample[index][1] for sample in rows])
            verifications.extend([row] if row else [])
        else:
            value = max([c['ratio'] for c in certificates] or [0.])
            verifications.append({'id': 'thermodynamics.closure.' + closure.owner, 'valor': value if all(c['certified'] for c in certificates) else max(value, 2.),
                'tolerancia': 1., 'descripcion': 'Largest package-certificate residual divided by its tolerance (fresh equilibrium, balance and stability checks) at published samples.'})
    system.reaction_limits = []
    kinetic = (system.model['motores'].get('kineticReactions') or {}).get('volumes', {})
    if times:
        from .derived_closure import not_measured, reaction_limit
        for closure in system.closures:
            if closure.owner in kinetic:
                row, detail = reaction_limit(system, closure, times, values)
                # A volume the check does not cover has no row: the result publishes that it was not
                # measured, with the reason, instead of leaving the check out (review of 59836739, N6).
                verifications.append(row if row is not None else
                                     not_measured(detail, 'reactions.equilibrium_limit.' + closure.owner))
                system.reaction_limits.append(detail)
    return series, verifications


def resolve_system(system):
    """The shared solver protocol; reusable by reference tests without reauthoring."""
    study = system.model['estudio']; runtime = system; initial = system.initial(); final = system.tf
    tolerance = system.numeric.atol
    if system.scaled is not None:
        runtime = system.scaled; initial = runtime.initial(); final = runtime.tf
        tolerance = np.tile(runtime.atol, 2)
        # The existing scaled RHS already maps the original domains; preserve
        # strict derived guards at every physical RHS evaluation as well.
        runtime.physical.rhs = system.rhs
    requested_times = np.linspace(0, final, study['muestras'])
    time_scale = system.scaled.time_scale if system.scaled is not None else 1
    boundary = system.prescribed_boundary()
    integration_final = final
    if boundary is not None:
        # A strict endpoint may have no finite state (e.g. rho at V=0).
        # Retain requested samples strictly before it; never extrapolate a
        # state to the algebraically located boundary or invent an epsilon.
        integration_final = max(float(t) for t in requested_times if t*time_scale < boundary[0])
    trajectory = (integrar(runtime, initial, integration_final, rtol=study['rtol'], atol=tolerance,
                           max_step=final/(study['muestras']-1), metodo=system.method)
                  if integration_final > 0 else Trayectoria(y_fin=initial))
    stop = None
    if boundary is not None and trajectory.detenida is None and trajectory.t_fin == integration_final:
        time, key, condition = boundary
        message = f'Prescribed strict validity boundary at t = {time:.12g} s: {condition}. Only samples before the excluded endpoint are published; no endpoint state is asserted.'
        trajectory.detenida = Detencion('derived_validity', message)
        trajectory.eventos.append(('derived_validity', time/time_scale, None, None, message))
        stop = {'code': 'derived_validity', 'equationId': key, 'condition': condition,
                'time': time, 'lastValidTime': trajectory.t_fin*time_scale}
    return publish_trajectory(system, trajectory, requested_times, stop)


def premise_stop(trajectory, time_scale=1):
    """`procedencia.stop` of a run stopped by a recorded premise, or None."""
    premise = getattr(trajectory.detenida, 'premise', None)
    end = float(trajectory.t_fin*time_scale)
    return premise and {'code': trajectory.detenida.codigo, **premise, 'time': end, 'lastValidTime': end}


def publish_trajectory(system, trajectory, requested_times, stop=None, timeline=None, rows=None):
    """Publish an integrated trajectory as a result set (Demo 0.3 C7 split: integration is `resolve_system`'s part).

    `rows` is an optional list of `(time, state)` that replaces the sampling of `requested_times`; a run session
    passes it so that an action instant carries its left then its right state. `timeline` is the run record
    `{'horizon', 'actions': [{t, quantityId, value, unit, origin}], 'termination': {reason, tEnd}}`: it is published
    as `procedencia.runTimeline`, its events are added, and its identity is bound into `procedencia.firma`. The
    compilation report keeps the formulation signature, which the evidence blocks (nonlinear, DAE) are checked against."""
    runtime = system.scaled if system.scaled is not None else system
    time_scale = system.scaled.time_scale if system.scaled is not None else 1
    if rows is None:
        times, raw = trajectory.sample(float(t) for t in requested_times if t <= trajectory.t_fin)
    else:
        times = [float(t) for t, _ in rows]
        raw = [row for _, row in rows]
    if system.scaled is not None:
        physical_times = [t*runtime.time_scale for t in times]
        values = [row[:runtime.size]*runtime.state_scales for row in raw]
    else:
        physical_times = times; values = raw
    solved = None
    nonlinear_failure = None
    if system.nonlinear:
        solved = []
        system.algebraic_block.forget()  # Published samples are solved again, never read from the integration.
        for t, row in zip(physical_times, values):
            try:
                candidate = system.solve_algebraic(t, row)
                if system.dae:
                    system._validate_dae_accepted(t, row, publication=True)
                for _, _, _, function in system.numeric.observables:
                    if not math.isfinite(float(function(t, row))):
                        raise ValueError('A selected reconstruction is nonfinite at publication.')
                solved.append(candidate)
            except (ArithmeticError, ValueError) as error:
                failure = NonlinearError('nonlinear_nonfinite', str(error), **system.algebraic_block.location(t, 'publication'))
                trajectory.detenida = Detencion(failure.code, str(failure))
                nonlinear_failure = [failure.diagnostic]
                break
            except Detencion as error:
                trajectory.detenida = error
                nonlinear_failure = getattr(error, 'diagnostics', [])
                break
        count = len(solved)
        physical_times, values, raw = physical_times[:count], values[:count], raw[:count]
        if nonlinear_failure is None and trajectory.detenida is not None:
            nonlinear_failure = getattr(trajectory.detenida, 'diagnostics', [])
    series = [serie('campo.'+identity, str(q), system._unit(q), ['t'], [float(row[i]) for row in values])
              for i, (identity, q) in enumerate(zip(system.state_ids, system.states))]
    if system.scaled is not None:
        series.extend(serie('transformed.'+system.scaled.fields[i], str(q), '1', ['t'], [float(row[i]) for row in raw])
                      for i, q in enumerate(system.states))
    for key, label, unit, function in system.numeric.observables:
        series.append(serie('observable.'+key, label, unit, ['t'], [float(function(t, row)) for t, row in zip(physical_times, values)]))
    verifications = []
    if getattr(system, 'closures', None):
        series_closure, verifications_closure = _closure_publication(system, physical_times, values)
        series.extend(series_closure); verifications.extend(verifications_closure)
    if system.algebraic_block is not None:
        if solved is None:
            solved = [system.solve_algebraic(t, row) for t, row in zip(physical_times, values)]
        for index, (q, selection) in enumerate(zip(system.algebraic_quantities, system.algebraic_rows)):
            series.append(serie('observable.'+selection['quantityId'], str(q), system._unit(q), ['t'],
                                [float(z[index]) for z, _ in solved]))
        if system.nonlinear:
            for index, selection in enumerate(system.algebraic_rows):
                equation = system._equation(selection['equationId']).equation
                residuals = [system.algebraic_block.residual(t, *row[:system.size], *z)[index]
                             for t, row, (z, _) in zip(physical_times, values, solved)]
                series.append(serie('algebraic.residual.'+selection['equationId'], 'Original algebraic residual',
                                    system._unit(equation.lhs), ['t'], residuals))
        if solved:
            verifications.append({'id': 'algebraic.scaled_residual' if system.nonlinear else 'algebraic.backward_error',
                'valor': max(error for _, error in solved),
                'tolerancia': system.selection['nonlinear']['residualTolerance'] if system.nonlinear else 64*np.finfo(float).eps,
                'descripcion': 'Original SI residual divided by declared row scales; not a thermodynamic certificate.' if system.nonlinear else 'Original SI algebraic residual divided componentwise by |A||z|+|b| at published samples; not a thermodynamic certificate.'})
    for index, (selection, inventory, _, scale) in enumerate(system.checks):
        function = system.numeric._compilar(system._ast(inventory), 'conservation inventory')
        first = function(0.0, system.initial_state)
        if not values:
            continue
        residual = max(abs(float(function(t, row)-first-row[system.size+index])) for t, row in zip(physical_times, values)) / float(scale)
        verifications.append({'id': 'conservation.'+selection['equationId'], 'valor': residual, 'tolerancia': 1e-6,
                              'descripcion': 'Selected inventory change minus its integrated net rate, divided by the declared physical scale.'})
        series.append(serie('budget.'+selection['equationId'], 'Integrated net-rate budget', system._unit(inventory), ['t'], [float(row[system.size+index]) for row in values]))
        series.append(serie('inventory.'+selection['equationId'], 'Reconstructed dependent inventory', system._unit(inventory), ['t'], [float(function(t, row)) for t, row in zip(physical_times, values)]))
    events = []
    for code, t, before, after, message in trajectory.eventos:
        time = t*(system.scaled.time_scale if system.scaled is not None else 1)
        if code == 'cambio_firma' and (getattr(system, 'closures', None) or getattr(system, 'regimes', None)):
            # Demo 0.3 C6: closure entries come first; regime entries follow.
            closures = len(getattr(system, 'closures', None) or ())
            regimes = {regime['id']: regime for regime in getattr(system, 'regimes', None) or ()}
            for previous, current in zip(before[closures:], after[closures:]):
                if previous != current:
                    regime = regimes[previous[1]]
                    events.append(evento('regime_change', 't', time, regime['latex'] + ': ' + regime['arguments'][previous[2]]
                                         + r' \to ' + regime['arguments'][current[2]], 'regime:' + regime['id']))
            for (owner, previous), (_, current) in zip(before[:closures], after[:closures]):
                for phase in sorted(set(current) - set(previous)):
                    events.append(evento('aparicion_fase', 't', time, phase + ' appears', 'volumen:' + owner))
                for phase in sorted(set(previous) - set(current)):
                    events.append(evento('desaparicion_fase', 't', time, phase + ' disappears', 'volumen:' + owner))
        else:
            events.append(evento(code, 't', time, message))
    signature = system.report['signature']
    stop = stop or premise_stop(trajectory, time_scale)
    partial = bool(trajectory.detenida)
    if timeline is not None:
        from core.resultados.run_timeline import run_timeline, timeline_events
        document = run_timeline(timeline['horizon'], timeline['actions'], timeline['termination']['reason'], timeline['termination']['tEnd'])
        signature = hashlib.sha256(json.dumps([system.report['signature'], document], sort_keys=True).encode()).hexdigest()
        events.extend(timeline_events(document, 't'))
        partial = partial or document['termination']['reason'] != 'completed'
    from .premise_margins import dynamic_margins
    margins = dynamic_margins(system, physical_times, values, runtime, trajectory, time_scale)  # last: it evaluates the guards again
    from .result_notices import boiling, document as notice_document
    notices = notice_document(boiling(getattr(system, 'closures', None), physical_times, values))
    return conjunto(system.model['id'], system.model['nombre'], 'fallido' if not values else 'parcial' if partial else 'resuelto',
        {'motor': 'rage.compilador.derived', 'metodo': system.method, 'firma': signature,
         'compilation': system.report, 'pasos': trajectory.pasos, 'rechazos': trajectory.rechazos,
         **({'runTimeline': document} if timeline is not None else {}),
         **({'nonlinearDiagnostics': {'version': 1, 'method': 'damped_newton',
             'sourceSignature': system.selection['sourceSignature'], 'settings': system.selection['nonlinear'],
             'evaluatedSolves': system.algebraic_block.calls, 'lastEvaluation': system.algebraic_block.last,
             'failures': nonlinear_failure or [], 'publishedSamples': len(values),
             'scope': 'Local regular roots; finite probes do not establish global uniqueness.'}} if system.nonlinear else {}),
         **({'daeDiagnostics': system.dae.evidence()} if system.dae else {}),
         **({'thermodynamicClosures': [closure.describe() for closure in system.closures],
             'reactionEquilibrium': getattr(system, 'reaction_limits', [])} if getattr(system, 'closures', None) else {}),
         **({'regimes': system.regime_publication()} if getattr(system, 'regimes', None) else {}),
         **({'stop': stop} if stop is not None else {}),
         **margins, **notices,
         **({'mensaje': str(trajectory.detenida)} if trajectory.detenida else
            {'mensaje': 'The operator stopped the run.'} if partial else {})},
        [eje('t', 'Physical time', 'tiempo', 's', physical_times)], series, events, verifications, modeloId=system.model['id'])
