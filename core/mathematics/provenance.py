"""Mathematical input identity, independent of display labels and physical catalogs."""
import hashlib
import json
import sympy as sp
from core.cancellation import check as check_cancelled
from core.unidades import interpretar
from .dimensions import known_unit
from .proofs import structure
from .second_law import RELATION_RULES
from .transport import RELATION_RULES as TRANSPORT_RELATIONS


def input_ids(operation):
    return tuple(dict.fromkeys([*operation.get('sources',[]),*([operation['relation']] if operation['kind'] in ('substitute',*RELATION_RULES,*TRANSPORT_RELATIONS) else []),*operation.get('domains',[])]))


def equation_signature(graph,key,units,unit_resolver=known_unit):
    check_cancelled()
    node=graph.nodes[key]
    predicates=graph.predicates_for(key)
    quantities=sorted(set().union(*(expression.atoms(sp.Symbol,sp.core.function.AppliedUndef) for expression in (node.equation,*predicates))),key=structure)
    declarations=[]
    for quantity in quantities:
        unit=unit_resolver(quantity,units)
        specification=None
        if unit is not None:
            value=interpretar(unit)
            specification={'dimension':sorted((base,str(power)) for base,power in value['dimension'].items()),
                           'factor':value['factor'],'offset':value['desplazamiento']}
        declarations.append((structure(quantity),specification))
    payload={'equation':structure(node.equation),'kind':node.kind,'dependent':node.dependent,
             'conditions':graph.conditions_for(key),'predicates':[structure(p) for p in predicates],'units':declarations}
    if node.branches:payload['branches']=[(structure(eq),admitted) for eq,admitted in node.branches]
    return hashlib.sha256(json.dumps(payload,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def source_signatures(graph,operation,units,unit_resolver=known_unit):
    return {key:equation_signature(graph,key,units,unit_resolver) for key in input_ids(operation)}
