"""Public URL helpers for VInsight EcoReceipt.

Priority:
1. PUBLIC_BASE_URL (recommended for production/custom domains)
2. Trusted forwarded host/proto (useful behind ngrok/reverse proxies)
3. Normal Flask request URL (local fallback)

Set TRUST_PROXY=1 only when the app is reached through a trusted proxy/tunnel.
"""
import os
from urllib.parse import urlsplit, urlunsplit

from flask import request, url_for


def _clean_base(value):
    value = (value or "").strip().rstrip("/")
    if not value:
        return None
    parsed = urlsplit(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return None
    # Base URL must not contain a path/query/fragment; this avoids malformed receipt URLs.
    return urlunsplit((parsed.scheme, parsed.netloc, "", "", ""))


def _proxy_trusted():
    return os.getenv("TRUST_PROXY", "0").strip().lower() in {"1", "true", "yes", "on"}


def public_base_url():
    configured = _clean_base(os.getenv("PUBLIC_BASE_URL"))
    if configured:
        return configured

    if _proxy_trusted():
        forwarded_host = request.headers.get("X-Forwarded-Host", "").split(",", 1)[0].strip()
        forwarded_proto = request.headers.get("X-Forwarded-Proto", "").split(",", 1)[0].strip().lower()
        if forwarded_host and forwarded_proto in {"http", "https"}:
            # Never accept an injected path/query; host is checked as a netloc by urlsplit.
            candidate = _clean_base(f"{forwarded_proto}://{forwarded_host}")
            if candidate:
                return candidate

    return request.host_url.rstrip("/")


def public_receipt_url(receipt_token):
    path = url_for("transaksi.receipt_public", receipt_token=receipt_token)
    return public_base_url() + path
