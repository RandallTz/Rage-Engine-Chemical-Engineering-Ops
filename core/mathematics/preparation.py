"""Request-local optimization policy, independent of physics and numerical models."""
from contextlib import contextmanager
from contextvars import ContextVar
import copy
import sympy as sp
from sympy.core.parameters import global_parameters

_enabled = ContextVar('preparation_cache_enabled', default=True)
_proofs = ContextVar('pure_proof_reuse', default=False)


def symbolic_context():
    """SymPy's process settings that can change the result of the same recorded operation."""
    return (frozenset(sp.assumptions.global_assumptions),global_parameters.evaluate,
            global_parameters.distribute,global_parameters.exp_is_pow)


def independent_graph(graph):
    """A graph copy that also owns the mutable source record of every node."""
    graph = copy.deepcopy(graph)
    for node in graph.nodes.values():
        if node.source is not None:
            node.source = copy.deepcopy(node.source)
    return graph


def enabled():
    return _enabled.get()


def proof_reuse():
    """Pure functions may reuse the answer to an identical question (core/mathematics/proofs.py)."""
    return _enabled.get() or _proofs.get()


@contextmanager
def preparation_policy(*, cached, proofs=False):
    """`cached=False` replays every operation. With `proofs=True` that replay still executes every
    operation and check, but an identical pure question (same expression, premises and SymPy
    context) is answered once. The plain uncached policy, the reference, reuses nothing."""
    token = _enabled.set(bool(cached))
    second = _proofs.set(bool(proofs))
    try:
        yield
    finally:
        _proofs.reset(second)
        _enabled.reset(token)
