"""Cold start of published units: python tests/benchmark_published_templates.py [ID ...] [--steady] [--folder DIR]

One new process loads the units, prepares one flowsheet with an instance of each, and prepares it
again after a change of data and of a feed composition. It uses no compiled-template store. Judge by
CPU time on a loaded machine. The default is the reactor, the heated tank and the two-phase drum.
"""
import argparse
import json
from pathlib import Path
import sys
import time

START = time.perf_counter()
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
parser = argparse.ArgumentParser()
parser.add_argument('units', nargs='*', default=['cstr-esterification', 'heated-tank-esterification', 'two-phase-drum-ethanol-water'])
parser.add_argument('--steady', action='store_true')
parser.add_argument('--folder')
arguments = parser.parse_args()
rows = []


def step(name, call):
    wall, cpu = time.perf_counter(), time.process_time()
    value = call()
    rows.append({'step': name, 'wall': round(time.perf_counter() - wall, 2), 'cpu': round(time.process_time() - cpu, 2)})
    return value


def imports():
    global library, prepare, plant, workbench
    import core.modelo.equation_workbench as workbench
    from core.compilador.flowsheet_network import prepare
    from core.modelo import published_templates as library
    from tools.templates.publish import plant


step('imports', imports)
if arguments.folder:
    library.configure(arguments.folder)
replays = []
original = workbench.replay_operations
workbench.replay_operations = lambda *a, **k: replays.append(1) or original(*a, **k)
values = step('load the documents', lambda: [library.load(key, '1') for key in arguments.units])


def flowsheet(changes):
    model = plant(values[0])
    record = model['flowsheet']
    record['templates'] = {f't{i}': value['model'] for i, value in enumerate(values)}
    record['instances'] = [{'id': f'U{i}', 'template': f't{i}', 'data': {}, **changes(value)} for i, value in enumerate(values)]
    record['exposures'] = [{'id': f'U{i}-{p["id"]}', 'instance': f'U{i}', 'port': p['id']} for i, value in enumerate(values) for p in value['ports']]
    return model


def changed(value):
    flow = next(p for p in value['parameters'] if p['id'] == 'solve.F')
    feed, = value['feeds']
    first, second = list(feed['default'])[:2]
    fractions = {**feed['default'], first: feed['default'][first] + 0.01, second: feed['default'][second] - 0.01}
    return {'data': {'solve.F': {'texto': repr(flow['default'] * 1.1), 'unidad': flow['unit']}}, 'compositions': {feed['port']: fractions}}


for mode in ('dynamic', 'steady') if arguments.steady else ('dynamic',):
    step(f'prepare {mode}', lambda: prepare(flowsheet(lambda value: {}), mode))
total = time.perf_counter() - START, time.process_time()
step('prepare dynamic, other data and compositions', lambda: prepare(flowsheet(changed), 'dynamic'))
print(json.dumps({'units': arguments.units, 'steps': rows, 'coldStart': {'wall': round(total[0], 2), 'cpu': round(total[1], 2)}, 'replays': len(replays)}, indent=1))
