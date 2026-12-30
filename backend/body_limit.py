"""A limit for the size of a request body, applied before the body is decoded.

`BodyLimit(app, {'/prefix/': bytes})` reads the body of a matching request up to its limit and answers 413 beyond it,
also when the client declares no length or a false one. The admitted body is then given to the application as it came.
"""
from starlette.responses import JSONResponse


class BodyLimit:
    def __init__(self, app, limits):
        self.app, self.limits = app, limits

    async def __call__(self, scope, receive, send):
        most = next((n for prefix, n in self.limits.items() if scope['path'].startswith(prefix)), None) if scope['type'] == 'http' else None
        if most is None:
            return await self.app(scope, receive, send)
        declared = next((v for k, v in scope['headers'] if k == b'content-length'), b'')
        held, size, excess = [], 0, declared.isdigit() and (len(declared) > 15 or int(declared) > most)
        while not excess:
            message = await receive()
            held.append(message)
            size += len(message.get('body', b''))
            excess = size > most
            if message['type'] != 'http.request' or not message.get('more_body'):
                break
        if excess:
            text = f'The request is larger than {most // 2 ** 20} MB.'
            answer = JSONResponse({'detail': {'message': text, 'diagnostics': [{'code': 'request_too_large', 'path': 'body', 'message': text}]}}, 413)
            return await answer(scope, receive, send)

        async def replay():
            return held.pop(0) if held else await receive()
        await self.app(scope, replay, send)
