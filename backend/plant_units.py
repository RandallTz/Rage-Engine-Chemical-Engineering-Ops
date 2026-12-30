"""Which published unit calculates which drawn equipment of the process simulator (docs/contracts/plant-document.md).

This table and `backend/plant_calculation.py` are the product side of the Engine: they read published templates and add no
equation. A drawn kind that is not in the table is not calculated, and nothing else is put in its place.
"""
SIZE = 'It is a result here: the liquid level follows from the flows and the cross-section.'
SPECIFICATION = 'A unit that finds the {} for a wanted temperature is not published yet.'


def _tank(port_in, port_out, *more):
    return {
        'unit': 'heated-tank', 'calculatedAs': 'a stirred heated tank that holds liquid only',
        'ports': {port_in: 'feed', port_out: 'liquid', 'heat': 'heat'}, 'heat': 'heat',
        'conditions': {'duty': 'solve.Q', 'pressure': 'drum.pressure', 'cross_section': 'solve.A'}, 'required': ('duty',),
        'computed': {'temperature': 'The temperature is a result of the heat duty. ' + SPECIFICATION.format('heat duty'),
                     'pressure_drop': 'The unit works at a given vessel pressure and has no pressure drop to give.',
                     **{key: SIZE for key in more}}}


EQUIPMENT = {
    'heater': _tank('inlet', 'outlet'),
    'cooker': _tank('inlet', 'outlet', 'time', 'volume'),
    'stirred_reactor': {
        'unit': 'jacketed-cstr', 'calculatedAs': 'a stirred liquid reactor heated or cooled by a jacket',
        'ports': {'inlet': 'feed', 'outlet': 'product', 'heat': 'jacket'}, 'heat': 'jacket',
        'conditions': {'jacket_temperature': 'jacket.T', 'heat_transfer': 'jacket.UA', 'pressure': 'cell.pressure', 'cross_section': 'solve.A'},
        'required': ('jacket_temperature', 'heat_transfer'),
        'computed': {'temperature': 'The temperature is a result of the jacket and the reaction. ' + SPECIFICATION.format('jacket temperature'),
                     'duty': 'The heat is a result of the jacket temperature and the heat transfer.', 'volume': SIZE}},
    'flash_drum': {
        'unit': 'two-phase-drum', 'calculatedAs': 'a heated drum with vapour and liquid in equilibrium',
        'ports': {'feed': 'feed', 'vapour': 'vapour', 'liquid': 'liquid'}, 'heat': 'heat',
        'conditions': {'duty': 'solve.Q', 'pressure': 'drum.pressure', 'cross_section': 'solve.A'}, 'required': ('duty', 'pressure'),
        'computed': {'temperature': 'The temperature is a result of the heat duty and the pressure. ' + SPECIFICATION.format('heat duty')}},
}
# The data behind the feed port of every unit above: its flow, its state, and the pressure where its liquid is discharged.
FEED = {'flow': 'solve.F', 'temperature': 'feed.T', 'pressure': 'feed.P'}
DISCHARGE = 'solve.Pout'
OUTFLOW = 'solve.F0'       # the initial value of the state that is the flow of the outlet
MULTIPLE = {'mixer': 'mixes streams', 'splitter': 'divides a stream'}


def unavailable(kind):
    name = kind.replace('_', ' ')
    if kind in MULTIPLE:
        return f'The Engine has no published unit that {MULTIPLE[kind]} yet, so a {name} cannot be calculated.'
    return f'The Engine has no published unit for this equipment ({name}) yet, so it cannot be calculated.'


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
