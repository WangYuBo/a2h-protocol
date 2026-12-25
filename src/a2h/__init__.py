"""A2H (Agent-to-Hiring) protocol reference implementation."""

from .errors import ProtocolError
from .schema import validate_intent, validate_message
from .session import validate_transcript

__version__ = "0.1.0"

__all__ = [
    "ProtocolError",
    "__version__",
    "validate_intent",
    "validate_message",
    "validate_transcript",
]
