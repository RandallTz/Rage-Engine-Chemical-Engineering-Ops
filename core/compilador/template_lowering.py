"""Bind an admitted explicit template plan to a verified instance identity map.

Only in-process expansion results may enter this adapter. The equation workbench
has already replayed their source and proved the target signatures. Mutable
closure caches and seeds never travel between instances. Uncached preparation
remains the reference, and unsupported plans use ordinary DerivedSystem.
"""
import copy
import hashlib
import json
from collections import OrderedDict
from threading import RLock
from dataclasses import fields, is_dataclass
import re
from types import MappingProxyType, MethodType
from types import SimpleNamespace

import numpy as np
import sympy as sp

from core.mathematics.preparation import proof_reuse, reuse_allowed, symbolic_context
from core.mathematics.proofs import exact, exact_items, structure
from core.modelo import compiled_template
from core.modelo.equation_workbench import SOURCE_REVISION, _known_unit, build
from core.modelo.preparation_cache import _clone, kept_replay
from core.modelo.template_replay import rename_structure
from .derived import DerivedSystem
from .derived_graph import LoweringError

class TemplatePlan(DerivedSystem):
    """A lowered template. Its own report is presentation that no instance uses, so it is made when asked."""

    def _report(self):
        self._admitted = [closure.describe() for closure in self.closures]
        return None

    # The three symbolic questions of an explicit lowering. In the recorded laws the data are still
    # parameter symbols, so another instance of the same template, or other data, asks the same ones.
    # Each answer is a function of its complete key; every numerical check runs again for each data set.
    def _answered(self, question, expressions, answer, replacements=MappingProxyType({}), rates=MappingProxyType({})):
        if self.nonlinear or not proof_reuse() or not all(map(exact, (*expressions, *replacements, *rates))):
            return answer()
        key = (question, tuple(expressions), tuple(map(structure, expressions)), exact_items(replacements), exact_items(rates), symbolic_context())
        asked = self.__dict__.setdefault('_asked', {})
        with _plan_lock:
            if key in _normalized:
                _normalized.move_to_end(key)
                asked[key] = _normalized[key]
                return asked[key]
        value = answer()
        asked[key] = value
        _remember(key, value)
        return value

    def _normalize(self, expression):
        return self._answered('normal', (expression,), lambda: DerivedSystem._normalize(self, expression), self.replacements, self.rates)

    def _reconstruction(self, equation, q):
        return self._answered('reconstruction', (equation, q), lambda: DerivedSystem._reconstruction(self, equation, q))

    def _explicit_rate(self, equation, derivative, key):
        if self.is_dae:   # its rows are also rearranged by the retained rates, which are not in the key
            return DerivedSystem._explicit_rate(self, equation, derivative, key)
        return self._answered('rate', (equation, derivative), lambda: DerivedSystem._explicit_rate(self, equation, derivative, key),
                              self.replacements)

    def answers(self):
        """The symbolic half of this lowering, grouped by what each answer depends on: no declared number is in it."""
        groups = {}
        for (question, expressions, _, replacements, rates, _), value in self._asked.items():
            groups.setdefault((replacements, rates), []).append((question, expressions, value))
        plain = lambda items: {k: v for k, v, _, _ in sorted(items, key=lambda item: item[2:])}
        return [((plain(replacements), plain(rates)), rows) for (replacements, rates), rows in groups.items()]

    @property
    def report(self):
        if self._published is None:
            # The report states the closures as admitted, whatever was evaluated since. It is written
            # over a copy, so threads that share this plan never see each other's replacement.
            self.replayed, self.graph   # found once here, not once more by the copy
            view = copy.copy(self)
            view.closures = [copy.copy(closure) for closure in self.closures]
            for closure, row in zip(view.closures, self._admitted):
                closure.describe = lambda row=row: copy.deepcopy(row)
            self._published = DerivedSystem._report(view)
        return self._published

    @report.setter
    def report(self, value):
        self._published = value


    def __getattr__(self, name):
        # A plan read from the store takes its replay from the certified one when somebody asks.
        if name in ('replayed', 'graph') and 'model' in self.__dict__:
            definition = self.model['motores']['equationWorkbench']
            if kept_replay(self.model, SOURCE_REVISION) is None:
                compiled_template.load_replay(self.model, {**definition, 'cursor': len(definition['operations'])}, definition, SOURCE_REVISION)
            self.replayed = build(self.model)
            self.graph = self.replayed.graph
            return self.__dict__[name]
        raise AttributeError(name)


# Compiled functions, evaluated closures and objects rebuilt from others never go to the store.
_REBUILT = ('numeric', 'block_jacobian', 'jacobian', 'runtime_guards', 'replayed', 'graph', '_published', '_steady', '_bound', '_asked')
_CLOSURE_REBUILT = ('cache', 'seed', 'evaluations', 'system', 'inputs')


def _state(system):
    """The plain content of an admitted, explicit system: expressions, documents and numbers."""
    state = {}
    for name, value in system.__dict__.items():
        if name in _REBUILT:
            continue
        if name == 'closures':
            value = [{k:v for k,v in closure.__dict__.items() if k not in _CLOSURE_REBUILT} for closure in value]
        elif isinstance(value, MethodType) and value.__self__ is system:
            value = {'boundMethod': value.__func__.__name__}
        state[name] = value
    return state


def _storable(system):
    """The store rebuilds one kind of closure. A plan with any other kind stays in memory only."""
    from .derived_closure import PackageClosure
    return all(type(closure) is PackageClosure for closure in system.closures)


def _restore(cls, state):
    from .derived_closure import PackageClosure
    system = cls.__new__(cls)
    closures = []
    for fields_ in state.pop('closures'):
        closure = PackageClosure.__new__(PackageClosure)
        closure.__dict__.update(fields_)
        closures.append(closure)
    for name, value in state.items():
        if isinstance(value, dict) and set(value) == {'boundMethod'}:
            if value['boundMethod'] not in ('_closure_event_state', '_closure_admite'):
                raise ValueError('Unknown entry point.')
            value = MethodType(getattr(DerivedSystem, value['boundMethod']), system)
        system.__dict__[name] = value
    missing = {'lowered', 'algebraic_block', 'hydraulic_guards', 'states', 'time', 'rates'} - set(system.__dict__)
    if missing or any(sp.Derivative(q, system.time) not in system.rates for q in system.states):
        raise ValueError('The stored plan is not complete.')
    return system, closures


def _load_plan(model):
    state = compiled_template.load('plan', model, model)
    if state is None:
        return None
    try:
        plan, closures = _restore(TemplatePlan, state)
        plan._published = None
        _runtime(plan, closures, lambda key, value: value)
        return plan
    except (ValueError, KeyError, TypeError, AttributeError, LoweringError):   # an unusable file is lowered again
        compiled_template.template_store.count('ignored')
        return None


_plans = OrderedDict()
_normalized = OrderedDict()
_plan_lock = RLock()


def _remember(key, value):
    with _plan_lock:
        _normalized[key] = value
        while len(_normalized) > 8192:
            _normalized.popitem(last=False)


_recalled = OrderedDict()   # publication -> the questions it answered


def recalled(mark):
    """Whether every answer of this publication is still in memory."""
    with _plan_lock:
        return mark in _recalled and all(key in _normalized for key in _recalled[mark])


def recall(groups, mark):
    """Put the answers of a published template in memory (`TemplatePlan.answers`)."""
    keys = []
    for (replacements, rates), rows in groups:
        items = exact_items(replacements), exact_items(rates)
        for question, expressions, value in rows:
            if question not in ('normal', 'reconstruction', 'rate'):
                raise ValueError('Unknown symbolic question.')
            keys.append((question, tuple(expressions), tuple(map(structure, expressions)), *items, symbolic_context()))
            _remember(keys[-1], value)
    with _plan_lock:
        _recalled[mark] = keys
        while len(_recalled) > 64:
            _recalled.popitem(last=False)


def compile_template(model):
    """Bounded internal plan cache, never a cache of solved instance state.

    Include the complete recipe, data, selection, source identities, producer
    revision and proof context. Plans stay private to preparation; each
    instance gets a fresh runtime through bind_stage.
    """
    if not reuse_allowed():
        return DerivedSystem(model)
    from core.modelo.equation_workbench import SOURCE_REVISION
    key = hashlib.sha256(json.dumps([SOURCE_REVISION,model,
        sorted(sp.srepr(a) for a in sp.assumptions.global_assumptions)],
        sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    with _plan_lock:
        if key in _plans:
            _plans.move_to_end(key)
            return _plans[key]
    plan = _load_plan(model)
    if plan is None:
        plan = TemplatePlan(copy.deepcopy(model))
        if not plan.nonlinear and plan.scaled is None and plan.algebraic_block is None and _storable(plan):
            compiled_template.save('plan', model, model, _state(plan))
    with _plan_lock:
        _plans[key] = plan
        while len(_plans)>4:
            _plans.popitem(last=False)
    return plan


def steady_plan(source):
    """The zero-rate specialization of a lowered template: (plan, admitted system, Transform), made once per plan."""
    from core.modelo.steady_transform import steady_transform
    with _plan_lock:
        kept = getattr(source, '_steady', None)
    if kept is None:
        transformed, system = steady_transform(source.model, source)
        kept = (system, transformed)
        if reuse_allowed() and isinstance(source, TemplatePlan):
            with _plan_lock:
                source._steady = kept
    return (source, *kept)


class IdentityBinding:
    # These fields contain protocol/physical literals, not model identities.
    # An outlet named "liquid" must not rename the formation anchor or phase.
    LITERAL_FIELDS = frozenset({'kind','anchor','mode','format','unit','unitSI','spec','specification',
        'closureStrategy','candidatePhases','phaseSet','phases','phase','fase','tipo','family','rule',
        'relationKind','domain','status','signature_status','method','metodo','metodoSolicitado'})
    def __init__(self, source, instance):
        self.source = source
        self.instance = instance
        mapping = instance['provenance']['identityMap']
        self.owners = {**mapping['volumes'], **mapping['streams'], **mapping['exchanges']}
        self.identities = {**mapping['equations'], **mapping['quantities'], **mapping['ports'],
                           **self.owners, source.model['id']:instance['model']['id']}
        self.memo = {}
        self.order = {old:i for i,old in enumerate(mapping['equations'])}
        self.parameters = {}
        for quantity, symbol in source.parameter_symbols.items():
            if str(symbol).startswith('package_'):
                mapped = self.expression(quantity)
                target = sp.Symbol('package_'+hashlib.sha256(sp.srepr(mapped).encode()).hexdigest()[:12],real=True)
                self.parameters[symbol] = target
                self.identities[str(symbol)] = str(target)

    def name(self, value):
        for old, new in self.owners.items():
            value = re.sub(r'(?<=__)'+re.escape(old)+r'(?=__|$|\()', lambda _:new, value)
        return value

    def expression(self, value):
        symbols = {q:sp.Symbol(self.name(str(q)), **q._assumptions_orig)
                   for q in value.atoms(sp.Symbol) if self.name(str(q)) != str(q)}
        functions = {}
        for q in sorted(value.atoms(sp.core.function.AppliedUndef), key=lambda q:len(sp.srepr(q))):
            name = self.name(q.func.__name__)
            args = tuple(a.xreplace({**symbols, **functions}) for a in q.args)
            functions[q] = (sp.Function(name, **q.func._kwargs) if name != q.func.__name__ else q.func)(*args)
        mapping = {**symbols, **functions, **getattr(self,'parameters',{})}
        return rename_structure(value, mapping)

    def bind(self, value):
        if isinstance(value, sp.Basic):
            if id(value) not in self.memo:
                self.memo[id(value)] = self.expression(value)
            return self.memo[id(value)]
        if isinstance(value, str):
            if value in self.identities:
                return self.identities[value]
            # Transform datum ids embed the selected equation id. Match the
            # complete equation token, not arbitrary owner text in labels.
            if value.startswith('steadyTransform.'):
                for old, new in self.instance['provenance']['identityMap']['equations'].items():
                    prefix = 'steadyTransform.' + old + '.'
                    if value.startswith(prefix):
                        return 'steadyTransform.' + new + value[len(prefix)-1:]
            prefixes = [value[:i] for i, letter in enumerate(value) if letter == '.' and value[:i] in self.order]
            if prefixes:
                old = min(prefixes, key=self.order.__getitem__)
                return self.instance['provenance']['identityMap']['equations'][old] + value[len(old):]
            value = self.name(value)
            value = value.replace(self.source.model['id']+'.derived',self.instance['model']['id']+'.derived')
            return re.sub(r'(?<![a-zA-Z0-9])(?:x[0-9a-f]{10}|package_[0-9a-f]{12})(?![a-zA-Z0-9])',
                          lambda match:self.identities.get(match[0],match[0]),value)
        if value is None or isinstance(value, (bool, int, float)):
            return value
        if id(value) in self.memo:
            return self.memo[id(value)]
        if isinstance(value, np.ndarray):
            return value.copy()
        if isinstance(value, (dict, MappingProxyType)):
            result = {}; self.memo[id(value)] = result
            result.update((k,copy.deepcopy(v)) if k in self.LITERAL_FIELDS else (self.bind(k),self.bind(v))
                          for k,v in value.items())
            return MappingProxyType(result) if isinstance(value, MappingProxyType) else result
        if isinstance(value, (list, tuple, set, frozenset)):
            return type(value)(self.bind(v) for v in value)
        if is_dataclass(value):
            result = type(value)(**{f.name:self.field(f.name,getattr(value,f.name)) for f in fields(value)})
            self.memo[id(value)] = result
            return result
        if callable(value):
            # Pure numeric AST kernels bind slot indices and scalar constants.
            # Runtime wrappers capturing a system are rebuilt below.
            return value
        if hasattr(value, '__dict__'):
            result = type(value).__new__(type(value)); self.memo[id(value)] = result
            result.__dict__.update({k:self.field(k,v) for k,v in value.__dict__.items()})
            return result
        return copy.deepcopy(value)

    def field(self,key,value):
        return copy.deepcopy(value) if key in self.LITERAL_FIELDS else self.bind(value)


def bind_stage(source, instance):
    """A fresh stage system of one instance; its symbolic half is bound once per plan and instance document."""
    if not reuse_allowed() or source.nonlinear or source.scaled is not None or source.algebraic_block is not None or getattr(source, 'provider_laws', False):
        return DerivedSystem(instance['model'])   # laws of a provider are compared with the data of each instance
    if not isinstance(source, TemplatePlan) or not reuse_allowed():
        return _bind(source, instance)
    key = hashlib.sha256(json.dumps([instance['model'], instance['provenance']['identityMap']],
        sort_keys=True, separators=(',',':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    with _plan_lock:
        kept = source.__dict__.setdefault('_bound', OrderedDict())
        prototype = kept.get(key)
        if prototype is not None:
            kept.move_to_end(key)
    if prototype is None:
        content = [source.model, instance['model'], instance['provenance']['identityMap']]
        prototype = _load_stage(content, instance['model'])   # kept unevaluated: only its fresh copies ever run
        if prototype is None:
            prototype = _bind(source, instance)
            if _storable(prototype): compiled_template.save('stage', content, instance['model'], _state(prototype))
        with _plan_lock:
            kept[key] = prototype
            while len(kept) > 16:
                kept.popitem(last=False)
    stage = DerivedSystem.__new__(DerivedSystem)
    for name, value in prototype.__dict__.items():
        if name not in ('numeric','block_jacobian','jacobian','runtime_guards','closures','report'):
            stage.__dict__[name] = copy.copy(value) if type(value) in (dict, list, set) else value.copy() if isinstance(value, np.ndarray) else value
    stage.model = copy.deepcopy(prototype.model)
    stage.lowered = copy.deepcopy(prototype.lowered)
    stage.selection = stage.model['motores']['derivedExecution']
    stage.replayed = _clone(prototype.replayed)
    stage.graph = stage.replayed.graph
    _runtime(stage, prototype.closures, lambda key, value: copy.copy(value) if type(value) in (dict, list, set) else value)
    stage.report = copy.deepcopy(prototype.report)
    return stage


def _load_stage(content, model):
    replayed = kept_replay(model, SOURCE_REVISION)
    state = None if replayed is None else compiled_template.load('stage', content, model)
    if state is None:
        return None
    try:
        stage, closures = _restore(DerivedSystem, state)
        stage.replayed, stage.graph = replayed, replayed.graph
        report = stage.report
        _runtime(stage, closures, lambda key, value: value)
        stage.report = report
        return stage
    except (ValueError, KeyError, TypeError, AttributeError, LoweringError):   # an unusable file is lowered again
        compiled_template.template_store.count('ignored')
        return None


def _bind(source, instance):
    binder = IdentityBinding(source, instance)
    stage = DerivedSystem.__new__(DerivedSystem)
    binder.memo[id(source)] = stage
    excluded = {'model','selection','numeric','block_jacobian','jacobian','report','runtime_guards','closures','replayed','graph','_published','_admitted','_steady','_bound','_asked'}
    for key,value in source.__dict__.items():
        if key not in excluded:
            setattr(stage,key,binder.field(key,value))
    stage.model = copy.deepcopy(instance['model'])
    stage.lowered['nombre'] = stage.model['nombre']
    stage.lowered['datos'].update(copy.deepcopy(stage.model['datos']))
    stage.selection = stage.model['motores']['derivedExecution']
    from core.modelo.template_replay import bind_replay, source_labels
    mapping = instance['provenance']['identityMap']
    # The instance service has already bound and certified this replay.
    stage.replayed = kept_replay(stage.model, SOURCE_REVISION) or bind_replay(source.replayed, stage.model['motores']['equationWorkbench'],
        binder.expression, lambda key: mapping['equations'].get(key,key),
        mapping['quantities'], binder.owners, _known_unit, source_labels(stage.model))
    stage.graph = stage.replayed.graph
    expected = binder.bind(source.selection)
    expected['sourceSignature'] = stage.selection['sourceSignature']
    if expected != stage.selection:
        raise ValueError('Verified instance selection differs from the generic compiled plan.')
    _runtime(stage, source.closures, binder.field)
    stage.report = stage._report()
    return stage


def _runtime(stage, closures, field):
    """Private closures, compiled functions and Jacobian of one stage; nothing evaluated travels."""
    for name, value in list(stage.__dict__.items()):
        if isinstance(value, MethodType) and isinstance(value.__self__, DerivedSystem):
            stage.__dict__[name] = MethodType(value.__func__, stage)   # event and admission entry points
    stage.closures = []
    for closure in closures:
        target = type(closure).__new__(type(closure))
        for key,value in closure.__dict__.items():
            if key not in ('cache','seed','fingerprint','evaluations','system','inputs'):
                setattr(target,key,field(key,value))
        target.system = stage; target.cache = {}; target.seed = None
        # The package fingerprint is immutable admission provenance. Runtime
        # caches and Newton seeds are independent, but the report must retain
        # the certified generic package identity before its first evaluation.
        target.fingerprint = closure.fingerprint; target.evaluations = 0
        stage.closures.append(target)
    if stage.closures:
        from .derived_closure import ClosureRuntime
        stage.numeric = ClosureRuntime(stage)
    else:
        from .explicito import SistemaExplicito
        stage.numeric = SistemaExplicito(stage.lowered)
    stage.runtime_guards = [(stage.numeric._compilar(stage._ast(e),'derived validity'),strict,key,label)
                            for e,strict,key,label in stage.margins]
    stage.configure_jacobian()


def bind_steady_defaults(source_dynamic, source_steady, transform, instance):
    """Reuse generic zero-rate admission/defaults; network residuals remain global.

    This returns metadata and numerical arrays only, never a second solver or
    a callable retaining another stage's closure state.
    """
    from .steady import signature, read_report
    # Existing Transform data may retain user-edited identities. Their collision
    # and reuse rules belong to the ordinary Transform; do not guess a remap.
    if any(key.startswith('steadyTransform.') for key in source_dynamic.model['datos']):
        from core.modelo.steady_transform import prepare_steady_transform
        from .steady import SteadySystem
        transformed = prepare_steady_transform(instance['model'])
        return transformed, SteadySystem(transformed['model'])
    binding = IdentityBinding(source_dynamic,instance)
    model = copy.deepcopy(instance['model'])
    for key,datum in transform['model']['datos'].items():
        if source_dynamic.model['datos'].get(key) != datum:
            model['datos'][binding.bind(key)] = binding.bind(datum)
    selected = binding.bind(source_steady.selection)
    selected['sourceSignature'] = model['motores']['derivedExecution']['sourceSignature']
    model['motores']['derivedExecution'] = selected
    model['estudio'] = copy.deepcopy(transform['model']['estudio'])
    report = binding.bind(source_steady.report)
    report.update(selection=selected,sourceModelId=model['id'],sourceSignature=selected['sourceSignature'],
        formulationSignature=signature(selected),settingsSignature=signature(selected['nonlinear']),
        dataSignature=signature({k:v['declaracion'] for k,v in model['datos'].items()}),
        signature=signature([selected,model['datos'],model['estudio']]))
    read_report(report)
    stage = SimpleNamespace(selection=selected,config=selected['nonlinear'],report=report,
        seed=source_steady.seed.copy(),bounds=source_steady.bounds.copy(),scales=source_steady.scales.copy(),
        residual_scales=source_steady.residual_scales.copy(),checks=binding.bind(source_steady.checks))
    transformed = {'format':'rage.steady-transform','version':1,'model':model,
        'dynamicSelection':copy.deepcopy(instance['model']['motores']['derivedExecution']),
        'dynamicSignature':signature(instance['model']['motores']['derivedExecution']),'report':report}
    return transformed,stage
