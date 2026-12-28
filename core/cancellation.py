"""Cooperative stop of a calculation nobody is waiting for any more.

A caller that can lose interest (an HTTP route whose client disconnected) runs
the calculation inside `stoppable(stop)`, where `stop()` answers whether to give
up. Long loops call `check()`: with no active scope it does nothing, so direct
callers, tests and run sessions are unaffected; when the stop is requested it
raises `Cancelled`. A check never reads or changes a numerical value.

`Cancelled` is a BaseException on purpose. The integrators and the lowering
treat an ordinary exception as a failed stage (shorter step) or as a located
rejection; a cancellation is neither and must reach the scope that asked for it.

The scope is a context variable: it belongs to one request, never to the
process, and a thread started elsewhere (run_session) does not inherit it.
"""
from contextlib import contextmanager
from contextvars import ContextVar

_STOP = ContextVar('calculation_stop', default=None)


class Cancelled(BaseException):
    """The calculation was abandoned; it has no result and is not an error of the model."""


def check():
    stop = _STOP.get()
    if stop is not None and stop():
        raise Cancelled('The calculation was cancelled.')


@contextmanager
def stoppable(stop):
    token = _STOP.set(stop)
    try:
        yield
    finally:
        _STOP.reset(token)
