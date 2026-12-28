"""Admission and package evaluation of a reverse rate derived from equilibrium (docs/contracts/common-model.md).

`admit` reads the declarations the deduction depends on and refuses, with a located code, every case in which a
constant reverse rate would not describe the package equilibrium. `package_values` obtains the equilibrium quotient
and the reaction enthalpy from the selected package: the certified single-phase equilibrium of the declared charge
(core.reactions.chemical_equilibrium) and core.termodinamica.derived_bridge.reaction_enthalpy at that composition.
Neither writes a rate: the algebra is core.balances.reverse_rate_equations.
"""
import math

import sympy as sp

from core.balances.reverse_rate_equations import ReverseRateError, check_pair
from core.modelo.reaction_definition import datum
from core.modelo.operation_journal import replay

ANCHORS = {'gas': 'gas', 'liquido': 'liquid'}
SLOPE_STEP = 0.5   # K, half step of the charge-line slope that is reported beside the reaction enthalpy


def _value(model, key, unit, path):
    try:
        return datum(model, key, unit)
    except ValueError as error:
        raise ReverseRateError('invalid_input', str(error), path) from error


def _count(value, target):
    """Occurrences of a datum identity as a value anywhere in a document fragment."""
    if isinstance(value, dict): return sum(_count(v, target) for v in value.values())
    if isinstance(value, list): return sum(_count(v, target) for v in value)
    return int(value == target)


def _exclusive(model, key, role):
    """The operation writes this datum, so no other declaration may read it."""
    fragment = {k: v for k, v in model.items() if k not in ('datos', 'motores')}
    engines = {k: v for k, v in model['motores'].items() if k not in ('reverseRates', 'derivedExecution')}
    execution = model['motores'].get('derivedExecution') or {}
    uses = _count(fragment, key)+_count(engines, key)
    if uses > 1 or _count(execution, key) > 1:
        raise ReverseRateError('shared_datum', f'The {role} datum {key} is also read by another declaration. Give the reverse law its own datum: '
                               'this operation would change the other declaration too.', 'datos.'+key)


def admit(model, owner, forward, reverse, pressure_id):
    """Every premise and input of the derivation as exact text, or a located refusal."""
    from core.termodinamica import derivation as thermodynamics
    from core.termodinamica import derived_bridge as bridge
    from core.termodinamica.capa import EOS_PAQUETES
    config = model['motores'].get('kineticReactions') or {}
    if owner not in config.get('volumes', {}):
        raise ReverseRateError('kinetics_missing', 'Declare the kinetic reactions of this volume first.', 'motores.kineticReactions')
    entry = config['volumes'][owner]
    nu = check_pair(entry, forward, reverse)
    volume = next(v for v in model['volumenes'] if v['id'] == owner)
    path = 'volumenes.'+owner
    if any(owner in (s['desde'], s['hasta']) for s in model['corrientes']):
        raise ReverseRateError('open_volume', 'This volume exchanges material. Its composition leaves the reaction line of one charge, and with a nonideal '
                               'mixture the equilibrium quotient has no single value there.', path)
    journal = (model['motores'].get('thermodynamicDerivation') or {}).get('volumes', {}).get(owner)
    state = replay(journal, thermodynamics.fundamental, thermodynamics.normalize)[-1] if journal else None
    if state is None or state['closure'] is None:
        raise ReverseRateError('package_required', 'Record an equilibrium package in the Thermodynamics journal of this volume.', 'motores.thermodynamicDerivation.volumes.'+owner)
    policy = state['closure']['policy']
    if policy['cantidad'] != 'monofasico' or policy.get('tiposPermitidos') != ['liquido']:
        raise ReverseRateError('phase_not_liquid', 'The deduction holds for one liquid phase whose total concentration does not follow the temperature. '
                               'Record the single-phase liquid policy. For a gas at fixed volume the slope is the reaction internal energy, which is not supported yet.', path+'.termodinamica')
    if not state.get('referenciaFormacion'):
        raise ReverseRateError('formation_reference_required', 'Record the formation reference: without it the package potentials carry no reaction Gibbs energy.', 'motores.thermodynamicDerivation.volumes.'+owner)
    package = next(p for p in model['termodinamica']['paquetes'] if p['id'] == state['closure']['packageId'])
    native = bridge.PACKAGE_ALIASES.get(package['modelo']['id'], package['modelo']['id'])
    if native not in bridge.PACKAGES or package['modelo']['id'] in EOS_PAQUETES or native in EOS_PAQUETES or package.get('datosPuros'):
        raise ReverseRateError('unsupported_package', 'The equilibrium quotient needs a published activity-coefficient package without pure-data substitutions.', 'termodinamica.paquetes')
    components = {c['id']: c for c in model['componentes']}
    species = [components[i].get('identidadQuimica', {}).get('cas') for i in volume['componenteIds']]
    if not all(species):
        raise ReverseRateError('missing_chemical_identity', 'Each component needs its CAS identity.', 'componentes')
    rows = {r['id']: r for r in entry['reactions']}
    base = f'motores.kineticReactions.volumes.{owner}.reactions.'
    order = sum(rows[forward]['orders'].values())
    kf = _value(model, rows[forward]['rateConstantDataId'], f'(mol/m3)^{1-order}/s', base+forward)
    if kf <= 0:
        raise ReverseRateError('zero_forward_rate', 'The forward rate constant must be positive.', base+forward)
    Tref = _value(model, rows[forward]['arrhenius']['temperatureDataId'], 'K', base+forward)
    if _value(model, rows[reverse]['arrhenius']['temperatureDataId'], 'K', base+reverse) != Tref:
        raise ReverseRateError('reference_temperatures_differ', 'Both rate laws must use the same Arrhenius reference temperature.', base+reverse)
    P = _value(model, pressure_id, 'Pa', 'datos.'+str(pressure_id))
    if P <= 0:
        raise ReverseRateError('invalid_input', 'The equilibrium pressure must be positive.', 'datos.'+pressure_id)
    change = sum(nu.values())
    if change != 0 and config['version'] != 1:
        raise ReverseRateError('volume_not_fixed', 'The mole number changes, so the concentration quotient needs the declared fixed reacting volume.', 'motores.kineticReactions')
    V = _value(model, entry['volumeDataId'], 'm3', base+forward) if change != 0 else None
    charge = volume['inicial'].get('cantidades')
    if not charge or charge['base'] not in ('molar', 'masica'):
        raise ReverseRateError('charge_missing', 'Declare the initial component amounts: they fix the reaction line.', path+'.inicial')
    amounts = []
    for i in volume['componenteIds']:
        key = charge['datoIds'][str(i)]
        amount = _value(model, key, 'mol' if charge['base'] == 'molar' else 'kg', path+'.inicial')
        if charge['base'] == 'masica': amount /= _value(model, entry['molarMassDataIds'][str(i)], 'kg/mol', base+forward)
        if amount < 0:
            raise ReverseRateError('invalid_input', 'Initial amounts cannot be negative.', path+'.inicial')
        amounts.append(amount)
    _exclusive(model, rows[reverse]['rateConstantDataId'], 'reverse rate constant')
    _exclusive(model, rows[reverse]['arrhenius']['energyDataId'], 'reverse activation energy')
    text = lambda v: None if v is None else str(v)
    return {'forwardRateConstant': text(kf), 'forwardEnergy': text(_value(model, rows[forward]['arrhenius']['energyDataId'], 'J/mol', base+forward)),
            'referenceTemperature': text(Tref), 'pressure': text(P), 'reactingVolume': text(V), 'charge': [text(a) for a in amounts],
            'species': species, 'stoichiometry': [text(nu[str(i)]) for i in volume['componenteIds']],
            'elements': [[row[str(i)] for i in volume['componenteIds']] for _, row in sorted(entry['elements'].items())],
            'forwardOrders': {c: n for c, n in sorted(rows[forward]['orders'].items())}, 'reverseOrders': {c: n for c, n in sorted(rows[reverse]['orders'].items())},
            'package': {'id': package['modelo']['id'], 'version': package['modelo']['version'], 'phase': 'liquido', 'standardState': 'pure_liquid_TP',
                        'anchor': ANCHORS[state['referenciaFormacion']], 'liquidOnly': bool(state.get('soloLiquido'))}}


def package_values(inputs):
    """K in the three bases, the reaction enthalpy at the equilibrium composition, and their provenance."""
    import numpy as np
    from core import mezclas
    from core.mezclas import FueraDeAlcance
    from core.reactions import chemical_equilibrium as ce
    from core.termodinamica import derived_bridge as bridge
    chosen = inputs['package']; species = inputs['species']
    exact = lambda v: float(sp.Rational(v))
    T, P = exact(inputs['referenceTemperature']), exact(inputs['pressure'])
    n0 = np.array([exact(v) for v in inputs['charge']]); nu = np.array([exact(v) for v in inputs['stoichiometry']])
    A = np.array(inputs['elements'], dtype=float)
    try:
        system = mezclas.Sistema(bridge.PACKAGE_ALIASES.get(chosen['id'], chosen['id']), list(species), solo_liquido=chosen['liquidOnly'])
        phase = ce.PackagePhase(system, 'liquido', anchor=chosen['anchor'])
        solved = ce.solve_extents(phase, [nu], n0, T, P, A)
        n = np.array(solved['moles'])
        certificate = solved['certificate']
        stability = certificate['phase_stability']
        if not stability['stable']:
            raise ReverseRateError('equilibrium_phase_unstable', 'At chemical equilibrium this single liquid phase is not the stable state, so the certified composition '
                                   'is not the equilibrium of the charge.', trialPhase=stability['trial_phase'], tangentPlane=stability['min_tm'])
        state = ce.evaluate_reactions(phase, [nu], T=T, P=P, n=n, phase_id='liquido', standard_state=ce.STANDARD_STATES['liquido'])
        enthalpy = bridge.reaction_enthalpy(chosen['id'], list(species), [nu], T, P, phase='liquid', n=n, anchor=chosen['anchor'], liquid_only=chosen['liquidOnly'])
    except ReverseRateError:
        raise
    except (ce.ChemicalEquilibriumError, bridge.DerivedThermoError, FueraDeAlcance) as error:
        raise ReverseRateError('package_evaluation_failed', 'The package cannot evaluate this equilibrium: '+str(error), 'termodinamica.paquetes',
                               nativeCode=str(getattr(error, 'code', type(error).__name__))) from error
    x = n/n.sum(); change = float(nu.sum()); active = nu != 0
    total = 1.0 if inputs['reactingVolume'] is None else float(n.sum())/exact(inputs['reactingVolume'])
    lnKx = float(nu[active] @ np.log(x[active]))
    lnKc = lnKx+change*math.log(total)
    lnKa = float(state['lnK'][0])
    lnKgamma = float(nu[active] @ (np.array(state['ln_a'])[active]-np.log(x[active])))

    def line(temperature):
        moles = np.array(ce.solve_extents(phase, [nu], n0, temperature, P, A)['moles'])
        value = float(nu[active] @ np.log(moles[active]/moles.sum()))
        return value+(0.0 if inputs['reactingVolume'] is None else change*math.log(float(moles.sum())/exact(inputs['reactingVolume'])))
    try:
        slope = ce.R*T*T*(line(T+SLOPE_STEP)-line(T-SLOPE_STEP))/(2*SLOPE_STEP)
    except (ce.ChemicalEquilibriumError, FueraDeAlcance):
        slope = None   # the reference temperature touches the package range: the diagnostic is not available
    return {'Kc': math.exp(lnKc), 'KcUnit': '1' if change == 0 else f'(mol/m3)^{sp.nsimplify(change)}', 'Kx': math.exp(lnKx), 'Ka': math.exp(lnKa), 'Kgamma': math.exp(lnKgamma),
            'reactionEnthalpy': float(enthalpy['dH'][0]), 'chargeLineEnthalpy': slope, 'equilibriumAmounts': [float(v) for v in n],
            'affinityResidual': certificate['max_reaction_residual'], 'vapourAssessed': bool(stability['vapour_assessed']),
            'provenance': {'equilibrium': 'core.reactions.chemical_equilibrium.solve_extents', 'enthalpy': 'core.termodinamica.derived_bridge.reaction_enthalpy',
                           'fingerprint': enthalpy['fingerprint'], 'formation': phase.provenance['formation']}}
