"""Request-local optimization policy, independent of physics and numerical models."""
from contextlib import contextmanager
from contextvars import ContextVar
import copy
from functools import lru_cache, wraps
import sympy as sp
from sympy.core.parameters import global_parameters

_enabled = ContextVar('preparation_cache_enabled', default=True)
_proofs = ContextVar('pure_proof_reuse', default=False)


def symbolic_context():
    """SymPy's global assumptions, which can change the result of the same recorded operation."""
    return frozenset(sp.assumptions.global_assumptions)


def independent_graph(graph):
    """A graph copy that also owns the mutable source record of every node."""
    graph = copy.deepcopy(graph)
    for node in graph.nodes.values():
        if node.source is not None:
            node.source = copy.deepcopy(node.source)
    return graph


def enabled():
    return _enabled.get()


def default_flags():
    return (global_parameters.evaluate is True and global_parameters.distribute is True
            and global_parameters.exp_is_pow is False)


def proof_reuse():
    """Pure functions may reuse the answer to an identical question (core/mathematics/proofs.py)."""
    return default_flags() and (_enabled.get() or _proofs.get())


def reuse_allowed():
    """Whether a finished result may be kept or served.

    SymPy's evaluation flags belong to one thread, but its internal cache is
    shared: with two threads under different flags a result can be computed
    from the other thread's terms. Nothing is reused under non-default flags.
    """
    return enabled() and default_flags()


def reused(maxsize, replays=False):
    """`lru_cache` for a preparation function, bypassed under non-default SymPy flags.

    `replays`: the function replays recorded histories. Its result then also depends on the global
    assumptions, and the uncached policy computes it again.
    """
    def decorate(function):
        @lru_cache(maxsize=maxsize)
        def cached(context, *args):
            return function(*args)

        @wraps(function)
        def wrapper(*args):
            if not default_flags() or replays and not enabled():
                return function(*args)
            return cached(symbolic_context() if replays else None, *args)
        wrapper.cache_info, wrapper.cache_clear = cached.cache_info, cached.cache_clear
        return wrapper
    return decorate


@contextmanager
def preparation_policy(*, cached, proofs=False):
    """`cached=False` replays every operation. With `proofs=True` that replay still executes every
    operation and check, but an identical pure question (same expression, premises and SymPy
    context) is answered once. The plain uncached policy, the reference, replays and proves
    everything again; only the pure helpers under `reused` keep their values."""
    token = _enabled.set(bool(cached))
    second = _proofs.set(bool(proofs))
    try:
        yield
    finally:
        _proofs.reset(second)
        _enabled.reset(token)
