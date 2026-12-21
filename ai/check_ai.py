"""Cek koneksi VInsight -> Langflow -> Gemini, tahap demi tahap.

Jalankan dari folder root project VINSIGHT:   python ai/check_ai.py

Model Gemini dan API key Google diatur di dalam flow Langflow (komponen
Google Generative AI), bukan di .env VInsight. Skrip ini hanya memeriksa sisi
VInsight: Langflow aktif, konfigurasi .env, flow bisa dijalankan, dan jawaban
bisa diproses.
"""
import os
import sys

import requests
from dotenv import load_dotenv

sys.path.insert(0, os.getcwd())
load_dotenv()

from ai.langflow_client import friendly_model_error, get_timeout_seconds  # noqa: E402

LF = os.getenv("LANGFLOW_BASE_URL", "http://localhost:7860").rstrip("/")
KEY = os.getenv("LANGFLOW_API_KEY", "").strip()
FLOW = os.getenv("LANGFLOW_FLOW_ID", "").strip()


def ok(m):
    print(f"  [OK]    {m}")


def bad(m, hint=""):
    print(f"  [GAGAL] {m}")
    if hint:
        print(f"          -> {hint}")
    sys.exit(1)


print("1) Langflow")
try:
    requests.get(f"{LF}/health", timeout=5).raise_for_status()
    ok(f"Langflow aktif di {LF}")
except Exception as e:
    bad(f"Langflow tidak terjangkau ({e})", "jalankan: langflow run, lalu cek LANGFLOW_BASE_URL")

print("2) Konfigurasi .env")
if not FLOW:
    bad("LANGFLOW_FLOW_ID kosong", "isi dengan ID flow dari Langflow")
ok(f"FLOW_ID = {FLOW}")
if not KEY:
    bad("LANGFLOW_API_KEY kosong", "Langflow 1.5+ wajib API key: Settings > Langflow API Keys > Add New")
ok("API key Langflow terisi")

print("3) Jalankan flow (memanggil Gemini)")
try:
    r = requests.post(
        f"{LF}/api/v1/run/{FLOW}",
        headers={"Content-Type": "application/json", "x-api-key": KEY},
        json={
            "input_value": 'Balas HANYA JSON: {"intent":"GENERAL_DATA_QUERY","answer":"halo","facts":[],"related_products":[],"recommendation_ids":[],"confidence_note":""}',
            "input_type": "chat",
            "output_type": "chat",
        },
        timeout=(10, get_timeout_seconds()),
    )
except requests.Timeout:
    bad(
        f"Tidak ada jawaban dalam {get_timeout_seconds()} detik",
        "cek koneksi internet server Langflow ke Gemini, atau naikkan LANGFLOW_TIMEOUT_SECONDS",
    )
except Exception as e:
    bad(f"Request gagal ({e})")
if r.status_code in (401, 403):
    bad(f"Ditolak ({r.status_code})", "LANGFLOW_API_KEY salah/kedaluwarsa")
if r.status_code == 404:
    bad("Flow tidak ditemukan (404)", "LANGFLOW_FLOW_ID salah")
if r.status_code >= 400:
    bad(f"HTTP {r.status_code}: {r.text[:300]}", friendly_model_error(r.text) or "cek log Langflow")
ok("Flow berjalan")

print("4) Parsing jawaban")
from ai.assistant_service import _extract_text, _parse_json  # noqa: E402

text = _extract_text(r.json())
print("  Jawaban mentah:", text[:300].replace("\n", " "))
if not text.strip():
    bad(
        "Gemini tidak mengembalikan teks",
        "kemungkinan diblokir filter keamanan atau kuota API key Gemini habis; cek log Langflow",
    )
parsed = _parse_json(text)
if parsed is None or "answer" not in parsed:
    bad(
        "Jawaban belum berupa JSON dengan field 'answer'",
        "cek Prompt/System Prompt di flow dan set temperature rendah (mis. 0.1); minta model mengeluarkan JSON murni",
    )
ok("JSON valid, integrasi siap dipakai")
print("\nSemua tahap lulus. Jalankan: python app.py lalu buka /api/ai/")
