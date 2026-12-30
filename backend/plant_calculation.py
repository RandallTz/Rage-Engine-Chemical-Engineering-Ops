"""A drawn plant (`rage.plant` v1) as an executable flowsheet of published units, and its result in the plant's own terms.

`calculation(plant)` answers three questions: which published unit fits each equipment, what is missing or wrong before a
run, and, when nothing is, the `rage.flowsheet` to solve. `summary(plant, result)` reads the published result back as streams
and equipment of the plant. Units, conversions between mass and moles and every total are calculated here, so that the
screen only displays. Nothing is replaced silently: equipment without a published unit, a unit without the substances of the
plant, or a condition that the unit does not take, is refused with its reason.
"""
from copy import deepcopy
import math

from backend.plant_document import PlantInputError, check_plant
from backend.plant_materials import amount, calculated_columns, composition, given_columns, quantity
from backend.plant_units import DISCHARGE, EQUIPMENT, FEED, unavailable
from core.modelo import published_templates as library
from core.modelo.flowsheet import FlowsheetError
from core.termodinamica import derived_bridge as bridge

FORMAT = 'rage.plant-calculation'
RESULT = 'rage.plant-result'
MAX_UNITS = 64       # instances of a flowsheet (core/modelo/flowsheet.py)
STOPS = ('missing', 'wrong', 'unavailable')
QUANTITY = {'temperature': 'temperatura', 'jacket_temperature': 'temperatura', 'pressure': 'presion', 'duty': 'potencia',
            'heat_transfer': 'conductancia_termica', 'cross_section': 'area'}
LABEL = {'temperature': 'temperature', 'jacket_temperature': 'jacket temperature', 'pressure': 'pressure', 'duty': 'heat duty',
         'heat_transfer': 'heat transfer', 'cross_section': 'vessel cross-section', 'pressure_drop': 'pressure drop'}
STATE = {'solid': 'a solid', 'gas': 'a gas', 'mixed': 'a mixture of solid and liquid or gas'}


def _show(value, unit):
    """A value in SI as a person reads it."""
    if unit == 'K':
        return f'{value - 273.15:.4g} °C'
    if unit == 'Pa':
        return f'{value / 1e5:.4g} bar'
    if unit == 'W' and abs(value) >= 1e3:
        return f'{value / 1e3:.4g} kW'
    return f'{value:.4g}' + ('' if unit == '1' else ' ' + unit.replace('m2', 'm²').replace('m^2', 'm²'))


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

    def loop(self):
        """A connection that closes a cycle, or None."""
        state, after = {}, {}
        for row in self.connections:
            after.setdefault(row['from']['block'], []).append(row)
        for start in after:
            if start in state:
                continue
            state[start], stack = 'open', [(start, iter(after[start]))]
            while stack:
                node, rows = stack[-1]
                row = next(rows, None)
                if row is None:
                    state[node] = 'done'
                    stack.pop()
                elif state.get(row['to']['block']) == 'open':
                    return row
                elif row['to']['block'] not in state:
                    state[row['to']['block']] = 'open'
                    stack.append((row['to']['block'], iter(after.get(row['to']['block'], []))))
        return None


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
    return units, refused


def _parameter(unit, key):
    return next(p for p in unit['parameters'] if p['id'] == key)


def _cas(unit):
    return {c['cas'] for c in unit['components']}


def _reaching(plant, block, chosen, raws):
    """(CAS of the substances that can reach a block, mass flow of the raw materials above it, whether part of it can leave before)."""
    above, pending, feeds = set(), [block], set()
    while pending:
        for row in plant.upstream.get(pending.pop(), []):
            if 'material' in row['from']:
                feeds.add(row['from']['material'])
            elif row['from']['block'] not in above:
                above.add(row['from']['block'])
                pending.append(row['from']['block'])
    species = set().union(*(raws[m]['moles'] or () for m in feeds), *(_cas(chosen[b]) for b in above if b in chosen and plant.blocks[b]['kind'] == 'stirred_reactor'))
    flows = [raws[m]['flow'] for m in feeds]
    leaving = [row['from']['block'] for row in (*plant.connections, *plant.products)]
    return species, None if None in flows else math.fsum(flows), any(leaving.count(b) > 1 for b in above)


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
        species, flow, divided = _reaching(plant, block['id'], chosen, raws)
        if not connected or not species:
            species = {s['cas'] for s in plant.substances.values() if s['cas']} if not connected else set()
        options = []
        for key, unit in units.items():
            if unit['unit'] != drawn['unit']:
                continue
            reasons, span = _fit(plant, unit, species), _parameter(unit, FEED['flow'])
            covered = not reasons
            size = flow is None or not connected or span['minimum'] <= flow * (1 + 1e-9) and (divided or flow <= span['maximum'] * (1 + 1e-9))
            if covered and not size:
                reasons.append(f'It takes {_show(span["minimum"], span["unit"])} to {_show(span["maximum"], span["unit"])}; the plant feeds {_show(flow, "kg/s")}.')
            options.append({'reference': _reference(unit), 'title': unit['title'], 'summary': unit['summary'], 'limits': list(unit['limits']),
                            'substances': [{'name': c['name'], 'cas': c['cas']} for c in unit['components']],
                            'flow': {'minimum': span['minimum'], 'maximum': span['maximum'], 'unit': span['unit']},
                            'fits': not reasons, 'covers': covered, 'reasons': reasons, 'extra': len(_cas(unit) - species)})
        row['options'] = options
        best = [o for o in options if o['fits']]
        best = [o for o in best if o['extra'] == min(p['extra'] for p in best)]
        if divided and flow is not None:        # only a part arrives and its size is a result: prefer the unit that also takes all of it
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
    """{datum: SI value} of the declared conditions, each compared with the published range."""
    drawn, data = EQUIPMENT[block['kind']], {}
    for key in drawn['required']:
        if key not in block['conditions']:
            findings.of_block(block, 'missing', 'condition', 'conditions.' + key, f'Give its {LABEL[key]}.')
    for key, written in block['conditions'].items():
        field, label = 'conditions.' + key, LABEL.get(key, key.replace('_', ' '))
        if key not in drawn['conditions']:
            findings.of_block(block, 'wrong', 'condition_not_taken', field,
                              f'Remove its {label}. ' + drawn['computed'].get(key, 'The published unit does not take it.'))
            continue
        try:
            value, _ = quantity(written, QUANTITY[key])
        except ValueError as error:
            findings.of_block(block, 'wrong', 'condition', field, f'Its {label}: {error}')
            continue
        row = _parameter(unit, drawn['conditions'][key])
        if _inside(row, value):
            data[row['id']] = _clamp(row, value)
        else:
            findings.of_block(block, 'wrong', 'out_of_range', field, f'Its {label} is {_show(value, row["unit"])}. {_range(row)}')
    return data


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
    for field, key in FEED.items():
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


def _shell(plant, unit):
    """The shared study. A steady calculation uses its tolerances only; the horizon is the published one."""
    source = unit['model']
    study = source['estudio']
    horizon = deepcopy(source['datos'][study['tiempoId']]['declaracion'])
    return {'formato': 'rage.modelo', 'version': 0, 'id': plant.id, 'nombre': 'Plant', 'componentes': [], 'termodinamica': {'paquetes': []},
            'volumenes': [], 'corrientes': [], 'intercambios': [],
            'datos': {'study.tf': {'magnitud': 'study.tf', 'funcion': 'estudio', 'declaracion': horizon, 'origen': {'propietarioId': 'estudio', 'ruta': 'study.tf'}}},
            'matematico': None, 'motores': {}, 'procedencia': {'tipo': 'nuevo'},
            'estudio': {'tipo': 'temporal', 'tiempoId': 'study.tf', 'metodoSolicitado': study['metodoSolicitado'], 'muestras': study['muestras'],
                        'rtol': study['rtol'], 'atol': deepcopy(study['atol'])}}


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
    if len(plant.equipment) > MAX_UNITS:
        findings.add('unavailable', 'too_many_units', f'It has {len(plant.equipment)} pieces of equipment. The Engine calculates at most {MAX_UNITS} together.', field='blocks')
    if not plant.equipment:
        findings.add('missing', 'no_equipment', 'Draw at least one piece of equipment.')
    for block in plant.equipment:
        drawn = EQUIPMENT.get(block['kind'])
        if drawn is None:
            continue
        for port in drawn['ports']:
            if port != 'heat' and (block['id'], port) not in plant.used:
                findings.of_block(block, 'missing', 'open_port', 'connections', f'Connect its {port}.')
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
    loop = plant.loop()
    if loop:
        findings.add('unavailable', 'recycle', 'It closes a recycle. Each published unit has one feed, so a recycle needs a mixer to join the fresh feed, and no mixer is published yet.',
                     stream=loop['id'], subject=f'Stream {plant.streams[loop["id"]]["name"]}')


def calculation(document):
    """What the Engine can calculate of this plant now, what is missing, and the flowsheet when nothing is."""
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
        model = _flowsheet(plant, chosen, raws, findings)
        materials = given_columns(plant.materials.values(), plant.substances, plant.package)
    except (KeyError, TypeError, AttributeError) as error:
        raise PlantInputError('The plant document is damaged: a field is missing or has another type.') from error
    from core.compilador.flowsheet_network import selection_for
    return {'format': FORMAT, 'version': 1, 'plant': plant.id, 'ready': model is not None, 'availability': availability, 'findings': list(findings), 'materials': materials,
            'model': model, 'selection': selection_for(model, 'steady') if model else None}


def _tank_temperatures(plant, chosen, values, raws, findings):
    """Refuse a heat duty that takes a liquid tank out of the temperature range of its package.

    In steady state the liquid of a tank leaves with the enthalpy of its feed plus the heat, Q/m, so its temperature is
    known before the run when only tanks are above it. Without this the solver fails and cannot say why."""
    known = {}

    def leaving(identity):
        """(mass flow, molar flows, enthalpy flow) of the liquid that leaves a tank, or None."""
        if identity in known:
            return known[identity]
        known[identity] = None                  # also for a loop, which has its own finding
        block, unit = plant.blocks[identity], chosen.get(identity)
        sources = plant.upstream.get(identity, [])
        data = values.get(identity, {})
        if unit is None or unit['unit'] != 'heated-tank' or len(sources) != 1 or 'solve.Q' not in data:
            return None
        end, package = sources[0]['from'], unit['packages'][0]['id']
        species = tuple(c['cas'] for c in unit['components'])
        vessel = _parameter(unit, EQUIPMENT[block['kind']]['conditions']['pressure'])
        pressure = data.get(vessel['id'], vessel['default'])
        enthalpy = None
        try:
            if 'block' in end:
                above = leaving(end['block'])
                if above is None:
                    return None
                flow, moles, enthalpy = above
            else:
                raw = raws[end['material']]
                if None in (raw['moles'], raw['flow'], raw['temperature'], raw['pressure'], raw.get('molarMass')) or set(raw['moles']) - set(species):
                    return None
                flow, total = raw['flow'], raw['flow'] / raw['molarMass']
                moles = [total * raw['moles'].get(cas, 0.) for cas in species]
                enthalpy = bridge.phase_caloric(package, species, raw['temperature'], raw['pressure'], moles, liquid_only=True)['H']
            enthalpy += data['solve.Q']
            bridge.phase_temperature(package, species, moles, pressure, enthalpy, quantity='H', liquid_only=True, check_stability=False)
        except bridge.DerivedThermoError as error:
            if error.code == 'OUT_OF_DOMAIN' and enthalpy is not None:
                lo, hi = bridge.temperature_range(package, species, True)
                findings.of_block(block, 'wrong', 'outside_package_range', 'conditions.duty',
                                  f'With a heat duty of {_show(data["solve.Q"], "W")} its liquid would leave the range of the property package, '
                                  f'{_show(lo, "K")} to {_show(hi, "K")}, so its temperature cannot be calculated. Change the heat duty or the flow.')
            return None
        known[identity] = flow, moles, enthalpy
        return known[identity]
    for identity in chosen:
        leaving(identity)


def _flowsheet(plant, chosen, raws, findings):
    values, compositions, defaults = {}, {}, {}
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
        values[block['id']] = _block_data(plant, block, unit, findings)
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
                compositions[block['id']] = parts
    for row in plant.connections:
        # The liquid leaves the unit above against the pressure of the vessel that receives it.
        a, b = (plant.blocks[row[side]['block']] for side in ('from', 'to'))
        if a['id'] not in chosen or b['id'] not in chosen or row['from']['port'] == 'vapour':
            continue
        pressure = _parameter(chosen[b['id']], EQUIPMENT[b['kind']]['conditions']['pressure'])
        value = values[b['id']].get(pressure['id'], pressure['default'])
        limit = _parameter(chosen[a['id']], DISCHARGE)
        if _inside(limit, value):
            values[a['id']][DISCHARGE] = _clamp(limit, value)
        else:
            findings.of_block(b, 'wrong', 'out_of_range', 'conditions.pressure', f'It receives liquid from {a["name"]} at {_show(value, "Pa")}. {a["name"]} can discharge '
                              f'at {_show(limit["minimum"], "Pa")} to {_show(limit["maximum"], "Pa")}.')
    _tank_temperatures(plant, chosen, values, raws, findings)
    for block in plant.equipment:
        if block['id'] in chosen:
            fed = {FEED[k] for k in FEED}      # a feed value that is still absent has its own finding, or comes through a connection
            assumed = [p for p in chosen[block['id']]['parameters'] if p['group'] != 'initial' and p['id'] not in values[block['id']] and p['id'] not in fed
                       and p['id'] not in [EQUIPMENT[block['kind']]['conditions'][k] for k in EQUIPMENT[block['kind']]['required']]]
            if assumed:
                findings.of_block(block, 'note', 'unit_values', 'conditions', 'Values of the published unit in use: ' + '; '.join(
                    f'{p["name"].lower()} {_show(p["default"], p["unit"])}' for p in assumed) + '.')
    if findings.stop:
        return None
    model = _shell(plant, next(iter(chosen.values())))
    taken = {row['id'] for row in (*plant.connections, *plant.feeds, *plant.products)}
    exposures = [{'id': row['id'], 'instance': end['block'], 'port': EQUIPMENT[plant.blocks[end['block']]['kind']]['ports'][end['port']]}
                 for rows, side in ((plant.feeds, 'to'), (plant.products, 'from')) for row in rows for end in (row[side],)]
    for block in plant.equipment:
        exposures.append({'id': _heat_id(block['id'], taken), 'instance': block['id'], 'port': EQUIPMENT[block['kind']]['heat']})
    point = lambda end: {'instance': end['block'], 'port': EQUIPMENT[plant.blocks[end['block']]['kind']]['ports'][end['port']]}
    model['flowsheet'] = {
        'format': 'rage.flowsheet', 'version': 1, 'id': 'plant', 'templates': {unit['id']: unit['model'] for unit in chosen.values()},
        'instances': [{'id': block['id'], 'template': chosen[block['id']]['id'],
                       'data': {key: {'texto': repr(float(value)), 'unidad': _parameter(chosen[block['id']], key)['unit']} for key, value in sorted(values[block['id']].items())},
                       **({'compositions': compositions[block['id']]} if compositions.get(block['id']) else {})} for block in plant.equipment],
        'connections': [{'id': row['id'], 'from': point(row['from']), 'to': point(row['to'])} for row in plant.connections],
        'recycles': [], 'exposures': exposures}
    from core.modelo.flowsheet import read_flowsheet
    try:
        library.admit(model)
        read_flowsheet(model)
    except FlowsheetError as error:
        _locate(plant, error, findings)
        return None
    return model


def _heat_id(block, taken):
    identity = block[:59] + '-heat'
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


def _message(plant, row):
    """A notice in the names of the drawing."""
    text = row['message']
    block = plant.blocks.get(row.get('instanceId'))
    if block:
        text = text.replace(f'Instance {row["instanceId"]}', block['name'], 1)
        if row['code'] == 'liquid_above_bubble_point':
            text = (f'{block["name"]}: the liquid would boil. It reaches {_show(row["temperature"], "K")}'
                    + (f', above its boiling point of {_show(row["bubbleTemperature"], "K")}' if 'bubbleTemperature' in row else '')
                    + f' at {_show(row["limit"], "Pa")}. This unit holds liquid only, so its result is not physical.')
    return text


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
    made = calculation(document)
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
    rows = provenance.get('networkStreams', {}).get('rows', [])
    streams = [_stream(plant, row, plant.by_cas) for row in rows]
    expected = {row['id'] for row in (*plant.connections, *plant.feeds, *plant.products)}
    if result['estado'] != 'resuelto' or {row['id'] for row in streams} != expected:
        raise FlowsheetError('plant_result_incomplete', 'result', 'The Engine did not publish a complete steady result.')
    series = {row['id']: row for row in result['series']}
    network = result['indexedNetwork']
    labels = {row['seriesId']: row['label'] for row in network.get('display', [])}
    stages = {row['instanceId']: network['stages'][row['index'] - 1] for row in provenance['flowsheetCompilation']['stages']}
    powers = {row['portId']: series[row['variables']['power']] for row in (*network['endPorts'], *network['sidePorts']) if row['kind'] == 'heat'}
    exposed = {row['instance']: row['id'] for row in made['model']['flowsheet']['exposures'] if row['port'] == EQUIPMENT[plant.blocks[row['instance']]['kind']]['heat']}
    equipment = []
    chosen = {row['block']: row for row in made['availability']}
    for block in plant.equipment:
        own = {labels.get(key): series[key] for key in stages[block['id']]['seriesIds'] if labels.get(key) in ('Temperature', 'Liquid volume')}
        value = lambda label: float(own[label]['valores']) if label in own and own[label]['valores'] is not None else None
        leaving = [row['phase'] for row in rows if row['from'] and row['from']['instanceId'] == block['id']]
        equipment.append({'block': block['id'], 'unit': chosen[block['id']]['chosen'], 'calculatedAs': chosen[block['id']]['calculatedAs'],
                          'heat': float(powers[exposed[block['id']]]['valores']), 'work': None, 'temperature': value('Temperature'), 'liquidVolume': value('Liquid volume'),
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
            'notices': [{'code': row['code'], 'block': row.get('instanceId'), 'stream': row.get('connectionId'), 'message': _message(plant, row)}
                        for row in provenance.get('notices', {}).get('rows', [])]
                       + _empty(plant, rows)
                       + ([{'code': 'engine', 'block': None, 'stream': None, 'message': provenance['mensaje']}] if provenance.get('mensaje') else []),
            'limits': [{'block': row['block'], 'texts': next((o['limits'] for o in row['options'] if o['reference'] == row['chosen']), [])} for row in made['availability']]}
