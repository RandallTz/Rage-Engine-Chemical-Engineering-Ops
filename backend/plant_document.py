"""What the service admits as a plant document (`rage.plant` v1), before anything is calculated.

The screen reads a document with its own strict reader (`frontend/app/plants/document/contract.ts`); a request can come from
anywhere, so the rules on which the calculation depends are checked again here, with the same codes and places. The sizes
come first. An incomplete plant is a valid document: what is missing is a finding of the calculation, not an error.
"""
import math
import re

from backend.plant_units import EQUIPMENT, is_feed

LIMITS = {'substances': 60, 'materials': 60, 'blocks': 500, 'streams': 1500}
IDENTITY = re.compile(r'[A-Za-z][A-Za-z0-9_-]{0,63}')
NUMBER = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')
CAS = re.compile(r'[0-9]{2,7}-[0-9]{2}-[0-9]')
FIELDS = {
    'plant': ('format', 'version', 'id', 'name', 'substances', 'propertyPackage', 'materials', 'blocks', 'streams', 'layout'),
    'substance': ('id', 'name', 'cas'), 'package': ('id', 'version'), 'product': ('id', 'role', 'name'),
    'raw_material': ('id', 'role', 'name', 'state', 'composition', 'temperature', 'pressure', 'amount', 'pieceSize'),
    'block': ('id', 'level', 'parent', 'kind', 'name', 'basis', 'conditions', 'template'), 'template': ('id', 'version', 'fingerprint'),
    'stream': ('id', 'parent', 'name', 'from', 'to'), 'quantity': ('text', 'unit')}
INSIDE = {None: 'stage', 'stage': 'operation', 'operation': 'equipment'}
ENERGY = ('heat', 'work')


class PlantInputError(ValueError):
    """The request is not a plant document. `path` is the place in it, `code` the rule that it breaks."""
    def __init__(self, message, code='plant_invalid', path='plant'):
        super().__init__(message)
        self.diagnostics = [{'code': code, 'path': path, 'message': message}]


def _fail(code, path, message):
    raise PlantInputError(f'{path}: {message}', code, path)


def _object(value, kind, path):
    if not isinstance(value, dict):
        _fail('plant_invalid', path, 'Expected an object.')
    wrong = set(value) ^ set(FIELDS[kind])
    if wrong:
        _fail('plant_invalid', path, 'Unknown or missing fields: ' + ', '.join(sorted(map(str, wrong)))[:200] + '.')
    return value


def _text(value, path, most, *, empty=False):
    if not isinstance(value, str) or len(value) > most or not empty and not value.strip():
        _fail('plant_invalid_text', path, f'Expected text of at most {most} characters.')


def _quantity(value, path):
    _object(value, 'quantity', path)
    if not isinstance(value['text'], str) or len(value['text']) > 400 or not NUMBER.fullmatch(value['text']) or not math.isfinite(float(value['text'])):
        _fail('plant_invalid_number', path + '.text', 'Expected a finite number.')
    _text(value['unit'], path + '.unit', 40)


class _Identities:
    def __init__(self):
        self.used = set()

    def take(self, value, path):
        if not isinstance(value, str) or not IDENTITY.fullmatch(value):
            _fail('plant_invalid_identity', path, 'Expected a letter followed by letters, digits, "_" or "-" (64 at most).')
        if value in self.used:
            _fail('plant_duplicate_identity', path, f'The identity {value} is used twice.')
        self.used.add(value)
        return value


def _substances(rows, identities):
    known, registered = set(), set()
    for i, row in enumerate(rows):
        path = f'substances[{i}]'
        _object(row, 'substance', path)
        known.add(identities.take(row['id'], path + '.id'))
        _text(row['name'], path + '.name', 80)
        if row['cas'] is not None:
            if not isinstance(row['cas'], str) or not CAS.fullmatch(row['cas']):
                _fail('plant_invalid_cas', path + '.cas', 'Expected a CAS number, or null for a material without property data.')
            if row['cas'] in registered:
                _fail('plant_duplicate_substance', path + '.cas', 'The same substance is listed twice.')
            registered.add(row['cas'])
    return known


def _materials(rows, identities, substances):
    roles = {}
    for i, row in enumerate(rows):
        path = f'materials[{i}]'
        role = row.get('role') if isinstance(row, dict) else None
        if role not in ('raw_material', 'product'):
            _fail('plant_unknown_kind', path + '.role', 'Expected one of: raw_material, product.')
        _object(row, role, path)
        roles[identities.take(row['id'], path + '.id')] = role
        _text(row['name'], path + '.name', 80)
        if role == 'product':
            continue
        if row['state'] not in (None, 'solid', 'liquid', 'gas', 'mixed'):
            _fail('plant_unknown_kind', path + '.state', 'Expected one of: solid, liquid, gas, mixed.')
        composition, where = row['composition'], path + '.composition'
        if not isinstance(composition, dict) or set(composition) != {'basis', 'fractions'} or not isinstance(composition['fractions'], dict):
            _fail('plant_invalid', where, 'Expected a basis and fractions keyed by substance.')
        if composition['basis'] not in ('mass', 'mole'):
            _fail('plant_unknown_kind', where + '.basis', 'Expected one of: mass, mole.')
        for key, value in composition['fractions'].items():
            if key not in substances:
                _fail('plant_unknown_substance', f'{where}.fractions.{key[:64]}', 'The substance is not in this plant.')
            _quantity(value, f'{where}.fractions.{key}')
        for key in ('temperature', 'pressure', 'amount', 'pieceSize'):
            if row[key] is not None:
                _quantity(row[key], f'{path}.{key}')
    return roles


def _blocks(rows, identities):
    blocks = {}
    for i, row in enumerate(rows):
        path = f'blocks[{i}]'
        _object(row, 'block', path)
        identity = identities.take(row['id'], path + '.id')
        _text(row['name'], path + '.name', 80)
        _text(row['kind'], path + '.kind', 80)
        if row['parent'] is not None and (not isinstance(row['parent'], str) or row['parent'] not in blocks):
            _fail('plant_unknown_parent', path + '.parent', 'The parent block must exist and come before its contents.')
        if INSIDE.get(blocks[row['parent']]['level'] if row['parent'] else None) != row['level'] or row['level'] is None:
            _fail('plant_level', path + '.level', 'A plant contains stages, a stage contains operations and an operation contains equipment.')
        if not isinstance(row['basis'], dict) or row['basis'].get('type') not in ('assumed', 'calculated'):
            _fail('plant_unknown_kind', path + '.basis.type', 'Expected one of: assumed, calculated.')
        if not isinstance(row['conditions'], dict):
            _fail('plant_invalid', path + '.conditions', 'Expected an object keyed by condition.')
        for key, value in row['conditions'].items():
            _quantity(value, f'{path}.conditions.{key[:64]}')
        if row['template'] is not None:
            if row['level'] != 'equipment':
                _fail('plant_template', path + '.template', 'Only equipment has a template.')
            for key, value in _object(row['template'], 'template', path + '.template').items():
                _text(value, f'{path}.template.{key}', 200)
        blocks[identity] = row
    return blocks


def _streams(rows, identities, roles, blocks):
    streams, bound = {}, {}

    def take(key, path, identity):
        if key in bound:
            _fail('plant_connection_reused', path, f'Already used by the stream {bound[key]}.')
        bound[key] = identity

    def end(row, side, path):
        """The kind of the end, and its block when it belongs to this level."""
        value, parent, path = row[side], blocks.get(row['parent']), f'{path}.{side}'
        keys = set(value) if isinstance(value, dict) else set()
        if keys not in ({'material'}, {'boundary'}, {'block'}, {'block', 'port'}) or not all(isinstance(v, str) for v in value.values()):
            _fail('plant_invalid', path, 'Expected an endpoint.')
        if 'material' in value:
            if parent or value['material'] not in roles:
                _fail('plant_unknown_material', path, 'Raw materials and products connect only to the stages of the plant.')
            if (roles[value['material']] == 'raw_material') != (side == 'from'):
                _fail('plant_direction', path, 'A raw material enters the plant and a product leaves it.')
            take(('material', value['material']), path, row['id'])
            return 'material', None
        if 'boundary' in value:
            outer = streams.get(value['boundary'])
            crossing = outer and outer['to' if side == 'from' else 'from']
            if not parent or not crossing or outer['parent'] != parent['parent'] or crossing.get('block') != parent['id']:
                _fail('plant_unknown_boundary', path, f'The stream does not {"enter" if side == "from" else "leave"} this block, or it is listed later.')
            take((side, value['boundary']), path, row['id'])
            return 'material', None
        block = blocks.get(value['block'])
        if not block or block['parent'] != row['parent']:
            _fail('plant_unknown_block', path, 'The stream joins blocks of its own level.')
        if ('port' in value) != (block['level'] == 'equipment'):
            _fail('plant_invalid', path, 'A stream joins ports of equipment, and whole stages or operations.')
        if 'port' not in value:
            return 'material', block['id']
        port, drawn = value['port'], EQUIPMENT.get(block['kind'])
        if drawn and port not in drawn['ports'] and port not in drawn.get('closed', ()) and port not in ENERGY:
            _fail('plant_unknown_port', path + '.port', f'This equipment has no connection point {port[:64]}.')
        if drawn and port not in ENERGY and is_feed(drawn['ports'].get(port)) != (side == 'to'):
            _fail('plant_direction', path + '.port', f'Expected an {"outlet" if side == "from" else "inlet"}.')
        take(('port', block['id'], port), path, row['id'])
        return port if port in ENERGY else 'material', block['id']
    for i, row in enumerate(rows):
        path = f'streams[{i}]'
        _object(row, 'stream', path)
        identity = identities.take(row['id'], path + '.id')
        if row['parent'] is not None and (not isinstance(row['parent'], str) or row['parent'] not in blocks):
            _fail('plant_unknown_parent', path + '.parent', 'The stream belongs to a block that does not exist.')
        if row['parent'] and blocks[row['parent']]['level'] == 'equipment':
            _fail('plant_level', path + '.parent', 'Equipment has no streams inside.')
        (a, start), (b, stop) = end(row, 'from', path), end(row, 'to', path)
        if start is None and stop is None:
            _fail('plant_no_block', path, 'A stream touches at least one block of its level.')
        if start == stop:
            _fail('plant_self_connection', path, 'A stream joins two different blocks.')
        if a != b:
            _fail('plant_port_kind', path, 'Material, heat and work connect only to their own kind.')
        if (row['name'] is None) != ('boundary' in row['from'] or 'boundary' in row['to']):
            _fail('plant_stream_name', path + '.name', 'A stream that continues a boundary stream has no name of its own; any other stream has one.')
        if row['name'] is not None:
            _text(row['name'], path + '.name', 80)
        streams[identity] = row


def check_plant(plant):
    """The same document, or a PlantInputError with the first broken rule and its place."""
    if not isinstance(plant, dict):
        _fail('plant_invalid', 'plant', 'Expected a plant document.')
    for key, most in LIMITS.items():
        if isinstance(plant.get(key), list) and len(plant[key]) > most:
            _fail('plant_too_large', key, f'At most {most} entries are admitted.')
    if plant.get('format') != 'rage.plant' or type(plant.get('version')) is not int or plant['version'] != 1:
        _fail('plant_version', 'plant.version', 'Expected a plant document, rage.plant version 1.')
    _object(plant, 'plant', 'plant')
    for key in LIMITS:
        if not isinstance(plant[key], list):
            _fail('plant_invalid', key, 'Expected a list.')
    if not isinstance(plant['layout'], dict):
        _fail('plant_invalid', 'layout', 'Expected an object keyed by drawing element.')
    identities = _Identities()
    identities.take(plant['id'], 'plant.id')
    _text(plant['name'], 'plant.name', 80)
    if plant['propertyPackage'] is not None:
        for key, value in _object(plant['propertyPackage'], 'package', 'propertyPackage').items():
            _text(value, 'propertyPackage.' + key, 80)
    substances = _substances(plant['substances'], identities)
    roles = _materials(plant['materials'], identities, substances)
    _streams(plant['streams'], identities, roles, _blocks(plant['blocks'], identities))
    return plant
