"""What the on-disk store keeps of a template, and what must match before it is used again.

Four kinds of entry, all in the format of `template_store`:

- `replay`: the complete replayed deduction of a template and its certificate (one cold replay of an
  instance matched it, RI-1). It holds no declared number, except those that the replay read.
- `plan`: the lowered template, for one complete document. Its numbers are part of the content.
- `instance` and `stage`: the same two results for one named instance of a flowsheet or index set;
  like the replay and the plan, the first holds only the numbers read and the second all of them.
  They only save work on this computer; an application ships `replay` and `plan` entries.

The dimensions in the header repeat, in readable form, what the content signature already fixes. No
entry is ever used for another component set, package, phase policy, stage count or mode.
"""
import hashlib
from importlib import import_module
import json

from core.mathematics.expression_codec import Unencodable, pack, register, unpack
from core.mathematics.session import OperationReceipt, ReplayResult
from . import preparation_cache, template_store
from .equation_manipulation import EquationGraph

register('PhysicalGraph', EquationGraph)
register('OperationReceipt', OperationReceipt)
register('ReplayResult', ReplayResult)

# A lowered plan holds admitted numbers, so it also depends on the numerical and property libraries.
_LIBRARIES = ('numpy', 'scipy', 'thermo', 'chemicals', 'fluids')


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def dimensions(model):
    components = model.get('componentes') or []
    selection = (model.get('motores') or {}).get('derivedExecution') or {}
    return {'componentCount': len(components),
            'components': [(c.get('identidadQuimica') or {}).get('cas') or c.get('nombre') for c in components],
            'packages': [{'model': p.get('modelo'), 'contentDigest': hashlib.sha256(canonical(p).encode()).hexdigest()}
                         for p in (model.get('termodinamica') or {}).get('paquetes', [])],
            'phasePolicies': [v.get('termodinamica') for v in model.get('volumenes') or []],
            'stageCount': 1, 'mode': 'steady' if selection.get('version') == 5 else 'dynamic'}


def _header(kind, content, model):
    from .equation_workbench import SOURCE_REVISION
    signature = hashlib.sha256(canonical([kind, SOURCE_REVISION, content]).encode()).hexdigest()
    head = template_store.header(signature, dimensions(model))
    if head is not None:
        head['kind'] = kind
        if kind in ('plan', 'stage'):
            head['libraries'] = {name: import_module(name).__version__ for name in _LIBRARIES}
    return head


def load(kind, content, model):
    if not template_store.enabled():
        return None
    head = _header(kind, content, model)
    body = None if head is None else template_store.read(head)
    if body is None:
        return None
    try:
        return unpack(body)
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, ArithmeticError, RecursionError, NotImplementedError):
        template_store.count('ignored')
        return None


def save(kind, content, model, value):
    if not template_store.enabled():
        return
    head = _header(kind, content, model)
    if head is None:
        return
    try:
        template_store.write(head, pack(value))
    except Unencodable:
        template_store.count('unencodable')


def _content(source, full):
    return [preparation_cache._skeleton(source), full]


def load_replay(source, full, definition, revision):
    """Put a stored replay in the in-process cache. Returns True when its certificate matches."""
    value = load('replay', _content(source, full), source)
    if value is None:
        return False
    if install_replay(source, full, definition, revision, value):
        return True
    template_store.count('ignored')
    return False


def install_replay(source, full, definition, revision, value):
    """Keep a stored replay after its reads and its signatures are checked against this document."""
    from core.compilador.derived_graph import source_signature
    try:
        for history, key in ((full, 'full'), (definition, 'active')):
            reads, result, signature = value[key]
            result.definition = history
            if (any(preparation_cache._value(source, name) != text for name, text in reads)
                    or source_signature(source, result) != signature):
                raise ValueError('The stored replay does not belong to this document.')
        for history, key in ((full, 'full'), (definition, 'active')):
            preparation_cache.keep_structure(source, history, revision, dict(value[key][0]), value[key][1])
    except (ValueError, TypeError, KeyError, AttributeError):
        return False
    from .template_instance import mark_certified   # the entry exists only after its cold replay matched (RI-1)
    mark_certified(tuple(preparation_cache.replay_identity(source, history, False, revision) for history in (full, definition)))
    return True


def save_replay(source, full, definition, revision):
    value = replay_value(source, full, definition, revision)
    if value is not None:
        save('replay', _content(source, full), source, value)


def replay_value(source, full, definition, revision):
    """The kept replays of a document as they are stored, or None when one is no longer in memory."""
    from dataclasses import replace
    from core.compilador.derived_graph import source_signature
    value = {}
    for history, key in ((full, 'full'), (definition, 'active')):
        reads, result = preparation_cache.kept_structure(source, history, revision)
        if result is None:
            return None
        # The definition is the document's own; it returns from there.
        value[key] = (reads, replace(result, definition=None), source_signature(source, result))
    return value
