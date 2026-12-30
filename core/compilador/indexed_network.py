"""Prepared indexed-network lowering; missing recorded transport fails closed.

The expansion owns topology. Each stage still replays and admits its exact
selected equations. Connections replace exterior boundary bindings, never the
selected balances or a missing donor law: the receiver's inlet flow, composition
and enthalpy data by the donor's recorded transport, and the donor's recorded
discharge-port pressure datum by the receiving volume's pressure
(`pressure_couplings`). This internal runtime is not yet an HTTP/common-result
publication path.
"""
import hashlib

import numpy as np
import sympy as sp
from core.compilador.derived_graph import lambdify_numeric

from core.mathematics.constants import si_magnitude
from core.modelo.index_sets import expand_index_set, read_index_set
from core.solvers import Detencion
from core.solvers.sparse_blocks import ExpressionJacobian
from .derived import DerivedSystem
from .derived_closure import undisturbed
from .derived_graph import LoweringError


def _failure(code, message, path):
    error = LoweringError(code, message)
    error.diagnostics[0]['path'] = path
    return error


def discharge(system, port, path):
    """Resolve the exact recorded component flows and stream specific enthalpy."""
    if port['kind'] != 'material' or port['boundary']['type'] != 'stream':
        raise _failure('index_network_unsupported_port', 'This lowering admits material stream connections.', path)
    identity = port['boundary']['id']
    stream = next(s for s in system.model['corrientes'] if s['id'] == identity)
    if stream['materia']['base'] != 'masica':
        raise _failure('index_network_unsupported_port', 'Mass-based component stream bindings are required.', path)
    quantities = [sp.Function('q__'+identity+'__'+str(i))(system.time) for i in stream['componenteIds']]
    quantities.append(sp.Function('energy_average_0__'+identity)(system.time))
    expressions = [system._expand(q) for q in quantities]
    admitted = set(system.states) | set(system.closure_quantities)
    for quantity, expression in zip(quantities, expressions):
        if (expression.atoms(sp.core.function.AppliedUndef)-admitted or
                expression.free_symbols-set(system.parameter_values)-{system.time}):
            raise _failure('index_network_missing_transport',
                'Record componentwise donor transport and discharge specific enthalpy before connecting this port; unresolved '+str(quantity)+'.', path)
    return stream['componenteIds'], expressions[:-1], expressions[-1]


def align_transport(donor_model, components, fluxes, closure, path):
    """Join component transport by chemical identity, never by local position."""
    chemicals = {row['id']: row.get('identidadQuimica', {}).get('cas')
                 for row in donor_model['componentes']}
    species = [chemicals.get(key) for key in components]
    if (any(not key for key in species) or len(set(species)) != len(species)
            or len(set(closure.species)) != len(closure.species)
            or set(species) != set(closure.species)):
        raise _failure('index_network_component_mismatch',
            'Connected material streams require the same distinct chemical identities.', path)
    by_species = dict(zip(species, fluxes))
    return closure.components, [by_species[key] for key in closure.species]


COUPLING_PREMISE = ('The connected stream enters the receiving volume at its uniform thermodynamic pressure; '
                    'no pressure change is resolved between the discharge port and the receiving volume.')


def check_connection_pressure(donor, port, receiver, closure, path):
    """Couple a recorded discharge-port pressure to the receiving volume, or prove equal pressures.

    A hydraulic discharge path records its exterior port pressure p2 as one
    bound boundary datum. A connection replaces exterior boundary bindings, so
    it replaces that datum by the receiving volume's pressure (network relation
    p2[j] = P[k], premise COUPLING_PREMISE); the path momentum then responds to
    the receiving pressure, including when it varies or differs from the donor.
    The coupling is returned as (donor datum symbol, receiving pressure expression)
    and is published by the assembly. Without such a datum (a direct phase draw,
    or a literal/derived port pressure) only a proved equal prescribed pressure
    is admitted; unresolved or unequal pressures fail closed.
    """
    owner = port['volumeId']
    pressure = sp.Function('p2__'+owner)(donor.time)
    relations = [node.equation.rhs for node in donor.graph.nodes.values()
                 if isinstance(node.equation,sp.Equality) and node.equation.lhs == pressure]
    target = receiver._expand(closure.P)
    resolved = si_magnitude(target).subs(receiver.parameter_values)
    if len(relations) == 1:
        datum = si_magnitude(donor._expand(pressure))
        if datum in donor.parameter_values:
            known = set(getattr(receiver, 'states', ())) | set(getattr(receiver, 'closure_quantities', ()))
            free = resolved.free_symbols - {getattr(receiver, 'time', None)}
            if (resolved.atoms(sp.core.function.AppliedUndef) - known or free
                    or resolved.is_number and resolved.is_positive is not True):
                raise _failure('index_network_pressure_mismatch',
                    'The receiving-volume pressure must be a positive bound or state-resolved quantity before it can be coupled to the discharge port.', path)
            return datum, target
    if not relations:
        # A direct phase draw has no separate hydraulic path boundary.
        relations = [sp.Function('P__'+owner)(donor.time)]
    values = [si_magnitude(donor._expand(p)).subs(donor.parameter_values) for p in relations]
    if (not resolved.is_number or resolved.is_positive is not True or
            any(not p.is_number or p.is_positive is not True or sp.simplify(p-resolved)!=0 for p in values)):
        raise _failure('index_network_pressure_mismatch',
            'Without a recorded discharge-port pressure datum, connected discharge and receiving-volume pressures must be the same prescribed value.', path)
    return None


HEAT_PREMISE = ('Shared conductive boundary: the heat leaving one connected volume through its retained boundary heat-rate term '
                'enters the other through its own; no heat is stored on or lost from the connection.')


def _datum_symbol(data_id):
    # The parameter symbol DerivedSystem binds to a datum id (stage-local; scoped by the assembly).
    return sp.Symbol('datum_' + hashlib.sha256(data_id.encode()).hexdigest()[:12], real=True)


def _admitted(system, expression):
    known = set(system.states) | set(system.closure_quantities)
    return not (expression.atoms(sp.core.function.AppliedUndef) - known
                or expression.free_symbols - set(system.parameter_values) - {system.time})


def heat_coupling(connection, stages, path):
    """Resolve a heat connection into two exterior-datum replacements.

    The `law` endpoint's retained boundary heat rate (its recorded law, expanded)
    depends on its declared exterior temperature datum; that datum is replaced by
    the other endpoint's volume temperature. The other endpoint's retained heat
    rate must be c * (one prescribed duty datum); that datum is replaced by minus
    the law endpoint's heat rate divided by c. Returns the bound records; the
    equal-and-opposite identity is proved by the assembly after substitution.
    """
    coupling = connection['heat']
    other = 'from' if coupling['law'] == 'to' else 'to'
    law_end, duty_end = connection[coupling['law']], connection[other]
    law, duty = stages[law_end['stage']-1], stages[duty_end['stage']-1]
    rate = lambda system, end: si_magnitude(system._expand(sp.Function('energy_heat_rate__'+end['volumeId'])(system.time)))
    law_rate = rate(law, law_end)
    temperature = _datum_symbol(coupling['exteriorTemperature'])
    if not _admitted(law, law_rate) or temperature not in law.parameter_values or not law_rate.has(temperature):
        raise _failure('index_network_heat_unresolved',
            'The law endpoint must resolve its retained boundary heat rate through a recorded law of its own states and '
            'bound data that uses the declared exterior temperature datum ' + coupling['exteriorTemperature'] + '.', path+'.heat')
    duty_rate = rate(duty, duty_end)
    data = duty_rate.free_symbols & set(duty.parameter_values)
    factor = sp.diff(duty_rate, next(iter(data))) if len(data) == 1 else sp.S.Zero
    if (len(data) != 1 or duty_rate.atoms(sp.core.function.AppliedUndef) or duty_rate.free_symbols - data - {duty.time}
            or factor.free_symbols or factor == 0 or sp.simplify(duty_rate - factor*next(iter(data))) != 0):
        raise _failure('index_network_heat_two_laws',
            'Exactly one endpoint resolves the duty: the other endpoint\'s retained boundary heat rate must be one prescribed '
            'duty datum, not a recorded law.', path+'.'+other)
    owner_T = si_magnitude(duty._expand(sp.Function('T__'+duty_end['volumeId'])(duty.time)))
    if not _admitted(duty, owner_T):
        raise _failure('index_network_heat_unresolved', 'The other endpoint\'s volume temperature must be a state or closure quantity.', path+'.'+other)
    return {'law': (law_end['stage']-1, temperature, law_rate), 'duty': (duty_end['stage']-1, next(iter(data)), duty_rate, factor),
            'temperature': owner_T, 'record': {
                'connectionId': connection['id'], 'premise': HEAT_PREMISE, 'orientation': 'from_to',
                'law': {'endpoint': coupling['law'], 'stage': law_end['stage'], 'instanceId': law_end['instanceId'], 'port': law_end['port'],
                        'replacedDatum': coupling['exteriorTemperature'], 'by': 'T__'+duty_end['volumeId'],
                        'heatRate': 'energy_heat_rate__'+law_end['volumeId']},
                'duty': {'endpoint': other, 'stage': duty_end['stage'], 'instanceId': duty_end['instanceId'], 'port': duty_end['port'],
                         'replacedDatum': next((k for k in duty.selection['parameters'].values() if _datum_symbol(k) in data), str(next(iter(data)))),
                         'heatRate': 'energy_heat_rate__'+duty_end['volumeId']}}}


WORK_PREMISE = ('One rigid, massless, loss-free shaft: the mechanical power leaving one connected volume through its retained boundary '
                'shear-work rate enters the other through its own; the shaft stores no kinetic energy and has no bearing loss.')


def work_coupling(connection, stages, path):
    """Resolve a work connection into one prescribed-power replacement.

    Sign convention: energy_viscous_rate__V, the integral of (tau.v).n over the
    boundary of V, is positive into V. The `law` endpoint resolves its rate from
    its own states or closure quantities and bound data; a rate fixed by data alone
    is a second prescription and is rejected. The other endpoint's rate must be c * (the
    declared prescribed power datum); that datum, which may act nowhere else, is
    replaced by minus the law endpoint's rate divided by c. The assembly proves
    after substitution that the two connected rates are equal and opposite.
    """
    coupling = connection['work']
    other = 'from' if coupling['law'] == 'to' else 'to'
    law_end, power_end = connection[coupling['law']], connection[other]
    law, power = stages[law_end['stage']-1], stages[power_end['stage']-1]
    rate = lambda system, end: si_magnitude(system._expand(sp.Function('energy_viscous_rate__'+end['volumeId'])(system.time)))
    law_rate = rate(law, law_end)
    if not _admitted(law, law_rate):
        raise _failure('index_network_work_unresolved',
            'The law endpoint must resolve its retained boundary shear-work rate through a recorded law of its own states and bound data.',
            path+'.'+coupling['law'])
    # A power fixed by data alone is a second prescription: replacing the other datum would silently override it.
    if not any(sp.simplify(sp.diff(law_rate, q)) != 0 for q in law_rate.atoms(sp.core.function.AppliedUndef)):
        raise _failure('index_network_work_prescribed_law',
            'Both endpoints prescribe the power: the law endpoint\'s boundary shear-work rate must depend on a state or closure '
            'quantity of its own instance, not on data alone.', path+'.'+coupling['law'])
    power_rate, datum = rate(power, power_end), _datum_symbol(coupling['prescribedPower'])
    factor = sp.diff(power_rate, datum)
    if (datum not in power.parameter_values or power_rate.atoms(sp.core.function.AppliedUndef) or power_rate.free_symbols != {datum}
            or factor.free_symbols or factor == 0 or sp.simplify(power_rate - factor*datum) != 0):
        raise _failure('index_network_work_two_laws',
            'Exactly one endpoint resolves the power: the other endpoint\'s retained boundary shear-work rate must be the prescribed '
            'power datum '+coupling['prescribedPower']+', not a recorded law.', path+'.'+other)
    # The datum may act only through this volume's first law; otherwise replacing it would change another equation.
    owned = {name+'__'+power_end['volumeId'] for name in ('U', 'E', 'H', 'H_total', 'T')}
    used = {str(d.expr.func) for d, e in power.rates.items() if si_magnitude(e).has(datum)}
    if not used or used - owned or any(si_magnitude(e).has(datum) for _, _, e, _ in power.checks):
        raise _failure('index_network_shared_boundary_datum',
            'The prescribed power datum must act only through the first law of the connected volume; found in the rates of '
            +(', '.join(sorted(used)) or 'no state')+'.', path+'.work.prescribedPower')
    end = lambda side, row, volume: {'endpoint': side, 'stage': row['stage'], 'instanceId': row['instanceId'], 'port': row['port'],
                                     'workRate': 'energy_viscous_rate__'+volume}
    return {'law': (law_end['stage']-1, law_rate), 'power': (power_end['stage']-1, datum, power_rate, factor), 'record': {
        'connectionId': connection['id'], 'premise': WORK_PREMISE, 'orientation': 'from_to',
        'law': end(coupling['law'], law_end, law_end['volumeId']),
        'prescribed': dict(end(other, power_end, power_end['volumeId']), replacedDatum=coupling['prescribedPower'])}}


SHAFT_PREMISE = ('One rigid, massless, loss-free shaft: both ends turn at the speed of the rotor, and the torque that acts on one end is '
                 'opposite to the torque that acts on the other; the shaft stores no kinetic energy and does not twist or slip.')


def port_of(stage, end):
    return next(p for p in stage.model['template']['ports'] if p['id'] == end['portId'])


def shaft_port(stage, port, path):
    """(speed, torque, bound quantity, its datum symbol) of a shaft port, in SI on the variables of its own stage.

    The torque is positive when it acts on the volume of the port. At a rotor it is the bound contact torque with its
    sign. At a law end the surface that turns at the speed w receives the power w M, so M is the retained boundary
    shear-work rate divided by the speed; the rate must be such a product, finite at rest.
    """
    volume, [(role, data_id)] = port['volumeId'], port['shaft'].items()
    datum = _datum_symbol(data_id)
    bound = [q for q, symbol in stage.parameter_symbols.items() if symbol == datum]
    if len(bound) != 1:
        raise _failure('index_network_shared_boundary_datum',
            f'The {role} datum {data_id} of a shaft port must be bound to exactly one quantity; it is bound to '
            + (', '.join(sorted(map(str, bound))) or 'none') + '.', path)
    [quantity] = bound
    if role == 'torque':
        from .rotor_admission import TORQUES
        name = port['boundary']['id']
        speed = sp.Function('omega__'+volume)(stage.time)
        if quantity != sp.Function(name+'__'+volume)(stage.time) or speed not in stage.states:
            raise _failure('index_network_shaft_two_laws',
                f'The rotor end must integrate its speed and receive its {name} as the datum {data_id}, bound to that torque itself and not to a recorded torque law.', path)
        return speed, TORQUES[name]*datum, quantity, datum
    if not isinstance(quantity, sp.core.function.AppliedUndef):
        raise _failure('index_network_shaft_constant_speed',
            f'The speed {quantity} is declared as a constant, but the connected speed changes in time. Declare it as a function of time.', path)
    rate = si_magnitude(stage._expand(sp.Function('energy_viscous_rate__'+volume)(stage.time)))
    if not _admitted(stage, rate):
        raise _failure('index_network_shaft_unresolved',
            'The torque-law end must resolve its retained boundary shear-work rate through recorded relations of its speed, its own states and bound data.', path)
    torque = sp.cancel(rate/datum)
    rest = torque.subs(datum, 0)
    if rest.has(sp.nan, sp.zoo, sp.oo, -sp.oo):
        raise _failure('index_network_shaft_power_law',
            'The boundary shear-work rate must be the speed times a torque that is finite at rest. A power that does not vanish with the speed is not the work of a shaft.', path)
    return datum, torque, quantity, datum


def recorded_torque(stage, port, path):
    """Compare the torque of a law end with the torques recorded in its instance, and return the notice of its sign.

    The torque of the port comes from a power, so a traction relation with a wrong factor or sign still gives equal and
    opposite ends and conserves energy. A recorded torque of the same instance is the only thing to compare it with.
    """
    _, torque, quantity, datum = shaft_port(stage, port, path)
    moving = {_datum_symbol(p['shaft']['speed']) for p in stage.model['template']['ports'] if 'speed' in p.get('shaft', {})}
    exact = lambda e: sp.cancel(e.xreplace({f: sp.Rational(str(f)) for f in e.atoms(sp.Float)}))
    torque, factors, ratios = exact(torque), {}, {}
    if torque == 0:
        return None
    for q, unit in sorted(stage.replayed.units.items(), key=lambda item: str(item[0])):
        # Joules share the dimension of a torque; only a unit written with newtons names one.
        if (unit is None or 'N' not in unit or not isinstance(q, (sp.Symbol, sp.core.function.AppliedUndef)) or q in stage.parameter_symbols
                or stage._dim(q) != {'M': 1, 'L': 2, 'T': -2}):
            continue
        value = si_magnitude(stage._expand(q))
        if not _admitted(stage, value) or (value := exact(value)) == 0:
            continue
        ratio = sp.cancel(torque/value)
        if ratio.is_number:
            factors[str(q)] = float(ratio)
        elif ratio.free_symbols <= set(stage.parameter_values)-moving:
            ratios[str(q)] = ratio
    name = 'The torque on the shaft surface of '+port['volumeId']+', its boundary shear-work rate divided by '+str(quantity)+', '
    [(found, factor)] = [(q, k) for q, k in factors.items() if abs(abs(k)-1) < 1e-12][:1] or [(None, None)]
    if found is None and factors:
        found, factor = next(iter(factors.items()))
        raise _failure('index_network_shaft_torque_factor', name+f'is {factor:.12g} times the recorded torque {found}. The power of a shaft is its torque times its speed: '
                       'check the factor of the traction relation. If this shaft really carries another torque, record that torque.', path)
    if found is None:
        message = name+'is not a multiple of a recorded torque of this instance, so its factor and its sign are not checked. Record the torque of this shaft to compare them.'
    elif factor > 0:
        message = name+f'equals the recorded torque {found}: the volume receives the power of that torque when it has the sign of the speed, as in a pump or a brake. For a motor the sign must be negative.'
    else:
        message = name+f'is minus the recorded torque {found}: the volume delivers the power of that torque when it has the sign of the speed, as in a motor or the second face of a clutch. For a pump or a brake the sign must be positive.'
    return {'code': 'shaft_torque', 'ownerId': port['volumeId'], 'torque': found, 'factor': None if found is None else 1 if factor > 0 else -1, 'message': message}


def shaft_coupling(connection, stages, path):
    """Resolve a shaft connection into two replacements: the speed of the law end and the torque of the rotor end."""
    law_side = connection['work']['law']
    rotor_side = 'from' if law_side == 'to' else 'to'
    resolved = {}
    for side in (rotor_side, law_side):
        end, where = connection[side], path+'.'+side
        stage = stages[end['stage']-1]
        resolved[side] = speed, torque, quantity, datum = shaft_port(stage, port_of(stage, end), where)
        # A datum is a constant in its own instance; connected, it moves. Nothing may have used that constancy.
        if any(e.has(datum) for closure in stage.closures for e in closure.input_expressions):
            raise _failure('index_network_shared_boundary_datum', f'{quantity} also enters a package closure of its instance, which this connection cannot replace.', where)
        kept = {q: value for q, value in stage.replacements.items() if q != quantity}
        rows = [*stage.selection['states'], *stage.selection['reconstructions'], *stage.selection['checks']]
        for key in dict.fromkeys(row['equationId'] for row in rows):
            equation = stage._equation(key).equation
            if stage._expand(equation.lhs-equation.rhs, kept).doit().has(sp.Derivative(quantity, stage.time)):
                raise _failure('index_network_shaft_rate', f'The equation {key} needs the time derivative of {quantity}, which a shaft connection does not supply.', where)
        if any(stage._equation(key).equation.has(quantity) for key in stage.selection['initialEquations']):
            raise _failure('index_network_shared_boundary_datum', f'{quantity} also sets an initial value of its instance, which this connection cannot replace.', where)
    end = lambda side: {'endpoint': side, 'stage': connection[side]['stage'], 'instanceId': connection[side]['instanceId'], 'port': connection[side]['port']}
    port = {side: port_of(stages[connection[side]['stage']-1], connection[side]) for side in resolved}
    return {'rotor': (connection[rotor_side]['stage']-1, *resolved[rotor_side]), 'law': (connection[law_side]['stage']-1, *resolved[law_side]),
            'factor': resolved[rotor_side][1]/resolved[rotor_side][3], 'notice': recorded_torque(stages[connection[law_side]['stage']-1], port[law_side], path+'.'+law_side), 'record': {
        'connectionId': connection['id'], 'premise': SHAFT_PREMISE, 'orientation': 'from_to',
        'rotor': dict(end(rotor_side), speed=str(resolved[rotor_side][0].func), torque=str(resolved[rotor_side][2].func), replacedDatum=port[rotor_side]['shaft']['torque']),
        'law': dict(end(law_side), workRate='energy_viscous_rate__'+port[law_side]['volumeId'], replacedDatum=port[law_side]['shaft']['speed'])}}


class IndexedDerivedSystem:
    """Stage-local namespaces composed into one explicit RHS and sparse Jacobian."""
    def __init__(self, model, *, linear_solver='auto'):
        self.model = model
        record, count, _, _, _ = read_index_set(model)
        from .template_lowering import bind_stage, compile_template
        templates = {}
        # Inspect the recorded templates first: a missing physical relation is
        # located before spending time replaying n identical instances.
        if count > 1:
            for name, template in record['templates'].items():
                source = compile_template(template)
                templates[name] = source
                ports = {p['id']: p for p in template['template']['ports']}
                for rule in record['connections']:
                    discharge(source, ports[rule['outlet']],
                              'indexSet.templates.'+name+'.template.ports.'+rule['outlet'])
        self.expansion = expand_index_set(model)
        from core.mathematics.preparation import enabled
        if enabled():
            for name, template in record['templates'].items():
                if name not in templates:
                    templates[name] = compile_template(template)
            self.stages = [bind_stage(templates[row['template']],row) for row in self.expansion['stages']]
        else:
            self.stages = [DerivedSystem(row['model']) for row in self.expansion['stages']]
        self.template_systems = templates
        self.location = 'indexSet'
        self._assemble(linear_solver)

    def _assemble(self, linear_solver):
        """Compose replayed stage namespaces through the expansion connections.

        Shared by index-set networks and flowsheets: both supply `expansion`
        (stages with their replayed models, connections and exposed ports),
        `stages` (lowered stage systems) and `location` for diagnostics.
        """
        where = self.location
        if any(s.nonlinear or s.scaled is not None for s in self.stages):
            raise _failure('index_network_unsupported_formulation', 'Indexed assembly requires identity explicit stage selections.', where)
        from .derived_closure import refuse_declared_volumes
        for j, stage in enumerate(self.stages):
            try:
                refuse_declared_volumes(stage.closures, 'network')
            except LoweringError as error:
                error.diagnostics[0]['path'] = where+'.stages.'+str(j+1)
                raise
        self.offsets = np.cumsum([0]+[len(s.initial()) for s in self.stages]).tolist()
        self.time = sp.Symbol('network_time', real=True)
        self.variables = list(sp.symbols('network_state:'+str(self.offsets[-1]), real=True))
        self.outputs = []
        self.maps = []
        self.bindings = [{} for _ in self.stages]
        for j, stage in enumerate(self.stages):
            outputs = list(sp.symbols('stage_'+str(j)+'_closure:'+str(len(stage.closure_quantities)), real=True))
            mapping = {**dict(zip(stage.states, self.variables[self.offsets[j]:self.offsets[j]+stage.size])),
                       **dict(zip(stage.closure_quantities, outputs)), stage.time:self.time}
            self.maps.append(mapping); self.outputs.extend(outputs)
        substitutions = {}
        donor_rows = []
        self.material_inlets = []   # what each material connection puts in place of the receiver's exterior data
        pressure_rows = []
        self.pressure_couplings = []
        heat_rows = []
        self.heat_couplings = []
        work_rows = []
        self.work_couplings = []
        shaft_rows = []
        self.shaft_couplings = []
        for connection in self.expansion['connections']:
            if connection.get('kind') == 'heat':
                row = heat_coupling(connection, self.stages, where+'.connections.'+connection['id'])
                (l, temperature, _), (d, duty, _, _) = row['law'], row['duty']
                if temperature in self.bindings[l] or duty in self.bindings[d]:
                    raise _failure('index_network_shared_boundary_datum', 'Each heat connection replaces its own exterior data.',
                                   where+'.connections.'+connection['id'])
                row['placeholders'] = (sp.Dummy('connected_temperature'), sp.Dummy('connected_duty'))
                self.bindings[l][temperature], self.bindings[d][duty] = row['placeholders']
                heat_rows.append(row)
                continue
            if connection.get('kind') == 'work' and 'shaft' in port_of(self.stages[connection['from']['stage']-1], connection['from']):
                path = where+'.connections.'+connection['id']
                row = shaft_coupling(connection, self.stages, path)
                (r, omega, _, _, torque), (l, _, _, _, speed) = row['rotor'], row['law']
                if torque in self.bindings[r]:
                    raise _failure('index_network_shared_boundary_datum', 'Each shaft connection replaces its own contact torque.', path)
                row['placeholders'] = sp.Dummy('connected_speed'), sp.Dummy('connected_torque')
                for other in shaft_rows:   # several volumes of one instance may turn at one received speed
                    if (other['law'][0], other['law'][4]) == (l, speed):
                        if (other['rotor'][0], other['rotor'][1]) != (r, omega):
                            raise _failure('index_network_shaft_two_rotors', 'One received speed cannot follow two rotors.', path)
                        row['placeholders'] = other['placeholders'][0], row['placeholders'][1]
                self.bindings[l][speed], self.bindings[r][torque] = row['placeholders']
                shaft_rows.append(row)
                continue
            if connection.get('kind') == 'work':
                row = work_coupling(connection, self.stages, where+'.connections.'+connection['id'])
                d, datum, _, _ = row['power']
                if datum in self.bindings[d]:
                    raise _failure('index_network_shared_boundary_datum', 'Each work connection replaces its own prescribed power.',
                                   where+'.connections.'+connection['id'])
                row['placeholder'] = self.bindings[d][datum] = sp.Dummy('connected_power')
                work_rows.append(row)
                continue
            a, b = connection['from']['stage']-1, connection['to']['stage']-1
            donor, receiver = self.stages[a], self.stages[b]
            port = next(p for p in donor.model['template']['ports'] if p['id']==connection['from']['portId'])
            components, fluxes, enthalpy = discharge(donor, port, where+'.connections.'+connection['id'])
            target = connection['to']['boundary']['id']
            closure = next((c for c in receiver.closures if target in c.inlets), None)
            if closure is None:
                raise _failure('index_network_unsupported_inlet', 'The receiving stream needs the existing package exterior-state bindings.', where+'.connections.'+connection['id'])
            coupling = check_connection_pressure(donor, port, receiver, closure, where+'.connections.'+connection['id'])
            if coupling is not None:
                datum, pressure = coupling
                if datum in self.bindings[a]:
                    raise _failure('index_network_shared_boundary_datum', 'Each coupled discharge-port pressure needs its own exterior datum.', where+'.connections.'+connection['id'])
                placeholder = sp.Dummy('connected_pressure')
                self.bindings[a][datum] = placeholder
                pressure_rows.append((b, placeholder, pressure))
                self.pressure_couplings.append({'connectionId': connection['id'], 'premise': COUPLING_PREMISE,
                    'from': {'stage': a+1, 'quantity': 'p2__'+port['volumeId'], 'replacedDatum': str(datum)},
                    'to': {'stage': b+1, 'quantity': str(closure.P)}})
            components, fluxes = align_transport(donor.model, components, fluxes, closure,
                                                where+'.connections.'+connection['id'])
            weights = [sp.Function('inlet_mass_fraction_'+str(i)+'__'+target)(receiver.time) for i in components]
            component_flows = [sp.Function('q__'+target+'__'+str(i))(receiver.time) for i in components]
            candidates = [sp.cancel(receiver._expand(q)/receiver._expand(w)) for q,w in zip(component_flows,weights)]
            flow = candidates[0]
            if flow not in receiver.parameter_values or any(c != flow for c in candidates):
                raise _failure('index_network_unsupported_inlet', 'Record one bound inlet mass flow multiplying the package mass fractions.', where+'.connections.'+connection['id'])
            boundary = {flow:sp.Dummy('connected_flow')}
            for quantity in closure.inlets[target]['values']:
                boundary[receiver.parameter_symbols[quantity]] = sp.Dummy('connected_inlet')
            if set(boundary) & self.bindings[b].keys():
                raise _failure('index_network_shared_boundary_datum', 'Connected inlet bindings must be independent.', where+'.connections.'+connection['id'])
            self.bindings[b].update(boundary)
            self.material_inlets.append({'connectionId': connection['id'], 'donor': a, 'receiver': b, 'stream': target,
                                         'fluxes': fluxes, 'enthalpy': enthalpy, 'closure': closure, 'flow': flow})
            donor_rows.append((a,b,components,fluxes,enthalpy,closure,target,flow,boundary))
        # Local constants and authored symbols remain scoped to their stage.
        def scope(j, expression):
            stage = self.stages[j]
            parameters = {p:self.bindings[j].get(p,v) for p,v in stage.parameter_values.items()}
            return si_magnitude(expression).xreplace(parameters).xreplace(self.maps[j])
        for a,b,components,fluxes,enthalpy,closure,target,flow,boundary in donor_rows:
            fluxes = [scope(a,e) for e in fluxes]; h = scope(a,enthalpy); total = sum(fluxes)
            mass = total/sum(q/m for q,m in zip(fluxes,closure.molar_masses))
            replacements = {'inlet_specific_enthalpy':h, 'inlet_molar_enthalpy':h*mass, 'inlet_molar_mass':mass}
            replacements.update({'inlet_mass_fraction_'+str(i):q/total for i,q in zip(components,fluxes)})
            substitutions[boundary[flow]] = total
            for quantity in closure.inlets[target]['values']:
                name = str(quantity.func).split('__')[0]
                substitutions[boundary[self.stages[b].parameter_symbols[quantity]]] = replacements[name]
        # Network relation p2[donor] = P[receiver]: the receiving pressure in its own stage scope.
        for b, placeholder, pressure in pressure_rows:
            substitutions[placeholder] = scope(b, pressure)
        # Heat connection: the law endpoint's exterior temperature is the other volume's temperature,
        # and the other endpoint's prescribed duty is minus the law endpoint's heat rate (one duty).
        for row in heat_rows:
            (l, _, law_rate), (d, _, _, factor) = row['law'], row['duty']
            temperature, duty = row['placeholders']
            substitutions[temperature] = scope(d, row['temperature'])
            substitutions[duty] = -scope(l, law_rate)/factor
        # Work connection: the prescribed power of one end is minus the law endpoint's shear-work rate (one shaft power).
        for row in work_rows:
            (l, law_rate), (_, _, _, factor) = row['law'], row['power']
            substitutions[row['placeholder']] = -scope(l, law_rate)/factor
        # Shaft connection: the law end turns at the speed of the rotor, and the rotor receives the opposite of the law's torque.
        for row in shaft_rows:
            (r, omega, *_), (l, _, torque, _, _) = row['rotor'], row['law']
            speed, acting = row['placeholders']
            substitutions[speed] = scope(r, omega)
            substitutions[acting] = -scope(l, torque)/row['factor']
        boundary_symbols = set(substitutions)
        def connect(expression):
            for _ in range(len(substitutions)+1):
                updated = expression.xreplace(substitutions)
                if updated == expression: break
                expression = updated
            if expression.free_symbols & boundary_symbols:
                raise _failure('index_network_algebraic_loop', 'Connected boundary values contain an unresolved algebraic loop.', where+'.connections')
            return sp.cancel(expression)
        self.connected_expression = lambda j, expression: connect(scope(j, expression))
        for row in heat_rows:
            (l, _, law_rate), (d, _, duty_rate, _) = row['law'], row['duty']
            into_law, into_duty = connect(scope(l, law_rate)), connect(scope(d, duty_rate))
            if sp.simplify(into_law + into_duty) != 0:
                raise _failure('index_network_heat_imbalance', 'The connected boundary heat rates are not equal and opposite.',
                               where+'.connections.'+row['record']['connectionId'])
            # Duty from the `from` volume into the `to` volume, in SI, on the connected state.
            row['duty_expression'] = into_law if row['record']['law']['endpoint'] == 'to' else into_duty
            self.heat_couplings.append(dict(row['record'], identity='equal_and_opposite',
                                            dutySI=sp.srepr(row['duty_expression'])))
        self.heat_duties = [(row['record']['connectionId'], row['duty_expression']) for row in heat_rows]
        for row in work_rows:
            (l, law_rate), (d, _, power_rate, _) = row['law'], row['power']
            into_law, into_other = connect(scope(l, law_rate)), connect(scope(d, power_rate))
            if sp.simplify(into_law + into_other) != 0:
                raise _failure('index_network_work_imbalance', 'The connected boundary shear-work rates are not equal and opposite.',
                               where+'.connections.'+row['record']['connectionId'])
            # Power from the `from` volume into the `to` volume, in SI, on the connected state.
            row['power_expression'] = into_law if row['record']['law']['endpoint'] == 'to' else into_other
            self.work_couplings.append(dict(row['record'], identity='equal_and_opposite', powerSI=sp.srepr(row['power_expression'])))
        for row in shaft_rows:
            path = where+'.connections.'+row['record']['connectionId']
            sides = {}
            for role in ('rotor', 'law'):
                j, speed, torque, _, _ = row[role]
                sides[row['record'][role]['endpoint']] = connect(scope(j, speed)), connect(scope(j, torque))
            l = row['law'][0]
            work = connect(scope(l, si_magnitude(self.stages[l]._expand(sp.Function(row['record']['law']['workRate'])(self.stages[l].time)))))
            speed, received = sides[row['record']['law']['endpoint']]
            zero = lambda e: sp.cancel(sp.together(e)) == 0 or sp.simplify(e) == 0
            if not (zero(sides['from'][0]-sides['to'][0]) and zero(sides['from'][1]+sides['to'][1]) and zero(work-speed*received)):
                raise _failure('index_network_shaft_imbalance', 'The connected ends do not have equal speeds, opposite torques and opposite powers.', path)
            speed, torque = sides['to']     # the torque that acts on the `to` volume; the power flows from `from` to `to`
            row['expressions'] = speed, torque, connect(speed*torque)
            self.shaft_couplings.append(dict(row['record'], identity='equal_speed_opposite_torque',
                **{key: sp.srepr(e) for key, e in zip(('speedSI', 'torqueSI', 'powerSI'), row['expressions'])}))
        self.shaft_states = [(row['record']['connectionId'], *row['expressions']) for row in shaft_rows]
        if shaft_rows:
            from .rotor_connected import check_connected
            check_connected(self.stages, [s.get('instanceId') or str(s['index']) for s in self.expansion['stages']], shaft_rows, heat_rows, work_rows)
            for row in shaft_rows:
                if row['notice']:
                    self.stages[row['law'][0]].report['derivedExecution'].setdefault('shaftTorques', []).append(row['notice'])
        self.work_powers = [(row['record']['connectionId'], row['power_expression']) for row in work_rows]
        expressions = []
        self.guards = []
        self.guard_origins = []
        blocks = []
        for j, stage in enumerate(self.stages):
            expressions.extend(connect(scope(j,e)) for e in [*stage.rates.values(), *(rate for _,_,rate,_ in stage.checks)])
            self.guards.extend((connect(scope(j,e)),strict,key,label) for e,strict,key,label in stage.margins)
            self.guard_origins.extend((j,k) for k in range(len(stage.margins)))
            for closure in stage.closures:
                indices = {self.offsets[j]+i for i,q in enumerate(stage.states) if any(e.has(q) for e in closure.input_expressions)}
                def evaluate(t,y,closure=closure,j=j):
                    return closure.evaluate(t,y[self.offsets[j]:self.offsets[j+1]])[0]
                blocks.append(([self.maps[j][q] for q in closure.outputs],indices,evaluate))
        self.expressions = expressions
        self.blocks = blocks
        self.function = lambdify_numeric([self.time,self.variables,self.outputs],expressions,modules='numpy',cse=True)
        self.guard_function = lambdify_numeric([self.time,self.variables,self.outputs],[e for e,_,_,_ in self.guards],modules='numpy',cse=True)
        self.atol = np.concatenate([s.numeric.atol for s in self.stages])
        self.block_jacobian = ExpressionJacobian(expressions,self.variables,self.time,
            np.maximum(np.abs(self.initial()),self.atol),blocks,requested=linear_solver)
        self.linear_policy = self.block_jacobian.policy
        # Keep the recorded automatic policy: dense finite differences remain
        # the reference until a reproducible sparse crossover is established.
        self.jacobian = self.block_jacobian if self.linear_policy['selected'] == 'sparse' else None
        self.tf = self.stages[0].tf
        self.method = self.stages[0].method
        if any(s.tf != self.tf or s.method != self.method for s in self.stages):
            raise _failure('index_network_incompatible_study', 'Stage horizons and integration methods must agree.', where+'.templates')

    def initial(self):
        return np.concatenate([s.initial() for s in self.stages])

    def closure_values(self,t,y):
        return np.concatenate([evaluate(t,y) for _,_,evaluate in self.blocks]) if self.blocks else np.array([])

    def rhs(self,t,y):
        outputs = self.closure_values(t,y)
        for index,(margin,(_,strict,key,label)) in enumerate(zip(self.guard_function(t,y,outputs),self.guards)):
            if strict and (not np.isfinite(margin) or margin<=0):
                raise (self.domain_stop(index,t) if np.isfinite(margin) else None) or Detencion('derived_validity',key+': '+label)
        value = np.asarray(self.function(t,y,outputs),dtype=float)
        if not np.all(np.isfinite(value)): raise Detencion('derived_nonfinite','The connected RHS is nonfinite.')
        return value

    def dominio(self,t,y):
        return np.asarray(self.guard_function(t,y,self.closure_values(t,y)),dtype=float)

    @property
    def interior_margins(self):
        """The margins of recorded premises, which the integrator also reads inside each accepted step."""
        return [index for index,(j,local) in enumerate(self.guard_origins) if local in self.stages[j].premises]

    def margins_inside(self,t,y):
        """`dominio` for a reading that the run itself does not need: later evaluations are not affected."""
        with undisturbed([closure for stage in self.stages for closure in stage.closures]):
            return self.dominio(t,y)

    def rhs_inside(self,t,y):
        with undisturbed([closure for stage in self.stages for closure in stage.closures]):
            return self.rhs(t,y)

    def describir_dominio(self,index):
        return self.guards[index][3]

    def domain_stop(self,index,t):
        """The stage's own premise, located in its instance (a flowsheet) or stage (an index set)."""
        j,local = self.guard_origins[index]
        instance = self.expansion['stages'][j].get('instanceId')
        stop = self.stages[j].domain_stop(local,t,f'Instance {instance}: ' if instance else f'Stage {j+1}: ')
        if stop is not None:
            stop.premise.update({'stage':j+1, **({'instanceId':instance} if instance else {})})
        return stop

    def event_state(self,t,y):
        signature, margins = [], []
        for j,stage in enumerate(self.stages):
            sig, rows = stage._closure_event_state(t,y[self.offsets[j]:self.offsets[j+1]])
            signature.extend(sig); margins.extend(rows)
        return tuple(signature), margins

    def firma(self,t,y):
        return self.event_state(t,y)[0]

    def admite(self,signature):
        closures = {c.owner:c for s in self.stages for c in s.closures}
        for owner,phases in signature:
            reason = closures[owner].admits(phases)
            if reason: return reason
        return None
