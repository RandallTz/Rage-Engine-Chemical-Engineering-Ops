"""A drawn distillation column as an assembly of published units (docs/contracts/plant-document.md, "Distillation column").

The assembly has two units: the equilibrium stage and the total condenser with its reflux drum. A column of N stages is N of the first
and one of the second. Stages are counted from the top; the last one is the reboiler, and the condenser is not counted.

- `design` finds the column before the run with `backend.stage_column`: the duty of the reboiler for the given specification, the
  temperature of the reflux, and the values where the solver starts;
- `parts` writes its instances and connections for the flowsheet, and `start` where each one begins;
- `seen` reads the solved stages back as one equipment.

No result of a plant comes from here: the Engine solves the published units.
"""
from collections import OrderedDict
from functools import lru_cache
import math
import re

import numpy as np

from backend import plant_recorded as recorded, stage_column
from backend.plant_units import discharge, instance_data, parameter, show
from core.termodinamica import derived_bridge as bridge

UNIT = 'distillation-column'
SUBCOOLING = 0.1        # K. A liquid exactly at its boiling point can hold any amount of vapour, so the reflux leaves just below it.
FED, STAGES, FEED_STAGE, PRESSURE = 'solve.F', 'column.stages', 'column.feedStage', 'column.pressure'
REFLUX, DUTY, DISTILLATE, PURITY = 'column.refluxRatio', 'column.duty', 'column.distillate', 'column.purity'
GIVEN = (DUTY, DISTILLATE, PURITY)      # one of them, besides the reflux ratio
LIGHT = 0               # the component whose purity is given: the first of the assembly

# The size of a stage and the vapour inside it change no stream of a steady state, only what the stage holds. So they are chosen, inside the
# published ranges, for the Engine to be able to solve: little vapour makes the equations of a long column badly conditioned (with 0.1 it is
# ten times better than with the default 1), and a small vessel holds too little of a substance that has almost disappeared.
WITHDRAWAL = 0.1        # 1/s
LARGE = {'solve.A': 2., 'solve.pipeArea': 2e-3, 'solve.K': 30.}
LITTLE, LEAST_HELD = 1e-4, 1.5e-6     # kg of a substance in a stage. The Engine stops at 1e-8 of its scale, which is at most 100 kg in the published stage.
                        # With less than LITTLE the vessel is the large one; with less than LEAST_HELD in it, the column is refused.


class NoColumn(ValueError):
    """There is no such column, with the condition to change and the reason in words."""
    def __init__(self, field, message, code='column_not_possible'):
        super().__init__(message)
        self.field, self.code = field, code


class Properties:
    """The property package at one pressure, as `stage_column` asks for it."""
    def __init__(self, package, species, pressure):
        self.package, self.species, self.P = package, species, pressure
        self.system = bridge._system(package, species)
        self.index = list(range(len(species)))

    def ln_k(self, T, x):
        return np.asarray(self.system.lv_ln_k(T, self.P, np.asarray(x, float), self.index))

    def liquid(self, T, x):
        return bridge.phase_caloric(self.package, self.species, T, self.P, list(x))['H'] / float(sum(x))

    def vapour(self, T, y):
        return bridge.phase_caloric(self.package, self.species, T, self.P, list(y), phase='vapor')['H'] / float(sum(y))

    def bubble(self, x):
        T = bridge.bubble_temperature(self.package, self.species, list(x), self.P)
        if T is None:
            raise ValueError('The property package gives no boiling point.')
        # `bubble_temperature` is good to some thousandths of a kelvin; the stages need the exact equilibrium of `ln_k`.
        x = np.asarray(x, float) / float(sum(x))
        excess = lambda at: math.log(float(np.exp(self.ln_k(at, x)) @ x))
        for _ in range(8):
            step = excess(T) * 2e-3 / (excess(T + 1e-3) - excess(T - 1e-3))
            T -= step
            if abs(step) < 1e-9:
                break
        return float(T)


@lru_cache(maxsize=64)
def azeotrope(package, species, pressure):
    return stage_column.azeotrope(Properties(package, species, pressure), LIGHT)


def _molar(package, species, purity):
    """kg/mol of a distillate with that mole fraction of the light substance. Only two substances are published."""
    weights = bridge.molar_masses(package, species, True)
    return purity * weights[LIGHT] + (1. - purity) * weights[1 - LIGHT]


@lru_cache(maxsize=64)
def _solved(*asked):
    """The profile, or the reason why there is none, which is also kept: a plant is checked again after every change of its drawing."""
    try:
        return _solve(*asked)
    except stage_column.ColumnError as error:
        return error.with_traceback(None)


def _solve(package, species, pressure, stages, feed_stage, reflux, moles, enthalpy, kind, value, least, near=None):
    properties = Properties(package, species, pressure)
    column = stage_column.Column(stages, feed_stage, np.array(moles), enthalpy, reflux, SUBCOOLING)
    if kind == DUTY:
        return stage_column.with_reboiler_heat(column, properties, value)
    if kind == PURITY:
        return stage_column.with_purity(column, properties, value, LIGHT, least=least / _molar(package, species, value))
    return stage_column.with_distillate(column, properties, value, bridge.molar_masses(package, species, True), near)


def distillate_in_recycle(unit, data, light, rich, profile):
    """`stage_column.distillate_for` of a column whose feed depends on its products, in kg/s. `light`: mol/s of the light substance that enter the plant;
    `rich(kg/s)`: the purity once the recycle is closed, and `profile(kg/s)` that column or None. None when a purity that no column passes is asked, which `design` explains."""
    species, package, purity = tuple(c['cas'] for c in unit['components']), unit['packages'][0]['id'], data[PURITY]
    limit = azeotrope(package, species, data[PRESSURE])
    if limit is not None and purity >= limit or not light > 0:
        return None
    return stage_column.distillate_for(purity, rich, 0.7 * light / purity * _molar(package, species, purity), parameter(unit, DISTILLATE)['minimum'],
                                       lambda amount: (found := profile(amount)) is not None and _largest(unit, found))


def _largest(unit, profile):
    """Whether its flows or its heat duty are at the maximum of the published units or above it: a larger distillate has more of them."""
    weights = np.array(bridge.molar_masses(unit['packages'][0]['id'], tuple(c['cas'] for c in unit['components']), True))
    stage, vapour = unit['units']['stage'], profile.vapour @ weights
    return any(value >= parameter(piece, key)['maximum'] for piece, key, value in (
        (stage, 'solve.F0', max(profile.liquid @ weights)), (stage, 'solve.vapourInletRate', max(vapour)), (unit['units']['condenser'], 'solve.F', vapour[0]),
        (stage, 'solve.Q', profile.reboiler_heat)))


def design(unit, data, moles, enthalpy, names, near=None):
    """The profile of the column for {cas: mol/s} that enter with that enthalpy [W, reference of the package]. `near`: the one of a similar column, to begin there."""
    species, package = tuple(moles), unit['packages'][0]['id']
    kind = next((key for key in GIVEN if key in data), None)
    if kind is None or not {STAGES, FEED_STAGE, REFLUX} <= data.keys():
        return None
    n, pressure, value = tuple(moles.values()), data[PRESSURE], data[kind]
    if not all(v > 0 for v in n):
        raise NoColumn('connections', 'Its feed needs at least a trace of every substance that it works with.')
    weights = np.array(bridge.molar_masses(package, species, True))
    z, light, percent = n[LIGHT] / sum(n), names[LIGHT], lambda v: f'{100 * v:.1f} % in moles'
    if kind == PURITY:
        limit = azeotrope(package, species, pressure)
        if limit is not None and z >= limit:
            raise NoColumn(kind, f'Its feed is already at the azeotrope, {percent(limit)} of {light}, or above it. A purity cannot be asked: give its heat duty or its distillate flow rate.')
        if limit is not None and value >= limit:
            raise NoColumn(kind, f'{percent(value)} of {light} cannot be reached by distillation at {show(pressure, "Pa")}: at {percent(limit)} the vapour and the liquid have the same composition '
                                 '(the azeotrope), and no number of stages goes past it. Ask for less.', 'azeotrope')
        if value <= z:
            raise NoColumn(kind, f'Its feed already has {percent(z)} of {light}. Ask for a richer distillate.')
    if kind == DISTILLATE and value >= float(weights @ n) * (1. - 1e-9):        # the same flow, to the rounding of its sum
        raise NoColumn(kind, f'It is fed with {show(float(weights @ n), "kg/s")}, so its distillate must be smaller than that.')
    try:
        asked = package, species, pressure, int(data[STAGES]), int(data[FEED_STAGE]), data[REFLUX], n, enthalpy, kind, value, parameter(unit, DISTILLATE)['minimum']
        found = _solved(*asked) if near is None else _solve(*asked, near)
        if isinstance(found, stage_column.ColumnError):
            raise found
        return found
    except stage_column.ColumnError as error:
        near = f' About {show(error.detail["limit"], "W")} is the limit.' if 'limit' in error.detail else ''
        text = {'dry_top': 'This heat duty does not bring vapour to the top: the feed takes it to reach its boiling point. Give more heat.' + near,
                'dry_bottom': 'This heat duty evaporates all the liquid, so nothing would leave at the bottom. Give less heat or a larger reflux ratio.' + near,
                'purity': f'With these stages and this reflux ratio its distillate reaches at most {percent(math.floor(1e3 * error.detail.get("best", 0.)) / 1e3)} of {light}, whatever the heat and the distillate. Add stages, raise the reflux ratio or ask for less.',
                }.get(error.code, 'No steady state was found for these conditions. Change the reflux ratio, the stages or what is asked of the distillate.')
        raise NoColumn(kind, text, 'purity_not_reached' if error.code == 'purity' else 'column_not_possible') from error


def not_in_recycle(names, best=None):
    """Why a purity was not met by a column whose products come back to it."""
    if best is None:
        return ('No column with this purity was found with the liquid that comes back to it. That does not prove that there is none, because its feed changes with its distillate. '
                'Give its distillate flow rate instead: the calculation then tells the purity.')
    return (f'With these stages, this reflux ratio and what comes back to it, its distillate reaches at most {100 * math.floor(1e3 * best) / 1e3:.1f} % in moles of {names[LIGHT]}. '
            'Add stages, raise the reflux ratio, change the recycle or ask for less.')


def range_before(unit, data, profile, names):
    """Why the published units stop before a purity that a column in a recycle does not have yet with its largest distillate that was tried; None when that is not the reason."""
    purity, beyond = float(profile.y[0, LIGHT]), outside(unit, data, profile, names)
    if purity >= data[PURITY] or not beyond or not _largest(unit, profile):
        return None
    weights = np.array(bridge.molar_masses(unit['packages'][0]['id'], tuple(c['cas'] for c in unit['components']), True))
    return (f'The published units do not reach this purity with what comes back to it. With {show(float(profile.distillate @ weights), "kg/s")} of distillate it would have '
            f'{100 * math.floor(1e3 * purity) / 1e3:.1f} % in moles of {names[LIGHT]}, and that is already out of range. {beyond[0][1]}')


def twice(unit, data, profile, names):
    """What to say when another column gives the same purity with less distillate; None when there is none that can be calculated."""
    other = profile.evidence.get('other') if PURITY in data else None
    if other is None or outside(unit, data, other, names):
        return None
    weights = np.array(bridge.molar_masses(unit['packages'][0]['id'], tuple(c['cas'] for c in unit['components']), True))
    amount = lambda p: f'{show(float(p.distillate @ weights), "kg/s")} of distillate and {show(p.reboiler_heat, "W")} in the reboiler'
    return (f'Two columns give this purity: one with {amount(profile)}, and one with {amount(other)}. The one with more distillate is calculated. '
            'For the other one, give its distillate flow rate instead of the purity.')


def outside(unit, data, profile, names):
    """[(field, message)] of the inner flows that leave the ranges of the two published units: the first one to correct."""
    stage, condenser = unit['units']['stage'], unit['units']['condenser']
    weights = np.array(bridge.molar_masses(unit['packages'][0]['id'], tuple(c['cas'] for c in unit['components']), True))
    liquid, vapour = profile.liquid @ weights, profile.vapour @ weights
    reflux = float(profile.reflux @ weights)
    flows, others = [], []

    def check(piece, key, values, what, field, advice, out=flows):
        row = parameter(piece, key)
        for value in (min(values), max(values)):
            if not row['minimum'] * (1 - 1e-9) <= value <= row['maximum'] * (1 + 1e-9):
                times = value / row['maximum'] if value > row['maximum'] else row['minimum'] / value if value > 0 and row['minimum'] > 0 else math.inf
                out.append((times, field, f'{what} would be {show(value, row["unit"])}. The published unit covers {show(row["minimum"], row["unit"])} to {show(row["maximum"], row["unit"])}. {advice}'))
                return
    size = 'Change the reflux ratio or the size of the feed.'
    check(stage, 'solve.liquidInletRate', (reflux, *map(float, liquid[:-1])), 'The liquid inside the column', REFLUX, size)
    check(stage, 'solve.F0', tuple(map(float, liquid)), 'The liquid that leaves a stage', REFLUX, size)
    if len(vapour) > 1:
        check(stage, 'solve.vapourInletRate', tuple(map(float, vapour[1:])), 'The vapour inside the column', REFLUX, size)
    check(condenser, 'solve.F', (float(vapour[0]),), 'The vapour that reaches the condenser', REFLUX, size)
    check(stage, 'solve.Q', (profile.reboiler_heat,), 'The heat duty of the reboiler', next(k for k in GIVEN if k in data), 'Change what is asked of the distillate, or feed less.')
    check(condenser, 'solve.TR', (profile.reflux_temperature,), 'The temperature of the reflux', next(k for k in GIVEN if k in data),
          f'The distillate has too little {names[LIGHT]}: take less of it.', others)
    # One reason, said once: a distillate with too little of the light substance first, and then the worst flow, since all of them and the duty grow together.
    return [row[1:] for row in others or sorted(flows, key=lambda row: -row[0])[:1]]


def _held(unit, data, profile, j):
    """({datum: value} of the size of stage j, its rows for the start) with enough of each substance, or None when no published size holds it."""
    stage, weights = unit['units']['stage'], np.array(bridge.molar_masses(unit['packages'][0]['id'], tuple(c['cas'] for c in unit['components']), True))
    P, last = data[PRESSURE], j == len(profile.T) - 1
    given = {'stage.pressure': P, 'solve.Pout': data.get(discharge('liquid'), P) if last else P}
    for size in ({}, LARGE):
        values = {**given, **size, 'solve.kV': WITHDRAWAL}
        row = _inside(stage, values, float(profile.liquid[j] @ weights), profile.liquid[j], float(profile.T[j]), profile.vapour[j])
        if min(row[0]['masses'].values()) >= (LEAST_HELD if size else LITTLE):
            return size, row
    return None


_PUREST = OrderedDict()     # what was said, by what was asked


def too_pure(unit, data, moles, enthalpy, profile, names, alone):
    """(field, message) when a stage would hold less of a substance than the Engine can follow; None when all hold enough. `alone`: its feed is known,
    so the limit is found and said; the feed of a column inside a recycle changes with its distillate."""
    holds = lambda found: all(_held(unit, data, found, j) for j in range(len(found.T)))
    if holds(profile):
        return None
    kind, light = next(key for key in GIVEN if key in data), names[LIGHT]
    text = lambda found: f'{found.x[-1, LIGHT]:.1e}'
    message = f'Its bottoms would be almost free of {light}: {text(profile)} in moles, less than the calculation can follow with its stages.'
    key = unit['certificate']['fingerprint'], tuple(sorted(data.items())), tuple(moles.values()), enthalpy
    best = None
    if alone and key in _PUREST:
        return _PUREST[key]
    if alone:
        species, package = tuple(moles), unit['packages'][0]['id']
        weights = np.array(bridge.molar_masses(package, species, True))
        properties = Properties(package, species, data[PRESSURE])
        column = stage_column.Column(int(data[STAGES]), int(data[FEED_STAGE]), np.array(tuple(moles.values())), enthalpy, data[REFLUX], SUBCOOLING)
        low, high, near = parameter(unit, DISTILLATE)['minimum'], float(profile.distillate @ weights), profile
        try:
            for _ in range(40):         # less distillate leaves more of the light substance below
                middle = high / 1.05 if best is None else 0.5 * (low + high)
                if middle <= low or best is not None and high - low < 2e-3 * high:
                    break
                near = stage_column.with_distillate(column, properties, middle, weights, near)
                low, high, best = (middle, high, near) if holds(near) else (low, middle, best)
        except stage_column.ColumnError:
            pass

    def said(text):
        if alone:
            _PUREST[key] = kind, text
            while len(_PUREST) > 64:
                _PUREST.popitem(last=False)
        return kind, text
    if best is None:
        return said(message + ' Take less distillate, or use fewer stages or a smaller reflux ratio.')
    weights = np.array(bridge.molar_masses(unit['packages'][0]['id'], tuple(moles), True))
    amount, purity, heat = float(best.distillate @ weights), float(best.y[0, LIGHT]), best.reboiler_heat
    down = lambda v: float(f'{v * (1 - 5e-4):.4g}')
    left = f' ({text(best)} then remains below)'

    def accepted(key, value):
        """Whether the column is calculated when it is asked as it is advised."""
        given = {**{k: v for k, v in data.items() if k not in GIVEN}, key: value}
        try:
            found = design(unit, given, moles, enthalpy, names)
        except NoColumn:
            return False
        return found is not None and not outside(unit, given, found, names) and holds(found)

    def nearby(purity):
        """Whether a column with a little less distillate has it. To prove that none has it takes a minute in a sharp column."""
        species, package = tuple(moles), unit['packages'][0]['id']
        column = stage_column.Column(int(data[STAGES]), int(data[FEED_STAGE]), np.array(tuple(moles.values())), enthalpy, data[REFLUX], SUBCOOLING)
        near = best
        try:
            for share in (.995, .97, .9):
                near = stage_column.with_distillate(column, Properties(package, species, data[PRESSURE]), share * amount, weights, near)
                if near.y[0, LIGHT] >= purity:
                    return True
        except stage_column.ColumnError:
            pass
        return False
    less, heat, more = down(amount), down(heat), math.ceil(1e3 * purity + 0.05) / 1e3
    ways = {PURITY: (PURITY, more, f'Ask for {100 * more:.1f} % in moles of {light} or more'), DUTY: (DUTY, heat, f'Give at most {show(heat, "W")}')}
    # The rounded purity can be above the largest one of the column: then only the distillate is said.
    advice = [words for key, value, words in ([ways[kind]] if kind in ways else []) if (key != PURITY or nearby(value)) and accepted(key, value)]
    if kind != DUTY and accepted(DISTILLATE, less):
        advice.append(f'{"or for" if advice else "Take" if kind == DISTILLATE else "Ask, instead of a purity, for"} at most {less:.4g} kg/s of distillate')
    if not advice:
        return said(message + ' Use fewer stages or a smaller reflux ratio.')
    return said(f'{message} {", ".join(advice)}{left}, or use fewer stages.')


# --- the flowsheet -----------------------------------------------------------------------------------------

def name(number, piece):
    """Identities that do not depend on the plant, so that the Engine finds the stages of an earlier column already prepared."""
    return f'column-{number}-' + (piece if isinstance(piece, str) else f'stage-{piece:02d}')


INNER = re.compile(r'column-(\d+)-(reflux|(liquid|vapour)-\d\d)')


def free_number(after, taken):
    """The next number whose names do not meet an identity of the drawing."""
    number = after + 1
    while any(identity.startswith(f'column-{number}-') for identity in taken):
        number += 1
    return number


def drawn_recycles(flowsheet):
    """The recycles of a flowsheet that are not the vapour between the stages of a column."""
    instances = {row['id'] for row in flowsheet['instances']}
    inner = lambda key: (found := INNER.fullmatch(key)) and name(int(found[1]), 'condenser') in instances
    return [key for key in flowsheet.get('recycles', []) if not inner(key)]


def endpoint(number, data, port):
    """(instance, port) behind a port of the assembly."""
    if port == 'second':
        return name(number, 'condenser'), 'second'
    return name(number, int(data[STAGES] if port == 'liquid' else data[FEED_STAGE])), port


def _short(value):
    return float(f'{value:.13g}')


def _values(unit, data, profile):
    """({datum: value} of the condenser, [the same of each stage]). Trays without a feed have equal data."""
    P = data[PRESSURE]
    condenser = {'solve.TR': _short(profile.reflux_temperature), 'solve.split': _short(1. / (1. + data[REFLUX])), 'drum.pressure': P,
                 'solve.Pout2': data.get(discharge('second'), P)}
    fits = [_held(unit, data, profile, j) for j in range(int(data[STAGES]))]
    stages = [{'solve.F': 0., 'stage.pressure': P, **(fit[0] if fit else LARGE), 'solve.kV': WITHDRAWAL} for fit in fits]
    fed = stages[int(data[FEED_STAGE]) - 1]
    fed.update({key: data[key] for key in (FED, 'feed.T', 'feed.P') if key in data})
    fed.pop('solve.F') if FED not in data else None         # it comes through a connection
    row = parameter(unit['units']['stage'], 'solve.Q')
    duty = min(max(_short(data.get(DUTY, profile.reboiler_heat)), row['minimum']), row['maximum'])       # `outside` has refused the ones beyond
    stages[-1].update({'solve.Q': duty, 'solve.vapourInletRate': 0., 'solve.Pout': data.get(discharge('liquid'), P)})
    return condenser, stages


def parts(number, unit, data, profile, compositions, connected):
    """The instances, connections, recycles and exposures of one column. `connected`: its ports with a stream of the plant."""
    stage, drum = unit['units']['stage'], unit['units']['condenser']
    condenser, stages = _values(unit, data, profile)
    top, count = name(number, 'condenser'), len(stages)
    at = lambda piece: name(number, piece)
    instances = [{'id': top, 'template': drum['id'], 'data': instance_data(drum, condenser)}]
    for j, values in enumerate(stages, 1):
        feed = {'compositions': compositions} if j == int(data[FEED_STAGE]) and compositions else {}
        instances.append({'id': at(j), 'template': stage['id'], 'data': instance_data(stage, values), **feed})
    link = lambda identity, a, out, b, into: {'id': f'column-{number}-{identity}', 'from': {'instance': a, 'port': out}, 'to': {'instance': b, 'port': into}}
    down = [link('reflux', top, 'liquid', at(1), 'liquidIn')] + [link(f'liquid-{j:02d}', at(j), 'liquid', at(j + 1), 'liquidIn') for j in range(1, count)]
    up = [link('vapour-01', at(1), 'vapour', top, 'feed')] + [link(f'vapour-{j:02d}', at(j), 'vapour', at(j - 1), 'vapourIn') for j in range(2, count + 1)]
    fed = endpoint(number, data, 'feed') if 'feed' in connected else None
    open_ports = [(top, 'heat'), (at(count), 'vapourIn')] + [(at(j), port) for j in range(1, count + 1) for port in ('feed', 'heat') if (at(j), port) != fed]
    exposures = [{'id': f'{instance}-{port}', 'instance': instance, 'port': port} for instance, port in open_ports]
    return {'instances': instances, 'connections': [*down, *up], 'recycles': [row['id'] for row in up], 'exposures': exposures}


def _level(unit, values, flow, volume):
    """The liquid volume that pushes `flow` kg/s through the recorded outlet, m3."""
    rate = recorded.outlet(unit['id'], unit['templateVersion'], unit['certificate']['fingerprint'])
    data = {**{key: float(row['declaracion']['texto']) for key, row in unit['model']['datos'].items()}, **values}
    empty, step = rate(data, flow, 0., volume), 1e-3
    return -empty * step / (rate(data, flow, step, volume) - empty), data


def _inside(unit, values, flow, moles, T, vapour=None):
    """(what a vessel holds, its liquid volume, its data): the liquid behind its outlet and the vapour that leaves in proportion to it."""
    species, package = tuple(c['cas'] for c in unit['components']), unit['packages'][0]['id']
    weights = np.array(bridge.molar_masses(package, species, True))
    P = values.get('stage.pressure', values.get('drum.pressure'))
    caloric = bridge.phase_caloric(package, species, T, P, list(moles))
    mass = float(moles @ weights)
    specific = float(np.dot(caloric['v_partial'], moles)) / mass
    level, data = _level(unit, values, flow, specific)
    share = level / specific / mass
    held, enthalpy = moles * share, caloric['H'] * share
    if vapour is not None:
        gas = vapour / data['solve.kV']
        held, enthalpy = held + gas, enthalpy + bridge.phase_caloric(package, species, T, P, list(gas), phase='vapor')['H']
    return {'masses': dict(zip(species, map(float, held * weights))), 'enthalpy': float(enthalpy), 'flows': [flow]}, level, data, specific


def start(number, unit, data, profile):
    """{instance: where it begins}, and the pressure that the control valve of the distillate takes [Pa]."""
    stage, drum = unit['units']['stage'], unit['units']['condenser']
    weights = np.array(bridge.molar_masses(unit['packages'][0]['id'], tuple(c['cas'] for c in unit['components']), True))
    condenser, stages = _values(unit, data, profile)
    condenser.setdefault('solve.Pout', data[PRESSURE])      # the reflux enters the first stage
    reflux, distillate = float(profile.reflux @ weights), float(profile.distillate @ weights)
    row, level, full, specific = _inside(drum, condenser, reflux, profile.reflux, profile.reflux_temperature)
    drop = recorded.valve(drum['id'], drum['templateVersion'], drum['certificate']['fingerprint'])(full, reflux, distillate, level, specific)
    rows, levels = {name(number, 'condenser'): {**row, 'flows': [reflux, distillate]}}, [level]
    for j, values in enumerate(stages):
        values.setdefault('solve.Pout', data[PRESSURE])     # each stage drains into the one below, at the same pressure
        flow = float(profile.liquid[j] @ weights)
        rows[name(number, j + 1)], level, _, _ = _inside(stage, values, flow, profile.liquid[j], float(profile.T[j]), profile.vapour[j])
        levels.append(level)
    return rows, drop, levels[-1]


# --- the result ---------------------------------------------------------------------------------------------

def seen(number, data, rows, powers, substance):
    """The solved column as one equipment: its two duties and the profile of its stages, read from the streams of the Engine."""
    count = int(data[STAGES])
    leaving = {}
    for row in rows:
        if row['from']:
            leaving[row['from']['instanceId'], row['from']['port']] = row

    def phase(row):
        moles = [p['massFlow'] / p['molarMass'] for p in row['components']]
        whole = math.fsum(moles)
        return {'massFlow': row['massFlow'], 'molarFlow': whole,
                'substances': [{'substance': substance(p['cas']), 'massFraction': p['massFlow'] / row['massFlow'], 'moleFraction': n / whole} for p, n in zip(row['components'], moles)]}
    stages = []
    for j in range(1, count + 1):
        liquid, vapour = (leaving[name(number, j), port] for port in ('liquid', 'vapour'))
        stages.append({'stage': j, 'temperature': liquid['temperature'], 'liquid': phase(liquid), 'vapour': phase(vapour)})
    reflux, distillate = leaving[name(number, 'condenser'), 'liquid'], leaving[name(number, 'condenser'), 'second']
    return {'condenserHeat': powers[name(number, 'condenser')], 'reboilerHeat': powers[name(number, count)], 'feedStage': int(data[FEED_STAGE]),
            'refluxRatio': reflux['massFlow'] / distillate['massFlow'], 'stages': stages}
