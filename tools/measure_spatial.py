"""Time and memory of the spatial solution by mesh size (F7).

    python tools/measure_spatial.py 100x100 300x300 24x24x24

Each mesh is one solve with random coefficients over two decades, in its own process so that the peak memory is its own.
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


def measure(shape):
    import numpy as np

    from core.spatial import finite_volume, linear
    from core.spatial.finite_volume import Coefficients
    from core.spatial.structured import Grid, to_mesh
    before, spent = peak_memory(), {'matrix': 0.0, 'factor': 0.0, 'substitutions': 0.0}

    def timed(name, action):
        def run(*arguments):
            start = time.perf_counter()
            try:
                return action(*arguments)
            finally:
                spent[name] += time.perf_counter() - start
        return run
    factorize = linear.factorize
    linear.matrix_of = timed('matrix', linear.matrix_of)
    linear.factorize = lambda matrix: timed('substitutions', timed('factor', factorize)(matrix))
    grid = Grid(tuple(np.linspace(0, 1, n + 1) for n in shape), np.full(shape, -1))
    start = time.perf_counter()
    mesh = to_mesh(grid, [(str(a) + end, a, end) for a in range(len(shape)) for end in ('lower', 'upper')])
    built = time.perf_counter() - start
    diffusion = 10 ** np.random.default_rng(1).uniform(-1, 1, (1, mesh.cells))
    walls = np.ones((1, len(mesh.owner) - mesh.inner))
    data = Coefficients(diffusion, np.ones((1, mesh.cells)), np.zeros((1, 1, mesh.cells)), walls, 0 * walls, 300 * walls, diffusion[:, mesh.owner[mesh.inner:]])
    start = time.perf_counter()
    found = finite_volume.solve(mesh, data, ['u'])
    total = time.perf_counter() - start
    return {'cells': mesh.cells, 'mesh': built, **spent, 'rest': total - sum(spent.values()), 'total': built + total, 'MB': peak_memory() - before, 'balance': float(found.cell_balance[0])}


if __name__ == '__main__':
    if sys.argv[1] == '--one':
        print(json.dumps(measure(tuple(map(int, sys.argv[2].split('x'))))))
    else:
        for text in sys.argv[1:]:
            done = subprocess.run([sys.executable, __file__, '--one', text], capture_output=True, text=True)
            row = json.loads(done.stdout) if done.returncode == 0 else {'failed': (done.stderr.strip().splitlines() or ['exit ' + str(done.returncode)])[-1]}
            print(text.ljust(12), '  '.join(k + ' ' + (format(v, '.3g') if isinstance(v, float) else str(v)) for k, v in row.items()), flush=True)
