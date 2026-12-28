"""CPU and wall time of the flowsheet preparation path used by the browser.

    python tests/benchmark_flowsheet_preparation.py --out table.json [--steady] [--store DIR] [--profile] [--repository PATH]

The requests are the browser's own: `flowsheet-expansion` after an edit of the topology,
`flowsheet-execution` for "Use dynamic formulation" and "Use steady state", and the preparation
that `resolver` repeats before it integrates. They run in process through the real routes.
Scenarios, in one process and in this order: first (whatever the start of this process is: cold
without a store or with an empty one, warm start with a filled one), repeated, one number edited, one connection
removed, one more instance of a template already present. Judge by CPU time on a loaded machine.
Nothing is solved and no product example is created.
"""
import argparse
import copy
import functools
import json
import sys
import time
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--out', required=True)
parser.add_argument('--steady', action='store_true')
parser.add_argument('--profile', action='store_true')
parser.add_argument('--store', help='Folder of compiled templates; run twice to measure the start of a new process.')
parser.add_argument('--responses', help='Directory that keeps every response, for equality checks.')
parser.add_argument('--repository', default=str(Path(__file__).resolve().parents[1]))
arguments = parser.parse_args()
ROOT = Path(arguments.repository)
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]

STAGES = {}


def timed(module, name, label):
    """Inclusive CPU of the outermost calls of one function, also where it was imported by name."""
    __import__(module)
    owner = sys.modules[module]
    parts = name.split('.')
    for part in parts[:-1]:
        owner = getattr(owner, part)
    original = getattr(owner, parts[-1])
    depth = [0]

    @functools.wraps(original)
    def wrapper(*args, **kwargs):
        row = STAGES.setdefault(label, [0, 0.])
        row[0] += 1
        depth[0] += 1
        start = time.process_time()
        try:
            return original(*args, **kwargs)
        finally:
            depth[0] -= 1
            if not depth[0]:
                row[1] += time.process_time() - start
    if len(parts) > 1:
        setattr(owner, parts[-1], wrapper)
        return
    for other in list(sys.modules.values()):
        if getattr(other, '__name__', '').startswith(('core', 'backend')) and getattr(other, name, None) is original:
            setattr(other, name, wrapper)


def main():
    started = time.process_time(), time.perf_counter()
    from fastapi import FastAPI
    import asyncio
    import httpx
    import backend.api_modelo as api
    import core.compilador.flowsheet_network as network
    import core.compilador.indexed_steady  # noqa: F401
    import core.modelo.template_instance  # noqa: F401
    if arguments.store:
        from core.modelo import template_store
        template_store.configure(cache=arguments.store, shipped=[])
    app = FastAPI()
    app.include_router(api.router)
    for module, name, label in (
            ('core.modelo.lector', 'leer_modelo_comun', 'read documents'),
            ('core.modelo.flowsheet', 'expand_flowsheet', 'expand (all)'),
            ('core.modelo.template_instance', 'instantiate_template', 'instantiate'),
            ('core.modelo.equation_workbench', '_build_source_graph', 'physical source graphs'),
            ('core.mathematics.session', 'replay_operations', 'replay operations'),
            ('core.mathematics.provenance', 'equation_signature', 'equation signatures'),
            ('core.modelo.template_replay', 'bind_replay', 'rebind replays'),
            ('core.compilador.derived_graph', 'source_signature', 'source signatures'),
            ('core.compilador.derived', 'DerivedSystem.__init__', 'lower templates'),
            ('core.compilador.derived', 'DerivedSystem._report', 'stage reports'),
            ('core.compilador.template_lowering', 'bind_stage', 'bind stages'),
            ('core.compilador.indexed_network', 'IndexedDerivedSystem._assemble', 'assemble network'),
            ('core.compilador.steady', 'SteadySystem.__init__', 'lower steady templates'),
            ('core.compilador.flowsheet_network', 'compilation', 'compilation report'),
            ('core.mathematics.graph', 'math_latex', 'LaTeX')):
        timed(module, name, label)
    if arguments.profile:
        import cProfile
        profile = cProfile.Profile()
    from demo02_cstr import frozen_model
    from flowsheet_inputs import drum4_model, flowsheet_model
    rows = []

    def record(scenario, request, call):
        STAGES.clear()
        cpu, wall = time.process_time(), time.perf_counter()
        value = call()
        row = {'scenario': scenario, 'request': request, 'cpu': time.process_time() - cpu, 'wall': time.perf_counter() - wall,
               'stages': {k: {'calls': n, 'cpu': round(t, 3)} for k, (n, t) in STAGES.items()}}
        rows.append(row)
        print(f"{scenario:14} {request:18} cpu {row['cpu']:8.2f} s  wall {row['wall']:8.2f} s", flush=True)
        for k, (n, t) in sorted(STAGES.items(), key=lambda item: -item[1][1]):
            print(f'      {k:24} {n:6d} calls {t:8.2f} s', flush=True)
        Path(arguments.out).write_text(json.dumps(rows, indent=1), encoding='utf-8')
        return value

    def post(path, body):
        async def request():   # TestClient does not work with the pinned fastapi and httpx
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://benchmark', timeout=None) as client:
                return await client.post('/modelo/' + path, json=body)
        response = asyncio.run(request())
        assert response.status_code == 200, response.text[:2000]
        return response.json()

    def scenario(name, model, expand=True, modes=('dynamic',)):
        kept = {}
        if expand:
            kept['expansion'] = record(name, 'expansion', lambda: post('flowsheet-expansion',
                {'format': 'rage.flowsheet-expansion.request', 'version': 1, 'model': model}))
        for mode in modes:
            kept[mode] = record(name, 'prepare ' + mode, lambda: post('flowsheet-execution',
                {'format': 'rage.flowsheet-execution.request', 'version': 1, 'model': model, 'mode': mode}))
        record(name, 'solve preparation', lambda: network.prepare(network_model(model), modes[-1]))
        if arguments.responses:
            folder = Path(arguments.responses)
            folder.mkdir(parents=True, exist_ok=True)
            for key, value in kept.items():
                (folder / f'{name}-{key}.json').write_text(json.dumps(value, sort_keys=True, ensure_ascii=False), encoding='utf-8')

    def network_model(model):
        from core.modelo import leer_modelo_comun
        return leer_modelo_comun(model)
    rows.append({'scenario': 'imports', 'request': '', 'cpu': time.process_time() - started[0], 'wall': time.perf_counter() - started[1], 'stages': {}})
    print(f"imports cpu {rows[-1]['cpu']:.2f} s", flush=True)
    base = flowsheet_model(frozen_model(), drum4_model())
    modes = ('dynamic', 'steady') if arguments.steady else ('dynamic',)
    if arguments.profile:
        profile.enable()
    scenario('first', base, modes=modes)
    if arguments.profile:
        profile.disable()
        profile.dump_stats(arguments.out + '.pstats')
        return
    scenario('repeated', base, modes=modes)
    number = copy.deepcopy(base)
    number['flowsheet']['instances'][2]['data']['jacket.T']['texto'] = '347.0'
    scenario('number', number, expand=False, modes=modes)
    opened = copy.deepcopy(base)
    sheet = opened['flowsheet']
    sheet['connections'] = sheet['connections'][:1]
    sheet['exposures'] += [{'id': 'open1', 'instance': 'D1', 'port': 'liquid'}, {'id': 'open2', 'instance': 'R2', 'port': 'feed'}]
    del opened['flowsheetLayout']
    scenario('connection', opened, modes=modes)
    more = copy.deepcopy(base)
    sheet = more['flowsheet']
    sheet['instances'].append({'id': 'R3', 'template': 'reactor', 'data': {}})
    sheet['exposures'] += [{'id': 'r3-' + port['id'], 'instance': 'R3', 'port': port['id']}
                           for port in sheet['templates']['reactor']['template']['ports']]
    scenario('new instance', more, modes=modes)


if __name__ == '__main__':
    main()
