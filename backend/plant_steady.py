"""What is known of a drawn plant before it is solved.

It follows the liquid from the raw materials down, with the property package that the units use:

- a mixer adds what enters; a splitter divides it; both keep the enthalpy;
- a liquid tank keeps the substances of its feed and leaves with its enthalpy plus the heat;
- a drum separates its feed at its pressure with that heat;
- a column has the steady state of its stages (`plant_column.design`);
- a reactor has the steady state of its own recorded balances (`plant_recorded.Reactor`). It is only solved when something
  after it needs it; otherwise the largest volume that its reactions can make is enough for the check of the level.

A recycle is followed around until what comes back is what went in. That gives four things: a refusal of a unit that has no
steady state, with its reason; the heat duty that gives a wanted temperature; a refusal of a recycle that accumulates; and
the values where the solver starts. The solver still decides: whatever is not known is not checked, and the result is always
the one of the Engine.
"""
from collections import OrderedDict
from dataclasses import dataclass
import json
import math

import numpy as np

from backend import plant_column, plant_recorded as recorded
from backend.plant_units import DISCHARGE, EQUIPMENT, OUTFLOW, discharge, feed, parameter, show
from core.compilador.derived_graph import LoweringError
from core.modelo import published_templates as library
from core.termodinamica import derived_bridge as bridge


THIN = 200.          # Pa: about 2 cm of liquid. Closer to the edge than this the solver may fail although a steady state exists.
FAR = 2.             # times outside the published flow range
ROUNDS = 80          # times around the recycles
CLOSED = 1e-11       # relative change around the recycles that is a converged one; ACCEPTED when the rounding of the flash allows no better
ACCEPTED = 1e-8
LOOSE = 1e-9         # the same while the distillate that gives a purity is being found
FOLLOWED = ('mixer', 'splitter', 'distillation_column')      # with one of these the solver needs a start for every unit

_FOUND = OrderedDict()      # the distillates found for the purities inside recycles, by the data of their plants


@dataclass(frozen=True)
class Liquid:
    """kg/s, {cas: mol/s} or None, m3/s or None, W or None. The enthalpy is in the reference of the property package."""
    flow: float
    moles: dict | None = None
    volume: float | None = None
    enthalpy: float | None = None


class _Draft(list):
    """The findings of one round of a recycle that is not closed yet."""
    def add(self, *a, **k): pass

    def of_block(self, *row):
        self.append(row)


class _Unknown(Exception):
    pass


class _NoState(ValueError):
    """A unit without a steady state, with a reason for the person."""


def _plain(error):
    """Why a unit has no state, without the words of the package."""
    if isinstance(error, _NoState):
        return str(error)
    if isinstance(error, bridge.DerivedThermoError) and error.code == 'OUT_OF_DOMAIN':
        return 'Its temperature would leave the range of the property package.'
    return 'No steady state of it was found with these data.'


def _edge(rate, values, key, flow, volume):
    """The pressure at which the outlet is still without a level: the recorded equation is linear in it."""
    at = lambda p: rate({**values, key: p}, flow, 0., volume)
    a, b = values[key], values[key] + 1000.
    return a - at(a) * (b - a) / (at(b) - at(a))


def _largest_volume(unit, moles, volumes):
    """The largest liquid volume that the reactions of the unit can make of `moles`, m3/s."""
    from scipy.optimize import linprog
    entry = next(iter(unit['model']['motores']['kineticReactions']['volumes'].values()))
    from core.modelo.reaction_definition import coefficient
    keys = [str(c['id']) for c in unit['model']['componentes']]
    nu = np.array([[float(coefficient(r['stoichiometry'][k])) for k in keys] for r in entry['reactions']]).T
    gain, scale = np.asarray(volumes) @ nu, sum(moles)
    # In amounts relative to the feed and volumes relative to the largest molar volume.
    found = linprog(-gain / max(volumes), A_ub=-nu, b_ub=np.asarray(moles) / scale, bounds=[(None, None)] * nu.shape[1])
    return float(np.dot(volumes, moles) - found.fun * scale * max(volumes)) if found.status == 0 else None


class _Walk:
    def __init__(self, plant, chosen, values, wanted, raws, recycles):
        self.plant, self.chosen, self.values, self.wanted, self.raws = plant, chosen, values, wanted, raws
        self.recycles = [row['id'] for row in recycles]
        # Only then the composition after a reactor matters; otherwise a bound is enough and costs nothing.
        self.exact = bool(recycles or wanted) or any(plant.blocks[b]['kind'] in FOLLOWED for b in chosen)
        self.streams, self.duty, self.inside, self.memory, self.trouble, self.reactors, self.last, self.columns, self.held = {}, {}, {}, {}, {}, {}, {}, {}, {}
        self.instead, self.near, self.searching = {}, {}, False     # the distillate that stands for a purity inside a recycle
        self.order = self._order()
        self.around = {b for b in self.chosen if self._returns(b)} if recycles else set()
        self.before = self._before() if recycles else set()

    def _returns(self, identity):
        """Whether something that leaves a block comes back to it."""
        seen, ahead = set(), [identity]
        while ahead:
            at = ahead.pop()
            for row in self.plant.connections:
                if row['from']['block'] == at and row['to'].get('block') not in seen | {None}:
                    if row['to']['block'] == identity:
                        return True
                    seen.add(row['to']['block'])
                    ahead.append(row['to']['block'])
        return False

    def _before(self):
        """The blocks that decide what comes back: those of the recycles and all that feeds them."""
        seen = {row['to']['block'] for row in self.plant.connections if row['id'] in self.recycles}
        ahead = list(seen)
        while ahead:
            for row in self.plant.upstream.get(ahead.pop(), []):
                if row['from'].get('block') not in seen | {None}:
                    seen.add(row['from']['block'])
                    ahead.append(row['from']['block'])
        return seen

    def _order(self):
        """The blocks from the raw materials down, with the recycles cut."""
        before = {b: {row['from']['block'] for row in self.plant.upstream.get(b, []) if 'block' in row['from'] and row['id'] not in self.recycles} for b in self.chosen}
        order, done = [], set()
        while len(order) < len(before):
            ready = [b for b in before if b not in done and not (before[b] & before.keys()) - done]
            if not ready:
                return order
            order += ready
            done |= set(ready)
        return order

    def raw(self, material, species, package, liquid_only):
        raw = self.raws[material]
        if None in (raw['moles'], raw['flow'], raw['temperature'], raw['pressure'], raw.get('molarMass')) or set(raw['moles']) - set(species):
            return None
        total = raw['flow'] / raw['molarMass']
        moles = {cas: total * raw['moles'].get(cas, 0.) for cas in species}
        return Liquid(raw['flow'], moles, None, bridge.phase_caloric(package, species, raw['temperature'], raw['pressure'], list(moles.values()), liquid_only=liquid_only)['H'])

    def entering(self, block, unit, species, package):
        """The liquid that enters a block, all its inlets together, or None."""
        parts = []
        for row in self.plant.upstream.get(block['id'], []):
            liquid = (self.raw(row['from']['material'], species, package, unit['unit'] not in ('two-phase-drum', plant_column.UNIT)) if 'material' in row['from'] else self.streams.get(row['id']))
            if liquid is None or liquid.moles is not None and set(liquid.moles) != set(species):
                return None
            parts.append(liquid)
        if not parts:
            return None
        total = lambda values: None if None in values else math.fsum(values)
        moles = None if any(p.moles is None for p in parts) else {cas: math.fsum(p.moles[cas] for p in parts) for cas in species}
        return Liquid(math.fsum(p.flow for p in parts), moles, total([p.volume for p in parts]), total([p.enthalpy for p in parts]))

    def leaving(self, identity, findings):
        """{port of the unit: liquid} of a block in steady state; empty when it is not known. Its reasons are added on the way."""
        block, unit = self.plant.blocks[identity], self.chosen[identity]
        species, package = tuple(c['cas'] for c in unit['components']), unit['packages'][0]['id']
        self.trouble.pop(identity, None)
        try:
            liquid = self.entering(block, unit, species, package)
            if liquid is None:
                return {}
            key = (liquid.flow, liquid.enthalpy, tuple((liquid.moles or {}).values()))
            if isinstance(findings, _Draft) and self.memory.get(identity, (None,))[0] == key:
                return self.memory[identity][1]
            out = self._leaving(block, unit, species, package, liquid, findings)
            if identity not in self.trouble:
                self.memory[identity] = key, out
            return out
        except (bridge.DerivedThermoError, library.PublishedTemplateError, LoweringError, ValueError) as error:
            self.trouble[identity] = _plain(error)      # no state of the package, no stored deduction or no steady state found
        return {}

    def _leaving(self, block, unit, species, package, liquid, findings):
        identity, drawn, kind = block['id'], EQUIPMENT[block['kind']], unit['unit']
        ports = {'jacketed-cstr': ('product',), 'liquid-splitter': ('liquid', 'second'), plant_column.UNIT: ('liquid', 'second')}.get(kind, ('liquid',))
        if liquid.flow <= 0:        # nothing has come around yet
            return {port: Liquid(0., {cas: 0. for cas in species}, 0., 0.) for port in ports}
        if kind == plant_column.UNIT:
            return self._column(block, unit, liquid, findings)
        vessel = parameter(unit, drawn['conditions']['pressure'])
        data = {**{key: float(row['declaracion']['texto']) for key, row in unit['model']['datos'].items()}, **self.values[identity]}
        moles, pressure = None if liquid.moles is None else list(liquid.moles.values()), data[vessel['id']]
        # Constant liquid volumes of the substances, whatever the temperature.
        volumes = bridge.phase_caloric(package, species, 320., pressure, moles or [1.] * len(species), liquid_only=kind != 'two-phase-drum')['v_partial']
        amount = lambda n: math.fsum(v * x for v, x in zip(volumes, n))
        volume = liquid.volume if moles is None else amount(moles)
        named = lambda n: dict(zip(species, n))
        out, temperature, inventory, vapour = Liquid(liquid.flow, liquid.moles, volume, liquid.enthalpy), None, None, None
        if kind == 'two-phase-drum':
            if moles is None or liquid.enthalpy is None:
                return {}
            if identity in self.wanted:
                self._found(block, unit, self._drum_heat(block, package, species, moles, pressure, liquid.enthalpy, findings), data, findings)
            elif drawn['conditions']['duty'] not in self.values[identity]:
                return {}
            if identity in self.wanted and identity not in self.duty:
                return {}
            state = bridge.close_state(package, species, moles, 'PH', pressure, liquid.enthalpy + data[drawn['conditions']['duty']])
            drawn_off = [p for p in state.phases if p.kind == 'liquid']
            if len(drawn_off) != 1:
                self.trouble[identity] = 'No single liquid remains in it.'
                return {}
            leaves = drawn_off[0]
            out = Liquid(leaves.amount * leaves.M, named([leaves.amount * x for x in leaves.x]), state.liquid_volume, leaves.amount * leaves.h)
            temperature = state.T
            gas = [p for p in state.phases if p.kind == 'vapor']
            vapour = math.fsum(p.amount * p.h for p in gas) / data['solve.kV'], np.array([math.fsum(p.amount * p.x[i] for p in gas) for i in range(len(species))]) / data['solve.kV']
        elif kind == 'jacketed-cstr':
            if self.exact and moles is not None and liquid.enthalpy is not None and not {'jacket.T', 'jacket.UA'} - self.values[identity].keys():
                if identity not in self.reactors:
                    self.reactors[identity] = recorded.reactor(unit, self.values[identity])
                made, enthalpy, inventory, self.last[identity] = self.reactors[identity].solve(moles, liquid.enthalpy, pressure, self.last.get(identity))
                out = Liquid(liquid.flow, named(map(float, made)), amount(made), enthalpy)
            else:
                out = Liquid(liquid.flow, None, None if moles is None else _largest_volume(unit, moles, volumes))
        elif kind == 'heated-tank':
            out = self._tank(block, unit, package, species, moles, pressure, liquid, volume, data, findings)
        elif kind == 'liquid-mixer' and moles is not None:
            absent = [c['name'] for c in unit['components'] if not liquid.moles[c['cas']] > 0]
            if absent:
                findings.of_block(block, 'wrong', 'missing_substance', 'connections', f'No {" or ".join(absent)} enters it. The published units need at least a trace of every substance '
                                  'that they work with: write a small fraction of it in one raw material.')
        if out.volume is None:
            return {ports[0]: out}
        if kind == 'liquid-splitter':
            return self._split(block, unit, vessel, data, liquid, volume, findings, temperature)
        if vessel['minimum'] <= pressure <= vessel['maximum']:
            self._remember(block, unit, out, self._level(block, unit, vessel, data, out, findings), package, species, pressure, temperature, inventory, vapour=vapour)
        return {ports[0]: out}

    def _column(self, block, unit, liquid, findings):
        """The two liquids that leave a column, and its profile."""
        identity, data = block['id'], self.values[block['id']]
        if liquid.moles is None or liquid.enthalpy is None:
            return {}
        field = {key: name for name, key in EQUIPMENT[block['kind']]['conditions'].items()}
        place = lambda key: 'conditions.' + field[key] if key in field else key
        names = [c['name'] for c in unit['components']]
        self.columns.pop(identity, None)
        asked = data if identity not in self.instead else {**{k: v for k, v in data.items() if k != plant_column.PURITY}, plant_column.DISTILLATE: self.instead[identity]}
        try:
            profile = plant_column.design(unit, asked, liquid.moles, liquid.enthalpy, names, self.near.get(identity) if self.searching or identity in self.instead else None)
        except plant_column.NoColumn as error:
            code, key, text = error.code, error.field, str(error)
            if identity in self.around and plant_column.PURITY in data and key in plant_column.GIVEN and code != 'azeotrope':
                # It was said of the feed of one round, which is not the one of the closed recycle.
                code, key, text = 'purity_not_reached', plant_column.PURITY, plant_column.not_in_recycle(names)
            findings.of_block(block, 'wrong', code, place(key), text)
            raise _NoState(text) from error
        if profile is None:
            return {}
        if self.searching or identity in self.instead:
            self.near[identity] = profile
        # Inside a recycle the ranges are judged with the feed of the closed one, not with that of a round.
        beyond = [] if identity in self.around and isinstance(findings, _Draft) else plant_column.outside(unit, data, profile, names)
        for key, text in beyond:
            findings.of_block(block, 'wrong', 'out_of_range', place(key), text)
        if not beyond and not isinstance(findings, _Draft):
            pure = plant_column.too_pure(unit, data, liquid.moles, liquid.enthalpy, profile, names, identity not in self.around)
            beyond = [pure] if pure else []
            for key, text in beyond:
                findings.of_block(block, 'wrong', 'bottoms_too_pure', place(key), text)
        if beyond:
            raise _NoState(beyond[0][1])
        species, package, pressure = tuple(liquid.moles), unit['packages'][0]['id'], data[plant_column.PRESSURE]
        weights = np.array(bridge.molar_masses(package, species, True))
        out = {}
        for port, moles, T in (('liquid', profile.bottoms, float(profile.T[-1])), ('second', profile.distillate, profile.reflux_temperature)):
            caloric = bridge.phase_caloric(package, species, T, pressure, list(map(float, moles)))
            out[port] = Liquid(float(moles @ weights), dict(zip(species, map(float, moles))), float(np.dot(caloric['v_partial'], moles)), caloric['H'])
        self.columns[identity] = profile
        if self.searching:
            return out
        _, drop, level = plant_column.start(1, unit, data, profile)
        for ok, port, key in ((level > 0, 'bottoms', discharge('liquid')), (drop > 0, 'distillate', discharge('second'))):
            if not ok:
                against = self._below(block, port)
                findings.of_block(block, 'wrong', 'no_liquid_level' if port == 'bottoms' else 'split_not_possible', 'conditions.pressure',
                                  f'Its {port} would have to flow from {show(pressure, "Pa")} into {show(data.get(key, pressure), "Pa")}{" in " + against if against else ""}, and its stages would '
                                  f'{"empty" if data.get(key, pressure) < pressure else "not push it there"}. Give both the same pressure.')
        self.duty[identity] = profile.reboiler_heat
        if plant_column.DUTY not in data:
            findings.of_block(block, 'note', 'duty_found', place(next(k for k in plant_column.GIVEN if k in data)), f'A reboiler duty of {show(profile.reboiler_heat, "W")} gives it.')
        # Inside a recycle the other one would have another feed, so nothing is said of it.
        other = None if identity in self.around else plant_column.twice(unit, data, profile, names)
        if other:
            findings.of_block(block, 'note', 'two_solutions', place(plant_column.PURITY), other)
        return out

    def _tank(self, block, unit, package, species, moles, pressure, liquid, volume, data, findings):
        identity, duty = block['id'], EQUIPMENT[block['kind']]['conditions']['duty']
        out = Liquid(liquid.flow, liquid.moles, volume)
        if liquid.enthalpy is None or moles is None:
            return out
        if identity in self.wanted:
            boiling = bridge.bubble_temperature(package, species, moles, pressure)
            # Only the mixture that really comes around is judged: that of the first rounds may boil lower.
            if boiling is not None and self.wanted[identity] > boiling and not isinstance(findings, _Draft):
                findings.of_block(block, 'wrong', 'boiling', 'conditions.temperature', f'Its liquid boils at {show(boiling, "K")} at {show(pressure, "Pa")}, below the wanted '
                                  f'{show(self.wanted[identity], "K")}. This unit holds liquid only: ask for a lower temperature, or use a flash drum.')
                raise _NoState('The wanted temperature is above its boiling point.')
            heat = bridge.phase_caloric(package, species, self.wanted[identity], pressure, moles, liquid_only=True)['H'] - liquid.enthalpy
            self._found(block, unit, heat, data, findings)
            return Liquid(liquid.flow, liquid.moles, volume, liquid.enthalpy + heat)
        if duty not in self.values[identity]:
            return out
        enthalpy = liquid.enthalpy + data[duty]
        try:
            bridge.phase_temperature(package, species, moles, pressure, enthalpy, quantity='H', liquid_only=True, check_stability=False)
        except bridge.DerivedThermoError as error:
            if error.code == 'OUT_OF_DOMAIN':
                lo, hi = bridge.temperature_range(package, species, True)
                findings.of_block(block, 'wrong', 'outside_package_range', 'conditions.duty',
                                  f'With a heat duty of {show(data[duty], "W")} its liquid would leave the range of the property package, '
                                  f'{show(lo, "K")} to {show(hi, "K")}, so its temperature cannot be calculated. Change the heat duty or the flow.')
            self.trouble[block['id']] = _plain(error)
            return out
        return Liquid(liquid.flow, liquid.moles, volume, enthalpy)

    def _drum_heat(self, block, package, species, moles, pressure, enthalpy, findings):
        """The heat that brings a drum to the wanted temperature at its pressure."""
        from scipy.optimize import brentq
        T = self.wanted[block['id']]
        bubble = bridge.bubble_temperature(package, species, moles, pressure)
        if bubble is None:
            raise _NoState('The property package gives no boiling point at its pressure.')
        liquid = lambda at: bridge.phase_caloric(package, species, at, pressure, moles)['H']
        if T <= bubble:
            return liquid(T) - enthalpy
        steam = bridge.phase_caloric(package, species, T, pressure, moles, phase='vapor')['H']
        low = liquid(bubble)
        reached = lambda H: bridge.close_state(package, species, moles, 'PH', pressure, H).T - T
        high = steam - 1e-6 * (steam - low)
        if reached(high) <= 0:
            findings.of_block(block, 'wrong', 'no_liquid', 'conditions.temperature', f'At {show(T, "K")} and {show(pressure, "Pa")} its feed is all vapour. The drum needs a liquid: '
                              f'ask for a temperature closer to its boiling point, {show(bubble, "K")}.')
            raise _NoState('No liquid remains at the wanted temperature.')
        return float(brentq(reached, low, high, xtol=1e-7, rtol=1e-14)) - enthalpy

    def _found(self, block, unit, heat, data, findings):
        """A heat duty found for a wanted temperature, as a datum of the unit."""
        row = parameter(unit, EQUIPMENT[block['kind']]['conditions']['duty'])
        data[row['id']] = heat
        self.duty[block['id']] = heat
        if not row['minimum'] <= heat <= row['maximum']:
            findings.of_block(block, 'wrong', 'out_of_range', 'conditions.temperature', f'{show(self.wanted[block["id"]], "K")} needs a heat duty of {show(heat, "W")}. The published unit covers '
                              f'{show(row["minimum"], "W")} to {show(row["maximum"], "W")}. ' + ('Ask for a temperature closer to that of its feed, or put two units one after the other.'
                              if heat > row['maximum'] else 'Ask for a higher temperature.'))
        else:
            findings.of_block(block, 'note', 'duty_found', 'conditions.temperature', f'A heat duty of {show(heat, "W")} gives {show(self.wanted[block["id"]], "K")}.')

    def _split(self, block, unit, vessel, data, liquid, volume, findings, temperature):
        key = EQUIPMENT[block['kind']]['conditions']['split_fraction']
        if key not in self.values[block['id']]:
            return {}
        part, species, package = data[key], tuple(c['cas'] for c in unit['components']), unit['packages'][0]['id']
        share = lambda x: Liquid(x * liquid.flow, liquid.moles and {k: x * v for k, v in liquid.moles.items()}, x * volume, None if liquid.enthalpy is None else x * liquid.enthalpy)
        out = {'liquid': share(1 - part), 'second': share(part)}
        if vessel['minimum'] <= data[vessel['id']] <= vessel['maximum']:
            level = self._level(block, unit, vessel, data, out['liquid'], findings)
            self._remember(block, unit, out['liquid'], level, package, species, data[vessel['id']], temperature, None, out['second'].flow)
            if level is not None:
                drop = recorded.valve(unit['id'], unit['templateVersion'], unit['certificate']['fingerprint'])(
                    data, out['liquid'].flow, out['second'].flow, level, volume / liquid.flow)
                if not drop > 0:
                    against = self._below(block, 'outlet2')
                    findings.of_block(block, 'wrong', 'split_not_possible', 'conditions.split_fraction',
                                      f'Its liquid cannot push {show(out["second"].flow, "kg/s")} through outlet 2 against {show(data[discharge("second")], "Pa")}{" in " + against if against else ""}: '
                                      f'{show(-drop, "Pa")} are missing. Lower the pressure there, raise the pressure where outlet 1 goes, or connect the two outlets the other way round.')
        return out

    def _below(self, block, *ports):
        """The name of the equipment that receives the liquid of a block, or None."""
        return next((self.plant.blocks[row['to']['block']]['name'] for row in self.plant.connections if row['from']['block'] == block['id']
                     and (row['from']['port'] in ports if ports else row['from']['port'] not in ('vapour', 'outlet2'))), None)

    def _level(self, block, unit, vessel, data, out, findings):
        """The liquid volume with which `out` leaves, m3, or None when there is none. The reason is a finding."""
        rate = recorded.outlet(unit['id'], unit['templateVersion'], unit['certificate']['fingerprint'])
        specific = out.volume / out.flow
        most, empty = _edge(rate, data, vessel['id'], out.flow, specific), rate(data, out.flow, 0., specific)
        if empty < 0:
            if most - data[vessel['id']] < THIN:
                findings.of_block(block, 'note', 'thin_liquid_level', 'conditions.pressure',
                                  f'Its liquid level would be very low, because {show(data[vessel["id"]], "Pa")} is close to the {most / 1e5:.4f} bar that would empty it. '
                                  'The calculation may not find it. A lower pressure or a larger flow gives a normal level.')
            step = 1e-3
            return -empty * step / (rate(data, out.flow, step, specific) - empty)
        below = self._below(block)
        findings.of_block(block, 'wrong', 'no_liquid_level', 'conditions.pressure',
                          f'Its {show(data[vessel["id"]], "Pa")} would push out more liquid than the {show(out.flow, "kg/s")} that must leave, against '
                          f'{show(data[DISCHARGE], "Pa")} at the discharge{" into " + below if below else ""}, so it would empty and has no steady state. Lower its pressure to '
                          f'{math.floor((most - THIN) / 100.) / 1e3:.3f} bar or less{", raise the pressure of " + below if below else ""} or feed more.')
        return None

    def _remember(self, block, unit, out, level, package, species, pressure, temperature, inventory, second=None, vapour=None):
        """The steady state of a vessel: as initial values of its unit, and exactly, as a start. `vapour`: the enthalpy and the moles of it inside."""
        if not self.exact or level is None or out.moles is None or out.enthalpy is None:
            return
        n = list(out.moles.values())
        if temperature is None:
            temperature = bridge.phase_temperature(package, species, n, pressure, out.enthalpy, quantity='H', liquid_only=True, check_stability=False)['T']
        masses = np.array(n) * bridge.molar_masses(package, species, True) * level / out.volume
        share, gas = level / out.volume, vapour or (0., 0.)
        self.held[block['id']] = {'masses': dict(zip(out.moles, map(float, (np.array(n) * share + gas[1]) * bridge.molar_masses(package, species, True)))),
                                  'enthalpy': float(out.enthalpy * share + gas[0]), 'flows': [out.flow] if second is None else [out.flow, second]}
        self.inside[block['id']] = (masses if inventory is None else inventory), temperature, out.flow, second

    def follow(self, findings, back=None):
        """One pass from the raw materials to the products, with the given liquids in the recycles."""
        self.streams = dict(back or {})
        for identity in self.order:
            if isinstance(findings, _Draft) and identity not in self.before:
                continue            # what leaves the recycles does not change them
            self.streams.update(self._out(identity, self.leaving(identity, findings), back))

    def _out(self, identity, out, back):
        ports = EQUIPMENT[self.plant.blocks[identity]['kind']]['ports']
        return {('back:' if row['id'] in self.recycles else '') + row['id']: out.get(ports.get(row['from']['port'])) for row in self.plant.connections if row['from']['block'] == identity}

    # --- recycles ------------------------------------------------------------------------------------------

    def close(self):
        """The liquids in the recycles that come back as they went in, or why there are none, a text or the findings of a unit: (streams, reason)."""
        rows = {row['id']: row for row in self.plant.connections}
        species = [tuple(c['cas'] for c in self.chosen[rows[i]['to']['block']]['components']) for i in self.recycles]
        fresh = math.fsum(r['flow'] / r['molarMass'] for r in self.raws.values() if r['flow'] and r.get('molarMass'))
        if not fresh:
            return None, None       # the missing raw material has its own finding
        size, energy = [len(s) + 1 for s in species], 2e4      # J/mol, of the order of the enthalpies that matter
        cut = np.cumsum([0, *size])

        def around(x):
            back = {}
            for i, identity in enumerate(self.recycles):
                part = x[cut[i]:cut[i + 1]] * fresh
                moles = dict(zip(species[i], map(float, part[:-1])))
                weights = bridge.molar_masses(self.chosen[rows[identity]['to']['block']]['packages'][0]['id'], species[i], True)
                back[identity] = Liquid(float(part[:-1] @ np.asarray(weights)), moles, None, float(part[-1]) * energy)
            self.draft = _Draft()
            self.follow(self.draft, back)
            out = []
            for i, identity in enumerate(self.recycles):
                liquid = self.streams.get('back:' + identity)
                if liquid is None or liquid.moles is None or liquid.enthalpy is None:
                    raise _Unknown
                out += [*(liquid.moles[cas] / fresh for cas in species[i]), liquid.enthalpy / energy / fresh]
            return np.array(out)

        moles = np.concatenate([np.arange(a, b - 1) for a, b in zip(cut, cut[1:])])
        # From empty recycles first. A unit without a state then can have one with more liquid, so all that enters the plant is tried too.
        begin = lambda: np.zeros(cut[-1]), lambda: self._everything(rows, species, fresh, energy)

        def settle(starts, closed=CLOSED):
            stuck = None
            for start in starts:
                x = start()
                if x is None:
                    break
                found, reason = self._rounds(around, x, moles, species, cut, closed)
                if found is not None or reason:
                    return found, reason
                stuck = stuck or self._stuck()
            return None, stuck
        asked = [b for b in self.order if b in self.around and plant_column.PURITY in self.values[b]]
        if len(asked) == 1:
            packed = lambda streams: np.array([v for i, own in zip(self.recycles, species) for v in (*(streams[i].moles[cas] / fresh for cas in own), streams[i].enthalpy / energy / fresh)])
            met = self._purity(asked[0], begin, settle, packed)
            if met is not None:
                return met
        return settle(begin)

    def _purity(self, identity, begin, settle, packed):
        """The closed recycles for a column inside them with a given purity. Its feed depends on its distillate, so the purity is a result of the closed
        plant: the distillate that gives it is found around the whole recycle. None when it is not that what decides."""
        unit, solved, first = self.chosen[identity], {}, []
        species = tuple(c['cas'] for c in unit['components'])
        light = math.fsum(r['flow'] / r['molarMass'] * r['moles'].get(species[plant_column.LIGHT], 0.) for r in self.raws.values() if r['flow'] and r.get('molarMass') and r['moles'] and None not in r['moles'].values())

        def rich(amount):
            self.memory.clear()
            self.instead[identity] = amount
            near = solved[min(solved, key=lambda a: abs(math.log(a / amount)))] if solved else None
            if near:
                self.near[identity] = near[1]
            found, reason = settle(begin if near is None else (lambda: near[0],), LOOSE)
            first.append(reason)
            if found is None:
                return None
            profile = self.columns[identity]
            solved[amount] = packed(found), profile
            return float(profile.y[0, plant_column.LIGHT])
        # The same plant is checked again after every change of its drawing, so what was found for it is kept.
        key = json.dumps([identity, self.values, self.wanted, self.raws, self.recycles, [[row['id'], row['from'], row['to']] for row in self.plant.connections],
                          {b: [u['id'], u.get('templateVersion'), u.get('certificate')] for b, u in self.chosen.items()}], sort_keys=True, default=str)
        if key in _FOUND:
            result, solved = _FOUND[key]
        else:
            self.searching = True
            try:
                result = plant_column.distillate_in_recycle(unit, self.values[identity], light, rich, lambda amount: solved[amount][1] if amount in solved else None)
            finally:
                self.searching = False
                self.memory.clear()
            if solved:
                _FOUND[key] = result, solved
                while len(_FOUND) > 32:
                    _FOUND.popitem(last=False)
        if result is None or not result[0]:
            self.instead.pop(identity, None)
            self.near.pop(identity, None)
            if result is None:
                return None
            if not solved and first and first[0]:       # another unit, or a recycle that accumulates whatever the distillate is
                return None, first[0]
            names = [c['name'] for c in unit['components']]
            limit = plant_column.range_before(unit, self.values[identity], solved[max(solved)][1], names) if solved and result[1] is None else None
            if limit:
                return None, [(self.plant.blocks[identity], 'wrong', 'out_of_range', 'conditions.distillate_purity', limit)]
            return None, [(self.plant.blocks[identity], 'wrong', 'purity_not_reached', 'conditions.distillate_purity', plant_column.not_in_recycle(names, result[1]))]
        self.instead[identity] = result[0]
        nearest = solved[min(solved, key=lambda a: abs(a - result[0]))]
        self.near[identity] = nearest[1]
        return settle((lambda: nearest[0],))

    def _everything(self, rows, species, fresh, energy):
        """Each recycle as large as all the raw materials together, or None when they are not known."""
        x = []
        for identity, own in zip(self.recycles, species):
            package = self.chosen[rows[identity]['to']['block']]['packages'][0]['id']
            liquids = [self.raw(material, own, package, True) for material in self.raws]
            if None in liquids:
                return None
            x += [*(math.fsum(l.moles[cas] for l in liquids) / fresh for cas in own), math.fsum(l.enthalpy for l in liquids) / energy / fresh]
        return np.array(x)

    def _rounds(self, around, x, moles, species, cut, closed=CLOSED):
        """(streams, None) when what comes back is what went in; (None, reason) when it never is; (None, None) when a unit has no state on the way."""
        plain, points, changes, best, away = None, [], [], (math.inf, None), 0.
        for _ in range(ROUNDS):
            try:
                reached = around(x)
            except _Unknown:
                if plain is None or np.array_equal(plain, x):
                    return None, None
                x, points, changes = plain, [], []      # the accelerated step left the range of the package: take the one around
                continue
            change = reached - x
            error = np.max(np.abs(change)) / max(1., np.max(np.abs(x)))
            if error < best[0]:
                best = error, dict(self._tears())
            if error < closed:
                break
            if np.sum(reached[moles]) > 1e4:
                break
            plain, points, changes = reached, [*points, x][-cut[-1] - 2:], [*changes, change][-cut[-1] - 2:]
            x = reached
            if len(points) > 1:         # Anderson acceleration: exact for a linear recycle after as many rounds as unknowns
                dF, dG = np.diff(np.array(changes), axis=0).T, np.diff(np.array(points) + np.array(changes), axis=0).T
                x = reached - dG @ np.linalg.lstsq(dF, change, rcond=1e-12)[0]
                # A recycle that accumulates has no solution, and the accelerated step then goes far away.
                if np.any(x[moles] < 0) or not np.all(np.isfinite(x)) or np.sum(x[moles]) > 1e4:
                    x, points, changes, grown = reached, [], [], float(np.sum(change[moles]))
                    if away > 1e-6 and grown > 0.98 * away and self._beyond():
                        break       # each round still adds as much as before, and the units cannot take what goes around already
                    away = grown
        if best[0] < ACCEPTED:
            return best[1], None
        names = [self.plant.by_cas[cas]['name'] if cas in self.plant.by_cas else cas for s in species for cas in s]
        growing = list(dict.fromkeys(name for name, c in zip(names, change[moles]) if c > 1e-6))
        return None, ('It does not reach a steady state that its units can hold: in each round more ' + (' and '.join(growing) if growing else 'liquid') + ' goes around than in the one before, because it enters and hardly leaves. '
                      'Take a part of the recycle out of the plant: connect a splitter in it, with one outlet to a product, and send back a smaller fraction.' if growing else
                      'What comes back does not settle after ' + str(ROUNDS) + ' rounds. Send back a smaller fraction, or change the heat duties inside the recycle.')

    def _beyond(self):
        """Whether a recycle brings more than the unit that receives it can take."""
        for row in self.plant.connections:
            if row['id'] in self.recycles:
                block = self.plant.blocks[row['to']['block']]
                key = feed(EQUIPMENT[block['kind']]['ports'][row['to']['port']])['flow']
                if self.streams['back:' + row['id']].flow > FAR * parameter(self.chosen[block['id']], key)['maximum']:
                    return True
        return False

    def _tears(self):
        return ((i, self.streams[i]) for i in self.recycles)

    def _stuck(self):
        for identity in self.order:
            if identity in self.trouble:
                own = [row for row in self.draft if row[0]['id'] == identity and row[1] in ('wrong', 'unavailable')]
                return own or (f'{self.plant.blocks[identity]["name"]} has no state that can be calculated with what comes back. {self.trouble[identity]} '
                               'Change its conditions, or the part that is sent back.')
        return None         # something else is missing, which has its own finding


def check(plant, chosen, values, wanted, raws, recycles, findings):
    """Adds the findings of the steady state, the heat duties found for the wanted temperatures and the initial values to `values`; returns the profiles of the columns and the start of the other units."""
    walk = _Walk(plant, chosen, values, wanted, raws, recycles)
    back = None
    if recycles and len(walk.order) == len(chosen) == len(plant.equipment) and not findings.stop:
        back, reason = walk.close()
        if back is None and isinstance(reason, list):
            for row in reason:
                findings.of_block(*row)
        elif back is None and reason:
            stream = plant.streams[recycles[0]['id']]
            findings.add('wrong', 'recycle', reason, stream=stream['id'], subject=f'Recycle {stream["name"]}')
    walk.follow(findings, back)
    for block in plant.equipment:
        identity = block['id']
        unit = chosen.get(identity)
        if unit is None:
            continue
        _flow(plant, walk, block, unit, findings)
        if identity in walk.duty and identity not in walk.columns:
            values[identity][EQUIPMENT[block['kind']]['conditions']['duty']] = float(f'{walk.duty[identity]:.13g}')
    for identity in wanted:
        if identity not in walk.duty and not findings.stop:
            findings.of_block(plant.blocks[identity], 'unavailable', 'duty_not_found', 'conditions.temperature', 'The heat duty for this temperature cannot be found. '
                              + walk.trouble.get(identity, 'The liquid that reaches it is not known before the calculation.') + ' Give its heat duty instead.')
    if recycles or any(plant.blocks[b]['kind'] in FOLLOWED for b in chosen):
        for identity, state in walk.inside.items():
            values[identity].update(_start(chosen[identity], *state))
    for identity, unit in chosen.items():
        if unit['unit'] == plant_column.UNIT and identity not in walk.columns and not findings.stop:
            findings.of_block(plant.blocks[identity], 'unavailable', 'column_not_found', 'connections',
                              walk.trouble.get(identity, 'The liquid that reaches it is not known before the calculation, so its stages have no start.'))
    return walk.columns, walk.held


def _flow(plant, walk, block, unit, findings):
    """The flows that reach a unit through connections, compared with the published ranges. That of a raw material is checked with it."""
    rows = [row for row in plant.upstream.get(block['id'], []) if 'material' not in row['from']]
    if not walk.exact or unit['unit'] != 'liquid-mixer' and len(rows) != 1:
        return
    ports = EQUIPMENT[block['kind']]['ports']
    for connection in rows:
        liquid, row = walk.streams.get(connection['id']), parameter(unit, feed(ports[connection['to']['port']])['flow'])
        if liquid is None or not liquid.flow or row['minimum'] * (1 - 1e-9) <= liquid.flow <= row['maximum'] * (1 + 1e-9):
            continue
        # The Engine solves a little outside and says so beside the result; far outside its answer would mean nothing.
        far = not row['minimum'] / FAR <= liquid.flow <= row['maximum'] * FAR
        findings.of_block(block, 'wrong' if far else 'note', 'out_of_range' if far else 'outside_tested_flow', 'connections',
                          f'{show(liquid.flow, "kg/s")} reach it{" through " + connection["to"]["port"] if unit["unit"] == "liquid-mixer" else ""}. The published unit covers '
                          f'{show(row["minimum"], "kg/s")} to {show(row["maximum"], "kg/s")}{"" if far else ", and it was not tested outside"}. '
                          + ('Change the split fractions or the raw materials.' if any(b['kind'] == 'splitter' for b in plant.equipment) else 'Change the raw materials or the conditions before it.'))


def _start(unit, masses, temperature, flow, second):
    """The steady state of a vessel in the initial data of its unit, inside their published ranges."""
    rows = {p['id']: p for p in unit['parameters'] if p['group'] == 'initial'}
    held = [key for key in rows if key.rpartition('.')[2].startswith('mass')]
    held.sort(key=lambda key: int(key.rpartition('.')[2][4:] or 1))
    masses = np.asarray(masses, float)
    masses = masses * min(1., min(rows[key]['maximum'] / m for key, m in zip(held, masses) if m > 0))
    out = {**dict(zip(held, masses)), next(k for k in rows if k.endswith('.temperature')): temperature, OUTFLOW: flow}
    if second is not None:
        out[OUTFLOW + '2'] = second
    return {key: float(f'{min(max(value, rows[key]["minimum"]), rows[key]["maximum"]):.6g}') for key, value in out.items()}
