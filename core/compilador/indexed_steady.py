"""Internal zero-accumulation specialization of the connected dynamic system.

Each stage uses the common version-5 Transform for admission and defaults.
Network residuals are the connected original rates, never separately authored
steady equations. Common-result and HTTP publication are separate consumers.
"""
import numpy as np
import sympy as sp

from core.modelo.steady_transform import prepare_steady_transform
from core.solvers import Detencion
from core.solvers.centered import averaged, centered
from core.solvers.nonlinear import solve, NonlinearError
from .indexed_network import IndexedDerivedSystem, _failure
from .rotor_admission import rigid_rotors
from .steady import SteadySystem
from .steady_stability import assess


class IndexedSteadySystem:
    rotors = False   # whether any stage has a rigid rotor

    def __init__(self, model, *, linear_solver='auto', dynamic=None):
        self.dynamic = dynamic or IndexedDerivedSystem(model, linear_solver=linear_solver)
        from core.mathematics.preparation import enabled
        from .template_lowering import bind_steady_defaults, steady_plan
        if enabled() and hasattr(self.dynamic,'template_systems'):
            plans = {key:steady_plan(source) for key,source in self.dynamic.template_systems.items()}
            pairs = [bind_steady_defaults(*plans[row['template']],row) for row in self.dynamic.expansion['stages']]
            self.transforms = [pair[0] for pair in pairs]
            self.stages = [pair[1] for pair in pairs]
        else:
            self.transforms = [prepare_steady_transform(stage.model) for stage in self.dynamic.stages]
            self.stages = [SteadySystem(row['model']) for row in self.transforms]
        self.rotors = any(rigid_rotors(stage) for stage in self.dynamic.stages)
        self.indices = []
        self.invariant_records = []
        initial = self.dynamic.initial()
        for j, (dynamic_stage, steady_stage) in enumerate(zip(self.dynamic.stages, self.stages)):
            # Finding J-6: a stage-local steady transform binds an individually invariant state (its rate is
            # exactly zero) to its initial datum. Connected, that state is projected out only when its
            # connected rate is still exactly zero (connections replace boundary data that may enter it) and
            # its bound value is the value the connected state carries.
            invariants = steady_stage.selection.get('invariants', {})
            path = 'indexSet.stages.' + str(j+1)
            if (steady_stage.selection['unknowns'] != [q for q in dynamic_stage.state_ids if q not in invariants]
                    or any(q not in dynamic_stage.state_ids for q in invariants)):
                raise _failure('index_network_unsupported_steady_invariants',
                    'Connected invariant projection requires a separate admission proof.', path)
            bound = {row['quantityId']: row for row in getattr(steady_stage, 'invariant_records', [])}
            for k, qid in enumerate(dynamic_stage.state_ids):
                position = self.dynamic.offsets[j] + k
                if qid not in invariants:
                    self.indices.append(position)
                    continue
                rate = self.dynamic.expressions[position]
                record = bound.get(qid)
                if record is None and invariants[qid] == dynamic_stage.selection['initialValues'].get(qid):
                    # A template-bound steady stage keeps the selection, not the records: the invariant is bound to
                    # the same datum that initializes the connected state, so the values are one datum.
                    record = {'quantityId': qid, 'dataId': invariants[qid], 'value': float(initial[position])}
                if sp.cancel(rate) != 0 or record is None or not np.isclose(initial[position], record['value'], rtol=1e-12, atol=0.):
                    raise _failure('index_network_unsupported_steady_invariants',
                        'A connected individually invariant state needs an identically zero connected rate and its bound initial value.',
                        path + '.' + qid)
                self.invariant_records.append({'stage': j+1, **record, 'connectedRate': '0'})
        self.seed = np.concatenate([stage.seed for stage in self.stages])
        self.bounds = np.concatenate([stage.bounds for stage in self.stages])
        self.scales = np.concatenate([stage.scales for stage in self.stages])
        self.residual_scales = np.concatenate([stage.residual_scales for stage in self.stages])
        self.linear_policy = dict(self.dynamic.linear_policy)

    def state(self, values):
        state = self.dynamic.initial()
        state[self.indices] = values
        return state

    def residual(self, values):
        try:
            return self.dynamic.rhs(0., self.state(values))[self.indices]
        except Detencion as error:
            # Newton probes use the nonlinear protocol, not temporal stops.
            # A failed probe is not a replacement for the primary seed solve.
            raise ValueError(str(error)) from error

    def phase_jacobian(self, values, columns=None):
        """The Jacobian that judges a root: each slope is taken inside the phase that is there."""
        return self.jacobian(values, columns=columns, within_phase=True)

    def jacobian(self, values, *, columns=None, within_phase=False):
        count = len(self.scales) if columns is None else columns
        if self.linear_policy['selected'] == 'sparse':
            try:
                return self.dynamic.block_jacobian(0., self.state(values), within_phase)[self.indices, :][:, self.indices[:count]]
            except Detencion as error:
                raise ValueError(str(error)) from error
        # Independent dense reference: perturb the global residual, preserving
        # the established finite-difference step and physical variable scales.
        columns = []
        base = self.residual(values) if within_phase else None
        for j, scale in enumerate(self.scales[:count]):
            step = 1e-6 * max(abs(values[j]), scale)
            lower, upper = self.bounds[j]
            if values[j]-step >= lower and values[j]+step <= upper:
                column = (centered(self.residual, values, j, step, base, self.residual_scales) if within_phase
                          else averaged(self.residual, values, j, step))
            else:
                up, down = np.asarray(values).copy(), np.asarray(values).copy()
                # Second-order inward stencil at a declared bound. Never
                # evaluate negative inventories or clip the Newton iterate.
                direction = 1 if upper-values[j] >= values[j]-lower else -1
                room = upper-values[j] if direction == 1 else values[j]-lower
                step = min(step, room/2)
                if step <= 0 or values[j]+direction*step == values[j]:
                    raise ValueError('No representable Jacobian perturbation inside the declared bounds.')
                if base is None:
                    base = self.residual(values)
                up[j] += direction*step
                down[j] += direction*2*step
                column = direction*(-3*base + 4*self.residual(up) - self.residual(down))/(2*step)
            columns.append(column)
        return np.asarray(columns).T

    def admissible(self, values):
        admitted = self._admitted(values)
        if not admitted:
            self.rejected = np.array(values, dtype=float)
        return admitted

    def _admitted(self, values):
        try:
            state = self.state(values)
            margins = self.dynamic.dominio(0., state)
            if any(not np.isfinite(v) or v < 0 or strict and v == 0
                   for v, (_, strict, _, _) in zip(margins, self.dynamic.guards)):
                return False
            return self.dynamic.admite(self.dynamic.firma(0., state)) is None
        except (Detencion, ArithmeticError, ValueError):
            return False

    def _violation(self, error):
        """The recorded limit behind a rejected steady solution, with its instance; None when no limit rejected it."""
        from .premise_margins import name_solver_bound, network_violation
        blocked = getattr(error, 'blocked', None)
        if blocked is not None:
            name_solver_bound(error, self.dynamic, self.indices[blocked[0]])
            return None
        if error.code not in ('nonlinear_invalid_seed', 'nonlinear_domain') or self.rejected is None:
            return None
        try:
            return network_violation(self.dynamic, self.state(self.rejected))
        except (Detencion, ArithmeticError, ValueError):
            return None

    def _names(self):
        rows = [f"{row.get('instanceId') or row['index']}:{q}" for row, stage in zip(self.dynamic.expansion['stages'], self.dynamic.stages)
                for q in [*map(str, stage.states), *['']*(len(stage.initial())-stage.size)]]
        return [rows[i] for i in self.indices]

    def _undetermined(self):
        """What a singular Jacobian at the seed leaves free, when the model has a rotor."""
        if not self.rotors:
            return ''
        matrix = self.jacobian(self.seed)
        matrix = np.asarray(matrix.toarray() if hasattr(matrix, 'toarray') else matrix)*self.scales/self.residual_scales[:, None]
        _, values, vectors = np.linalg.svd(matrix)
        if not values[-1] < 1e-8*values[0]:
            return ''
        k = int(np.argmax(np.abs(vectors[-1])))
        speeds = [f'{name} = {value:.6g} 1/s' for name, value in zip(self._names(), self.seed) if ':omega__' in name]
        return f' At the initial values ({", ".join(speeds)}) the balances do not determine {self._names()[k]}. A rotor at rest moves no liquid: start from a nonzero speed.'

    def solve(self, *, continuation=True, progress=None):
        from .premise_margins import name_rejection
        self.rejected = None
        try:
            return self._solve(continuation=continuation, progress=progress)
        except NonlinearError as error:
            name_rejection(error, self._violation(error))
            if error.code == 'nonlinear_singular_jacobian':
                error.diagnostic['message'] = error.diagnostic.get('message', str(error)) + self._undetermined()
                error.args = (error.diagnostic['message'],)
            raise

    def _solve(self, *, continuation, progress):
        settings = self.stages[0].config
        keys = ('residualTolerance', 'stepTolerance', 'maxIterations', 'maxBacktracks')
        if any(any(stage.config[key] != settings[key] for key in keys) for stage in self.stages):
            raise _failure('index_network_incompatible_settings',
                'Stage Newton tolerances and iteration limits must agree.', 'indexSet.templates')
        options = dict(residual_tolerance=settings['residualTolerance'],
            step_tolerance=settings['stepTolerance'], max_iterations=settings['maxIterations'],
            max_backtracks=settings['maxBacktracks'], linear_solver=self.linear_policy['selected'])
        try:
            root, evidence = solve(self.residual, self.jacobian, self.seed, self.bounds,
                self.scales, self.residual_scales, admissible=self.admissible,
                root_jacobian=self.phase_jacobian, **options)
        except NonlinearError as initial_failure:
            eligible = ('nonlinear_domain', 'nonlinear_line_search', 'nonlinear_iteration_limit',
                        'nonlinear_stagnation', 'nonlinear_nonfinite')
            if not continuation or len(self.stages) < 2 or initial_failure.code not in eligible:
                raise
            # A prefix is a closed residual subsystem only for a forward
            # coupling graph. Never discard upstream feedback or a loop.
            for end in self.dynamic.offsets[1:-1]:
                if any(row < end <= column for row, column in self.dynamic.block_jacobian.edges):
                    raise initial_failure
            current = self.seed.copy()
            steps = []
            size = 0
            if progress is not None:
                progress({'phase':'continuation', 'initialFailure':initial_failure.diagnostic})
            for count, stage in enumerate(self.stages, 1):
                transferred = False
                expansion = getattr(self.dynamic, 'expansion', {}).get('stages', [])
                if count > 1 and expansion:
                    previous, added = expansion[count-2:count]
                    if previous['template'] == added['template'] and len(self.stages[count-2].seed) == len(stage.seed):
                        previous_ids = {v:k for k,v in previous['provenance']['identityMap']['quantities'].items()}
                        added_ids = {v:k for k,v in added['provenance']['identityMap']['quantities'].items()}
                        previous_order = [previous_ids[q] for q in self.stages[count-2].selection['unknowns']]
                        added_order = [added_ids[q] for q in stage.selection['unknowns']]
                        if previous_order == added_order:
                            candidate = current[size-len(stage.seed):size].copy()
                            bounds = self.bounds[size:size+len(stage.seed)]
                            if np.all(candidate >= bounds[:,0]) and np.all(candidate <= bounds[:,1]):
                                current[size:size+len(stage.seed)] = candidate
                                transferred = True
                size += len(stage.seed)
                if progress is not None:
                    progress({'phase':'prefix_start', 'count':count, 'seedFromPreviousStage':transferred})
                def complete(values):
                    trial = current.copy()
                    trial[:size] = values
                    return trial
                try:
                    partial, detail = solve(lambda values:self.residual(complete(values))[:size],
                        lambda values:self.jacobian(complete(values), columns=size)[:size, :],
                        current[:size], self.bounds[:size], self.scales[:size], self.residual_scales[:size],
                        admissible=lambda values:self.admissible(complete(values)),
                        root_jacobian=lambda values:self.phase_jacobian(complete(values), columns=size)[:size, :], **options)
                except NonlinearError as error:
                    error.diagnostic['continuation'] = {'version':1, 'method':'increasing_stage_count',
                        'failedCount':count, 'completedCounts':[s['count'] for s in steps],
                        'initialFailure':initial_failure.diagnostic}
                    error.add_note('Increasing-stage continuation failed at n='+str(count)+
                                   '; completed counts='+str([s['count'] for s in steps])+'.')
                    raise
                current[:size] = partial
                steps.append({'count':count, 'seedFromPreviousStage':transferred, 'solver':detail})
                if progress is not None:
                    progress({'phase':'prefix_complete', 'count':count, 'solver':detail})
            root = current
            evidence = {**steps[-1]['solver'], 'continuation': {'version':1,
                'method':'increasing_stage_count', 'rule':'after eligible default-seed failure; forward block incidence only; original bounds and residuals retained',
                'initialFailure':initial_failure.diagnostic, 'steps':steps}}
        state = self.state(root)
        rates = self.dynamic.rhs(0., state)
        self.verifications = []
        for j, (dynamic_stage, steady_stage) in enumerate(zip(self.dynamic.stages, self.stages)):
            scales = {key: scale for key, _, scale in steady_stage.checks}
            for k, (selection, _, _, _) in enumerate(dynamic_stage.checks):
                key = selection['equationId']
                residual = abs(float(rates[self.dynamic.offsets[j]+dynamic_stage.size+k])) / float(scales[key])
                if not np.isfinite(residual) or residual > 1e-9:
                    raise _failure('index_network_conservation', 'The connected zero-rate balance check failed.',
                                   'indexSet.stages.'+str(j+1)+'.'+key)
                self.verifications.append({'stage':j+1, 'equationId':key, 'residual':residual, 'tolerance':1e-9})
            local = state[self.dynamic.offsets[j]:self.dynamic.offsets[j+1]]
            for closure in dynamic_stage.closures:
                _, publication = closure.evaluate(0., local, 'publication')
                certificate = publication['certificate']
                valid = (certificate['residual']/certificate['scale'] <= 1e-9 if closure.single
                         else certificate['certified'] and certificate['ratio'] <= 1)
                if not valid or closure.admits(publication['phase_set']) is not None:
                    raise _failure('index_network_certificate', 'The stationary stage closure did not pass its certificate.',
                                   'indexSet.stages.'+str(j+1)+'.'+closure.owner)
        if self.rotors:
            evidence = {**evidence, 'stability': assess(self.phase_jacobian(root), self.scales, self._names())}
        if self.invariant_records:
            evidence = {**evidence, 'connectedInvariants': [dict(row) for row in self.invariant_records]}
        return root, {**evidence, 'networkJacobian': {
            'version':1, 'selected':self.linear_policy['selected'],
            'rule':('stage-local closure blocks with symbolic coupling derivatives' if self.linear_policy['selected']=='sparse'
                    else 'central differences at 1e-6 times max(abs(value), declared scale); second-order inward differences when a declared bound excludes the central stencil'),
            'physicalClipping':False}}
