"""Routes whose calculation stops when the client leaves.

`cancellable_post(router, path)` registers an ordinary synchronous handler that
takes one JSON body. The handler runs in the worker thread FastAPI would have
used, inside a stop scope (core/cancellation.py); meanwhile the event loop waits
for the disconnect message of the connection and then requests the stop. The
handler itself is returned unchanged, so Python callers use it directly.
"""
import asyncio
import threading
from functools import wraps
from typing import Any

from anyio import to_thread
from fastapi import Body, Request, Response

from core.cancellation import Cancelled, stoppable

CLIENT_CLOSED_REQUEST = 499     # nobody receives it; it only labels the abandoned request in the log


async def _wait_for_disconnect(request, stop):
    # The body is already read, so the only message left is the disconnect.
    while (await request.receive())['type'] != 'http.disconnect':
        pass
    stop.set()


async def run_cancellable(request, call):
    """Run the blocking `call` in a worker thread; stop it when `request` is disconnected."""
    stop = threading.Event()

    def work():
        with stoppable(stop.is_set):
            try:
                return call()
            except Cancelled:
                return Response(status_code=CLIENT_CLOSED_REQUEST)

    watcher = asyncio.create_task(_wait_for_disconnect(request, stop))
    try:
        return await to_thread.run_sync(work, abandon_on_cancel=True)
    finally:
        stop.set()              # also when the server cancels this task: the thread must not outlive it
        watcher.cancel()


def cancellable_post(router, path, **options):
    def register(handler):
        # Name and text only: with the annotations or __wrapped__, FastAPI would read the handler's signature.
        @wraps(handler, assigned=('__module__', '__name__', '__qualname__', '__doc__'), updated=())
        async def endpoint(request: Request, body: Any = Body(...)):
            return await run_cancellable(request, lambda: handler(body))
        del endpoint.__wrapped__
        router.post(path, **options)(endpoint)
        return handler
    return register
