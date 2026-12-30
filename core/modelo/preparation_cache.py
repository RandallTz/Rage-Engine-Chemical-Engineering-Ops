"""Bounded preparation reuse, with an explicit uncached reference policy.

No numerical state, closure seed, solver result or failure is cached here.
Keys include the entire input document, operation recipe, identities and source
revision. Every hit returns independent mutable graph/metadata containers.

The declared data, the study and the numerical selection are the one exception,
and a proved one. A replay runs on a document that records which of them it
reads (for example the molar masses of a kinetic declaration). The fractions of
a declared feed composition are data in the same sense: which species a feed has
belongs to the structure, their values do not. A later document with the same
structure and the same values at every recorded read would make the same reads in the same
order, so it has the same replay; its other data may differ. A strict reader that
only accepts or rejects numbers (`admit`) records its verdict instead of them, and
every later document must pass the same reader.
"""
from collections import OrderedDict
import copy
from dataclasses import replace
import hashlib
import json
from threading import RLock
from core.mathematics.source_edit import without_edits
from core.mathematics.preparation import enabled, independent_graph, preparation_policy, reuse_allowed, symbolic_context  # noqa: F401 (enabled is public here)

_builds = OrderedDict()
_lock = RLock()
_counts = {'hits':0,'misses':0}
_structure_counts = {'hits':0,'misses':0}
LIMIT = 8
STRUCTURE_LIMIT = 16
SOURCE_LIMIT = 4


def clear():
    with _lock:
        _builds.clear()
        _sources.kept.clear()
        _structures.kept.clear()
        _counts.update(hits=0,misses=0)
        _structure_counts.update(hits=0,misses=0)


def evidence():
    with _lock:
        return {'version':1,'selected':'cached' if reuse_allowed() else 'uncached',
                'rule':'exact document/recipe/identity/revision match; bounded memory; independent graph copies',
                'entries':len(_builds),**_counts,'structures':{'entries':len(_structures.kept),**_structure_counts}}


def _clone(result):
    # Receipts and SymPy expressions are immutable; MappingProxyType receipts
    # deliberately cannot be deep-copied. The graph has its own safe copier.
    return replace(result, graph=independent_graph(result.graph),selected=list(result.selected),
                   owners=dict(result.owners),units=dict(result.units),
                   definition=copy.deepcopy(result.definition),introduced=dict(result.introduced))


def _text(value):
    return json.dumps(value,sort_keys=True,allow_nan=False)


class _Observed(dict):
    """A mapping of the document that records its complete content in `log` as soon as any of it is read."""
    def __init__(self, value, name, log):
        super().__init__(value)
        self._name, self._log = name, log
        self._recorded = _text(value)

    def _read(self, key):
        self._whole()

    def _whole(self):
        self._log[self._name] = self._recorded

    def __getitem__(self, key):
        self._read(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self._read(key)
        return super().get(key,default)

    def __contains__(self, key):
        self._read(key)
        return super().__contains__(key)

    def __iter__(self):
        self._whole()
        return super().__iter__()

    def __len__(self):
        self._whole()
        return super().__len__()

    def keys(self):
        self._whole()
        return super().keys()

    def values(self):
        self._whole()
        return super().values()

    def items(self):
        self._whole()
        return super().items()

    def copy(self):
        self._whole()
        return dict(self.items())

    def __eq__(self, other):
        self._whole()
        return super().__eq__(other)

    def __ne__(self, other):
        self._whole()
        return super().__ne__(other)

    def __or__(self, other):
        self._whole()
        return super().__or__(other)

    def __ror__(self, other):
        self._whole()
        return super().__ror__(other)

    def pop(self, *args):
        self._whole()
        return super().pop(*args)

    def popitem(self):
        self._whole()
        return super().popitem()

    def setdefault(self, *args):
        self._whole()
        return super().setdefault(*args)

    def __repr__(self):
        self._whole()
        return super().__repr__()

    def __reduce_ex__(self, protocol):
        self._whole()
        return dict,(dict(self.items()),)

    def __copy__(self):
        return self.__deepcopy__({})

    def __deepcopy__(self, memo):
        clone = type(self).__new__(type(self))
        dict.__init__(clone,copy.deepcopy(dict(dict.items(self)),memo))
        clone.__dict__.update(self.__dict__)
        return clone

    __hash__ = None


class _Declaration(_Observed):
    """One declared value: its unit belongs to the datum, its number is recorded only when read."""
    def _read(self, key):
        if key=='texto':
            self._whole()


class _Data(_Observed):
    """The declared data. Reading an entry records that entry, absent or not, without its number."""
    def __init__(self, value, log):
        super().__init__(value,'$data',log)
        self._entries = {key:_datum(value,key) for key in value}
        for key,datum in value.items():
            if _declares(datum):
                dict.__setitem__(self,key,{**datum,'declaracion':_Declaration(datum['declaracion'],'number:'+key,log)})

    def _read(self, key):
        self._log['datum:'+str(key)] = self._entries.get(key,'')


def _declares(datum):
    return isinstance(datum,dict) and isinstance(datum.get('declaracion'),dict)


def _datum(data, key):
    if key not in data:
        return ''
    datum = data[key]
    return _text({**datum,'declaracion':{k:v for k,v in datum['declaracion'].items() if k!='texto'}} if _declares(datum) else datum)


def observed(model):
    """The document, equal in content, and the log of what is read from its data, study and selection."""
    log = {}
    document = dict(model)
    if isinstance(model.get('datos'),dict):
        document['datos'] = _Data(model['datos'],log)
    if isinstance(model.get('estudio'),dict):
        document['estudio'] = _Observed(model['estudio'],'$study',log)
    engines = model.get('motores')
    if isinstance(engines,dict) and isinstance(engines.get('derivedExecution'),dict):
        document['motores'] = {**engines,'derivedExecution':_Observed(engines['derivedExecution'],'$selection',log)}
    if _feeds(model):
        document['corrientes'] = [_with_fractions(s,_Observed(_fractions(s),'composition:'+s['id'],log)) if _fractions(s) else s
                                  for s in model['corrientes']]
    return document,log


def _fractions(stream):
    """The declared fractions of an exterior composition, or None."""
    exterior = stream.get('estadoExterior') if isinstance(stream,dict) else None
    composition = exterior.get('composicion') if isinstance(exterior,dict) else None
    fractions = composition.get('fracciones') if isinstance(composition,dict) else None
    return fractions if isinstance(fractions,dict) and fractions and isinstance(stream.get('id'),str) else None


def _feeds(model):
    """The streams with declared fractions. Repeated stream names would share one record, so then none is a datum."""
    streams = model.get('corrientes')
    streams = streams if isinstance(streams,list) else []
    names = [s.get('id') for s in streams if isinstance(s,dict)]
    return [s for s in streams if _fractions(s)] if len(set(map(str,names)))==len(names) else []


def _with_fractions(stream, fractions):
    exterior = stream['estadoExterior']
    return {**stream,'estadoExterior':{**exterior,'composicion':{**exterior['composicion'],'fracciones':fractions}}}


def _kinetic_reactions(model):
    from .reaction_definition import read_definition
    read_definition(model['motores']['kineticReactions'],model)


# Readers whose only effect on a replay is to reject the document.
_READERS = {'kineticReactions':_kinetic_reactions}


def admit(name, model):
    """Run a strict reader of the document. The replay depends on its verdict, not on the numbers it checks."""
    if isinstance(model.get('datos'),_Data):
        _READERS[name](_plain(model))
        model['datos']._log['reader:'+name] = 'admitted'
    else:
        _READERS[name](model)


def _value(model, name):
    """The recorded text of one read, as this document would give it."""
    kind,_,key = name.partition(':')
    if name=='$data':
        return _text(model.get('datos') or {})
    if name=='$study':
        return _text(model['estudio'])
    if name=='$selection':
        return _text(model['motores']['derivedExecution'])
    if kind=='reader':
        try:
            _READERS[key](model)
        except (ValueError,KeyError,TypeError):
            return 'rejected'
        return 'admitted'
    if kind=='composition':
        return next((_text(_fractions(s)) for s in _feeds(model) if s['id']==key),None)
    data = model.get('datos') or {}
    if kind=='datum':
        return _datum(data,key)
    return _text(data[key]['declaracion']) if _declares(data.get(key)) else None


def _skeleton(model):
    """What every replay may read without a record: all of it except data, feed fractions, study and selection."""
    plain = {**model,'datos':isinstance(model.get('datos'),dict),'estudio':isinstance(model.get('estudio'),dict)}
    engines = model.get('motores')
    if isinstance(engines,dict):
        plain['motores'] = {k:(isinstance(v,dict) if k=='derivedExecution' else v) for k,v in engines.items()}
    if _feeds(model):
        plain['corrientes'] = [_with_fractions(s,sorted(_fractions(s))) if _fractions(s) else s for s in model['corrientes']]
    return plain


class _Traces:
    """Results under a structure key, each with the data it read. Bounded; used under the lock."""
    def __init__(self, limit):
        self.limit, self.kept = limit, OrderedDict()

    def find(self, key, model):
        for reads in reversed([row for row in self.kept if row[0]==key]):
            if all(_value(model,name)==value for name,value in reads[1]):
                self.kept.move_to_end(reads)
                return reads,self.kept[reads]
        return None,None

    def keep(self, key, log, value):
        self.kept[(key,tuple(sorted(log.items())))] = value
        while len(self.kept)>self.limit:
            self.kept.popitem(last=False)


def replay_identity(model, definition, unbound, revision):
    """Structure and read values of a kept replay of this document, or None: equal identity, equal replay."""
    with _lock:
        return _structures.find(_key(_skeleton(model),definition,unbound,revision),model)[0]


def kept_structure(model, definition, revision):
    """The reads and the kept replay of this document, or (None, None)."""
    with _lock:
        found = _structures.find(_key(_skeleton(model),definition,False,revision),model)
        return (found[0][1],found[1]) if found[0] is not None else (None,None)


def keep_structure(model, definition, revision, reads, result):
    """Entry of a replay read from the store, after its signatures were checked."""
    with _lock:
        _structures.keep(_key(_skeleton(model),definition,False,revision),reads,_clone(result))


def _structural(model, definition, unbound, revision, build):
    key = _key(_skeleton(model),definition,unbound,revision)
    with _lock:
        found = _structures.find(key,model)[1]
        if found is not None:
            _structure_counts['hits'] += 1
            return _clone(found)
    document,log = observed(model)
    result = build(document)
    if any(r.signature_status == 'legacy/unsigned' for r in result.receipts):
        return result
    with _lock:
        _structure_counts['misses'] += 1
        _structures.keep(key,log,_clone(result))
    return result


def _key(model, definition, unbound, revision):
    definition = without_edits(definition)  # The record of edits takes no part in a replay.
    identity = {'model':model.get('id'),'volumes':[v['id'] for v in model.get('volumenes',[])],
                'streams':[s['id'] for s in model.get('corrientes',[])]}
    recipe = hashlib.sha256(json.dumps([revision,model,definition,unbound],
        sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
    return (recipe,json.dumps(identity,sort_keys=True),symbolic_context())


_sources = _Traces(SOURCE_LIMIT)
_structures = _Traces(STRUCTURE_LIMIT)


def source_graph(model, unbound, build):
    """Reuse the physical source graph while only the equation history changes.

    `build` receives the model without its workbench history, so the source
    cannot depend on it. The match is the exact text of everything else, except
    the data that the source did not read.
    """
    source = dict(model)
    if 'motores' in model:
        source['motores'] = {k:v for k,v in model['motores'].items() if k!='equationWorkbench'}
    if not reuse_allowed():
        return build(source)
    # Inside an observed replay, a kept source graph repeats its reads in the outer log.
    outer = source['datos']._log if isinstance(source.get('datos'),_Data) else None
    if outer is not None:
        source = _plain(source)
    key = (repr(_skeleton(source)),bool(unbound),symbolic_context())
    def clone(value):
        graph,final,locations,units = value
        return independent_graph(graph),list(final),dict(locations),dict(units)
    with _lock:
        identity,found = _sources.find(key,source)
        if found is not None:
            if outer is not None:
                outer.update(identity[1])
            return clone(found)
    document,log = observed(source)
    result = build(document)
    if outer is not None:
        outer.update(log)
    with _lock:
        _sources.keep(key,log,clone(result))
    return result


def _plain(value):
    """The ordinary document under an observed one; it leaves no read in the log."""
    if isinstance(value,dict):
        return {k:_plain(v) for k,v in dict.items(value)}
    if isinstance(value,list):
        return [_plain(v) for v in value]
    return value


def remember_verified_instance(model, result, revision):
    """Internal alpha-renaming proof boundary, never populated from wire provenance."""
    if not reuse_allowed():
        return
    key = _key(model, result.definition, False, revision)
    with _lock:
        _builds[key] = _clone(result)
        while len(_builds) > LIMIT:
            _builds.popitem(last=False)


def kept_replay(model, revision):
    """The replay already verified for this exact instance document, or None; it never replays."""
    if not reuse_allowed():
        return None
    key = _key(model, model['motores']['equationWorkbench'], False, revision)
    with _lock:
        return _clone(_builds[key]) if key in _builds else None


def replay_build(model, definition, unbound, revision, build):
    if not reuse_allowed():
        return build(model)
    key = _key(model, definition, unbound, revision)
    with _lock:
        if key in _builds:
            _counts['hits'] += 1
            _builds.move_to_end(key)
            return _clone(_builds[key])
        _counts['misses'] += 1
    result = _structural(model,definition,unbound,revision,build)  # Never cache rejected or partially replayed recipes.
    if any(r.signature_status == 'legacy/unsigned' for r in result.receipts):
        return result
    with _lock:
        _builds[key] = _clone(result)
        while len(_builds)>LIMIT:
            _builds.popitem(last=False)
    return result
