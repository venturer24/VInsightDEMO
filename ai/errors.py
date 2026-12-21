"""Safe error helpers for the VInsight AI integration."""

import logging

from ai.langflow_client import LangflowError

logger = logging.getLogger(__name__)


def public_ai_error(exc):
    """Return a user-safe error message without exposing stack traces or secrets."""
    if isinstance(exc, ValueError):
        return str(exc)
    if isinstance(exc, LangflowError):
        return str(exc)
    logger.exception("VInsight AI integration error")
    return "AI sedang tidak dapat dihubungi. Periksa koneksi Langflow, konfigurasi flow, dan API key Gemini di Langflow."
