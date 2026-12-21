import json
import logging
import os

import requests

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 60


class LangflowError(RuntimeError):
    """Raised when Langflow (or the Gemini model behind it) fails or returns an invalid response."""


def _base_url():
    return os.getenv("LANGFLOW_BASE_URL", "http://localhost:7860").rstrip("/")


def _headers():
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    api_key = os.getenv("LANGFLOW_API_KEY", "").strip()
    if api_key:
        headers["x-api-key"] = api_key
    return headers


def get_timeout_seconds(timeout=None):
    """Read timeout in seconds, bounded to 15-180 (default 60).

    Gemini is a hosted model and normally answers in a few seconds, so the
    budget only needs to cover network latency and Langflow overhead.
    """
    raw = timeout if timeout is not None else os.getenv(
        "LANGFLOW_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS)
    )
    try:
        seconds = int(raw)
    except (TypeError, ValueError):
        seconds = DEFAULT_TIMEOUT_SECONDS
    return max(15, min(seconds, 180))


def _timeout(timeout=None):
    """Return a (connect, read) timeout tuple.

    A short connect timeout keeps a dead Langflow from consuming the whole
    read budget.
    """
    seconds = get_timeout_seconds(timeout)
    return min(10, seconds), seconds


# Pola error mentah dari Langflow/Gemini -> pesan ramah untuk pengguna.
# Urutan penting: yang pertama cocok dipakai.
_MODEL_ERROR_RULES = (
    (
        lambda t: any(k in t for k in (
            "api key not valid", "api_key_invalid", "invalid api key",
            "api key expired", "api key was reported", "permission denied",
            "permission_denied", "unauthenticated", "missing api key",
        )),
        "API key Gemini di Langflow tidak valid atau tidak punya izin. "
        "Periksa API key pada komponen Google Generative AI di flow.",
    ),
    (
        lambda t: any(k in t for k in (
            "resource_exhausted", "resource exhausted", "quota", "rate limit",
            "rate_limit", "too many requests", " 429",
        )),
        "Kuota atau batas permintaan Gemini sedang habis. Tunggu beberapa saat lalu coba lagi.",
    ),
    (
        lambda t: any(k in t for k in ("safety", "block_reason", "blocked", "prohibited")),
        "Gemini menolak menjawab karena filter keamanan. Coba ubah pertanyaan Anda.",
    ),
    (
        lambda t: "not found" in t and "model" in t,
        "Model Gemini yang dipilih di Langflow tidak ditemukan atau tidak didukung. "
        "Periksa nama model pada komponen Google Generative AI.",
    ),
    (
        lambda t: any(k in t for k in ("overloaded", "unavailable", "503", "high demand")),
        "Layanan Gemini sedang sibuk. Coba lagi beberapa saat lagi.",
    ),
    (
        lambda t: any(k in t for k in ("deadline exceeded", "timed out", "timeout")),
        "Gemini terlalu lama menjawab. Coba lagi.",
    ),
)


def friendly_model_error(text):
    """Petakan teks error mentah Langflow/Gemini ke pesan ramah, atau None."""
    lowered = (text or "").lower()
    if not lowered.strip():
        return None
    for matches, message in _MODEL_ERROR_RULES:
        if matches(lowered):
            return message
    return None


def _error_detail(response):
    """Ambil detail error dari response Langflow (dipakai untuk log & klasifikasi)."""
    try:
        body = response.json()
    except ValueError:
        return (response.text or "")[:1000]
    if isinstance(body, dict):
        body = body.get("detail") or body.get("message") or body
    if isinstance(body, (dict, list)):
        return json.dumps(body, ensure_ascii=False)[:1000]
    return str(body)[:1000]


def _http_error_message(response):
    status = response.status_code
    detail = _error_detail(response)
    # Detail lengkap hanya masuk log server, tidak dikirim ke browser.
    logger.warning("Langflow HTTP %s: %s", status, detail[:500])

    if status in (401, 403):
        return "Langflow menolak permintaan. LANGFLOW_API_KEY salah atau sudah kedaluwarsa."
    if status == 404:
        return "Flow Langflow tidak ditemukan. Periksa LANGFLOW_FLOW_ID."
    friendly = friendly_model_error(detail)
    if friendly:
        return friendly
    if status == 429:
        return "Terlalu banyak permintaan ke Langflow. Coba lagi sebentar lagi."
    if status >= 500:
        return (
            "Langflow atau model Gemini gagal memproses permintaan. "
            "Coba lagi; jika berulang, periksa log Langflow."
        )
    return f"Langflow menolak permintaan (HTTP {status})."


def run_flow(flow_id, input_value, *, timeout=None, tweaks=None):
    """Call a Langflow flow with a compact chat payload."""
    flow_id = (flow_id or os.getenv("LANGFLOW_FLOW_ID", "")).strip()
    if not flow_id:
        raise LangflowError("LANGFLOW_FLOW_ID belum dikonfigurasi.")

    input_value = (input_value or "").strip()
    if not input_value:
        raise LangflowError("Input Langflow kosong.")

    url = f"{_base_url()}/api/v1/run/{flow_id}"
    payload = {
        "input_value": input_value,
        "input_type": "chat",
        "output_type": "chat",
    }
    if tweaks:
        payload["tweaks"] = tweaks

    connect, read = _timeout(timeout)
    try:
        response = requests.post(
            url,
            json=payload,
            headers=_headers(),
            timeout=(connect, read),
        )
    except requests.ConnectTimeout as exc:
        logger.warning("Langflow connect timeout (%ss): %s", connect, exc)
        raise LangflowError(
            "Tidak dapat terhubung ke Langflow. "
            "Pastikan Langflow berjalan dan LANGFLOW_BASE_URL sudah benar."
        ) from exc
    except requests.Timeout as exc:
        logger.warning("Langflow read timeout (%ss)", read)
        raise LangflowError(
            f"Langflow/Gemini belum menjawab dalam {read} detik. "
            "Coba lagi; jika sering terjadi, periksa koneksi internet server "
            "atau naikkan LANGFLOW_TIMEOUT_SECONDS."
        ) from exc
    except requests.ConnectionError as exc:
        logger.warning("Langflow connection error: %s", exc)
        raise LangflowError(
            "Tidak dapat terhubung ke Langflow. "
            "Pastikan Langflow berjalan dan LANGFLOW_BASE_URL sudah benar."
        ) from exc
    except requests.RequestException as exc:
        logger.warning("Langflow request error: %s", exc)
        raise LangflowError("Gagal menghubungi Langflow. Coba lagi.") from exc

    if not response.ok:
        raise LangflowError(_http_error_message(response))

    try:
        return response.json()
    except ValueError as exc:
        raise LangflowError("Langflow mengembalikan response yang bukan JSON.") from exc
