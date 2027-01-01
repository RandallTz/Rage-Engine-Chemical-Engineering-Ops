"""A drawn plant (`rage.plant` v1) as an executable flowsheet of published units, and its result in the plant's own terms.

`calculation(plant)` answers three questions: which published unit fits each equipment, what is missing or wrong before a
run, and, when nothing is, the `rage.flowsheet` to solve. `summary(plant, result)` reads the published result back as streams
and equipment of the plant. Units, conversions between mass and moles and every total are calculated here, so that the
screen only displays. Nothing is replaced silently: equipment without a published unit, a unit without the substances of the
plant, or a condition that the unit does not take, is refused with its reason.
"""
import math

from backend import plant_assembly, plant_balance, plant_column, plant_steady
from backend.plant_document import PlantInputError, check_plant
from backend.plant_materials import amount, calculated_columns, composition, given_columns, quantity
from backend.plant_units import EQUIPMENT, OUTFLOW, discharge, feed as _feed, instance_data, is_feed, parameter as _parameter, shell, show as _show, unavailable
from core.modelo import published_templates as library
from core.modelo.flowsheet import FlowsheetError
from core.termodinamica import derived_bridge as bridge

FORMAT = 'rage.plant-calculation'
RESULT = 'rage.plant-result'
AROUND = 20.         # a unit inside a recycle is offered when the raw materials are within this factor of its range
MAX_UNITS = 64       # instances of a flowsheet (core/modelo/flowsheet.py)
STOPS = ('missing', 'wrong', 'unavailable')
QUANTITY = {'temperature': 'temperatura', 'jacket_temperature': 'temperatura', 'pressure': 'presion', 'duty': 'potencia',
            'heat_transfer': 'conductancia_termica', 'cross_section': 'area', 'split_fraction': 'adimensional', 'stages': 'adimensional', 'feed_stage': 'adimensional',
            'reflux_ratio': 'adimensional', 'distillate_flow': 'caudal_masico', 'distillate_purity': 'adimensional'}
LABEL = {'temperature': 'temperature', 'jacket_temperature': 'jacket temperature', 'pressure': 'pressure', 'duty': 'heat duty',
         'heat_transfer': 'heat transfer', 'cross_section': 'vessel cross-section', 'pressure_drop': 'pressure drop', 'split_fraction': 'fraction to outlet 2',
         'stages': 'number of stages', 'feed_stage': 'feed stage', 'reflux_ratio': 'reflux ratio', 'distillate_flow': 'distillate flow rate', 'distillate_purity': 'distillate purity'}
WHOLE = ('stages', 'feed_stage')
STATE = {'solid': 'a solid', 'gas': 'a gas', 'mixed': 'a mixture of solid and liquid or gas'}


def _names(values):
    values = list(values)
    return ', '.join(values[:-1]) + ' and ' + values[-1] if len(values) > 1 else ''.join(values)


class _Plant:
    """Indexes of the document and its streams followed through every level to equipment ports."""
    def __init__(self, plant):
        try:
            self.document = check_plant(plant)
            self.id = plant['id']
            self.substances = {s['id']: s for s in plant['substances']}
            self.by_cas = {s['cas']: s for s in plant['substances'] if s['cas']}
            self.package = plant['propertyPackage']
            self.materials = {m['id']: m for m in plant['materials']}
            self.blocks = {b['id']: b for b in plant['blocks']}
            self.streams = {s['id']: s for s in plant['streams']}
            self.equipment = [b for b in plant['blocks'] if b['level'] == 'equipment']
            self._follow()
        except (KeyError, TypeError, AttributeError, RecursionError) as error:
            raise PlantInputError('The plant document is damaged: a field is missing or refers to nothing.') from error

    def _follow(self):
        inner = {'from': {}, 'to': {}}
        for s in self.streams.values():
            if 'boundary' in s['to']:
                inner['from'][s['to']['boundary']] = s
            if 'boundary' in s['from']:
                inner['to'][s['from']['boundary']] = s

        def end(stream, side):
            e = stream[side]
            if 'port' in e:
                self.blocks[e['block']]
                return {'block': e['block'], 'port': e['port']}
            if 'material' in e:
                self.materials[e['material']]
                return {'material': e['material']}
            following = inner[side].get(stream['id'])
            return end(following, side) if following else None
        self.connections, self.feeds, self.products, self.open = [], [], [], []
        for s in self.streams.values():
            if 'boundary' in s['from'] or 'boundary' in s['to']:
                continue        # the same stream as the one it continues
            a, b = end(s, 'from'), end(s, 'to')
            row = {'id': s['id'], 'from': a, 'to': b}
            if a is None or b is None or 'port' not in a and 'port' not in b:
                self.open.append({**row, 'parent': s['parent']})
            elif 'port' in a and 'port' in b:
                self.connections.append(row)
            else:
                (self.feeds if 'material' in a else self.products).append(row)
        self.used = {(e['block'], e['port']) for row in (*self.connections, *self.feeds, *self.products)
                     for e in (row['from'], row['to']) if 'port' in e}
        self.upstream = {}
        for row in (*self.connections, *self.feeds):
            self.upstream.setdefault(row['to']['block'], []).append(row)

        self.recycles = self._recycles()
        self.circulating = self._circulating()

    def _recycles(self):
        """The connections that close a cycle when the plant is followed from its raw materials. Without them no cycle remains."""
        state, after, found = {}, {}, []
        for row in self.connections:
            after.setdefault(row['from']['block'], []).append(row)
        for start in dict.fromkeys([*(row['to']['block'] for row in self.feeds), *after]):
            if start in state:
                continue
            state[start], stack = 'open', [(start, iter(after.get(start, [])))]
            while stack:
                node, rows = stack[-1]
                row = next(rows, None)
                if row is None:
                    state[node] = 'done'
                    stack.pop()
                elif state.get(row['to']['block']) == 'open':
                    found.append(row)
                elif row['to']['block'] not in state:
                    state[row['to']['block']] = 'open'
                    stack.append((row['to']['block'], iter(after.get(row['to']['block'], []))))
        return found

    def reached(self, starts, rows):
        """The blocks that the material reaches from `starts` along `rows` of (from, to)."""
        after, seen, pending = {}, set(starts), list(starts)
        for a, b in rows:
            after.setdefault(a, []).append(b)
        while pending:
            for b in after.get(pending.pop(), []):
                if b not in seen:
                    seen.add(b)
                    pending.append(b)
        return seen

    def _circulating(self):
        """The blocks that are inside a recycle."""
        rows = [(row['from']['block'], row['to']['block']) for row in self.connections]
        back = [(b, a) for a, b in rows]
        return set().union(*(self.reached([r['to']['block']], rows) & self.reached([r['from']['block']], back) for r in self.recycles))


class _Findings(list):
    def add(self, severity, code, message, *, block=None, material=None, stream=None, field=None, subject='Plant'):
        self.append({'severity': severity, 'code': code, 'subject': subject, 'block': block, 'material': material, 'stream': stream,
                     'field': field, 'message': message})

    def of_block(self, block, severity, code, field, message):
        self.add(severity, code, message, block=block['id'], field=field, subject=block['name'])

    def of_material(self, material, severity, code, field, message):
        self.add(severity, code, message, material=material['id'], field=field, subject=material['name'])

    @property
    def stop(self):
        return any(row['severity'] in STOPS for row in self)


# --- raw materials -------------------------------------------------------------------------------------

def _raw_material(plant, material, findings):
    """{cas: mole fraction}, mass flow [kg/s], T and P of a liquid raw material; None for what is not usable."""
    say = lambda severity, code, field, message: findings.of_material(material, severity, code, field, message)
    out = {'moles': None, 'flow': None, 'temperature': None, 'pressure': None}
    if material['state'] is None:
        say('missing', 'state', 'state', 'Say whether it is solid, liquid or gas.')
    elif material['state'] != 'liquid':
        say('wrong', 'state', 'state', f'It is {STATE[material["state"]]}. The published units take a liquid feed only.')
    for field in ('temperature', 'pressure'):
        if material[field] is None:
            say('missing', field, field, f'Give its {field}.')
            continue
        try:
            value, _ = quantity(material[field], QUANTITY[field])
            if value <= 0:
                raise ValueError(f'"{material[field]["text"]} {material[field]["unit"]}" is not a possible {field}.')
            out[field] = value
        except ValueError as error:
            say('wrong', field, field, str(error))
    if not material['composition']['fractions']:
        say('missing', 'composition', 'composition', 'Give its composition.')
    else:
        parts, total, wrong = composition(material, plant.substances)
        for text in wrong:
            say('wrong', 'composition', 'composition', text)
        without = [plant.substances[k]['name'] for k, v in parts.items() if v > 0 and not plant.substances[k]['cas']]
        for name in without:
            say('wrong', 'substance_without_data', 'composition', f'{name} has no property data, so its stream cannot be calculated.')
        if not wrong and not without:
            out['moles'] = {plant.substances[k]['cas']: v / total for k, v in parts.items() if v > 0}
    if plant.package and out['moles']:
        species = tuple(out['moles'])
        try:
            weights = dict(zip(species, bridge.molar_masses(plant.package['id'], species, True)))
        except bridge.DerivedThermoError as error:
            say('wrong', 'property_package', 'composition', f'The property package has no data for this composition. {error}')
            weights = None
            out['moles'] = None
        if weights:
            if material['composition']['basis'] == 'mass':
                moles = {k: v / weights[k] for k, v in out['moles'].items()}
                whole = math.fsum(moles.values())
                out['moles'] = {k: v / whole for k, v in moles.items()}
            out['molarMass'] = math.fsum(v * weights[k] for k, v in out['moles'].items())
    if material['amount'] is None:
        say('missing', 'amount', 'amount', 'Give its amount as a flow rate, for example in kg/h.')
    else:
        try:
            value, kind = amount(material)
            if kind in ('masa', 'cantidad'):
                raise ValueError('The published units run continuously: give the amount as a flow rate, for example in kg/h.')
            if value <= 0:
                raise ValueError('The amount must be larger than zero.')
            if kind == 'caudal_masico':
                out['flow'] = value
            elif 'molarMass' in out:
                out['flow'] = value * out['molarMass']
        except ValueError as error:
            say('wrong', 'amount', 'amount', str(error))
    if out['moles'] and out['temperature'] and out['pressure'] and material['state'] == 'liquid':
        try:
            boiling = bridge.bubble_temperature(plant.package['id'], tuple(out['moles']), tuple(out['moles'].values()), out['pressure']) if plant.package else None
        except bridge.DerivedThermoError:
            boiling = None
        if boiling is not None and out['temperature'] > boiling:
            say('wrong', 'boiling', 'temperature', f'It is declared liquid, but at {_show(out["pressure"], "Pa")} it boils at {_show(boiling, "K")}.')
    return out


# --- published units -----------------------------------------------------------------------------------

def _library():
    """Every certified publication by id and version, and the reason of each refused one."""
    units, refused = {}, {}
    for row in library.list_published()['templates']:
        key = row['id'], row['templateVersion']
        if row['status'] == 'certified':
            units[key] = library.load(*key)
        else:
            refused[key] = row['message']
    assemblies, out = plant_assembly.published()
    return {**units, **assemblies}, {**refused, **out}


def _cas(unit):
    return {c['cas'] for c in unit['components']}


def _reaching(plant, block, chosen, raws):
    """(CAS of the substances that can reach a block, mass flow of the raw materials above it, whether part of it can leave before,
    whether it can go around)."""
    above, pending, feeds = set(), [block], set()
    while pending:
        for row in plant.upstream.get(pending.pop(), []):
            if 'material' in row['from']:
                feeds.add(row['from']['material'])
            elif row['from']['block'] not in above:
                above.add(row['from']['block'])
                pending.append(row['from']['block'])
    # A reacting block adds the species of its own unit: what enters it is not what leaves it.
    species = set().union(*(raws[m]['moles'] or () for m in feeds),
                          *(_cas(chosen[b]) for b in above if b in chosen and plant.blocks[b]['kind'] in ('stirred_reactor', 'fermenter')))
    flows = [raws[m]['flow'] for m in feeds]
    leaving = [row['from']['block'] for row in (*plant.connections, *plant.products)]
    return species, None if None in flows else math.fsum(flows), any(leaving.count(b) > 1 for b in above), bool(plant.circulating & {block, *above})


def _fit(plant, unit, species):
    """Why this unit does not cover the chosen package and substances; empty when it does."""
    reasons = []
    if plant.package and {'id': plant.package['id'], 'version': plant.package['version']} not in [
            {'id': p['id'], 'version': p['version']} for p in unit['packages']]:
        name = lambda p: f'{p["id"]} version {p["version"]}'
        reasons.append(f'It was published with the property package {_names(name(p) for p in unit["packages"])}, not {name(plant.package)}.')
    foreign = species - _cas(unit)
    if foreign:
        name = lambda cas: plant.by_cas[cas]['name'] if cas in plant.by_cas else cas
        reasons.append(f'It does not cover {_names(sorted(name(c) for c in foreign))}. It works with {_names(c["name"] for c in unit["components"])}.')
    return reasons


def _reference(unit):
    return {'id': unit['id'], 'version': unit['templateVersion'], 'fingerprint': unit['certificate']['fingerprint']}


def _span(unit):
    """The total flow that a unit takes, kg/s: (least, most). The inlets of a mixer may be empty, so its least flow is that of its outlet."""
    rows = [_parameter(unit, _feed(f['port'])['flow']) for f in unit['feeds']]
    return (rows[0]['minimum'], rows[0]['maximum']) if len(rows) == 1 else (_parameter(unit, OUTFLOW)['minimum'], math.fsum(r['maximum'] for r in rows))


def _choose(plant, units, refused, raws, findings):
    """({block: publication}, availability rows)."""
    chosen, rows = {}, []
    for block in plant.equipment:
        reference, drawn = block['template'], EQUIPMENT.get(block['kind'])
        unit = units.get((reference['id'], reference['version'])) if reference else None
        if unit and drawn and unit['unit'] == drawn['unit'] and unit['certificate']['fingerprint'] == reference['fingerprint']:
            chosen[block['id']] = unit
    for block in plant.equipment:
        drawn, say = EQUIPMENT.get(block['kind']), lambda *a: findings.of_block(block, *a)
        row = {'block': block['id'], 'status': 'unavailable', 'reason': None, 'calculatedAs': None, 'options': [], 'chosen': None, 'proposed': None}
        rows.append(row)
        if block['basis']['type'] == 'assumed':
            row['reason'] = 'It is marked as assumed. The Engine calculates it only when it is marked as calculated.'
            say('unavailable', 'assumed', 'basis', row['reason'])
            continue
        if drawn is None:
            row['reason'] = unavailable(block['kind'])
            say('unavailable', 'no_published_unit', 'template', row['reason'])
            continue
        row['calculatedAs'] = drawn['calculatedAs']
        connected = block['id'] in plant.upstream
        species, flow, divided, around = _reaching(plant, block['id'], chosen, raws)
        if not connected or not species:
            species = {s['cas'] for s in plant.substances.values() if s['cas']} if not connected else set()
        options = []
        for key, unit in units.items():
            if unit['unit'] != drawn['unit']:
                continue
            reasons, (least, most) = _fit(plant, unit, species), _span(unit)
            covered = not reasons
            size = flow is None or not connected or least <= flow * (1 + 1e-9) and (divided or flow <= most * (1 + 1e-9))
            if around and not size:         # the flow is a result there; `plant_steady` compares it with the range
                size = least <= flow * AROUND and flow <= most * AROUND
            if covered and not size:
                reasons.append(f'It takes {_show(least, "kg/s")} to {_show(most, "kg/s")}; the plant feeds {_show(flow, "kg/s")}.')
            options.append({'reference': _reference(unit), 'title': unit['title'], 'summary': unit['summary'], 'limits': list(unit['limits']),
                            'substances': [{'name': c['name'], 'cas': c['cas']} for c in unit['components']],
                            'flow': {'minimum': least, 'maximum': most, 'unit': 'kg/s'},
                            'fits': not reasons, 'covers': covered, 'reasons': reasons, 'extra': len(_cas(unit) - species)})
        row['options'] = options
        best = [o for o in options if o['fits']]
        best = [o for o in best if o['extra'] == min(p['extra'] for p in best)]
        if (divided or around) and flow is not None:        # the size of what arrives is a result: prefer the unit that also takes all of the feed
            best = [o for o in best if o['flow']['minimum'] <= flow <= o['flow']['maximum']] or best
        row['proposed'] = best[0]['reference'] if len(best) == 1 else None
        for option in options:
            del option['extra']
        if block['id'] in chosen:
            unit = chosen[block['id']]
            row.update(status='chosen', chosen=_reference(unit))
            wrong = _fit(plant, unit, species)
            if wrong:
                row.update(status='unavailable', reason=' '.join(wrong))
                say('wrong', 'unit_does_not_fit', 'template', row['reason'])
            continue
        if block['template']:
            key = block['template']['id'], block['template']['version']
            unit = units.get(key)
            row['reason'] = (refused[key] if key in refused else f'The Engine has no published unit {key[0]} version {key[1]}.' if unit is None else
                             'The chosen unit calculates another kind of equipment.' if unit['unit'] != drawn['unit'] else
                             'The chosen unit was published again with other content. Choose it again.')
            row['status'] = 'choose' if any(o['fits'] for o in options) else 'unavailable'
            say('unavailable' if key in refused else 'wrong', 'unit_changed', 'template', row['reason'])
        elif any(o['fits'] for o in options):
            row.update(status='choose', reason='Choose the published unit that calculates it.')
            say('missing', 'choose_unit', 'template', row['reason'])
        else:
            outdated = [text for (key, _), text in refused.items()]
            row['reason'] = ('No published unit fits. ' + ' '.join(f'{o["title"]}: {" ".join(o["reasons"])}' for o in options) if options else
                             'Its published units cannot be used now. ' + ' '.join(outdated) if outdated else unavailable(block['kind']))
            say('unavailable', 'no_unit_fits', 'template', row['reason'])
    return chosen, rows


# --- the flowsheet ---------------------------------------------------------------------------------------

def _block_data(plant, block, unit, findings):
    """({datum: SI value} of the declared conditions, each compared with the published range, and the wanted temperature or None)."""
    drawn, data, wanted = EQUIPMENT[block['kind']], {}, None
    for key, found in drawn['wanted'].items():
        if key in block['conditions'] and found in block['conditions']:
            findings.of_block(block, 'wrong', 'given_twice', 'conditions.' + key, f'Give its {LABEL[key]} or its {LABEL[found]}, not both: one is the result of the other.')
        elif key not in block['conditions'] and found not in block['conditions']:
            findings.of_block(block, 'missing', 'condition', 'conditions.' + found, f'Give its {LABEL[found]} or its {LABEL[key]}.')
    for key in drawn['required']:
        if key not in block['conditions']:
            findings.of_block(block, 'missing', 'condition', 'conditions.' + key, f'Give its {LABEL[key]}.')
    choices = drawn.get('one_of', ())
    given = [key for key in choices if key in block['conditions']]
    if choices and len(given) != 1:
        options = ', '.join(LABEL[key] for key in choices[:-1]) + ' or ' + LABEL[choices[-1]]
        findings.of_block(block, 'wrong' if given else 'missing', 'given_twice' if given else 'condition', 'conditions.' + (given[-1] if given else choices[0]),
                          f'With its stages, pressure and reflux ratio, one more value fixes the column: its {options}. '
                          + (f'It has {len(given)}: keep one, because each one is the result of the others.' if given else 'Give one of them.'))
    for key, written in block['conditions'].items():
        field, label = 'conditions.' + key, LABEL.get(key, key.replace('_', ' '))
        if key not in drawn['conditions'] and key not in drawn['wanted']:
            findings.of_block(block, 'wrong', 'condition_not_taken', field,
                              f'Remove its {label}. ' + drawn['computed'].get(key, 'The published unit does not take it.'))
            continue
        try:
            value, _ = quantity(written, QUANTITY[key])
        except ValueError as error:
            findings.of_block(block, 'wrong', 'condition', field, f'Its {label}: {error}')
            continue
        if key in drawn['wanted']:
            lo, hi = bridge.temperature_range(unit['packages'][0]['id'], tuple(c['cas'] for c in unit['components']), unit['unit'] != 'two-phase-drum')
            if lo <= value <= hi:
                wanted = value if drawn['wanted'][key] not in block['conditions'] else None
            else:
                findings.of_block(block, 'wrong', 'out_of_range', field, f'Its {label} is {_show(value, "K")}. The property package covers {_show(lo, "K")} to {_show(hi, "K")}.')
            continue
        row = _parameter(unit, drawn['conditions'][key])
        if key in WHOLE and value != round(value):
            findings.of_block(block, 'wrong', 'condition', field, f'Its {label} must be a whole number.')
            continue
        if _inside(row, value):
            data[row['id']] = _clamp(row, value)
        else:
            findings.of_block(block, 'wrong', 'out_of_range', field, f'Its {label} is {_show(value, row["unit"])}. {_range(row)}')
    if unit['unit'] == plant_column.UNIT:
        if data.get(plant_column.FEED_STAGE, 0) > data.get(plant_column.STAGES, math.inf):
            findings.of_block(block, 'wrong', 'out_of_range', 'conditions.feed_stage', 'Its feed stage is below its last stage. Stages are counted from the top, and the last one is the reboiler.')
            del data[plant_column.FEED_STAGE]
        data.setdefault(plant_column.PRESSURE, _parameter(unit, plant_column.PRESSURE)['default'])
    return data, wanted


def _inside(row, value):
    slack = 1e-12 * max(abs(row['minimum']), abs(row['maximum']))
    return row['minimum'] - slack <= value <= row['maximum'] + slack


def _clamp(row, value):
    return min(max(value, row['minimum']), row['maximum'])


def _range(row):
    return f'The published unit covers {_show(row["minimum"], row["unit"])} to {_show(row["maximum"], row["unit"])}.'


def _feed_data(plant, material, raw, unit, port, findings):
    """Data and composition of the feed port that a raw material reaches."""
    data, compositions = {}, {}
    for field, key in _feed(port).items():
        value, row = raw[field], _parameter(unit, key)
        if value is None:
            continue
        if _inside(row, value):
            data[key] = _clamp(row, value)
        else:
            findings.of_material(material, 'wrong', 'out_of_range', 'amount' if field == 'flow' else field,
                                 f'Its {"flow rate" if field == "flow" else field} is {_show(value, row["unit"])}. {_range(row)}')
    if raw['moles'] and not set(raw['moles']) - _cas(unit):
        feed = next(f for f in unit['feeds'] if f['port'] == port)
        parts = {c['id']: raw['moles'].get(c['cas'], 0.) for c in unit['components']}
        if feed['basis'] != 'molar':
            weights = dict(zip((c['id'] for c in unit['components']),
                               bridge.molar_masses(unit['packages'][0]['id'], tuple(c['cas'] for c in unit['components']), True)))
            total = math.fsum(parts[k] * weights[k] for k in parts)
            parts = {k: parts[k] * weights[k] / total for k in parts}
        for component in unit['components']:
            key, value = component['id'], parts[component['id']]
            if not feed['minimum'][key] - 1e-12 <= value <= feed['maximum'][key] + 1e-12:
                findings.of_material(material, 'wrong', 'out_of_range', 'composition',
                                     f'Its {"mole" if feed["basis"] == "molar" else "mass"} fraction of {component["name"]} is {value:.4g}. '
                                     f'The published unit covers {feed["minimum"][key]:g} to {feed["maximum"][key]:g}.'
                                     + (' It needs at least a trace of every substance that it works with.' if value == 0 else ''))
        compositions[port] = {k: min(max(v, feed['minimum'][k]), feed['maximum'][k]) for k, v in parts.items()}     # rounding at a limit
    return data, compositions


def _topology(plant, chosen, findings):
    for row in plant.open:
        stream = plant.streams[row['id']]
        side = 'comes from' if row['from'] is None else 'reaches'
        findings.add('missing', 'open_stream', f'It {side} no equipment. Continue it inside each stage and operation that it crosses.',
                     stream=row['id'], block=stream['parent'], subject=f'Stream {stream["name"]}')
    for block in plant.blocks.values():
        if block['level'] != 'equipment' and block['basis']['type'] == 'assumed':
            findings.of_block(block, 'unavailable', 'assumed', 'basis', 'It is marked as assumed. The Engine calculates equipment only, so mark it as calculated and draw its equipment.')
        if block['level'] == 'operation' and block['conditions']:
            findings.of_block(block, 'note', 'operation_conditions', 'conditions', 'The conditions of the operation are not used. Those of its equipment are.')
    if not plant.equipment:
        findings.add('missing', 'no_equipment', 'Draw at least one piece of equipment.')
    for block in plant.equipment:
        drawn = EQUIPMENT.get(block['kind'])
        if drawn is None:
            continue
        inlets = [port for port, own in drawn['ports'].items() if is_feed(own)]
        joined = [port for port in inlets if (block['id'], port) in plant.used]
        if len(inlets) > 1 and len(joined) < 2:
            findings.of_block(block, 'missing', 'open_port', 'connections', 'Connect at least two of its inlets.')
        for port in drawn['ports']:
            if port != 'heat' and (block['id'], port) not in plant.used and (len(inlets) == 1 or port not in inlets):
                findings.of_block(block, 'missing', 'open_port', 'connections', f'Connect its {port}.')
        for port, text in drawn.get('closed', {}).items():
            if (block['id'], port) in plant.used:
                findings.of_block(block, 'unavailable', 'closed_port', 'connections', text)
    for row in plant.connections:
        a, b = (plant.blocks[row[side]['block']] for side in ('from', 'to'))
        name = f'Stream {plant.streams[row["id"]]["name"]}'
        if row['from']['port'] in ('heat', 'work') or row['to']['port'] in ('heat', 'work'):
            findings.add('unavailable', 'energy_connection', 'Connections of heat or shaft work between equipment are not calculated from a plant yet. Remove it and give each heat duty.',
                         stream=row['id'], subject=name)
        elif EQUIPMENT.get(a['kind'], {}).get('ports', {}).get(row['from']['port']) == 'vapour':
            findings.add('unavailable', 'vapour_connection', f'It carries vapour from {a["name"]} to {b["name"]}. ' + (
                f'{b["name"]} is calculated as {EQUIPMENT[b["kind"]]["calculatedAs"]}, so it takes no vapour.' if b['kind'] in EQUIPMENT and 'vapour' not in EQUIPMENT[b['kind']]['ports'] else
                f'No published unit has been solved with a vapour feed yet: the vapour leaves at the pressure of {a["name"]}, and nothing in the units makes it flow into another vessel.')
                + ' Take it to a product.', stream=row['id'], subject=name)
        elif a['id'] in chosen and b['id'] in chosen and _cas(chosen[a['id']]) != _cas(chosen[b['id']]):
            text = lambda block: f'{block["name"]} works with {_names(c["name"] for c in chosen[block["id"]]["components"])}'
            findings.add('wrong', 'other_substances', f'The two units must work with the same substances: {text(a)}, and {text(b)}.', stream=row['id'], subject=name)
    rows = [(row['from']['block'], row['to']['block']) for row in plant.connections]
    fed = plant.reached([row['to']['block'] for row in plant.feeds], rows)
    empties = plant.reached([row['from']['block'] for row in plant.products], [(b, a) for a, b in rows])
    for row in plant.recycles:
        name, at = f'Recycle {plant.streams[row["id"]]["name"]}', row['to']['block']
        if at not in fed:
            findings.add('wrong', 'recycle', 'Nothing enters this recycle. Join it with a raw material in a mixer.', stream=row['id'], subject=name)
        elif at not in empties:
            findings.add('wrong', 'recycle', 'Nothing leaves this recycle, so it would fill up. Take a part of it to a product, for example with a splitter.', stream=row['id'], subject=name)


def calculation(document):
    """What the Engine can calculate of this plant now, what is missing, and the flowsheet when nothing is."""
    return _calculation(document)[0]


def _calculation(document):
    """The answer, and the columns of the plant: {block: (number, data)}."""
    plant, findings = _Plant(document), _Findings()
    raws = {}
    if not plant.substances:
        findings.add('missing', 'substances', 'Choose the substances of the process.', subject='Substances', field='substances')
    if not plant.package:
        findings.add('missing', 'property_package', 'Choose how the properties of the substances are calculated.', subject='Property package', field='propertyPackage')
    if not any(m['role'] == 'raw_material' for m in plant.materials.values()):
        findings.add('missing', 'raw_material', 'Add the raw material that enters the plant.', subject='Raw material')
    connected = {row[side]['material'] for row in (*plant.feeds, *plant.products) for side in ('from', 'to') if 'material' in row[side]}
    streams = {row[side]['material'] for row in plant.open for side in ('from', 'to') if row[side] and 'material' in row[side]}
    try:
        for material in plant.materials.values():
            if material['role'] == 'raw_material':
                raws[material['id']] = _raw_material(plant, material, findings)
            if material['id'] not in connected | streams:
                findings.of_material(material, 'missing', 'not_connected', 'connections', 'Connect it to the plant.')
        units, refused = _library()
        chosen, availability = _choose(plant, units, refused, raws, findings)
        _topology(plant, chosen, findings)
        model, start, columns = _flowsheet(plant, chosen, raws, findings)
        materials = given_columns(plant.materials.values(), plant.substances, plant.package)
    except (KeyError, TypeError, AttributeError) as error:
        raise PlantInputError('The plant document is damaged: a field is missing or has another type.') from error
    from core.compilador.flowsheet_network import selection_for
    selection = selection_for(model, 'steady') if model else None
    if start:
        start = {'format': 'rage.flowsheet-start', 'version': 1, 'sourceSignature': selection['sourceSignature'], 'instances': start}
    return {'format': FORMAT, 'version': 1, 'plant': plant.id, 'ready': model is not None, 'availability': availability, 'findings': list(findings), 'materials': materials,
            'model': model, 'selection': selection, 'start': start or None}, columns


def _flowsheet(plant, chosen, raws, findings):
    values, compositions, wanted = {}, {}, {}
    listed = set()
    for block in plant.equipment:
        unit = chosen.get(block['id'])
        if unit is None:
            continue
        for component in unit['components']:
            if component['cas'] not in plant.by_cas and component['cas'] not in listed:
                listed.add(component['cas'])
                findings.add('missing', 'substances', f'Add {component["name"]} ({component["cas"]}) to the substances of the plant: {unit["title"]} works with it.',
                             subject='Substances', field='substances')
        values[block['id']], temperature = _block_data(plant, block, unit, findings)
        if temperature is not None:
            wanted[block['id']] = temperature
        joined = {EQUIPMENT[block['kind']]['ports'].get(row['to']['port']) for row in plant.upstream.get(block['id'], [])}
        for inlet in unit['feeds'] if len(unit['feeds']) > 1 else ():
            if inlet['port'] not in joined:         # an inlet of a mixer that is not connected brings nothing
                values[block['id']][_feed(inlet['port'])['flow']] = 0.
        for row in plant.upstream.get(block['id'], []):
            if 'material' in row['from'] and row['to']['port'] in EQUIPMENT[block['kind']]['ports']:
                port = EQUIPMENT[block['kind']]['ports'][row['to']['port']]
                data, parts = _feed_data(plant, plant.materials[row['from']['material']], raws[row['from']['material']], unit, port, findings)
                values[block['id']].update(data)
                raw, vessel = raws[row['from']['material']], _parameter(unit, EQUIPMENT[block['kind']]['conditions']['pressure'])
                inside = values[block['id']].get(vessel['id'], vessel['default'])
                if raw['pressure'] and raw['pressure'] < inside * (1 - 1e-9):
                    findings.of_material(plant.materials[row['from']['material']], 'note', 'feed_below_vessel', 'pressure',
                                         f'It arrives at {_show(raw["pressure"], "Pa")}, below the {_show(inside, "Pa")} of {block["name"]}. A real plant needs a pump, and its work is not in this calculation.')
                compositions.setdefault(block['id'], {}).update(parts)
    for row in plant.connections:
        # The liquid leaves the unit above against the pressure of the vessel that receives it.
        a, b = (plant.blocks[row[side]['block']] for side in ('from', 'to'))
        port = EQUIPMENT[a['kind']]['ports'].get(row['from']['port']) if a['id'] in chosen and b['id'] in chosen else None
        if port in (None, 'vapour'):
            continue
        pressure = _parameter(chosen[b['id']], EQUIPMENT[b['kind']]['conditions']['pressure'])
        value = values[b['id']].get(pressure['id'], pressure['default'])
        limit = _parameter(chosen[a['id']], discharge(port))
        if _inside(limit, value):
            values[a['id']][limit['id']] = _clamp(limit, value)
        else:
            findings.of_block(b, 'wrong', 'out_of_range', 'conditions.pressure', f'It receives liquid from {a["name"]} at {_show(value, "Pa")}. {a["name"]} can discharge '
                              f'at {_show(limit["minimum"], "Pa")} to {_show(limit["maximum"], "Pa")}.')
    profiles, held = plant_steady.check(plant, chosen, values, wanted, raws, plant.recycles, findings)
    size = sum(int(values[b].get(plant_column.STAGES, 0)) + 1 if unit['unit'] == plant_column.UNIT else 1 for b, unit in chosen.items())
    if size > MAX_UNITS:
        findings.add('unavailable', 'too_many_units', f'It has {size} units, counting each stage of a column and its condenser. The Engine calculates at most {MAX_UNITS} together.', field='blocks')
    for block in plant.equipment:
        if block['id'] in chosen:
            fed = {key for f in chosen[block['id']]['feeds'] for key in _feed(f['port']).values()}      # a feed value that is still absent has its own finding, or comes through a connection
            own_pressure = plant_column.PRESSURE if 'pressure' not in block['conditions'] else None
            assumed = [p for p in chosen[block['id']]['parameters'] if p['group'] not in ('initial', 'discharge', 'specification') and (p['id'] not in values[block['id']] or p['id'] == own_pressure) and p['id'] not in fed
                       and p['id'] not in [EQUIPMENT[block['kind']]['conditions'][k] for k in (*EQUIPMENT[block['kind']]['required'], *EQUIPMENT[block['kind']]['wanted'].values())]]
            if assumed:
                findings.of_block(block, 'note', 'unit_values', 'conditions', 'Values of the published unit in use: ' + '; '.join(
                    f'{p["name"].lower()} {_show(p["default"], p["unit"])}' for p in assumed) + '.')
    if findings.stop:
        return None, None, {}
    columns, pieces, number = {}, [], 0
    taken = {*plant.streams, *plant.blocks}
    for block in plant.equipment:
        unit = chosen[block['id']]
        if unit['unit'] == plant_column.UNIT:
            number = plant_column.free_number(number, taken)
            columns[block['id']] = number, data = number, values[block['id']]
            joined = {EQUIPMENT[block['kind']]['ports'][port] for own, port in plant.used if own == block['id']}
            pieces.append((unit, plant_column.parts(number, unit, data, profiles[block['id']], compositions.get(block['id']), joined)))
    # The name of the model takes part in the identity of its units. It is the same for every plant, so that a unit is prepared once.
    model = shell('plant', next((u['units']['stage'] if u['unit'] == plant_column.UNIT else u) for u in chosen.values()))
    taken = {row['id'] for row in (*plant.connections, *plant.feeds, *plant.products)}

    def point(end):
        port = EQUIPMENT[plant.blocks[end['block']]['kind']]['ports'][end['port']]
        instance, port = plant_column.endpoint(*columns[end['block']], port) if end['block'] in columns else (end['block'], port)
        return {'instance': instance, 'port': port}
    exposures = [{'id': row['id'], **point(end)}
                 for rows, side in ((plant.feeds, 'to'), (plant.products, 'from')) for row in rows for end in (row[side],)]
    for block in plant.equipment:
        drawn = EQUIPMENT[block['kind']]
        if drawn['heat']:
            exposures.append({'id': _own_id(block['id'], 'heat', taken), 'instance': block['id'], 'port': drawn['heat']})
        exposures += [{'id': _own_id(block['id'], own, taken), 'instance': block['id'], 'port': own} for port, own in drawn['ports'].items()
                      if is_feed(own) and (block['id'], port) not in plant.used]
    model['flowsheet'] = {
        'format': 'rage.flowsheet', 'version': 1, 'id': 'plant',
        'templates': {unit['id']: unit['model'] for own in chosen.values() for unit in own.get('units', {'': own}).values()},
        'instances': [{'id': block['id'], 'template': chosen[block['id']]['id'],
                       'data': instance_data(chosen[block['id']], values[block['id']]),
                       **({'compositions': compositions[block['id']]} if compositions.get(block['id']) else {})} for block in plant.equipment if block['id'] not in columns]
                     + [row for _, piece in pieces for row in piece['instances']],
        'connections': [{'id': row['id'], 'from': point(row['from']), 'to': point(row['to'])} for row in plant.connections] + [row for _, piece in pieces for row in piece['connections']],
        'recycles': [row['id'] for row in plant.recycles] + [key for _, piece in pieces for key in piece['recycles']],
        'exposures': exposures + [row for _, piece in pieces for row in piece['exposures']]}
    from core.modelo.flowsheet import read_flowsheet
    try:
        library.admit(model)
        read_flowsheet(model)
    except FlowsheetError as error:
        _locate(plant, error, findings)
        return None, None, {}
    # With a column every unit has a start: one that begins far away can take the stages out of reach of Newton.
    start = {key: row for key, row in held.items() if key not in columns} if columns else {}
    for identity, (number, data) in columns.items():
        start.update(plant_column.start(number, chosen[identity], data, profiles[identity])[0])
    return model, start, columns


def _own_id(block, port, taken):
    """An identity for a port that the drawing does not show as a stream."""
    identity = block[:63 - len(port)] + '-' + port
    while identity in taken:
        identity = identity[:62] + '_h' if len(identity) < 63 else identity[:-2] + 'x_'
    taken.add(identity)
    return identity


def _locate(plant, error, findings):
    """A refusal of the Engine's own admission, placed on the stream or equipment that it names."""
    path = str((getattr(error, 'diagnostics', None) or [{}])[0].get('path', ''))
    stream = next((s for s in plant.streams.values() if f'flowsheet.connections.{s["id"]}' in (path, path.rpartition('.')[0])), None)
    if stream:
        text = ('The two units were published with another property package or energy reference, so they cannot be connected. Choose units of the same size.'
                if getattr(error, 'code', '') == 'flowsheet_thermodynamic_mismatch' else str(error))
        return findings.add('wrong', 'engine_refusal', text, stream=stream['id'], subject=f'Stream {stream["name"]}')
    return findings.add('wrong', 'engine_refusal', str(error))


# --- the result ------------------------------------------------------------------------------------------

def _stream(plant, row, by_cas):
    """One stream with its total and each substance, in mass and in moles (SI)."""
    mass, parts = row['massFlow'], row['components']
    moles = math.fsum(p['massFlow'] / p['molarMass'] for p in parts)
    end = lambda side, material: ({'block': side['instanceId'], 'material': None} if side else {'block': None, 'material': material})
    ends = {e['id']: e for e in (*plant.feeds, *plant.products)}.get(row['id'])
    outside = next((ends[s]['material'] for s in ('from', 'to') if ends and 'material' in ends[s]), None)
    return {'id': row['id'], 'name': plant.streams[row['id']]['name'], 'from': end(row['from'], outside), 'to': end(row['to'], outside),
            'massFlow': mass, 'molarFlow': moles, 'temperature': row['temperature'], 'pressure': row['pressure'], 'phase': row['phase'],
            'vapourFraction': row['vapourFraction'], 'specificEnthalpy': row['specificEnthalpy'], 'reason': row.get('reason'),
            'substances': [{'substance': by_cas[p['cas']]['id'], 'massFlow': p['massFlow'], 'molarFlow': p['massFlow'] / p['molarMass'],
                            'massFraction': p['massFlow'] / mass if mass > 0 else None,
                            'moleFraction': p['massFlow'] / p['molarMass'] / moles if moles > 0 else None} for p in parts]}


def _balance(inlet, outlet, exchanged=()):
    difference = math.fsum((*inlet, *exchanged, *(-v for v in outlet)))
    return {'entering': math.fsum(inlet), 'leaving': math.fsum(outlet), 'difference': difference}


def _relative(row, scale):
    return {**row, 'relative': abs(row['difference']) / scale if scale > 0 else 0.}


def _saturated(row):
    """The liquid of a drum is at its boiling point, where rounding decides on which side it falls: it does not boil in the next vessel."""
    return row['code'] == 'liquid_above_bubble_point' and 'bubbleTemperature' in row and row['temperature'] - row['bubbleTemperature'] < 0.01


def _message(plant, row, inner):
    """A notice in the names of the drawing. `inner`: {instance of a column: (its block, its place in words)}."""
    text = row['message']
    own, place = inner.get(row.get('instanceId'), (row.get('instanceId'), ''))
    block = plant.blocks.get(own)
    if block:
        text = text.replace(f'Instance {row["instanceId"]}', block['name'] + place, 1)
        if row['code'] == 'liquid_above_bubble_point':
            text = (f'{block["name"]}{place}: the liquid would boil. It reaches {_show(row["temperature"], "K")}'
                    + (f', above its boiling point of {_show(row["bubbleTemperature"], "K")}' if 'bubbleTemperature' in row else '')
                    + f' at {_show(row["limit"], "Pa")}. This unit holds liquid only, so its result is not physical.')
    return text


def _missed(plant, equipment):
    """A notice for each unit whose wanted temperature is not the one that the Engine calculated with the heat duty found for it."""
    out = []
    for row in equipment:
        block = plant.blocks[row['block']]
        if 'temperature' in block['conditions'] and EQUIPMENT[block['kind']]['wanted']:
            wanted, _ = quantity(block['conditions']['temperature'], QUANTITY['temperature'])
            if row['temperature'] is None or abs(row['temperature'] - wanted) > 0.01:
                reached = 'an unknown temperature' if row['temperature'] is None else _show(row['temperature'], 'K')
                out.append({'code': 'temperature_not_reached', 'block': block['id'], 'stream': None,
                            'message': f'{block["name"]}: the heat duty found for {_show(wanted, "K")} gives {reached}. Give its heat duty instead.'})
    return out


def _not_met(plant, rows):
    """A notice for each column whose distillate is not the one that was asked for."""
    out = []
    for row in rows:
        block = plant.blocks[row['from']['instanceId']] if row['from'] and row['from']['instanceId'] in plant.blocks else None
        if block is None or block['kind'] != 'distillation_column' or row['from']['port'] != 'distillate':
            continue
        moles = [p['massFlow'] / p['molarMass'] for p in row['components']]
        for key, value in (('distillate_flow', row['massFlow']), ('distillate_purity', moles[plant_column.LIGHT] / math.fsum(moles))):
            if key in block['conditions']:
                wanted, _ = quantity(block['conditions'][key], QUANTITY[key])
                if abs(value - wanted) > 1e-5 * wanted:
                    unit = 'kg/s' if key == 'distillate_flow' else '1'
                    out.append({'code': 'specification_not_reached', 'block': block['id'], 'stream': row['id'],
                                'message': f'{block["name"]}: the heat duty found for a {LABEL[key]} of {_show(wanted, unit)} gives {_show(value, unit)}. Give its heat duty instead.'})
    return out


def _empty(plant, rows):
    """A notice for each outlet through which nothing flows."""
    out = []
    for row in rows:
        if row['massFlow'] == 0 and row['from']:
            block, port = plant.blocks[row['from']['instanceId']], row['from']['port']
            what = f'no {port} forms' if port in ('vapour', 'liquid') and block['kind'] == 'flash_drum' else 'nothing leaves'
            out.append({'code': 'no_flow', 'block': block['id'], 'stream': row['id'],
                        'message': f'{block["name"]}: {what} at these conditions, so the stream {plant.streams[row["id"]]["name"]} is empty.'})
    return out


def summary(document, result):
    """The published result of this plant as streams, equipment and totals. It refuses a result of another plant or of an earlier edit."""
    from core.compilador.flowsheet_network import read_result
    made, columns = _calculation(document)
    if not made['ready']:
        raise FlowsheetError('plant_not_ready', 'plant', 'This plant cannot be calculated now, so no result belongs to it.')
    try:
        result = read_result(result, made['selection'])
    except FlowsheetError as error:
        raise FlowsheetError('plant_result_stale', 'result', f'The result does not belong to the current plant. {error}') from error
    except (KeyError, TypeError, AttributeError, IndexError) as error:
        raise FlowsheetError('plant_result_invalid', 'result', 'Expected a published result of the Engine.') from error
    plant = _Plant(document)
    provenance = result['procedencia']
    expected = {row['id'] for row in (*plant.connections, *plant.feeds, *plant.products)}
    drawn = made['model']['flowsheet']
    hidden = {row['id'] for row in (*drawn['exposures'], *drawn['connections'])} - expected        # the empty inlets of a mixer, the inside of a column
    every = provenance.get('networkStreams', {}).get('rows', [])
    inner = {}
    for identity, (number, data) in columns.items():
        inner[plant_column.name(number, 'condenser')] = identity, ', condenser'
        inner.update({plant_column.name(number, j): (identity, f', stage {j}') for j in range(1, int(data[plant_column.STAGES]) + 1)})
    ports = {end: port for port, end in EQUIPMENT['distillation_column']['ports'].items()}

    def outer(side):
        """An end of a stream inside a column as a port of the drawn equipment."""
        return {**side, 'instanceId': inner[side['instanceId']][0], 'port': ports[side['port']]} if side and side['instanceId'] in inner else side
    rows = [{**row, 'from': outer(row['from']), 'to': outer(row['to'])} for row in every if row['id'] not in hidden]
    streams = [_stream(plant, row, plant.by_cas) for row in rows]
    if result['estado'] != 'resuelto' or {row['id'] for row in streams} != expected:
        raise FlowsheetError('plant_result_incomplete', 'result', 'The Engine did not publish a complete steady result.')
    # The solution was checked when it was made; this result can come from elsewhere.
    plant_balance.require(made['model'], result, 'result', lambda own: plant.blocks[inner.get(own, (own,))[0]]['name'] + inner.get(own, ('', ''))[1])
    series = {row['id']: row for row in result['series']}
    network = result['indexedNetwork']
    labels = {row['seriesId']: row['label'] for row in network.get('display', [])}
    stages = {row['instanceId']: network['stages'][row['index'] - 1] for row in provenance['flowsheetCompilation']['stages']}
    powers = {row['portId']: series[row['variables']['power']] for row in (*network['endPorts'], *network['sidePorts']) if row['kind'] == 'heat'}
    heat = {row['instance']: float(powers[row['id']]['valores']) for row in drawn['exposures'] if row['id'] in powers}
    equipment = []
    chosen = {row['block']: row for row in made['availability']}
    for block in plant.equipment:
        if block['id'] in columns:
            column = plant_column.seen(*columns[block['id']], every, heat, lambda cas: plant.by_cas[cas]['id'])
            equipment.append({'block': block['id'], 'unit': chosen[block['id']]['chosen'], 'calculatedAs': chosen[block['id']]['calculatedAs'], 'heat': column['condenserHeat'] + column['reboilerHeat'],
                              'work': None, 'temperature': None, 'liquidVolume': None, 'outletPhase': None, 'column': column})
            continue
        own = {labels.get(key): series[key] for key in stages[block['id']]['seriesIds'] if labels.get(key) in ('Temperature', 'Liquid volume')}
        value = lambda label: float(own[label]['valores']) if label in own and own[label]['valores'] is not None else None
        leaving = [row['phase'] for row in rows if row['from'] and row['from']['instanceId'] == block['id']]
        equipment.append({'block': block['id'], 'unit': chosen[block['id']]['chosen'], 'calculatedAs': chosen[block['id']]['calculatedAs'],
                          'heat': heat.get(block['id'], 0.), 'work': None, 'temperature': value('Temperature'), 'liquidVolume': value('Liquid volume'),
                          'outletPhase': leaving[0] if len(leaving) == 1 else None})       # several outlets: each stream says its own
    entering, products = ([row for row in rows if row['kind'] == kind] for kind in ('inlet', 'outlet'))
    flows = lambda side, cas=None: [math.fsum(p['massFlow'] for p in row['components'] if cas is None or p['cas'] == cas) for row in side]
    energy = lambda side: [row['massFlow'] * row['specificEnthalpy'] if row['massFlow'] else 0. for row in side]
    heats = [row['heat'] for row in equipment]
    total = math.fsum(flows(entering))
    # The enthalpies carry an arbitrary reference, so the energy residual is compared with the energy exchanged and its change along the plant.
    change = sum(abs(h) for h in heats) or max(abs(math.fsum(energy(products)) - math.fsum(energy(entering))), total)
    species = sorted({p['cas'] for row in rows for p in row['components']}, key=list(plant.by_cas).index)
    return {'format': RESULT, 'version': 1, 'plant': plant.id, 'mode': 'steady', 'sourceSignature': provenance['firma'], 'streams': streams, 'equipment': equipment,
            'materials': calculated_columns(streams, plant.substances),
            'balance': {'mass': _relative(_balance(flows(entering), flows(products)), total),
                        'energy': {**_relative(_balance(energy(entering), energy(products), heats), change), 'heat': math.fsum(heats), 'work': 0.},
                        'substances': [{'substance': plant.by_cas[cas]['id'], 'entering': math.fsum(flows(entering, cas)), 'leaving': math.fsum(flows(products, cas)),
                                        'formed': math.fsum((*flows(products, cas), *(-v for v in flows(entering, cas))))} for cas in species]},
            'notices': [{'code': row['code'], 'block': inner.get(row.get('instanceId'), (row.get('instanceId'),))[0], 'stream': row.get('connectionId') if row.get('connectionId') not in hidden else None,
                         'message': _message(plant, row, inner)}
                        for row in provenance.get('notices', {}).get('rows', []) if not _saturated(row)]
                       + _empty(plant, rows) + _missed(plant, equipment) + _not_met(plant, rows)
                       + ([{'code': 'engine', 'block': None, 'stream': None, 'message': provenance['mensaje']}] if provenance.get('mensaje') else []),
            'limits': [{'block': row['block'], 'texts': next((o['limits'] for o in row['options'] if o['reference'] == row['chosen']), [])} for row in made['availability']]}
