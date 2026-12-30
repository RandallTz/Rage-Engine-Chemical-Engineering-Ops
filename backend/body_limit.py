"""A limit for the size of a request body, applied before the body is decoded.

`BodyLimit(app, {'/prefix/': bytes})` reads the body of a matching request up to its limit and answers 413 beyond it,
also when the client declares no length or a false one. The admitted body is then given to the application as it came.
An oversized body is read and thrown away before the answer, because a client that is still sending when the server
closes sees a broken connection and not the 413. Beyond `DISCARD` bytes the answer is given without waiting for the rest.
"""
from starlette.responses import JSONResponse


DISCARD = 512 * 2 ** 20


class BodyLimit:
    def __init__(self, app, limits):
        self.app, self.limits = app, limits

    async def __call__(self, scope, receive, send):
        most = next((n for prefix, n in self.limits.items() if scope['path'].startswith(prefix)), None) if scope['type'] == 'http' else None
        if most is None:
            return await self.app(scope, receive, send)
        declared = next((v for k, v in scope['headers'] if k == b'content-length'), b'')
        expected = (int(declared) if len(declared) < 16 else DISCARD + 1) if declared.isdigit() else 0
        held, size, excess = [], 0, expected > most
        while max(size, expected) <= DISCARD:
            message = await receive()
            size += len(message.get('body', b''))
            excess = excess or size > most
            held = [] if excess else [*held, message]
            if message['type'] != 'http.request' or not message.get('more_body'):
                break
        if excess:
            text = f'The request is larger than {most // 2 ** 20} MB.'
            answer = JSONResponse({'detail': {'message': text, 'diagnostics': [{'code': 'request_too_large', 'path': 'body', 'message': text}]}}, 413)
            return await answer(scope, receive, send)

        async def replay():
            return held.pop(0) if held else await receive()
        await self.app(scope, replay, send)
