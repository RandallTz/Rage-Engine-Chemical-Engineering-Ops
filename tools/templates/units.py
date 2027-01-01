"""The units that `tools/templates/publish.py` publishes, one entry for each component set.

An entry names an accepted recorded deduction and says what its declared numbers mean. It adds no
equation and no assumption: the document comes from the shared authoring tools, and the assumptions
that the publication lists are read from its journals. How the number of components varies: the same
recipe is run again for each component set and each result is published under its own id, grouped by
`unit`. Every range below is an engineering choice, checked at both ends by the publishing command.
"""
from copy import deepcopy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for folder in (ROOT, ROOT / 'tests'):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

MIXING_REVIEW = (
    "Independent agent review, 30 December 2026: operations, premises and final state equations read for both ethanol-water units; the outlet momentum and "
    "valve equations evaluated against a separate formula for all four units. Stirrer power is covered by the premise 'Negligible viscous work'. The valve "
    "law is a declared control law, not a balance. Dynamic form not solved separately by the reviewer."
)


def parameter(key, name, minimum, maximum, group, description=''):
    return {'id': key, 'name': name, 'minimum': minimum, 'maximum': maximum, 'group': group, 'description': description}


LIQUID_TEMPERATURE = 'The deduction assumes that the volume holds only liquid: keep it below the bubble temperature.'


def liquid_vessel(owner, species, initial_mass, feed_T, initial_T, largest_section):
    """A small liquid vessel fed at about 1 g/s that drains through a local loss."""
    return [
        parameter('solve.F', 'Feed flow rate', 5e-4, 2e-3, 'operation'),
        parameter('feed.T', 'Feed temperature', *feed_T, 'operation', LIQUID_TEMPERATURE),
        parameter('feed.P', 'Feed pressure', 9e4, 5e5, 'operation', 'Fixes the state of the entering liquid.'),
        parameter(owner + '.pressure', 'Vessel pressure', 9.8e4, 1.05e5, 'operation'),
        parameter('solve.Pout', 'Pressure at the discharge', 9.8e4, 1.05e5, 'operation'),
        parameter('solve.A', 'Vessel cross-section', 1e-3, largest_section, 'geometry'),
        parameter('solve.pipeArea', 'Outlet cross-section', 8e-6, 2e-5, 'geometry'),
        parameter('solve.length', 'Outlet length', 0.1, 0.5, 'geometry', 'Sets the inertia of the outlet liquid. Wall friction is neglected against the local loss.'),
        parameter('solve.K', 'Outlet loss coefficient', 800., 5000., 'geometry'),
        *[parameter(owner + '.mass' + ('' if i == 1 else str(i)), f'Initial mass of {name}', *initial_mass, 'initial') for i, name in enumerate(species, 1)],
        parameter(owner + '.temperature', 'Initial temperature', *initial_T, 'initial', LIQUID_TEMPERATURE),
        parameter('solve.F0', 'Initial outlet flow rate', 1e-4, 2e-3, 'initial')]


HORIZON = {'solve.tf': ('study', 'The time horizon belongs to the study that all units of a flowsheet share.')}
COMMON = {**HORIZON, 'solve.g': ('constant', 'Standard acceleration of gravity.'),
          'solve.z0': ('reference', 'Elevation of the vessel floor. It only shifts the reported elevation of the liquid surface: the vessel drains at its floor.'),
          'scale.mass': ('numerical', 'Scale of the total-mass check; it is no property of the unit.')}
UNUSED = 'Declared by the starting document; no equation of this unit uses it.'


def unused(owner, *more):
    return {key: ('unused', UNUSED) for key in (*(owner + '.' + name for name in (
        'capacity', 'referenceEnergy', 'referenceTemperature', 'minimumTemperature', 'maximumTemperature', 'volume')), 'path.volume', *more)}


LIQUID_LIMITS = ['The unit holds liquid only and forms no vapour. A notice beside the result says when the liquid is above its bubble point; the result is not physical there.',
                 'Constant pure-component liquid volumes with ideal mixing.',
                 'Friction of the outlet wall is neglected; at the ends of the published ranges it reaches a few percent of the local loss.']
RANGE_LIMIT = ('Each end of each range has a tested steady solution with the other values at their defaults. Combinations were not tested; '
               'every data set still passes the complete numerical admission, which may refuse it.')




def dynamic_stop(ends):
    """The liquid level of the default initial state cannot drive the outlet at these ends."""
    return ('A dynamic run that starts from the default initial masses stops in its first second with ' + ends + ': the level is too low '
            'to drive the liquid out against that pressure, and the unit does not represent reverse flow. The steady state exists.')


def heated_tank(names, cas, masses, fractions, feed_T=335., initial_T=335., **more):
    def build():
        import flowsheet_inputs as inputs
        return inputs.author_drum4({**inputs.DRUM4, 'names': names, 'species': cas, 'm0': masses, 'zF': fractions, 'TF': feed_T, 'T0': initial_T, **more})[0]
    return build


def tank(title, names, cas, masses, feed, minimum, maximum):
    return {
        'unit': 'heated-tank', 'title': title, 'build': heated_tank(names, cas, masses, feed),
        'summary': 'A stirred liquid holdup with a given heating or cooling duty and a level-driven outlet. No reaction.',
        'portNames': {'feed': 'Feed', 'liquid': 'Liquid outlet', 'heat': 'Heat duty'},
        'parameters': [*liquid_vessel('drum', names, (0., 2.), (300., 340.), (300., 340.), 5e-2),
                       parameter('solve.Q', 'Heat duty', -60., 30., 'operation', 'Positive heats the liquid; negative cools it.')],
        'feeds': {'feed': (minimum, maximum)},
        'fixed': {**COMMON, **unused('drum', 'solve.kV')},
        'limits': [*LIQUID_LIMITS, 'The feed needs a trace of every substance: the steady solver does not converge when one of them is absent.', RANGE_LIMIT, dynamic_stop('the lowest vessel pressure or the highest discharge pressure')],
        'dynamicStops': ('drum.pressure minimum', 'solve.Pout maximum'),
        'review': 'The same recipe was accepted for four species inside the reactor, drum and reactor flowsheet (F3).'}


def process_tank():
    """The same recorded unit at the size of the two-phase drum, with that drum's energy reference, so that it can feed it."""
    names, both = ('ethanol', 'water'), {'1': 0.05, '2': 0.05}
    small = tank('Heated tank, process size: ethanol and water', names, ('64-17-5', '7732-18-5'), (50., 50.), (0.3, 0.7), both, {'1': 0.95, '2': 0.95})
    small['build'] = heated_tank(names, ('64-17-5', '7732-18-5'), (50., 50.), (0.3, 0.7), 320., 335., feed=0.5, Q=2.5e4, area=0.5, length=1.,
                                 pipeArea=7e-4, loss=16., F0=0.5, formationReference=False)
    changed = {'solve.F': (0.35, 1.), 'feed.T': (300., 335.), 'solve.A': (0.2, 2.), 'solve.pipeArea': (5e-4, 1.2e-3), 'solve.length': (0.5, 5.),
               'solve.K': (10., 30.), 'drum.mass': (0., 400.), 'drum.mass2': (0., 400.), 'solve.F0': (0.05, 1.), 'solve.Q': (-3e4, 5.5e4)}
    for row in small['parameters']:
        if row['id'] in changed:
            row['minimum'], row['maximum'] = changed[row['id']]
    return small


def mixing(kind, size):
    """The recorded mixer or splitter (tests/mixing_inputs.py) with the data of one size."""
    def build():
        import mixing_inputs as inputs
        base, author = (inputs.MIXER, inputs.author_mixer) if kind == 'mixer' else (inputs.SPLITTER, inputs.author_splitter)
        if size == 'small':
            return author(base)[0]
        data = {**base, 'names': ('ethanol', 'water'), 'species': ('64-17-5', '7732-18-5'), 'm0': (50., 50.), 'zF': (0.3, 0.7), 'TF': 320., 'T0': 325., 'area': 0.5,
                'length': 0.5, 'loss': 16., 'formationReference': False, 'friction': inputs.PROCESS_PATH}
        if kind == 'mixer':
            inlet = lambda rate, T: {'rate': rate, 'T': T, 'P': 101325., 'z': (0.3, 0.7)}
            return author({**data, 'feed': 0.25, 'feed2': inlet(0.15, 330.), 'feed3': inlet(0.1, 325.), 'pipeArea': 7e-4, 'F0': 0.5})[0]
        return author({**data, 'm0': (110., 110.), 'feed': 0.5, 'pipeArea': 5e-4, 'pipeArea2': 4.5e-3, 'length2': 0.5, 'loss2': 4., 'F0': 0.35, 'F02': 0.15})[0]
    return build


def liquid_unit(kind, size, names, traces):
    """The publication of a mixer or splitter; `traces`: the smallest fraction of each substance in the feed of a splitter."""
    small, count = size == 'small', len(names)
    flow, held, start, section = ((1e-3, (0., 2.), (300., 340.), (1e-3, 5e-2)) if small else (0.5, (0., 400.), (300., 340.), (0.2, 2.)))
    pressures = (9.8e4, 1.05e5)
    row = lambda key, name, low, high, group, text='': parameter(key, name, low, high, group, text)
    feed = lambda index, name: [row('solve.F' + index, f'{name} flow rate', 0. if kind == 'mixer' else 0.3 * flow, (2. if kind == 'mixer' else 3.) * flow, 'operation'),
                                row(f'feed{index}.T', f'{name} temperature', 300., 345. if small else 370., 'operation', LIQUID_TEMPERATURE),
                                row(f'feed{index}.P', f'{name} pressure', 9e4, 5e5, 'operation', 'Fixes the state of the entering liquid.')]
    around = lambda value, low, high: (low * value, high * value)
    common = [row('drum.pressure', 'Vessel pressure', *pressures, 'operation'),
              row('solve.A', 'Vessel cross-section', *section, 'geometry'),
              *[row('drum.mass' + ('' if i == 1 else str(i)), f'Initial mass of {name}', *held, 'initial') for i, name in enumerate(names, 1)],
              row('drum.temperature', 'Initial temperature', *start, 'initial', LIQUID_TEMPERATURE)]
    path = lambda index, name, area, loss, length: [
        row('solve.Pout' + index, f'Pressure at the discharge{name}', *pressures, 'operation'),
        row('solve.pipeArea' + index, f'Outlet cross-section{name}', *around(area, 0.7, 1.5), 'geometry'),
        *([] if index else [row('solve.length' + index, f'Outlet length{name}', *around(length, 0.5, 2.), 'geometry', 'Sets the inertia of the outlet liquid. Wall friction is neglected against the local loss.')]),
        row('solve.K' + index, f'Outlet loss coefficient{name}', *around(loss, 0.6, 2.), 'geometry'),
        row('solve.F0' + index, f'Initial outlet flow rate{name}', 0.05 * flow, (2. if kind == 'mixer' else 1.4) * flow, 'initial')]
    keys = [str(i) for i in range(1, count + 1)]
    where = 'process size: ethanol and water' if not small else ', '.join(names[:-1]) + ' and ' + names[-1]
    limits = [*LIQUID_LIMITS[:2], 'Friction of the outlet walls is neglected. With the default geometry it is at most 6 % of the local loss at the largest flows; its share grows at small flows, where both losses are small. '
              'It changes the liquid level and the pressure that a control valve takes, not the streams of a steady state.']
    shared = {'build': mixing(kind, size), 'fixed': {**COMMON, **unused('drum')}}
    if kind == 'mixer':
        return {**shared, 'unit': 'liquid-mixer', 'title': f'Mixer{", " if not small else ": "}{where}',
                'summary': 'Two or three liquid streams join in a stirred vessel without heat exchange, with a level-driven outlet. No reaction.',
                'portNames': {'feed': 'Inlet 1', 'feed2': 'Inlet 2', 'feed3': 'Inlet 3', 'liquid': 'Outlet'},
                'parameters': [*feed('', 'Inlet 1'), *feed('2', 'Inlet 2'), *feed('3', 'Inlet 3'), *common,
                               *path('', '', 1.25e-5 if small else 7e-4, 1250. if small else 16., 0.2 if small else 0.5)],
                'feeds': {port: ({k: 0. for k in keys}, {k: 1. for k in keys}) for port in ('feed', 'feed2', 'feed3')},
                'limits': [*limits, 'An inlet may be pure or empty, but the mixture needs a trace of every substance: the steady solver does not converge when one of them is absent.',
                           RANGE_LIMIT, dynamic_stop('the lowest vessel pressure or the highest discharge pressure')],
                'dynamicStops': ('drum.pressure minimum', 'solve.Pout maximum'),
                'review': MIXING_REVIEW}
    return {**shared, 'fixed': {**COMMON, **unused('drum', 'path2.volume'), 'solve.length2': ('constant', 'Outlet length of outlet 2. It only sets the pressure that the control valve takes while the flow changes, and no stream depends on it.')}, 'unit': 'liquid-splitter', 'title': f'Splitter{", " if not small else ": "}{where}',
            'summary': 'Divides a liquid stream in two at a given fraction, without heat exchange. A control valve holds the fraction of the second outlet.',
            'portNames': {'feed': 'Inlet', 'liquid': 'Outlet 1', 'second': 'Outlet 2'},
            'parameters': [*feed('', 'Feed'),
                           row('solve.split', 'Fraction to outlet 2', 0.02, 0.8, 'operation', 'Mass flow of outlet 2 divided by the mass flow of both outlets. For a larger fraction, exchange the outlets.'),
                           row('solve.tau', 'Response time of the control valve', 5., 600., 'operation', 'It has no effect on a steady state.'), *common,
                           *path('', ' of outlet 1', 8.5e-6 if small else 5e-4, 1250. if small else 16., 0.2 if small else 0.5),
                           *path('2', ' of outlet 2', 7e-5 if small else 4.5e-3, 300. if small else 4., 0.1 if small else 0.5)],
            'feeds': {'feed': (dict(zip(keys, traces)), {k: 0.95 if count == 2 else 0.9 for k in keys})},
            'limits': [*limits, 'The vessel must push the liquid of outlet 2 through its control valve: a fraction that needs more pressure than the vessel has is refused.',
                       'The feed needs a trace of every substance: the steady solver does not converge when one of them is absent.', RANGE_LIMIT],
            'review': MIXING_REVIEW, 'dynamicStops': ()}


def cstr():
    from demo02_cstr import frozen_model
    return frozen_model()


def flash():
    from demo02_drum import frozen_model
    return frozen_model()


ESTERIFICATION = ('ethanol', 'acetic acid', 'ethyl acetate', 'water')
CAS4 = ('64-17-5', '64-19-7', '141-78-6', '7732-18-5')
KINETICS = 'Forward and reverse constants were calibrated together against the equilibrium of the package; changing one alone breaks it.'

from fermenter_unit import RATE_RANGE  # the published band of the maximum rate, with its sources

FERMENTATION_MECHANISM = ('A dissociation concentration of the recorded site mechanism, from the printed kinetics of Ghose and Tyagi 1979 (see the unit summary). '
                          'It is not an operating choice: constants fitted to another mechanism do not transfer unchanged, and the declared domain P < C_m follows from it.')


def fermenter():
    from fermenter_unit import frozen_model
    return frozen_model()


FERMENTER_LIMITS = [
    'All the sugar that reacts becomes ethanol and carbon dioxide, so the yield is the theoretical 0.511 g ethanol per g glucose. Real plants run 5 to 10 % '
    'below it, because part of the sugar goes to cells, glycerol and acids.',
    'The yeast is a catalyst at a declared constant concentration folded into the maximum rate: there is no growth balance, no cell component and no solid '
    'phase, so there is no washout and neither the heat nor the sugar that cell growth takes is represented.',
    'The heat of fermentation that the energy balance reports is about 14 % below the published value (-86.9 against -101.28 kJ/mol, Gonzalez-Hernandez et al. '
    '2024). The whole gap is the partial excess enthalpy of ethanol at infinite dilution in water, which UNIFAC Dortmund gives as -3.7 kJ/mol instead of the '
    'measured -11.3 kJ/mol. This is a property limit of the package; do not correct the duty by hand.',
    'The Henry constant of carbon dioxide is measured in pure water (IAPWS G7-04), and the mash is neither pure nor water. Two effects on it are ignored, both '
    'unquantified here. The ethanol, up to about 10 % w/w, raises the solubility of carbon dioxide: the measurements that would settle it (Dalmolin et al. 2006; '
    'Tokunaga 1975) were not available. The dissolved sugar, 10 to 20 % w/w of the mash, lowers it, as any dissolved non-electrolyte does, by taking part of the '
    'water out of the solvent; no measurement of that salting-out for glucose and carbon dioxide was available either. The two move the solubility in opposite '
    'directions and nothing here says that they cancel. So the dissolved carbon dioxide, the vent flow and the vessel pressure carry that assumption, and the '
    'gas is the species whose amount is least certain in this unit.',
    'Dissolved glucose is an ideal solute in mole fraction: that misses the published water activity by 0.03 % at 10 % w/w, 0.16 % at 20 % and 0.53 % at 30 %.',
    'The published kinetic constants hold at 303 to 308 K and the literature record of D-glucose at 293.15 to 313.15 K; the rate carries no temperature factor, '
    'so outside that band the unit is not valid even where it solves. Ten of the range ends do leave it, and the result is still computed there, so they are '
    'named with the vessel temperature they reach: outlet cross-section maximum 295.24 K, maximum rate minimum 298.84 K, outlet loss coefficient minimum '
    '298.98 K, vessel cross-section minimum 299.61 K, mash flow minimum 299.90 K, vessel pressure maximum 300.48 K, mash temperature minimum 301.85 K, both '
    'ends of the sugar range 301.6 and 302.9 K, and mash flow maximum 310.28 K. Read a result at one of those ends as a solved balance with a rate outside its '
    'measured band, not as a prediction. The ranges are kept because they are what the publisher exercises; the Engine does not yet put a notice beside a '
    'result whose temperature leaves a recorded kinetic band, and that is written as pending in the roadmap.',
    'The concentrations of the rate are the amounts of the region over the volume of the region, which holds the withdrawn vapour as well as the liquid; a '
    'reacting volume resolved by phase is a pending extension of the kinetic contract. At the default the vapour is 0.22 % of that volume, which moves the '
    'ethanol, the water and the outlet flow by less than 0.3 % and the temperature by less than 0.05 K, but the leftover sugar by 1.7 %, because it is the '
    'small difference between what is fed and what reacts. Those percentages are the DEFAULT ones: the vapour share grows towards the ends of the ranges, to '
    '1.1 % of the volume at the smallest withdrawal coefficient, and the error grows with it.',
    'A run that starts BELOW saturation has to make the first bubble of carbon dioxide appear, and right at that bubble point the vapour the package '
    'asks for weighs about 1e-12 of the mixture, under a millionth of a mole in 865 000. Two of the 46 range ends (the most water, 20 000 kg, and the least '
    'dissolved carbon dioxide, 5 kg) were stopped there until the package was repaired on 1 January 2027: it now solves for the amount of such a vapour '
    'instead of for its species amounts, and where that amount is below the 1e-12 of the mixture it calls a phase present, the state is the liquid alone '
    'with the amount recorded beside the tangent plane it lowers. The amount agrees to four digits with the first-order bubble-point amount, and the '
    'equality of potentials at the split holds to 7e-16 of R T. What is NOT covered is the mirror case, the last drop of liquid: a vessel driven to '
    'dryness is outside this unit.',
    'The liquid outlet carries the leftover sugar and the dissolved carbon dioxide, so it can only feed units published for these same four species, this same '
    'package and this same formation reference; never the two-species ethanol-water units.',
    'The steady state is not unique. The substrate-inhibition factor makes the rate fall again at high sugar, so these balances '
    'can have more than one root and the solver returns the one its seed reaches: the independent review of 1 January 2027 found '
    'three, at 10.54, 308.09 and 2041.48 kg of sugar, for K_I 100 mol/m3, C_m 1e5 mol/m3, r_max 0.045 mol/(m3 s) and a duty of '
    '-2.0e4 W, by changing only the seed. Every steady result of a model with that factor carries the check '
    'steady.root_depends_on_the_seed saying so. Read a steady state as one root, not as the operating point.',
    'Steady data far from the published ones stop the Newton in its line search rather than converging: a maximum rate at a tenth '
    'of the published value, or near zero, is refused that way. The dynamic run reaches those states; the steady solve does not.',
    'Below about 8 kPa, and now and then in a closed vessel under one atmosphere, the FIRST closure of the vessel can be refused outright with "El '
    'equilibrio ... no se certifica". It happens where the search passes a state with almost no liquid left, holding the sugar and a trace of a volatile: '
    'n = [1, 50, 1.3, 1e-4] mol at 5 kPa is refused at 312 K and answered at 310 K, and the rigid closure of [4, 50, 0.5, 0.09] mol at 295.2895 K and '
    '89 587 Pa is refused. A closure that starts from a previous state (every step of a run after the first) is not affected. The default vessel of this '
    'unit is at 98 to 105 kPa, far from that region, and nothing here repairs it: it is declared so that a vacuum fermentation is not attempted in the '
    'belief that the unit covers it. The equilibrium search of the chemical route (minimise_gibbs) also walks without the declared band held open, so a '
    'path that leaves the band can be refused even when both of its ends are inside it.',
    'A batch fermenter with a time programme is not this unit.',
    RANGE_LIMIT,
]

UNITS = {
    'heated-tank-ethanol-water': tank('Heated tank: ethanol and water', ('ethanol', 'water'), ('64-17-5', '7732-18-5'), (0.2, 0.2), (0.3, 0.7),
                                      {'1': 0.05, '2': 0.05}, {'1': 0.95, '2': 0.95}),
    'heated-tank-ethanol-water-process': process_tank(),
    'heated-tank-esterification': tank('Heated tank: ethanol, acetic acid, ethyl acetate and water', ESTERIFICATION, CAS4,
                                       (0.12, 0.15, 0.12, 0.025), (0.33, 0.33, 0.17, 0.17),
                                       {'1': 0.02, '2': 0.02, '3': 0.001, '4': 0.001}, {k: 0.9 for k in '1234'}),
    'cstr-esterification': {
        'unit': 'jacketed-cstr', 'title': 'Jacketed stirred reactor: ethanol and acetic acid to ethyl acetate and water', 'build': cstr,
        'summary': 'A continuous stirred liquid reactor with reversible esterification, a jacket at a given temperature and a level-driven outlet.',
        'portNames': {'feed': 'Feed', 'product': 'Product', 'jacket': 'Jacket heat'},
        'parameters': [*liquid_vessel('cell', ESTERIFICATION, (0., 2.), (300., 340.), (300., 340.), 2e-2),
                       parameter('jacket.T', 'Jacket temperature', 300., 345., 'operation'),
                       parameter('jacket.UA', 'Jacket conductance (UA)', 0.5, 50., 'operation')],
        'feeds': {'feed': ({'1': 0.125, '2': 0.125, '3': 0., '4': 0.}, {'1': 0.875, '2': 0.875, '3': 0.5, '4': 0.5})},
        'fixed': {**COMMON, **unused('cell', 'solve.kV', 'solve.Q', 'reactingVolume', 'initial1', 'initial2', 'initial3', 'initial4'),
                  **{'molarMass%d' % i: ('constant', 'Molar mass of the species, read by the recorded reaction.') for i in (1, 2, 3, 4)},
                  **{k: ('kinetics', KINETICS) for k in ('forwardRate', 'reverseRate', 'activation', 'reverseActivation', 'rateTemperature')}},
        'limits': [*LIQUID_LIMITS, 'The rate constants are a demonstration calibration, not measured kinetics.', RANGE_LIMIT,
                   dynamic_stop('the lowest vessel pressure or the highest discharge pressure')],
        'dynamicStops': ('cell.pressure minimum', 'solve.Pout maximum'),
        'review': 'The deduction was accepted as the continuous reactor of Demo 0.2.'},
    'two-phase-drum-ethanol-water': {
        'unit': 'two-phase-drum', 'title': 'Two-phase drum: ethanol and water', 'build': flash,
        'summary': 'A heated drum with vapour and liquid in equilibrium, a vapour withdrawal proportional to the vapour holdup and a level-driven liquid outlet.',
        'portNames': {'feed': 'Feed', 'vapour': 'Vapour outlet', 'liquid': 'Liquid outlet', 'heat': 'Heat duty'},
        'parameters': [
            parameter('solve.F', 'Feed flow rate', 0.35, 1., 'operation'),
            parameter('feed.T', 'Feed temperature', 300., 350., 'operation'),
            parameter('feed.P', 'Feed pressure', 1.5e5, 5e5, 'operation', 'Fixes the state of the entering stream.'),
            parameter('drum.pressure', 'Drum pressure', 9.5e4, 1.03e5, 'operation'),
            parameter('solve.Pout', 'Pressure at the liquid discharge', 1e5, 1.08e5, 'operation'),
            parameter('solve.Q', 'Heat duty', 1e5, 5e5, 'operation'),
            parameter('solve.kV', 'Vapour withdrawal coefficient', 0.1, 2., 'operation', 'Molar vapour outflow for each mole of vapour in the drum.'),
            parameter('solve.A', 'Drum cross-section', 0.2, 2., 'geometry'),
            parameter('solve.pipeArea', 'Outlet cross-section', 5e-4, 1.2e-3, 'geometry'),
            parameter('solve.length', 'Outlet length', 1., 20., 'geometry'),
            parameter('solve.K', 'Outlet loss coefficient', 2., 30., 'geometry'),
            parameter('solve.fD', 'Darcy friction factor of the outlet', 0.01, 0.05, 'geometry'),
            parameter('drum.mass', 'Initial mass of ethanol', 1., 200., 'initial'),
            parameter('drum.mass2', 'Initial mass of water', 10., 400., 'initial'),
            parameter('drum.temperature', 'Initial temperature', 295., 345., 'initial'),
            parameter('solve.F0', 'Initial liquid outlet flow rate', 0.05, 1., 'initial')],
        'feeds': {'feed': ({'1': 0.02, '2': 0.4}, {'1': 0.6, '2': 0.98})},
        'fixed': {**COMMON, **unused('drum')},
        'limits': ['The vapour leaves through a proportional withdrawal at the given drum pressure; there is no valve or pressure control.', RANGE_LIMIT,
                   dynamic_stop('the lowest drum pressure or the highest discharge pressure')],
        'dynamicStops': ('drum.pressure minimum', 'solve.Pout maximum'),
        'review': 'The deduction was accepted as the flash drum of Demo 0.2.'},
    'fermenter-glucose-ethanol': {
        'unit': 'fermenter', 'title': 'Continuous fermenter: dissolved sugar to ethanol and carbon dioxide', 'build': fermenter,
        'summary': 'A well-mixed continuous fermenter: glucose dissolved in water becomes ethanol and carbon dioxide in the liquid, the carbon dioxide leaves '
                   'with the vapour withdrawal, and the liquid outlet is driven by the level through a path. The rate saturates in the sugar, is inhibited by '
                   'an excess of it and stops at a declared ethanol concentration; the yeast is a catalyst at a declared constant concentration.',
        'portNames': {'feed': 'Mash feed', 'vapour': 'Carbon dioxide vent', 'liquid': 'Beer outlet', 'cooling': 'Cooling duty'},
        'parameters': [
            parameter('solve.F', 'Mash flow rate', 0.4, 0.7, 'operation', 'Below 0.4 kg/s the steady Newton of the publisher finds no admissible step: the residence time is '
                      'long enough for the ethanol to approach the concentration at which the rate stops, and the steady state is very stiff there.'),
            parameter('feed.T', 'Mash temperature', 300., 306., 'operation'),
            parameter('feed.P', 'Mash pressure', 1.5e5, 5e5, 'operation', 'Fixes the state of the entering stream.'),
            parameter('fermenter.pressure', 'Vessel pressure', 9.8e4, 1.05e5, 'operation'),
            parameter('solve.Pout', 'Pressure at the liquid discharge', 1e5, 1.05e5, 'operation'),
            parameter('solve.Q', 'Cooling duty', -2.9e4, -2.05e4, 'operation', 'Negative removes the heat of fermentation; the temperature follows from the balance. '
                      'The range is the one that keeps the vessel inside the 303 to 308 K where the published kinetic constants hold: at the default mash and flow it '
                      'gives 303.3 to 307.8 K.'),
            parameter('solve.kV', 'Vapour withdrawal coefficient', 0.1, 2., 'operation', 'Molar vapour outflow for each mole of vapour in the vessel.'),
            parameter('solve.rateMaximum', 'Maximum volumetric rate', RATE_RANGE[0], RATE_RANGE[1], 'operation',
                      'The declared cell concentration times the measured maximum specific productivity, as glucose consumed per unit reacting volume. '
                      'The published band spans 5 to 15 kg cells per m3 and 1.8 to 2.7 g ethanol per g cell and hour.'),
            parameter('solve.A', 'Vessel cross-section', 10., 40., 'geometry'),
            parameter('solve.pipeArea', 'Outlet cross-section', 8e-4, 2e-3, 'geometry', 'Below 8e-4 m2 the liquid level needed to drive the outlet grows beyond what the '
                      'steady Newton reaches from the published initial state.'),
            parameter('solve.length', 'Outlet length', 2., 10., 'geometry'),
            parameter('solve.K', 'Outlet loss coefficient', 30., 150., 'geometry'),
            parameter('solve.fD', 'Darcy friction factor of the outlet', 0.02, 0.035, 'geometry'),
            parameter('fermenter.mass', 'Initial mass of ethanol', 500., 2000., 'initial'),
            parameter('fermenter.mass2', 'Initial mass of water', 10000., 20000., 'initial'),
            parameter('fermenter.mass3', 'Initial mass of glucose', 100., 2500., 'initial'),
            parameter('fermenter.mass4', 'Initial mass of carbon dioxide', 5., 40., 'initial'),
            parameter('fermenter.temperature', 'Initial temperature', 303., 308., 'initial'),
            parameter('solve.F0', 'Initial liquid outlet flow rate', 0.2, 0.8, 'initial')],
        # A mash between 10 and 20 % w/w of sugar, in the molar basis of the document: 0.010989 and 0.024384.
        # The bounds of the water are the fractions that those two ends leave for it, so that moving the sugar to
        # either end keeps every other species inside its own range, which is what the publisher requires.
        'feeds': {'feed': ({'1': 0., '2': 0.9753975777070863, '3': 0.010989, '4': 0.},
                           {'1': 0.005, '2': 0.9887895788155003, '3': 0.024384, '4': 0.001})},
        'fixed': {**COMMON, **unused('fermenter'),
                  **{'molarMass%d' % i: ('constant', 'Molar mass of the species as the package reads it, rounded so that the stoichiometry conserves mass exactly.') for i in (1, 2, 3, 4)},
                  'solve.halfSaturation': ('kinetics', FERMENTATION_MECHANISM),
                  'solve.substrateInhibition': ('kinetics', FERMENTATION_MECHANISM),
                  'solve.ethanolMaximum': ('kinetics', 'The ethanol concentration at which production stops completely (114 g/L, Ghose and Tyagi 1979). It is the '
                                                       'declared domain of the rate, not an operating choice.')},
        'limits': FERMENTER_LIMITS,
        'dynamicStops': (),
        'review': 'Independently reviewed four times (31 December 2026 and 1 January 2027), last at 9e37aa4b, where the steady and the dynamic solutions were '
                  'reproduced from the reviewer own equations and the deduction, the kinetic layer and the incipient-vapour repair were accepted; the repairs '
                  'asked for at each round, the last three included (a liquid trial outside the band, the converged vapour composition of a trace gas, and '
                  'these limits), are in the commits that follow it.'},
    'mixer-ethanol-water-process': liquid_unit('mixer', 'process', ('ethanol', 'water'), None),
    'mixer-esterification': liquid_unit('mixer', 'small', ESTERIFICATION, None),
    'splitter-ethanol-water-process': liquid_unit('splitter', 'process', ('ethanol', 'water'), (0.05, 0.05)),
    'splitter-esterification': liquid_unit('splitter', 'small', ESTERIFICATION, (0.02, 0.02, 0.001, 0.001)),
}


# --- the units of a distillation column ---------------------------------------------------------------------------------
# A column is an assembly of these two (published-assemblies/, tools/templates/publish_assembly.py). Its connections replace
# the declared state of the inner inlets, so the numbers of that state are fixed here: they only make each unit complete alone.

COLUMN_REVIEW = 'Pending. The stage repeats the operations of the accepted column of Demo 0.2; the condenser repeats those of the accepted splitter.'
INNER = 'Declared state of an inlet that a column always connects; the connection replaces it. It is a stable single phase at every composition.'


def column_stage():
    import column_inputs
    row = parameter
    return {
        'unit': 'column-stage', 'title': 'Equilibrium stage of a column: ethanol and water', 'build': lambda: column_inputs.author_stage()[0],
        'summary': 'One stage of a distillation column: a feed, the liquid from above and the vapour from below meet, and the vapour and liquid that leave are in equilibrium. '
                   'With a heat duty and no vapour from below it is the reboiler.',
        'portNames': {'feed': 'Feed', 'liquidIn': 'Liquid from above', 'vapourIn': 'Vapour from below', 'vapour': 'Vapour', 'liquid': 'Liquid', 'heat': 'Heat duty'},
        'parameters': [
            row('solve.F', 'Feed flow rate', 0., 1., 'operation'),
            row('feed.T', 'Feed temperature', 300., 375., 'operation', 'Up to the boiling point of water at the highest pressure of the units that can feed a column.'),
            row('feed.P', 'Feed pressure', 9e4, 5e5, 'operation', 'Fixes the state of the entering liquid.'),
            row('solve.liquidInletRate', 'Liquid from above', 0.02, 3., 'operation'),
            row('solve.vapourInletRate', 'Vapour from below', 0., 2., 'operation'),
            row('solve.Q', 'Heat duty', 0., 2e6, 'operation', 'Zero for a tray; positive for the reboiler.'),
            row('stage.pressure', 'Stage pressure', 9.9e4, 1.03e5, 'operation'),
            row('solve.Pout', 'Pressure at the liquid discharge', 1e5, 1.05e5, 'operation'),
            row('solve.kV', 'Vapour withdrawal coefficient', 0.1, 5., 'operation', 'Molar vapour outflow for each mole of vapour in the stage. It sets the vapour holdup and no stream of a steady state.'),
            row('solve.A', 'Stage cross-section', 0.1, 2., 'geometry'),
            row('solve.pipeArea', 'Downcomer cross-section', 2e-3, 5e-3, 'geometry'),
            row('solve.length', 'Downcomer length', 0.3, 3., 'geometry'),
            row('solve.K', 'Downcomer loss coefficient', 8., 30., 'geometry'),
            row('solve.fD', 'Darcy friction factor of the downcomer', 0.01, 0.05, 'geometry'),
            row('stage.mass', 'Initial mass of ethanol', 5., 100., 'initial'),
            row('stage.mass2', 'Initial mass of water', 20., 400., 'initial'),
            row('stage.temperature', 'Initial temperature', 345., 362., 'initial'),
            row('solve.F0', 'Initial liquid flow rate', 0.02, 4., 'initial')],
        'feeds': {'feed': ({'1': 0., '2': 0.05}, {'1': 0.95, '2': 1.})},
        'fixed': {**COMMON, **unused('stage'), **{f'{port}.{key}': ('constant', INNER) for port in ('liquidIn', 'vapourIn') for key in 'TP'}},
        'limits': ['The vapour leaves in proportion to the vapour in the stage, at the given pressure: the stages of a column work at one pressure, without a pressure drop.',
                   'Liquid and vapour that leave are in equilibrium: a real tray needs an efficiency, which is not included.',
                   'The composition of the two inner inlets is fixed in the unit alone; a column connects them.', RANGE_LIMIT],
        'dynamicStops': ('solve.Pout maximum',), 'review': COLUMN_REVIEW}


def total_condenser():
    import column_inputs
    row = parameter
    around = lambda value, low, high: (low * value, high * value)
    return {
        'unit': 'total-condenser', 'title': 'Total condenser and reflux drum: ethanol and water', 'build': lambda: column_inputs.author_condenser()[0],
        'summary': 'Condenses a vapour completely, holds the liquid at a given temperature and divides it in reflux and distillate at a given fraction.',
        'portNames': {'feed': 'Vapour', 'liquid': 'Reflux', 'second': 'Distillate', 'heat': 'Heat duty'},
        'parameters': [
            row('solve.F', 'Vapour flow rate', 0.05, 2., 'operation'),
            row('solve.TR', 'Reflux temperature', 300., 359., 'operation', 'It must be below the boiling point of the distillate; otherwise vapour accumulates and there is no steady state.'),
            row('solve.split', 'Fraction to the distillate', 0.02, 0.8, 'operation', 'Mass flow of the distillate divided by the condensed flow: 1/(1 + reflux ratio).'),
            row('solve.gain', 'Gain of the temperature control', 5e3, 1e5, 'operation', 'It has no effect on a steady state.'),
            row('solve.tau', 'Response time of the control valve', 5., 600., 'operation', 'It has no effect on a steady state.'),
            row('drum.pressure', 'Condenser pressure', 9.9e4, 1.03e5, 'operation'),
            row('solve.Pout', 'Pressure at the reflux discharge', 1e5, 1.05e5, 'operation'),
            row('solve.Pout2', 'Pressure at the distillate discharge', 9.8e4, 1.02e5, 'operation'),
            row('solve.A', 'Drum cross-section', 0.2, 2., 'geometry'),
            *[row('solve.pipeArea' + i, f'{name} line cross-section', *around(area, 0.7, 1.5), 'geometry') for i, name, area in (('', 'Reflux', 1e-3), ('2', 'Distillate', 6e-3))],
            row('solve.length', 'Reflux line length', 0.25, 1., 'geometry', 'Sets the inertia of the reflux. Wall friction is neglected against the local loss.'),
            *[row('solve.K' + i, f'{name} line loss coefficient', *around(loss, 0.6, 2.), 'geometry') for i, name, loss in (('', 'Reflux', 24.), ('2', 'Distillate', 4.))],
            row('drum.mass', 'Initial mass of ethanol', 20., 400., 'initial'),
            row('drum.mass2', 'Initial mass of water', 2., 200., 'initial'),
            row('drum.temperature', 'Initial temperature', 300., 350., 'initial'),
            row('solve.F0', 'Initial reflux flow rate', 0.01, 0.7, 'initial'),
            row('solve.F02', 'Initial distillate flow rate', 0.005, 0.3, 'initial')],
        'feeds': {'feed': ({'1': 0.05, '2': 0.05}, {'1': 0.95, '2': 0.95})},
        'fixed': {**COMMON, **unused('drum', 'path2.volume', 'solve.kV', 'solve.Q'), 'feed.T': ('constant', INNER), 'feed.P': ('constant', INNER),
                  'solve.length2': ('constant', 'Length of the distillate line. It only sets the pressure that the control valve takes while the flow changes, and no stream depends on it.')},
        'limits': ['It condenses everything: there is no vapour outlet. A reflux temperature at or above the boiling point of the distillate has no steady state.',
                   'The coolant is not modelled: the duty is a result, and no coolant temperature or area is checked.', RANGE_LIMIT],
        'dynamicStops': ('solve.Pout maximum',), 'review': COLUMN_REVIEW}


UNITS.update({'column-stage-ethanol-water': column_stage(), 'total-condenser-ethanol-water': total_condenser()})

INITIALIZATION = {'dynamic': 'Starts from the parameters of the group "initial"; the enthalpy follows from the package at the initial temperature, pressure and masses.',
                  'steady': 'Damped Newton with continuation from that initial state, on the same equations with their accumulation set to zero.'}


def _assumptions(model):
    """What the journals record, in their own words: titles of the operations and reasons of the relations and premises."""
    rows = []

    def add(family, volume, text):
        row = {'family': family, 'volume': volume, 'text': text}
        if text and row not in rows:
            rows.append(row)
    engines = model['motores']
    for name, family in (('materialDerivation', 'matter'), ('energyDerivation', 'energy'), ('momentumDerivation', 'momentum'), ('thermodynamicDerivation', 'thermodynamics')):
        for volume, entry in engines[name]['volumes'].items():
            for operation in entry['operations']:
                add(family, volume, operation.get('title'))
    for operation in engines['equationWorkbench']['operations']:
        if operation['kind'] in ('declare_relation', 'declare_domain'):
            add(operation.get('family'), None, operation.get('reason'))
    return rows


def content(identity, version='1'):
    """The publication of one unit, before its certificate."""
    from core.compilador.derived import source_signature
    from core.modelo.equation_workbench import build
    spec = UNITS[identity]
    model = deepcopy(spec['build']())
    model.update(id=identity, nombre=spec['title'])
    model['template'].update(id=identity, templateVersion=version)
    selection = model['motores']['derivedExecution']
    if source_signature(model, build(model)) != selection['sourceSignature']:
        raise SystemExit(f'{identity}: the deduction no longer has the signature that its selection was made for.')
    data = model['datos']
    streams = {s['id']: s for s in model['corrientes']}
    ports = {p['id']: p for p in model['template']['ports']}
    return {
        'id': identity, 'templateVersion': version, 'unit': spec['unit'], 'title': spec['title'], 'summary': spec['summary'], 'model': model,
        'components': [{'id': str(c['id']), 'name': c['nombre'], 'cas': c['identidadQuimica']['cas']} for c in model['componentes']],
        'packages': [deepcopy(p['modelo']) for p in model['termodinamica']['paquetes']],
        'phaseSets': [{'volume': v['id'], 'policy': deepcopy(v['termodinamica']['politica'])} for v in model['volumenes'] if v['termodinamica']['tipo'] == 'equilibrio'],
        'modes': ['dynamic', 'steady'],
        'ports': [{'id': p['id'], 'name': spec['portNames'][p['id']], 'kind': p['kind'], 'direction': p['direction'],
                   'phase': {'liquido': 'liquid', 'vapor': 'vapour'}.get(p.get('donorPhase')), 'variables': deepcopy(p['variables'])} for p in ports.values()],
        'parameters': [{**row, 'unit': data[row['id']]['declaracion']['unidad'], 'default': float(data[row['id']]['declaracion']['texto'])} for row in spec['parameters']],
        'feeds': [{'port': key, 'name': spec['portNames'][key], 'minimum': low, 'maximum': high,
                   'basis': streams[ports[key]['boundary']['id']]['estadoExterior']['composicion']['base'],
                   'default': deepcopy(streams[ports[key]['boundary']['id']]['estadoExterior']['composicion']['fracciones'])}
                  for key, (low, high) in spec['feeds'].items()],
        'fixedData': [{'id': key, 'value': data[key]['declaracion']['texto'], 'unit': data[key]['declaracion']['unidad'], 'kind': kind, 'reason': reason}
                      for key, (kind, reason) in spec['fixed'].items()],
        'assumptions': _assumptions(model), 'initialization': dict(INITIALIZATION), 'limits': list(spec['limits'])}
