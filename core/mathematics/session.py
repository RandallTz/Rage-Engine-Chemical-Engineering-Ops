"""Ordered mathematical replay, independent of physical source producers."""
import copy
import json
import re
from dataclasses import dataclass,field,replace
from types import MappingProxyType
import sympy as sp
from core.cancellation import check as check_cancelled
from core.unidades import interpretar,unidad_SI,exact_conversion,ErrorUnidad
from .constants import UnitBasis,unit_basis
from .errors import MathematicsError as JournalError
from .graph import math_latex,solve_unique
from .operators import BOUNDARY_OPERATORS
from .dimensions import catalog,known_unit,dimension as infer_dimension,parse_expression
from .contract import read_definition,FORMAT,keys
from .provenance import input_ids,source_signatures
from .replay_prefix import Prefix
from .source_edit import without_edits
from .source_range import admit_ranges
from .validity import finite
from . import second_law,transport


@dataclass(frozen=True)
class OperationReceipt:
    operation_id: str
    input_signatures: dict
    before: tuple
    after: tuple
    conditions: tuple
    declared_quantities: tuple = ()
    branches: tuple = ()
    validity_predicates: tuple = ()
    calculated_input_signatures: dict = field(default_factory=dict)
    signature_status: str = 'not_applicable'

    def __post_init__(self):
        object.__setattr__(self,'input_signatures',MappingProxyType(dict(self.input_signatures)))
        object.__setattr__(self,'calculated_input_signatures',MappingProxyType(dict(self.calculated_input_signatures)))


@dataclass
class ReplayResult:
    graph: object
    selected: list
    owners: dict
    units: dict
    definition: dict
    requires_lowering: bool
    introduced: dict
    receipts: tuple

    def _values(self):
        return (self.graph,self.selected,self.owners,self.units,self.definition,self.requires_lowering,self.introduced)

    def __iter__(self):return iter(self._values())
    def __getitem__(self,index):return self._values()[index]
    def __len__(self):return 7


def edit_history(source,selected,owners,declared_units,definition,action,*,require_same_family=False,unit_resolver=known_unit):
    """Atomic history edits; append pins the source actually being operated on."""
    read_definition(definition);keys(action,['kind'],['operation'])
    updated=copy.deepcopy(definition);kind=action['kind']
    if kind=='undo':updated['cursor']=max(0,updated['cursor']-1)
    elif kind=='redo':updated['cursor']=min(len(updated['operations']),updated['cursor']+1)
    elif kind=='rewind':updated['cursor']=0
    elif kind=='append':
        if 'operation' not in action:raise JournalError('An equation operation is required.')
        operation=copy.deepcopy(action['operation'])
        read_definition({'format':FORMAT,'version':1,'operations':[operation],'cursor':1})
        current=replay_operations(source,selected,owners,declared_units,definition,require_same_family=require_same_family,unit_resolver=unit_resolver)
        if any(key not in current.graph.nodes for key in input_ids(operation)):
            raise JournalError('An input equation changed or was removed. Select its current expression before recording.')
        signatures=source_signatures(current.graph,operation,current.units,unit_resolver)
        if 'sourceSignatures' in operation and operation['sourceSignatures']!=signatures:
            raise JournalError('The operation preview used different input equations. Preview the current source before recording.')
        if signatures:operation['sourceSignatures']=signatures
        updated['operations']=updated['operations'][:updated['cursor']]+[operation]
        updated['cursor']+=1
        # A new operation starts another branch: undone edits can no longer be redone.
        if 'edits' in updated:
            updated['edits']['entries']=updated['edits']['entries'][:updated['edits']['cursor']]
            if not updated['edits']['entries']:del updated['edits']
    else:raise JournalError('Unknown equation history action.')
    # Undo/rewind must remain available even when an earlier operation needs
    # review. Their caller can publish a recovery preview without losing data.
    if kind not in ('undo','rewind'):
        replay_operations(source,selected,owners,declared_units,updated,require_same_family=require_same_family,unit_resolver=unit_resolver)
    return updated


def _spatial_domain_for(graph,source,selected=None):
    """Declared spatial domain bound by a volume integral, or None (old behaviour).

    Without any declared spatial domain the historical one-argument integral is
    kept unchanged (audit risk 4). An explicit selection must name a declared
    spatial domain; otherwise one domain whose coordinates occur in the source
    is used, and several candidates require an explicit selection.
    """
    if selected:
        if selected[0] not in graph.spatial_domains:raise JournalError('Select a declared spatial domain for the volume integral.')
        return selected[0]
    equation=graph.nodes[source].equation
    candidates=[key for key,domain in graph.spatial_domains.items() if all(equation.has(c) for c in domain.coordinates)]
    if len(candidates)>1:raise JournalError('Several declared spatial domains apply; select one for the volume integral.')
    return candidates[0] if candidates else None


def _located(key,code,message):
    """A coded rejection that names the operation it comes from."""
    error=JournalError(key+': '+message);error.code=code;error.location=key
    return error


def _reject_degenerate_relation(key,left,right):
    """Kernel audit A-2: a declared relation must state something.

    Its difference must not simplify to zero (an identity, such as q = q) or to
    a nonzero number (a contradiction, such as 1 = 2 or q = q + 1). The same
    meanings as the polynomial branch selector, located at the operation.
    """
    residual=sp.simplify(left-right)
    if residual==0:
        raise _located(key,'identity_relation','This declared relation is an identity; it states nothing about its quantities.')
    if residual.is_number and residual.is_zero is False:
        raise _located(key,'contradictory_relation','This declared relation is inconsistent; it has no solutions.')


def _settle_side_units(graph,created,inputs,units,infer,restricts):
    """Keep the form that models recorded before 31 December 2026 have.

    A coordinate evaluated at a side carries its unit (operators.BoundaryTrace). Until then it was the bare SI
    number, which was admitted only when the unit is a common factor of the whole equation, as in 1/r d(...)/dr = 0
    at a side. That form has the same solutions, and saved operations are signed over it, so it stays as it was.
    """
    def units_of(expression):return {atom:sp.S.One for atom in expression.atoms(UnitBasis)}
    read=[graph.nodes[source].equation for source in inputs if source not in graph.spatial_domains]
    if any(units_of(e) for e in read) or not (restricts or any(e.has(*BOUNDARY_OPERATORS) for e in read)):return
    for key in created:
        node=graph.nodes[key];equation=node.equation
        if not isinstance(equation,sp.Equality):continue
        used=units_of(equation)
        if not used:continue
        plain=sp.Eq(equation.lhs.xreplace(used),equation.rhs.xreplace(used),evaluate=False)
        try:left,right=infer(plain.lhs,units),infer(plain.rhs,units)
        except JournalError:continue
        if left is None or right is None or left==right:
            graph.nodes[key]=replace(node,equation=plain,predicates=tuple(p.xreplace(units_of(p)) for p in node.predicates))


def replay_operations(source,selected,owners,declared_units,definition,*,require_same_family=False,unit_resolver=known_unit,revision=None):
    """`revision` (core.mathematics.source_edit) replays an edited operation and re-pins its consequences; it never enters the reuse."""
    read_definition(definition);definition=without_edits(definition)
    graph=copy.deepcopy(source);final=list(selected);locations=dict(owners);units=dict(declared_units)
    definition=copy.deepcopy(definition);introduced={};blocking=False;receipts=[];independences=[]
    # Operations of an identical, already verified prefix are not executed again.
    prefix=Prefix(source,selected,owners,declared_units,definition['operations'][:definition['cursor'] if revision is None else revision.first],require_same_family,unit_resolver)
    done,state=prefix.start()
    if state:graph,final,locations,units,introduced,blocking,receipts,independences=state
    def _dimension(value,local_units):return infer_dimension(value,local_units,unit_resolver)
    def _known_unit(value,local_units):return unit_resolver(value,local_units)
    def _parse(text,quantities,conditions=None,units=None):return parse_expression(text,quantities,conditions,units,unit_resolver)
    for index,op in enumerate(definition['operations'][done:definition['cursor']],done):
        check_cancelled()
        if revision is not None and revision.skips(index):continue
        key='operation.'+str(index+1);kind=op['kind'];quantities={**catalog(graph,units),**introduced};sources=op.get('sources',[])
        inputs=input_ids(op)
        if any(source not in graph.nodes for source in inputs):raise JournalError('An input equation changed or was removed. Undo this operation or rebuild from its law.')
        for source_id in inputs:
            equation=graph.nodes[source_id].equation
            if not isinstance(equation,sp.Equality):
                if source_id in sources or source_id==op.get('relation'):raise JournalError('A domain membership condition is not an equation to manipulate. Use it as a domain premise.')
                continue
            finite(equation)
            left,right=_dimension(equation.lhs,units),_dimension(equation.rhs,units)
            if left is not None and right is not None and left!=right:
                raise JournalError('An input equation has incompatible dimensions; algebra cannot certify it by cancellation.')
        signatures=source_signatures(graph,op,units,unit_resolver)
        if revision is not None:revision.repin(index,op,signatures)
        if 'sourceSignatures' in op and op['sourceSignatures']!=signatures:
            raise JournalError('An input equation or its declared units/conditions changed behind the same ID. Review the saved operation; it will not be applied to a different mathematical source.')
        recorded_signatures=op.get('sourceSignatures',{})
        signature_status=('pinned' if 'sourceSignatures' in op else 'legacy/unsigned') if inputs else 'not_applicable'
        # Missing evidence cannot establish whether the source changed. Keep
        # legacy histories readable, but never certify their replay for Solve.
        if signature_status=='legacy/unsigned':blocking=True
        previous=set(graph.nodes);before=tuple((source,graph.nodes[source].equation) for source in inputs)
        if require_same_family and sources and any(graph.nodes[s].family!=op['family'] for s in sources):raise JournalError('The selected input does not belong to this balance family.')
        if kind in ('declare_symbol','declare_function'):
            name=op['name']
            existing_names={str(q) if isinstance(q,sp.Symbol) else q.func.__name__ for q in quantities.values()}
            if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,40}',name) or name in introduced or name in existing_names or name in quantities:raise JournalError('Declare a distinct mathematical quantity name.')
            try:unit=interpretar(op['unit'])
            except ErrorUnidad as error:raise JournalError('The unit '+json.dumps(op['unit'],ensure_ascii=False)+' is not recognized. Use SI symbols such as kg, m, s, K, mol, Pa, J or W.') from error
            if unit['afin']:raise JournalError('Affine units require an explicit reference before algebraic operations. Declare an absolute SI quantity here.')
            if kind=='declare_function':
                dependencies=op['dependencies']
                if not dependencies or any(d not in quantities or not isinstance(quantities[d],(sp.Symbol,sp.core.function.AppliedUndef)) for d in dependencies):raise JournalError('A dependent quantity requires existing coordinates or quantities as arguments.')
                symbol=sp.Function(name)(*(quantities[d] for d in dependencies))
            else:symbol=sp.Symbol(name,real=True)
            introduced[name]=symbol;units[symbol]=op['unit']
            receipts.append(OperationReceipt(key,recorded_signatures,before,(),(),((symbol,op['unit']),),
                                             calculated_input_signatures=signatures,signature_status=signature_status))
            continue
        if kind=='declare_domain':
            if op['symbol'] not in quantities:raise JournalError('Select a current mathematical quantity for the domain.')
            quantity=quantities[op['symbol']]
            if not isinstance(quantity,(sp.Symbol,sp.core.function.AppliedUndef)) or not graph.nodes[sources[0]].equation.has(quantity):
                raise JournalError('A domain requires a scalar quantity occurring in its selected source equation.')
            unit=_known_unit(quantity,units)
            if unit is None or interpretar(unit)['afin']:raise JournalError('Domain signs require a declared absolute unit, not an affine quantity.')
            if op['domain']=='interval' and 'endpointUnit' not in op and interpretar(unit)['factor']!=1:
                raise JournalError('Legacy interval endpoints require SI-scale quantities. Record an explicit endpoint unit for scaled quantities.')
            bounds={field:op[wire] for field,wire in [('lower','lower'),('upper','upper'),('lower_open','lowerOpen'),('upper_open','upperOpen')] if wire in op}
            basis=unit_basis(interpretar(unit)['dimension']);declaration=None
            if 'endpointUnit' in op:
                from .domains import DomainPremise,exact_endpoint
                try:conversion=exact_conversion(op['endpointUnit'])
                except ErrorUnidad as error:raise JournalError('The endpoint unit '+json.dumps(op['endpointUnit'],ensure_ascii=False)+' is not recognized or has no supported exact conversion.') from error
                if conversion['afin']:raise JournalError('Affine endpoints require an explicit absolute reference; use an absolute unit.')
                if conversion['dimension']!=interpretar(unit)['dimension']:raise JournalError('Interval endpoints have incompatible dimensions.')
                factor=sp.Rational(conversion['factor'])
                original=DomainPremise(quantity,'interval',**bounds,scale=factor*basis,explicit_units=True)
                declaration=(original,'Declare interval endpoints in '+op['endpointUnit'])
                bounds={**bounds,'lower':exact_endpoint(op['lower'])*factor,'upper':exact_endpoint(op['upper'])*factor,'explicit_units':True}
            graph.declare_domain(key,sources[0],quantity,op['domain'],op['reason'],declaration=declaration,scale=basis,**bounds);blocking=True
            if declaration is not None:locations[key+'.declared']=locations[sources[0]]
        elif kind=='declare_spatial_domain':
            from .domains import DomainPremise,SpatialDomain,BoundaryPart,exact_endpoint,admit_coordinate
            from .errors import MathematicsError
            coordinates=[]
            for identity in op['coordinates']:
                if identity not in quantities or not isinstance(quantities[identity],sp.Symbol):raise JournalError('Select current independent coordinates for the spatial domain.')
                coordinates.append(quantities[identity])
            for coordinate in coordinates:admit_coordinate(op['chart'],coordinate)
            intervals=[]
            for coordinate,interval in zip(coordinates,op['intervals']):
                unit=_known_unit(coordinate,units)
                if unit is None or interpretar(unit)['afin'] or interpretar(unit)['dimension']!={'L':1}:
                    raise JournalError('Coordinate '+str(coordinate)+' needs a declared absolute length unit.')
                factor=sp.S.One
                if 'endpointUnit' in interval:
                    try:conversion=exact_conversion(interval['endpointUnit'])
                    except ErrorUnidad as error:raise JournalError('The endpoint unit '+json.dumps(interval['endpointUnit'],ensure_ascii=False)+' is not recognized or has no supported exact conversion.') from error
                    if conversion['afin'] or conversion['dimension']!=interpretar(unit)['dimension']:raise JournalError('Interval endpoints of '+str(coordinate)+' have incompatible units.')
                    factor=sp.Rational(conversion['factor'])
                elif interpretar(unit)['factor']!=1:raise JournalError('Record an explicit endpoint unit for scaled coordinates.')
                try:
                    intervals.append(DomainPremise(coordinate,'interval',lower=exact_endpoint(interval['lower'])*factor,upper=exact_endpoint(interval['upper'])*factor,
                                                   lower_open=interval['lowerOpen'],upper_open=interval['upperOpen'],
                                                   scale=unit_basis(interpretar(unit)['dimension']),explicit_units=True))
                except MathematicsError as error:raise JournalError('Interval of '+str(coordinate)+': '+str(error)) from error
            try:
                parts=tuple(BoundaryPart(part['name'],coordinates[op['coordinates'].index(part['coordinate'])],part['end']) for part in op['parts'])
                domain=SpatialDomain(op['chart'],tuple(coordinates),tuple(intervals),parts)
            except MathematicsError as error:raise JournalError(str(error)) from error
            graph.declare_spatial_domain(key,sources[0],domain,op['reason'])
            for coordinate in coordinates:locations[key+'.interval.'+str(coordinate)]=locations.get(sources[0],'system')
            blocking=True
        elif kind=='declare_relation':
            conditions=[op['reason']]
            left,right=_parse(op['left'],quantities,conditions,units),_parse(op['right'],quantities,conditions,units)
            a,b=_dimension(left,units),_dimension(right,units)
            if a is not None and b is not None and a!=b:raise JournalError('The two sides of this relation have incompatible dimensions.')
            _reject_degenerate_relation(key,left,right)
            relation_kind=op.get('relationKind','definition')
            title={'definition':'Declared definition','constitutive':'Declared constitutive relation','constraint':'Declared condition'}[relation_kind]
            domain_ids=op.get('domains',[])
            for domain_id in domain_ids:
                if domain_id not in graph.domains:raise JournalError('Relation domain '+domain_id+': select a recorded typed domain condition.')
                premise=graph.domains[domain_id]
                if not (left.has(premise.quantity) or right.has(premise.quantity)):
                    raise JournalError('Relation domain '+domain_id+': its quantity must occur in the relation.')
                unit=_known_unit(premise.quantity,units)
                if unit is None or interpretar(unit)['afin']:
                    raise JournalError('Relation domain '+domain_id+': its quantity needs a declared absolute unit.')
            source=op.get('source')
            if source is not None:
                admit_ranges(source,(left,right),quantities,lambda q:_known_unit(q,units))
                conditions.append('Source: '+json.dumps(source,sort_keys=True,ensure_ascii=False,separators=(',',':')))
            graph.add(key,left,right,title,'declared_relation',inputs=tuple(domain_ids),assumptions=tuple(dict.fromkeys(conditions)),family=op['family'],kind=relation_kind,
                      predicates=tuple(graph.domains[domain_id].expression for domain_id in domain_ids))
            graph.nodes[key].source=copy.deepcopy(source)
            blocking=True
        elif kind=='declare_rate':
            # Demo 0.3 C1: the first time derivative of a declared dependent
            # quantity equals a declared expression. The quantity becomes a
            # candidate differential state; its initial value is Solve data.
            if op['symbol'] not in quantities:raise _located(key,'unknown_quantity','Select a current declared quantity for the rate.')
            quantity=quantities[op['symbol']]
            if isinstance(quantity,sp.Derivative):
                raise _located(key,'higher_order_rate','A declared rate is a first derivative; declare the rate of a new quantity instead of a second derivative.')
            if not isinstance(quantity,sp.core.function.AppliedUndef):
                raise _located(key,'rate_of_constant','A declared symbol is constant; declare a quantity that depends on time to give it a rate.')
            if quantity not in introduced.values():
                raise _located(key,'undeclared_rate_quantity','Declare the quantity in this history before giving it a rate; physical-journal quantities take their rates from their laws.')
            if len(quantity.args)!=1 or not isinstance(quantity.args[0],sp.Symbol) or _dimension(quantity.args[0],units)!={'T':1}:
                raise _located(key,'unsupported_rate_coordinate','A declared rate needs a quantity depending only on one time coordinate.')
            time=quantity.args[0]
            conditions=[op['reason']]
            right=_parse(op['right'],quantities,conditions,units)
            left=sp.Derivative(quantity,time,evaluate=False)
            a,b=_dimension(left,units),_dimension(right,units)
            if a is None or b is not None and a!=b:
                raise _located(key,'incompatible_rate_units','The declared rate must have the unit of its quantity per unit time.')
            if right.has(left):raise _located(key,'implicit_rate','The declared rate cannot contain its own derivative.')
            relation_kind=op.get('relationKind','definition')
            source=op.get('source')
            if source is not None:
                admit_ranges(source,(left,right),quantities,lambda q:_known_unit(q,units))
                conditions.append('Source: '+json.dumps(source,sort_keys=True,ensure_ascii=False,separators=(',',':')))
            graph.add(key,left,right,'Declared rate ('+relation_kind+')','declared_rate',assumptions=tuple(dict.fromkeys(conditions)),
                      family=op['family'],kind=relation_kind)
            graph.nodes[key].source=copy.deepcopy(source)
            blocking=True
        elif kind in ('restrict_to_boundary','expand_normal_derivative','declare_condition'):
            # PDE-2 (6 November 2026): boundary trace, normal derivative and typed
            # conditions on a declared spatial domain; deduction only, never executed.
            from . import boundary
            if kind=='restrict_to_boundary':
                boundary.restrict_to_boundary(graph,key,sources[0],op['domains'][0],op['boundary'],op['form'],op['family'])
            elif kind=='expand_normal_derivative':
                _,identities=boundary.expand_normal_derivative(graph,key,sources[0],op['domains'][0],op['family'])
                for identity in identities:locations[identity]=locations.get(sources[0],'system')
            else:
                boundary.declare_condition(graph,key,op,quantities,units,_parse,_dimension,op['family']);blocking=True
        elif kind in ('declare_fourier_law','expand_spatial_operators'):
            # PDE-3 (7 November 2026): Fourier closure of the conductive flux and
            # chart expansion of divergence operators; deduction only, never executed.
            from . import expansion
            if kind=='declare_fourier_law':
                if op['symbol'] not in quantities or op['potential'] not in quantities:raise JournalError('Select the current heat flux and temperature fields.')
                reasons=[op['reason']] if 'reason' in op else []
                conductivity=_parse(op['coefficient'],quantities,reasons,units)
                expansion.declare_fourier_law(graph,key,sources[0],quantities[op['symbol']],quantities[op['potential']],conductivity,units,_dimension,op['family'],tuple(reasons))
                blocking=True
            else:
                _,created=expansion.expand_spatial_operators(graph,key,sources[0],op['domains'][0],op['family'])
                for created_id in created:locations[created_id]=locations.get(sources[0],'system')
        elif kind=='localize_by_homogeneity':
            # PDE-6 (16 November 2026): pointwise thermodynamic contract by Euler homogeneity; deduction only.
            from . import localization
            if op['symbol'] not in quantities or any(e not in quantities for e in op['extensive']):raise JournalError('Select the current volume and extensive quantities.')
            _,created,densities=localization.localize_by_homogeneity(graph,key,sources[0],op['domains'][0],quantities[op['symbol']],
                tuple(quantities[e] for e in op['extensive']),units,lambda q:_known_unit(q,units),op['family'],op['reason'])
            units.update(densities)
            for created_id in created:locations[created_id]=locations.get(sources[0],'system')
        elif kind in second_law.RULES:
            # F5 (27 December 2026): entropy balance, boundary premises and typed inequalities.
            final.extend(second_law.replay(graph,key,op,quantities,units,locations,_dimension,definition['operations']))
            if kind not in ('factor_uniform','substitute_integral'):blocking=True
        elif kind in transport.RULES:
            # D1 (31 December 2026): advection with a given velocity, flux laws with a direction and conditions on a named flux.
            if transport.replay(graph,key,op,quantities,units,locations,_parse,_dimension,_known_unit):blocking=True
        elif kind in ('multiply','divide'):
            conditions=[];factor=_parse(op['right'],quantities,conditions,units);_dimension(factor,units)
            if factor.is_zero is True:raise JournalError('Scaling by zero would destroy the equation. Select a nonzero factor.')
            if factor.is_nonzero is not True:conditions.append(sp.Ne(factor,0,evaluate=False))
            graph.transform(key,sources[0],lambda e:sp.cancel(e/factor if kind=='divide' else e*factor),
                            'Scale both sides by the declared factor',kind,tuple(dict.fromkeys(conditions)))
        elif kind=='combine':
            dimensions=[]
            for source in sources:
                equation=graph.nodes[source].equation
                a,b=_dimension(equation.lhs,units),_dimension(equation.rhs,units)
                if a is not None and b is not None and a!=b:raise JournalError('An input equation has incompatible dimensions.')
                dimensions.append(a if a is not None else b)
            reference=next((d for d in dimensions if d is not None),None)
            if any(d is not None and reference is not None and d!=reference for d in dimensions):raise JournalError('Only equations with compatible dimensions can be added.')
            graph.combine(key,sources,'Combine selected equations of '+op['family'])
        elif kind in ('expand','factor'):graph.transform(key,sources[0],sp.expand if kind=='expand' else sp.factor,'Apply '+kind+' to the selected equation',kind)
        elif kind in ('volume_integrate','gauss','reynolds'):
            from .operators import VolumeIntegral as VI,BoundaryFlux as BF,Divergence as Div
            if kind=='volume_integrate':
                domain_id=_spatial_domain_for(graph,sources[0],op.get('domains'))
                if domain_id is None:graph.transform(key,sources[0],VI,'Integrate both sides over the current domain','volume_integration')
                else:
                    bound=sp.Tuple(*graph.spatial_domains[domain_id].axes)
                    graph.transform(key,sources[0],lambda e:VI(e,bound),'Integrate both sides over the declared spatial domain','volume_integration',
                                    ('Spatial domain '+domain_id+' binds '+', '.join(map(str,bound)),))
            elif kind=='gauss':
                equation=graph.nodes[sources[0]].equation
                if not any(isinstance(n,VI) and isinstance(n.args[0],Div) for n in sp.preorder_traversal(equation)):raise JournalError('Gauss requires an integrated divergence in the selected equation.')
                graph.transform(key,sources[0],lambda e:e.replace(lambda n:isinstance(n,VI) and isinstance(n.args[0],Div),lambda n:BF(n.args[0].args[0])),
                                'Apply Gauss to the integrated divergence','divergence_theorem',('Regular fields and an oriented domain boundary',))
            else:
                owner=locations[sources[0]];vb=sp.Symbol('v_b__'+owner,real=True)
                equation=graph.nodes[sources[0]].equation
                coordinates={node.args[0].variable_count[0][0] for node in sp.preorder_traversal(equation) if isinstance(node,VI) and isinstance(node.args[0],sp.Derivative) and len(node.args[0].variable_count)==1 and node.args[0].variable_count[0][1]==1}
                if op.get('symbol'):
                    if op['symbol'] not in quantities or not isinstance(quantities[op['symbol']],sp.Symbol):raise JournalError('Select an independent transport coordinate.')
                    t=quantities[op['symbol']]
                elif len(coordinates)==1:t=next(iter(coordinates))
                else:raise JournalError('Reynolds transport needs one selected evolution coordinate.')
                motion_dimension={'L':1}
                for base,power in (_dimension(t,units) or {}).items():motion_dimension[base]=motion_dimension.get(base,0)-power
                units[vb]=unidad_SI({base:power for base,power in motion_dimension.items() if power})
                targets=[n for n in sp.preorder_traversal(equation) if isinstance(n,VI) and isinstance(n.args[0],sp.Derivative) and n.args[0].variable_count==((t,1),)]
                if not targets:raise JournalError('Reynolds requires a volume integral of a first time derivative.')
                replacements={}
                for i,target in enumerate(dict.fromkeys(targets)):
                    field=target.args[0].expr;theorem=key+'.theorem.'+str(i+1)
                    graph.add(theorem,sp.Derivative(VI(field,*target.args[1:]),t,evaluate=False),target+BF(field*vb),'Reynolds transport identity','transport_theorem',assumptions=('Sufficiently regular fields and domain motion',),family=op['family'],kind='definition')
                    locations[theorem]=owner;replacements[target]=sp.Derivative(VI(field,*target.args[1:]),t,evaluate=False)-BF(field*vb)
                graph.substitute(key,sources[0],replacements,'Substitute Reynolds transport term by term',inputs=tuple(key+'.theorem.'+str(i+1) for i in range(len(replacements))))
        else:
            if op['symbol'] not in quantities:raise JournalError('The selected quantity changed. Select it again from the current equation graph.')
            symbol=quantities[op['symbol']]
            case_source=None;branch_domains=False
            if kind in ('isolate','substitute') and op.get('domains'):
                if any(id_ not in graph.domains for id_ in op['domains']):raise JournalError('Select recorded domain conditions, not arbitrary equations.')
                source=op['relation'] if kind=='substitute' else sources[0]
                # Opt-in per operation: a history recorded without the field replays
                # with its original rows, identities and signatures.
                signed=graph.specialize_signs(key+'.sign',source,op['domains']) if op.get('applySigns') else source
                if signed!=source:locations[signed]=locations.get(source,'system')
                elif op.get('applySigns'):raise JournalError('The selected domains fix the sign of no magnitude |q| in this equation.')
                case_source=graph.specialize_domains(key+'.case',signed,symbol,op['domains'])
                if case_source!=signed:locations[case_source]=locations.get(source,'system')
                # Domains that only fix a sign (|q| = q) select no root branch: the
                # signed row is then solved like any relation, with its guards.
                branch_domains=signed==source or any(graph.domains[id_].quantity==symbol for id_ in op['domains'])
            if kind=='state_variation':
                from .operators import StateDifferential
                target=StateDifferential(symbol)
                if not graph.nodes[sources[0]].equation.has(target):raise JournalError('Select a state differential present in this equation.')
                conditions=[op['reason']]
                value=_parse(op['right'],quantities,conditions,units)
                a,b=_dimension(symbol,units),_dimension(value,units)
                if a is not None and b is not None and a!=b:raise JournalError('The imposed variation has incompatible units.')
                graph.substitute(key,sources[0],{target:value},'Apply the declared virtual state variation',assumptions=tuple(conditions))
                blocking=True
            elif kind=='isolate':
                if branch_domains:
                    solution,conditions,branches=graph.solve_in_domains(graph.nodes[case_source].equation,symbol,op['domains'])
                    graph.add(key,symbol,solution,'Isolate using recorded domain conditions','domain_isolation',(case_source,*op['domains']),conditions,op['family'])
                    graph.nodes[key].branches=branches
                else:graph.isolate(key,case_source or sources[0],symbol,'Isolate the selected quantity')
            elif kind=='substitute':
                if op['relation'] not in graph.nodes:raise JournalError('The substitution relation does not exist.')
                relation=graph.nodes[case_source or op['relation']].equation
                if branch_domains:solution,nonzero,branches=graph.solve_in_domains(relation,symbol,op['domains'])
                else:solution,nonzero=solve_unique(relation,symbol,graph.names);branches=()
                if not graph.nodes[sources[0]].equation.has(symbol):raise JournalError('The selected quantity does not occur in the input equation.')
                a,b=_dimension(symbol,units),_dimension(solution,units)
                if a is not None and b is not None and a!=b:raise JournalError('The substitution has incompatible dimensions.')
                conditions=list(nonzero)
                equation=graph.nodes[sources[0]].equation
                conditions.extend(graph.specialized_predicates((sources[0],case_source or op['relation']),{symbol:solution}))
                graph.add(key,equation.lhs.xreplace({symbol:solution}).doit(),equation.rhs.xreplace({symbol:solution}).doit(),
                          'Substitute the relation and evaluate the chain rule','substitution',(sources[0],case_source or op['relation'],*op.get('domains',[])),conditions,op['family'])
                graph.nodes[key].branches=branches
            elif kind=='state_derivative':
                from .state_derivative import differentiate_state
                if any(id_ not in quantities for id_ in op['held']):raise _located(key,'unknown_quantity','A held quantity changed. Select it again from the current equation graph.')
                independences.append(differentiate_state(graph,key,sources[0],symbol,[quantities[id_] for id_ in op['held']],op['reason'],op['family'],definition['operations']))
            elif kind=='differentiate':
                if not isinstance(symbol,sp.Symbol):raise JournalError('Differentiation requires an independent coordinate.')
                graph.differentiate(key,sources[0],symbol,'Differentiate both sides')
            elif kind=='integrate':
                if not isinstance(symbol,sp.Symbol):raise JournalError('Integration requires an independent coordinate.')
                if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,40}',op['name']):raise JournalError('Name the integration constant.')
                if any(op['name']==(str(q) if isinstance(q,sp.Symbol) else q.func.__name__) for q in quantities.values()):raise JournalError('The integration constant must have a new name.')
                equation=graph.nodes[sources[0]].equation
                remaining=sorted({coordinate for field in equation.atoms(sp.core.function.AppliedUndef) for coordinate in field.free_symbols if coordinate!=symbol},key=sp.srepr)
                constant=sp.Function(op['name'])(*remaining) if remaining else sp.Symbol(op['name'],real=True)
                dimension=_dimension(equation.lhs,units)
                if dimension is None:dimension=_dimension(equation.rhs,units)
                dimension=dict(dimension or {})
                for base,power in (_dimension(symbol,units) or {}).items():dimension[base]=dimension.get(base,0)+power
                units[constant]=unidad_SI({base:power for base,power in dimension.items() if power})
                introduced[op['name']]=constant
                graph.integrate(key,sources[0],symbol,constant,'Integrate both sides; retain the integration quantity and remaining dependencies')
            elif kind=='zero':
                graph.add(key,symbol,0,'Declared zero condition','assumption',(sources[0],),(op['reason'],),op['family'],kind='constraint');blocking=True
            elif kind in ('apply_zero','change_dependencies'):
                equation=graph.nodes[sources[0]].equation
                if not equation.has(symbol):raise JournalError('The selected quantity does not occur in the input equation.')
                replacement=sp.S.Zero
                if kind=='change_dependencies':
                    if not isinstance(symbol,sp.core.function.AppliedUndef):raise JournalError('Dependency reduction requires a dependent quantity.')
                    if any(d not in quantities or quantities[d] not in symbol.args for d in op['dependencies']):raise JournalError('Retain only arguments of the selected quantity.')
                    args=tuple(quantities[d] for d in op['dependencies'])
                    if len(args)>=len(symbol.args):raise JournalError('Remove at least one dependency to record this assumption.')
                    replacement=symbol.func(*args) if args else sp.Symbol(symbol.func.__name__,real=True)
                    unit=_known_unit(symbol,units)
                    if unit is None:raise JournalError('The selected quantity needs a declared unit.')
                    units[replacement]=unit
                    # The reduced quantity keeps the symbol of the original one, with its remaining arguments.
                    display=graph.names.get(symbol,'');head=re.sub(r'\((\\mathbf x,)?t\)$','',display)
                    if head!=display:graph.names.setdefault(replacement,head+('('+','.join(map(str,args))+')' if args else ''))
                condition=key+'.condition'
                graph.add(condition,symbol,replacement,'Declared dependency reduction' if kind=='change_dependencies' else 'Declared zero condition','assumption',(sources[0],),(op['reason'],),op['family'],kind='constraint')
                locations[condition]=locations[sources[0]];final.append(condition)
                guards=graph.specialized_predicates((sources[0],),{symbol:replacement})
                graph.add(key,equation.lhs.xreplace({symbol:replacement}).doit(),equation.rhs.xreplace({symbol:replacement}).doit(),
                          'Apply the condition and evaluate derivatives','substitution',(sources[0],condition),(op['reason'],),op['family'],predicates=guards)
                blocking=True
        _settle_side_units(graph,graph.nodes.keys()-previous,inputs,units,_dimension,kind in ('restrict_to_boundary','declare_condition'))
        second_law.recheck(graph,key,definition['operations'][:index+1],quantities,locations)
        transport.recheck(graph,graph.nodes.keys()-previous)
        if key in graph.nodes:
            # New conditional deductions need numerical enforcement before
            # they may accompany a run of the selected formulation.
            inherited={p for source_id in inputs for p in graph.predicates_for(source_id)}
            if any(p not in inherited and p.doit() is not sp.S.true for created_id in graph.nodes.keys()-previous for p in graph.nodes[created_id].predicates):
                blocking=True
            # Check actual derived equations, including typed singleton values.
            # Conditions are membership predicates, not equalities.
            for created_id in graph.nodes.keys()-previous:
                equation=graph.nodes[created_id].equation
                if isinstance(equation,sp.Equality):
                    left,right=_dimension(equation.lhs,units),_dimension(equation.rhs,units)
                    if left is not None and right is not None and left!=right:raise JournalError('The derived equation has incompatible dimensions.')
            final.append(key)
            owners={locations.get(source,'system') for source in sources}
            locations[key]=owners.pop() if len(owners)==1 else 'system'
            # Consequences supplement their premises; they do not silently
            # replace a physical law or add independent dynamic states.
            if kind not in ('zero','declare_relation','declare_rate','declare_condition','declare_fourier_law','declare_entropy_balance',*transport.PREMISES):graph.nodes[key].dependent=True
        created=tuple(id_ for id_ in graph.nodes if id_ not in previous)
        after=tuple((id_,graph.nodes[id_].equation) for id_ in created)
        conditions=tuple(dict.fromkeys(condition for id_ in created for condition in graph.conditions_for(id_)))
        receipts.append(OperationReceipt(key,recorded_signatures,before,after,conditions,branches=tuple(branch for id_ in created for branch in graph.nodes[id_].branches),
                                         calculated_input_signatures=signatures,signature_status=signature_status,
                                         validity_predicates=tuple(dict.fromkeys(p for id_ in created for p in graph.predicates_for(id_)))))
    # A relation recorded after a partial derivative must leave its held quantities independent,
    # including a derivative inside the reused prefix.
    for independence in independences:independence.recheck(graph,definition['operations'])
    if revision is None:prefix.finish(done,(graph,final,locations,units,introduced,blocking,receipts,independences))
    return ReplayResult(graph,final,locations,units,definition,blocking,introduced,tuple(receipts))
