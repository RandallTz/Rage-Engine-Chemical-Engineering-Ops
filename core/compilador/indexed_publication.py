"""Publish connected samples without substituting independent stage solutions."""
import numpy as np
import sympy as sp
from core.compilador.derived_graph import lambdify_numeric

from core.resultados import conjunto, eje, evento, serie, leer_resultados
from core.solvers import integrar
from core.solvers.nonlinear import NonlinearError
from .derived import premise_stop
from .indexed_network import discharge, port_of, shaft_port, _failure
from .indexed_display import Namer, stage_display, port_display


def dynamic_result(system):
    study = system.model['estudio']
    trajectory = integrar(system, system.initial(), system.tf, rtol=study['rtol'],
        atol=system.atol, max_step=system.tf/(study['muestras']-1), metodo=system.method)
    times, samples = trajectory.sample(float(t) for t in np.linspace(0., system.tf, study['muestras']) if t <= trajectory.t_fin)
    events = []
    stop = premise_stop(trajectory)
    owners = {closure.owner:f'{system.expansion["indexSetId"]}.stage.{j+1}'
              for j, stage in enumerate(system.stages) for closure in stage.closures}
    for code, t, before, after, message in trajectory.eventos:
        if code == 'cambio_firma':
            for (owner, previous), (_, current) in zip(before, after):
                for phase in sorted(set(current)-set(previous)):
                    events.append(evento('aparicion_fase','t',t,phase+' appears',owners[owner]))
                for phase in sorted(set(previous)-set(current)):
                    events.append(evento('desaparicion_fase','t',t,phase+' disappears',owners[owner]))
        else:
            events.append(evento(code,'t',t,message,f'{system.expansion["indexSetId"]}.stage.{stop["stage"]}' if stop else None))
    result = _publish(system, times, samples, 'dynamic', events=events, trajectory=trajectory,
        status='parcial' if trajectory.detenida else 'resuelto',
        evidence={'steps':trajectory.pasos,'rejections':trajectory.rechazos,
                  'stop':str(trajectory.detenida) if trajectory.detenida else None})
    if stop:
        result['procedencia'].update(stop=stop, mensaje=str(trajectory.detenida))
    return result


def port_name(port_id, stage):
    """Stage-agnostic name of an exposed boundary port: the author's id without a trailing '.<stage>' that repeats the
    stage the port sits on (feed.2 at stage 2 is 'feed'), so the same boundary quantity of several stages is one group."""
    suffix = '.'+str(stage)
    return port_id[:-len(suffix)] if port_id.endswith(suffix) and len(port_id) > len(suffix) else port_id


def steady_result(system):
    try:
        root, evidence = system.solve()
    except NonlinearError as error:
        failure = _failure(error.code, str(error), getattr(system.dynamic, 'location', 'indexSet'))
        failure.diagnostics = [{'path': failure.diagnostics[0]['path'], **error.diagnostic}]
        raise failure from error
    result = _publish(system.dynamic, [0.], [system.state(root)], 'steady',
                      evidence={'solver':evidence,'balances':system.verifications})
    from .derived_closure import seed_dependence    # the same row the single-model steady route publishes (N5)
    uniqueness = seed_dependence([stage.model for stage in system.dynamic.stages])
    if uniqueness is not None:
        result['verificaciones'].append(uniqueness)
    if evidence.get('stability',{}).get('verdict') in ('unstable','undecided'):
        result['procedencia']['mensaje'] = 'Notice: '+evidence['stability']['message']
    return result


def _publish(system, times, samples, mode, *, events=(), status='resuelto', evidence=None, trajectory=None):
    expansion = system.expansion
    identity = expansion['indexSetId']
    dynamic = mode == 'dynamic'
    axes = [eje('t','Time','tiempo','s',times)] if dynamic else [eje('j','Stage j','parametro','1',range(1,len(system.stages)+1))]
    rows, checks, stages, missing = [], [], [], []
    display, stage_rows, namers = {}, [], []
    samples = np.asarray(samples)
    output_vectors = [system.closure_values(t,y) for t,y in zip(times,samples)]
    def evaluate(j, expression):
        expression = system.connected_expression(j, expression)
        admitted = set(system.variables+system.outputs+[system.time])
        if expression.atoms(sp.core.function.AppliedUndef) or expression.free_symbols-admitted:
            return None
        function = lambdify_numeric([system.time,system.variables,system.outputs],expression,modules='numpy',cse=True)
        with np.errstate(divide='ignore',invalid='ignore'):
            values = [float(function(t,y,c)) for t,y,c in zip(times,samples,output_vectors)]
        return [v if np.isfinite(v) else None for v in values]
    for j, stage in enumerate(system.stages):
        owner = f'{identity}.stage.{j+1}'
        mapping = expansion['stages'][j]['provenance']['identityMap']
        source_quantities = {v:k for k,v in mapping['quantities'].items()}
        source_volumes = {v:k for k,v in mapping['volumes'].items()}
        record = {'index':j+1,'ownerId':owner,'seriesIds':[],'closures':[]}
        namer = Namer(stage.model, mapping)
        namers.append(namer)
        rows_here = []
        stage_rows.append(rows_here)
        local = samples[:,system.offsets[j]:system.offsets[j+1]]
        def add(key, label, unit, values, profile=False):
            key_id = owner+'.'+key
            if values is None:
                values = [None]*len(times)
                missing.append(key_id)
            rows.append(serie(key_id,label,unit,['t'] if dynamic else [], values if dynamic else values[0], propietarioId=owner))
            record['seriesIds'].append(key_id)
            if profile:
                rows_here.append((key_id,label,unit))
            return key_id
        for k,(quantity,qid) in enumerate(zip(stage.states,stage.state_ids)):
            add('state.'+source_quantities[qid],str(quantity),stage._unit(quantity),local[:,k].tolist(),True)
        for selection, expression in stage.reconstructed:
            qid = selection['quantityId']
            add('observable.'+source_quantities[qid],str(stage.quantities[qid]),stage._unit(stage.quantities[qid]),evaluate(j,expression),True)
        for closure in stage.closures:
            publications = [closure.evaluate(t,y,'publication') for t,y in zip(times,local)]
            volume = owner+'.volume.'+source_volumes[closure.owner]
            verification = 'thermodynamics.closure.'+volume
            certificates = [p[1]['certificate'] for p in publications]
            ratio = max(c['residual']/c['scale'] if closure.single else c['ratio'] if c['certified'] else max(2.,c['ratio']) for c in certificates)
            checks.append({'id':verification,'valor':ratio,'tolerancia':1e-9 if closure.single else 1.,
                           'descripcion':'Package closure certificate at connected-network samples.'})
            record['closures'].append({'volumeId':volume,'mode':'single_phase' if closure.single else 'equilibrium','verificationId':verification})
            for k,quantity in enumerate(closure.outputs):
                add('closure.'+source_volumes[closure.owner]+'.'+source_quantities[stage.ids[quantity]],str(quantity),stage._unit(quantity),
                    [float(p[0][k]) for p in publications],True)
            if closure.owner in (stage.model['motores'].get('kineticReactions') or {}).get('volumes',{}):
                from .derived_closure import not_measured, reaction_limit
                diagnostic,detail = reaction_limit(stage,closure,times,local)
                key = 'reactions.equilibrium_limit.'+volume
                # A volume the check does not cover has no row; the result says so instead of being silent (N6).
                if diagnostic is not None:
                    diagnostic['id'] = key
                    checks.append(diagnostic)
                else:
                    checks.append(not_measured(detail,key))
        if dynamic:
            for k,(selection,inventory,_,scale) in enumerate(stage.checks):
                values = evaluate(j,inventory)
                initial = values[0]
                residual = max(abs(v-initial-y[stage.size+k]) for v,y in zip(values,local))/float(scale)
                checks.append({'id':owner+'.conservation.'+selection['equationId'],'valor':residual,'tolerancia':1e-9,
                               'descripcion':'Connected inventory change minus integrated net-rate budget, in declared physical scales.'})
        def shaft(prefix, name, port):
            # Speed and torque of the port; its power is their product, never a separate quantity.
            speed,torque,_,_ = shaft_port(stage,port,getattr(system,'location','indexSet')+'.ports.'+port['id'])
            bindings = {}
            for role,label,unit,expression in [('speed','Shaft speed','1/s',speed),('torque','Shaft torque on the volume','N*m',torque),
                                               ('power','Shaft power into the volume','W',speed*torque)]:
                bindings[role] = add(prefix+role,label,unit,evaluate(j,expression))
                display[bindings[role]] = port_display(name,role,unit)
            return bindings
        for connection in expansion['connections']:
            for side in ('from','to'):
                end = connection[side]
                if end['stage'] == j+1 and connection.get('kind') == 'work' and 'shaft' in port_of(stage,end):
                    shaft('shaft.'+connection['id']+'.',f'{end["port"]} (connection {connection["id"]})',port_of(stage,end))
        for published in expansion['ports']:
            if published['endpoint']['stage'] != j+1:
                continue
            port = published['port']
            template_port = port_name(port['id'],j+1)
            bindings = {}
            prefix = 'port.'+port['id']+'.'
            if port['kind'] == 'material':
                _,fluxes,enthalpy = discharge(stage,port,getattr(system,'location','indexSet')+'.ports.'+port['id'])
                total = sum(fluxes)
                bindings['flow'] = add(prefix+'flow','Boundary mass flow','kg/s',evaluate(j,total))
                display[bindings['flow']] = port_display(template_port,'flow','kg/s')
                stream_components = next(s for s in stage.model['corrientes'] if s['id']==port['boundary']['id'])['componenteIds']
                bindings['composition'] = [add(prefix+'fraction.'+str(k),'Boundary mass fraction','1',evaluate(j,q/total)) for k,q in enumerate(fluxes,1)]
                for k,key in enumerate(bindings['composition']):
                    display[key] = port_display(template_port,'fraction','1',namer.species(str(stream_components[k])))
                bindings['specificEnthalpy'] = add(prefix+'enthalpy','Boundary specific enthalpy','J/kg',evaluate(j,enthalpy))
                display[bindings['specificEnthalpy']] = port_display(template_port,'enthalpy','J/kg')
                stream = next(s for s in stage.model['corrientes'] if s['id']==port['boundary']['id'])
                inlet = next((c.inlets[stream['id']] for c in stage.closures if stream['id'] in c.inlets),None)
                donor = next((c for c in stage.closures if c.owner==port['volumeId']),None)
                for role,unit,symbol in [('temperature','K','T'),('pressure','Pa','P')]:
                    values = ([inlet[symbol]]*len(times) if inlet is not None else
                              evaluate(j,stage._expand(sp.Function(symbol+'__'+donor.owner)(stage.time))) if donor is not None and port.get('donorPhase') else None)
                    bindings[role] = add(prefix+role,'Boundary '+role,unit,values)
                    display[bindings[role]] = port_display(template_port,role,unit)
            elif 'shaft' in port:
                bindings = shaft(prefix,template_port,port_of(stage,published['endpoint']))
            else:
                volume = next(v for v in stage.model['volumenes'] if v['id']==port['volumeId'])
                data_id = volume.get('terminos',{}).get(port['boundary']['id'])
                if port['kind']=='heat':
                    # A declared heat-transfer law may depend on the current
                    # state; its initial datum is not a constant boundary law.
                    powers = evaluate(j,stage._expand(sp.Function('energy_heat_rate__'+port['volumeId'])(stage.time)))
                else:
                    # Retained boundary shear work (positive into the volume): its recorded law, else the declared datum.
                    rate = stage._expand(sp.Function('energy_viscous_rate__'+port['volumeId'])(stage.time))
                    if not rate.has(sp.Function('energy_viscous_rate__'+port['volumeId'])):
                        powers = evaluate(j,rate)
                    else:
                        power = float(stage._datum(data_id,{'M':1,'L':2,'T':-3})) if data_id else None
                        powers = None if power is None else [power]*len(times)
                bindings['power'] = add(prefix+'power','Boundary power','W',powers)
                display[bindings['power']] = port_display(template_port,'power','W')
            record.setdefault('_ports',[]).append({'portId':port['id'],'stage':j+1,'kind':port['kind'],
                                                  'direction':port['direction'],'variables':bindings})
        stages.append(record)
    ports = [p for stage in stages for p in stage.pop('_ports',[])]
    profile_rows = []
    by_id = {row['id']:row for row in rows}
    groups = {}
    for j,(namer,rows_here) in enumerate(zip(namers,stage_rows)):
        for key_id,(label,rank,group) in stage_display(namer,rows_here).items():
            display[key_id] = (label,rank,group)
            groups.setdefault(group,{})[j] = key_id
    for published in ports:
        for variable in published['variables'].values():
            for key_id in (variable if isinstance(variable,list) else [variable]):
                groups.setdefault(display[key_id][2],{})[published['stage']-1] = key_id
    if not dynamic:
        named = set()
        for group,members in groups.items():
            sources = [members.get(j) for j in range(len(stages))]
            first = by_id[next(k for k in sources if k)]
            if any(by_id[k]['unidadSI']!=first['unidadSI'] or by_id[k]['dimension']!=first['dimension'] for k in sources if k):
                continue
            target = identity+'.profile.'+first['id'].split('.stage.',1)[1].split('.',1)[1]
            # A profile is named after its first member. Two templates may give one name to two quantities (species 2 is
            # water in one and acetic acid in the other): the later profile also names the stage of its first member.
            if target in named:
                target += f'.from_stage.{next(j for j,k in enumerate(sources) if k)+1}'
            named.add(target)
            label,rank,_ = display[first['id']]
            rows.append(serie(target,label,first['unidadSI'],['j'],[by_id[k]['valores'] if k else None for k in sources],propietarioId=identity))
            display[target] = (label,rank,group)
            profile_rows.append({'seriesId':target,'stageSeriesIds':sources})
        checks.extend({'id':f'{identity}.stage.{r["stage"]}.conservation.{r["equationId"]}',
                       'valor':r['residual'],'tolerancia':r['tolerance'],'descripcion':'Connected zero-rate balance residual.'}
                      for r in evidence['balances'])
    if status == 'resuelto' and any(row['valor']>row['tolerancia'] for row in checks
                                   if not row['id'].startswith('reactions.equilibrium_limit.')):
        raise _failure('index_network_publication_failed','Connected sample verification failed.','indexedNetwork')
    result = conjunto(system.model['id'],system.model['nombre'],status,
        {'motor':getattr(system,'publication_engine','rage.compilador.indexed_network'),'metodo':system.method if dynamic else 'damped_newton',
         'firma':expansion['sourceSignature'],'networkEvidence':{'version':1,'mode':mode,'linearPolicy':system.linear_policy,
         'numerical':evidence,'unresolvedPortSeries':missing}},axes,rows,events,checks,modeloId=system.model['id'])
    from .premise_margins import network_margins
    result['procedencia'].update(network_margins(system, times, samples, trajectory=trajectory))
    from .result_notices import document, network_notices
    result['procedencia'].update(document(network_notices(system, times, samples, evaluate, dynamic=dynamic)))
    if not dynamic:
        from .network_streams import network_streams
        result['procedencia'].update(network_streams(system, evaluate))
    result['indexedNetwork'] = {'version':3,'indexSetId':identity,'count':len(stages),'mode':mode,
        'stageAxisId':None if dynamic else 'j','stages':stages,
        'endPorts':[p for p in ports if p['stage'] in (1,len(stages))],
        'sidePorts':[p for p in ports if p['stage'] not in (1,len(stages))],'profiles':profile_rows,
        'display':[{'seriesId':k,'label':v[0],'rank':v[1],'group':v[2]} for k,v in display.items()]}
    return leer_resultados(result)
