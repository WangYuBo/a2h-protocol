"""Protocol errors raise a stable machine-readable code."""


class ProtocolError(ValueError):
    """A schema or protocol rule violation."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.detail = message
