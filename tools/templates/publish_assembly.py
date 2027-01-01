"""Publish the equipment that is an assembly of published units (backend/plant_assembly.py), or check the published ones.

    python tools/templates/publish_assembly.py                     publish every assembly
    python tools/templates/publish_assembly.py --check             is every assembly intact, and are its units certified?
    python tools/templates/publish_assembly.py --case N --out F    one test of the certificate, for a run in parallel
    python tools/templates/publish_assembly.py --cases F [F ...]   publish with those tests

Publish its units first. The certificate holds the comparison of whole columns, solved from the drawn plant, with an independent
calculation (tests/column_reference.py). An assembly is outdated as soon as one of its units is; publish both again then.
"""
import argparse
from copy import deepcopy
import datetime
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
for folder in (ROOT, ROOT / 'tests'):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

COLUMN = 'distillation-column-ethanol-water'
# (z, stages, feed stage, reflux ratio, kg/s, K, what is given): feeds near a ferment, and a distillate next to the azeotrope.
CASES = (
    dict(z=.08, stages=10, feed_stage=6, reflux=3., flow=.5, T=330., distillate=.08),
    dict(z=.05, stages=6, feed_stage=3, reflux=2., flow=.5, T=330., duty=2.8e5),
    dict(z=.10, stages=20, feed_stage=14, reflux=5., flow=.5, T=330., distillate=.09),
    dict(z=.60, stages=15, feed_stage=10, reflux=6., flow=.3, T=340., distillate=.1),
    dict(z=.30, stages=3, feed_stage=2, reflux=.5, flow=.4, T=345., distillate=.1),
    # A liquid at its boiling point, as a flash drum or another column gives it.
    dict(z=.08, stages=6, feed_stage=3, reflux=2., flow=.5, T=360.7, distillate=.06))


def _given(name, identity, unit, minimum, maximum, default, group='specification', description=''):
    return {'id': identity, 'name': name, 'unit': unit, 'minimum': minimum, 'maximum': maximum, 'default': default, 'group': group, 'description': description}


def column_content(version='1'):
    from core.modelo import published_templates as library
    units = {role: library.load(identity, '1') for role, identity in (('stage', 'column-stage-ethanol-water'), ('condenser', 'total-condenser-ethanol-water'))}
    stage, condenser = units['stage'], units['condenser']
    of = lambda unit, key, **more: {**deepcopy(next(p for p in unit['parameters'] if p['id'] == key)), **more}
    return {
        'id': COLUMN, 'templateVersion': version, 'unit': 'distillation-column', 'title': 'Distillation column: ethanol and water',
        'summary': 'Equilibrium stages at one pressure with one liquid feed, a total condenser with a reflux drum, and a reboiler. Each stage and the condenser is a published unit.',
        'pieces': {role: {'id': unit['id'], 'version': unit['templateVersion'], 'fingerprint': unit['certificate']['fingerprint']} for role, unit in units.items()},
        'components': deepcopy(stage['components']), 'packages': deepcopy(stage['packages']),
        'parameters': [
            of(stage, 'solve.F', minimum=.05), of(stage, 'feed.T'), of(stage, 'feed.P'),
            _given('Number of stages', 'column.stages', '1', 3., 40., 10., description='Counted from the top; the last one is the reboiler. The condenser is not counted.'),
            _given('Feed stage', 'column.feedStage', '1', 1., 40., 6.),
            _given('Column pressure', 'column.pressure', 'Pa', 1e5, 1.03e5, 101325., 'operation', 'The same in all the stages and in the condenser.'),
            _given('Reflux ratio', 'column.refluxRatio', '1', .3, 20., 3., description='Reflux divided by distillate.'),
            _given('Reboiler duty', 'column.duty', 'W', 1e4, 2e6, 3e5), _given('Distillate flow rate', 'column.distillate', 'kg/s', 5e-3, .9, .08),
            _given('Distillate purity', 'column.purity', '1', .05, 1., .8, description='Mole fraction of ethanol.'),
            of(stage, 'solve.Pout', group='discharge', name='Pressure at the discharge of the bottoms'), of(condenser, 'solve.Pout2', group='discharge')],
        'feeds': [{**deepcopy(next(f for f in stage['feeds'] if f['port'] == 'feed')), 'name': 'Feed'}],
        'limits': ['One pressure in the whole column: no pressure drop is calculated.',
                   'Every stage is an equilibrium stage. A real column needs more trays, by its tray efficiency, which is not included.',
                   'The condenser condenses everything and the liquid leaves 0.1 K below its boiling point. The coolant and the steam are not modelled.',
                   'Diameter, flooding and weeping are not checked.', 'Steady state only: a start-up is not calculated.',
                   'Only ethanol and water: other substances of a ferment, and solids, are not included.']}


def solve_case(number):
    """One column of the certificate, solved from its drawing and compared."""
    import column_plant
    case = CASES[number]
    given = {'distillate_flow': (case['distillate'], 'kg/s')} if 'distillate' in case else {'duty': (case['duty'], 'W')}
    made, seen, seconds = column_plant.solve(column_plant.column(case['z'], case['stages'], case['feed_stage'], case['reflux'], case['flow'], case['T'], **given))
    found = column_plant.compare(seen, **case)
    if not column_plant.agrees(found):
        raise SystemExit(f'Case {number} does not agree with the independent column: {found}')
    purity = found.pop('reference')
    return {'case': case, 'reference': {k: float(f'{v:.6g}') for k, v in purity.items()}, 'differences': {k: float(f'{v:.3g}') for k, v in found.items()}, 'balance': {k: float(f'{seen["balance"][k]["relative"]:.3g}') for k in ('mass', 'energy')}, 'seconds': round(seconds, 1)}


def draft(folder=None):
    """An assembly without tests, only for the cases and for tests: it is written outside the published folder."""
    from backend import plant_assembly as assemblies
    content = column_content()
    value = assemblies.seal(content, date=datetime.date.today().isoformat(), tests=[], review={'publication': 'draft'})
    path = Path(folder) / COLUMN / '1'
    path.mkdir(parents=True, exist_ok=True)
    (path / assemblies.DOCUMENT).write_bytes(assemblies.text(value))
    assemblies.configure(folder)


def main():
    from backend import plant_assembly as assemblies
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--case', type=int)
    parser.add_argument('--out')
    parser.add_argument('--cases', nargs='*')
    arguments = parser.parse_args()
    if arguments.check:
        found, refused = assemblies.published()
        for key in (*found, *refused):
            print(*key, 'certified' if key in found else 'refused: ' + refused[key])
        return 0 if found and not refused else 1
    target = assemblies.directory()
    if arguments.cases:
        rows = [json.loads(Path(name).read_text(encoding='utf-8')) for name in arguments.cases]
    else:
        import tempfile
        with tempfile.TemporaryDirectory(prefix='rage-assembly-') as folder:
            draft(folder)
            rows = [solve_case(i) for i in ([arguments.case] if arguments.case is not None else range(len(CASES)))]
        assemblies.configure()
    if arguments.case is not None:
        Path(arguments.out).write_text(json.dumps(rows[0]), encoding='utf-8')
        print(json.dumps(rows[0]))
        return 0
    if [row['case'] for row in rows] != [dict(case) for case in CASES]:
        raise SystemExit('The certificate needs every case, in order.')
    content = column_content()
    path = target / COLUMN / '1' / assemblies.DOCUMENT
    if path.exists() and json.loads(path.read_bytes())['certificate']['fingerprint'] != assemblies.fingerprint(content):
        print(f'{COLUMN}: the content changed since the last publication.')
    tests = [{'id': 'independent_column', 'result': 'agrees', 'cases': rows,
              'description': 'Whole columns solved by the Engine from a drawn plant, against an independent solution of the stage equations: the largest differences of temperature [K], '
                             'mole fractions, flows (of the feed) and heat duties (relative).'}]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(assemblies.text(assemblies.seal(content, date=datetime.date.today().isoformat(), tests=tests, review={'publication': 'pending'})))
    assemblies.load(COLUMN, '1')
    print(f'{COLUMN}: published')
    return 0


if __name__ == '__main__':
    sys.exit(main())
