"""Publish deduced units as versioned templates, or check the published ones.

    python tools/templates/publish.py                       publish every unit of units.py
    python tools/templates/publish.py heated-tank-ethanol-water [...]    only these
    python tools/templates/publish.py --check               is every publication intact and current?
    python tools/templates/publish.py --reviewed "who, what, when" ID [...]   record an independent review

Publishing replays the recorded deduction, lowers it, stores both results and then tests the stored
files in separate processes: the loaded unit must have exactly the rows, right-hand sides, Jacobian,
steady solution and trajectory of a unit deduced again with no stored result; every parameter and
feed fraction must have a steady solution at both ends of its range and must act on the unit; the
dynamic form also runs at each end, and may stop only at the ends that units.py expects, which the
certificate records; a datum published as unused must not act on the unit. Only then are the files put in `published-templates/`. Each unit takes some
minutes; `--jobs` and `--workers` set how many processes run side by side.

Any change of `core`, SymPy, mpmath or a numerical or property library makes every certificate
outdated, except in the spatial execution, which no unit can run (`template_store.SEPARATE`). Publish again after such a change is merged; the same version keeps its number while its
content (fingerprint) is the same, and a changed content needs a new version.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import copy
import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
for folder in (ROOT, ROOT / 'tests'):
    sys.path.insert(0, str(folder))

RANGE_PARTS = 3


def plant(value, instances=None):
    """A flowsheet of independent instances of one unit with every port exposed, as the simulator would write it."""
    from flowsheet_inputs import _study_datum
    model = {'formato': 'rage.modelo', 'version': 0, 'id': 'publication-test', 'nombre': 'Publication test', 'componentes': [],
             'termodinamica': {'paquetes': []}, 'volumenes': [], 'corrientes': [], 'intercambios': [], 'datos': {}, 'matematico': None,
             'motores': {}, 'procedencia': {'tipo': 'nuevo'}}
    source = value['model']
    study = source['estudio']
    horizon = float(source['datos'][study['tiempoId']]['declaracion']['texto'])
    model['estudio'] = {'tipo': 'temporal', 'tiempoId': _study_datum(model, 'study.tf', horizon, 's'), 'metodoSolicitado': study['metodoSolicitado'],
                        'muestras': 41, 'rtol': 1e-9, 'atol': copy.deepcopy(study['atol'])}
    instances = instances or [{'id': 'U1', 'template': 'unit', 'data': {}}]
    model['flowsheet'] = {'format': 'rage.flowsheet', 'version': 1, 'id': 'plant', 'templates': {'unit': source}, 'instances': instances,
                          'connections': [], 'recycles': [],
                          'exposures': [{'id': f'{row["id"]}-{p["id"]}', 'instance': row['id'], 'port': p['id']} for row in instances for p in value['ports']]}
    return model


def numbers(values):
    import numpy as np
    return [float(v).hex() for v in np.asarray(values, float).ravel()]


def published_values(result):
    """The numbers of a result, without the provenance that names dates and timings."""
    return {key: result[key] for key in ('estado', 'ejes', 'series', 'perfiles', 'escalares', 'verificaciones') if key in result}


def evaluate(value, solve=True):
    """Everything that must agree between a loaded and a freshly deduced unit."""
    import numpy as np
    import sympy as sp
    from core.compilador.flowsheet_network import prepare, resolve, selection_for
    model = plant(value)
    system, _ = prepare(model, 'dynamic')
    y = np.asarray(system.initial(), float)
    # Two more states close to the initial one, so that the rows are compared as functions.
    states = [y, y * (1 + 1e-4 * np.arange(1, len(y) + 1)), y * (1 - 7e-5 * np.arange(1, len(y) + 1))]
    jacobian = system.block_jacobian(0., y)
    row = {'rows': [sp.srepr(e) for e in system.expressions], 'initial': numbers(y), 'rates': [numbers(system.rhs(0., s)) for s in states],
           'jacobian': numbers(jacobian.toarray() if hasattr(jacobian, 'toarray') else jacobian)}
    if solve:
        for mode in ('steady', 'dynamic'):
            result = resolve(model, selection_for(model, mode))
            row[mode] = published_values(result)
            if result['estado'] != 'resuelto':
                raise SystemExit(f'{mode}: {result["estado"]}')
    return row


def ends(value):
    """One instance for each end of each range, the rest at the defaults."""
    rows = []
    for parameter in value['parameters']:
        for end in ('minimum', 'maximum'):
            if parameter[end] != parameter['default']:
                rows.append((f'{parameter["id"]} {end}', {'data': {parameter['id']: {'texto': repr(float(parameter[end])), 'unidad': parameter['unit']}}}))
    for feed in value['feeds']:
        for key, default in feed['default'].items():
            for end in ('minimum', 'maximum'):
                part = feed[end][key]
                if part == default:
                    continue
                other = {k: v for k, v in feed['default'].items() if k != key}
                # The other species share the rest: in their proportions, or equally when they were all absent.
                scale = (1 - part) / sum(other.values())
                fractions = {k: part if k == key else other[k] * scale for k in feed['default']}
                largest = max((k for k in fractions if k != key), key=fractions.get)
                fractions[largest] = 1 - sum(v for k, v in fractions.items() if k != largest)
                if any(not feed['minimum'][k] <= v <= feed['maximum'][k] for k, v in fractions.items()):
                    raise SystemExit(f'{feed["port"]}: with {key} at its {end} the other fractions leave their ranges')
                rows.append((f'{feed["port"]} fraction {key} {end}', {'data': {}, 'compositions': {feed['port']: fractions}}))
    return rows


def leaves(value):
    """Every number of a result, in order."""
    if isinstance(value, dict):
        return [n for key in sorted(value) for n in leaves(value[key])]
    if isinstance(value, list):
        return [n for item in value for n in leaves(item)]
    return [float(value)] if isinstance(value, (int, float)) and not isinstance(value, bool) else []


def ranges(value, part, count):
    """Solve every end of every range, and see which published values act on the unit."""
    from core.compilador.flowsheet_network import prepare, resolve, selection_for
    import numpy as np
    report = {'solved': [], 'refused': [], 'inactive': [], 'active': [], 'stopped': []}

    def solved(unit, change):
        model = plant(unit, [{'id': 'U1', 'template': 'unit', 'data': {}, **change}])
        system = prepare(model, 'dynamic')[0]
        result = resolve(model, selection_for(model, 'steady'))
        if result['estado'] != 'resuelto':
            raise ValueError(result['estado'])
        return system, published_values(result)

    def same(a, b, y):
        return np.array_equal(a[0].initial(), b[0].initial()) and np.array_equal(a[0].rhs(0., y), b[0].rhs(0., y)) and solution(a[1]) == solution(b[1])
    def solution(result):
        # The check rows are left out: they repeat the scales that only judge a solution.
        return {key: rows for key, rows in result.items() if key != 'verificaciones'}

    def agrees(a, b, y):
        # A numerical scale guides the solver, so it changes the rounding of the solution and nothing else.
        near = lambda u, v: np.allclose(u, v, rtol=1e-9, atol=1e-12)
        return near(a[0].initial(), b[0].initial()) and near(a[0].rhs(0., y), b[0].rhs(0., y)) and near(leaves(solution(a[1])), leaves(solution(b[1])))
    base = solved(value, {})
    y = np.asarray(base[0].initial(), float)
    for name, change in ends(value)[part::count]:
        try:
            other = solved(value, change)
        except Exception as error:   # every refusal is reported with its reason, and stops the publication
            report['refused'].append(f'{name}: {type(error).__name__}: {error}'[:400])
            print(report['refused'][-1], flush=True)
            continue
        report['solved'].append(name)
        try:
            model = plant(value, [{'id': 'U1', 'template': 'unit', 'data': {}, **change}])
            run = resolve(model, selection_for(model, 'dynamic'))
        except Exception as error:
            report['refused'].append(f'{name}, dynamic: {type(error).__name__}: {error}'[:400])
            continue
        if run['estado'] != 'resuelto':
            row = {'end': name, 'time': run['ejes'][0]['valores'][-1], 'code': (run['procedencia'].get('stop') or {}).get('code', 'stopped'),
                   'reason': run['procedencia'].get('mensaje', '')[:300]}
            report['stopped'].append(row)
            print(json.dumps(row), flush=True)
        if same(other, base, y):
            report['inactive'].append(name)
    if part == 0:
        # The published unit refuses other values for its fixed data, so their influence is measured without the published identity.
        plain = copy.deepcopy(value)
        plain['model']['procedencia'].pop('publishedTemplate')
        for row in (r for r in value['fixedData'] if r['kind'] in ('unused', 'numerical')):
            number = float(row['value'])
            change = {'data': {row['id']: {'texto': repr(number * 1.01 if number else 1e-3), 'unidad': row['unit']}}}
            other = solved(plain, change)
            if not (agrees(other, base, y) if row['kind'] != 'unused' else same(other, base, y)):
                report['active'].append(row['id'])
    return report


def worker(arguments):
    """One test process. It reads the staged publication; `fresh` accepts no stored result and deduces everything."""
    from core.mathematics.preparation import preparation_policy
    from core.modelo import published_templates, template_store
    template_store.disable()
    published_templates.configure(arguments.staging)
    value = published_templates.load(arguments.units[0], arguments.version)
    started = time.time(), time.process_time()
    if arguments.worker == 'loaded':
        report = evaluate(value)
    elif arguments.worker == 'fresh':
        with preparation_policy(cached=False, proofs=True):
            report = evaluate(value)
    else:
        part, count = map(int, arguments.worker.split('/'))
        report = ranges(value, part, count)
    Path(arguments.out).write_text(json.dumps({'report': report, 'wall': time.time() - started[0], 'cpu': time.process_time() - started[1]}), encoding='utf-8')


def results(value):
    """The stored results of a pinned document: its certified replay and the symbolic answers of its lowering."""
    from core.compilador.template_lowering import TemplatePlan, compile_template
    from core.mathematics.expression_codec import pack
    from core.modelo import compiled_template
    from core.modelo.equation_workbench import SOURCE_REVISION
    from core.modelo.template_instance import instantiate_template
    model = value['model']
    instantiate_template(model, identity_namespace='publication')   # certifies the cached replay against a cold one
    definition = {k: v for k, v in model['motores']['equationWorkbench'].items() if k != 'edits'}
    replay = compiled_template.replay_value(model, {**definition, 'cursor': len(definition['operations'])}, definition, SOURCE_REVISION)
    if replay is None:
        raise SystemExit('The certified replay is no longer in memory.')
    # No parameter may be among the numbers that the deduction read, or its change would need another deduction.
    free = {'number:' + row['id'] for row in value['parameters']} | {'composition:' + p['boundary']['id'] for p in model['template']['ports'] if p['kind'] == 'material'}
    read = {name for key in ('full', 'active') for name, _ in replay[key][0]} & free
    if read:
        raise SystemExit('The deduction reads values that the unit publishes as parameters: ' + ', '.join(sorted(read)))
    plan = compile_template(model)
    if not isinstance(plan, TemplatePlan) or plan.nonlinear:
        raise SystemExit('This unit has no explicit lowering whose equations can be stored.')
    return {'replay': pack(replay), 'equations': pack(plan.answers())}


def write(folder, files):
    folder.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)


def publish(identity, version, target, workers):
    from core.modelo import published_templates as library, template_store
    from tools.templates.units import UNITS, content
    template_store.disable()
    started = time.time()
    value = content(identity, version)
    value['model']['procedencia']['publishedTemplate'] = library.pin(value)
    destination = target / identity / version
    if destination.exists():
        old = json.loads((destination / library.DOCUMENT).read_bytes())
        if old['certificate']['fingerprint'] != library.fingerprint(value):
            raise SystemExit(f'{identity} version {version} is already published with other content; publish a new version.')
    parts = results(value)
    date = datetime.date.today().isoformat()
    review = {'deduction': UNITS[identity]['review'], 'publication': 'pending'}
    print(f'{identity}: deduced, replayed and lowered in {time.time() - started:.0f} s', flush=True)
    with tempfile.TemporaryDirectory(prefix='rage-publish-') as folder:
        folder = Path(folder)
        sealed, files = library.seal(value, parts, date=date, tests=[], review=review)
        write(folder / identity / version, files)

        def run(name):
            out, log = (folder / (name.replace('/', '-') + end) for end in ('.json', '.log'))
            with log.open('w', encoding='utf-8') as stream:
                code = subprocess.run([sys.executable, __file__, identity, '--version', version, '--worker', name, '--staging', str(folder), '--out', str(out)],
                                      stdout=stream, stderr=subprocess.STDOUT, env={**os.environ, 'PYTHONUTF8': '1'}, cwd=ROOT).returncode
            if code or not out.exists():
                raise SystemExit(f'{identity}: test process {name} failed\n' + log.read_text(encoding='utf-8')[-3000:])
            return name, json.loads(out.read_text(encoding='utf-8'))
        with ThreadPoolExecutor(workers) as pool:
            reports = dict(pool.map(run, ('fresh', 'loaded', *(f'{i}/{RANGE_PARTS}' for i in range(RANGE_PARTS)))))
    loaded, fresh = reports.pop('loaded'), reports.pop('fresh')
    different = [key for key in fresh['report'] if fresh['report'][key] != loaded['report'].get(key)]
    joined = {key: [v for r in reports.values() for v in r['report'][key]] for key in ('solved', 'refused', 'inactive', 'active', 'stopped')}
    print(json.dumps({'unit': identity, 'different': different, 'cpuLoaded': round(loaded['cpu'], 1), 'cpuFresh': round(fresh['cpu'], 1),
                      'solved': len(joined['solved']), **{k: joined[k] for k in ('refused', 'inactive', 'active', 'stopped')}}, indent=1), flush=True)
    unexpected = {row['end'] for row in joined['stopped']} ^ set(UNITS[identity]['dynamicStops'])
    if unexpected:
        print(f'{identity}: the dynamic form stops at other ends than units.py expects: {sorted(unexpected)}')
    if unexpected or different or joined['refused'] or joined['inactive'] or joined['active']:
        raise SystemExit(f'{identity}: not published; see the report above.')
    tests = [
        {'id': 'loaded_equals_fresh', 'result': 'equal', 'compared': sorted(fresh['report']),
         'description': 'The loaded unit and the same unit deduced again without any stored result have identical rows, initial state, rates at three states, Jacobian, steady solution and trajectory.'},
        {'id': 'range_ends', 'result': 'solved', 'count': len(joined['solved']),
         'description': 'Steady solution at each end of each parameter and feed-fraction range, the others at their defaults; each one changes the initial state, the rates or the steady solution.'},
        {'id': 'range_ends_dynamic', 'result': 'stops_recorded' if joined['stopped'] else 'solved',
         'count': len(joined['solved']), 'stopped': sorted(joined['stopped'], key=lambda row: row['end']),
         'description': 'Dynamic run at each of the same ends over the horizon of the document. At the ends listed in `stopped` the run ends early, at a recorded limit of the model.'},
        {'id': 'fixed_data_inactive', 'result': 'inactive',
         'description': 'The data published as unused or numerical change neither the initial state, nor the rates, nor the steady solution (numerical data: to a relative 1e-9, because they change the rounding).'}]
    _, files = library.seal(value, parts, date=date, tests=tests, review=review)
    if destination.exists():
        shutil.rmtree(destination)
    write(destination, files)
    library.configure(target)
    library.load(identity, version)
    print(f'{identity}: published in {time.time() - started:.0f} s', flush=True)


def reviewed(identities, version, note, target):
    from core.modelo import published_templates as library
    library.configure(target)
    for identity in identities:
        value = library.load(identity, version)
        certificate = value['certificate']
        folder = target / identity / version
        parts = {name: (folder / file).read_bytes() for name, file in library.PARTS.items()}
        core = {k: v for k, v in value.items() if k in library.CONTENT}
        _, files = library.seal(core, parts, date=certificate['date'], tests=certificate['tests'], review={**certificate['review'], 'publication': note})
        write(folder, files)
        print(f'{identity}: {note}')


def main():
    from core.modelo import published_templates as library
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('units', nargs='*')
    parser.add_argument('--version', default='1')
    parser.add_argument('--target', default=str(library.directory()))
    parser.add_argument('--jobs', type=int, default=1, help='units side by side')
    parser.add_argument('--workers', type=int, default=2, help='test processes of one unit side by side')
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--reviewed')
    parser.add_argument('--worker', help=argparse.SUPPRESS)
    parser.add_argument('--staging', help=argparse.SUPPRESS)
    parser.add_argument('--out', help=argparse.SUPPRESS)
    arguments = parser.parse_args()
    target = Path(arguments.target)
    if arguments.worker:
        return worker(arguments)
    if arguments.check:
        library.configure(target)
        rows = library.list_published()['templates']
        for row in rows:
            print(f'{row["id"]} {row["templateVersion"]}: {row["status"]} {row.get("message", "")}')
        return 0 if rows and all(row['status'] == 'certified' for row in rows) else 1
    if arguments.reviewed:
        return reviewed(arguments.units, arguments.version, arguments.reviewed, target)
    from tools.templates.units import UNITS
    unknown = set(arguments.units) - set(UNITS)
    if unknown:
        parser.error('Unknown units: ' + ', '.join(sorted(unknown)))
    names = arguments.units or list(UNITS)
    if len(names) == 1:
        return publish(names[0], arguments.version, target, arguments.workers)
    command = [sys.executable, __file__, '--version', arguments.version, '--target', str(target), '--workers', str(arguments.workers)]
    with ThreadPoolExecutor(arguments.jobs) as pool:
        codes = list(pool.map(lambda name: subprocess.run([*command, name], cwd=ROOT).returncode, names))
    return 1 if any(codes) else 0


if __name__ == '__main__':
    sys.exit(main())
