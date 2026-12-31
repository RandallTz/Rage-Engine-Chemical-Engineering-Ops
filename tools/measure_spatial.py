"""Time and memory of the spatial solution by mesh size (F7).

    python tools/measure_spatial.py 100x100 300x300 24x24x24
    python tools/measure_spatial.py --body graded --method multigrid_krylov 48x48x48

Each mesh is one solve in its own process, so that the peak memory is its own. Bodies: ``cells`` (the default: random
coefficients over two decades, cell by cell), ``uniform``, ``graded`` (uniform, last cell 100 times the first along each
axis) and ``contrast`` (four blocks along each axis, random coefficients over six decades). Without ``--method`` the
solver chooses. ``refresh`` is the time to take new values with the same pattern, as a step in time does.
The figures in the F7 section of docs/engine/multiphysics-roadmap.md come from here.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def peak_memory():
    """Largest working set of this process, in MB."""
    if sys.platform != 'win32':
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD), *((n, ctypes.c_size_t) for n in ('Peak', 'Set', 'a', 'b', 'c', 'd', 'e', 'f'))]
    found = Counters(cb=ctypes.sizeof(Counters))
    ctypes.windll.kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    ctypes.windll.psapi.GetProcessMemoryInfo(wintypes.HANDLE(ctypes.windll.kernel32.GetCurrentProcess()), ctypes.byref(found), found.cb)
    return found.Peak / 2 ** 20


def measure(shape, body='cells', method=None):
    import numpy as np

    from core.spatial import finite_volume, linear
    from core.spatial.finite_volume import Coefficients
    from core.spatial.structured import Grid, spaced_edges, to_mesh
    before, spent, solvers = peak_memory(), {'matrix': 0.0, 'prepare': 0.0, 'solutions': 0.0}, []

    def timed(name, action):
        def run(*arguments):
            start = time.perf_counter()
            try:
                return action(*arguments)
            finally:
                spent[name] += time.perf_counter() - start
        return run

    def prepare(matrix):
        solvers.append((linear.Solver(matrix, method), matrix))
        return solvers[0][0]
    linear.matrix_of = timed('matrix', linear.matrix_of)
    timed_prepare = timed('prepare', prepare)
    linear.factorize = lambda matrix: timed('solutions', timed_prepare(matrix))
    grid = Grid(tuple(spaced_edges(0.0, 1.0, n, 100.0 if body == 'graded' else 1.0, [], 'x') for n in shape), np.full(shape, -1))
    start = time.perf_counter()
    mesh = to_mesh(grid, [(str(a) + end, a, end) for a in range(len(shape)) for end in ('lower', 'upper')])
    built, random = time.perf_counter() - start, np.random.default_rng(1)
    if body == 'cells':
        diffusion = 10 ** random.uniform(-1, 1, (1, mesh.cells))
    elif body == 'contrast':
        block = np.minimum(4 * mesh.centres, 3).astype(int) @ 4 ** np.arange(mesh.dimension)
        diffusion = 10 ** random.uniform(-3, 3, (1, 4 ** mesh.dimension))[:, block]
    else:
        diffusion = np.ones((1, mesh.cells))
    walls = np.ones((1, len(mesh.owner) - mesh.inner))
    data = Coefficients(diffusion, np.ones((1, mesh.cells)), np.zeros((1, 1, mesh.cells)), walls, 0 * walls, 300 * walls, diffusion[:, mesh.owner[mesh.inner:]])
    start = time.perf_counter()
    found = finite_volume.solve(mesh, data, ['u'])
    total, peak = time.perf_counter() - start, peak_memory() - before
    (solver, matrix), = solvers
    report, start = dict(solver.report), time.perf_counter()
    solver.refresh(matrix)
    return {'cells': mesh.cells, 'method': report['method'], 'mesh': built, **spent, 'rest': total - sum(spent.values()), 'total': built + total, 'MB': peak,
            'iterations': report['iterations'], 'calls': report['solutions'], 'refresh': time.perf_counter() - start, 'residual': found.residual, 'balance': float(found.cell_balance[0])}


if __name__ == '__main__':
    import argparse
    reader = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    reader.add_argument('shapes', nargs='+')
    reader.add_argument('--body', choices=('cells', 'uniform', 'graded', 'contrast'), default='cells')
    reader.add_argument('--method', choices=('sparse_lu', 'multigrid_krylov'))
    reader.add_argument('--one', action='store_true', help='measure in this process and print JSON')
    asked = reader.parse_args()
    if asked.one:
        print(json.dumps(measure(tuple(map(int, asked.shapes[0].split('x'))), asked.body, asked.method)))
    else:
        for text in asked.shapes:
            done = subprocess.run([sys.executable, __file__, '--one', '--body', asked.body, *(['--method', asked.method] if asked.method else []), text], capture_output=True, text=True)
            row = json.loads(done.stdout) if done.returncode == 0 else {'failed': (done.stderr.strip().splitlines() or ['exit ' + str(done.returncode)])[-1]}
            print(text.ljust(12), asked.body.ljust(9), '  '.join(k + ' ' + (format(v, '.3g') if isinstance(v, float) else str(v)) for k, v in row.items()), flush=True)
