"""Cek koneksi VInsight -> Langflow -> Ollama, tahap demi tahap.

Jalankan dari folder VInsight:   python scripts/check_ai.py
"""
import json, os, sys
import requests
from dotenv import load_dotenv

load_dotenv()
OLLAMA = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/")
MODEL = os.getenv("OLLAMA_MODEL", "granite4.1:3b")
LF = os.getenv("LANGFLOW_BASE_URL", "http://localhost:7860").rstrip("/")
KEY = os.getenv("LANGFLOW_API_KEY", "").strip()
FLOW = os.getenv("LANGFLOW_FLOW_ID", "").strip()

def ok(m): print(f"  [OK]    {m}")
def bad(m, hint=""):
    print(f"  [GAGAL] {m}")
    if hint: print(f"          -> {hint}")
    sys.exit(1)

print("1) Ollama")
try:
    tags = requests.get(f"{OLLAMA}/api/tags", timeout=5).json()
    names = [m["name"] for m in tags.get("models", [])]
    ok(f"Ollama aktif di {OLLAMA}")
except Exception as e:
    bad(f"Ollama tidak terjangkau ({e})", "jalankan: ollama serve")
if not any(n == MODEL or n.startswith(MODEL) for n in names):
    bad(f"Model {MODEL} belum ada. Terpasang: {names or '-'}", f"jalankan: ollama pull {MODEL}")
ok(f"Model {MODEL} tersedia")

print("2) Langflow")
try:
    requests.get(f"{LF}/health", timeout=5).raise_for_status()
    ok(f"Langflow aktif di {LF}")
except Exception as e:
    bad(f"Langflow tidak terjangkau ({e})", "jalankan: langflow run")

print("3) Konfigurasi .env")
if not FLOW: bad("LANGFLOW_FLOW_ID kosong", "isi dengan ID flow (lihat panduan)")
ok(f"FLOW_ID = {FLOW}")
if not KEY: bad("LANGFLOW_API_KEY kosong", "Langflow 1.5+ wajib API key: Settings > Langflow API Keys > Add New")
ok("API key terisi")

print("4) Jalankan flow")
try:
    r = requests.post(
        f"{LF}/api/v1/run/{FLOW}",
        headers={"Content-Type": "application/json", "x-api-key": KEY},
        json={"input_value": 'Balas HANYA JSON: {"intent":"GENERAL_DATA_QUERY","answer":"halo","facts":[],"related_products":[],"recommendation_ids":[],"confidence_note":""}',
              "input_type": "chat", "output_type": "chat"},
        timeout=int(os.getenv("LANGFLOW_TIMEOUT_SECONDS", "120")),
    )
except Exception as e:
    bad(f"Request gagal ({e})")
if r.status_code in (401, 403): bad(f"Ditolak ({r.status_code})", "API key salah/kedaluwarsa")
if r.status_code == 404: bad("Flow tidak ditemukan (404)", "FLOW_ID salah")
if r.status_code >= 400: bad(f"HTTP {r.status_code}: {r.text[:300]}")
ok("Flow berjalan")

print("5) Parsing jawaban")
sys.path.insert(0, os.getcwd())
from ai.assistant_service import _extract_text, _parse_json
text = _extract_text(r.json())
print("  Jawaban mentah:", text[:300].replace("\n", " "))
parsed = _parse_json(text)
if parsed is None or "answer" not in parsed:
    bad("Jawaban belum berupa JSON dengan field 'answer'",
        "cek Prompt Template + suhu 0.1; pastikan model diminta keluarkan JSON murni")
ok("JSON valid, integrasi siap dipakai")
print("\nSemua tahap lulus. Jalankan: python app.py lalu buka /api/ai/")
