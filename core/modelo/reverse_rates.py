"""Recorded derivation of a reverse rate constant and activation energy from the package equilibrium.

`motores.reverseRates` keeps, per volume, an ordered history with a cursor. Each operation stores the inputs it read,
the package values with their provenance, and the two datum declarations before and after. Undo and redo move the
cursor and restore those declarations. The algebra is replayed from the current declarations every time
(core.balances.reverse_rate_equations); this file never holds a rate formula.
"""
import copy
import math
import re

import sympy as sp

from core.numeric_bounds import NumberBoundError, literal_decades
from core.balances.reverse_rate_equations import ReverseRateError, deduce, evaluate
from core.mathematics.contract import keys
from core.unidades import exact_conversion

FORMAT = 'rage.reverse-rate-derivation'
ROLES = {'rateConstant': 'kr', 'energy': 'Er'}
TITLE = 'Derive the reverse rate constant and activation energy from equilibrium'
NEGATIVE_ENERGY = ('The derived reverse activation energy is negative: the declared forward activation energy is below the reaction enthalpy. '
                   'The reverse rate constant then falls as the temperature rises. Review the forward activation energy.')
VALUE_TOLERANCE = 1e-12     # recorded value against the replayed deduction (double-precision text round trip)
PACKAGE_TOLERANCE = 1e-8    # recorded package values against a fresh certified evaluation
SLOPE_TOLERANCE = 1e-6      # charge-line slope, relative to R T: a 1 K central difference of two certified solutions
CHARGE_TOLERANCE = 1e-10    # initial amounts of a run against the derivation charge, relative to the total charge


def _text(value, where):
    if not isinstance(value, str) or not value.strip() or len(value) > 500:
        raise ValueError('Expected a nonempty text: '+where)


def _number(value, where, optional=False):
    if optional and value is None: return
    try: finite = type(value) in (int, float) and math.isfinite(value)
    except OverflowError: finite = False   # an integer beyond double precision
    if not finite: raise ValueError('Expected a finite number: '+where)


def _evidence(value):
    """Types and signs of every recorded package value, displayed ones included."""
    keys(value, ['Kc', 'KcUnit', 'Kx', 'Ka', 'Kgamma', 'reactionEnthalpy', 'chargeLineEnthalpy', 'equilibriumAmounts',
                 'affinityResidual', 'vapourAssessed', 'provenance'])
    for field in ('Kc', 'Kx', 'Ka', 'Kgamma', 'reactionEnthalpy', 'affinityResidual'): _number(value[field], field)
    _number(value['chargeLineEnthalpy'], 'chargeLineEnthalpy', optional=True)
    if min(value[k] for k in ('Kc', 'Kx', 'Ka', 'Kgamma')) <= 0: raise ValueError('An equilibrium quotient is positive.')
    _text(value['KcUnit'], 'KcUnit')
    if type(value['vapourAssessed']) is not bool: raise ValueError('Expected true or false: vapourAssessed')
    if not isinstance(value['equilibriumAmounts'], list) or not value['equilibriumAmounts']: raise ValueError('Expected the equilibrium amounts.')
    for amount in value['equilibriumAmounts']:
        _number(amount, 'equilibriumAmounts')
        if amount < 0: raise ValueError('An equilibrium amount cannot be negative.')
    keys(value['provenance'], ['equilibrium', 'enthalpy', 'fingerprint', 'formation'])
    for field in ('equilibrium', 'enthalpy', 'fingerprint'): _text(value['provenance'][field], field)
    if not isinstance(value['provenance']['formation'], dict): raise ValueError('Expected the formation-data provenance.')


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
            keys(op, ['id', 'kind', 'title', 'forward', 'reverse', 'pressureDataId', 'inputs', 'evaluation', 'before', 'after', 'notes'])
            if op['kind'] != 'derive_reverse_rate' or op['id'] != f'step-{index}' or op['title'] != TITLE:
                raise ValueError('Unknown or misnumbered reverse-rate operation.')
            for field in ('title', 'forward', 'reverse', 'pressureDataId'): _text(op[field], field)
            keys(op['inputs'], ['forwardRateConstant', 'forwardEnergy', 'referenceTemperature', 'pressure', 'reactingVolume', 'charge', 'species',
                                'stoichiometry', 'elements', 'forwardOrders', 'reverseOrders', 'package'])
            _evidence(op['evaluation'])
            if not isinstance(op['notes'], list) or any(note != NEGATIVE_ENERGY for note in op['notes']) or len(op['notes']) > 1:
                raise ValueError('Unknown reverse-rate note.')
            for moment in ('before', 'after'):
                keys(op[moment], list(ROLES))
                for role in ROLES:
                    keys(op[moment][role], ['dataId', 'texto', 'unidad'])
                    for field in ('dataId', 'texto', 'unidad'): _text(op[moment][role][field], field)
                    number = op[moment][role]['texto'].strip()
                    if not re.fullmatch(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?', number) or not math.isfinite(float(number)):
                        raise ValueError('A recorded rate datum is a finite real constant.')
                    try: literal_decades(number)
                    except NumberBoundError as error: raise ValueError(f'Invalid recorded {role} of {moment}: {error}.') from error
            if any(op['before'][r][field] != op['after'][r][field] for r in ROLES for field in ('dataId', 'unidad')):
                raise ValueError('An operation writes the same two data, in the same units, before and after.')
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


def _notes(values):
    return [NEGATIVE_ENERGY] if values['Er'] < 0 else []


def _inconsistent(inputs, evidence):
    """The identities that tie the recorded quotients and composition, without a package evaluation."""
    nu = [float(sp.Rational(v)) for v in inputs['stoichiometry']]; amounts = evidence['equilibriumAmounts']; total = sum(amounts)
    if len(amounts) != len(nu) or any(v and n <= 0 for v, n in zip(nu, amounts)): return True
    if not math.isfinite(total): return True
    # Differences of logarithms: a quotient of two admitted numbers may overflow or vanish.
    log = math.log
    logarithm = sum(v*(log(n)-log(total)) for v, n in zip(nu, amounts) if v)
    density = 0.0 if inputs['reactingVolume'] is None else log(total)-log(float(sp.Rational(inputs['reactingVolume'])))
    return (abs(log(evidence['Kx'])-logarithm) > PACKAGE_TOLERANCE or abs(log(evidence['Kc'])-logarithm-sum(nu)*density) > PACKAGE_TOLERANCE
            or abs(log(evidence['Ka'])-log(evidence['Kgamma'])-logarithm) > PACKAGE_TOLERANCE)


def _differs(fresh, saved, scale):
    """Recorded evidence, displayed values included, against a fresh evaluation."""
    if any(fresh[k] != saved[k] for k in ('KcUnit', 'vapourAssessed', 'provenance')) or len(fresh['equilibriumAmounts']) != len(saved['equilibriumAmounts']): return True
    if any(abs(math.log(fresh[k])-math.log(saved[k])) > PACKAGE_TOLERANCE for k in ('Kc', 'Kx', 'Ka', 'Kgamma')): return True
    if abs(fresh['affinityResidual']-saved['affinityResidual']) > PACKAGE_TOLERANCE: return True
    if any(abs(a-b) > PACKAGE_TOLERANCE*sum(fresh['equilibriumAmounts']) for a, b in zip(fresh['equilibriumAmounts'], saved['equilibriumAmounts'])): return True
    if abs(fresh['reactionEnthalpy']-saved['reactionEnthalpy']) > PACKAGE_TOLERANCE*max(scale, abs(fresh['reactionEnthalpy'])): return True
    slopes = (fresh['chargeLineEnthalpy'], saved['chargeLineEnthalpy'])
    return slopes != (None, None) and (None in slopes or abs(slopes[0]-slopes[1]) > SLOPE_TOLERANCE*max(scale, abs(slopes[0])))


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
    if not reasons and _inconsistent(inputs, op['evaluation']):
        reasons.append('The recorded package values contradict each other.')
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
    if _differs(fresh, op['evaluation'], scale):
        reasons.append('The installed package gives other equilibrium values than the recorded ones.')
    if op['notes'] != _notes(derived):
        reasons.append('The recorded notes do not belong to the derived values.')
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


def require_charge(model, owner, amounts):
    """Execution guard: a run starts from the derivation charge. `amounts` maps component ids to initial moles.

    Compared by value, because a run selects its own initial data. A run without initial amounts (None) is refused:
    a steady selection fixes the inventory by invariants, which this record does not know."""
    op = active(model, owner)
    if op is None: return
    path = 'motores.reverseRates.volumes.'+owner
    if amounts is None:
        raise ReverseRateError('stale_reverse_rate', f'Volume {owner}: the derived reverse rate belongs to one initial charge, and this formulation declares no initial amounts.', path)
    components = next(v for v in model['volumenes'] if v['id'] == owner)['componenteIds']
    charge = [float(sp.Rational(v)) for v in op['inputs']['charge']]
    for component, expected in zip(components, charge):
        actual = amounts.get(str(component))
        if actual is None or abs(float(actual)-expected) > CHARGE_TOLERANCE*sum(charge):
            shown = 'an undetermined amount' if actual is None else f'{float(actual):.12g} mol'
            raise ReverseRateError('stale_reverse_rate', f'Volume {owner}: the run starts from {shown} of component {component}, but the reverse rate was derived for '
                                   f'{expected:.12g} mol. Use the same initial data, or change the declared charge and derive again.', path)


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
        op = {'id': f"step-{entry['cursor']+1}", 'kind': 'derive_reverse_rate', 'title': TITLE,
              'forward': action['forward'], 'reverse': action['reverse'], 'pressureDataId': action['pressureDataId'], 'inputs': inputs, 'evaluation': package_values(inputs)}
        values = _derived_values(result, owner, op)
        op['before'] = {role: _declaration(result, data_id) for role, data_id in _targets(result, owner, action['reverse']).items()}
        op['after'] = {role: {**saved, 'texto': _in_unit(values[ROLES[role]], saved['unidad'])} for role, saved in op['before'].items()}
        op['notes'] = _notes(values)
        write(op['after'])
        entry = {'operations': entry['operations'][:entry['cursor']]+[op], 'cursor': entry['cursor']+1}
    elif kind == 'undo':
        if not entry['cursor']: raise ReverseRateError('nothing_to_undo', 'No reverse-rate derivation is active in this volume.')
        op = entry['operations'][entry['cursor']-1]
        write(op['before'], expected=op['after']); entry = {**entry, 'cursor': entry['cursor']-1}
    elif kind == 'redo':
        if entry['cursor'] >= len(entry['operations']): raise ReverseRateError('nothing_to_redo', 'No undone reverse-rate derivation remains in this volume.')
        op = entry['operations'][entry['cursor']]
        write(op['after'], expected=op['before']); entry = {**entry, 'cursor': entry['cursor']+1}
    else:
        raise ReverseRateError('invalid_action', 'Unknown reverse-rate action.')
    config['volumes'][owner] = entry
    result['motores']['reverseRates'] = config
    if kind == 'redo':
        # A datum edited by hand since the undo was not overwritten above, so it is reported here and nothing changes.
        state, reasons = status(result, owner, recompute=True)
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
