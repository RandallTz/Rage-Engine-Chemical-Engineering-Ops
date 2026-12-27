"""Recorded derivation of a reverse rate constant and activation energy from the package equilibrium.

`motores.reverseRates` keeps, per volume, an ordered history with a cursor. Each operation stores the inputs it read,
the package values with their provenance, and the two datum declarations before and after. Undo and redo move the
cursor and restore those declarations. The algebra is replayed from the current declarations every time
(core.balances.reverse_rate_equations); this file never holds a rate formula.
"""
import copy
import math

import sympy as sp

from core.balances.reverse_rate_equations import ReverseRateError, deduce, evaluate
from core.mathematics.contract import keys
from core.unidades import exact_conversion

FORMAT = 'rage.reverse-rate-derivation'
ROLES = {'rateConstant': 'kr', 'energy': 'Er'}
VALUE_TOLERANCE = 1e-12     # recorded value against the replayed deduction (double-precision text round trip)
PACKAGE_TOLERANCE = 1e-8    # recorded package values against a fresh certified evaluation


def _text(value, where):
    if not isinstance(value, str) or not value.strip() or len(value) > 500:
        raise ValueError('Expected a nonempty text: '+where)


def _number(value, where, optional=False):
    if optional and value is None: return
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError('Expected a finite number: '+where)


def read_definition(value, model=None):
    """Structure only. An operation whose declarations changed stays readable and is reported as stale."""
    keys(value, ['format', 'version', 'volumes'])
    if value['format'] != FORMAT or type(value['version']) is not int or value['version'] != 1:
        raise ValueError('Unsupported reverse-rate derivation format/version.')
    if not isinstance(value['volumes'], dict) or len(value['volumes']) > 160:
        raise ValueError('Expected at most 160 reverse-rate histories.')
    owners = None if model is None else {v['id'] for v in model['volumenes']}
    for owner, entry in value['volumes'].items():
        if owners is not None and owner not in owners:
            raise ValueError('Unknown reverse-rate volume: '+owner)
        keys(entry, ['operations', 'cursor'])
        if not isinstance(entry['operations'], list) or not 1 <= len(entry['operations']) <= 100 or type(entry['cursor']) is not int or not 0 <= entry['cursor'] <= len(entry['operations']):
            raise ValueError('Invalid reverse-rate history cursor.')
        for index, op in enumerate(entry['operations'], 1):
            keys(op, ['id', 'kind', 'title', 'forward', 'reverse', 'pressureDataId', 'inputs', 'evaluation', 'before', 'after'])
            if op['kind'] != 'derive_reverse_rate' or op['id'] != f'step-{index}':
                raise ValueError('Unknown or misnumbered reverse-rate operation.')
            for field in ('title', 'forward', 'reverse', 'pressureDataId'): _text(op[field], field)
            keys(op['inputs'], ['forwardRateConstant', 'forwardEnergy', 'referenceTemperature', 'pressure', 'reactingVolume', 'charge', 'species',
                                'stoichiometry', 'elements', 'forwardOrders', 'reverseOrders', 'package'])
            keys(op['evaluation'], ['Kc', 'KcUnit', 'Kx', 'Ka', 'Kgamma', 'reactionEnthalpy', 'chargeLineEnthalpy', 'equilibriumAmounts',
                                    'affinityResidual', 'vapourAssessed', 'provenance'])
            for field in ('Kc', 'Kx', 'Ka', 'Kgamma', 'reactionEnthalpy', 'affinityResidual'): _number(op['evaluation'][field], field)
            _number(op['evaluation']['chargeLineEnthalpy'], 'chargeLineEnthalpy', optional=True)
            if op['evaluation']['Kc'] <= 0: raise ValueError('An equilibrium quotient is positive.')
            for moment in ('before', 'after'):
                keys(op[moment], list(ROLES))
                for role in ROLES:
                    keys(op[moment][role], ['dataId', 'texto', 'unidad'])
                    for field in ('dataId', 'texto', 'unidad'): _text(op[moment][role][field], field)
            if any(op['before'][r]['dataId'] != op['after'][r]['dataId'] for r in ROLES):
                raise ValueError('An operation writes the same two data before and after.')
    return value


def active(model, owner):
    entry = (model.get('motores', {}).get('reverseRates') or {}).get('volumes', {}).get(owner)
    return entry['operations'][entry['cursor']-1] if entry and entry['cursor'] else None


def _declaration(model, data_id):
    declared = model['datos'][data_id]['declaracion']
    return {'dataId': data_id, 'texto': declared['texto'], 'unidad': declared['unidad']}


def _targets(model, owner, reverse):
    row = next(r for r in model['motores']['kineticReactions']['volumes'][owner]['reactions'] if r['id'] == reverse)
    return {'rateConstant': row['rateConstantDataId'], 'energy': row['arrhenius']['energyDataId']}


def _derived_values(model, owner, op):
    graph, _, results = deduce(model, owner, op['forward'], op['reverse'])
    return evaluate(graph, results, {'kf': sp.Rational(op['inputs']['forwardRateConstant']), 'Ef': sp.Rational(op['inputs']['forwardEnergy']),
                                     'Kc': op['evaluation']['Kc'], 'dH': op['evaluation']['reactionEnthalpy']})


def _in_unit(value, unit):
    return repr(float(sp.Float(value, 30)/sp.Rational(exact_conversion(unit)['factor'])))


def status(model, owner, recompute=False):
    """('current' | 'stale' | 'none', reasons). With recompute, the package and the algebra are evaluated again."""
    from core.reactions.reverse_rate import admit, package_values
    op = active(model, owner)
    if op is None: return 'none', []
    try:
        inputs = admit(model, owner, op['forward'], op['reverse'], op['pressureDataId'])
        targets = _targets(model, owner, op['reverse'])
    except ReverseRateError as error:
        return 'stale', [str(error)]
    names = {'forwardRateConstant': 'forward rate constant', 'forwardEnergy': 'forward activation energy', 'referenceTemperature': 'reference temperature',
             'pressure': 'pressure', 'reactingVolume': 'reacting volume', 'charge': 'initial charge', 'package': 'thermodynamic package, phase or formation reference'}
    reasons = ['Changed since the derivation: '+names.get(k, k)+'.' for k in inputs if inputs[k] != op['inputs'][k]]
    for role, data_id in targets.items():
        if data_id != op['after'][role]['dataId']:
            reasons.append(f'The reverse law now reads another datum ({data_id}).')
        elif _declaration(model, data_id) != op['after'][role]:
            reasons.append(f'The derived datum {data_id} was edited by hand.')
    if reasons or not recompute:
        return ('stale' if reasons else 'current'), reasons
    try:
        derived = _derived_values(model, owner, op); fresh = package_values(inputs)
    except ReverseRateError as error:
        return 'stale', [str(error)]
    for role, name in ROLES.items():
        recorded = float(sp.Rational(op['after'][role]['texto'])*sp.Rational(exact_conversion(op['after'][role]['unidad'])['factor']))
        if abs(recorded-derived[name]) > VALUE_TOLERANCE*max(abs(derived[name]), 1.0 if name == 'Er' else 0.0):
            reasons.append(f"The recorded value of {op['after'][role]['dataId']} is not the result of the replayed deduction.")
    scale = 8.314462618*float(sp.Rational(inputs['referenceTemperature']))
    if abs(math.log(fresh['Kc']/op['evaluation']['Kc'])) > PACKAGE_TOLERANCE or abs(fresh['reactionEnthalpy']-op['evaluation']['reactionEnthalpy']) > PACKAGE_TOLERANCE*max(scale, abs(fresh['reactionEnthalpy'])):
        reasons.append('The installed package gives a different equilibrium quotient or reaction enthalpy.')
    return ('stale' if reasons else 'current'), reasons


def findings(model):
    result = []
    for owner in (model.get('motores', {}).get('reverseRates') or {}).get('volumes', {}):
        state, reasons = status(model, owner)
        if state == 'stale':
            result.append({'ownerId': owner, 'family': 'matter', 'message': 'The recorded reverse-rate derivation no longer matches the model. '+' '.join(reasons)+' Derive it again or undo it; Solve is blocked until then.'})
    return result


def require_current(model, owner, pressure_data=None):
    """Execution guard: the reverse data must still be the ones the deduction and the package give."""
    op = active(model, owner)
    if op is None: return
    state, reasons = status(model, owner, recompute=True)
    if state == 'current' and pressure_data is not None and pressure_data != op['pressureDataId']:
        reasons.append(f"The run uses the pressure datum {pressure_data}, not {op['pressureDataId']}.")
    if reasons:
        raise ReverseRateError('stale_reverse_rate', f'Volume {owner}: the recorded reverse-rate derivation is not current. '+' '.join(reasons), 'motores.reverseRates.volumes.'+owner)


def extend_graph(model, graph, locations, units):
    """Add the replayed deduction of each active operation to the Model source graph; the kinetic roots are shared."""
    for owner in (model.get('motores', {}).get('reverseRates') or {}).get('volumes', {}):
        op = active(model, owner)
        if op is None: continue
        try:
            source, declared, _ = deduce(model, owner, op['forward'], op['reverse'])
        except (ReverseRateError, KeyError):
            continue   # reported by findings(); the history and the source laws stay visible
        for key, node in source.nodes.items():
            if key in graph.nodes: continue
            graph.add(key, node.equation.lhs, node.equation.rhs, node.title, node.rule, node.inputs, node.assumptions, node.family, node.kind,
                      node.dependent, predicates=node.predicates)
            locations[key] = owner
        graph.names.update(source.names)
        units.update(declared)


def edit(model, action):
    """Apply derive, undo or redo to a copy of the model. Returns the edited model."""
    from core.reactions.reverse_rate import admit, package_values
    if not isinstance(action, dict): raise ReverseRateError('invalid_action', 'Expected a reverse-rate action.')
    kind = action.get('kind')
    keys(action, ['kind', 'volumeId']+(['forward', 'reverse', 'pressureDataId'] if kind == 'derive' else []))
    result = copy.deepcopy(model); owner = action['volumeId']
    if not any(v['id'] == owner for v in result['volumenes']):
        raise ReverseRateError('unknown_volume', 'Select an existing volume.')
    config = result['motores'].get('reverseRates') or {'format': FORMAT, 'version': 1, 'volumes': {}}
    entry = config['volumes'].get(owner) or {'operations': [], 'cursor': 0}

    def write(declarations, expected=None):
        """Restore declarations. A datum edited by hand since then is kept: undo never discards later user data."""
        for role, saved in declarations.items():
            if saved['dataId'] not in result['datos']: continue
            if expected is not None and _declaration(result, saved['dataId']) != expected[role]: continue
            result['datos'][saved['dataId']]['declaracion'].update(texto=saved['texto'], unidad=saved['unidad'])

    if kind == 'derive':
        for field in ('forward', 'reverse', 'pressureDataId'): _text(action[field], field)
        inputs = admit(result, owner, action['forward'], action['reverse'], action['pressureDataId'])
        op = {'id': f"step-{entry['cursor']+1}", 'kind': 'derive_reverse_rate', 'title': 'Derive the reverse rate constant and activation energy from equilibrium',
              'forward': action['forward'], 'reverse': action['reverse'], 'pressureDataId': action['pressureDataId'], 'inputs': inputs, 'evaluation': package_values(inputs)}
        values = _derived_values(result, owner, op)
        op['before'] = {role: _declaration(result, data_id) for role, data_id in _targets(result, owner, action['reverse']).items()}
        op['after'] = {role: {**saved, 'texto': _in_unit(values[ROLES[role]], saved['unidad'])} for role, saved in op['before'].items()}
        write(op['after'])
        entry = {'operations': entry['operations'][:entry['cursor']]+[op], 'cursor': entry['cursor']+1}
    elif kind == 'undo':
        if not entry['cursor']: raise ReverseRateError('nothing_to_undo', 'No reverse-rate derivation is active in this volume.')
        op = entry['operations'][entry['cursor']-1]
        write(op['before'], expected=op['after']); entry = {**entry, 'cursor': entry['cursor']-1}
    elif kind == 'redo':
        if entry['cursor'] >= len(entry['operations']): raise ReverseRateError('nothing_to_redo', 'No undone reverse-rate derivation remains in this volume.')
        op = entry['operations'][entry['cursor']]
        write(op['after']); entry = {**entry, 'cursor': entry['cursor']+1}
    else:
        raise ReverseRateError('invalid_action', 'Unknown reverse-rate action.')
    config['volumes'][owner] = entry
    result['motores']['reverseRates'] = config
    if kind == 'redo':
        state, reasons = status(result, owner)
        if state != 'current':
            raise ReverseRateError('stale_reverse_rate', 'This derivation cannot be redone: '+' '.join(reasons)+' Derive it again.')
    read_definition(config, result)
    return result


def describe(model, owner):
    """Rows of the replayed deduction and the state of the record, for the reaction controls."""
    from core.modelo.equation_manipulation import math_latex
    op = active(model, owner); state, reasons = status(model, owner)
    entry = (model['motores'].get('reverseRates') or {}).get('volumes', {}).get(owner) or {'operations': [], 'cursor': 0}
    rows = []
    if op is not None:
        try:
            graph, _, results = deduce(model, owner, op['forward'], op['reverse'])
            rows = [{'id': key, 'latex': math_latex(graph.nodes[key].equation, graph.names)} for key in (results['rateConstantId'], results['energyId'])]
        except (ReverseRateError, KeyError):
            pass
    return {'state': state, 'reasons': reasons, 'cursor': entry['cursor'], 'recorded': len(entry['operations']), 'operation': op, 'results': rows}
