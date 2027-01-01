"""Package thermodynamic closures in derived execution (FD-1 to FD-4, F5-C2).

A volume whose Thermodynamics journal recorded `select_closure` keeps its
balances as selected Transform rows. The package closure is a constitutive
mapping, not a symbolic reconstruction: at every RHS evaluation, including
BDF Jacobian probes and event probes, it receives the component amounts, the
energy inventory and the declared mechanical datum, and returns T, P or V and
the instantiated per-phase quantities of the thermodynamic graph. The values
come only from `core.termodinamica.derived_bridge`; nothing here evaluates a
property. Closure outputs are appended to the evaluated vector exactly like
the retained algebraic block; they are never integrated as states.
"""
import dataclasses
import math
from collections import ChainMap
from contextlib import contextmanager

import numpy as np
import sympy as sp
from core.compilador.derived_graph import lambdify_numeric
from scipy.optimize import brentq

from core.mathematics.constants import UnitBasis, si_magnitude
from core.modelo.operation_journal import replay
from core.solvers import Detencion
from core.termodinamica import derivation as thermo_journal
from core.termodinamica import derived_bridge as bridge
from core.termodinamica.equations import closure_outputs, closure_phases
from .derived_graph import LoweringError
from .explicito import SistemaExplicito
from .compilador import temporal_method

ANCHORS = {None: None, 'gas': 'gas', 'liquido': 'liquid'}
RUNTIME_CODES = ('OUT_OF_DOMAIN', 'NOT_CONVERGED', 'UNSUPPORTED_STATE')
ABSENT = 1e-12                # amount, over the total amount, of an absent species (core.mezclas.N_AUSENTE)
T_INITIAL_TOLERANCE = 1e-9   # K, initial temperature datum reproduced by the closure
# |V_declared - V_package| / V_declared of a liquid whose volume is a datum. The volume enters the concentrations, so a rate of
# total order m is off by (m - 1) times this value: 5 % at second order. That is below the mean error of the packages' own liquid
# volumes (pure benzene, ethanol, toluene and methanol at 298 to 400 K against the DIPPR 105 densities of Perry: 7 % for
# Peng-Robinson, 18 % for PSRK), so a closer agreement would not make the result more accurate.
DECLARED_VOLUME_TOLERANCE = 0.05


def _phase_kind(phase):
    return 'vapor' if phase.kind == 'vapor' else 'liquid'


def _stability_text(stability):
    """The trial phase that destabilizes the declared one, and its tangent-plane distance."""
    tm, phase = stability.get('min_tm'), stability.get('trial_phase')
    if tm is None or not math.isfinite(tm):
        return 'the declared phase does not exist there'
    return 'minimum tm %.3g' % tm + (', trial phase ' + str(phase) if phase else '')


def introduced_definitions(system, known):
    """{name: right-hand side}: the first relation declared for each quantity that the author introduced (`declare_function`)
    in terms of `known` quantities and of other such names, each after those it uses.

    The relation only gives a meaning to a new name, so nothing is proved about it; it is expanded where the name is used."""
    applied = sp.core.function.AppliedUndef
    introduced = {q.func for q in system.replayed.introduced.values() if isinstance(q, applied)}
    found, pending = {}, [node.equation for key, node in system.graph.nodes.items() if node.rule == 'declared_relation' and key.startswith('operation.')
                          and isinstance(node.equation, sp.Equality) and isinstance(node.equation.lhs, applied)
                          and node.equation.lhs.func in introduced and node.equation.lhs not in known]
    changed = True
    while changed:
        changed = False
        for equation in pending:
            if equation.lhs not in found and not equation.rhs.has(sp.Derivative) and equation.rhs.atoms(applied) <= {*known, *found}:
                found[equation.lhs] = equation.rhs
                changed = True
    return found


class PackageClosure:
    """One volume's recorded package closure, lowered for derived execution."""

    proved_outputs = ()   # quantities whose recorded relation is proved equal to the executed one instead of replacing it

    def __init__(self, system, volume):
        self.system = system
        self.owner = owner = volume['id']
        model = system.model
        entry = model['motores'].get('thermodynamicDerivation', {}).get('volumes', {}).get(owner)
        state = replay(entry, thermo_journal.fundamental, thermo_journal.normalize)[-1] if entry else None
        if state is None or state['closure'] is None:
            raise LoweringError('unrecorded_closure', 'Record the package selection in the Thermodynamics journal before executing an equilibrium volume.')
        closure = state['closure']
        package = next(p for p in model['termodinamica']['paquetes'] if p['id'] == closure['packageId'])
        if package.get('datosPuros'):
            raise LoweringError('unsupported_substitution', 'Derived execution evaluates the published package data only; pure-data substitutions need another closure adapter.')
        self.package = package['modelo']['id']
        if bridge.PACKAGE_ALIASES.get(self.package, self.package) not in bridge.PACKAGES:
            raise LoweringError('unsupported_package', 'Derived execution supports ' + ', '.join(bridge.PACKAGES) + '; ' + self.package + ' needs another closure adapter.')
        components = {c['id']: c for c in model['componentes']}
        self.components = volume['componenteIds']
        self.species = [components[i].get('identidadQuimica', {}).get('cas') for i in self.components]
        if not all(isinstance(cas, str) and cas for cas in self.species):
            raise LoweringError('missing_chemical_identity', 'Each component of a package volume needs its CAS identity.')
        self.policy = closure['policy']
        self.liquid_only = bool(state.get('soloLiquido'))
        from core.catalogo import REGISTRO_SOLO_LIQUIDO
        restricted = [cas for cas in self.species if cas in REGISTRO_SOLO_LIQUIDO]
        if restricted and not self.liquid_only:
            error = LoweringError('liquid_only_species', ', '.join(restricted) + ' is admitted only in a liquid phase: record the liquid-only '
                                  'Thermodynamics assumption (with the single-phase liquid policy) before using it in volume ' + owner + '.')
            error.diagnostics[0]['detail'] = {'tipo': 'fase_vapor', 'operacion': 'vapour_liquid_package', 'nativeCode': 'ESPECIE_SOLO_LIQUIDO', 'cas': restricted}
            raise error
        self.anchor = ANCHORS[state.get('referenciaFormacion')]
        self.phases = closure_phases(state, closure)
        self.single = self.policy['cantidad'] == 'monofasico'
        if self.single:
            kinds = self.policy.get('tiposPermitidos') or []
            if len(kinds) != 1 or kinds[0] not in ('liquido', 'vapor'):
                raise LoweringError('single_phase_kind_required', 'A single-phase package closure needs exactly one permitted phase type (liquid or vapour).')
            self.kind = 'liquid' if kinds[0] == 'liquido' else 'vapor'
            self.phases = ('L',) if self.kind == 'liquid' else ('V',)
        elif self.liquid_only:
            raise LoweringError('liquid_only_policy', 'A liquid-only volume requires the single-phase liquid policy.')
        t = system.time
        q = lambda name: sp.Function(name + '__' + owner)(t)
        self.T, self.P, self.V, self.U, self.H = q('T'), q('P'), q('V'), q('U'), q('H')
        self.amounts = [sp.Function('n_' + str(i) + '__' + owner)(t) for i in self.components]
        self.molar_mass_symbols = [sp.Symbol('molar_mass_' + str(i) + '__' + owner, real=True) for i in self.components]
        try:   # the package's own records: the light gases of PSRK are not catalog species
            self.molar_masses = list(bridge.molar_masses(self.package, self.species, self.liquid_only))
        except bridge.DerivedThermoError as error:
            raise LoweringError('unsupported_package', 'The package has no data for the declared species: ' + error.message) from error
        self.eos = bridge.PACKAGE_ALIASES.get(self.package, self.package) in bridge.EOS_PAQUETES
        kinetic = (model['motores'].get('kineticReactions') or {}).get('volumes') or {}
        if self.eos and owner in kinetic and not self.single:   # `reaction_limit` is a one-phase check: located here, before the integration
            raise LoweringError('unsupported_reaction_phase', 'Volume ' + owner + ': kinetic reactions with ' + self.package +
                                ' need the single-phase policy with one permitted phase type (liquid or vapour).')
        bound = set(system.parameter_symbols)
        if self.P in bound and self.V in bound and not self.single:
            raise LoweringError('closure_specification', 'Bind either pressure (prescribed-pressure volume) or volume (rigid volume), not both.')
        if self.single:
            if self.P not in bound:
                raise LoweringError('closure_specification', 'A single-phase package closure needs the declared pressure.')
            self._declared_volume(kinetic.get(owner), bound)
            self.spec = 'UV' if self.V in bound else 'PH'
        elif self.P in bound:
            self.spec = 'PH'
        elif self.V in bound:
            self.spec = 'UV'
        else:
            raise LoweringError('closure_specification', 'Bind the prescribed pressure or the rigid volume of the package volume to its datum.')
        self.energy = self.H if self.spec == 'PH' else self.U
        self.mechanical = self.P if self.spec == 'PH' or self.single else self.V
        out = closure_outputs(owner, self.components, self.phases)
        self.output_map = []   # (quantity, extractor key)
        self.output_map.append((self.T, ('T',)))
        if self.spec == 'PH':
            self.output_map.append((self.V, ('V',)))
        elif not self.single:
            self.output_map.append((self.P, ('P',)))   # rigid volume: the vapour sets the pressure
        for label in self.phases:
            for name in ('amount', 'h', 'u', 'v', 'M', 'present'):
                self.output_map.append((out[name, label], (name, label)))
            for index, i in enumerate(self.components):
                self.output_map.append((out['x', i, label], ('x', label, index)))
        if 'L' in self.phases:
            self.output_map.append((out['liquid_volume'], ('liquid_volume',)))
        self.outputs = [quantity for quantity, _ in self.output_map]
        self.constants = dict(zip(self.molar_mass_symbols, self.molar_masses))
        self.inlets = {}
        for stream in model['corrientes']:
            if stream['hasta'] == owner and stream['desde'] is None and stream.get('estadoExterior'):
                self.inlets[stream['id']] = self._inlet(stream, out)
        self.seed = None
        self.indicators = None
        self.cache = {}
        self.evaluations = 0
        self.fingerprint = None
        self.initial_signature = None
        # B3 part 2: a volume whose amounts are n = n_ref + N xi of an equilibrium
        # extent block. The reaction block supplies xi; `extend` appends it to a
        # state vector before the inputs are evaluated.
        self.extend = None
        self.width = None
        self.point_cache = {}

    # --- admission --------------------------------------------------------------------------------
    def _declared_volume(self, reactions, bound):
        """A cubic EOS phase at (T, P, n) has one volume. A second, declared one is contradictory: refused for a vapour, whose
        volume follows the pressure; kept for a liquid, where the difference is small and `declared_volume_row` publishes it."""
        selection = self.system.selection['parameters']
        data = {selection[key] for key in selection if self.V in bound and self.system._quantity(key) == self.V}
        if reactions and 'volumeDataId' in reactions:      # version 1 of the kinetic declaration: V of the concentrations
            data.add(reactions['volumeDataId'])
        self.declared_volumes = sorted(data) if self.eos else []
        if self.declared_volumes and self.kind == 'vapor':
            error = LoweringError('vapour_volume_and_pressure', 'Volume ' + self.owner + ': the vapour of ' + self.package + ' has the volume '
                                  'V(T, P, n) of the package, so the declared volume (' + ', '.join(self.declared_volumes) + ') and the declared '
                                  'pressure cannot both hold. Use an isobaric volume: a prescribed-pressure boundary with the volume of the closure'
                                  + (", and version 2 of the kinetic declaration (volumeSource {kind: 'control_volume'})." if reactions else '.'))
            error.diagnostics[0].update({'volumeId': self.owner, 'dataIds': self.declared_volumes,
                                         'path': 'motores.kineticReactions.volumes.' + self.owner if reactions else 'motores.derivedExecution.parameters'})
            raise error

    def _call(self, function, *args, stage, **kwargs):
        try:
            return function(*args, **kwargs)
        except bridge.DerivedThermoError as error:
            if stage == 'runtime' and error.code in RUNTIME_CODES:
                stop = Detencion('closure_' + error.code.lower(), 'Volume ' + self.owner + ': ' + error.message)
                stop.diagnostics = [{'code': 'closure_' + error.code.lower(), 'volumeId': self.owner, 'detail': {k: str(v) for k, v in error.detail.items()}}]
                raise stop from error
            raise LoweringError('closure_' + error.code.lower(), 'Volume ' + self.owner + ': ' + error.message) from error

    def _inlet(self, stream, out):
        """Package enthalpy of an inlet at its declared exterior state (F5-C2 feed enthalpy)."""
        system = self.system
        exterior = stream['estadoExterior']
        T = float(system._datum(exterior['temperaturaId'], {'Theta': 1}))
        pressure = exterior.get('presion') or {}
        if pressure.get('tipo') == 'dato':
            P = float(system._datum(pressure['datoId'], {'M': 1, 'L': -1, 'T': -2}))
        else:
            raise LoweringError('unsupported_inlet_state', 'Declare the inlet pressure as a datum; pressure continuity needs the volume closure.')
        composition = exterior.get('composicion') or {}
        fractions = composition.get('fracciones') or {}
        try:
            values = np.array([float(fractions[str(i)]) for i in self.components])
        except (KeyError, TypeError, ValueError) as error:
            raise LoweringError('missing_inlet_composition', 'Declare one exterior fraction per volume component.') from error
        if not np.all(np.isfinite(values)) or np.any(values < 0) or not math.isclose(values.sum(), 1, abs_tol=1e-10):
            raise LoweringError('invalid_inlet_composition', 'Exterior fractions must be finite, nonnegative and sum to one.')
        M = np.array(self.molar_masses)
        z = values if composition.get('base') == 'molar' else (values / M) / (values / M).sum()
        result = None
        for kind in ('liquid', 'vapor'):
            if self.liquid_only and kind == 'vapor':
                continue
            caloric = self._call(bridge.phase_caloric, self.package, self.species, T, P, list(z), phase=kind,
                                 anchor=self.anchor, liquid_only=self.liquid_only, stage='admission')
            check = self._call(bridge.phase_temperature, self.package, self.species, list(z), P, caloric['H'], quantity='H',
                               phase=kind, anchor=self.anchor, liquid_only=self.liquid_only, stage='admission')
            if check['single_phase_stable'] and abs(check['T'] - T) <= 1e-6:
                result = (kind, caloric)
                break
        if result is None:
            raise LoweringError('two_phase_inlet_unsupported', 'Inlet ' + stream['id'] + ' is not a stable single phase at its declared state; a two-phase inlet needs its enthalpy datum through a closure.')
        kind, caloric = result
        Mz = float(z @ M)
        values = {out['stream_h', stream['id']]: caloric['H'], out['stream_M', stream['id']]: Mz,
                  out['stream_hm', stream['id']]: caloric['H'] / Mz}
        for index, i in enumerate(self.components):
            values[out['stream_w', stream['id'], i]] = float(z[index] * M[index] / Mz)
        return {'phase': kind, 'T': T, 'P': P, 'z': z.tolist(), 'values': values, 'fingerprint': caloric['fingerprint']}

    def bind_inputs(self, algebraic=()):
        """Express the closure inputs in retained states and data; outputs must not feed back.

        algebraic: the extents of a coupled equilibrium block (B3 part 2), admitted
        in the amounts only; energy and mechanical inputs stay states and data."""
        system = self.system
        forbidden = set(system.closure_quantities)
        self.input_expressions = []
        for index, quantity in enumerate([*self.amounts, self.energy, self.mechanical]):
            value = system._expand(quantity)
            allowed = set(algebraic) if index < len(self.amounts) else set()
            bad = value.atoms(sp.core.function.AppliedUndef) - set(system.states) - set(system.parameter_symbols.values()) - allowed
            if value.has(*forbidden) or bad:
                raise LoweringError('closure_input_unresolved', 'Select reconstructions that express the closure input ' + str(quantity) +
                                    ' in retained states and data (for example the package amount from the component mass).')
            self.input_expressions.append(value)

    def initial_outputs(self, initial):
        """Closure outputs at the initial data, for the signs of nonzero conditions."""
        values = [numeric_value(self.system, e, initial) for e in self.input_expressions]
        if None in values:
            raise LoweringError('missing_initialization', 'The initial closure inputs of ' + self.owner + ' are not determined.')
        n, energy, mechanical = values[:len(self.amounts)], values[-2], values[-1]
        row, _ = self._single(n, energy, mechanical, 'initialization') if self.single else self._equilibrium(n, energy, mechanical, 'initialization')
        return {q: sp.Float(float(v), 17) for q, v in zip(self.outputs, row)}

    def compile(self, evaluator):
        self.inputs = [evaluator(system_ast) for system_ast in (self.system._ast(e) for e in self.input_expressions)]

    # --- evaluation -------------------------------------------------------------------------------
    def _inputs(self, t, y):
        if self.extend is not None and len(y) < self.width:
            y = self.extend(t, y)
        values = [float(f(t, y)) for f in self.inputs]
        n = values[:len(self.amounts)]
        return n, values[-2], values[-1]

    def evaluate(self, t, y, stage='runtime'):
        key = (float(t), np.asarray(y, dtype=float).tobytes())
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        n, energy, mechanical = self._inputs(t, y)
        # A species that leaves with a stream decays towards zero, and the integration error then changes the sign of what is
        # left. The package takes a phase below ABSENT of the total as absent; the same limit applies here to a species.
        absent = ABSENT * sum(abs(v) for v in n)
        n = [0. if -absent <= v < 0 else v for v in n]
        if not all(math.isfinite(v) and v >= 0 for v in n) or not sum(n) > 0:
            stop = Detencion('closure_invalid_amounts', 'Volume ' + self.owner + ': the package amounts must be nonnegative with a positive total.')
            if stage == 'runtime':
                raise stop
            raise LoweringError(stop.codigo, stop.mensaje)
        self.evaluations += 1
        if self.single:
            result = self._single(n, energy, mechanical, stage)
        else:
            result = self._equilibrium(n, energy, mechanical, stage)
        if len(self.cache) > 4096:
            self.cache.clear()
        self.cache[key] = result
        return result

    def temperature_at(self, n, energy, P, stage):
        """Single-phase T(E, P, n) and the caloric state there, for trial amounts of a coupled
        equilibrium extent block (B3 part 2). Same bridge call as `_single`; the phase-stability
        test runs at accepted and published states (`evaluate`), not at every Newton trial."""
        key = (tuple(float(v) for v in n), float(energy), float(P), stage == 'runtime')
        cached = self.point_cache.get(key)
        if cached is not None:
            return cached
        quantity = 'H' if self.spec == 'PH' else 'U'
        result = self._call(bridge.phase_temperature, self.package, self.species, list(n), P, energy, quantity=quantity,
                            phase=self.kind, anchor=self.anchor, liquid_only=self.liquid_only, check_stability=False, stage=stage)
        if len(self.point_cache) > 4096:
            self.point_cache.clear()
        self.point_cache[key] = result
        return result

    def _single(self, n, energy, P, stage):
        quantity = 'H' if self.spec == 'PH' else 'U'
        r = self._call(bridge.phase_temperature, self.package, self.species, n, P, energy, quantity=quantity, phase=self.kind,
                       anchor=self.anchor, liquid_only=self.liquid_only, stage=stage)
        if not r['single_phase_stable']:
            message = 'Volume ' + self.owner + ': the declared single ' + self.kind + ' phase is not stable at T = %.6g K (%s); the policy no longer holds.' % (r['T'], _stability_text(r['stability']))
            if stage == 'runtime':
                raise Detencion('politica_incumplida', message)
            raise LoweringError('invalid_initial_domain', message)
        return self._single_row(r, n, energy)

    def outputs_at(self, n, energy, P, stage):
        """Closure output vector at trial amounts of a coupled extent block (no stability test)."""
        return self._single_row(self.temperature_at(n, energy, P, stage), n, energy)[0]

    def _single_row(self, r, n, energy):
        N = float(sum(n))
        label = self.phases[0]
        M = float(np.dot(n, self.molar_masses) / N)
        phase = {'amount': N, 'h': r['H'] / N, 'u': r['U'] / N, 'v': r['V'] / N, 'M': M, 'present': 1.,
                 'x': [v / N for v in n]}
        values = {'T': r['T'], 'V': r['V'], 'phases': {label: phase}, 'liquid_volume': r['V'] if label == 'L' else 0.,
                  'certificate': {'residual': abs(float(r['residual'])), 'scale': max(abs(energy), 1.), 'certified': True},
                  'phase_set': (('liquido-1',) if label == 'L' else ('vapor-1',)), 'state': None}
        self.fingerprint = r['fingerprint']
        return self._vector(values, N, n)

    def _equilibrium(self, n, energy, mechanical, stage):
        a, b = (mechanical, energy) if self.spec == 'PH' else (energy, mechanical)
        try:
            state = bridge.close_state(self.package, self.species, n, self.spec, a, b, anchor=self.anchor,
                                       seed=self.seed, liquid_only=self.liquid_only)
        except bridge.DerivedThermoError:
            # A seed only changes the cost: retry the unseeded package closure.
            state = self._call(bridge.close_state, self.package, self.species, n, self.spec, a, b,
                               anchor=self.anchor, liquid_only=self.liquid_only, stage=stage)
        liquids = [p for p in state.phases if p.kind == 'liquid']
        vapours = [p for p in state.phases if p.kind == 'vapor']
        if len(liquids) > 1:
            message = 'Volume ' + self.owner + ': the package state has two liquid phases; per-phase quantities of derived execution cover one vapour and one liquid.'
            if stage == 'runtime':
                raise Detencion('unsupported_phase_set', message)
            raise LoweringError('unsupported_phase_set', message)
        if len(vapours) > 1 and not _one_phase_twice(vapours):
            # Two vapours that differ are two phases, exactly as two liquids are, and the per-phase quantities
            # of derived execution hold one of each kind. They were admitted silently before, and the loop
            # below kept only the last of them, so an amount of the volume was simply lost (review of
            # 02cdd892, V1).
            message = ('Volume ' + self.owner + ': the package state has two different vapour phases; per-phase quantities '
                       'of derived execution cover one vapour and one liquid.')
            if stage == 'runtime':
                raise Detencion('unsupported_phase_set', message)
            raise LoweringError('unsupported_phase_set', message)
        if len(vapours) > 1:
            # One vapour in two pieces, joined in the state before anything reads it: the phase set, the
            # policy, the event signature and the event functions then see the one phase that is there (V1a).
            state = _one_piece(state, vapours)
            vapours = [p for p in state.phases if p.kind == 'vapor']
        self.seed = state
        self.fingerprint = state.fingerprint
        N = float(sum(n))
        phases = {}
        for label, group in (('V', vapours), ('L', liquids)):
            if not group:
                continue
            # Equal vapours are one phase the package returned in two pieces: their amounts are added, and the
            # molar properties, which they share, are read from the largest piece. Everything downstream --
            # holdups, outlets, the integration in time -- then sees the whole amount.
            p = max(group, key=lambda phase: float(phase.amount))
            phases[label] = {'amount': sum(phase.amount for phase in group), 'h': p.h, 'u': p.u, 'v': p.v, 'M': p.M,
                             'present': 1., 'x': list(p.x)}
        checks = state.certificate['checks']
        ratio = max([c['residual'] / c['tolerance'] for c in checks.values() if c['tolerance'] > 0] or [0.])
        values = {'T': state.T, 'P': state.P, 'V': state.V, 'phases': phases, 'liquid_volume': state.liquid_volume,
                  'certificate': {'ratio': ratio, 'certified': state.certificate['certified']},
                  'phase_set': state.phase_set, 'state': state}
        return self._vector(values, N, n)

    def _vector(self, values, N, n):
        # Absent phases carry zero amount, presence and properties; their molar
        # mass is the overall one so that per-mass ratios stay finite while every
        # drawn flow is multiplied by the zero presence indicator.
        overall = float(np.dot(n, self.molar_masses) / N)
        absent = {'amount': 0., 'h': 0., 'u': 0., 'v': 0., 'M': overall, 'present': 0., 'x': [0.] * len(n)}
        row = []
        for _, key in self.output_map:
            if key[0] in ('T', 'P', 'V', 'liquid_volume'):
                row.append(float(values[key[0]]))
            elif key[0] == 'x':
                row.append(float(values['phases'].get(key[1], absent)['x'][key[2]]))
            else:
                row.append(float(values['phases'].get(key[1], absent)[key[0]]))
        return np.array(row), values

    # --- initialization ---------------------------------------------------------------------------
    def phase_state(self, N, H, U, V, amounts):
        """{closure output: value} of the per-phase quantities of a single phase."""
        M = sum(x * sp.Rational(float(m)) for x, m in zip(amounts, self.molar_masses)) / N
        values = {'amount': N, 'h': H / N, 'u': U / N, 'v': V / N, 'M': M, 'present': sp.S.One, 'liquid_volume': V if self.phases == ('L',) else sp.S.Zero}
        return {quantity: amounts[key[2]] / N if key[0] == 'x' else values[key[0]] for quantity, key in self.output_map if key[0] == 'x' or key[0] in values}

    def initial_energy(self, n, mechanical, temperature):
        """Energy inventory whose closure reproduces the initial temperature datum."""
        quantity = 'H' if self.spec == 'PH' else 'U'
        if self.single:
            r = self._call(bridge.phase_caloric, self.package, self.species, temperature, mechanical, n, phase=self.kind,
                           anchor=self.anchor, liquid_only=self.liquid_only, stage='initialization')
            return r[quantity]
        if self.eos:
            # The certified state at the datum itself: a search in E can cross states that the package does not publish.
            self.seed = self._call(bridge.state_at_temperature, self.package, self.species, n, self.spec, mechanical,
                                   temperature, anchor=self.anchor, stage='initialization')
            return getattr(self.seed, quantity)
        # T(E) is increasing at fixed amounts and P (or V): bracket the datum from
        # the liquid caloric value and solve with the closure itself.
        def temperature_of(E):
            a, b = (mechanical, E) if self.spec == 'PH' else (E, mechanical)
            state = self._call(bridge.close_state, self.package, self.species, n, self.spec, a, b, anchor=self.anchor,
                               liquid_only=self.liquid_only, stage='initialization')
            return state.T - temperature
        pressure = mechanical if self.spec == 'PH' else 1e5
        liquid = self._call(bridge.phase_caloric, self.package, self.species, temperature, pressure, n, phase='liquid',
                            anchor=self.anchor, liquid_only=self.liquid_only, stage='initialization')
        E = liquid[quantity]
        capacity = liquid['dH_dT' if quantity == 'H' else 'dU_dT']
        low = temperature_of(E)
        if abs(low) <= T_INITIAL_TOLERANCE:
            return E
        step = -capacity * low
        for _ in range(60):
            other = E + step
            high = temperature_of(other)
            if abs(high) <= T_INITIAL_TOLERANCE:
                return other
            if low * high < 0:
                return brentq(temperature_of, min(E, other), max(E, other), xtol=1e-12 * max(abs(E), 1.), rtol=1e-15, maxiter=200)
            E, low, step = other, high, 2 * step
        raise LoweringError('invalid_initialization', 'No equilibrium state at the declared initial temperature.')

    # --- events -----------------------------------------------------------------------------------
    def event_margins(self, t, y):
        _, values = self.evaluate(t, y)
        if self.single or values['state'] is None:
            return values['phase_set'], []
        indicators = bridge.phase_indicators(values['state'], self.indicators)
        self.indicators = indicators
        margins = [None if row['value'] is None else abs(float(row['value'])) for row in indicators['event_functions']]
        return values['phase_set'], margins

    def admits(self, phase_set):
        kinds = ['vapor' if p.startswith('vapor') else 'liquido' for p in phase_set]
        if self.policy['cantidad'] == 'monofasico' and len(phase_set) > 1:
            return 'Volume ' + self.owner + ': the policy requires a single phase, but the state has ' + ', '.join(phase_set)
        if self.policy['cambioInterno'] == 'prohibido' and self.initial_signature is not None and tuple(phase_set) != self.initial_signature:
            return 'Volume ' + self.owner + ': internal phase changes are forbidden, but the phase set changes to ' + ', '.join(phase_set)
        allowed = self.policy.get('tiposPermitidos')
        if allowed and any(kind not in allowed for kind in kinds):
            return 'Volume ' + self.owner + ': a phase outside the permitted types appears (' + ', '.join(phase_set) + ')'
        if kinds.count('liquido') > 1:
            return 'Volume ' + self.owner + ': two liquid phases; derived per-phase quantities cover one vapour and one liquid'
        return None

    def describe(self):
        return {'volumeId': self.owner, 'package': self.package, 'species': self.species, 'mode': 'single_phase' if self.single else 'equilibrium',
                'specification': self.spec, 'anchor': self.anchor, 'liquidOnly': self.liquid_only, 'candidatePhases': list(self.phases),
                'fingerprint': self.fingerprint, 'evaluations': self.evaluations,
                'inlets': {key: {k: v for k, v in row.items() if k != 'values'} for key, row in self.inlets.items()},
                'source': 'core.termodinamica.derived_bridge'}


class _PressureAsOutput:
    """The compiled system as PackageClosure admits it, with the pressure counted as bound:
    a rigid single-phase vapour obtains it from the volume instead of a datum."""

    def __init__(self, system, pressure):
        self._system = system
        self.parameter_symbols = {**system.parameter_symbols, pressure: None}

    def __getattr__(self, name):
        return getattr(self._system, name)


class RigidVapourClosure(PackageClosure):
    """Single-phase vapour at fixed volume for a coupled equilibrium region (F5 item 4).

    Inputs U, V and the amounts; outputs T from U = sum_i n_i u_i(T) and P = n R T/V, the
    solution of the recorded volume property V = dG_pkg/dP for the ideal-gas potential.
    When the Model records that solution (operation `state_derivative`), the recorded relation is
    proved equal to the executed one and named in the report; an unequal one is rejected.
    A separate class: PackageClosure keeps its own admission, where P is a datum."""

    @staticmethod
    def applies(system, volume):
        q = lambda name: sp.Function(name + '__' + volume['id'])(system.time)
        policy = volume['termodinamica'].get('politica') or {}
        if (policy.get('cantidad') == 'monofasico' and policy.get('tiposPermitidos') == ['vapor']
                and volume['frontera'].get('tipo') == 'rigida' and q('V') not in system.parameter_symbols):
            from .reaction_extent import reject
            reject('reaction_rigid_volume_unsupported', 'The boundary of ' + volume['id'] + ' is rigid, so its volume V(t) must be bound to the boundary datum'
                   + (' and the pressure must not have one' if q('P') in system.parameter_symbols else '') + ': P = n R T / V is an output of the region.',
                   'volumenes.' + volume['id'] + '.frontera')
        return (policy.get('cantidad') == 'monofasico' and q('V') in system.parameter_symbols
                and q('P') not in system.parameter_symbols)

    @staticmethod
    def of(system, volume):
        """The closure of a region that `applies`: an equation of state has its own inversion at fixed U and V."""
        packages = {p['id']: p['modelo']['id'] for p in system.model['termodinamica']['paquetes']}
        name = packages.get(volume['termodinamica'].get('paqueteId'))
        eos = bridge.PACKAGE_ALIASES.get(name, name) in bridge.EOS_PAQUETES
        return (EosVolumeClosure if eos else RigidVapourClosure)(system, volume)

    def __init__(self, system, volume):
        super().__init__(_PressureAsOutput(system, sp.Function('P__' + volume['id'])(system.time)), volume)
        self.system = system
        self.mechanical = self.V
        self.output_map.insert(1, (self.P, ('P',)))
        self.outputs = [quantity for quantity, _ in self.output_map]
        self.pressure_relation = self._deduced_pressure()

    def check_package_rows(self, keys, potentials):
        """Prove each recorded row on the ideal-gas state that the recorded chemical potentials define.

        potentials: (mu_i, its recorded right-hand side or None). Each standard potential is replaced by its
        own smooth function of T, because a true consequence holds for any mu_i0(T). Then G_pkg = sum mu_i n_i,
        V = n R T/P with the gas constant of the closure, S = -dG/dT, H = G + T S and U = H - P V are explicit
        functions of (T, P, n), and both sides of every row are evaluated with 50 digits at two states."""
        system = self.system
        T, P = sp.symbols('T P', positive=True)
        n = [sp.Symbol('amount_' + str(i), positive=True) for i in range(len(self.amounts))]
        local = {self.T: T, self.P: P, **dict(zip(self.amounts, n))}
        data = {q: system.parameter_values[s] for q, s in system.parameter_symbols.items() if q != self.V}
        exact = lambda expression: si_magnitude(expression.xreplace(local)).xreplace(data)
        R, total = sp.Rational(repr(bridge.R)), sum(n)
        standard = lambda i: (3 + 2 * i) * 1000 * (1 + T / (300 + 7 * i) + (T / (400 + 11 * i)) ** 2)
        state, G = {}, sp.S.Zero
        for i, (quantity, relation) in enumerate(potentials):
            value = exact(relation) if relation is not None else standard(i) + R * T * sp.log(n[i] * P / total)
            free = {f: standard(i) for f in value.atoms(sp.core.function.AppliedUndef)}
            state.update(free); state[quantity] = value.xreplace(free)
            G += state[quantity] * n[i]
        q = lambda name: sp.Function(name + '__' + self.owner)(system.time)
        V, S = total * R * T / P, -sp.diff(G, T)
        state.update({self.V: V, q('G'): G, q('S'): S, q('H'): G + T * S, q('U'): G + T * S - P * V,
                      sp.Function('G_package__' + self.owner)(T, P, *n): G})
        state.update(self.phase_state(total, state[q('H')], state[q('U')], V, n))
        data.update({s: sp.Rational(float(v)) for s, v in self.constants.items()})
        for name, body in introduced_definitions(system, {*state, *local}).items():
            state[name.xreplace(local)] = exact(body).xreplace(state).doit()
        points = [{T: sp.Integer(353), P: sp.Integer(70123), **{x: sp.Rational(i + 2, 7) for i, x in enumerate(n)}},
                  {T: sp.Integer(431), P: sp.Integer(260417), **{x: sp.Rational(11, 3 * i + 5) for i, x in enumerate(n)}}]
        for key in keys:
            equation = system.graph.nodes[key].equation
            terms = [term for side, sign in zip(equation.args, (1, -1)) for term in sp.Add.make_args(sign * exact(side).xreplace(state).doit())]
            states = [[sp.N(term.subs(point), 50) for term in terms] for point in points]
            if not all(v.is_number and v.is_finite for values in states for v in values):
                raise LoweringError('package_relation_unsupported', 'Volume ' + self.owner + ': the recorded relation ' + key + ' contains a quantity outside the ideal-gas state '
                                    '(T, P, V, the amounts, G, S, H, U and the chemical potentials), so this rigid vapour region cannot prove it. Undo that operation to run the region.', key)
            if any(abs(sum(values)) > 1e-12 * max(abs(v) for v in values) for values in states):
                if equation.atoms(sp.core.function.AppliedUndef) <= {self.P, self.V, self.T, *self.amounts}:
                    raise LoweringError('pressure_relation_mismatch', 'Volume ' + self.owner + ': the recorded relation ' + key + ' is not satisfied by P = n R T/V '
                                        'with the gas constant of the package closure (' + repr(bridge.R) + ' J/(mol K)), which this rigid vapour region executes.', key)
                raise LoweringError('package_relation_mismatch', 'Volume ' + self.owner + ': the recorded relation ' + key + ' is false for the ideal-gas package potential, whose '
                                    'standard potentials depend on the temperature and are otherwise arbitrary. No relation can fix them, and a partial derivative with respect to '
                                    'the temperature cannot hold them.', key)

    def _deduced_pressure(self):
        """The recorded P = f(T, V, n) deduced from the package potential, or None when the Model has none."""
        from core.mathematics.validity import HoldsForState
        system, found = self.system, None
        T, V = sp.symbols('T V', positive=True)
        n = [sp.Symbol('amount_' + str(i), positive=True) for i in range(len(self.amounts))]
        local = {self.T: T, self.V: V, **dict(zip(self.amounts, n))}
        data = {q: system.parameter_values[s] for q, s in system.parameter_symbols.items() if q != self.V}
        for key, node in system.graph.nodes.items():
            if (not isinstance(node.equation, sp.Equality) or node.equation.lhs != self.P or node.rule == 'declared_relation'
                    or not any(isinstance(p, HoldsForState) for p in system.graph.predicates_for(key))):
                continue
            ratio = sp.simplify(si_magnitude(node.equation.rhs.xreplace(local)).xreplace(data) * V / (T * sum(n)))
            if not ratio.is_number or abs(float(ratio) / bridge.R - 1) > 1e-12:
                raise LoweringError('pressure_relation_mismatch', 'Volume ' + self.owner + ': the recorded pressure relation ' + key + ' is not P = n R T/V '
                                    'with the gas constant of the package closure (' + repr(bridge.R) + ' J/(mol K)), which this rigid vapour region executes.', key)
            found = key
        return found

    def describe(self):
        return {**super().describe(), **({'pressureRelationId': self.pressure_relation} if self.pressure_relation else {})}

    def _state(self, n, energy, volume, stage, check_stability):
        return self._call(bridge.vapour_at_volume, self.package, self.species, list(n), volume, energy, anchor=self.anchor,
                          check_stability=check_stability, stage=stage)

    def temperature_at(self, n, energy, volume, stage):
        key = (tuple(float(v) for v in n), float(energy), float(volume), stage == 'runtime')
        cached = self.point_cache.get(key)
        if cached is None:
            cached = self._state(n, energy, volume, stage, False)
            if len(self.point_cache) > 4096:
                self.point_cache.clear()
            self.point_cache[key] = cached
        return cached

    def _single(self, n, energy, volume, stage):
        r = self._state(n, energy, volume, stage, True)
        if not r['single_phase_stable']:
            message = ('Volume ' + self.owner + ': the declared single ' + ('vapour' if self.kind == 'vapor' else 'liquid') + ' phase is not stable at T = %.6g K and P = %.6g Pa (minimum tm %.3g); '
                       'the policy no longer holds.' % (r['T'], r['P'], r['stability']['min_tm']))
            if stage == 'runtime':
                raise Detencion('politica_incumplida', message)
            raise LoweringError('invalid_initial_domain', message)
        return self._single_row(r, n, energy)

    def _single_row(self, r, n, energy):
        row, values = super()._single_row(r, n, energy)
        values['P'] = row[1] = float(r['P'])
        return row, values

    def _vector(self, values, N, n):
        return super()._vector({'P': math.nan, **values}, N, n)   # _single_row writes P

    def initial_energy(self, n, volume, temperature):
        """U(T, V, n): the package caloric state at the pressure n R T/V."""
        pressure = float(sum(n)) * bridge.R * temperature / volume
        return self._call(bridge.phase_caloric, self.package, self.species, temperature, pressure, list(n), phase='vapor',
                          anchor=self.anchor, stage='initialization')['U']


class EosVolumeClosure(RigidVapourClosure):
    """One phase (vapour or liquid) of a cubic equation-of-state package at fixed U, V and amounts (F5).

    T follows from U(T, V, n), increasing in T, and P = P(T, V, n) is explicit, so the volume of a rigid liquid determines its
    pressure. The recorded rows are proved by `reaction_eos.RecordedPhase`, which names the pressure relation here."""

    def _declared_volume(self, reactions, bound):
        self.declared_volumes = []      # V is the only mechanical datum: there is no pressure for it to contradict

    def _deduced_pressure(self):
        self.proved_outputs = (self.P, *(sp.Function('mu_' + str(i) + '__' + self.owner)(self.system.time) for i in self.components))
        return None

    def _state(self, n, energy, volume, stage, check_stability):
        return self._call(bridge.phase_at_volume, self.package, self.species, list(n), volume, energy, phase=self.kind, anchor=self.anchor,
                          check_stability=check_stability, stage=stage)

    def initial_energy(self, n, volume, temperature):
        """U(T, V, n) of the feed; `_single` then admits the state as the declared stable phase."""
        return self._call(bridge.energy_at_volume, self.package, self.species, list(n), volume, temperature, anchor=self.anchor, stage='initialization')


@contextmanager
def undisturbed(closures):
    """Evaluate closures without an effect on later evaluations: the starting state and the stored rows are put back.

    A package closure starts from its last state. That changes only its cost and its last digits, but a reading that
    the run does not need (a margin inside an accepted step) must not change even those."""
    kept = [(closure, closure.seed, closure.indicators, closure.cache) for closure in closures]
    try:
        for closure, _, _, cache in kept:
            closure.cache = ChainMap({}, cache)
        yield
    finally:
        for closure, seed, indicators, cache in kept:
            closure.seed, closure.indicators, closure.cache = seed, indicators, cache


class ClosureRuntime:
    """The existing AST evaluator over states, budgets and closure outputs."""

    def __init__(self, system):
        self.system = system
        self.campos = [system.ids[q] for q in system.states] + ['budget_' + str(i) for i in range(len(system.checks))]
        self.evaluator = SistemaExplicito.__new__(SistemaExplicito)
        self.evaluator.tiempo = system.ids[system.time]
        self.evaluator.indice = {key: i for i, key in enumerate(self.campos)}
        self.evaluator.valores = {system.ids[q]: float(value) for q, value in system.parameter_values.items()}
        self.evaluator.valores.update({identity: 1. for q, identity in system.ids.items() if isinstance(q, UnitBasis)})
        for closure in system.closures:
            closure.compile(lambda tree: self.evaluator._compilar(tree, 'closure input'))
        self.outputs = {system.ids[q] for q in system.closure_quantities}
        self.evaluator.indice.update({system.ids[q]: len(self.campos) + i for i, q in enumerate(system.closure_quantities)})
        self.indice = self.evaluator.indice
        self.f = [self.evaluator._compilar(system._ast(e), 'package closure formulation')
                  for e in [*system.rates.values(), *(rate for _, _, rate, _ in system.checks)]]
        self.observables = [(row['quantityId'], str(system._quantity(row['quantityId'])), system._unit(system._quantity(row['quantityId'])),
                             self._compilar(system._ast(expr), 'reconstruction')) for row, expr in system.reconstructed]
        self.dominios = [(self._compilar(system._ast(expr), 'condition'), label) for expr, _, _, label in system.margins]
        study = system.model['estudio']
        self.tf = float(system._datum(study['tiempoId'], {'T': 1}))
        self.metodo = temporal_method(study['metodoSolicitado'])
        dims = [system._dim(q) for q in system.states] + [system._dim(inventory) for _, inventory, _, _ in system.checks]
        a = study['atol']
        self.atol = np.array([a.get('energia', a['cantidad']) if dim == {'M': 1, 'L': 2, 'T': -2} else a['cantidad'] for dim in dims])

    def _uses(self, e):
        return isinstance(e, dict) and (e.get('tipo') == 'simbolo' and e.get('id') in self.outputs or any(self._uses(v) for v in e.values())) or isinstance(e, list) and any(self._uses(v) for v in e)

    def _compilar(self, expression, label):
        function = self.evaluator._compilar(expression, label)
        if not self._uses(expression):
            return function
        def evaluate(t, state):
            return function(t, np.concatenate([state, self.system.closure_values(t, state)]))
        return evaluate

    def inicial(self):
        return np.array([float(self.system.initial_values[q]) for q in self.system.states] + [0.] * len(self.system.checks))

    def rhs(self, t, state):
        extended = np.concatenate([state, self.system.closure_values(t, state)])
        return np.array([f(t, extended) for f in self.f], dtype=float)

    def dominio(self, t, state):
        return np.array([f(t, state) for f, _ in self.dominios])

    def describir_dominio(self, index):
        return self.dominios[index][1]


class ReactionClosureRuntime:
    """Version-4 evaluator of a thermally coupled equilibrium volume (B3 part 2).

    The vector is [states, budgets, extents, closure outputs]: the extents come from
    the reaction block's Newton solve at the current states, and the package closure
    outputs (T, V and the per-phase quantities) are evaluated at n = n_ref + N xi,
    the energy state and the mechanical datum. Expressions that use neither are
    compiled unchanged; nothing is integrated or reconstructed here.
    """

    def __init__(self, system):
        self.system = system
        self.campos = [system.ids[q] for q in system.states] + ['budget_' + str(i) for i in range(len(system.checks))]
        self.evaluator = SistemaExplicito.__new__(SistemaExplicito)
        self.evaluator.tiempo = system.ids[system.time]
        self.evaluator.indice = {key: i for i, key in enumerate(self.campos)}
        offset = len(self.campos)
        self.evaluator.indice.update({system.ids[q]: offset + i for i, q in enumerate(system.algebraic_quantities)})
        self.width = offset + len(system.algebraic_quantities)
        self.evaluator.indice.update({system.ids[q]: self.width + i for i, q in enumerate(system.closure_quantities)})
        self.evaluator.valores = {system.ids[q]: float(value) for q, value in system.parameter_values.items()}
        self.evaluator.valores.update({identity: 1. for q, identity in system.ids.items() if isinstance(q, UnitBasis)})
        self.indice = self.evaluator.indice
        self.algebraic_ids = {system.ids[q] for q in system.algebraic_quantities}
        self.closure_ids = {system.ids[q] for q in system.closure_quantities}
        for closure in system.closures:
            closure.compile(lambda tree: self.evaluator._compilar(tree, 'closure input'))
            closure.width = self.width
            closure.extend = self._with_extents
        trees = [system._ast(e) for e in [*system.rates.values(), *(rate for _, _, rate, _ in system.checks)]]
        self.needs_closures = any(self._uses(tree, self.closure_ids) for tree in trees)
        self.f = [self.evaluator._compilar(tree, 'retained nonlinear formulation') for tree in trees]
        self.observables = [(row['quantityId'], str(system._quantity(row['quantityId'])), system._unit(system._quantity(row['quantityId'])),
                             self._compilar(system._ast(expr), 'reconstruction')) for row, expr in system.reconstructed]
        self.dominios = [(self._compilar(system._ast(expr), 'condition'), label) for expr, _, _, label in system.margins]
        study = system.model['estudio']
        self.tf = float(system._datum(study['tiempoId'], {'T': 1}))
        self.metodo = temporal_method(study['metodoSolicitado'])
        dims = [system._dim(q) for q in system.states] + [system._dim(inventory) for _, inventory, _, _ in system.checks]
        a = study['atol']
        self.atol = np.array([a.get('energia', a['cantidad']) if dim == {'M': 1, 'L': 2, 'T': -2} else a['cantidad'] for dim in dims])

    @staticmethod
    def _uses(e, ids):
        return (isinstance(e, dict) and (e.get('tipo') == 'simbolo' and e.get('id') in ids or any(ReactionClosureRuntime._uses(v, ids) for v in e.values()))
                or isinstance(e, list) and any(ReactionClosureRuntime._uses(v, ids) for v in e))

    def _with_extents(self, t, state):
        state = np.asarray(state, dtype=float)[:len(self.campos)]
        z, _ = self.system.solve_algebraic(t, state)
        return np.concatenate([state, z])

    def extended(self, t, state, z):
        """[state, z] plus the closure outputs when a retained rate uses them."""
        values = np.concatenate([np.asarray(state, dtype=float)[:len(self.campos)], z])
        if not self.needs_closures:
            return values
        return np.concatenate([values, self.system.closure_values(t, values)])

    def _compilar(self, expression, label):
        function = self.evaluator._compilar(expression, label)
        if self._uses(expression, self.closure_ids):
            def evaluate(t, state):
                values = self._with_extents(t, state)
                return function(t, np.concatenate([values, self.system.closure_values(t, values)]))
            return evaluate
        if self._uses(expression, self.algebraic_ids):
            return lambda t, state: function(t, self._with_extents(t, state))
        return function

    def inicial(self):
        return np.array([float(self.system.initial_values[q]) for q in self.system.states] + [0.] * len(self.system.checks))

    def rhs(self, t, state):
        raise AssertionError('Nonlinear blocks must use the retained DerivedSystem RHS.')

    def dominio(self, t, state):
        return np.array([f(t, state) for f, _ in self.dominios])

    def describir_dominio(self, index):
        return self.dominios[index][1]


def numeric_value(system, expression, initial):
    value = si_magnitude(system._expand(expression)).xreplace(initial)
    return float(value) if value.is_number is True else None


def seed_dependence(models):
    """The row saying a steady state of these models is the root its seed reached, or None if it is not one.

    A declared substrate-inhibition factor makes the rate fall again at high concentration, so these balances
    can have more than one steady state and the solver returns whichever its seed reaches. Nothing else in the
    result would show it, and the reviewer of 1 January 2027 reached three states of one unit by changing only
    the seed (review of 59836739, N5). Both steady routes publish this row.
    """
    for model in models:
        for entry in (model['motores'].get('kineticReactions') or {}).get('volumes', {}).values():
            for reaction in entry['reactions']:
                for factor in reaction.get('factors', ()):
                    if factor['kind'] == 'saturation' and factor.get('substrateInhibitionDataId'):
                        return {'id': 'steady.root_depends_on_the_seed', 'valor': None, 'tolerancia': 0.0,
                                'descripcion': 'Not proved unique. A declared substrate-inhibition factor makes the rate '
                                               'fall again at high concentration, so these balances can have more than one '
                                               'steady state: the one reported is the root that the declared seed reaches. '
                                               'Solve again from other seeds to look for the others, and read this state as '
                                               'one of them.'}
    return None


def _one_piece(state, pieces):
    """`state` with the pieces of one phase put back together as the single phase they are.

    Adding the amounts where the closure reads them was not enough: `ClosureState.phase_set` is the ids of
    `state.phases`, so the policy (`admits`), the event signature and the event functions of
    `derived_bridge.phase_indicators` still saw two phases. A volume whose policy forbids an internal phase
    change was refused, a run published a second appearance event for the piece, and the phase's event
    function carried one piece's fraction instead of the whole (review of 02cdd892, V1a). The pieces are
    therefore joined in the state itself, in the place of the first of them; the molar properties, which they
    share, come from the largest piece, and the native state stays as it is, because it is the package's own
    object and the next seed.
    """
    largest = max(pieces, key=lambda phase: float(phase.amount))
    whole = dataclasses.replace(largest, id=min(phase.id for phase in pieces),
                                amount=sum(float(phase.amount) for phase in pieces),
                                beta=sum(float(phase.beta) for phase in pieces))
    phases, placed = [], False
    for phase in state.phases:
        if phase in pieces:
            if not placed:
                phases.append(whole)
                placed = True
            continue
        phases.append(phase)
    return dataclasses.replace(state, phases=tuple(phases))


def _one_phase_twice(group, tolerance=1e-9):
    """Whether every phase of `group` is the same phase: the same composition and the same molar properties.

    A package can return one phase split in two pieces (a near-pure stage of the column gave two vapours of
    one composition, 12.9 and 148.8 mol). That is not two phases, and the two pieces are added together
    instead of being refused; anything else between them is a real phase split (review of 02cdd892, V1).
    """
    first = group[0]
    for other in group[1:]:
        if len(other.x) != len(first.x) or any(abs(float(a) - float(b)) > tolerance for a, b in zip(first.x, other.x)):
            return False
        for name in ('h', 'u', 'v', 'M'):
            here, there = float(getattr(first, name)), float(getattr(other, name))
            if abs(here - there) > tolerance*max(abs(here), abs(there), 1.):
                return False
    return True


def not_measured(detail, key):
    """The published row of a check that was not made: no value, with the reason it was not.

    `reaction_limit` returns no row for a volume it does not cover, and every caller used to drop it, so the
    result said nothing at all about the check (review of 59836739, N6). A row with `valor: null` is in the
    results contract and reads as "not measured", which is what happened, while a number would read as a
    measured distance to equilibrium.
    """
    return {'id': key, 'valor': None, 'tolerancia': 1e-3,
            'descripcion': 'Not measured. ' + detail.get('reason', 'This check does not cover this volume.')}


def reaction_limit(system, closure, times, values):
    """F5-C3: the final kinetic state against the certified chemical equilibrium at the same T, P and inventory.

    Calls core.reactions.chemical_equilibrium (evaluate_reactions, certify_reactions, solve_extents) with the
    volume's package phase and formation reference; it never equilibrates the integrated state itself. A cubic EOS
    package uses `derived_bridge.reaction_equilibrium`: the same solver and certificate over the fugacities of the
    declared phase, with the formation reference of the caloric inventory.
    """
    from core import mezclas
    from core.reactions import chemical_equilibrium as ce
    config = system.model['motores']['kineticReactions']['volumes'][closure.owner]
    NU = np.array([[float(sp.Rational(reaction['stoichiometry'].get(str(i), '0'))) for i in closure.components]
                   for reaction in config['reactions']])
    n0, _, _ = closure._inputs(times[0], values[0])
    n, _, mechanical = closure._inputs(times[-1], values[-1])
    open_material = any(closure.owner in (stream['desde'],stream['hasta'])
                        for stream in system.model['corrientes'])
    if open_material:
        # Boundary transport changes the element inventory. The equilibrium
        # limit is a diagnostic at the current inventory, not a claim that a
        # continuously driven operating point must be chemical equilibrium.
        n0 = np.asarray(n).copy()
    _, final = closure.evaluate(times[-1], values[-1], 'publication')
    temperature = float(final['T'])
    pressure = float(mechanical if closure.single or closure.spec == 'PH' else final['P'])
    if closure.eos:
        return _eos_reaction_limit(closure, config, NU, n0, np.asarray(n), temperature, pressure, float(times[-1]), open_material)
    kind = 'liquido' if (closure.single and closure.kind == 'liquid') or closure.liquid_only else None
    if kind is None:
        # A reacting volume that also holds a vapour (the fermenter of the liquor plant, 31 December 2026). The
        # certified limit of `core.reactions.chemical_equilibrium` is the equilibrium of ONE phase at a given T, P
        # and inventory; with a second phase present the chemical equilibrium and the phase split have to be
        # solved together, which no solver here does. The state is still integrated and every other check still
        # runs: what is missing is this diagnostic, so it is reported as not covered instead of refusing the
        # result. A reacting two-phase equilibrium limit is a pending item of the roadmap.
        return None, {'volumeId': closure.owner, 'time': float(times[-1]), 'T': temperature, 'P': pressure,
                      'reactions': [r['id'] for r in config['reactions']], 'finalAmounts': [float(v) for v in n],
                      'anchor': closure.anchor, 'covered': False,
                      'reason': ('The equilibrium-limit check covers single-phase package volumes. This volume holds more than one '
                                 'phase, so the distance to chemical equilibrium is not measured here; the kinetic state, the '
                                 'package closure and the conservation checks are unaffected.')}
    provider = ce.PackagePhase(mezclas.Sistema(bridge.PACKAGE_ALIASES.get(closure.package, closure.package), closure.species,
                                               solo_liquido=closure.liquid_only), kind, anchor=closure.anchor)
    A = _element_rows(closure, config)
    state = ce.evaluate_reactions(provider, NU, T=temperature, P=pressure, n=n, phase_id=kind, standard_state=ce.STANDARD_STATES[kind])
    certificate = ce.certify_reactions(state, n0=n0, A=A)
    equilibrium = ce.solve_extents(provider, NU, n0, temperature, pressure, A)
    enthalpy = bridge.reaction_enthalpy(closure.package, closure.species, NU, temperature, pressure, phase='liquid', n=n,
                                        anchor=closure.anchor, liquid_only=closure.liquid_only)
    distance = float(np.max(np.abs(np.asarray(n) - np.asarray(equilibrium['moles']))) / max(float(np.sum(n0)), 1e-300))
    detail = {'volumeId': closure.owner, 'time': float(times[-1]), 'T': temperature, 'P': pressure, 'reactions': [r['id'] for r in config['reactions']],
              'finalAmounts': [float(v) for v in n], 'equilibriumAmounts': equilibrium['moles'],
              'affinityRT': state.get('affinity_RT'), 'lnK': state.get('lnK'),
              'kineticStateCertified': bool(certificate.get('certified')), 'elementResidual': certificate.get('element_residual'),
              'reactionEnthalpy': enthalpy['dH'], 'reactionEnthalpyUnit': 'J/mol', 'anchor': closure.anchor,
              'stabilityScope': 'liquid trials only' if closure.liquid_only else 'package candidate phases'}
    return _limit_row(closure, distance, open_material), detail


def _element_rows(closure, config):
    """The model's declared element rows (charge rows included), the same ones the kinetic admission checked."""
    return np.array([[float(sp.Rational(str(row.get(str(i), 0)))) for i in closure.components] for row in config['elements'].values()])


def _limit_row(closure, distance, open_material):
    row = {'id': 'reactions.equilibrium_limit.' + closure.owner, 'valor': distance, 'tolerancia': 1e-3,
           'descripcion': ('Largest |n_i(final) - n_i(equilibrium)| / sum n_i(0), with the equilibrium certified by the package at the final T and P '
                           'and the initial element inventory. Above tolerance, the kinetic state has not reached the chemical-equilibrium limit '
                           '(too short a horizon, or rate laws inconsistent with K(T)); it is a diagnostic, not a solver failure.')}
    if open_material:
        row['descripcion'] = ('Largest composition distance to certified chemical equilibrium at the final T, P and current element inventory. '
            'A continuously driven kinetic operating point need not reach this limit; this is a diagnostic, not a solver failure.')
    return row


def _eos_reaction_limit(closure, config, NU, n0, n, temperature, pressure, time, open_material):
    """`reaction_limit` of a cubic EOS package, in the declared single phase (liquid or vapour)."""
    try:
        r = bridge.reaction_equilibrium(closure.package, closure.species, NU, n, n0, temperature, pressure, phase=closure.kind,
                                        anchor=closure.anchor, elements=_element_rows(closure, config))
    except bridge.DerivedThermoError as error:
        # The limit is a diagnostic: without it the integrated states stay valid, and the row carries no value.
        reason = 'the chemical-equilibrium limit of the declared ' + closure.kind + ' phase could not be evaluated: ' + error.message
        return ({'id': 'reactions.equilibrium_limit.' + closure.owner, 'valor': None, 'tolerancia': 1e-3,
                 'descripcion': 'Not available, not a passed check: ' + reason},
                {'volumeId': closure.owner, 'time': time, 'T': temperature, 'P': pressure, 'reactions': [q['id'] for q in config['reactions']],
                 'finalAmounts': [float(v) for v in n], 'phase': closure.kind, 'anchor': closure.anchor,
                 'unavailable': {'code': 'reaction_limit_' + error.code.lower(), 'message': 'Volume ' + closure.owner + ': ' + reason}})
    distance = float(np.max(np.abs(n - np.asarray(r['moles']))) / max(float(np.sum(n0)), 1e-300))
    detail = {'volumeId': closure.owner, 'time': time, 'T': temperature, 'P': pressure, 'reactions': [q['id'] for q in config['reactions']],
              'finalAmounts': [float(v) for v in n], 'equilibriumAmounts': r['moles'], 'affinityRT': r['affinity_RT'], 'lnK': r['lnK'],
              'kineticStateCertified': r['state_certified'], 'elementResidual': r['element_residual'],
              'reactionEnthalpy': r['dH'], 'reactionEnthalpyUnit': 'J/mol', 'anchor': closure.anchor,
              'stabilityScope': 'package candidate phases', 'phase': closure.kind, 'standardState': r['standard_state'],
              'equilibriumPhaseStable': r['stability']['stable'], 'equilibriumPhaseMinTm': r['stability']['min_tm']}
    row = _limit_row(closure, distance, open_material)
    if not r['stability']['stable']:
        row['descripcion'] += (' The equilibrium composition is not a stable ' + closure.kind + ' phase of the package at this T and P: '
                               'the limit is the one constrained to the declared phase.')
    return row, detail


def declared_volume_row(closure, samples):
    """Check row of a liquid closure whose volume is also a datum: the largest relative difference from the package volume over
    the published closure values, or None when no volume is declared."""
    if not getattr(closure, 'declared_volumes', None) or not samples:
        return None
    declared = [float(closure.system._datum(key, {'L': 3})) for key in closure.declared_volumes]
    return {'id': 'thermodynamics.declared_volume.' + closure.owner, 'tolerancia': DECLARED_VOLUME_TOLERANCE,
            'valor': max(abs(V - values['V']) / V for V in declared for values in samples),
            'descripcion': ('Largest |V_declared - V_package| / V_declared at published samples. The declared volume sets the concentrations and the '
                            'package volume sets U = H - P V: a rate of total order m is off by (m - 1) times this value. The tolerance is below '
                            'the mean error of the liquid volumes of the package itself (about 7 % for Peng-Robinson, 18 % for PSRK), so a measured volume may fail. '
                            "If it fails, declare the package volume, or use a prescribed-pressure volume with version 2 of the kinetic declaration "
                            "(volumeSource {kind: 'control_volume'}).")}


def refuse_declared_volumes(closures, route):
    """Steady and network results have no row for the difference, so a declared liquid volume is refused there."""
    for closure in closures:
        if getattr(closure, 'declared_volumes', None):
            error = LoweringError('declared_volume_route', 'Volume ' + closure.owner + ': ' + route + ' execution takes the liquid volume of ' + closure.package
                                  + ' from the closure; the declared volume (' + ', '.join(closure.declared_volumes) + ') would be a second one. Use a '
                                  "prescribed-pressure volume, with version 2 of the kinetic declaration (volumeSource {kind: 'control_volume'}) if it reacts.")
            error.diagnostics[0].update({'volumeId': closure.owner, 'dataIds': closure.declared_volumes})
            raise error


class SteadyClosures:
    """Package closures inside the version-5 steady residual (demo-02-steady).

    The closure outputs are algebraic unknowns of the steady residual that the package eliminates:
    at every residual and finite-difference Jacobian evaluation the closure inputs (amounts, energy
    inventory, mechanical datum) are formed from the steady unknowns and passed to the same
    `derived_bridge` calls as dynamic execution. Phase presence is the certified flash at that
    point, never assumed.
    """

    def __init__(self, system, volumes):
        self.system = system
        self.closures = [PackageClosure(system, volume) for volume in volumes]
        refuse_declared_volumes(self.closures, 'steady')
        self.outputs = [q for closure in self.closures for q in closure.outputs]
        self.symbols = [sp.Dummy('closure' + str(i), real=True) for i in range(len(self.outputs))]
        self.symbol_map = dict(zip(self.outputs, self.symbols))
        self.dependencies = []

    def constants(self):
        values = {}
        for closure in self.closures:
            values.update(closure.constants)
            for inlet in closure.inlets.values():
                values.update(inlet['values'])
        return values

    def bind(self, unknowns, symbols, expand):
        """Express each closure input in steady unknowns; outputs must not feed back."""
        mapping = dict(zip(unknowns, symbols))
        for closure in self.closures:
            functions, used = [], set()
            for quantity in [*closure.amounts, closure.energy, closure.mechanical]:
                value = si_magnitude(expand(quantity)).xreplace(mapping)
                free = value.atoms(sp.core.function.AppliedUndef)
                if value.has(*self.outputs) or free or value.free_symbols - set(symbols):
                    raise LoweringError('closure_input_unresolved', 'Express the closure input ' + str(quantity) +
                                        ' of ' + closure.owner + ' in steady unknowns and data (select its reconstruction).')
                used |= value.free_symbols
                functions.append(lambdify_numeric([symbols], value, modules='numpy'))
            closure.inputs = [lambda t, y, fn=fn: float(fn(y)) for fn in functions]
            self.dependencies.append(used)

    def evaluate_block(self, closure, time, values):
        """One volume for block Jacobian probes, with the existing trial rejection semantics."""
        try:
            return closure.evaluate(time, values, 'steady')[0]
        except (LoweringError, Detencion) as error:
            raise ValueError('Package closure: '+str(error)) from error

    def vector(self, values):
        # A package failure at a trial point is an inadmissible evaluation for the damped Newton,
        # reported through its own structured failure; it is never clipped or replaced.
        values = np.asarray(values, dtype=float)
        try:
            return np.concatenate([closure.evaluate(0., values, 'steady')[0] for closure in self.closures])
        except (LoweringError, Detencion) as error:
            raise ValueError('Package closure: ' + str(error)) from error

    def evaluate(self, values):
        values = np.asarray(values, dtype=float)
        return [closure.evaluate(0., values, 'publication') for closure in self.closures]

    def depends(self, expression, symbols):
        """Unknown columns an expression reaches directly or through a closure output."""
        columns = {i for i, q in enumerate(symbols) if expression.has(q)}
        offset = 0
        for closure, used in zip(self.closures, self.dependencies):
            if any(expression.has(s) for s in self.symbols[offset:offset + len(closure.outputs)]):
                columns |= {i for i, q in enumerate(symbols) if q in used}
            offset += len(closure.outputs)
        return columns

    def report(self, unit, ids):
        """Compilation identity of each closure: package, specification, outputs and package constants."""
        rows = []
        for closure in self.closures:
            constants = dict(closure.constants)
            for inlet in closure.inlets.values():
                constants.update(inlet['values'])
            rows.append({'volumeId': closure.owner, 'package': closure.package, 'mode': 'single_phase' if closure.single else 'equilibrium',
                         'specification': closure.spec, 'anchor': closure.anchor, 'liquidOnly': closure.liquid_only,
                         'outputs': [{'id': ids.get(q, str(q)), 'unit': unit(q)} for q in closure.outputs],
                         'constants': [{'id': ids.get(q, str(q)), 'value': float(v), 'unit': unit(q)} for q, v in constants.items()]})
        return rows

    def publication(self, root, unit, ids):
        """Closure outputs, phase set and fresh certificates at the steady root."""
        output, checks, details = [], [], []
        for closure, (row, values) in zip(self.closures, self.evaluate(root)):
            for q, value in zip(closure.outputs, row):
                output.append((ids.get(q, str(q)), str(q), unit(q), float(value)))
            certificate = values['certificate']
            if closure.single:
                ratio = certificate['residual'] / certificate['scale']
                checks.append({'id': 'thermodynamics.closure.' + closure.owner, 'valor': ratio, 'tolerancia': 1e-9,
                               'descripcion': 'Single-phase package temperature reconstruction at the steady root; stability of the declared phase tested.'})
            else:
                value = certificate['ratio'] if certificate['certified'] else max(certificate['ratio'], 2.)
                checks.append({'id': 'thermodynamics.closure.' + closure.owner, 'valor': value, 'tolerancia': 1.,
                               'descripcion': 'Largest package-certificate residual divided by its tolerance at the steady root (fresh equilibrium, balance and stability checks).'})
            reason = closure.admits(values['phase_set'])
            if reason:
                raise LoweringError('politica_incumplida', 'At the steady root: ' + reason)
            details.append({**closure.describe(), 'phaseSet': list(values['phase_set'])})
        return output, checks, details
