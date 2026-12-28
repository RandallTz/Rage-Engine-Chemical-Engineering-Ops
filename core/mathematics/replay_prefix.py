"""Reuse of an already replayed history prefix (F9, authoring speed).

A replay is a pure function of its source graph, declared units, unit resolver,
SymPy global assumptions and ordered operations. When a complete replay succeeds, its
final state is kept in bounded memory. A later replay of the same source whose
history starts with exactly those operations continues from that state, so an
appended operation is the only one executed. Every operation, including the
continued ones, still runs the same code with the same checks.

- The match is on content, never on a digest or an object identity: the source
  equations, their order, metadata, names, owners and units, and the exact text
  of each operation with its pinned signatures. An edited or tampered earlier
  operation therefore cannot match, and is replayed and checked in full.
- Rejected replays are never kept. Nothing here is persisted or read from a
  document, and `preparation_policy(cached=False)` disables it, so independent
  uncached verification stays a full replay from the source. Non-default SymPy
  evaluation flags disable it too (see `reuse_allowed`).
"""
from collections import OrderedDict
from dataclasses import fields
import inspect
from itertools import count
from threading import RLock
import sympy as sp
from .graph import EquationGraph,EquationNode
from .preparation import independent_graph,reuse_allowed,symbolic_context

LIMIT=16
_NODE_FIELDS=tuple(field.name for field in fields(EquationNode))
_GRAPH_FIELDS=set(vars(EquationGraph()))
_entries=OrderedDict()
_ids=count()
_lock=RLock()
_counts={'hits':0,'misses':0,'reusedOperations':0,'replayedOperations':0}


def clear():
    with _lock:
        _entries.clear()
        for key in _counts:_counts[key]=0


def evidence():
    with _lock:return {'entries':len(_entries),**_counts}


def _same(a,b):
    """Strict structural identity; SymPy equality ignores the precision of floats."""
    if a is b:return True
    if type(a) is not type(b):return False
    if isinstance(a,(tuple,list)):return len(a)==len(b) and all(map(_same,a,b))
    if isinstance(a,dict):return len(a)==len(b) and all(_same(x,y) for x,y in zip(a.items(),b.items()))
    if a!=b:return False
    if isinstance(a,float):return repr(a)==repr(b)
    if isinstance(a,sp.Basic) and a.has(sp.Float):
        return [f._prec for f in sp.preorder_traversal(a) if isinstance(f,sp.Float)]==[f._prec for f in sp.preorder_traversal(b) if isinstance(f,sp.Float)]
    return True


def _same_graph(a,b):
    return (type(a) is type(b) and list(a.nodes)==list(b.nodes) and _same(a.names,b.names)
            and all(_same(getattr(x,name),getattr(y,name)) for x,y in zip(a.nodes.values(),b.nodes.values()) for name in _NODE_FIELDS))


def _copy(state):
    graph,final,locations,units,introduced,blocking,receipts,independences=state
    return independent_graph(graph),list(final),dict(locations),dict(units),dict(introduced),blocking,list(receipts),list(independences)


class Prefix:
    """One replay's reuse: `start()` finds a verified prefix, `finish()` keeps the result."""

    def __init__(self,source,selected,owners,declared_units,operations,require_same_family,unit_resolver):
        # Only plain sources and stateless resolvers are pure inputs of a replay.
        self.active=(reuse_allowed() and bool(operations) and set(vars(source))==_GRAPH_FIELDS and not source.domains and not source.spatial_domains
                     and inspect.isfunction(unit_resolver) and unit_resolver.__closure__ is None)
        if not self.active:return
        self.source=source
        self.inputs=(list(selected),dict(owners),dict(declared_units))
        self.context=(bool(require_same_family),symbolic_context())
        self.resolver=unit_resolver
        # repr keeps key order and separates 1, 1.0 and True, unlike equality.
        self.operations=tuple(map(repr,operations))

    def start(self):
        """(operations already replayed, independent copy of their state) or (0, None)."""
        if not self.active:return 0,None
        with _lock:
            for key,entry in sorted(_entries.items(),key=lambda item:-len(item[1]['operations'])):
                done=len(entry['operations'])
                if (entry['operations']==self.operations[:done] and entry['resolver'] is self.resolver and entry['context']==self.context
                        and _same(entry['inputs'],self.inputs) and _same_graph(entry['source'],self.source)):
                    _entries.move_to_end(key)
                    self.source=entry['source']
                    _counts['hits']+=1;_counts['reusedOperations']+=done;_counts['replayedOperations']+=len(self.operations)-done
                    return done,_copy(entry['state'])
            _counts['misses']+=1;_counts['replayedOperations']+=len(self.operations)
        self.source=independent_graph(self.source)
        return 0,None

    def finish(self,done,state):
        """Keep a successful replay that added operations to its prefix."""
        if not self.active or done==len(self.operations):return
        entry={'source':self.source,'inputs':self.inputs,'context':self.context,'resolver':self.resolver,
               'operations':self.operations,'state':_copy(state)}
        with _lock:
            _entries[next(_ids)]=entry
            while len(_entries)>LIMIT:_entries.popitem(last=False)
