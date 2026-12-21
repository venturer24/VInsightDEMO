"""Diagnostics for the VInsight -> Langflow -> Gemini integration.

This module never exposes API keys. It only reports safe configuration state and
can perform an authenticated application-level probe through Langflow.
"""
import os
import time

from ai.langflow_client import LangflowError, get_timeout_seconds, run_flow


def configuration_status():
    base_url = os.getenv("LANGFLOW_BASE_URL", "http://localhost:7860").rstrip("/")
    flow_id = os.getenv("LANGFLOW_FLOW_ID", "").strip()
    api_key = os.getenv("LANGFLOW_API_KEY", "").strip()
    return {
        "base_url": base_url,
        "flow_configured": bool(flow_id),
        "api_key_configured": bool(api_key),
        "timeout_seconds": get_timeout_seconds(),
    }


def probe_flow():
    status = configuration_status()
    if not status["flow_configured"]:
        return {"ok": False, "stage": "configuration", "error": "LANGFLOW_FLOW_ID belum dikonfigurasi."}

    probe = (
        "Return ONLY valid JSON with this exact shape: "
        '{"ok":true,"message":"VInsight integration probe"}. '
        "Do not add markdown."
    )
    started = time.perf_counter()
    try:
        payload = run_flow(os.getenv("LANGFLOW_FLOW_ID"), probe, timeout=min(status["timeout_seconds"], 30))
    except LangflowError as exc:
        return {
            "ok": False,
            "stage": "langflow",
            "error": str(exc),
            "latency_ms": round((time.perf_counter() - started) * 1000),
        }

    return {
        "ok": True,
        "stage": "langflow",
        "latency_ms": round((time.perf_counter() - started) * 1000),
        "response_received": payload is not None,
    }
