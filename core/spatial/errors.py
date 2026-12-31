"""One located refusal for every part of the spatial path."""


class SpatialError(ValueError):
    """``code`` is stable; ``path`` names the equation, side, quantity or recipe field."""

    def __init__(self, code, path, message):
        super().__init__(message)
        self.code = code
        self.path = path
        self.diagnostics = [{'code': code, 'path': path, 'message': message}]
