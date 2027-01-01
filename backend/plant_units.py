"""Which published unit calculates which drawn equipment of the process simulator (docs/contracts/plant-document.md).

This table and `backend/plant_calculation.py` are the product side of the Engine: they read published templates and add no
equation. A drawn kind that is not in the table is not calculated, and nothing else is put in its place.
"""
from copy import deepcopy

SIZE = 'It is a result here: the liquid level follows from the flows and the cross-section.'
NO_HEAT = 'It exchanges no heat, so its temperature follows from what enters. Set the temperature in a heater.'


def _tank(port_in, port_out, *more):
    return {
        'unit': 'heated-tank', 'calculatedAs': 'a stirred heated tank that holds liquid only',
        'ports': {port_in: 'feed', port_out: 'liquid', 'heat': 'heat'}, 'heat': 'heat',
        'conditions': {'duty': 'solve.Q', 'pressure': 'drum.pressure', 'cross_section': 'solve.A'}, 'required': (),
        'wanted': {'temperature': 'duty'},
        'computed': {'pressure_drop': 'The unit works at a given vessel pressure and has no pressure drop to give.',
                     **{key: SIZE for key in more}}}


# `wanted`: a condition that is a result of the unit, and the condition that is found for it. One of the two is given.
EQUIPMENT = {
    'heater': _tank('inlet', 'outlet'),
    'cooker': _tank('inlet', 'outlet', 'time', 'volume'),
    'stirred_reactor': {
        'unit': 'jacketed-cstr', 'calculatedAs': 'a stirred liquid reactor heated or cooled by a jacket',
        'ports': {'inlet': 'feed', 'outlet': 'product', 'heat': 'jacket'}, 'heat': 'jacket',
        'conditions': {'jacket_temperature': 'jacket.T', 'heat_transfer': 'jacket.UA', 'pressure': 'cell.pressure', 'cross_section': 'solve.A'},
        'required': ('jacket_temperature', 'heat_transfer'), 'wanted': {},
        'computed': {'temperature': 'The temperature is a result of the jacket and the reaction. The jacket temperature for a wanted temperature is not calculated yet.',
                     'duty': 'The heat is a result of the jacket temperature and the heat transfer.', 'volume': SIZE}},
    'flash_drum': {
        'unit': 'two-phase-drum', 'calculatedAs': 'a heated drum with vapour and liquid in equilibrium',
        'ports': {'feed': 'feed', 'vapour': 'vapour', 'liquid': 'liquid'}, 'heat': 'heat',
        'conditions': {'duty': 'solve.Q', 'pressure': 'drum.pressure', 'cross_section': 'solve.A'}, 'required': ('pressure',),
        'wanted': {'temperature': 'duty'}, 'computed': {}},
    'fermenter': {
        'unit': 'fermenter', 'calculatedAs': 'a continuous fermenter whose dissolved sugar becomes ethanol and carbon dioxide in the liquid, '
                                             'with the carbon dioxide leaving in the vapour and the heat of fermentation removed',
        'ports': {'inlet': 'feed', 'outlet': 'liquid', 'gas': 'vapour'}, 'heat': 'cooling',
        'conditions': {'duty': 'solve.Q', 'pressure': 'fermenter.pressure', 'cross_section': 'solve.A'},
        'required': ('pressure',), 'wanted': {'temperature': 'duty'},
        'computed': {'volume': SIZE, 'time': 'The residence time is a result here: it follows from the flow and the liquid holdup.'}},
    'mixer': {
        'unit': 'liquid-mixer', 'calculatedAs': 'a stirred vessel that joins liquid streams without heat exchange',
        'ports': {'inlet1': 'feed', 'inlet2': 'feed2', 'inlet3': 'feed3', 'outlet': 'liquid'}, 'heat': None,
        'conditions': {'pressure': 'drum.pressure', 'cross_section': 'solve.A'}, 'required': (), 'wanted': {},
        'computed': {'temperature': NO_HEAT, 'duty': 'It exchanges no heat. Add a heater after it.', 'volume': SIZE}},
    'splitter': {
        'unit': 'liquid-splitter', 'calculatedAs': 'a vessel that divides a liquid stream in two at a given fraction, without heat exchange',
        'ports': {'inlet': 'feed', 'outlet1': 'liquid', 'outlet2': 'second'}, 'heat': None,
        'closed': {'outlet3': 'The published splitter has two outlets. Take the third stream from a second splitter after this one.'},
        'conditions': {'split_fraction': 'solve.split', 'pressure': 'drum.pressure', 'cross_section': 'solve.A'}, 'required': ('split_fraction',), 'wanted': {},
        'computed': {'temperature': NO_HEAT, 'duty': 'It exchanges no heat. Add a heater before or after it.', 'volume': SIZE}},
    # An assembly of published units (backend/plant_column.py). `one_of`: exactly one of these conditions is given.
    'distillation_column': {
        'unit': 'distillation-column', 'calculatedAs': 'a column of equilibrium stages with a total condenser and a reboiler',
        'ports': {'feed': 'feed', 'distillate': 'second', 'bottoms': 'liquid'}, 'heat': None,
        'conditions': {'stages': 'column.stages', 'feed_stage': 'column.feedStage', 'pressure': 'column.pressure', 'reflux_ratio': 'column.refluxRatio',
                       'duty': 'column.duty', 'distillate_flow': 'column.distillate', 'distillate_purity': 'column.purity'},
        'required': ('stages', 'feed_stage', 'reflux_ratio'), 'one_of': ('duty', 'distillate_flow', 'distillate_purity'), 'wanted': {}, 'computed': {}},
}
# The data behind the first feed port of every unit above: its flow, its state, and the pressure where its liquid is discharged.
FEED = {'flow': 'solve.F', 'temperature': 'feed.T', 'pressure': 'feed.P'}
DISCHARGE = 'solve.Pout'
OUTFLOW = 'solve.F0'       # the initial value of the state that is the flow of the outlet


def feed(port):
    """The data behind one feed port: `feed`, `feed2` or `feed3`."""
    number = port[len('feed'):]
    return {'flow': 'solve.F' + number, 'temperature': f'feed{number}.T', 'pressure': f'feed{number}.P'}


def discharge(port):
    """The datum of the pressure against which a liquid port discharges."""
    return DISCHARGE + ('2' if port == 'second' else '')


def is_feed(port):
    return port is not None and port.startswith('feed')


def unavailable(kind):
    return f'The Engine has no published unit for this equipment ({kind.replace("_", " ")}) yet, so it cannot be calculated.'


def show(value, unit):
    """A value in SI as a person reads it."""
    if unit == 'K':
        return f'{value - 273.15:.4g} °C'
    if unit == 'Pa':
        return f'{value / 1e5:.4g} bar'
    if unit == 'W' and abs(value) >= 1e3:
        return f'{value / 1e3:.4g} kW'
    return f'{value:.4g}' + ('' if unit == '1' else ' ' + unit.replace('m2', 'm²').replace('m^2', 'm²'))


def parameter(unit, key):
    return next(p for p in unit['parameters'] if p['id'] == key)


def shell(identity, unit):
    """A model without equipment and its shared study. A steady calculation uses its tolerances only; the horizon is the published one."""
    source = unit['model']
    study = source['estudio']
    horizon = deepcopy(source['datos'][study['tiempoId']]['declaracion'])
    return {'formato': 'rage.modelo', 'version': 0, 'id': identity, 'nombre': 'Plant', 'componentes': [], 'termodinamica': {'paquetes': []},
            'volumenes': [], 'corrientes': [], 'intercambios': [],
            'datos': {'study.tf': {'magnitud': 'study.tf', 'funcion': 'estudio', 'declaracion': horizon, 'origen': {'propietarioId': 'estudio', 'ruta': 'study.tf'}}},
            'matematico': None, 'motores': {}, 'procedencia': {'tipo': 'nuevo'},
            'estudio': {'tipo': 'temporal', 'tiempoId': 'study.tf', 'metodoSolicitado': study['metodoSolicitado'], 'muestras': study['muestras'],
                        'rtol': study['rtol'], 'atol': deepcopy(study['atol'])}}


def instance_data(unit, values):
    return {key: {'texto': repr(float(value)), 'unidad': parameter(unit, key)['unit']} for key, value in sorted(values.items())}


def flowsheet_of(unit, values):
    """A flowsheet of one unit alone, with every port open."""
    model = shell('unit-alone', unit)
    model['flowsheet'] = {'format': 'rage.flowsheet', 'version': 1, 'id': 'plant', 'templates': {unit['id']: unit['model']},
                          'instances': [{'id': 'U', 'template': unit['id'], 'data': instance_data(unit, values)}], 'connections': [], 'recycles': [],
                          'exposures': [{'id': 'U-' + p['id'], 'instance': 'U', 'port': p['id']} for p in unit['ports']]}
    return model
