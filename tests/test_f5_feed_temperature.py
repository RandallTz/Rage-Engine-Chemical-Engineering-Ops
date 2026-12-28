"""F5 item 3: feed-temperature initialization of a closed, adiabatic, isobaric coupled equilibrium region.

The Solve selection declares only the temperature T_f of the unreacted feed (`feedTemperatures`, volume id -> datum).
The recorded balances dH/dt = 0 and db/dt = 0 carry H(0) = H(T_f, P, n_ref) unchanged into the equilibrated state
at t0, where the extent and T follow from {g(xi) = 0, H(T, P, n_ref + N xi) = H(0)}. H(0) is evaluated by the
region's own recorded package closure; no enthalpy datum is left in the model.

References are independent of the engine (tests/equilibrium_reaction_liquid_inputs.py): mpmath pure liquids with
thermo UNIFAC (binary64 excess, about 1e-13 attainable) and a 50-digit mpmath ideal-gas mixture.
"""
import copy
import json
from pathlib import Path

import mpmath as mp
import pytest

from core.compilador.derived import DerivedSystem, resolve_system, validate_selected_data
from core.compilador.derived_graph import LoweringError
from core.mezclas_datos import especie
from core.modelo.derived_execution import read_definition
from core.resultados.formato import ErrorResultados, leer_resultados
import equilibrium_reaction_liquid_inputs as L

LIQUID_P, GAS_P = 101325., 2e4
LIQUID_N0 = (1, 1, 0, 0)
LIQUID_FEED_T, GAS_FEED_T = 340., 360.
PATH = 'motores.derivedExecution.feedTemperatures.'


def _series(result, name):
    return next(s['valores'] for s in result['series'] if s['nombre'] == name)


def _liquid_reference(feed_T):
    H0 = float(L.liquid_enthalpy(L.SPECIES, LIQUID_N0, feed_T, LIQUID_P, 'original'))
    return (H0, *L.coupled_liquid_reference(L.SPECIES, L.NU, LIQUID_N0, H0, LIQUID_P, 'original', (.63, 350)))


def _liquid_model(**source):
    """The authored region; the energy argument only fills data that feed_temperature then removes or replaces."""
    model = L.thermal_author('liquid', L.SPECIES, L.NU, LIQUID_N0, 'unifac-original', 'liquid', 'liquid', LIQUID_P, 0.,
                             (330, 370), (.614, .654), .639, **source)
    return L.feed_temperature(model, 'liquid', LIQUID_FEED_T, (-2e6, 0))


@pytest.fixture(scope='module')
def liquid():
    H0, xi, T = _liquid_reference(LIQUID_FEED_T)
    model = _liquid_model()
    system = DerivedSystem(copy.deepcopy(model))
    return {'model': model, 'system': system, 'result': resolve_system(system), 'H0': H0, 'xi': xi, 'T': T}


@pytest.fixture(scope='module')
def gas():
    H0 = float(L.gas_enthalpy(L.VAPOUR, L.VAPOUR_REFERENCE, GAS_FEED_T))
    xi, T = L.coupled_gas_reference(L.VAPOUR, L.VAPOUR_NU, L.VAPOUR_REFERENCE, H0, GAS_P, (.99, 400))
    model = L.thermal_author('gas', L.VAPOUR, L.VAPOUR_NU, L.VAPOUR_REFERENCE, 'unifac-original', 'vapor', 'gas', GAS_P, 0.,
                             (370, 430), (.9985, .9994), .999, state_width=1e-6, step_tolerance=1e-15)
    model = L.feed_temperature(model, 'gas', GAS_FEED_T, (-2e6, 2e6))
    system = DerivedSystem(copy.deepcopy(model))
    return {'model': model, 'system': system, 'result': resolve_system(system), 'H0': H0, 'xi': xi, 'T': T}


# --- the closure primitive at the unreacted feed ----------------------------------------------------------
@pytest.mark.parametrize('feed_T', [335., 340., 345.])
def test_liquid_feed_enthalpy_matches_the_independent_reference(liquid, feed_T):
    """UNIFAC liquid acetic acid + ethanol (1:1, unreacted), 1 atm: H(T_f, P, n_ref) of the region's closure."""
    H = liquid['system'].closures[0].initial_energy([float(v) for v in LIQUID_N0], LIQUID_P, feed_T)
    reference = L.liquid_enthalpy(L.SPECIES, LIQUID_N0, feed_T, LIQUID_P, 'original')
    assert abs(mp.mpf(H) - reference) <= 1e-9 * abs(reference)


@pytest.mark.parametrize('feed_T', [350., 360.])
def test_vapour_feed_enthalpy_matches_the_independent_reference(gas, feed_T):
    """Package vapour (ideal gas) ethanol + toluene feed at 20 kPa: H(T_f, P, n_ref) against Poling cp and Hfg."""
    H = gas['system'].closures[0].initial_energy([float(v) for v in L.VAPOUR_REFERENCE], GAS_P, feed_T)
    reference = L.gas_enthalpy(L.VAPOUR, L.VAPOUR_REFERENCE, feed_T)
    assert abs(mp.mpf(H) - reference) <= 1e-9 * abs(reference)


# --- end to end from the feed temperature alone -----------------------------------------------------------
def test_liquid_run_from_the_feed_temperature_matches_the_independent_root(liquid):
    result = liquid['result']
    assert result['estado'] == 'resuelto'
    assert 'initialEnergy' not in liquid['model']['datos']
    H = _series(result, 'H__liquid(t)')
    assert all(v == H[0] for v in H) and abs(H[0] - liquid['H0']) <= 1e-12 * abs(liquid['H0'])
    assert all(abs(v - float(liquid['xi'])) < 1e-12 for v in _series(result, 'extent(t)'))
    T = _series(result, 'T__liquid(t)')
    assert all(abs(v - float(liquid['T'])) < 1e-8 for v in T)
    assert T[0] - LIQUID_FEED_T > 9.5   # T(0) is the equilibrated temperature, not the feed temperature


def test_vapour_run_from_the_feed_temperature_matches_the_50_digit_root(gas):
    result = gas['result']
    assert result['estado'] == 'resuelto'
    H = _series(result, 'H__gas(t)')
    assert all(v == H[0] for v in H) and abs(H[0] - gas['H0']) <= 1e-12 * abs(gas['H0'])
    assert all(abs(v - float(gas['xi'])) < 1e-13 for v in _series(result, 'extent(t)'))
    T = _series(result, 'T__gas(t)')
    assert all(abs(v - float(gas['T'])) < 1e-9 for v in T)
    assert T[0] - GAS_FEED_T > 45


# --- initialization of an admitted system with other data -------------------------------------------------
def _reinitialize(case, change):
    """Run the initialization of the already certified system again with a changed selection or datum."""
    system = case['system']
    selection, data = system.selection, system.model['datos']
    system.selection, system.model['datos'] = copy.deepcopy(selection), copy.deepcopy(data)
    volume = system.model['volumenes'][0]
    declared = volume['inicial']
    try:
        change(system.selection, system.model['datos'])
        system._initial_conditions()
        return dict(system.initial_values), dict(system.initial_algebraic), dict(system.initial_closure)
    finally:
        system.selection, system.model['datos'], volume['inicial'] = selection, data, declared
        system._initial_conditions()


def _feed(text, unit='K'):
    def change(selection, data):
        data['feedTemperature']['declaracion'] = {'texto': text, 'unidad': unit}
    return change


@pytest.mark.parametrize('feed_T', [335., 345.])
def test_another_feed_temperature_moves_the_coupled_root(liquid, feed_T):
    H0, xi, T = _liquid_reference(feed_T)
    states, algebraic, closure = _reinitialize(liquid, _feed(repr(feed_T)))
    region = liquid['system'].closures[0]
    assert abs(float(states[region.energy]) - H0) <= 1e-12 * abs(H0)
    assert abs(float(next(iter(algebraic.values()))) - float(xi)) < 1e-12
    assert abs(float(closure[region.T]) - float(T)) < 1e-8


def test_the_feed_inventory_follows_the_initial_conserved_coordinates(liquid):
    """n_ref(0) comes from the initial conserved data, not from constants: 1.0005 mol of the first species."""
    system = liquid['system']

    def change(selection, data):
        data['initial0']['declaracion']['texto'] = '1.0005'
    states, _, _ = _reinitialize(liquid, change)
    reference = L.liquid_enthalpy(L.SPECIES, (1.0005, 1, 0, 0), LIQUID_FEED_T, LIQUID_P, 'original')
    assert abs(mp.mpf(float(states[system.closures[0].energy])) - reference) <= 1e-12 * abs(reference)


# --- the inventory whose temperature is T_f ---------------------------------------------------------------
MIXED_N0 = (.5, .5, .5, .5)   # a partly reacted feed with the conserved coordinates (1, 1, 0) of LIQUID_N0


def test_report_discloses_the_inventory_taken_as_the_feed(liquid):
    result = liquid['result']
    report = result['procedencia']['compilation']
    (row,), entry = report['derivedExecution']['feedInitialization'], liquid['model']['motores']['equilibriumReactions']['volumes']['liquid']
    assert (row['volumeId'], row['temperatureDataId'], row['feedTemperatureSI'], row['pressureSI']) == ('liquid', 'feedTemperature', LIQUID_FEED_T, LIQUID_P)
    assert [(i['quantityId'], i['species'], i['amountSI']) for i in row['referenceInventory']] == list(zip(entry['referenceIds'], L.SPECIES, LIQUID_N0))
    assert row['initialEnergySI'] == _series(result, 'H__liquid(t)')[0]
    assert 'taken as the actual feed' in row['premise']
    # The strict result reader admits the coupled run and its record (the nonlinear evidence carries the compilation signature).
    assert leer_resultados(copy.deepcopy(result)) == result
    Path('.tmp').mkdir(exist_ok=True)
    Path('.tmp/f5-feed-temperature-result.json').write_text(json.dumps(result), encoding='utf-8')   # frontend/verificar_equilibrium_reactions.mjs


def test_a_partly_reacted_feed_is_not_distinguished_by_the_conserved_coordinates(liquid):
    """Pinned limit: with no declared amounts, the run is that of the unreacted inventory, 8.7 K above the true root of
    the feed (0.5, 0.5, 0.5, 0.5). The disclosed n_ref(0) is the only trace of it."""
    H0 = float(L.liquid_enthalpy(L.SPECIES, MIXED_N0, LIQUID_FEED_T, LIQUID_P, 'original'))
    _, T = L.coupled_liquid_reference(L.SPECIES, L.NU, MIXED_N0, H0, LIQUID_P, 'original', (.136, 341))
    assert abs(float(T) - 341.3671546) < 1e-6
    assert liquid['model']['volumenes'][0]['inicial'] == {'tipo': 'por_datos'}
    assert 8.6 < _series(liquid['result'], 'T__liquid(t)')[0] - float(T) < 8.8
    row, = liquid['result']['procedencia']['compilation']['derivedExecution']['feedInitialization']
    assert [i['amountSI'] for i in row['referenceInventory']] == list(LIQUID_N0) != list(MIXED_N0)


def _declare_initial(liquid, amounts=LIQUID_N0, base='molar', temperature=('340', 'K'), masses=None, unit=None):
    """A complete `inicial` of the volume (amounts and energy), as interface documents with a package closure have."""
    def change(selection, data):
        for i, (cas, n) in enumerate(zip(L.SPECIES, amounts), 1):
            value = n if base == 'molar' else masses[i - 1] if masses else n * especie(cas).M
            data['declared' + str(i)] = {**copy.deepcopy(data['initial0']),
                                         'declaracion': {'texto': repr(float(value)), 'unidad': unit or ('mol' if base == 'molar' else 'kg')}}
        data['declaredT'] = {**copy.deepcopy(data['feedTemperature']), 'declaracion': dict(zip(('texto', 'unidad'), temperature))}
        liquid['system'].model['volumenes'][0]['inicial'] = {
            'cantidades': {'base': base, 'datoIds': {str(i): 'declared' + str(i) for i in range(1, 5)}},
            'energia': {'tipo': 'T', 'datoId': 'declaredT'}}
    return change


@pytest.mark.parametrize('base', ['molar', 'masica'])
def test_declared_amounts_of_the_volume_expose_a_partly_reacted_feed(liquid, base):
    assert _rejection(liquid, _declare_initial(liquid, MIXED_N0, base)) == ('reaction_feed_inventory_mismatch', PATH + 'liquid', 'initialization')
    states, _, _ = _reinitialize(liquid, _declare_initial(liquid, LIQUID_N0, base))
    assert abs(float(states[liquid['system'].closures[0].energy]) - liquid['H0']) <= 1e-12 * abs(liquid['H0'])


def test_ordinarily_rounded_masses_are_the_same_feed(liquid):
    """1 mol of acetic acid and of ethanol typed as 0.06005 and 0.04607 kg; 0.0610 kg is another feed."""
    _reinitialize(liquid, _declare_initial(liquid, base='masica', masses=(.06005, .04607, 0, 0)))
    with pytest.raises(LoweringError, match='package molar masses') as caught:
        _reinitialize(liquid, _declare_initial(liquid, base='masica', masses=(.0610, .04607, 0, 0)))
    assert caught.value.diagnostics[0]['code'] == 'reaction_feed_inventory_mismatch'


def test_declared_initial_temperature_must_be_the_feed_temperature(liquid):
    _reinitialize(liquid, _declare_initial(liquid, temperature=('66.85', '°C')))
    assert _rejection(liquid, _declare_initial(liquid, temperature=('350', 'K'))) == (
        'reaction_feed_temperature_mismatch', PATH + 'liquid', 'initialization')


def test_wrong_unit_of_a_declared_amount_is_located_at_the_feed(liquid):
    assert _rejection(liquid, _declare_initial(liquid, unit='kg')) == ('invalid_data', PATH + 'liquid', 'initialization')


@pytest.mark.parametrize('mutate', [
    lambda d: d.pop('feedInitialization'), lambda d: d['selection'].pop('feedTemperatures'), lambda d: d.update(feedInitialization=[]),
    lambda d: d['feedInitialization'].append(d['feedInitialization'][0]), lambda d: d['feedInitialization'][0].update(extra=1),
    lambda d: d['feedInitialization'][0].update(volumeId='other'), lambda d: d['feedInitialization'][0].update(temperatureDataId='other'),
    lambda d: d['feedInitialization'][0].update(premise=''), lambda d: d['feedInitialization'][0].update(initialEnergySI=None),
    lambda d: d['feedInitialization'][0].update(referenceInventory=[]),
    lambda d: d['feedInitialization'][0]['referenceInventory'][0].update(amountSI=-1)])
def test_result_reader_rejects_an_altered_feed_record(liquid, mutate):
    result = copy.deepcopy(liquid['result'])
    mutate(result['procedencia']['compilation']['derivedExecution'])
    with pytest.raises(ErrorResultados, match='feedInitialization'):
        leer_resultados(result)


@pytest.mark.parametrize('product, coordinates, guess, box', [(1, (2, 2, 0, 0), (.27, 341), (.24, .30)),
                                                              (.1, (1.1, 1.1, 0, 0), (.6, 348), (.58, .62))])
def test_feed_product_recorded_in_the_references_gives_the_actual_feed_state(product, coordinates, guess, box):
    """The Model route for a feed with product: n_k = n_k0 + xi with n_ref_j = b_j - c_j n_k0, here 1 mol of each reactant.
    A non-integer n_k0 leaves rational multiples of the amounts (10 xi + 1) in the activity-coefficient premise."""
    feed = (1, 1, product, product)
    H0 = float(L.liquid_enthalpy(L.SPECIES, feed, LIQUID_FEED_T, LIQUID_P, 'original'))
    xi, T = L.coupled_liquid_reference(L.SPECIES, L.NU, feed, H0, LIQUID_P, 'original', guess)
    model = L.thermal_author('liquid', L.SPECIES, L.NU, coordinates, 'unifac-original', 'liquid', 'liquid', LIQUID_P, 0.,
                             (330, 370), box, sum(box) / 2, product=product)
    system = DerivedSystem(L.feed_temperature(model, 'liquid', LIQUID_FEED_T, (-3e6, 0)))
    row, = system.report['derivedExecution']['feedInitialization']
    assert [i['amountSI'] for i in row['referenceInventory']] == pytest.approx(list(feed), abs=1e-15)
    assert abs(row['initialEnergySI'] - H0) <= 1e-12 * abs(H0)
    assert abs(float(next(iter(system.initial_algebraic.values()))) - float(xi)) < 1e-12
    assert abs(float(system.initial_closure[system.closures[0].T]) - float(T)) < 1e-8


# --- located rejections -----------------------------------------------------------------------------------
def _rejection(case, change):
    with pytest.raises(LoweringError) as caught:
        _reinitialize(case, change)
    row = caught.value.diagnostics[0]
    return row['code'], row['path'], row.get('stage')


def _bind(case, quantity, value, unit):
    system = case['system']
    qid = next(k for k, q in system.quantities.items() if q == quantity)

    def change(selection, data):
        data['competing'] = copy.deepcopy(data['feedTemperature'])
        data['competing']['declaracion'] = {'texto': repr(value), 'unidad': unit}
        selection['initialValues'][qid] = 'competing'
    return change


def test_competing_energy_or_closure_temperature_datum_is_rejected(liquid):
    region = liquid['system'].closures[0]
    for change in (_bind(liquid, region.energy, liquid['H0'], 'J'), _bind(liquid, region.T, LIQUID_FEED_T, 'K')):
        assert _rejection(liquid, change) == ('reaction_feed_temperature_competing', PATH + 'liquid', 'initialization')


def test_feed_temperature_of_another_volume_is_rejected(liquid):
    def change(selection, data):
        selection['feedTemperatures']['elsewhere'] = 'feedTemperature'
    assert _rejection(liquid, change) == ('reaction_feed_temperature_unsupported', PATH + 'elsewhere', 'initialization')


@pytest.mark.parametrize('text, unit, code', [('66.85', '°C', 'invalid_data'), ('1', 'mol', 'invalid_data'),
                                              ('-340', 'K', 'closure_out_of_domain'), ('5000', 'K', 'closure_out_of_domain')])
def test_invalid_feed_temperature_datum_is_located(liquid, text, unit, code):
    assert _rejection(liquid, _feed(text, unit)) == (code, PATH + 'liquid', 'initialization')


def test_feed_that_is_not_the_declared_phase_is_rejected(gas):
    """At 20 kPa the ethanol + toluene feed condenses below about 330 K: its vapour enthalpy at 300 K is not the
    enthalpy of a stable feed."""
    assert _rejection(gas, _feed('300')) == ('invalid_initial_domain', PATH + 'gas', 'initialization')


def test_negative_unreacted_inventory_is_rejected(liquid):
    def change(selection, data):
        data['initial2']['declaracion']['texto'] = '-0.0005'
    assert _rejection(liquid, change) == ('reaction_feed_inventory_invalid', PATH + 'liquid', 'initialization')


def test_missing_energy_and_feed_temperature_is_still_rejected(liquid):
    def change(selection, data):
        del selection['feedTemperatures']
    code, path, _ = _rejection(liquid, change)
    assert (code, path) == ('reaction_initial_energy_required', 'motores.derivedExecution.initialValues')


def test_heated_region_is_rejected():
    """With a heater the recorded balance is dH/dt = Q, so the declared premise (adiabatic) does not hold."""
    with pytest.raises(LoweringError) as caught:
        DerivedSystem(_liquid_model(heat=5.))
    row = caught.value.diagnostics[0]
    assert (row['code'], row['path'], row['stage']) == ('reaction_feed_region_not_isolated', PATH + 'liquid', 'initialization')


# --- selection contract -----------------------------------------------------------------------------------
def test_reader_admits_the_optional_map_in_version_4_only(liquid):
    selection = liquid['model']['motores']['derivedExecution']
    assert read_definition(copy.deepcopy(selection), liquid['model']) == selection
    for bad in ({}, {'liquid': 'unknownDatum'}, {'liquid': 340.}, ['feedTemperature']):
        with pytest.raises(ValueError):
            read_definition({**copy.deepcopy(selection), 'feedTemperatures': bad}, liquid['model'])
    other = {k: v for k, v in copy.deepcopy(selection).items() if k != 'dae'}
    with pytest.raises(ValueError, match='version 4 only'):
        read_definition({**other, 'version': 3}, liquid['model'])
    model = copy.deepcopy(liquid['model'])
    del model['datos']['feedTemperature']
    with pytest.raises(LoweringError) as caught:
        validate_selected_data(model)
    assert caught.value.diagnostics[0]['code'] == 'missing_data'
