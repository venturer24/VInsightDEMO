import json
import logging
import os
import re
import time

from ai.context_builder import build_ai_context
from ai.conversation import normalize_history
from ai.langflow_client import LangflowError, friendly_model_error, run_flow
from ai.prompts import SYSTEM_PROMPT
from ai.response_validator import validate_and_normalize, verify_numbers

logger = logging.getLogger(__name__)

# Context yang dikirim ke Gemini dibatasi supaya biaya/latensi tetap terkendali.
# Validator tetap menggunakan context penuh dari database.
MAX_PRODUK = 30
MAX_REKOMENDASI = 5
MAX_RIWAYAT = 3
MAX_HISTORY = 4
MAX_QUESTION_CHARS = 500
MAX_FLOW_INPUT_CHARS = 30000


def _as_text(value):
    """Ubah nilai output Langflow menjadi string.

    Selain string biasa, dukung daftar "content part" (mis. [{"text": "..."}])
    yang bisa dihasilkan model Gemini.
    """
    if isinstance(value, str):
        return value if value.strip() else None
    if isinstance(value, list):
        parts = []
        for part in value:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        joined = "".join(parts)
        return joined if joined.strip() else None
    return None


def _extract_text(payload):
    if isinstance(payload, str):
        return payload
    if not isinstance(payload, dict):
        return ""

    def _first_str(*values):
        for v in values:
            text = _as_text(v)
            if text:
                return text
        return None

    for run in payload.get("outputs") or []:
        if not isinstance(run, dict):
            continue
        for comp in run.get("outputs") or []:
            if not isinstance(comp, dict):
                continue
            results = comp.get("results") or {}
            message = results.get("message") if isinstance(results, dict) else None
            if isinstance(message, str):
                message = {"text": message}
            message = message if isinstance(message, dict) else {}
            data = message.get("data") if isinstance(message.get("data"), dict) else {}

            out_msg = (comp.get("outputs") or {}).get("message") if isinstance(comp.get("outputs"), dict) else None
            out_msg = out_msg.get("message") if isinstance(out_msg, dict) else out_msg
            artifacts = comp.get("artifacts") if isinstance(comp.get("artifacts"), dict) else {}
            msgs = comp.get("messages") if isinstance(comp.get("messages"), list) else []
            first_msg = msgs[0].get("message") if msgs and isinstance(msgs[0], dict) else None

            text = _first_str(
                message.get("text"), data.get("text"), out_msg,
                artifacts.get("message"), first_msg,
            )
            if text:
                return text

    for key in ("text", "message", "output", "result"):
        text = _as_text(payload.get(key))
        if text:
            return text
    # Payload yang sudah berbentuk jawaban VInsight boleh dipakai apa adanya.
    # Selain itu kembalikan kosong, jangan meng-dump seluruh payload Langflow
    # karena akan terbaca sebagai "JSON valid" tetapi tanpa field 'answer'.
    if "answer" in payload:
        return json.dumps(payload, ensure_ascii=False)
    return ""


_TRAILING_COMMA = re.compile(r",\s*([}\]])")


def _loads_dict(text):
    """json.loads yang hanya menerima object; toleran terhadap koma berlebih di akhir."""
    for candidate in (text, _TRAILING_COMMA.sub(r"\1", text)):
        try:
            value = json.loads(candidate, strict=False)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    return None


def _first_json_object(text):
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    value = _loads_dict(text[start:i + 1])
                    if value is not None:
                        return value
                    break
        start = text.find("{", start + 1)
    return None


def _salvage_answer(text):
    """Selamatkan field 'answer' dari JSON yang terpotong atau rusak.

    Terjadi pada jawaban panjang: output dipotong batas token model, atau ada
    tanda kutip yang tidak di-escape. Hanya 'answer' yang diambil; field lain
    (facts, id) dikosongkan oleh validator sehingga tetap aman.
    """
    m = re.search(r'"answer"\s*:\s*"', text or "")
    if not m:
        return None
    body = text[m.end():]
    # Berhenti di awal field berikutnya bila ada; jika tidak, ambil sampai akhir.
    nxt = re.search(r'"\s*,\s*"(?:facts|related_products|recommendation_ids|confidence_note)"\s*:', body)
    if nxt:
        body = body[:nxt.start()]
    else:
        body = re.sub(r'"?\s*}?\s*$', "", body)
    body = body.replace('\\n', "\n").replace('\\"', '"').strip()
    if len(body) < 20:
        return None
    intent = re.search(r'"intent"\s*:\s*"([A-Z_]+)"', text)
    return {"intent": intent.group(1) if intent else "UNKNOWN", "answer": body,
            "facts": [], "related_products": [], "recommendation_ids": [],
            "confidence_note": "Jawaban AI terpotong; sebagian data pendukung tidak ditampilkan."}


def _parse_json(text):
    text = (text or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()
    value = _loads_dict(text)
    if value is not None:
        return value
    value = _first_json_object(text)
    if value is not None:
        return value
    return _salvage_answer(text)


def _slim_context(ctx):
    """Buat context minimum untuk LLM; context penuh tetap dipakai validator."""
    def nama(p):
        return p.get("nama") if isinstance(p, dict) else p

    # Hanya kirim field yang dibutuhkan untuk menjawab pertanyaan bisnis.
    bundling = []
    for r in (ctx.get("rekomendasi_bundling") or [])[:MAX_REKOMENDASI]:
        bundling.append({
            "id": r.get("rekomendasi_id"),
            "produk": [nama(p) for p in r.get("produk", [])],
            "support": r.get("support"),
            "confidence": r.get("confidence"),
            "lift": r.get("lift"),
            "harga_bundle": r.get("harga_bundle"),
        })

    promo = []
    for r in (ctx.get("rekomendasi_promo") or [])[:MAX_REKOMENDASI]:
        p = r.get("produk") or {}
        promo.append({
            "id": r.get("rekomendasi_id"),
            "produk": p.get("nama"),
            "harga_jual": p.get("harga_jual"),
            "alasan": r.get("alasan"),
            "penurunan_persen": r.get("penurunan_persen"),
            "diskon_persen": r.get("diskon_persen_usulan"),
            "harga_setelah_diskon": r.get("harga_setelah_diskon"),
        })

    riwayat = []
    for it in ((ctx.get("efektivitas_promo") or {}).get("items") or [])[:MAX_RIWAYAT]:
        riwayat.append({
            "jenis": it.get("jenis"),
            "produk": it.get("produk"),
            "omzet_persen": it.get("perubahan_omzet_persen"),
            "profit_persen": it.get("perubahan_profit_persen"),
        })

    umkm = ctx.get("umkm") or {}
    products = (ctx.get("produk") or {}).get("items", [])
    return {
        "umkm": {
            "nama": umkm.get("nama_usaha"),
            "kategori": umkm.get("kategori"),
            "margin_minimum_persen": umkm.get("margin_minimum_persen"),
        },
        "produk": [
            {
                "nama": p.get("nama"),
                "harga_jual": p.get("harga_jual"),
                "margin_persen": p.get("margin_persen"),
            }
            for p in products[:MAX_PRODUK]
        ],
        "penjualan": {
            "periode": (ctx.get("penjualan") or {}).get("periode"),
            "jumlah_transaksi": (ctx.get("penjualan") or {}).get("jumlah_transaksi", 0),
            "total_qty": (ctx.get("penjualan") or {}).get("total_qty", 0),
            "omzet": (ctx.get("penjualan") or {}).get("omzet", 0),
            "profit": (ctx.get("penjualan") or {}).get("profit", 0),
            "margin_persen": (ctx.get("penjualan") or {}).get("margin_persen", 0),
        },
        "rekomendasi_bundling": bundling,
        "rekomendasi_promo": promo,
        "riwayat_promo": riwayat,
    }


def _compact(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _flow_tweaks():
    key = os.getenv("LANGFLOW_SYSTEM_PROMPT_TWEAK_KEY", "").strip()
    return {key: SYSTEM_PROMPT} if key else None


def _invalid_answer_message(raw_text):
    """Pesan untuk jawaban model yang tidak bisa diproses sebagai JSON."""
    text = (raw_text or "").strip()
    if not text:
        return (
            "Gemini tidak mengembalikan jawaban. Kemungkinan diblokir filter "
            "keamanan atau kuota habis. Coba ulangi."
        )
    lowered = text.lower()
    # Klasifikasi hanya untuk teks yang tampak seperti pesan error, supaya
    # jawaban biasa yang kebetulan memuat kata seperti "quota" tidak salah baca.
    if len(text) < 1000 and ("error" in lowered or "exception" in lowered):
        friendly = friendly_model_error(text)
        if friendly:
            return friendly
    return "AI belum memberi jawaban yang valid. Coba ulangi atau perpendek pertanyaan."


def _plain_text_answer(raw_text, context):
    """Pakai jawaban teks biasa dari model bila bukan JSON.

    Playground Langflow menampilkan jawaban prosa, sedangkan VInsight menuntut
    JSON. Jika flow belum dipaksa mengeluarkan JSON, jawaban prosa yang sah
    jangan dibuang ke mode ringkas. Teks yang tampak seperti pesan error atau
    JSON yang terpotong tetap ditolak (return None).
    """
    text = (raw_text or "").strip()
    if not text or text.startswith(("{", "```")):
        return None
    if len(text) < 1000 and friendly_model_error(text) and (
        "error" in text.lower() or "exception" in text.lower()
    ):
        return None

    text = text.replace("**", "").replace("__", "")
    lowered = text.lower()

    names = [
        str(p.get("nama", "")).strip()
        for p in (context.get("produk") or {}).get("items", [])
    ]
    related = [n for n in dict.fromkeys(names) if n and n.lower() in lowered]

    rec_ids = []
    for r in context.get("rekomendasi_bundling") or []:
        produk = [x.get("nama", "") for x in r.get("produk", []) if x.get("nama")]
        if produk and all(n.lower() in lowered for n in produk) and r.get("rekomendasi_id") is not None:
            rec_ids.append(str(r["rekomendasi_id"]))
    for r in context.get("rekomendasi_promo") or []:
        n = (r.get("produk") or {}).get("nama", "")
        if n and n.lower() in lowered and r.get("rekomendasi_id") is not None:
            rec_ids.append(str(r["rekomendasi_id"]))

    intent = "GENERAL_DATA_QUERY"
    if "bundl" in lowered or "paket" in lowered:
        intent = "BUNDLE_QUERY"
    elif "promo" in lowered or "diskon" in lowered:
        intent = "PROMOTION_QUERY"

    result = validate_and_normalize({
        "intent": intent,
        "answer": text,
        "related_products": related,
        "recommendation_ids": rec_ids,
        "confidence_note": "",
    }, context)
    ok, tak_cocok = verify_numbers([text], context)
    result["grounding"]["numbers_verified"] = ok
    result["grounding"]["numbers_unverified"] = tak_cocok[:5]
    result["grounding"]["plain_text"] = True
    return result


def ask_vinsight_ai(umkm, question, days=30, history=None):
    question = (question or "").strip()
    if not question:
        raise ValueError("Pertanyaan tidak boleh kosong.")
    if len(question) > MAX_QUESTION_CHARS:
        raise ValueError(f"Pertanyaan terlalu panjang. Maksimal {MAX_QUESTION_CHARS} karakter.")

    context = build_ai_context(umkm, days=days)
    normalized_history = normalize_history(history, limit=MAX_HISTORY)
    slim = _slim_context(context)

    # Bangun input secara langsung agar Langflow selalu menerima pertanyaan +
    # context VInsight dalam satu input_value. Tidak bergantung pada template
    # yang bisa menghilangkan atau salah memformat context.
    flow_input = (
        "PERTANYAAN PENGGUNA:\n"
        + question
        + "\n\nDATA VINSIGHT:\n"
        + _compact(slim)
    )

    if normalized_history:
        flow_input += "\n\nRIWAYAT TERAKHIR:\n" + _compact(normalized_history)

    # Guard agar prompt tidak diam-diam membesar jika data UMKM bertambah.
    if len(flow_input) > MAX_FLOW_INPUT_CHARS:
        logger.warning("AI context masih terlalu besar: %d karakter", len(flow_input))
        raise LangflowError(
            "Data yang dikirim ke AI terlalu besar. Coba pertanyaan yang lebih spesifik."
        )

    flow_id = os.getenv("LANGFLOW_FLOW_ID", "").strip()
    if not flow_id:
        raise LangflowError("LANGFLOW_FLOW_ID belum dikonfigurasi.")

    started = time.perf_counter()
    try:
        payload = run_flow(flow_id, flow_input, tweaks=_flow_tweaks())
    finally:
        logger.warning(
            "AI timing: input=%d karakter (~%d token), lama=%.1f detik",
            len(flow_input), len(flow_input) // 3, time.perf_counter() - started,
        )

    raw_text = _extract_text(payload)
    parsed = _parse_json(raw_text)
    if parsed is None:
        logger.warning("Jawaban model bukan JSON. Awal jawaban: %r", raw_text[:500])
        plain = _plain_text_answer(raw_text, context)
        if plain is not None:
            logger.warning("Memakai jawaban teks biasa dari model (flow belum mengeluarkan JSON).")
            return plain
        raise LangflowError(_invalid_answer_message(raw_text))

    try:
        return validate_and_normalize(parsed, context)
    except ValueError as exc:
        raise LangflowError(f"Output AI gagal divalidasi: {exc}") from exc
