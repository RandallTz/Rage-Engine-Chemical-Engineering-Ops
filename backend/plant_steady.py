"""What is known of a drawn plant before it is solved: refuse a unit that has no steady state, and say why.

It follows the liquid from the raw materials down. A liquid tank keeps the substances of its feed and leaves with its
enthalpy plus the heat; a drum separates its feed at its pressure with that heat; a reactor changes it only within its
stoichiometry. That fixes the liquid that must leave each unit, exactly for tanks and drums and as a largest volume for
reactors. The recorded equation of the outlet of the unit (`_outlet`), read from the published deduction and not written
here, then says whether that flow leaves with a positive liquid level. Whatever is not known is not checked: the solver
still decides, so a plant is refused only for a shown reason.
"""
import functools
import math

from backend.plant_units import DISCHARGE, EQUIPMENT, OUTFLOW, parameter, show
from core.modelo import published_templates as library
from core.termodinamica import derived_bridge as bridge


THIN = 200.     # Pa: about 2 cm of liquid. Closer to the edge than this the solver may fail although a steady state exists.


@functools.lru_cache(maxsize=32)
def _outlet(identity, version, mark):
    """f(data, F, v) of the recorded momentum equation of the outlet path: dF/dt of a vessel without liquid level.

    `F` kg/s leaves and `v` m3/kg is its specific volume. The equation grows with the level, so a steady state with a
    positive level exists exactly when f < 0. `mark` is the fingerprint of the publication."""
    import sympy as sp
    from core.mathematics.dimensions import catalog
    from core.modelo.equation_workbench import build
    model = library.install(identity, version)['model']
    replayed, selection = build(model), model['motores']['derivedExecution']
    quantities = {**catalog(replayed.graph, replayed.units), **replayed.introduced}
    state = next(row for row in selection['states'] if selection['initialValues'].get(row['quantityId']) == OUTFLOW)
    flow, rate = quantities[state['quantityId']], replayed.graph.nodes[state['equationId']].equation.rhs
    closure = {name: next(q for q in rate.atoms(sp.core.function.AppliedUndef) if q.func.__name__.startswith(name))
               for name in ('liquid_volume__', 'phase_v__', 'phase_M__')}
    data = {quantities[q]: sp.Symbol('d_' + str(i)) for i, q in enumerate(selection['parameters'])}
    keys = list(selection['parameters'].values())
    F, v = sp.symbols('F v', positive=True)
    level = sp.diff(rate, closure['liquid_volume__'])
    if sp.diff(level, closure['liquid_volume__']) != 0 or level.is_zero:
        raise ValueError(f'{identity}: the outlet does not depend on the level as expected.')
    empty = rate.subs(closure['liquid_volume__'], 0).subs({flow: F, closure['phase_v__']: v * closure['phase_M__']}).xreplace(data)
    symbols = [data[quantities[q]] for q in selection['parameters']]
    if sp.simplify(empty).free_symbols - {F, v, *symbols}:
        raise ValueError(f'{identity}: the outlet depends on more than its flow, its density and its data.')
    call = sp.lambdify([*symbols, F, v], sp.simplify(empty), 'math')
    # Two keys can name the same datum (gravity of the vessel and of the path).
    return lambda values, flow, volume: call(*[values[k] for k in keys], flow, volume)


def _edge(rate, values, key, flow, volume):
    """The pressure at which `rate` is zero: the recorded equation is linear in it."""
    at = lambda p: rate({**values, key: p}, flow, volume)
    a, b = values[key], values[key] + 1000.
    return a - at(a) * (b - a) / (at(b) - at(a))


def _largest_volume(unit, moles, volumes):
    """The largest liquid volume that the reactions of the unit can make of `moles`, m3/s."""
    import numpy as np
    from scipy.optimize import linprog
    entry = next(iter(unit['model']['motores']['kineticReactions']['volumes'].values()))
    from core.modelo.reaction_definition import coefficient
    keys = [str(c['id']) for c in unit['model']['componentes']]
    nu = np.array([[float(coefficient(r['stoichiometry'][k])) for k in keys] for r in entry['reactions']]).T
    gain, scale = np.asarray(volumes) @ nu, sum(moles)
    # In amounts relative to the feed and volumes relative to the largest molar volume.
    found = linprog(-gain / max(volumes), A_ub=-nu, b_ub=np.asarray(moles) / scale, bounds=[(None, None)] * nu.shape[1])
    return float(np.dot(volumes, moles) - found.fun * scale * max(volumes)) if found.status == 0 else None


def check(plant, chosen, values, raws, findings):
    known = {}

    def feed(sources, species):
        """The entering liquid: flow kg/s, volume m3/s, moles mol/s or None, enthalpy W or None."""
        end = sources[0]['from']
        if 'block' in end:
            return leaving(end['block']) if EQUIPMENT.get(plant.blocks[end['block']]['kind'], {}).get('ports', {}).get(end['port']) != 'vapour' else None
        raw = raws[end['material']]
        if None in (raw['moles'], raw['flow'], raw['temperature'], raw['pressure'], raw.get('molarMass')) or set(raw['moles']) - set(species):
            return None
        total = raw['flow'] / raw['molarMass']
        return {'flow': raw['flow'], 'moles': [total * raw['moles'].get(cas, 0.) for cas in species], 'state': (raw['temperature'], raw['pressure'])}

    def leaving(identity):
        """The liquid that leaves an equipment in steady state, or None when it is not known. Its reasons are added on the way."""
        if identity not in known:
            known[identity] = None          # also for a loop, which has its own finding
            block, unit, sources = plant.blocks[identity], chosen.get(identity), plant.upstream.get(identity, [])
            if unit is not None and len(sources) == 1 and identity in values:
                try:
                    known[identity] = _leaving(block, unit, sources)
                except (bridge.DerivedThermoError, library.PublishedTemplateError):
                    pass                    # no state of the package or no stored deduction: nothing is shown
        return known[identity]

    def _leaving(block, unit, sources):
        species, package = tuple(c['cas'] for c in unit['components']), unit['packages'][0]['id']
        entering = feed(sources, species)
        if entering is None:
            return None
        vessel = parameter(unit, EQUIPMENT[block['kind']]['conditions']['pressure'])
        data = {**{key: float(row['declaracion']['texto']) for key, row in unit['model']['datos'].items()}, **values[block['id']]}
        moles, flow, pressure = entering['moles'], entering['flow'], data[vessel['id']]
        enthalpy = entering.get('enthalpy')
        reference = bridge.phase_caloric(package, species, *entering.get('state', (320., pressure)), moles or [1.] * len(species), liquid_only=unit['unit'] != 'two-phase-drum')
        if 'state' in entering:
            enthalpy = reference['H']
        volumes = reference['v_partial']      # constant liquid volumes of the substances, whatever the temperature
        volume = entering.get('volume') if moles is None else math.fsum(v * n for v, n in zip(volumes, moles))
        out = {'flow': flow, 'moles': moles, 'volume': volume, 'enthalpy': None}
        duty = EQUIPMENT[block['kind']]['conditions'].get('duty')
        if unit['unit'] == 'two-phase-drum':
            if moles is None or enthalpy is None or duty not in values[block['id']]:
                return None
            state = bridge.close_state(package, species, moles, 'PH', pressure, enthalpy + data[duty])
            liquid = [p for p in state.phases if p.kind == 'liquid']
            if len(liquid) != 1:
                return None
            out = {'flow': liquid[0].amount * liquid[0].M, 'moles': [liquid[0].amount * x for x in liquid[0].x], 'volume': state.liquid_volume,
                   'enthalpy': liquid[0].amount * liquid[0].h}
        elif unit['unit'] == 'jacketed-cstr':
            out.update(moles=None, volume=None if moles is None else _largest_volume(unit, moles, volumes))
        elif enthalpy is not None and duty in values[block['id']]:
            out['enthalpy'] = enthalpy + data[duty]
            try:
                bridge.phase_temperature(package, species, moles, pressure, out['enthalpy'], quantity='H', liquid_only=True, check_stability=False)
            except bridge.DerivedThermoError as error:
                if error.code == 'OUT_OF_DOMAIN':
                    lo, hi = bridge.temperature_range(package, species, True)
                    findings.of_block(block, 'wrong', 'outside_package_range', 'conditions.duty',
                                      f'With a heat duty of {show(data[duty], "W")} its liquid would leave the range of the property package, '
                                      f'{show(lo, "K")} to {show(hi, "K")}, so its temperature cannot be calculated. Change the heat duty or the flow.')
                out['enthalpy'] = None
        if out['volume'] is not None and vessel['minimum'] <= pressure <= vessel['maximum']:
            _level(block, unit, vessel, data, out)
        return out

    def _level(block, unit, vessel, data, out):
        rate = _outlet(unit['id'], unit['templateVersion'], unit['certificate']['fingerprint'])
        specific = out['volume'] / out['flow']
        most = _edge(rate, data, vessel['id'], out['flow'], specific)
        if rate(data, out['flow'], specific) < 0:
            if most - data[vessel['id']] < THIN:
                findings.of_block(block, 'note', 'thin_liquid_level', 'conditions.pressure',
                                  f'Its liquid level would be very low, because {show(data[vessel["id"]], "Pa")} is close to the {most / 1e5:.4f} bar that would empty it. '
                                  'The calculation may not find it. A lower pressure or a larger flow gives a normal level.')
            return
        below = next((plant.blocks[row['to']['block']]['name'] for row in plant.connections if row['from']['block'] == block['id'] and row['from']['port'] != 'vapour'), None)
        findings.of_block(block, 'wrong', 'no_liquid_level', 'conditions.pressure',
                          f'Its {show(data[vessel["id"]], "Pa")} would push out more liquid than the {show(out["flow"], "kg/s")} that must leave, against '
                          f'{show(data[DISCHARGE], "Pa")} at the discharge{" into " + below if below else ""}, so it would empty and has no steady state. Lower its pressure to '
                          f'{math.floor((most - THIN) / 100.) / 1e3:.3f} bar or less{", raise the pressure of " + below if below else ""} or feed more.')

    for identity in chosen:
        leaving(identity)
