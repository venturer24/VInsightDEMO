"""Validation/grounding guard for VInsight AI responses.

The LLM is an explanation layer. This module makes sure it cannot reference
recommendation IDs or product names that are outside the active UMKM context.
"""

import re

ALLOWED_INTENTS = {
    "BUNDLE_QUERY",
    "PROMOTION_QUERY",
    "PRODUCT_ANALYSIS",
    "PRODUCT_COMPARISON",
    "BUSINESS_SUMMARY",
    "GENERAL_DATA_QUERY",
    "UNKNOWN",
}


def _strings(value):
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


# ---------------------------------------------------------------------------
# Verifikasi angka pada `facts`
# ---------------------------------------------------------------------------
# Angka yang disebut AI di `facts` dicocokkan dengan angka di context penuh
# (data database). Angka yang tidak ditemukan ditandai, bukan dihapus: UI
# menampilkan peringatan kecil supaya pengguna memeriksa ulang.

_ANGKA = re.compile(
    r"(?<![\w.,])(Rp\s*)?(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)"
    r"(?:\s*(%|persen|juta|jt|ribu|rb|miliar)(?![A-Za-z]))?(?![A-Za-z\d])",
    re.IGNORECASE,
)
_SKALA = {"juta": 1_000_000, "jt": 1_000_000, "ribu": 1_000, "rb": 1_000, "miliar": 1_000_000_000}
_KUNCI_ID = {"id", "rekomendasi_id", "produk_id", "umkm_id"}


def _kandidat_nilai(token):
    """Teks angka gaya Indonesia/Inggris -> list (nilai, jumlah_desimal)."""
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", token):  # 1.250.000 / 1.250,5
        utama = token.replace(".", "").replace(",", ".")
        desimal = len(token.split(",")[1]) if "," in token else 0
        return [(float(utama), desimal)]
    if "," in token:  # 12,5
        return [(float(token.replace(",", ".")), len(token.split(",")[1]))]
    if "." in token:
        depan, belakang = token.split(".")
        hasil = [(float(token), len(belakang))]
        if len(belakang) == 3 and len(depan) <= 3:  # "1.250" bisa berarti seribu dua ratus lima puluh
            hasil.append((float(depan + belakang), 0))
        return hasil
    return [(float(token), 0)]


def _kumpulkan_angka(node, hasil, kunci=""):
    if isinstance(node, bool) or kunci in _KUNCI_ID or kunci.endswith("_id"):
        return
    if isinstance(node, (int, float)):
        hasil.add(float(node))
    elif isinstance(node, str):
        for m in _ANGKA.finditer(node):  # angka di dalam teks, mis. tanggal periode
            for nilai, _ in _kandidat_nilai(m.group(2)):
                hasil.add(nilai)
    elif isinstance(node, dict):
        for k, v in node.items():
            _kumpulkan_angka(v, hasil, str(k))
    elif isinstance(node, (list, tuple)):
        hasil.add(float(len(node)))  # jumlah item (mis. "5 produk")
        for v in node:
            _kumpulkan_angka(v, hasil, kunci)


def _cocok(nilai, desimal, persen, skala, angka_context):
    if skala:  # "1,2 juta" hanya perkiraan -> toleransi 5%
        target = nilai * skala
        return any(abs(c - target) <= 0.05 * max(abs(c), 1) for c in angka_context)
    toleransi = 0.5 * 10 ** (-desimal) + 1e-9
    for c in angka_context:
        if abs(c - nilai) <= toleransi:
            return True
        if persen and abs(c * 100 - nilai) <= toleransi:  # 0.62 disajikan sebagai 62%
            return True
    return False


def verify_numbers(facts, context):
    """Return (semua_cocok: bool, daftar_angka_tak_cocok: list[str])."""
    angka_context = set()
    _kumpulkan_angka(context, angka_context)

    tak_cocok = []
    for fakta in facts:
        for m in _ANGKA.finditer(fakta):
            rp, token, akhiran = m.group(1), m.group(2), (m.group(3) or "").lower()
            persen = akhiran in ("%", "persen")
            skala = _SKALA.get(akhiran)
            kandidat = _kandidat_nilai(token)
            # Bilangan bulat kecil polos (urutan, "3 produk", tanggal) dan tahun diabaikan.
            nilai0, desimal0 = kandidat[0]
            if not (rp or persen or skala) and desimal0 == 0 and (nilai0 < 13 or 1900 <= nilai0 <= 2100):
                continue
            if not any(_cocok(n, d, persen, skala, angka_context) for n, d in kandidat):
                tak_cocok.append(m.group(0).strip())
    return (not tak_cocok), tak_cocok


def validate_and_normalize(response, context):
    if not isinstance(response, dict):
        raise ValueError("Output AI harus berupa object JSON.")

    intent = str(response.get("intent", "UNKNOWN")).strip().upper()
    if intent not in ALLOWED_INTENTS:
        intent = "UNKNOWN"

    answer = str(response.get("answer", "")).strip()
    if not answer:
        raise ValueError("Output AI tidak memiliki field 'answer'.")

    products = context.get("produk", {}).get("items", [])
    product_names = {str(p.get("nama", "")).strip() for p in products}
    product_names.discard("")

    valid_recommendation_ids = set()
    for collection_name in ("rekomendasi_bundling", "rekomendasi_promo"):
        for item in context.get(collection_name, []) or []:
            if item.get("rekomendasi_id") is not None:
                valid_recommendation_ids.add(str(item["rekomendasi_id"]))

    related_products = [name for name in _strings(response.get("related_products")) if name in product_names]

    recommendation_ids = []
    for value in response.get("recommendation_ids", []) if isinstance(response.get("recommendation_ids"), list) else []:
        value = str(value).strip()
        if value in valid_recommendation_ids:
            recommendation_ids.append(value)

    facts = _strings(response.get("facts"))[:8]
    confidence_note = str(response.get("confidence_note", "")).strip()
    numbers_verified, numbers_unverified = verify_numbers(facts, context)

    return {
        "intent": intent,
        "answer": answer,
        "facts": facts,
        "related_products": related_products,
        "recommendation_ids": recommendation_ids,
        "confidence_note": confidence_note,
        "grounding": {
            "validated": True,
            "catalog_products": len(product_names),
            "valid_recommendation_ids": len(valid_recommendation_ids),
            "numbers_verified": numbers_verified,
            "numbers_unverified": numbers_unverified[:5],
        },
    }
