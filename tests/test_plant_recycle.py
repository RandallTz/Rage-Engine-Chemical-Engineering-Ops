"""Mixers, splitters, recycles and wanted temperatures of a drawn plant, against solutions written here.

The references call core.mezclas directly and follow the plant with plain rounds or one simultaneous system: no flowsheet, no
bridge, no published unit and nothing of `backend/plant_steady.py`.
"""
import math
from pathlib import Path
import sys

import numpy as np
import pytest
from scipy.optimize import brentq, root

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

from backend import plant_calculation as plants, plant_steady  # noqa: E402
from backend.plant_units import EQUIPMENT, discharge, feed as feed_data  # noqa: E402
from core import mezclas  # noqa: E402
from core.compilador.derived_graph import LoweringError  # noqa: E402
from core.modelo import published_templates as library  # noqa: E402
from demo02_cstr import reference_functions  # noqa: E402
from derived_closure_inputs import PACKAGE_ID  # noqa: E402
from test_mixing_units import CAS as SPECIES, Liquid  # noqa: E402
from test_plant_calculation import Drawing, block, client, edited, messages, publish, q, solve  # noqa: E402

UNITS = ('heated-tank-ethanol-water-process', 'heated-tank-esterification', 'cstr-esterification', 'two-phase-drum-ethanol-water',
         'mixer-ethanol-water-process', 'mixer-esterification', 'splitter-ethanol-water-process', 'splitter-esterification')
P = 101325.
FOUR = {'ethanol': (49.9, 'percent'), 'acid': (49.9, 'percent'), 'ester': (.1, 'percent'), 'water': (.1, 'percent')}


@pytest.fixture(scope='module', autouse=True)
def published(tmp_path_factory):
    folder = tmp_path_factory.mktemp('published')
    publish(folder, UNITS)
    yield folder
    library.configure()


def separation(heater, drum, fraction, back='inlet2'):
    """Feed and recycle are mixed, heated and flashed; a splitter sends a fraction of the liquid back."""
    return (Drawing('ethanol', 'water').raw().equipment('M', 'mixer', 'M-1').equipment('H', 'heater', 'H-1', **heater)
            .equipment('D', 'flash_drum', 'D-1', pressure=(1.01325, 'bar'), **drum).equipment('X', 'splitter', 'X-1', split_fraction=(fraction, '1'))
            .stream('feed', 'raw', ('M', 'inlet1')).stream('mixed', ('M', 'outlet'), ('H', 'inlet')).stream('hot', ('H', 'outlet'), ('D', 'feed'))
            .stream('top', ('D', 'vapour'), 'spirit').stream('bottom', ('D', 'liquid'), ('X', 'inlet')).stream('purge', ('X', 'outlet1'), 'residue')
            .stream('back', ('X', 'outlet2'), ('M', back)))


def by_id(seen):
    return {row['id']: row for row in seen['streams']}


def masses(row):
    return np.array([p['massFlow'] for p in row['substances']])


def closed(seen, reacting=False):
    balance = seen['balance']
    assert balance['mass']['relative'] < 1e-8 and balance['energy']['relative'] < 1e-6
    assert reacting or all(abs(row['formed']) < 1e-8 * balance['mass']['entering'] for row in balance['substances'])
    assert not [row for row in seen['notices'] if row['code'] == 'liquid_above_bubble_point']


@pytest.mark.parametrize('wanted', [False, True])
def test_a_separation_with_recycle_equals_a_solution_by_plain_rounds(wanted):
    """The heater has a wanted temperature; the drum has a heat duty, or a wanted temperature too."""
    plant = separation({'temperature': (75, 'degC')}, {'temperature': (86, 'degC')} if wanted else {'duty': (200, 'kW')}, .5).units()
    made, _, seen = solve(f'recycle-{"temperature" if wanted else "duty"}', plant)
    assert made['model']['flowsheet']['recycles'] == ['back']
    liquid, system = Liquid('process'), mezclas.Sistema(PACKAGE_ID, list(SPECIES['process']))
    M = liquid.M
    feed = liquid.flow(.5, (.3, .7))
    feed_H, back, back_H = liquid.H(feed, 320., P), np.zeros(2), 0.
    for _ in range(200):
        mixed, mixed_H = feed + back, feed_H + back_H
        hot_H = liquid.H(mixed, 348.15, P)
        state = system.equilibrio_TP(359.15, P, mixed / M) if wanted else system.equilibrio_PH(P, hot_H + 2e5, mixed / M)
        vapour, wet = (next(f for f in state.fases if (f.tipo == 'vapor') == gas) for gas in (True, False))
        top, bottom = vapour.n * np.asarray(vapour.x) * M, wet.n * np.asarray(wet.x) * M
        new, new_H = .5 * bottom, .5 * wet.n * wet.h
        change = np.max(np.abs(new - back))
        back, back_H = new, new_H
        if change < 1e-13:
            break
    assert change < 1e-13
    rows = by_id(seen)
    for name, flows, T in (('mixed', mixed, liquid.at(mixed, mixed_H, P)[0]), ('hot', mixed, 348.15), ('top', top, state.T), ('bottom', bottom, state.T),
                           ('purge', .5 * bottom, state.T), ('back', .5 * bottom, state.T)):
        assert masses(rows[name]) == pytest.approx(flows, rel=1e-7), name
        assert rows[name]['temperature'] == pytest.approx(T, abs=2e-5), name
    heat = {row['block']: row['heat'] for row in seen['equipment']}
    assert heat['H'] == pytest.approx(hot_H - mixed_H, rel=1e-6) and heat['M'] == heat['X'] == 0
    assert heat['D'] == pytest.approx(state.H - hot_H if wanted else 2e5, rel=1e-6)
    closed(seen)
    notes = [row for row in made['findings'] if row['code'] == 'duty_found']
    assert [row['block'] for row in notes] == (['H', 'D'] if wanted else ['H']) and '75 °C' in notes[0]['message']


def heated_loop(T):
    """The fresh feed boils at 354.76 K and the mixture that comes around at 356.18 K."""
    return edited(lambda p: p['materials'][0].update(amount=q(1300, 'kg/h')), separation({'temperature': (T, 'K')}, {'duty': (300, 'kW')}, .7).units())


def test_a_wanted_temperature_between_the_boiling_points_of_the_feed_and_of_the_mixture():
    """From an empty recycle the heater would boil, so the first round says nothing about the plant."""
    _, _, seen = solve('recycle-near-boiling', heated_loop(355.5))
    liquid, system = Liquid('process'), mezclas.Sistema(PACKAGE_ID, list(SPECIES['process']))
    feed, M = liquid.flow(1300 / 3600, (.3, .7)), liquid.M
    back, back_H = feed.copy(), liquid.H(feed, 320., P)
    for _ in range(400):
        mixed, mixed_H = feed + back, liquid.H(feed, 320., P) + back_H
        state = system.equilibrio_PH(P, liquid.H(mixed, 355.5, P) + 3e5, mixed / M)
        wet = next(f for f in state.fases if f.tipo != 'vapor')
        new, back_H = .7 * wet.n * np.asarray(wet.x) * M, .7 * wet.n * wet.h
        change, back = np.max(np.abs(new - back)), new
        if change < 1e-13:
            break
    assert change < 1e-13
    assert masses(by_id(seen)['back']) == pytest.approx(back, rel=1e-7) and by_id(seen)['bottom']['temperature'] == pytest.approx(state.T, abs=2e-5)
    assert next(row['heat'] for row in seen['equipment'] if row['block'] == 'H') == pytest.approx(liquid.H(mixed, 355.5, P) - mixed_H, rel=1e-6)
    closed(seen)


def test_a_drum_that_has_liquid_only_with_its_recycle():
    """A second raw material joins after the drum: without what it sends back, the heat would leave no liquid in the drum."""
    plant = (Drawing('ethanol', 'water').raw(amount=(700, 'kg/h')).raw('other', amount=(1800, 'kg/h')).equipment('M', 'mixer', 'M-1').equipment('N', 'mixer', 'M-2')
             .equipment('D', 'flash_drum', 'D-1', duty=(400, 'kW'), pressure=(1.01325, 'bar')).equipment('X', 'splitter', 'X-1', split_fraction=(.6, '1'))
             .stream('a', 'raw', ('M', 'inlet1')).stream('m', ('M', 'outlet'), ('D', 'feed')).stream('top', ('D', 'vapour'), 'spirit').stream('l', ('D', 'liquid'), ('N', 'inlet1'))
             .stream('b', 'other', ('N', 'inlet2')).stream('n', ('N', 'outlet'), ('X', 'inlet')).stream('out', ('X', 'outlet1'), 'residue').stream('back', ('X', 'outlet2'), ('M', 'inlet2'))).units()
    _, _, seen = solve('recycle-second-feed', plant)
    liquid, system = Liquid('process'), mezclas.Sistema(PACKAGE_ID, list(SPECIES['process']))
    M, a, b = liquid.M, liquid.flow(700 / 3600, (.3, .7)), liquid.flow(.5, (.3, .7))
    T = {row['id']: row['temperature'] for row in seen['streams']}
    a_H, b_H = liquid.H(a, T['a'], P), liquid.H(b, T['b'], P)
    back, back_H = b.copy(), b_H
    for _ in range(400):
        state = system.equilibrio_PH(P, a_H + back_H + 4e5, (a + back) / M)
        wet = next(f for f in state.fases if f.tipo != 'vapor')
        new, back_H = .6 * (wet.n * np.asarray(wet.x) * M + b), .6 * (wet.n * wet.h + b_H)
        change, back = np.max(np.abs(new - back)), new
        if change < 1e-13:
            break
    assert change < 1e-13
    assert masses(by_id(seen)['back']) == pytest.approx(back, rel=1e-7) and T['l'] == pytest.approx(state.T, abs=2e-5)
    closed(seen)


@pytest.mark.parametrize('fraction', [.1, .6])
def test_a_recycle_without_separation_has_the_flow_of_a_geometric_series(fraction):
    """F / (1 - fraction) goes around, and the purge leaves with the enthalpy of the feed plus the heat."""
    plant = (Drawing('ethanol', 'water').raw().equipment('M', 'mixer', 'M-1').equipment('H', 'heater', 'H-1', duty=(25, 'kW')).equipment('X', 'splitter', 'X-1', split_fraction=(100 * fraction, 'percent'))
             .stream('feed', 'raw', ('M', 'inlet3')).stream('mixed', ('M', 'outlet'), ('H', 'inlet')).stream('hot', ('H', 'outlet'), ('X', 'inlet'))
             .stream('out', ('X', 'outlet1'), 'product').stream('back', ('X', 'outlet2'), ('M', 'inlet1'))).units()
    _, _, seen = solve(f'recycle-{fraction}', plant)
    rows, liquid = by_id(seen), Liquid('process')
    feed = liquid.flow(.5, (.3, .7))
    assert masses(rows['mixed']) == pytest.approx(feed / (1 - fraction), rel=1e-9) and masses(rows['back']) == pytest.approx(feed * fraction / (1 - fraction), rel=1e-9)
    assert rows['out']['temperature'] == pytest.approx(liquid.at(feed, liquid.H(feed, 320., P) + 25e3, P)[0], abs=1e-5)
    assert {row['id'] for row in seen['streams']} == {'feed', 'mixed', 'hot', 'out', 'back'}       # the empty inlet of the mixer is no stream of the plant
    closed(seen)


def reactor_loop(fraction, amount=2.4, **conditions):
    drawing = (Drawing('ethanol', 'acid', 'ester', 'water').raw(fractions=FOUR, T=(320, 'K'), amount=(amount, 'kg/h')).equipment('M', 'mixer', 'M-1')
               .equipment('R', 'stirred_reactor', 'R-1', jacket_temperature=(335, 'K'), heat_transfer=(5, 'W/K')).equipment('X', 'splitter', 'X-1', split_fraction=(fraction, '1')))
    if conditions:
        drawing.equipment('C', 'heater', 'C-1', **conditions).stream('made', ('R', 'outlet'), ('C', 'inlet')).stream('cold', ('C', 'outlet'), ('X', 'inlet'))
    else:
        drawing.stream('made', ('R', 'outlet'), ('X', 'inlet'))
    return (drawing.stream('feed', 'raw', ('M', 'inlet1')).stream('mixed', ('M', 'outlet'), ('R', 'inlet')).stream('out', ('X', 'outlet1'), 'mixture')
            .stream('back', ('X', 'outlet2'), ('M', 'inlet2'))).units()


@pytest.mark.parametrize('cooled', [False, True])
def test_a_reactor_with_recycle_equals_one_simultaneous_system(cooled):
    """All amounts, the temperature and the flow of the reactor together, with the rate law and the enthalpies of the reactor's reference."""
    plant = reactor_loop(.5, **({'temperature': (315, 'K')} if cooled else {}))
    _, _, seen = solve('recycle-reaction' + ('-cooled' if cooled else ''), plant)
    data, M, volumes, enthalpy, _, rate = reference_functions()
    z = np.array([.499, .499, .001, .001])
    fresh = 2.4 / 3600 * z / float(z @ M)
    fresh_H, nu = enthalpy(320., fresh), np.array([-1., -1., 1., 1.])

    def parts(x):
        n, T, flow = x[:4], 300. * x[4], 1e-3 * x[5]
        leaving = flow * n / float(n @ M)
        back_H = .5 * enthalpy(315. if cooled else T, leaving)
        return n, T, flow, leaving, back_H

    def residual(x):
        n, T, flow, leaving, back_H = parts(x)
        rho = float(n @ M) / float(n @ volumes)
        loss = data['loss'] * flow ** 2 / (2 * rho * data['pipeArea'] ** 2)
        return [*((fresh + .5 * leaving - leaving + nu * rate(T, n)) / fresh.sum()), (fresh_H + back_H - enthalpy(T, leaving) + 5. * (335. - T)) / 50.,
                (float(n @ M) * data['g'] / data['area'] - loss) / 1e3]
    found = root(residual, [15., 15., 10., 10., 1.1, 1.3], tol=1e-11)
    assert np.max(np.abs(residual(found.x))) < 1e-7
    n, T, flow, leaving, back_H = parts(found.x)
    rows = by_id(seen)
    assert flow == pytest.approx(2.4 / 3600 / .5, rel=1e-6)
    assert masses(rows['made']) == pytest.approx(leaving * M, rel=1e-6) and rows['made']['temperature'] == pytest.approx(T, abs=1e-4)
    assert masses(rows['out']) == pytest.approx(.5 * leaving * M, rel=1e-6)
    heat = {row['block']: row['heat'] for row in seen['equipment']}
    assert heat['R'] == pytest.approx(5. * (335. - T), rel=1e-4)
    if cooled:
        assert rows['out']['temperature'] == pytest.approx(315., abs=1e-5)
        assert heat['C'] == pytest.approx(enthalpy(315., leaving) - enthalpy(T, leaving), rel=1e-4)
    closed(seen, reacting=True)


def test_two_recycles_one_inside_the_other():
    plant = (Drawing('ethanol', 'water').raw(amount=(1200, 'kg/h')).equipment('A', 'mixer', 'M-1').equipment('B', 'mixer', 'M-2').equipment('X', 'splitter', 'X-1', split_fraction=(.3, '1'))
             .equipment('Y', 'splitter', 'X-2', split_fraction=(.4, '1')).equipment('H', 'heater', 'H-1', temperature=(65, 'degC'))
             .stream('f', 'raw', ('A', 'inlet1')).stream('a', ('A', 'outlet'), ('B', 'inlet1')).stream('b', ('B', 'outlet'), ('H', 'inlet')).stream('h', ('H', 'outlet'), ('X', 'inlet'))
             .stream('inner', ('X', 'outlet2'), ('B', 'inlet2')).stream('c', ('X', 'outlet1'), ('Y', 'inlet')).stream('outer', ('Y', 'outlet2'), ('A', 'inlet2'))
             .stream('out', ('Y', 'outlet1'), 'product')).units()
    made, _, seen = solve('two-recycles', plant)
    assert set(made['model']['flowsheet']['recycles']) == {'inner', 'outer'}
    rows, fresh = by_id(seen), 1200 / 3600
    outer = fresh * .4 / .6
    through = (fresh + outer) / .7
    assert [rows[k]['massFlow'] for k in ('a', 'h', 'inner', 'outer', 'out')] == pytest.approx([fresh + outer, through, .3 * through, outer, fresh], rel=1e-9)
    assert rows['out']['temperature'] == pytest.approx(338.15, abs=1e-5)
    closed(seen)


def line(kind, T, **more):
    ports = ('feed', 'liquid') if kind == 'flash_drum' else ('inlet', 'outlet')
    drawing = (Drawing('ethanol', 'water').raw(P=(2, 'bar')).equipment('H', kind, 'H-1', temperature=T, **more).stream('feed', 'raw', ('H', ports[0])).stream('out', ('H', ports[1]), 'mix'))
    return (drawing.stream('top', ('H', 'vapour'), 'spirit') if kind == 'flash_drum' else drawing).units()


@pytest.mark.parametrize('kind, T', [('heater', 325.), ('cooker', 335.), ('flash_drum', 357.)])
def test_the_heat_duty_that_gives_a_wanted_temperature(kind, T):
    made, _, seen = solve(f'wanted-{kind}', line(kind, (T, 'K'), **({'pressure': (1.01325, 'bar')} if kind == 'flash_drum' else {})))
    [equipment] = seen['equipment']
    assert equipment['temperature'] == pytest.approx(T, abs=1e-6)
    liquid = Liquid('process')
    feed = liquid.flow(.5, (.3, .7))
    out = mezclas.Sistema(PACKAGE_ID, list(SPECIES['process'])).equilibrio_TP(T, P, feed / liquid.M).H if kind == 'flash_drum' else liquid.H(feed, T, P)
    assert equipment['heat'] == pytest.approx(out - liquid.H(feed, 320., 2e5), rel=1e-6)
    assert any(row['code'] == 'duty_found' and row['severity'] == 'note' and row['field'] == 'conditions.temperature' for row in made['findings'])


REFUSALS = {
    'boiling': (line, ('heater', (95, 'degC')), 'boiling', 'use a flash drum'),
    'too much heat': (line, ('heater', (353, 'K')), 'out_of_range', 'two units one after the other'),
    'too little heat': (lambda: line('flash_drum', (81, 'degC'), pressure=(1.01325, 'bar')), (), 'out_of_range', 'Ask for a higher temperature'),
    'outside the package': (line, ('heater', (-80, 'degC')), 'out_of_range', 'The property package covers'),
    'all vapour': (lambda: line('flash_drum', (97, 'degC'), pressure=(1.01325, 'bar')), (), 'no_liquid', 'all vapour'),
    'jacket': (lambda: edited(lambda p: block(p, 'R')['conditions'].update(temperature=q(60, 'degC')), reactor_loop(.5)), (), 'condition_not_taken', 'jacket temperature for a wanted temperature'),
    'no fraction': (lambda: edited(lambda p: block(p, 'X')['conditions'].clear(), separation({'duty': (30, 'kW')}, {'duty': (200, 'kW')}, .5).units()), (), 'condition', 'fraction to outlet 2'),
    'large fraction': (lambda: separation({'duty': (30, 'kW')}, {'duty': (200, 'kW')}, .95).units(), (), 'out_of_range', '0.02 to 0.8'),
    'mixer duty': (lambda: edited(lambda p: block(p, 'M')['conditions'].update(duty=q(5, 'kW')), separation({'duty': (30, 'kW')}, {'duty': (200, 'kW')}, .5).units()), (), 'condition_not_taken', 'Add a heater'),
}


@pytest.mark.parametrize('name', REFUSALS)
def test_a_wanted_value_that_cannot_be_met_is_refused_on_its_field(name):
    make, given, code, text = REFUSALS[name]
    rows = messages(make(*given))
    assert any(row[0] == code and text in row[3] and row[2].startswith('conditions.') for row in rows), rows


@pytest.mark.parametrize('plant, code, text', [
    (lambda: heated_loop(357.5), 'boiling', 'Its liquid boils at 83'),
    (lambda: separation({'duty': (30, 'kW')}, {'temperature': (98, 'degC')}, .5).units(), 'no_liquid', 'all vapour')])
def test_a_unit_inside_a_recycle_is_refused_on_its_own_field(plant, code, text):
    rows = messages(plant())
    assert [row[0] for row in rows] == [code] and rows[0][2] == 'conditions.temperature' and text in rows[0][3], rows


def test_a_unit_without_a_state_inside_a_recycle_is_named_without_the_words_of_the_package():
    [row] = messages(edited(lambda p: p['materials'][0].update(amount=q(400, 'kg/h')), separation({'duty': (30, 'kW')}, {'duty': (500, 'kW')}, .1).units()))
    assert row[0] == 'recycle' and row[3].startswith('D-1 has no state that can be calculated') and 'Ning' not in row[3], row


def test_a_recycle_beyond_the_range_of_a_mixer_inlet_is_named():
    plant = (Drawing('ethanol', 'water').raw(amount=(2088, 'kg/h')).equipment('M', 'mixer', 'M-1').equipment('X', 'splitter', 'X-1', split_fraction=(.8, '1'))
             .stream('f', 'raw', ('M', 'inlet1')).stream('m', ('M', 'outlet'), ('X', 'inlet')).stream('back', ('X', 'outlet2'), ('M', 'inlet2')).stream('out', ('X', 'outlet1'), 'mix')).units()
    assert any(row[0] == 'out_of_range' and row[1] == 'M-1' and '2.32 kg/s reach it through inlet2' in row[3] for row in messages(plant))


def everything_back(duty):
    """The whole liquid of the drum returns, so only the vapour leaves."""
    return (Drawing('ethanol', 'water').raw().equipment('M', 'mixer', 'M-1').equipment('D', 'flash_drum', 'D-1', duty=(duty, 'kW'), pressure=(1.01325, 'bar'))
            .stream('feed', 'raw', ('M', 'inlet1')).stream('mixed', ('M', 'outlet'), ('D', 'feed')).stream('top', ('D', 'vapour'), 'spirit').stream('back', ('D', 'liquid'), ('M', 'inlet2'))).units()


def test_a_recycle_that_accumulates_is_refused_with_its_substances_and_the_way_out():
    [row] = [r for r in messages(everything_back(200)) if r[0] == 'recycle']
    assert row[1] == 'Recycle back' and 'Water' in row[3] and 'splitter' in row[3] and 'smaller fraction' in row[3]


def test_a_recycle_that_grows_for_many_rounds_and_then_settles_is_not_refused():
    """Six coolers and two splitters return 94 % of the liquid. The growth of each round rises first, as if it accumulated."""
    drawing = (Drawing('ethanol', 'water').raw(fractions={'ethanol': (16, 'percent'), 'water': (84, 'percent')}, amount=(300, 'kg/h')).equipment('M', 'mixer', 'M-1')
               .equipment('D', 'flash_drum', 'D-1', duty=(136, 'kW'), pressure=(1.01325, 'bar')).equipment('X', 'splitter', 'X-1', split_fraction=(.8, '1'))
               .equipment('Y', 'splitter', 'X-2', split_fraction=(.7, '1')).stream('f', 'raw', ('M', 'inlet1')))
    before = ('M', 'outlet')
    for i, T in enumerate((347, 343, 339, 335, 331, 327)):
        drawing.equipment(f'H{i}', 'heater', f'H-{i}', temperature=(T, 'K')).stream(f's{i}', before, (f'H{i}', 'inlet'))
        before = (f'H{i}', 'outlet')
    plant = (drawing.stream('d', before, ('D', 'feed')).stream('top', ('D', 'vapour'), 'spirit').stream('l', ('D', 'liquid'), ('X', 'inlet')).stream('b1', ('X', 'outlet2'), ('M', 'inlet2'))
             .stream('c', ('X', 'outlet1'), ('Y', 'inlet')).stream('b2', ('Y', 'outlet2'), ('M', 'inlet3')).stream('out', ('Y', 'outlet1'), 'residue')).units()
    _, _, seen = solve('recycle-slow-growth', plant)
    around, liquid = 300 / 3600 / (1 - .94), Liquid('process')      # no vapour forms, so the flows are a geometric series
    assert by_id(seen)['l']['massFlow'] == pytest.approx(around, rel=1e-8)
    mixture = liquid.flow(around, (.16, .84))
    assert by_id(seen)['l']['temperature'] == pytest.approx(liquid.at(mixture, liquid.H(mixture, 327., P) + 136e3, P)[0], abs=1e-4)


def test_a_recycle_that_nothing_leaves_is_refused():
    plant = (Drawing('ethanol', 'water').raw().equipment('M', 'mixer', 'M-1').equipment('H', 'heater', 'H-1', duty=(1, 'kW'))
             .stream('feed', 'raw', ('M', 'inlet1')).stream('go', ('M', 'outlet'), ('H', 'inlet')).stream('back', ('H', 'outlet'), ('M', 'inlet2'))).units()
    assert any(row[0] == 'recycle' and 'Nothing leaves' in row[3] for row in messages(plant))


def test_the_ports_of_a_mixer_and_a_splitter():
    one = (Drawing('ethanol', 'water').raw().equipment('M', 'mixer', 'M-1').stream('feed', 'raw', ('M', 'inlet2')).stream('out', ('M', 'outlet'), 'mix')).units()
    assert any(row[0] == 'open_port' and 'at least two' in row[3] for row in messages(one))
    three = (Drawing('ethanol', 'water').raw().equipment('X', 'splitter', 'X-1', split_fraction=(.5, '1')).stream('feed', 'raw', ('X', 'inlet'))
             .stream('a', ('X', 'outlet1'), 'one').stream('b', ('X', 'outlet2'), 'two').stream('c', ('X', 'outlet3'), 'three')).units()
    assert any(row[0] == 'closed_port' and 'second splitter' in row[3] for row in messages(three))


def test_a_mixture_without_one_of_the_substances_is_refused_and_two_pure_feeds_are_not():
    def mixture(second):
        return (Drawing('ethanol', 'water').raw(fractions={'ethanol': (1, '1')}, amount=(900, 'kg/h')).raw('other', fractions={second: (1, '1')}, T=(330, 'K'), amount=(600, 'kg/h'))
                .equipment('M', 'mixer', 'M-1').stream('a', 'raw', ('M', 'inlet1')).stream('b', 'other', ('M', 'inlet3')).stream('out', ('M', 'outlet'), 'mix')).units()
    assert any(row[0] == 'missing_substance' and 'No water enters it' in row[3] and row[1] == 'M-1' for row in messages(mixture('ethanol')))
    _, _, seen = solve('pure-feeds', mixture('water'))
    liquid = Liquid('process')
    a, b = np.array([.25, 0.]), np.array([0., 600 / 3600])
    assert masses(by_id(seen)['out']) == pytest.approx(a + b, rel=1e-9)
    assert by_id(seen)['out']['temperature'] == pytest.approx(liquid.at(a + b, liquid.H(a, 320., P) + liquid.H(b, 330., P), P)[0], abs=1e-6)


def test_a_split_against_a_higher_pressure_is_refused_with_the_missing_pressure():
    def split(second):
        return (Drawing('ethanol', 'water').raw(P=(3, 'bar')).equipment('X', 'splitter', 'X-1', split_fraction=(.3, '1')).equipment('A', 'flash_drum', 'D-1', duty=(1, 'kW'), pressure=(1, 'bar'))
                .equipment('B', 'heater', 'H-1', duty=(1, 'kW'), pressure=(second, 'bar'))
                .stream('f', 'raw', ('X', 'inlet')).stream('a', ('X', 'outlet1'), ('A', 'feed')).stream('b', ('X', 'outlet2'), ('B', 'inlet')).stream('v', ('A', 'vapour'), 'p1')
                .stream('l', ('A', 'liquid'), 'p2').stream('o', ('B', 'outlet'), 'p3')).units()
    found = lambda second: [r for r in plants.calculation(split(second))['findings'] if r['code'] == 'split_not_possible']
    # Outlet 1 needs its loss above 1 bar: K F2 / (2 rho A2) with F = 0.35 kg/s, K = 16, A = 5e-4 m2. The valve needs the same level above the other pressure.
    liquid = Liquid('process')
    feed = liquid.flow(.5, (.3, .7))
    rho = .5 / liquid.at(feed, liquid.H(feed, 320., P), P)[1]
    loss = lambda F, K, A: K * F ** 2 / (2 * rho * A ** 2)
    edge = (1e5 + loss(.35, 16., 5e-4) - loss(.15, 4., 4.5e-3)) / 1e5
    assert found(round(edge - .0005, 5)) == [] and [r['field'] for r in found(round(edge + .0005, 5))] == ['conditions.split_fraction']
    assert 'in H-1' in found(edge + .0005)[0]['message'] and '0.0005' in found(edge + .0005)[0]['message']


def test_a_recycle_that_the_solver_does_not_close_says_so_in_plain_words(monkeypatch):
    from core.solvers import nonlinear
    import core.compilador.indexed_steady as steady
    made = plants.calculation(reactor_loop(.5))
    def fail(*a, **k):
        raise nonlinear.NonlinearError('nonlinear_iteration_limit', 'Newton iteration limit reached.')
    monkeypatch.setattr(steady, 'solve', fail)
    answer = client().post('/modelo/resolver', json={'modelo': made['model'], 'flowsheetExecution': made['selection']})
    text = answer.json()['detail']['message']
    assert answer.status_code == 422 and text.startswith('The recycle did not converge') and 'smaller fraction' in text and 'Newton iteration limit' in text


def test_the_same_plant_gives_the_same_flowsheet():
    """A result belongs to the exact numbers of its flowsheet, so the followed recycle must repeat them."""
    plant = separation({'temperature': (75, 'degC')}, {'duty': (200, 'kW')}, .5).units()
    assert plants.calculation(plant) == plants.calculation(plant)


def test_the_table_names_ports_and_parameters_of_mixers_and_splitters():
    published = [library.load(identity, '1') for identity in UNITS]
    for kind in ('mixer', 'splitter'):
        row = EQUIPMENT[kind]
        for unit in [u for u in published if u['unit'] == row['unit']]:
            keys = {p['id'] for p in unit['parameters']}
            assert set(row['ports'].values()) == {p['id'] for p in unit['ports']}
            assert set(row['conditions'].values()) <= keys
            assert {k for own in row['ports'].values() for k in (feed_data(own).values() if own.startswith('feed') else [discharge(own)])} <= keys
