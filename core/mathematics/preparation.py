"""Request-local optimization policy, independent of physics and numerical models."""
from contextlib import contextmanager
from contextvars import ContextVar
import copy
import sympy as sp
from sympy.core.parameters import global_parameters

_enabled = ContextVar('preparation_cache_enabled', default=True)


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


def reuse_allowed():
    """Whether a finished result may be kept or served.

    SymPy's evaluation flags belong to one thread, but its internal cache is
    shared: with two threads under different flags a result can be computed
    from the other thread's terms. Nothing is reused under non-default flags.
    """
    return (enabled() and global_parameters.evaluate is True
            and global_parameters.distribute is True and global_parameters.exp_is_pow is False)


@contextmanager
def preparation_policy(*, cached):
    token = _enabled.set(bool(cached))
    try:
        yield
    finally:
        _enabled.reset(token)
