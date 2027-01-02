"""A drawn plant calculated with published units: equal to the same flowsheet built directly, closed balances, located refusals.

The units are published here without their range tests, because a certificate names the exact code that made it. The plants,
their calculations and their results go to `.tmp/plant-calculation/` for `frontend/app/plants/engine/verify_plant_engine.mjs`.
"""
import copy
import json
import math
from pathlib import Path
import sys
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

from backend import plant_calculation as plants  # noqa: E402
from backend.plant_units import DISCHARGE, EQUIPMENT, FEED  # noqa: E402
from core.compilador.flowsheet_network import resolve, selection_for  # noqa: E402
from core.modelo import published_templates as library  # noqa: E402
from core.modelo.flowsheet import FlowsheetError  # noqa: E402
from core.resultados.network_streams import read_network_streams  # noqa: E402
from tools.templates.publish import plant as direct_flowsheet, results, write  # noqa: E402
from tools.templates.units import content  # noqa: E402

UNITS = ('heated-tank-ethanol-water', 'heated-tank-ethanol-water-process', 'heated-tank-esterification', 'cstr-esterification', 'two-phase-drum-ethanol-water')
CAS = {'ethanol': '64-17-5', 'water': '7732-18-5', 'acid': '64-19-7', 'ester': '141-78-6', 'starch': None}
OUT = ROOT / '.tmp' / 'plant-calculation'


def q(text, unit):
    return {'text': str(text), 'unit': unit}


class Drawing:
    """A plant document written as the screen writes it: one stage and one operation for each equipment."""
    def __init__(self, *substances):
        self.plant = {'format': 'rage.plant', 'version': 1, 'id': 'plant-test', 'name': 'Test', 'propertyPackage': {'id': 'unifac-dortmund-public', 'version': '1'},
                      'substances': [{'id': s, 'name': s.capitalize(), 'cas': CAS[s]} for s in substances], 'materials': [], 'blocks': [], 'streams': [], 'layout': {}}

    def raw(self, identity='raw', state='liquid', basis='mole', fractions=None, T=('46.85', 'degC'), P=('1.01325', 'bar'), amount=('1800', 'kg/h')):
        self.plant['materials'].append({'id': identity, 'role': 'raw_material', 'name': 'Mash', 'state': state, 'pieceSize': None,
                                        'composition': {'basis': basis, 'fractions': {k: q(*v) for k, v in (fractions or {'ethanol': (30, 'percent'), 'water': (70, 'percent')}).items()}},
                                        'temperature': T and q(*T), 'pressure': P and q(*P), 'amount': amount and q(*amount)})
        return self

    def equipment(self, identity, kind, name, **conditions):
        block = lambda i, level, parent, k: {'id': i, 'level': level, 'parent': parent, 'kind': k, 'name': name if level == 'equipment' else i,
                                             'basis': {'type': 'calculated'}, 'conditions': {}, 'template': None}
        self.plant['blocks'] += [block('S-' + identity, 'stage', None, 'separation'), block('O-' + identity, 'operation', 'S-' + identity, 'heating'),
                                 {**block(identity, 'equipment', 'O-' + identity, kind), 'conditions': {k: q(*v) for k, v in conditions.items()}}]
        return self

    def stream(self, identity, source, target):
        """`source` and `target`: a material id, or (equipment, port)."""
        inner = lambda level, side, end: ({'block': 'S-' + end[0]} if level == 0 else {'block': 'O-' + end[0]} if level == 1 else {'block': end[0], 'port': end[1]})
        end = lambda e, side: {'material': e} if isinstance(e, str) else inner(0, side, e)
        if isinstance(target, str) and all(m['id'] != target for m in self.plant['materials']):
            self.plant['materials'].append({'id': target, 'role': 'product', 'name': target.capitalize()})
        rows = [{'id': identity, 'parent': None, 'name': identity, 'from': end(source, 'from'), 'to': end(target, 'to')}]
        for side, e in (('from', source), ('to', target)):
            outer = identity
            for level, parent in ((1, 'S-'), (2, 'O-')) if not isinstance(e, str) else ():
                row = {'id': f'{identity}-{side}{level}', 'parent': parent + e[0], 'name': None, 'from': {'boundary': outer}, 'to': {'boundary': outer}}
                row[side] = inner(level, side, e)
                rows.append(row)
                outer = row['id']
        self.plant['streams'] = sorted(self.plant['streams'] + rows, key=lambda r: 0 if r['parent'] is None else 1 if r['parent'].startswith('S-') else 2)
        return self

    def units(self):
        """What a person does with the proposals: accept each one."""
        for row in plants.calculation(self.plant)['availability']:
            if row['proposed']:
                next(b for b in self.plant['blocks'] if b['id'] == row['block'])['template'] = row['proposed']
        return self.plant


def separation():
    return (Drawing('ethanol', 'water').raw().equipment('H', 'heater', 'H-101', duty=(25, 'kW')).equipment('D', 'flash_drum', 'D-101', duty=(200, 'kW'), pressure=(1.01325, 'bar'))
            .stream('feed', 'raw', ('H', 'inlet')).stream('hot', ('H', 'outlet'), ('D', 'feed'))
            .stream('top', ('D', 'vapour'), 'spirit').stream('bottom', ('D', 'liquid'), 'residue')).units()


def reaction():
    return (Drawing('ethanol', 'acid', 'ester', 'water').raw(fractions={'ethanol': (49.9, 'percent'), 'acid': (49.9, 'percent'), 'ester': (0.1, 'percent'), 'water': (0.1, 'percent')}, T=(320, 'K'), amount=(3.6, 'kg/h'))
            .equipment('H', 'heater', 'H-101', duty=(10, 'W')).equipment('R', 'stirred_reactor', 'R-101', jacket_temperature=(335, 'K'), heat_transfer=(5, 'W/K'))
            .stream('feed', 'raw', ('H', 'inlet')).stream('warm', ('H', 'outlet'), ('R', 'inlet')).stream('out', ('R', 'outlet'), 'mixture')).units()


def publish(folder, identities):
    for identity in identities:
        value = content(identity)
        value['model']['procedencia']['publishedTemplate'] = library.pin(value)
        _, files = library.seal(value, results(value), date='2026-12-30', tests=[], review={'publication': 'test'})
        write(folder / identity / '1', files)
    library.configure(folder)


@pytest.fixture(scope='module', autouse=True)
def published(tmp_path_factory):
    folder = tmp_path_factory.mktemp('published')
    publish(folder, UNITS)
    yield folder
    library.configure()


def solve(name, plant):
    made = plants.calculation(plant)
    assert made['ready'], [row for row in made['findings'] if row['severity'] != 'note']
    started = time.time()
    result = resolve(made['model'], made['selection'])
    seconds = time.time() - started
    seen = plants.summary(plant, result)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / f'{name}.json').write_text(json.dumps({'plant': plant, 'calculation': made, 'result': result, 'summary': seen}), encoding='utf-8')
    print(name, 'solved in', round(seconds, 1), 's', json.dumps(seen['balance']))
    return made, result, seen


@pytest.fixture(scope='module')
def solved(published):
    return {'separation': solve('separation', separation()), 'reaction': solve('reaction', reaction())}


def direct(units, data, connection, compositions):
    """The same process written directly as a flowsheet in SI, without the plant document."""
    loaded = {key: library.load(identity, '1') for key, identity in units.items()}
    first = next(iter(loaded.values()))
    rows = [{'id': key, 'template': key, 'data': {k: {'texto': repr(v), 'unidad': next(p['unit'] for p in loaded[key]['parameters'] if p['id'] == k)} for k, v in data[key].items()},
             **({'compositions': {'feed': compositions[key]}} if key in compositions else {})} for key in units]
    model = direct_flowsheet(first, rows)
    joined = {(e['instance'], e['port']) for e in (connection['from'], connection['to'])}
    model['flowsheet'].update(templates={key: value['model'] for key, value in loaded.items()}, connections=[connection],
                              exposures=[{'id': f'{key}.{p["id"]}'.replace('.', '-'), 'instance': key, 'port': p['id']} for key, value in loaded.items()
                                         for p in value['ports'] if (key, p['id']) not in joined])
    result = resolve(model, selection_for(model, 'steady'))
    return {row['id']: row for row in result['procedencia']['networkStreams']['rows']}


def compare(seen, rows, names):
    streams = {row['id']: row for row in seen['streams']}
    for own, other in names.items():
        a, b = streams[own], rows[other]
        for key in ('massFlow', 'temperature', 'pressure', 'specificEnthalpy'):
            assert math.isclose(a[key], b[key], rel_tol=1e-9), (own, key, a[key], b[key])
        assert a['phase'] == b['phase']
        for p, r in zip(a['substances'], b['components']):
            assert math.isclose(p['massFlow'], r['massFlow'], rel_tol=1e-8, abs_tol=1e-14)


def test_separation_equals_the_flowsheet_built_directly(solved):
    made, _, seen = solved['separation']
    assert [row['chosen']['id'] for row in made['availability']] == ['heated-tank-ethanol-water-process', 'two-phase-drum-ethanol-water']
    rows = direct({'H': UNITS[1], 'D': UNITS[4]}, {'H': {'solve.F': 0.5, 'feed.T': 320., 'feed.P': 101325., 'solve.Q': 25e3}, 'D': {'solve.Q': 2e5, 'drum.pressure': 101325.}},
                  {'id': 'hot', 'from': {'instance': 'H', 'port': 'liquid'}, 'to': {'instance': 'D', 'port': 'feed'}}, {'H': {'1': 0.3, '2': 0.7}})
    compare(seen, rows, {'feed': 'H-feed', 'hot': 'hot', 'top': 'D-vapour', 'bottom': 'D-liquid'})
    phases = {row['id']: row['phase'] for row in seen['streams']}
    assert phases == {'feed': 'liquid', 'hot': 'liquid', 'top': 'vapour', 'bottom': 'liquid'}
    assert [round(row['heat']) for row in seen['equipment']] == [25000, 200000]


def test_reaction_equals_the_flowsheet_built_directly(solved):
    _, _, seen = solved['reaction']
    rows = direct({'H': UNITS[2], 'R': UNITS[3]}, {'H': {'solve.F': 1e-3, 'feed.T': 320., 'feed.P': 101325., 'solve.Q': 10.}, 'R': {'jacket.T': 335., 'jacket.UA': 5.}},
                  {'id': 'warm', 'from': {'instance': 'H', 'port': 'liquid'}, 'to': {'instance': 'R', 'port': 'feed'}}, {'H': {'1': 0.499, '2': 0.499, '3': 0.001, '4': 0.001}})
    compare(seen, rows, {'feed': 'H-feed', 'warm': 'warm', 'out': 'R-product'})
    formed = {row['substance']: row['formed'] for row in seen['balance']['substances']}
    assert formed['ester'] > 0 and formed['water'] > 0 and formed['ethanol'] < 0 and formed['acid'] < 0


@pytest.mark.parametrize('name', ['separation', 'reaction'])
def test_the_balances_close_to_the_solver_tolerance(solved, name):
    _, result, seen = solved[name]
    balance = seen['balance']
    assert balance['mass']['relative'] < 1e-8 and balance['energy']['relative'] < 1e-6
    assert name == 'reaction' or all(abs(row['formed']) < 1e-8 * balance['mass']['entering'] for row in balance['substances'])
    for row in seen['streams']:
        assert math.isclose(sum(p['massFraction'] for p in row['substances']), 1, rel_tol=1e-12) and math.isclose(sum(p['moleFraction'] for p in row['substances']), 1, rel_tol=1e-12)
    assert read_network_streams(result)['version'] == 1


@pytest.mark.parametrize('name,unit', [('separation', 'D'), ('reaction', 'R'), ('separation', 'H')])
def test_a_result_with_an_open_balance_is_refused(solved, name, unit):
    """A published flow that does not agree with the solution: of a drum, a reactor and a heated tank. The signature is made again, as if the Engine had read it so."""
    from backend import plant_balance
    from core.compilador.flowsheet_network import digest
    made, result, seen = solved[name]
    errors = plant_balance.balances(made['model'], result)
    assert set(errors) == {row['id'] for row in made['model']['flowsheet']['instances']} | {None}
    assert max(v for own in errors.values() for v in own.values()) < 1e-8, errors
    for part, field in ((3e-6, 'massFlow'), (1e-3, 'specificEnthalpy')):
        wrong = copy.deepcopy(result)
        row = next(r for r in wrong['procedencia']['networkStreams']['rows'] if (r['from'] or {}).get('instanceId') == unit)
        row[field] *= 1 + part
        for piece in row['components'] if field == 'massFlow' else ():
            piece['massFlow'] *= 1 + part
        wrong['procedencia'].pop('flowsheetResultSignature')
        wrong['procedencia']['flowsheetResultSignature'] = digest(wrong)
        with pytest.raises(FlowsheetError) as caught:
            plants.summary(made_from(name), wrong)
        assert caught.value.code == 'plant_balance_not_closed' and 'is not shown' in str(caught.value)
        assert str(caught.value).split(':')[0] in [b['name'] for b in made_from(name)['blocks']]


def made_from(name):
    return {'separation': separation, 'reaction': reaction}[name]()


def test_half_of_the_vapour_read_from_a_drum_is_refused(monkeypatch):
    """Through the function of POST /modelo/resolver: the solution is right and only the publication reads a part of the vapour."""
    from backend.flowsheet_start import resolve as answer
    from core.compilador.derived_closure import PackageClosure
    from core.compilador.indexed_steady import IndexedSteadySystem
    made, solution, read = plants.calculation(separation()), IndexedSteadySystem.solve, PackageClosure._equilibrium
    assert answer(made['model'], made['selection'])['estado'] == 'resuelto'

    def half(self, n, energy, mechanical, stage):
        _, values = read(self, n, energy, mechanical, stage)
        if 'V' in values['phases']:
            values = {**values, 'phases': {**values['phases'], 'V': {**values['phases']['V'], 'amount': .5 * values['phases']['V']['amount']}}}
        return self._vector(values, float(sum(n)), n)

    def solved(self, **options):
        root = solution(self, **options)
        for closure in (c for stage in self.dynamic.stages for c in stage.closures):
            closure.cache.clear()
        monkeypatch.setattr(PackageClosure, '_equilibrium', half)
        return root
    monkeypatch.setattr(IndexedSteadySystem, 'solve', solved)
    with pytest.raises(FlowsheetError, match='^Instance D: the balance of') as caught:
        answer(made['model'], made['selection'])
    assert caught.value.diagnostics[0]['instanceId'] == 'D'


def test_mass_fractions_and_a_molar_flow_describe_the_same_feed(solved):
    """30 % by mole of ethanol in water is 0.5228864886640908 by mass, and 0.5 kg/s is 18.917 mol/s."""
    rows = plants._raw_material(plants._Plant(separation()), separation()['materials'][0], plants._Findings())
    other = Drawing('ethanol', 'water').raw(basis='mass', fractions={'ethanol': (0.5228864886640908, '1'), 'water': (0.4771135113359092, '1')},
                                            amount=(0.5 / rows['molarMass'] * 3.6, 'kmol/h')).plant
    same = plants._raw_material(plants._Plant(other), other['materials'][0], plants._Findings())
    assert math.isclose(same['flow'], 0.5, rel_tol=1e-12) and all(math.isclose(same['moles'][k], rows['moles'][k], rel_tol=1e-12) for k in rows['moles'])


def messages(plant, severity=plants.STOPS):
    made = plants.calculation(plant)
    assert not made['ready'] and made['model'] is None and made['selection'] is None
    return [(row['code'], row['subject'], row['field'], row['message']) for row in made['findings'] if row['severity'] in severity]


def test_an_empty_plant_lists_what_it_needs():
    empty = Drawing().plant
    empty['propertyPackage'] = None
    assert {row[0] for row in messages(empty)} == {'substances', 'property_package', 'raw_material', 'no_equipment'}


def edited(change, plant=None):
    plant = copy.deepcopy(plant or separation())
    change(plant)
    return plant


def block(plant, identity):
    return next(b for b in plant['blocks'] if b['id'] == identity)


REFUSALS = {
    'solid': (lambda p: p['materials'][0].update(state='solid'), 'state', 'a solid'),
    'gas': (lambda p: p['materials'][0].update(state='gas'), 'state', 'a gas'),
    'no state': (lambda p: p['materials'][0].update(state=None), 'state', 'Say whether'),
    'no temperature': (lambda p: p['materials'][0].update(temperature=None), 'temperature', 'Give its temperature'),
    'below absolute zero': (lambda p: p['materials'][0].update(temperature=q(-300, 'degC')), 'temperature', 'not a possible'),
    'wrong unit': (lambda p: p['materials'][0].update(pressure=q(1, 'kg')), 'pressure', 'not a unit'),
    'batch amount': (lambda p: p['materials'][0].update(amount=q(1800, 'kg')), 'amount', 'flow rate'),
    'no flow': (lambda p: p['materials'][0].update(amount=q(0, 'kg/h')), 'amount', 'larger than zero'),
    'too much': (lambda p: p['materials'][0].update(amount=q(18, 't/h')), 'out_of_range', '0.35 kg/s to 1 kg/s'),
    'fractions': (lambda p: p['materials'][0]['composition']['fractions'].update(water=q(60, 'percent')), 'composition', 'add up to 0.9'),
    'boiling feed': (lambda p: p['materials'][0].update(temperature=q(95, 'degC')), 'boiling', 'boils at'),
    'no duty': (lambda p: block(p, 'H')['conditions'].clear(), 'condition', 'Give its heat duty'),
    'large duty': (lambda p: block(p, 'H')['conditions'].update(duty=q(2, 'MW')), 'out_of_range', '-30 kW to 55 kW'),
    'given twice': (lambda p: block(p, 'H')['conditions'].update(temperature=q(60, 'degC')), 'given_twice', 'not both'),
    'other equipment': (lambda p: block(p, 'H').update(kind='heat_exchanger'), 'no_published_unit', 'no published unit'),
    'assumed': (lambda p: block(p, 'H').update(basis={'type': 'assumed', 'declarations': []}), 'assumed', 'marked as assumed'),
    'no unit': (lambda p: block(p, 'D').update(template=None), 'choose_unit', 'Choose the published unit'),
    'another unit': (lambda p: block(p, 'D').update(template=block(p, 'H')['template']), 'unit_changed', 'another kind of equipment'),
    'unknown unit': (lambda p: block(p, 'D')['template'].update(id='nothing'), 'unit_changed', 'no published unit nothing'),
    'changed unit': (lambda p: block(p, 'D')['template'].update(fingerprint='0' * 64), 'unit_changed', 'Choose it again'),
    'other package': (lambda p: p['propertyPackage'].update(id='other-package'), 'unit_does_not_fit', 'other-package'),
    'open stream': (lambda p: p['streams'].remove(next(s for s in p['streams'] if s['id'] == 'top-from2')), 'open_stream', 'comes from no equipment'),
    'open port': (lambda p: p.update(streams=[s for s in p['streams'] if not s['id'].startswith('top')]), 'open_port', 'Connect its vapour'),
    'other size': (lambda p: (block(p, 'H').update(template=plants._reference(library.load(UNITS[0], '1'))), p['materials'][0].update(amount=q(3.6, 'kg/h')),
                              block(p, 'H')['conditions'].update(duty=q(10, 'W'))), 'engine_refusal', 'same size'),
}


@pytest.mark.parametrize('name', REFUSALS)
def test_a_wrong_or_incomplete_plant_is_refused_with_its_place_and_reason(name):
    change, code, text = REFUSALS[name]
    rows = messages(edited(change))
    assert any(row[0] == code and text in row[3] for row in rows), rows


def columns(change):
    made = plants.calculation(edited(lambda p: change(p['materials'][0])))
    return {basis: made['materials'][basis][0] for basis in ('mass', 'mole')}


def shares(column, field):
    return {row['substance']: row[field] for row in column['shares']}


def fractions(**values):
    return lambda m: m['composition']['fractions'].update({k: q(v, '1') for k, v in values.items()})


def test_the_given_substances_are_stated_by_mass_and_by_moles():
    def fifty(m):
        fractions(ethanol=.5, water=.5)(m)
        m['composition']['basis'] = 'mass'
        m['amount'] = q(100, 'kg/h')
    seen = columns(fifty)
    ethanol, water = 46.069, 18.015        # g/mol, from tables
    assert all(c['state'] == 'complete' and c['source'] == 'given' and not c['problems'] for c in seen.values())
    assert shares(seen['mass'], 'amount') == pytest.approx({'ethanol': 50., 'water': 50.}) and seen['mass']['unit'] == 'kg/h'
    assert seen['mole']['basis'] == 'mole' and seen['mole']['unit'] == 'kmol/h' and seen['mole']['total'] == pytest.approx(50 / ethanol + 50 / water, rel=1e-3)
    assert shares(seen['mole'], 'percent')['water'] == pytest.approx(100 * ethanol / (ethanol + water), rel=1e-3)
    # The same feed written in moles comes back to the same masses.
    def moles(m):
        fractions(**shares(seen['mole'], 'fraction'))(m)
        m['composition']['basis'] = 'mole'
        m['amount'] = q(seen['mole']['total'], 'kmol/h')
    again = columns(moles)
    assert shares(again['mass'], 'amount') == pytest.approx({'ethanol': 50., 'water': 50.}, rel=1e-9) and again['mass']['total'] == pytest.approx(100, rel=1e-9)


@pytest.mark.parametrize('change, state, reason', [
    (fractions(water=.9, ethanol=.6), 'contradictory', 'add up to 1.5'),
    (fractions(water=.2, ethanol=.2), 'contradictory', 'add up to 0.4'),
    (lambda m: m.update(amount=q(3, 'bar')), 'contradictory', 'not a unit'),
    (lambda m: m['composition'].update(fractions={'water': q(.6, '1')}), 'incomplete', 'add up to 0.6'),
    (lambda m: m['composition'].update(fractions={}), 'incomplete', 'composition is not given'),
    (lambda m: m.update(amount=None), 'incomplete', 'amount is not given'),
    (lambda m: (m.update(amount=None), m['composition'].update(fractions={})), 'not_given', 'amount is not given'),
])
def test_a_doubtful_raw_material_has_a_state_a_reason_and_no_invented_amount(change, state, reason):
    for column in columns(change).values():
        assert column['state'] == state and any(reason in text for text in column['problems'])
        assert set(shares(column, 'amount').values()) == {None}
        assert (column['total'] is None) == (column['unit'] is None)
        assert column['fraction'] is None or column['fraction'] > 0


def test_without_a_package_the_basis_stays_as_written_and_says_so():
    made = plants.calculation(edited(lambda p: p.update(propertyPackage=None)))
    written = separation()['materials'][0]['composition']['basis']
    other = 'mole' if written == 'mass' else 'mass'
    column = made['materials'][other][0]
    assert column['basis'] == written and any('no property package' in text for text in column['problems'])


def test_calculated_streams_state_their_substances_in_both_bases(solved):
    seen = solved['separation'][2]
    for basis, flow, factor in (('mass', 'massFlow', 3600), ('mole', 'molarFlow', 3.6)):
        assert [c['id'] for c in seen['materials'][basis]] == [s['id'] for s in seen['streams']]
        for column, stream in zip(seen['materials'][basis], seen['streams']):
            assert column['state'] == 'complete' and column['total'] == pytest.approx(stream[flow] * factor)
            assert sum(shares(column, 'amount').values()) == pytest.approx(column['total']) and column['percent'] == pytest.approx(100)


def test_a_substance_without_a_unit_or_without_data_is_refused():
    with_acid = Drawing('ethanol', 'water', 'acid').raw(fractions={'ethanol': (0.3, '1'), 'water': (0.6, '1'), 'acid': (0.1, '1')}).equipment('H', 'flash_drum', 'D-101').stream('feed', 'raw', ('H', 'feed'))
    [row] = plants.calculation(with_acid.plant)['availability']
    assert row['status'] == 'unavailable' and row['proposed'] is None and 'does not cover Acid' in row['reason']
    starch = Drawing('ethanol', 'water', 'starch').raw(fractions={'ethanol': (0.3, '1'), 'water': (0.6, '1'), 'starch': (0.1, '1')})
    assert any(row[0] == 'substance_without_data' and 'Starch' in row[3] for row in messages(starch.plant))


def test_a_heated_tank_asks_for_a_trace_of_each_substance_and_a_reactor_does_not():
    pure = edited(lambda p: p['materials'][0]['composition'].update(fractions={'ethanol': q(0.5, '1'), 'acid': q(0.5, '1')}), reaction())
    assert any(row[0] == 'out_of_range' and row[2] == 'composition' and 'at least a trace' in row[3] for row in messages(pure))
    alone = (Drawing('ethanol', 'acid', 'ester', 'water').raw(fractions={'ethanol': (0.5, '1'), 'acid': (0.5, '1')}, T=(320, 'K'), amount=(3.6, 'kg/h'))
             .equipment('R', 'stirred_reactor', 'R-101', jacket_temperature=(335, 'K'), heat_transfer=(5, 'W/K'))
             .stream('feed', 'raw', ('R', 'inlet')).stream('out', ('R', 'outlet'), 'mixture')).units()
    assert plants.calculation(alone)['ready']


def test_the_size_of_the_feed_decides_the_proposed_unit():
    def proposed(amount):
        plant = Drawing('ethanol', 'water').raw(amount=(amount, 'kg/h')).equipment('H', 'heater', 'H-101').stream('feed', 'raw', ('H', 'inlet')).plant
        return plants.calculation(plant)['availability'][0]
    assert proposed(3.6)['proposed']['id'] == UNITS[0] and proposed(1800)['proposed']['id'] == UNITS[1]
    between = proposed(100)
    assert between['proposed'] is None and 'the plant feeds 0.02778 kg/s' in between['reason']


def test_a_large_drawing_of_other_equipment_is_checked_in_a_moment():
    drawing = Drawing('ethanol', 'water').raw()
    for i in range(60):
        drawing.equipment(f'X{i}', 'splitter', f'X-{i}').equipment(f'M{i}', 'mixer', f'M-{i}')
        drawing.stream(f'a{i}', (f'X{i}', 'outlet1'), (f'M{i}', 'inlet1')).stream(f'b{i}', (f'X{i}', 'outlet2'), (f'M{i}', 'inlet2'))
        drawing.stream(f'c{i}', 'raw' if i == 0 else (f'M{i - 1}', 'outlet'), (f'X{i}', 'inlet'))
    drawing.equipment('H', 'heater', 'H-101').stream('last', ('M59', 'outlet'), ('H', 'inlet'))
    started = time.time()
    made = plants.calculation(drawing.plant)
    assert time.time() - started < 10 and made['availability'][-1]['proposed']['id'] == UNITS[1]


def test_a_recycle_that_nothing_enters_is_refused():
    loop = (Drawing('ethanol', 'water').raw().equipment('A', 'heater', 'H-101', duty=(1, 'kW')).equipment('B', 'heater', 'H-102', duty=(1, 'kW'))
            .stream('go', ('A', 'outlet'), ('B', 'inlet')).stream('back', ('B', 'outlet'), ('A', 'inlet'))).units()
    assert any(row[0] == 'recycle' and 'Nothing enters' in row[3] and 'mixer' in row[3] for row in messages(loop))


def test_a_result_belongs_to_the_plant_that_made_it(solved):
    _, result, seen = solved['separation']
    renamed = edited(lambda p: (p.update(name='Other'), block(p, 'H').update(name='Boiler'), p['layout'].update(H=[1, 2])))
    assert plants.summary(renamed, result)['streams'] == seen['streams']
    with pytest.raises(FlowsheetError, match='does not belong to the current plant'):
        plants.summary(edited(lambda p: block(p, 'H')['conditions'].update(duty=q(24, 'kW'))), result)
    forged = copy.deepcopy(result)
    forged['procedencia']['networkStreams']['rows'][0]['temperature'] += 1
    with pytest.raises((FlowsheetError, ValueError)):
        plants.summary(separation(), forged)


def test_a_liquid_that_would_boil_carries_a_notice_with_the_drawn_name():
    plant = edited(lambda p: block(p, 'H')['conditions'].update(duty=q(55, 'kW')))
    plant['materials'][0].update(temperature=q(61, 'degC'), amount=q(0.36, 'kg/s'))
    _, _, seen = solve('boiling', plant)
    assert any(row['code'] == 'liquid_above_bubble_point' and row['block'] == 'H' and row['message'].startswith('H-101: the liquid would boil') for row in seen['notices']), seen['notices']


def test_a_damaged_document_is_not_an_incomplete_plant():
    for change in (lambda p: p.update(version=2), lambda p: p.pop('streams'), lambda p: p['streams'][0].pop('to'), lambda p: p.update(blocks=None),
                   lambda p: block(p, 'H').pop('conditions'), lambda p: p['materials'][0].update(composition=[])):
        with pytest.raises(plants.PlantInputError):
            plants.calculation(edited(change))


COSTLY = ('kg^9^9^9^9', 'kg**(9**9)', '9^9^9^9*kg/s', '(((kg^99)^99)^99)^99')


@pytest.mark.parametrize('unit', COSTLY)
def test_a_costly_unit_is_refused_at_once_on_its_field(unit):
    for change, field in ((lambda p: p['materials'][0].update(amount=q(1, unit)), 'amount'),
                          (lambda p: p['materials'][0]['composition']['fractions'].update(water=q(1, unit)), 'composition'),
                          (lambda p: block(p, 'H')['conditions'].update(duty=q(1, unit)), 'conditions.duty')):
        started = time.time()
        assert any(row[2] == field and 'cannot be read' in row[3] for row in messages(edited(change)))
        assert time.time() - started < 5


def outlet(identity):
    """The innermost end of the raw material moved to another port of its equipment."""
    def change(p):
        row = next(s for s in p['streams'] if s['to'] == {'block': 'H', 'port': 'inlet'})
        row['to'] = {'block': 'H', 'port': identity}
        p['streams'] = [s for s in p['streams'] if s is row or s['from'].get('port') is None or s['from']['port'] != identity]
    return change


DAMAGED = {
    'raw material on an outlet': (outlet('outlet'), 'plant_direction', 'streams['),
    'raw material on a heat port': (outlet('heat'), 'plant_port_kind', 'streams['),
    'unknown port': (outlet('side'), 'plant_unknown_port', 'streams['),
    'unknown basis': (lambda p: p['materials'][0]['composition'].update(basis='volume'), 'plant_unknown_kind', 'materials[0].composition.basis'),
    'id is not text': (lambda p: p.update(id=5), 'plant_invalid_identity', 'plant.id'),
    'substance id is not text': (lambda p: p['substances'][0].update(id=['a']), 'plant_invalid_identity', 'substances[0].id'),
    'number with a separator': (lambda p: p['materials'][0].update(amount=q('1_800', 'kg/h')), 'plant_invalid_number', 'materials[0].amount.text'),
    'number too large': (lambda p: p['materials'][0].update(amount=q('1e999', 'kg/h')), 'plant_invalid_number', 'materials[0].amount.text'),
    'same substance twice': (lambda p: p['substances'].append({'id': 'spirit2', 'name': 'Again', 'cas': CAS['ethanol']}), 'plant_duplicate_substance', 'substances[2].cas'),
    'too many blocks': (lambda p: p.update(blocks=[None] * 501), 'plant_too_large', 'blocks'),
    'too many streams': (lambda p: p.update(streams=[None] * 1501), 'plant_too_large', 'streams'),
}


@pytest.mark.parametrize('name', DAMAGED)
def test_a_damaged_request_is_refused_by_the_route_with_its_place(name):
    change, code, path = DAMAGED[name]
    answer = client().post('/plants/calculation', json={'plant': edited(change)})
    assert answer.status_code == 422
    [row] = answer.json()['detail']['diagnostics']
    assert row['code'] == code and row['path'].startswith(path), row


@pytest.mark.parametrize('result', [None, {}, [], 'x', 5, {'formato': 'rage.resultados'}])
def test_a_result_that_is_not_one_is_refused_by_the_route(result):
    answer = client().post('/plants/result', json={'plant': separation(), 'result': result})
    assert answer.status_code == 422 and answer.json()['detail']['diagnostics'][0]['path'].startswith('result'), answer.text


def test_a_large_request_is_refused_before_it_is_read():
    def pieces():
        for _ in range(5):
            yield b' ' * 2 ** 20
    for content in (b' ' * (5 * 2 ** 20), pieces()):          # with and without a declared length
        answer = client().post('/plants/calculation', content=content, headers={'content-type': 'application/json'})
        assert answer.status_code == 413 and answer.json()['detail']['diagnostics'][0]['code'] == 'request_too_large'


def test_more_units_than_the_engine_joins_are_refused_before_they_are_assembled():
    drawing = Drawing('ethanol', 'water').raw(amount=(1800, 'kg/h'))
    for i in range(65):
        drawing.equipment(f'T{i}', 'heater', f'T-{i}', duty=(1, 'W')).stream(f's{i}', (f'T{i - 1}', 'outlet') if i else 'raw', (f'T{i}', 'inlet'))
    plant = drawing.stream('end', ('T64', 'outlet'), 'hot').units()
    started = time.time()
    assert any(row[0] == 'too_many_units' and '65' in row[3] for row in messages(plant)) and time.time() - started < 10


def drum(**raw):
    return Drawing('ethanol', 'water').raw(P=(1.5, 'bar'), **raw).equipment('A', 'flash_drum', 'D-1', duty=(150, 'kW'), pressure=(1.01325, 'bar')).stream('f', 'raw', ('A', 'feed'))


@pytest.mark.parametrize('kind, port, reason', [('heater', 'inlet', 'holds liquid only'), ('flash_drum', 'feed', 'No published unit has been solved with a vapour feed')])
def test_vapour_into_another_unit_is_refused_on_its_stream(kind, port, reason):
    drawing = drum().equipment('B', kind, 'B-1', duty=(200, 'kW') if kind == 'flash_drum' else (-20, 'kW'), pressure=(1.01325, 'bar')).stream('m', ('A', 'vapour'), ('B', port)).stream('l', ('A', 'liquid'), 'p')
    drawing.stream('o', ('B', 'liquid' if kind == 'flash_drum' else 'outlet'), 'p2')
    if kind == 'flash_drum':
        drawing.stream('v', ('B', 'vapour'), 'p3')
    made = plants.calculation(drawing.units())
    [row] = [r for r in made['findings'] if r['code'] == 'vapour_connection']
    assert not made['ready'] and row['stream'] == 'm' and reason in row['message'] and 'D-1' in row['message']


def test_the_liquid_connections_that_are_admitted_solve():
    """Drum to tank, drum to drum and tank to tank; the reaction plant covers tank to reactor."""
    to_tank = drum().equipment('B', 'cooker', 'H-2', duty=(-20, 'kW')).stream('m', ('A', 'liquid'), ('B', 'inlet')).stream('v', ('A', 'vapour'), 'p').stream('o', ('B', 'outlet'), 'p2').units()
    to_drum = (drum().equipment('B', 'flash_drum', 'D-2', duty=(100, 'kW'), pressure=(1.01325, 'bar')).stream('m', ('A', 'liquid'), ('B', 'feed'))
               .stream('v', ('A', 'vapour'), 'p').stream('v2', ('B', 'vapour'), 'p2').stream('o', ('B', 'liquid'), 'p3').units())
    tanks = (Drawing('ethanol', 'water').raw().equipment('A', 'heater', 'H-1', duty=(10, 'kW')).equipment('B', 'heater', 'H-2', duty=(10, 'kW'))
             .stream('f', 'raw', ('A', 'inlet')).stream('m', ('A', 'outlet'), ('B', 'inlet')).stream('o', ('B', 'outlet'), 'p')).units()
    for name, plant in (('drum-tank', to_tank), ('drum-drum', to_drum), ('tank-tank', tanks)):
        _, _, seen = solve(name, plant)
        assert seen['balance']['mass']['relative'] < 1e-9 and seen['balance']['energy']['relative'] < 1e-8
        phases = {row['block']: row['outletPhase'] for row in seen['equipment']}
        assert phases['A'] == ('liquid' if name == 'tank-tank' else None)      # a drum has two outlets: each stream says its phase


def test_a_drum_without_vapour_says_so_and_leaves_the_unknown_empty():
    plant = (Drawing('ethanol', 'water').raw(fractions={'ethanol': (10, 'percent'), 'water': (90, 'percent')}, T=(300, 'K'), P=(1.5, 'bar'))
             .equipment('D', 'flash_drum', 'D-101', duty=(100, 'kW'), pressure=(1, 'bar')).stream('feed', 'raw', ('D', 'feed'))
             .stream('top', ('D', 'vapour'), 'spirit').stream('bottom', ('D', 'liquid'), 'residue')).units()
    _, _, seen = solve('no-vapour', plant)
    top = next(row for row in seen['streams'] if row['id'] == 'top')
    assert top['massFlow'] == 0 and top['reason'] and [top[k] for k in ('temperature', 'phase', 'vapourFraction', 'specificEnthalpy')] == [None] * 4
    for basis in ('mass', 'mole'):
        column = next(c for c in seen['materials'][basis] if c['id'] == 'top')
        assert column['state'] == 'incomplete' and column['problems'] and column['fraction'] is None and set(shares(column, 'fraction').values()) == {None}
    assert [(row['stream'], row['block']) for row in seen['notices'] if row['code'] == 'no_flow' and 'no vapour forms' in row['message']] == [('top', 'D')]
    assert seen['balance']['energy']['relative'] < 1e-9


def test_a_heat_duty_that_leaves_the_range_of_the_package_is_refused_with_the_cause():
    four = {'ethanol': (.499, '1'), 'acid': (.499, '1'), 'ester': (.001, '1'), 'water': (.001, '1')}
    tank = lambda duty: (Drawing('ethanol', 'acid', 'ester', 'water').raw(fractions=four, T=(300, 'K'), amount=(1.8, 'kg/h')).equipment('H', 'heater', 'H-101', duty=(duty, 'W'))
                         .stream('feed', 'raw', ('H', 'inlet')).stream('out', ('H', 'outlet'), 'mix')).units()
    [row] = [r for r in plants.calculation(tank(-60))['findings'] if r['severity'] != 'note']
    assert row['code'] == 'outside_package_range' and row['block'] == 'H' and row['field'] == 'conditions.duty' and 'range of the property package' in row['message']
    assert plants.calculation(tank(10))['ready']


CHEMICALS = {'ethanol': (33, 'percent'), 'acid': (33, 'percent'), 'ester': (17, 'percent'), 'water': (17, 'percent')}


def vessel(kind, amount, pressure=None, substances=None, **conditions):
    at = {'pressure': (pressure, 'bar')} if pressure else {}
    ports = ('feed', 'liquid') if kind == 'flash_drum' else ('inlet', 'outlet')
    drawing = (Drawing(*(substances or ('ethanol', 'water'))).raw(fractions=substances, amount=(amount, 'kg/h'), P=(3, 'bar'))
               .equipment('H', kind, 'H-101', **conditions, **at).stream('feed', 'raw', ('H', ports[0])).stream('out', ('H', ports[1]), 'mix'))
    return (drawing.stream('top', ('H', 'vapour'), 'spirit') if kind == 'flash_drum' else drawing).units()


# The highest vessel pressure with a liquid level, bar. Without this check the solver gives a state below it and none above it
# (bisected for each case); in the small vessels it already fails up to 0.001 bar below it, where the level is a few millimetres.
LEVELS = {'process tank': (1.0376, ('heater', 1300), {'duty': (10, 'kW')}), 'small tank': (1.0247, ('heater', 1.8), {'duty': (10, 'W')}),
          'drum': (1.0208, ('flash_drum', 1800), {'duty': (400, 'kW')}), 'tank of four': (1.0242, ('heater', 1.8, CHEMICALS), {'duty': (10, 'W')}),
          'reactor': (1.0268, ('stirred_reactor', 2., CHEMICALS), {'jacket_temperature': (330, 'K'), 'heat_transfer': (10, 'W/K')})}


def level_case(name, pressure):
    _, (kind, amount, *substances), conditions = LEVELS[name]
    return vessel(kind, amount, pressure, *substances, **conditions)


@pytest.mark.parametrize('name', LEVELS)
def test_a_pressure_that_would_empty_a_vessel_is_refused_and_one_below_it_is_not(name):
    edge = LEVELS[name][0]
    def found(pressure):
        return [(r['severity'], r['code'], r['field']) for r in plants.calculation(level_case(name, pressure))['findings'] if 'liquid_level' in r['code']]
    refused = [('wrong', 'no_liquid_level', 'conditions.pressure')]
    assert found(edge + .0002) == refused and found(1.029) == (refused if edge < 1.029 else [])
    assert found(edge - .0002) == [('note', 'thin_liquid_level', 'conditions.pressure')]
    assert found(edge - .0025) == [] and plants.calculation(level_case(name, edge - .0025))['ready']


def test_the_advice_of_a_refused_pressure_works(published):
    [row] = [r for r in plants.calculation(level_case('process tank', 1.05))['findings'] if r['severity'] != 'note']
    assert row['block'] == 'H' and 'Lower its pressure to 1.035 bar or less or feed more.' in row['message']
    solve('low-level', level_case('process tank', 1.035))
    assert plants.calculation(vessel('heater', 2400, 1.05, duty=(10, 'kW')))['ready']


def test_the_level_of_a_vessel_counts_the_pressure_and_the_liquid_of_its_neighbours():
    def chain(first, second, duty=(400, 'kW'), kind='flash_drum'):
        ports = ('feed', 'liquid') if kind == 'flash_drum' else ('inlet', 'outlet')
        drawing = (Drawing('ethanol', 'water').raw(P=(3, 'bar')).equipment('A', kind, 'A-1', duty=duty, pressure=(first, 'bar')).equipment('B', 'heater', 'B-1', duty=(1, 'kW'), pressure=(second, 'bar'))
                   .stream('feed', 'raw', ('A', ports[0])).stream('mid', ('A', ports[1]), ('B', 'inlet')).stream('out', ('B', 'outlet'), 'mix'))
        return [(r['block'], r['message']) for r in plants.calculation((drawing.stream('top', ('A', 'vapour'), 'spirit') if kind == 'flash_drum' else drawing).units())['findings'] if r['code'] == 'no_liquid_level']
    [(block, message)] = chain(1.03, 1.0)
    assert block == 'A' and 'at the discharge into B-1' in message and 'raise the pressure of B-1' in message
    assert chain(1.03, 1.025) == [('B', chain(1.03, 1.025)[0][1])]        # the second one receives less: the drum made vapour
    assert chain(1.03, 1.025, (1, 'kW'), 'heater') == []                  # and here it receives everything


def test_a_feed_below_the_vessel_pressure_and_another_package_version_are_named():
    low = plants.calculation(edited(lambda p: p['materials'][0].update(pressure=q(0.95, 'bar'))))
    assert any(r['code'] == 'feed_below_vessel' and r['severity'] == 'note' and '0.95 bar' in r['message'] and '1.01' in r['message'] for r in low['findings'])
    other = messages(edited(lambda p: p['propertyPackage'].update(version='2')))
    assert any('unifac-dortmund-public version 1, not unifac-dortmund-public version 2' in row[3] for row in other)


def test_an_oversized_body_is_read_to_its_end_before_it_is_refused():
    import asyncio
    from backend import body_limit
    def ask(parts, declared, limit=10):
        sent, left = [], list(parts)
        async def receive():
            return {'type': 'http.request', 'body': left.pop(0), 'more_body': bool(left)}
        async def send(message):
            sent.append((message, len(left)))
        async def app(scope, receive, send):
            await send({'type': 'http.response.start', 'status': 200, 'body': (await receive())['body']})
        headers = [(b'content-length', str(declared).encode())] if declared is not None else []
        asyncio.run(body_limit.BodyLimit(app, {'/x': limit})({'type': 'http', 'path': '/x', 'headers': headers}, receive, send))
        return sent[0][0]['status'], sent[0][1]
    parts = [b'12345678'] * 5
    assert ask(parts, 40) == ask(parts, None) == ask(parts, 3) == (413, 0)      # nothing is left for the client to send
    assert ask([b'1234'], 4) == (200, 0)
    assert ask(parts, body_limit.DISCARD + 1) == ask(parts, 10 ** 30) == (413, 5)


def client():
    from fastapi.testclient import TestClient
    from backend.main import app
    return TestClient(app, base_url='http://localhost', raise_server_exceptions=False)


def test_the_routes_answer_with_located_errors(solved):
    from fastapi.testclient import TestClient
    from backend.main import app
    client = TestClient(app, base_url='http://localhost')
    answer = client.post('/plants/calculation', json={'plant': separation()})
    assert answer.status_code == 200 and answer.json()['ready']
    made, result, seen = solved['separation']
    assert client.post('/plants/result', json={'plant': separation(), 'result': result}).json() == json.loads(json.dumps(seen))
    refused = client.post('/plants/calculation', json={'plant': {}})
    assert refused.status_code == 422 and refused.json()['detail']['diagnostics'][0]['code'] == 'plant_version'


def test_the_table_names_ports_and_parameters_that_the_units_publish():
    published = [library.load(identity, '1') for identity in UNITS]
    # The fermenter takes no part in the plants of this file: its table is read against the file that the program offers.
    published.append(json.loads((ROOT / 'published-templates' / 'fermenter-glucose-ethanol' / '1' / 'template.json').read_text(encoding='utf-8')))
    for kind, row in EQUIPMENT.items():
        units = [u for u in published if u['unit'] == row['unit']]
        if kind in ('mixer', 'splitter', 'distillation_column'):       # tests/test_plant_recycle.py and tests/test_plant_column.py
            continue
        assert units, kind
        for unit in units:
            assert set(row['ports'].values()) | {row['heat']} == {p['id'] for p in unit['ports']}
            assert set(row['conditions'].values()) | set(FEED.values()) | {DISCHARGE} <= {p['id'] for p in unit['parameters']}
