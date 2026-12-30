"""Public reaction-provider adapter for replayed, semi-explicit extent constraints."""
import math
import numpy as np
import sympy as sp
from core.compilador.derived_graph import lambdify_checked, lambdify_numeric
from core.mathematics.constants import si_magnitude
from core.reactions import chemical_equilibrium as chemistry
from core.reactions import helmholtz_bounds as helmholtz
from core.solvers.nonlinear import NonlinearError
from .nonlinear_block import NonlinearBlock
from .reaction_extent import certify_extent, reject, outward
from .dae import interval
from .derived_closure import EosVolumeClosure,introduced_definitions
from .reaction_eos import RecordedPhase,certify_at_volume
from .derived_graph import LoweringError


class ReactionBlock(NonlinearBlock):
    def __init__(self, system, residuals):
        config=system.model['motores']['equilibriumReactions']
        thermal=getattr(system,'thermal_reaction',False)
        if not system.is_dae or len(config['volumes'])!=1 or system.closures and not thermal:
            reject('reaction_formulation_unsupported','Use one smooth reaction extent block in version 4, with prescribed T/P or with the package closure of its own region.', 'motores.equilibriumReactions')
        self.owner,self.declaration=next(iter(config['volumes'].items()))
        entry=self.declaration
        volume=next(v for v in system.model['volumenes'] if v['id']==self.owner)
        caloric=volume['termodinamica'].get('supuesto') if volume['termodinamica'].get('tipo')=='supuesto' else None
        # B3 part 2: the region's own package closure is the caloric closure.
        self.closure=next((c for c in system.closures if c.owner==self.owner),None) if thermal else None
        self.stage='initialization'
        # F5: one phase of an equation-of-state package at fixed U and V (reaction_eos).
        self.eos=isinstance(self.closure,EosVolumeClosure);self.phase=None;self.certificates={};self.solutions={};self.autonomous=False
        if volume['balances']['energia'] and self.closure is None:
            # F2 precondition: the volume's recorded caloric assumption is not
            # the provider's caloric potential, so an energy balance would mix
            # two thermodynamic descriptions of one region. A u_lineal (or any
            # declared) inventory has no formation reference: it would lose the
            # reaction heat.
            reject('reaction_thermal_coupling_unsupported',
                   'Thermal coupling is not admitted: the volume caloric assumption '+repr(caloric)+' differs from the '
                   'reaction provider caloric potential (the provider partial molar enthalpies with formation reference), '
                   'so the reaction heat would be lost. Select the reaction package as the volume closure (select_closure, '
                   'with the formation reference of the declaration anchor) or use prescribed T/P with an inactive energy balance.',
                   'volumenes.'+self.owner+'.termodinamica' if caloric else 'motores.equilibriumReactions')
        if self.closure is not None:
            self._thermal_preconditions(system,volume,entry)
            rigid=self.closure.spec=='UV'
            self.caloric_limitation=('Thermal coupling: T = '+('T(U, V, n(xi)) and P = '+('P(T, V, n) of the equation of state' if self.eos else 'n R T / V') if rigid else 'T(H, P, n(xi))')
                +' from the package closure of '+self.owner+' (specification '
                +self.closure.spec+', formation anchor '+str(self.closure.anchor)+'), the same provider as the reaction potentials; '
                'the formation-referenced '+('internal energy' if rigid else 'enthalpy')+' carries the reaction heat once and the energy balance has no volumetric source.')
        else:
            self.caloric_limitation=('Caloric limitation: the recorded volume caloric assumption '+repr(caloric)+' is unused here '
                '(prescribed T and P, inactive energy balance) and is not the provider caloric potential; thermal coupling needs '
                'the reaction package as the volume closure.')
        dimensions={'temperatureId':{'Theta':1},'pressureId':{'M':1,'L':-1,'T':-2}}
        for field,expected in dimensions.items():
            if system._dim(system._quantity(entry[field]))!=expected:
                reject('reaction_units_mismatch','Reaction state quantities must use physical SI dimensions.', 'motores.equilibriumReactions.'+field)
        for field in ('amountIds','referenceIds','extentIds'):
            if any(system._dim(system._quantity(q))!={'N':1} for q in entry[field]):
                reject('reaction_units_mismatch','Amounts, references and extents have substance-amount dimensions.','motores.equilibriumReactions.'+field)
        expected_amounts=[sp.Function('n_'+str(c)+'__'+self.owner)(system.time) for c in volume['componenteIds']]
        if [system._quantity(q) for q in entry['amountIds']]!=expected_amounts:
            reject('reaction_coordinate_mismatch','Select the same species amounts used by the fundamental thermodynamic graph.','motores.equilibriumReactions.amountIds')
        fixed=[system._quantity(q) for q in system.selection['initialValues']]
        species_quantities=expected_amounts+[sp.Function('m__'+self.owner+'__'+str(c))(system.time) for c in volume['componenteIds']]
        if any(q in fixed for q in species_quantities):
            reject('reaction_fixed_species_initialization','Initialize conserved coordinates; independently fixed species would overconstrain equilibrium initialization.','motores.derivedExecution.initialValues')
        self.provider,self.activity=self._provider(system,entry)
        self.nu=sp.Matrix([[sp.Rational(v) for v in r['stoichiometry']] for r in entry['reactions']])
        self.independent=list(self.nu.T.rref()[1]);self.N=self.nu[self.independent,:].T
        self.nu_values=np.asarray(self.nu,dtype=float);self.evaluated_states={}
        if [r['quantityId'] for r in system.algebraic_rows]!=entry['extentIds'] or [r['equationId'] for r in system.algebraic_rows]!=[entry['reactions'][i]['equationId'] for i in self.independent]:
            reject('reaction_partition_invalid','Select only independent extents in the declared reaction order.', 'motores.derivedExecution.algebraic')
        self.temperature,self.pressure=[si_magnitude(system._expand(system._quantity(entry[f]))).subs(system.parameter_values) for f in ('temperatureId','pressureId')]
        self.T_local={}
        # F5 item 4: in a rigid region V is the mechanical datum and P = n R T/V is a closure output.
        self.rigid=self.closure is not None and self.closure.spec=='UV'
        self.mechanical=None
        if self.closure is not None:
            # T is the closure output; the symbolic checks below use a positive
            # placeholder and every evaluation uses T(H, P, n(xi)).
            if system._quantity(entry['temperatureId'])!=self.closure.T:
                reject('reaction_coordinate_mismatch','Select the closure temperature of the reaction region.','motores.equilibriumReactions.volumes.'+self.owner+'.temperatureId')
            self.temperature=sp.Symbol('closure_temperature',positive=True)
            self.T_local={self.closure.T:self.temperature}
            if self.rigid:
                if system._quantity(entry['pressureId'])!=self.closure.P:
                    reject('reaction_coordinate_mismatch','Select the closure pressure of the reaction region.','motores.equilibriumReactions.volumes.'+self.owner+'.pressureId')
                self.pressure=sp.Symbol('closure_pressure',positive=True)
                self.T_local[self.closure.P]=self.pressure
                volume_value=si_magnitude(system._expand(self.closure.V)).subs(system.parameter_values)
                if not (volume_value.is_number and float(volume_value)>0):
                    reject('reaction_thermal_coupling_unsupported','The rigid coupled region needs its positive volume datum.','volumenes.'+self.owner+'.frontera')
                self.mechanical=float(volume_value)
                declared=float(system._datum(volume['frontera']['datoId'],{'L':3}))
                # The fixed-boundary balances use the constant symbol V, the closure uses V(t): one physical volume.
                symbol=system.parameter_symbols.get(sp.Symbol('V__'+self.owner,positive=True))
                constant=self.mechanical if symbol is None else float(system.parameter_values[symbol])
                if not math.isclose(constant,declared,rel_tol=1e-12):
                    reject('inconsistent_physical_binding','The constant volume of the fixed-boundary balances is bound to '+repr(constant)+' m3, but the '
                           'rigid volume of the boundary is '+repr(declared)+' m3. Bind both volume quantities to the boundary datum.','volumenes.'+self.owner+'.frontera')
                if not math.isclose(self.mechanical,declared,rel_tol=1e-12):
                    reject('inconsistent_physical_binding','The volume bound in the selection, '+repr(self.mechanical)+' m3, is not the rigid volume '
                           'of the boundary, '+repr(declared)+' m3.','volumenes.'+self.owner+'.frontera')
            elif not (self.pressure.is_number and float(self.pressure)>0):
                reject('reaction_thermal_coupling_unsupported','The coupled region needs its prescribed pressure datum.','motores.equilibriumReactions.volumes.'+self.owner+'.pressureId')
            else:
                self.mechanical=float(self.pressure)
        elif not all(v.is_number and float(v)>0 for v in (self.temperature,self.pressure)):
            reject('reaction_thermal_coupling_unsupported','T and P must be prescribed, or T must be the output of the region package closure (thermal coupling).', 'motores.equilibriumReactions')
        self.references=[si_magnitude(system._expand(system._quantity(q))).subs(system.parameter_values) for q in entry['referenceIds']]
        amounts=[si_magnitude(system._expand(system._quantity(q))).subs(system.parameter_values) for q in entry['amountIds']]
        if any(system._quantity(q) in system.states for q in entry['amountIds']):
            reject('reaction_partition_invalid','Integrate conserved coordinates, never all species plus equilibrium constraints.', 'motores.derivedExecution.states')
        self.amounts=[r+sum(self.N[i,j]*z for j,z in enumerate(system.algebraic_quantities)) for i,r in enumerate(self.references)]
        if any(sp.expand(a-b)!=0 for a,b in zip(amounts,self.amounts)) or any(r.has(*system.algebraic_quantities) for r in self.references):
            reject('reaction_coordinate_mismatch','Recorded amounts must be n_ref + N xi with extent-independent references.', 'motores.equilibriumReactions.amountIds')
        # Every residual must be the actual normalized chemical affinity from
        # the Gibbs differential, not a user-supplied function or final formula.
        mu=[sp.Function('mu_'+str(c)+'__'+self.owner)(system.time) for c in volume['componenteIds']]
        RT=sp.Rational(str(chemistry.R))*self.temperature
        self.virtual_rows=set();self.second_law={};self.potential_rows={};self.standard_functions={};self.deduced_standard={}
        located='motores.equilibriumReactions.volumes.'+self.owner
        # The run reads the first relation of each quantity and the affinity can use another one, so a second relation of
        # mu_i is refused in every region, whatever its order, family or kind.
        declared={}
        for key,node in system.graph.nodes.items():
            if node.rule=='declared_relation' and isinstance(node.equation,sp.Equality) and node.equation.lhs in mu:
                if declared.setdefault(node.equation.lhs,key)!=key:
                    reject('reaction_chemical_potential_ambiguous','Record one relation for '+str(node.equation.lhs)+'. '+declared[node.equation.lhs]
                           +' and '+key+' both define it: undo one of them.',key)
        if self.eos:
            self.phase=RecordedPhase(system,self.owner,self.provider,expected_amounts,mu,located)
        for j,row in enumerate(entry['reactions']):
            node=system._equation(row['equationId'])
            visited=set()
            def visit(key):
                if key in visited:return
                visited.add(key)
                for parent in system.graph.nodes[key].inputs:visit(parent)
            visit(row['equationId'])
            law=self._second_law(system,visited,located+'.reactions.'+str(j))
            fundamental='thermodynamics.'+self.owner+'.fundamental'
            if fundamental not in visited:
                reject('reaction_constraint_not_deduced','Select the normalized affinity derived from the fundamental Gibbs differential.', located+'.reactions.'+str(j))
            closures=self.phase.closures(visited) if self.eos else self._potential_closures(system,visited,mu,expected_amounts,located)
            for i,key in closures.items():
                if self.potential_rows.setdefault(i,key)!=key:
                    reject('reaction_chemical_potential_ambiguous','Every reaction must use the same recorded chemical-potential relation of each species.',key)
            if self.eos:
                self.phase.check_affinity(row['equationId'],list(self.nu[j,:]),located+'.reactions.'+str(j))
            else:
                self._check_affinity(system,node,mu,closures,j,RT,located)
            # A species that does not take part in this reaction contributes
            # mu_i * 0 and cannot be substituted in its affinity; each species
            # needs its recorded potential in every reaction where it reacts.
            reacting={i for i in range(len(mu)) if self.nu[j,i]!=0}
            if not reacting<=set(closures):
                # Persisted F5-C1 documents stop at the generic affinity; the
                # provider potential must now be a recorded Model relation.
                reject('reaction_chemical_potential_not_recorded',
                       'Record '+self._form_text()+' for every reacting species as a thermodynamic constitutive relation '
                       '(declare_relation, relationKind constitutive) and substitute it into the selected affinity. '
                       'Documents saved before 5 November 2026 repairs need these two operations appended.',
                       located+'.reactions.'+str(j))
            for key in sorted(visited-law):
                if key.startswith('operation.'):
                    operation=system.replayed.definition['operations'][int(key.split('.')[1])-1]
                    if self.eos and key in self.phase.rows:
                        self.virtual_rows.add(key);continue
                    allowed=(*(() if law else ('state_variation',)),'divide','multiply','expand','factor','substitute','declare_relation')
                    if operation['kind'] not in allowed or operation['kind']=='declare_relation' and key not in closures.values():
                        reject('reaction_constraint_not_deduced','The virtual Gibbs chain must use recorded differential variations, the recorded chemical-potential relations and algebraic normalization.',key)
                    if operation['kind']=='substitute' and operation['relation'] not in closures.values():
                        reject('reaction_constraint_not_deduced','Only the recorded chemical-potential relations may be substituted into the equilibrium affinity.',key)
                    self.virtual_rows.add(key)
        if self.eos:
            # Rows proved against the executed package, and the affinity rows that they enter: no datum check adds to that proof.
            self.proved_rows=self.phase.descendants()
            self.virtual_rows|=set(self.phase.rows);self.closure.pressure_relation=self.phase.pressure_relation
        else:
            self._pressure_rows(system,mu,expected_amounts,located)
            if not self.rigid:
                self._isobaric_rows(system,mu,expected_amounts,located)
        self._matter_relations(system,expected_amounts)
        # Reuse the common settings, damped Newton, guards and diagnostics.
        super().__init__(system,[sp.S.Zero]*len(residuals))
        self.forcing=residuals
        self.n_function=lambdify_numeric(self.arguments,self.amounts,'numpy')
        self.ref_function=lambdify_numeric(self.arguments,self.references,'numpy')
        self.residual=lambda *args: np.asarray(self.state(args)['affinity_RT'])[self.independent]
        self.jacobian=self._jacobian
        self.last_certificate=None
        if self.closure is not None:
            self.autonomous=self.eos and not any(self._timed(e) for e in [*self.amounts,*self.references,si_magnitude(system._expand(self.closure.energy))])
            self.energy_function=lambdify_numeric(self.arguments,si_magnitude(system._expand(self.closure.energy)).subs(system.parameter_values),'numpy')

    def _check_affinity(self, system, node, mu, closures, j, RT, located):
        """The selected row is the normalized affinity sum_i nu_i mu_i/(R T) of reaction j with the recorded potentials."""
        expression=si_magnitude(system._expand(node.equation.lhs-node.equation.rhs)).subs(system.parameter_values).xreplace(self.T_local)
        # Unsubstituted species keep the generic mu_i; substituted ones use
        # the recorded constitutive right-hand side.
        terms=[system.graph.nodes[closures[i]].equation.rhs if i in closures else q for i,q in enumerate(mu)]
        expected=si_magnitude(system._expand(sum(self.nu[j,i]*q for i,q in enumerate(terms)))).subs(system.parameter_values).xreplace(self.T_local)/RT
        same=lambda a,b:sp.simplify(sp.expand_log(a-b,force=True))==0
        if not same(expression,expected) and not same(expression,-expected):
            ratio=sp.simplify(expression/expected)
            if ratio.is_number and ratio not in (sp.S.One,-sp.S.One) and ratio != 0:
                reject('reaction_gas_constant_mismatch',
                       'Normalize affinity with the provider gas constant 8.314462618 J/(mol K).',
                       located+'.reactions.'+str(j))
            reject('reaction_constraint_not_deduced','Select the normalized affinity derived from the fundamental Gibbs differential.', located+'.reactions.'+str(j))

    def _second_law(self, system, visited, located):
        """The ancestry of the equilibrium condition deduced from the entropy balance, or an empty set.

        `equilibrium_condition` has already established, on the whole recorded graph, that the region is closed,
        that the production is Sigma = sum_r c_r r_r and that every rate r_r takes both signs independently, so
        c_r = 0. Its ancestry needs no second proof of the affinity: the caller compares the final row with
        sum_i nu_i mu_i/(R T).

        The rows of that ancestry which contain the entropy, its flux, its production or a chemical potential
        define those quantities along the executed path (T dS = dU + P dV - sum mu_i dn_i, then dS = Q dt/T + dS_prod).
        Solve gives them no value, so they are virtual, and so is the premise T(x,t) = T(t) of the uniform region.
        Every other row of the ancestry (component balances, volume, first law, heat) keeps the ordinary check. A row outside the ancestry, such as a declared
        constant entropy, is never virtual and is rejected there."""
        nodes=system.graph.nodes
        conditions=[k for k in visited if nodes[k].rule=='two_sided_inequality']
        if not conditions:
            return set()
        operations=system.replayed.definition['operations']
        if len(conditions)!=1:
            reject('reaction_constraint_not_deduced','Each affinity follows from one equilibrium condition.',located)
        condition=conditions[0]
        if condition not in self.second_law:
            law=set()
            def visit(key):
                if key in law:return
                law.add(key)
                for parent in nodes[key].inputs:visit(parent)
            visit(condition)
            balances=[k for k in law if k.startswith('operation.') and operations[int(k.split('.')[1])-1]['kind']=='declare_entropy_balance']
            if not any(nodes[k].equation.has(sp.Function('s_specific__'+self.owner)) for k in balances):
                reject('reaction_constraint_not_deduced','The equilibrium condition must follow from the entropy balance of the reaction region.',condition)
            self.second_law[condition]=law
            self.virtual_rows|={k for k in law if k.startswith('operation.') and (self._entropic(nodes[k].equation) or self._uniform_temperature(nodes[k]))}
        return self.second_law[condition]

    def _uniform_temperature(self, node):
        """The recorded premise T(x,t) = T(t) of the reaction region."""
        from core.mathematics.admissibility import uniformity
        return uniformity(node) and node.equation.rhs.func.__name__=='T__'+self.owner and len(node.equation.rhs.args)==1

    def _entropic(self, expression):
        """Whether it contains the entropy of the region, its flux or production, or a chemical potential."""
        names={f.func.__name__ for f in expression.atoms(sp.core.function.AppliedUndef)}
        scope='__'+self.owner
        return any(n in ('S'+scope,'s_specific'+scope,'entropy_flux'+scope,'entropy_production'+scope,'entropy_production_rate'+scope)
                   or n.endswith(scope) and n.startswith(('mu_','mass_potential_')) for n in names)

    def _second_law_premise(self, predicate):
        """Premises of the entropy balance that the executed state satisfies.

        sigma >= 0 is the second law itself, and Sigma = sum_r c_r r_r is zero on every executed state because each
        c_r is. The local temperature equals the region temperature, which has its own premise, when that uniformity is recorded."""
        if not self.second_law:
            return None
        graph=self.system.graph;law=set().union(*self.second_law.values());scope='__'+self.owner
        for key in sorted(law&set(graph.domains)):
            premise=graph.domains[key]
            if predicate==premise.expression and premise.domain=='nonnegative' and self._entropic(premise.quantity):
                return key
        local=sp.Function('T'+scope)
        fields={f for f in predicate.atoms(local) if f.args!=(self.system.time,)}
        if len(fields)!=1:
            return None
        field=fields.pop()
        value=sp.cancel(si_magnitude(predicate.lhs-predicate.rhs)/field) if isinstance(predicate,(sp.Unequality,sp.StrictGreaterThan)) else (
            sp.S.One if any(p.expression==predicate and p.domain=='positive' and p.quantity==field for p in graph.domains.values()) else sp.S.Zero)
        if not (value.is_number and value>0):
            return None
        return next((k for k in sorted(law) if self._uniform_temperature(graph.nodes[k]) and graph.nodes[k].equation.lhs==field),None)

    def _matter_relations(self, system, amounts):
        """Compare the recorded mass, source and stream relations of the region with its stoichiometry and package.

        Wrong relations here would either leave a reaction rate in a conserved coordinate, a structure that says
        nothing about its cause, or change the solution without violating any balance. The rows of this check name
        the relation; `_conserved_coordinates` later proves the result on the rates that are executed."""
        from .stream_relations import Probe,check_prescribed_state,check_streams,close
        self.probe=probe=Probe(system,[c for c in system.closures if c.owner==self.owner])
        source=getattr(self.provider,'sistema',None)
        published=source.M if source is not None else [s.M for s in self.provider.especies]
        self.molar_masses=[sp.Float(m,40) for m in published]
        if self.closure is None:
            # With prescribed T and P no package states the molar masses: the Model declares them as data, possibly rounded.
            # There are no stream laws to compare either, so the data keep their values.
            for q,symbol in system.parameter_symbols.items():
                probe.set(q,sp.Float(system.parameter_values[symbol],40))
        self.annihilator=[list(row) for row in self.N.T.nullspace()]      # l with l N = 0: a conserved combination of amounts
        components=[int(q.func.__name__.split('__')[0][2:]) for q in amounts]
        for i,(q,M) in enumerate(zip(amounts,self.molar_masses)):
            mass=sp.Function('m__'+self.owner+'__'+str(components[i]))(system.time)
            laws=[(key,value) for key,value in probe.laws(mass) if key is not None]
            if self.closure is None and laws:
                declared=probe(laws[0][1])/probe(q)
                if math.isfinite(published[i]) and abs(declared-published[i])>.01*published[i]:
                    raise LoweringError('reaction_mass_relation_mismatch','The recorded relation between '+str(mass)+' and '+str(q)+' gives a molar mass of '
                                        +str(sp.N(declared,6))+' kg/mol; the species has '+str(sp.N(published[i],6))+' kg/mol.',laws[0][0])
                M=self.molar_masses[i]=declared
            for key,value in laws:
                if not close(probe(value),M*probe(q)):
                    raise LoweringError('reaction_mass_relation_mismatch','The recorded relation between '+str(mass)+' and '+str(q)
                                        +' is not m = M n with one molar mass.',key)
        sources=[];rows=[]
        for i,c in enumerate(components):
            parts=[(sign,probe.laws(sp.Function(stem+'__'+self.owner+'__'+str(c))(system.time))) for stem,sign in (('g',1),('c',-1))]
            rows.append([key for _,laws in parts for key,_ in laws if key is not None])
            sources.append(sum((sign*probe(laws[0][1]) for sign,laws in parts if laws),sp.Float(0,40))/self.molar_masses[i])
        scale=max(map(abs,sources))
        if all(rows) and any(abs(sum(l*s for l,s in zip(row,sources)))>sp.Float('1e-9')*scale for row in self.annihilator):
            fixes=[i for i in range(len(sources)) if self._stoichiometric(sources,i)]
            names=', '.join(str(components[i]) for i in fixes) or 'one or more species'
            key=rows[fixes[0]][0] if fixes else rows[0][0]
            raise LoweringError('reaction_source_mismatch','The recorded generation and consumption of the region are not a combination of the declared '
                                'reactions: check the source density relation of component '+names+'. A reaction conserves its elements, so it cannot create mass.',key)
        self.stream_flows=check_streams(system,self.owner,probe)
        if self.closure is None:
            check_prescribed_state(system,self.owner,probe,self.molar_masses)

    def _stoichiometric(self, sources, skipped):
        """Whether the sources of all other species are a combination of the declared reactions."""
        kept=[i for i in range(len(sources)) if i!=skipped]
        reduced=self.N.extract(kept,list(range(self.N.cols)))
        scale=max(map(abs,sources))
        return all(abs(sum(l*sources[i] for l,i in zip(row,kept)))<=sp.Float('1e-9')*scale for row in reduced.T.nullspace())

    def _conserved_coordinates(self):
        """Every conserved combination l n (l N = 0) changes only through the streams, on the rates that are executed."""
        system,probe=self.system,self.probe
        flows=[sp.Float(0,40)]*len(self.molar_masses)
        for stream in system.model['corrientes']:
            if self.owner not in (stream['desde'],stream['hasta']):continue
            values=self.stream_flows.get(stream['id'])
            if values is None:      # a region with prescribed T and P: no declared package state to compare with
                values=[probe(sp.Function('q__'+stream['id']+'__'+str(c))(system.time)) for c in self._components()]
            sign=1 if stream['hasta']==self.owner else -1
            flows=[f+sign*q/M for f,q,M in zip(flows,values,self.molar_masses)]
        for row in self.annihilator:
            combination=sum(l*r for l,r in zip(row,self.references))
            terms=[probe(sp.diff(combination,q)*system.rates[sp.Derivative(q,system.time)]) for q in system.states if combination.has(q)]
            expected=[l*f for l,f in zip(row,flows)]
            scale=max([sp.Float(0,40),*map(abs,terms),*map(abs,expected)])
            if abs(sum(terms)-sum(expected))>sp.Float('1e-9')*scale:
                states=[r['equationId'] for r,q in zip(system.selection['states'],system.states) if combination.has(q)]
                raise LoweringError('reaction_coordinate_not_conserved','A conserved combination of the species amounts, '+str(combination)+', changes at a rate '
                                    'that the streams of the region do not give. A reaction cannot create or remove it.',states[0] if states else None)

    def _components(self):
        return next(v for v in self.system.model['volumenes'] if v['id']==self.owner)['componenteIds']

    def _state_rows(self, system, mu):
        """The relations declared for U, H, S, G, the potential of a species that does not react, or a standard potential.

        They define nothing that the closure executes, but a reconstruction or another relation can read them, so each
        one is compared with the executed phase, in any family."""
        standard=[f for value in self.standard_functions.values() for f in (value if isinstance(value,tuple) else (value,))]
        owned={sp.Function(name+'__'+self.owner)(system.time) for name in ('U','H','S','G')}|set(standard)
        owned|={q for i,q in enumerate(mu) if i not in self.potential_rows}
        law=set().union(*self.second_law.values()) if self.second_law else set()
        return [key for key,node in system.graph.nodes.items() if node.rule=='declared_relation' and isinstance(node.equation,sp.Equality)
                and key not in law and key not in self.virtual_rows and key not in self.potential_rows.values()
                and (node.equation.lhs in owned or node.equation.lhs.func==sp.Function('G_package__'+self.owner)
                     or bool(standard) and node.equation.has(*standard))]

    def _isobaric_rows(self, system, mu, amounts, located):
        """Prove the relations of `_state_rows` in a region at fixed H and P, or at prescribed T and P.

        H, V and U = H - P V come from the package closure that the region executes; mu_i, mu_i0 and the activity
        coefficients from its reaction provider; G = sum mu_i n_i and S = (H - G)/T. Both sides are compared at three
        temperatures of the recorded interval and three compositions, at the prescribed pressure (relative 1e-9): a
        relation that holds only for the inventory or the energy of this run is not accepted.

        Without an energy closure T and P are data, so the comparison is at that T, and a constant standard potential is
        accepted when it has the value of the provider there. The recorded volume is then the volume of the vessel: a
        relation that reads it needs a recorded relation of V that is the volume of the phase, which is proved as well."""
        rows=self._state_rows(system,mu)
        if not rows:
            return
        inert=[k for k in rows if system.graph.nodes[k].equation.lhs in mu]
        potentials={**self.potential_rows,**(self._potential_closures(system,inert,mu,amounts,located) if inert else {})}
        rows=[k for k in rows if k not in potentials.values()]
        self.system=system      # the shared block sets it later; the messages below name the package from it
        closure=self.closure;P=float(self.pressure);R=float(chemistry.R)
        q=lambda name:sp.Function(name+'__'+self.owner)(system.time)
        temperature,pressure=(system._quantity(self.declaration[f]) for f in ('temperatureId','pressureId'))
        lo,hi=self.temperature_box() if closure is not None else [float(self.temperature)]*2;points=[]
        if closure is None:
            rows+=self._volume_rows(system,rows,{*amounts,*mu,temperature,pressure,q('V'),*(q(name) for name in ('U','H','S','G'))})
        from core import mezclas
        from core.solvers import Detencion
        from core.termodinamica import derived_bridge as bridge
        for k,fraction in enumerate((.21,.52,.83)):
            T=lo+fraction*(hi-lo);n=[.4+((3*i+2*k)%5)*.31+.07*i for i in range(len(amounts))]
            try:
                if closure is None:
                    energy,V=self._phase_enthalpy(T,P,n);outputs={temperature:T,q('V'):V}
                else:
                    energy=closure.initial_energy(n,P,T)
                    outputs=dict(zip(closure.outputs,closure.outputs_at(n,energy,P,'initialization')))
                    T=float(outputs[closure.T])
                potential=np.asarray(self.provider.mu(T,P,n),dtype=float);standard=np.asarray(self.provider.mu_standard(T,P),dtype=float)
            except (Detencion,LoweringError,bridge.DerivedThermoError,chemistry.ChemicalEquilibriumError,mezclas.FueraDeAlcance,ValueError) as error:
                raise LoweringError('package_relation_unsupported','Volume '+self.owner+': the relations recorded for U, S, G or a chemical potential cannot be compared '
                                    'with the package at '+repr(T)+' K: '+str(error)+(' Narrow the recorded temperature interval.' if closure is not None else ''),rows[0] if rows else None) from error
            G=float(np.dot(potential,n));V=float(outputs[q('V')])
            state={**outputs,q('H'):energy,pressure:P,q('U'):energy-P*V,q('G'):G,q('S'):(energy-G)/T,**dict(zip(amounts,n)),**dict(zip(mu,potential))}
            for i,key in potentials.items():
                functions=self.standard_functions.get(key)
                functions=functions if isinstance(functions,tuple) else (functions,)
                gamma=math.exp((potential[i]-standard[i])/(R*T))*sum(n)/n[i]
                state.update({f:v for f,v in zip(functions,(standard[i],gamma)) if f is not None})
            state={f:sp.Float(float(v),30) for f,v in state.items()}
            state[sp.Function('G_package__'+self.owner)(*(state[f] for f in (temperature,pressure,*amounts)))]=state[q('G')]
            points.append(state)
        data={**{s:sp.Float(float(system.parameter_values[p]),30) for s,p in system.parameter_symbols.items() if s not in points[0]},
              **{s:sp.Float(float(v),30) for s,v in (closure.constants if closure is not None else {}).items()}}
        definitions=introduced_definitions(system,set(points[0]))
        def value(term,state):
            term=si_magnitude(term)
            for name in reversed(list(definitions)):
                term=term.xreplace({name:si_magnitude(definitions[name])})
            # Innermost first: the arguments of G_package are quantities of the state themselves.
            return sp.N(term.xreplace(data).xreplace({f:v for f,v in state.items() if f.args==(system.time,) or f.is_Symbol}).xreplace(state),30)
        for key in rows:
            equation=system.graph.nodes[key].equation
            for state in points:
                terms=[value(t,state) for side,sign in zip(equation.args,(1,-1)) for t in sp.Add.make_args(sign*side)]
                if not all(t.is_number and t.is_finite and t.is_real for t in terms):
                    raise LoweringError('package_relation_unsupported','Volume '+self.owner+': the recorded relation '+key+' contains a quantity outside the state of the '
                                        'region (T, P, V, the amounts, U, H, S, G, the phase quantities and the chemical potentials), so this region cannot prove it, and '
                                        'other relations could read a value that nothing checks. Undo that operation or state it in those quantities.',key)
                if abs(sum(terms))>1e-9*max(abs(t) for t in terms):
                    raise LoweringError('package_relation_mismatch','Volume '+self.owner+': the recorded relation '+key+' is false for the executed '+self._provider_text()
                                        +' at T = %.6g K and P = %.6g Pa.'%(float(state[temperature]),P),key)
        self.virtual_rows|=set(rows)|set(potentials.values())

    def _volume_rows(self, system, rows, known):
        """The recorded relation of V, when a row reads V in a region at prescribed T and P."""
        volume=sp.Function('V__'+self.owner)(system.time);constant=sp.Symbol('V__'+self.owner,positive=True)
        definitions=introduced_definitions(system,known)
        def reads(expression):
            for name in reversed(list(definitions)):
                expression=expression.xreplace({name:definitions[name]})
            return expression.has(volume,constant)
        reading=[k for k in rows if reads(system.graph.nodes[k].equation)]
        if not reading:
            return []
        found=[k for k,node in system.graph.nodes.items() if node.rule=='declared_relation' and isinstance(node.equation,sp.Equality) and node.equation.lhs==volume]
        if not found or volume in system.parameter_symbols:
            raise LoweringError('package_relation_volume_mismatch','Volume '+self.owner+': the recorded relation '+reading[0]+' reads V, which this region binds to the volume of the '
                                'vessel, not to the volume of the reacting phase. Write the relation without V, or record V as the volume of the phase.',reading[0])
        return found

    def _phase_enthalpy(self, T, P, n):
        """(H, V) of the provider's phase at (T, P, n), with the formation reference of its chemical potentials."""
        from core.termodinamica import derived_bridge as bridge
        provider=self.provider
        if isinstance(provider,chemistry.PackagePhase):
            H,V,_,_=bridge._phase_props(provider.sistema,'vapor' if provider.tipo=='vapor' else 'liquid',T,P,np.asarray(n,dtype=float),provider.Hf)
            return float(H),float(V)
        molar=np.array([e.h_ig(T) for e in provider.especies])+provider.Hf
        return float(np.dot(molar,n)),float(sum(n)*chemistry.R*T/P)

    def _pressure_rows(self, system, mu, amounts, located):
        """Admit the recorded deduction of the pressure that a rigid vapour closure executes.

        Every chemical potential in the chain, including an inert species', is proved against the provider
        here. The closure then evaluates every other row of the chain on the ideal-gas state that those
        potentials define, with standard potentials that depend on the temperature, and rejects a row that
        is false there or that contains a quantity outside that state. A chain with any other operation is
        not admitted, and the common operation check rejects it.

        The deduction may stop before P is isolated (an undone or unfinished history). Its rows are then
        admitted by the same proof, and the report names no deduced pressure relation."""
        if not self.rigid:
            return
        root='thermodynamics.'+self.owner+'.package-potential'
        operations=system.replayed.definition['operations']
        kind=lambda key:operations[int(key.split('.')[1])-1]['kind'] if key.startswith('operation.') else None
        consequences=('state_derivative','substitute','multiply','divide','expand','factor','isolate','combine')
        ancestry={}
        for key,node in system.graph.nodes.items():   # insertion order: every input precedes its consequence
            ancestry[key]={key}.union(*(ancestry[i] for i in node.inputs))
        chain=set()
        for key,members in ancestry.items():
            if kind(key) in consequences and root in members:
                recorded={k for k in members if k.startswith('operation.')}
                if all(kind(k) in consequences or system.graph.nodes[k].rule=='declared_relation' and system.graph.nodes[k].equation.lhs in mu for k in recorded):
                    chain|=recorded
        chain|=set(self._state_rows(system,mu))
        if chain:
            relations=self._potential_closures(system,chain,mu,amounts,located)   # rejects a potential that is not the provider's
            relations={**self.potential_rows,**relations}
            self.closure.check_package_rows([k for k in ancestry if k in chain and k not in relations.values()],
                                            [(q,system.graph.nodes[relations[i]].equation.rhs if i in relations else None) for i,q in enumerate(mu)])
            self.virtual_rows|=chain

    def _jacobian(self, *args):
        """dg/dxi = (dg/dn) N, plus at fixed H and P the temperature path
        (dg/dT)(dT/dxi) = Delta_r h Delta_r h^T / (R T^2 C_p) (Gibbs-Helmholtz).
        At fixed U and V (rigid ideal-gas vapour, F5 item 4) dg_a/dn_i|_{T,V} is
        exactly nu_ai/n_i, the form that the certificate encloses, and the temperature
        path is Delta_r u Delta_r u^T / (R T^2 C_v)."""
        state=self.state(args);T=float(state['T'])
        rows=self.nu_values[self.independent,:]
        if self.eos:
            slope=np.asarray(state['dg_dT'])[self.independent]
            return (np.asarray(state['dg_dn'])[self.independent,:]@np.asarray(self.N,dtype=float)
                    +chemistry.R*T*T/float(state['Cv'])*np.outer(slope,slope))
        if self.rigid:
            closure=state['closure'];n=np.asarray(state['n'],dtype=float)
            partial=np.divide(rows,n,out=np.zeros_like(rows),where=rows!=0)
            inner=rows@np.asarray(closure['u_partial'])
            return (partial@np.asarray(self.N,dtype=float)
                    +np.outer(inner,inner)/(chemistry.R*T*T*float(closure['dU_dT'])))
        J=rows@np.asarray(state['dmu_dn'])@np.asarray(self.N,dtype=float)/(chemistry.R*T)
        if self.closure is not None:
            enthalpy=rows@np.asarray(state['h_partial'])
            J=J+np.outer(enthalpy,enthalpy)/(chemistry.R*T*T*float(state['closure']['dH_dT']))
        return J

    def _thermal_preconditions(self, system, volume, entry):
        """B3 part 2 admission: the volume's caloric closure is the reaction provider.

        Each precondition is a located rejection: same package, same formation
        anchor (None would lose the reaction heat), a single phase of the declared
        kind, a prescribed pressure (PH) or, for a vapour, a rigid volume whose
        pressure is a closure output (UV; a rigid incompressible liquid with
        Delta_r v != 0 does not determine P), an active energy balance with no
        volumetric source (a source equal to the reaction heat would count it twice)."""
        owner=self.owner;closure=self.closure
        if entry['provider']!='package' or volume['termodinamica'].get('paqueteId')!=entry.get('packageId'):
            reject('reaction_caloric_provider_mismatch','The volume closure package must be the reaction provider package '+repr(entry.get('packageId'))+'.',
                   'volumenes.'+owner+'.termodinamica.paqueteId')
        if closure.anchor is None:
            reject('reaction_caloric_reference_missing','The closure has no recorded formation reference, so its energies would lose the reaction heat; '
                   'record the '+('liquid' if entry['anchor']=='liquid' else 'gas')+' formation reference of the declaration anchor.',
                   'motores.thermodynamicDerivation.volumes.'+owner)
        if closure.anchor!=entry['anchor']:
            reject('reaction_caloric_reference_mismatch','The closure formation reference '+repr(closure.anchor)+' differs from the reaction anchor '+repr(entry['anchor'])+'.',
                   'motores.thermodynamicDerivation.volumes.'+owner)
        kind={'liquido':'liquid','vapor':'vapor'}.get(entry['phaseId'])
        if not closure.single or closure.kind!=kind:
            reject('reaction_phase_policy_unsupported','A coupled reaction region is one phase of the declared kind: record the single-phase '
                   +str(kind)+' policy.','volumenes.'+owner+'.termodinamica.politica')
        if closure.spec!='PH':
            from core.termodinamica import derived_bridge as bridge
            package=bridge.PACKAGE_ALIASES.get(closure.package,closure.package);eos=package in bridge.EOS_PAQUETES
            if eos and package!='peng-robinson-vdw1f':
                # The shared layer closes these phases at fixed U and V, but has no certified reaction bounds for them.
                reject('PROVIDER_UNSUPPORTED','The equation-of-state package '+repr(closure.package)+' has no certified reaction bounds, so its rigid '
                       'coupled region is not admitted.','motores.equilibriumReactions.volumes.'+owner+'.packageId')
            if eos and any(owner in (s['desde'],s['hasta']) for s in system.model['corrientes']):
                reject('PROVIDER_UNSUPPORTED','A rigid region closed by an equation of state is admitted closed to matter only; its streams have no verified case.',
                       'motores.equilibriumReactions.volumes.'+owner+'.packageId')
            if kind=='liquid' and not eos:
                reject('reaction_rigid_liquid_ill_posed','A rigid incompressible liquid region with Delta_r v != 0 does not determine its pressure, '
                       'and the single-phase UV closure keeps P a datum (dropping P Delta_r v work). Use the prescribed-pressure (PH) region.',
                       'volumenes.'+owner+'.frontera')
            if closure.mechanical!=closure.V:
                reject('reaction_rigid_volume_unsupported','A rigid coupled vapour region determines its pressure from its volume, P = n R T / V: '
                       'remove the numerical datum of the pressure, or use the prescribed-pressure (PH) region.','volumenes.'+owner+'.frontera')
            if volume['frontera'].get('tipo')!='rigida':
                reject('reaction_rigid_boundary_required','The volume of the coupled region is a datum, but its boundary is not recorded as rigid.',
                       'volumenes.'+owner+'.frontera')
        if not volume['balances']['energia']:
            reject('reaction_energy_balance_required','The coupled region integrates its energy inventory.','volumenes.'+owner+'.balances.energia')
        from core.balances import energy_derivation as energy
        from core.modelo.operation_journal import replay
        journal=system.model['motores'].get('energyDerivation',{}).get('volumes',{}).get(owner)
        state=replay(journal,energy.fundamental,energy.normalize)[-1] if journal else {}
        if not state.get('sinFuenteVolumetrica'):
            reject('reaction_heat_double_counted','Record no_volume_source: the formation-referenced enthalpy already carries the reaction heat, '
                   'so a volumetric source equal to it would count it twice.','motores.energyDerivation.volumes.'+owner)

    def temperature_box(self):
        """The declared validity interval of the closure temperature (Model domain premises)."""
        located='volumenes.'+self.owner+'.termodinamica'
        lower,upper=[],[]
        for premise in self.system.graph.domains.values():
            if premise.quantity!=self.closure.T or premise.domain!='interval':
                continue
            scale=premise.scale if premise.explicit_units else sp.S.One
            lower.append(si_magnitude(premise.allowed.start*scale));upper.append(si_magnitude(premise.allowed.end*scale))
        if not lower:
            reject('reaction_temperature_box_missing','Declare the validity interval of the closure temperature (declare_domain, interval) '
                   'so that the coupled extent Jacobian is certified over it and checked at runtime.',located)
        lo,hi=max(lower),min(upper)
        if not (lo.is_number and hi.is_number and 0<lo<hi):
            reject('reaction_temperature_box_missing','The declared closure temperature interval must be finite, positive and nonempty.',located)
        from fractions import Fraction
        return [outward(Fraction(str(lo)),False),outward(Fraction(str(hi)),True)]

    def _potential_closures(self, system, visited, mu, amounts, located):
        """Recorded constitutive mu_i rows in the ancestry, checked against the executed provider.

        The provider executes mu_i = mu_i0(T) + R T ln(n_i P/(n_t P0)). A
        recorded row is admitted only if, with its data substituted, it is that
        function of (n, P) plus one undefined standard-potential function of
        time, with the provider's R and P0. No species or case branches.
        Since F5 item 5 the standard-potential function may instead be a
        function of the region temperature with a deduced Model relation
        (_deduced_standard), proved identical to the provider's mu_i0(T).
        """
        closures={}
        pressure=system._quantity(self.declaration['pressureId'])
        x=[sp.Symbol('amount_'+str(i),positive=True) for i in range(len(amounts))];p=sp.Symbol('pressure',positive=True)
        local={**{a:s for a,s in zip(amounts,x)},**self.T_local,pressure:p}
        data={q:system.parameter_values[s] for q,s in system.parameter_symbols.items() if q!=pressure}
        R=sp.Rational(str(chemistry.R));P0=sp.Rational(str(chemistry.P0));T=self.temperature
        for key in sorted(visited):
            node=system.graph.nodes[key]
            if node.rule!='declared_relation' or node.equation.lhs not in mu:
                continue
            if node.family!='thermodynamics' or node.kind!='constitutive':
                reject('reaction_chemical_potential_not_constitutive','A chemical potential enters the affinity only through a thermodynamic constitutive relation.',key)
            i=mu.index(node.equation.lhs)
            if i in closures:
                reject('reaction_chemical_potential_ambiguous','Record one chemical-potential relation per species.',key)
            value=si_magnitude(node.equation.rhs.xreplace(local)).xreplace(data)
            if self.activity is not None:
                closures[i]=key;self._liquid_closure(system,key,value,i,x,p,mu,amounts)
                continue
            # Pressure derivative R T/P names the gas constant of the relation.
            scale=sp.simplify(sp.diff(value,p)*p/T)
            if scale.is_number and sp.simplify(scale-R)!=0:
                reject('reaction_gas_constant_mismatch','The chemical-potential relation must use the provider gas constant 8.314462618 J/(mol K).',key)
            standard=sp.expand_log(value-R*T*sp.log(x[i]*p/(sum(x)*P0)),force=True)
            functions=[f for f in standard.atoms(sp.core.function.AppliedUndef)]
            deduced=(self._deduced_standard(system,key,i,functions[0],local,data)
                     if len(functions)==1 and functions[0].args!=(system.time,) else None)
            if (any(sp.simplify(sp.diff(standard,v))!=0 for v in [*x,p]) or len(functions)!=1
                    or functions[0].args!=(system.time,) and deduced is None
                    or any(f in functions for f in [*mu,*amounts,*system.states,*system.algebraic_quantities])
                    or any(k!=key and f==functions[0] for k,f in self.standard_functions.items())
                    or sp.simplify(sp.diff(standard,functions[0])-1)!=0):
                reject('reaction_chemical_potential_provider_mismatch',
                       'The recorded relation is not the ideal_gas provider form mu_i0(T) + R T log(n_i P/(n P0)) selected by the declaration.',key)
            # Constant in (n, P) by the derivative checks: evaluate it anywhere.
            # Divided by T: with a coupled region T is the positive closure placeholder.
            offset=sp.N(sp.expand(standard.subs(functions[0],0).subs({**{v:1 for v in x},p:P0})/T),30)
            if not offset.is_number or abs(offset)>1e-12*R:
                reject('reaction_standard_pressure_mismatch','The recorded standard pressure must equal the provider ideal_gas_P0 reference, 1e5 Pa.',key)
            closures[i]=key;self.standard_functions[key]=functions[0]
        return closures

    def _deduced_standard(self, system, key, i, function, local, data):
        """F5 item 5: a standard potential g_i(T...) defined by a deduced Model relation.

        The relation must be the output of recorded operations (not a declared
        relation) whose left side is exactly the function in the chemical-potential
        row. With its data substituted it must be, as a function of the region
        temperature T, identical to the executed provider standard potential
            mu_i0(T) = Hf_i + R sum_k a_k (T^(k+1) - T0^(k+1))/(k+1)
                       - T (S0_i + R (a_0 ln(T/T0) + sum_(k>=1) a_k (T^k - T0^k)/k)),
        compared coefficient by coefficient on {T^k, T ln T} (relative 1e-12), plus a
        provider evaluation at the middle of its cp range. Returns the relation key,
        or None when no deduced relation names the function (the caller then rejects
        it as a provider mismatch)."""
        from core.mezclas_datos import T0
        located='motores.equilibriumReactions.volumes.'+self.owner
        temperature=system._quantity(self.declaration['temperatureId'])
        candidates={}
        for k,node in system.graph.nodes.items():
            if not isinstance(node.equation,sp.Equality):
                continue    # domain premises (Contains) and other non-equation nodes
            lhs=node.equation.lhs
            if not isinstance(lhs,sp.core.function.AppliedUndef) or lhs.func!=function.func:
                continue
            if si_magnitude(lhs.xreplace(local)).xreplace(data)!=function:
                continue
            if node.rule=='declared_relation':
                reject('reaction_standard_potential_not_deduced','A standard potential of the region temperature must be deduced from cp by '
                       'recorded operations (differentiate, integrate, substitute), not declared as a final formula.',k)
            candidates[sp.srepr(node.equation.rhs)]=k
        if not candidates:
            return None
        if len(candidates)>1:
            reject('reaction_chemical_potential_ambiguous','Two deduced relations define the same standard potential.',sorted(candidates.values())[0])
        deduced=candidates.popitem()[1]
        provider=self.provider
        if isinstance(provider,chemistry.IdealGasPhase):
            species=provider.especies[i]
        elif isinstance(provider,chemistry.PackagePhase) and provider.tipo=='vapor':
            species=provider.sistema.esp[i]
        else:
            reject('PROVIDER_UNSUPPORTED','A deduced ideal-gas standard potential is admitted for an ideal-gas phase only; '
                   'the pure-liquid standard potential (pure_liquid_TP) is not deduced from cp.',located)
        Ts=sp.Symbol('standard_temperature',positive=True)
        exact=lambda v:sp.Rational(float(v))
        R=exact(chemistry.R);T0_=exact(T0);a=[exact(v) for v in species.cp]
        executed=(exact(provider.Hf[i])-Ts*exact(provider.S0[i])
                  +R*sum(c*(Ts**(k+1)-T0_**(k+1))/(k+1) for k,c in enumerate(a))
                  -Ts*R*(a[0]*(sp.log(Ts)-sp.log(T0_))+sum(c*(Ts**k-T0_**k)/k for k,c in enumerate(a) if k)))
        rhs=system.graph.nodes[deduced].equation.rhs.xreplace({temperature:Ts})
        recorded=si_magnitude(rhs).xreplace({q:v for q,v in data.items() if q!=temperature})
        L=sp.Symbol('log_standard_temperature')
        def coefficients(expression):
            expression=sp.expand(sp.expand_log(sp.expand(expression),force=True)).xreplace({sp.log(Ts):L})
            if expression.free_symbols-{Ts,L}:
                return None
            try:
                return {m:complex(c) for m,c in zip(sp.Poly(expression,Ts,L).monoms(),sp.Poly(expression,Ts,L).coeffs())}
            except (sp.PolynomialError,TypeError):
                return None
        left,right=coefficients(recorded),coefficients(executed)
        message=('The deduced standard potential of species '+str(i+1)+' is not the executed provider mu_i0(T) of the '+self._provider_text()+
                 ' (published cp coefficients, formation Hf and S0 at T0 = 298.15 K and P0)')
        if left is None or right is None:
            reject('reaction_standard_potential_mismatch',message+': it is not a function of T alone of the cp-integral form.',deduced)
        for monomial in set(left)|set(right):
            u,v=left.get(monomial,0),right.get(monomial,0)
            if abs(u-v)>1e-12*max(abs(v),1e-3):
                reject('reaction_standard_potential_mismatch',message+'; coefficient of '+str(monomial)+': '+repr(u)+' recorded, '+repr(v)+' executed.',deduced)
        middle=(provider.T_range[0]+provider.T_range[1])/2 if hasattr(provider,'T_range') else float(T0)
        value=float(recorded.subs(Ts,middle))
        reference=float(provider.mu_standard(middle,float(chemistry.P0))[i])
        if abs(value-reference)>1e-9*max(abs(reference),1.):
            reject('reaction_standard_potential_mismatch',message+'; at '+repr(middle)+' K: '+repr(value)+' recorded, '+repr(reference)+' executed.',deduced)
        # The deduction chain lives on the reduced temperature (tau = T/Tref) and
        # its constant data; its rows are neither rates nor closures of the
        # integrated system. Admitted only as recorded operations, they are
        # certified by the coefficient identity above and, like the virtual
        # Gibbs chain, are not lowered as additional equations.
        allowed=('declare_relation','differentiate','integrate','isolate','substitute','expand','factor','multiply','divide')
        chain=set()
        def visit(k):
            if k in chain:return
            chain.add(k)
            for parent in system.graph.nodes[k].inputs:visit(parent)
        visit(deduced)
        operations={k:system.replayed.definition['operations'][int(k.split('.')[1])-1] for k in chain if k.startswith('operation.')}
        for k,operation in operations.items():
            if operation['kind'] not in allowed:
                reject('reaction_standard_potential_not_deduced','The standard-potential deduction may use only recorded relations, '
                       'differentiation, integration, isolation, substitution and algebraic normalization.',k)
        # Review repair (16 November 2026): coefficient identity alone admits a
        # closed-form h(T), s(T) declared directly. The chain must integrate
        # the enthalpy and entropy rates, those rates must descend from a
        # recorded constitutive cp relation, and no other declared relation of
        # the reduced temperature may be a closed form.
        free=lambda e:not e.atoms(sp.core.function.AppliedUndef) and not e.atoms(sp.Derivative)
        def of_coordinate(e):
            return (isinstance(e,sp.core.function.AppliedUndef) and not e.has(system.time)
                    and any(arg.free_symbols for arg in e.args))
        # cp is the function defined as a temperature derivative (cp = dh/dT) and
        # given by a constitutive closed form (the published polynomial).
        derivative_defined={system.graph.nodes[k].equation.lhs.func for k,operation in operations.items()
                            if operation['kind']=='declare_relation' and operation.get('relationKind')=='definition'
                            and of_coordinate(system.graph.nodes[k].equation.lhs)
                            and system.graph.nodes[k].equation.rhs.atoms(sp.Derivative)}
        capacities={k for k,operation in operations.items()
                    if operation['kind']=='declare_relation' and operation.get('relationKind')=='constitutive'
                    and of_coordinate(system.graph.nodes[k].equation.lhs) and free(system.graph.nodes[k].equation.rhs)
                    and system.graph.nodes[k].equation.lhs.func in derivative_defined}
        integrated=set()
        for k,operation in operations.items():
            if operation['kind']!='integrate':
                continue
            ancestors=set()
            def climb(key):
                if key in ancestors:return
                ancestors.add(key)
                for parent in system.graph.nodes[key].inputs:climb(parent)
            for parent in system.graph.nodes[k].inputs:climb(parent)
            sources=[system.graph.nodes[p].equation for p in system.graph.nodes[k].inputs
                     if isinstance(system.graph.nodes[p].equation,sp.Equality)]
            if not ancestors&capacities or not sources or not isinstance(sources[0].lhs,sp.Derivative):
                reject('reaction_standard_potential_not_deduced','Every integration in the standard-potential deduction must integrate a '
                       'rate (dh/dT or ds/dT) derived from the recorded constitutive cp relation.',k)
            integrated.add(sources[0].lhs.expr)
        if len(integrated)<2:
            reject('reaction_standard_potential_not_deduced','Deduce the standard potential from cp: integrate the recorded enthalpy and '
                   'entropy rates (dh/dT = cp, ds/dT = cp/T) with the reference state, instead of declaring h(T) or s(T).',deduced)
        for k,operation in operations.items():
            equation=system.graph.nodes[k].equation
            if (operation['kind']=='declare_relation' and k not in capacities and isinstance(equation,sp.Equality)
                    and of_coordinate(equation.lhs) and free(equation.rhs)):
                reject('reaction_standard_potential_not_deduced','A closed-form relation of the temperature other than the recorded cp '
                       'polynomial is declared in the standard-potential deduction; h(T), s(T) and g(T) must come from integration.',k)
        self.virtual_rows.update(operations)
        self.deduced_standard[i]=deduced
        return deduced

    def _provider(self, system, entry):
        """The executed provider named by the declaration, and its activity form.

        ideal_gas: IdealGasPhase, vapor, ideal_gas_P0, gas anchor (F5-C1, unchanged).
        package:   the declared package's single liquid phase, pure_liquid_TP. The
        package's liquid model fixes the functional form the recorded mu_i must
        have: 'activity' (UNIFAC: one activity coefficient per species) or
        'ideal' (ideal solution, no activity coefficient). Other liquid models
        (NRTL) are not admitted. Returns (provider, None | 'activity' | 'ideal').
        """
        located='motores.equilibriumReactions.volumes.'+self.owner
        if entry['provider']=='ideal_gas':
            if 'packageId' in entry:
                reject('reaction_package_unexpected','The ideal_gas provider executes no package; remove packageId.',located+'.packageId')
            if (entry['phaseId'],entry['standardState'],entry['anchor'])!=('vapor','ideal_gas_P0','gas'):
                reject('STANDARD_STATE_MISMATCH','Ideal gas requires vapor, gas formation anchor and ideal_gas_P0.', located)
            try:return chemistry.IdealGasPhase(entry['species']),None
            except chemistry.ChemicalEquilibriumError as error:
                reject(error.code,str(error),located+'.species')
        if self.eos:
            if entry['standardState']!='ideal_gas_P0' or entry['anchor']!='gas':
                reject('STANDARD_STATE_MISMATCH','A phase of an equation-of-state package, vapour or liquid, uses the ideal_gas_P0 standard state and the gas formation anchor.',located)
            from core.termodinamica import derived_bridge as bridge
            from core.termodinamica.eos_closure import EOSPhase
            if list(entry['species'])!=list(self.closure.species):
                reject('reaction_coordinate_mismatch','The reaction species must be the species of the region package, in the same order.',located+'.species')
            try:return EOSPhase(bridge._system(self.closure.package,entry['species']),entry['phaseId'],anchor='gas'),None
            except chemistry.ChemicalEquilibriumError as error:
                reject(error.code,str(error),located+'.species')
        vapour=(entry['phaseId'],entry['standardState'])==('vapor','ideal_gas_P0') and self.closure is not None
        if (entry['phaseId'],entry['standardState'])!=('liquido','pure_liquid_TP') and not vapour:
            reject('STANDARD_STATE_MISMATCH','A package reaction region is one liquid phase with the pure_liquid_TP standard state, '
                   'or (with its own package caloric closure) one vapour phase with the ideal_gas_P0 standard state.', located)
        if 'packageId' not in entry:
            reject('reaction_package_missing','Name the thermodynamic package whose phase executes the reaction potentials.',located+'.packageId')
        from core import catalogo, mezclas, unifac
        from core.termodinamica.derived_bridge import PACKAGE_ALIASES
        package=next(p for p in system.model['termodinamica']['paquetes'] if p['id']==entry['packageId'])
        if package.get('datosPuros'):
            reject('PROVIDER_UNSUPPORTED','Reaction bounds enclose the published package data only; pure-data substitutions are not admitted.',located+'.packageId')
        name=PACKAGE_ALIASES.get(package['modelo']['id'],package['modelo']['id'])
        if name not in mezclas.PAQUETES:
            reject('PROVIDER_UNSUPPORTED','Unknown thermodynamic package '+repr(package['modelo']['id'])+'.',located+'.packageId')
        if vapour:
            # The package vapour is the ideal-gas mixture of the package pure data
            # (Poling cp, formation reference of the anchor): the recorded mu_i has
            # the ideal-gas form, as for the ideal_gas provider.
            try:
                sistema=mezclas.Sistema(name,entry['species'])
                return chemistry.PackagePhase(sistema,'vapor',anchor=entry['anchor']),None
            except mezclas.FaltaParametro as error:
                reject('PROVIDER_UNSUPPORTED','The package cannot represent the declared species: '+str(error),located+'.packageId')
            except chemistry.ChemicalEquilibriumError as error:
                reject(error.code,str(error),located+('.anchor' if error.code=='LIQUID_ANCHOR_REQUIRED' else '.species'))
        # The package description names its liquid model, hence the form the
        # recorded mu_i must have; only enclosed models are admitted.
        model=mezclas.PAQUETES[name].liquido
        activity='activity' if model.startswith('unifac_') else 'ideal' if model=='ideal' else None
        if activity is None:
            reject('PROVIDER_UNSUPPORTED','The liquid model '+repr(model)+' of package '+repr(package['modelo']['id'])+
                   ' has no certified reaction bounds (UNIFAC and the ideal solution have; NRTL is not extended).',located+'.packageId')
        # The catalog's liquid-only rule (not a species branch): such species
        # exist only in a liquid-only system, whose formation anchor is liquid.
        liquid_only=any(c in catalogo.REGISTRO_SOLO_LIQUIDO for c in entry['species'])
        try:
            sistema=mezclas.Sistema(name,entry['species'],solo_liquido=liquid_only)
        except mezclas.FaltaParametro as error:
            reject('PROVIDER_UNSUPPORTED','The package cannot represent the declared species: '+str(error),located+'.packageId')
        if not isinstance(sistema.liq,unifac.LiquidoUNIFAC if activity=='activity' else mezclas.LiquidoIdeal):
            reject('PROVIDER_UNSUPPORTED','The executed liquid '+type(sistema.liq).__name__+' is not the declared '+repr(model)+' model.',located+'.packageId')
        try:
            return chemistry.PackagePhase(sistema,'liquido',anchor=entry['anchor']),activity
        except chemistry.ChemicalEquilibriumError as error:
            reject(error.code,str(error),located+('.anchor' if error.code=='LIQUID_ANCHOR_REQUIRED' else '.species'))

    def _provider_text(self):
        if self.eos:
            return ('package '+self.declaration['packageId']+' '+('vapour' if self.provider.tipo=='vapor' else 'liquid')+' ('+self.provider.sistema.paquete.id
                    +', Peng-Robinson equation of state, ideal-gas standard state, formation anchor '+self.provider.anchor+')')
        if self.activity is None and isinstance(self.provider,chemistry.PackagePhase):
            return ('package '+self.declaration['packageId']+' vapour ('+self.provider.sistema.paquete.id+', ideal gas, formation anchor '
                    +self.provider.anchor+')')
        if self.activity is None:
            return 'ideal_gas provider'
        return ('package '+self.declaration['packageId']+' liquid ('+self.provider.sistema.paquete.id+', '
                +('activity model '+type(self.provider.sistema.liq).__name__ if self.activity=='activity' else 'ideal solution')
                +', formation anchor '+self.provider.anchor+')')

    def _form_text(self):
        if self.eos:
            return 'mu_i = mu_i0(T) + R T log(n_i R T/(V P0)) + dA_res/dn_i'
        if self.activity is None:
            return 'mu_i = mu_i0(T) + R T log(n_i P/(n P0))'
        return 'mu_i = mu_i*(T,P) + R T log(n_i/n'+(' gamma_i)' if self.activity=='activity' else ')')

    def _liquid_closure(self, system, key, value, i, x, p, mu, amounts):
        """Match a recorded liquid mu_i to the executed package phase.

        The provider executes mu_i = mu_i*(T,P) + R T ln(x_i gamma_i) with the
        package's pure-liquid standard potential and, for an activity model,
        its activity coefficient. With x_i = n_i/sum_k n_k, the recorded right
        side minus R T log(x_i) must be exactly one standard-potential function
        of time plus, for an activity model, R T log of one activity-coefficient
        function of time, both unused elsewhere; nothing may depend on the
        amounts or on pressure otherwise, and no constant offset may remain.
        """
        R=sp.Rational(str(chemistry.R));T=self.temperature
        # d value/d x_i = R T (1/x_i - 1/n) names the relation's gas constant.
        scale=sp.simplify(sp.diff(value,x[i])/(T*(1/x[i]-1/sum(x))))
        if scale.is_number and sp.simplify(scale-R)!=0:
            reject('reaction_gas_constant_mismatch','The chemical-potential relation must use the provider gas constant 8.314462618 J/(mol K).',key)
        rest=sp.expand_log(value-R*T*sp.log(x[i]/sum(x)),force=True)
        functions=list(rest.atoms(sp.core.function.AppliedUndef))
        forbidden=[*mu,*amounts,*system.states,*system.algebraic_quantities]
        used={f for k,fs in self.standard_functions.items() if k!=key for f in fs}
        mismatch=lambda: reject('reaction_chemical_potential_provider_mismatch',
            'The recorded relation is not the '+self._form_text()+' form executed by the declared package liquid '
            '(pure_liquid_TP standard potential'+(' and activity coefficient' if self.activity=='activity' else '')+').',key)
        if any(f.args!=(system.time,) or f in forbidden or f in used for f in functions):
            mismatch()
        standard=[f for f in functions if sp.simplify(sp.diff(rest,f)-1)==0]
        gamma=[f for f in functions if f not in standard and sp.simplify(sp.diff(rest,f)*f-R*T)==0]
        if len(standard)!=1 or len(gamma)!=(1 if self.activity=='activity' else 0) or len(functions)!=1+len(gamma):
            mismatch()
        remainder=sp.expand_log(rest-standard[0]-sum((R*T*sp.log(g) for g in gamma),sp.S.Zero),force=True)
        if sp.simplify(remainder)!=0:
            mismatch()
        self.standard_functions[key]=(standard[0],*gamma)

    def virtual_condition(self, predicate):
        """Discharged Model premises on an eliminated virtual coordinate, or
        the log-argument premise of a matched liquid potential relation."""
        if self.eos and self.phase.positive_at_volume(predicate):
            return next(iter(self.phase.rows))
        provider_source=self._provider_premise(predicate) or self._second_law_premise(predicate)
        if provider_source is not None:
            return provider_source
        if not isinstance(predicate,(sp.Unequality,sp.Contains)):
            return None
        value=(si_magnitude(self.system._expand(predicate.lhs-predicate.rhs)).subs(self.system.parameter_values).xreplace(self.T_local)
               if isinstance(predicate,sp.Unequality) else None)
        for key,premise in self.system.graph.domains.items():
            condition=premise.expression
            if premise.domain!='nonzero' or not isinstance(premise.quantity,sp.Symbol):
                continue
            symbols=condition.free_symbols
            if len(symbols)!=1:
                continue
            symbol=next(iter(symbols))
            if any(e.has(symbol) for e in [*self.amounts,*self.references,*self.forcing]):
                continue
            if not any(self.system.graph.nodes[k].equation.has(symbol) for k in self.virtual_rows):
                continue
            if predicate==condition:
                return key
            if value is None:
                continue
            ratio=sp.cancel(value/symbol)
            # Coupled region: the normalization R T keeps the closure temperature,
            # which is positive wherever the closure executes (package T range).
            if ratio.free_symbols<={self.temperature} and ratio.is_nonzero:
                return key
        return None

    def _provider_premise(self, predicate):
        """x_i gamma_i > 0 from substituting a matched liquid mu_i relation.

        The activity coefficient is a provider function with no numerical
        lowering of its own, so the premise cannot become a margin. It holds
        wherever the provider executes: every state evaluation refuses a
        nonpositive amount (reaction_domain), the certified extent box has
        strictly positive amount bounds, and the package evaluates gamma_i as
        exp(ln gamma_i). Admitted only when the premise is exactly a product of
        positive constants, matched activity coefficients, rational multiples of
        species amounts and of their total; anything else stays an ordinary margin. Returns the
        relation row that introduced the coefficient, or None.
        """
        if self.activity!='activity' or not isinstance(predicate,(sp.StrictGreaterThan,sp.StrictLessThan)):
            return None
        gammas={fs[1]:key for key,fs in self.standard_functions.items() if isinstance(fs,tuple) and len(fs)==2}
        system=self.system
        value=si_magnitude(system._expand(predicate.lhs-predicate.rhs)).subs(system.parameter_values)
        if isinstance(predicate,sp.StrictLessThan):
            value=-value
        present=[g for g in value.atoms(sp.core.function.AppliedUndef) if g in gammas]
        if len(present)!=1:
            return None
        total=sum(self.amounts,sp.S.Zero)
        sign=1
        numerator,denominator=sp.fraction(sp.together(value))
        for side in (numerator,denominator):
            for factor in sp.Mul.make_args(side):
                base,exponent=factor.as_base_exp()
                if not exponent.is_Integer:
                    return None
                if base.is_number:
                    if not base.is_real or base==0:
                        return None
                    sign*=1 if base>0 or exponent%2==0 else -1
                    continue
                if base in gammas:
                    continue
                # `together` clears the denominators of rational data: 10 xi + 1 is
                # 10 (xi + 1/10), an exact rational multiple of an amount.
                match=[r for r in (sp.cancel(base/a) for a in [*self.amounts,total] if a!=0) if r.is_Rational and r!=0]
                if not match:
                    return None
                sign*=1 if match[0]>0 or exponent%2==0 else -1
        return gammas[present[0]] if sign>0 else None

    def state(self,args):
        """The reaction state at the arguments. Newton, its guards and its certificate read the same point several times."""
        key=tuple(map(float,args))
        if key not in self.evaluated_states:
            state=self._evaluate_state(args)
            if len(self.evaluated_states)>=16:
                self.evaluated_states.pop(next(iter(self.evaluated_states)))
            self.evaluated_states[key]=state
        return self.evaluated_states[key]

    def _evaluate_state(self,args):
        n=self.n_function(*args)
        closure=None
        if self.closure is None:
            T=float(self.temperature)
        else:
            if not np.all(np.asarray(n,dtype=float)>0):
                raise NonlinearError('reaction_domain','An amount is zero or negative: ln a_i is not finite; nothing is clipped.')
            closure=self._closure_state(args,n)
            T=float(closure['T'])
        P=float(closure['P'] if self.rigid else self.pressure)
        if self.eos:
            state=helmholtz.state_at_volume(self.provider,self.nu_values,T,self.mechanical,n)
        else:state=chemistry.evaluate_reactions(self.provider,self.nu_values,T=T,P=P,n=n,phase_id=self.declaration['phaseId'],standard_state=self.declaration['standardState'])
        if not state['valid']:
            raise NonlinearError('reaction_domain',state['validity']['message'])
        if closure is not None:
            state['closure']=closure
        return state

    def _closure_state(self,args,n):
        """T(H, P, n(xi)), or T(U, V, n(xi)) and P, of the region's package closure; a failure at a trial point is
        an inadmissible evaluation for the shared Newton (ValueError), never clipped."""
        from core.solvers import Detencion
        try:
            return self.closure.temperature_at(n,float(self.energy_function(*args)),self.mechanical,self.stage)
        except (Detencion,LoweringError) as error:
            raise ValueError('Package closure of '+self.owner+': '+str(error)) from error

    def _closure_row(self,args):
        from core.solvers import Detencion
        n=self.n_function(*args)
        try:
            return self.closure.outputs_at(n,float(self.energy_function(*args)),self.mechanical,self.stage)
        except (Detencion,LoweringError) as error:
            raise ValueError('Package closure of '+self.owner+': '+str(error)) from error

    def set_conditions(self,margins):
        self._conserved_coordinates()
        if self.closure is None:
            return super().set_conditions(margins)
        # Margins may use closure outputs (T, V, ...), evaluated at n(xi).
        self.condition_arguments=[*self.arguments,*self.closure.outputs]
        self.conditions=[]
        self.autonomous=self.autonomous and not any(self._timed(si_magnitude(expr)) for expr,*_ in margins)
        for expr,strict,key,label in margins:
            value=si_magnitude(expr).subs(self.system.parameter_values)
            self._validate_condition(value)
            self.conditions.append((lambdify_checked(self.condition_arguments,value,modules='math'),strict,key,label))

    def _timed(self,expression):
        """Whether the time enters an expression by itself, not through a state, an extent or a closure output."""
        return expression.replace(lambda e:isinstance(e,sp.core.function.AppliedUndef),lambda e:sp.S.One).has(self.system.time)

    def _validate_condition(self,expression):
        if expression in self.condition_arguments or expression.is_Number:
            return
        if expression.is_Add or expression.is_Mul or expression.is_Pow and expression.exp.is_Integer:
            for arg in (expression.args if not expression.is_Pow else (expression.base,)):
                self._validate_condition(arg)
            return
        raise NonlinearError('nonlinear_unsupported_expression','Only bound arithmetic with integer powers and guarded division is admitted: '+str(expression))

    def _coupled_solve(self,t,state,stage):
        from core.solvers.nonlinear import solve
        args=[float(t),*map(float,state[:len(self.system.states)])]
        # Margins of the recorded closure-temperature interval: the extent proof
        # covers the extent box times that interval, and only this runtime
        # check keeps T inside it (B3 part 2 review R2).
        # Without explicit time the block is a function of the state: a region at rest asks for one solution at every step.
        kept=(tuple(args[1:]),tuple(map(float,self.seed)),stage=='runtime') if self.autonomous else None
        if kept in self.solutions:
            z,detail=self.solutions[kept]
            self.calls+=1
            self.last={**detail,**self.location(t,stage)}
            return z.copy(),detail['residualNorm']
        interval_keys={key for key,premise in self.system.graph.domains.items()
                       if premise.quantity==self.closure.T and premise.domain=='interval'}
        excluded=[]
        def admissible(z):
            if not self.conditions:
                return True
            try:
                outputs=self._closure_row([*args,*z])
            except (ValueError,NonlinearError):
                return False
            for function,strict,key,_ in self.conditions:
                value=float(function(*args,*z,*outputs))
                if not math.isfinite(value) or value<0 or strict and value==0:
                    if key in interval_keys:
                        excluded.append(float(outputs[0]))
                    return False
            return True
        try:
            z,detail=solve(lambda z:self.residual(*args,*z),
                           lambda z:np.array(self.jacobian(*args,*z)).reshape(len(z),len(z)),
                           self.seed,self.bounds,self.scales,self.residual_scales,
                           residual_tolerance=self.config['residualTolerance'],step_tolerance=self.config['stepTolerance'],
                           max_iterations=self.config['maxIterations'],max_backtracks=self.config['maxBacktracks'],
                           admissible=admissible)
        except NonlinearError as error:
            if excluded and error.code in ('nonlinear_invalid_seed','nonlinear_domain'):
                box=self.temperature_box()
                error=NonlinearError('reaction_temperature_out_of_interval',
                    'The closure temperature of '+self.owner+' left its recorded validity interval ['+repr(box[0])+', '+repr(box[1])+
                    '] K (last trial T = '+repr(excluded[-1])+' K). The index-one proof covers the extent box times that interval '
                    'only; widen the recorded interval (declare_domain on the closure temperature) if the state is physical.',
                    **{k:v for k,v in error.diagnostic.items() if k not in ('code','message','terminationReason')})
                error.diagnostic.update(self.location(t,stage))
                error.diagnostic.update(path='volumenes.'+self.owner+'.termodinamica',temperatureInterval=box,temperature=excluded[-1])
            else:
                if stage!='initialization' and error.code=='nonlinear_invalid_seed':
                    error=NonlinearError('nonlinear_domain','The current state is outside the admitted nonlinear domain.',
                                         **{k:v for k,v in error.diagnostic.items() if k not in ('code','message','terminationReason')})
                if error.code=='nonlinear_domain':
                    box='; '.join(system_id+' in ['+repr(float(lo))+', '+repr(float(hi))+'] mol' for system_id,(lo,hi) in zip(self.declaration['extentIds'],self.bounds))
                    error=NonlinearError(error.code,'The equilibrium of '+self.owner+' was not reached inside the declared extent box: '+box+'. '
                        +('The feed may react to an extent outside it; ' if stage=='initialization' else 'The state may have left it; ')
                        +'review the box and the initial energy or feed temperature. Solver: '+str(error),
                        **{k:v for k,v in error.diagnostic.items() if k not in ('code','message','terminationReason')})
                error.diagnostic.update(self.location(t,stage))
            error.diagnostics=[error.diagnostic]
            raise error
        self.calls+=1
        self.last={**detail,**self.location(t,stage)}
        if kept is not None:
            if len(self.solutions)>=16:self.solutions.pop(next(iter(self.solutions)))
            self.solutions[kept]=(np.array(z,dtype=float),detail)
        return z,detail['residualNorm']

    def certify_index(self,bounds):
        try:
            reference=[tuple(outward(v,i==1) for i,v in enumerate(interval(e,bounds))) for e in self.references]
        except ValueError as error:
            reject('reaction_reference_not_certified',str(error),'motores.equilibriumReactions.volumes.'+self.owner+'.referenceIds')
        thermal=self.closure is not None
        temperature=self.temperature_box() if thermal else [float(self.temperature)]*2
        try:
            if self.eos:proof=certify_at_volume(self.provider,self.nu.tolist(),reference,[bounds[q] for q in self.unknowns],
                temperature,[self.mechanical]*2,phase_id=self.declaration['phaseId'])
            else:proof=certify_extent(self.provider,self.nu.tolist(),reference,[bounds[q] for q in self.unknowns],
                temperature,None if self.rigid else [float(self.pressure)]*2,phase_id=self.declaration['phaseId'],
                standard_state=self.declaration['standardState'],thermal=thermal,volume=[self.mechanical]*2 if self.rigid else None)
        except LoweringError as error:
            for diagnostic in error.diagnostics:
                suffix=diagnostic.get('path','equilibriumReactions').removeprefix('equilibriumReactions').lstrip('.')
                diagnostic['path']='motores.equilibriumReactions.volumes.'+self.owner+('.'+suffix if suffix else '')
            raise
        self.extent_proof=proof
        return {'index':1,'determinant':'det((dg/dn|_{T,V}) N + R T^2 (dg/dT|_V)(dg/dT|_V)^T / C_v)' if self.rigid else
                    'det((dg/dn) N + R T^2 (dg/dT)(dg/dT)^T / C_p)' if thermal else 'det((dg/dn) N)',
                **({'temperatureBox':proof['temperatureBox'],'heatCapacityBounds':proof['heatCapacityBounds']} if thermal else {}),
                **({'pressureBox':proof['pressureBox']} if self.rigid else {}),
                'determinantBounds':[str(v) for v in proof['determinantBounds']],
                'proof':proof['method']+' Chemical-potential relations: '+str([self.potential_rows[i] for i in sorted(self.potential_rows)])
                    +(' with standard potentials deduced from cp in '+str([self.deduced_standard[i] for i in sorted(self.deduced_standard)])
                      +' (coefficient-identical to the provider mu_i0(T))' if self.deduced_standard else '')
                    +' executed by the '+self._provider_text()+'. Provider fingerprints: '+str(proof['provider']['fingerprints'])+' '+self.caloric_limitation}

    def is_consequence(self,expression):
        return sp.simplify(si_magnitude(expression).subs(self.system.parameter_values))==0

    def evaluate(self,t,state,stage='runtime'):
        self.stage=stage
        if self.closure is None:
            z,residual=super().evaluate(t,state,stage)
        else:
            z,residual=self._coupled_solve(t,state,stage)
        args=[float(t),*map(float,state[:len(self.system.states)]),*z]
        evaluated=self.state(args)
        reference=np.asarray(self.ref_function(*args),dtype=float)
        # The certificate depends on the state alone; at rest every step asks for the same one, with its phase-stability test.
        key=(evaluated['T'],evaluated['P'],tuple(evaluated['n']),tuple(reference)) if self.eos else None
        certificate=self.certificates.get(key) if key else None
        if certificate is None:
            certificate=chemistry.certify_reactions(evaluated,n0=reference,A=chemistry.element_matrix(self.provider.cas)[0])
            if key:
                if len(self.certificates)>=16:self.certificates.pop(next(iter(self.certificates)))
                self.certificates[key]=certificate
        if certificate.get('certified') is not True:
            raise NonlinearError('reaction_not_certified','The recomputed reaction/conservation certificate failed.',**self.location(t,stage))
        self.last_certificate=certificate
        return z,residual
