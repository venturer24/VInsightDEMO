"""Jawaban cadangan (tanpa LLM) saat AI/Langflow/Gemini tidak tersedia.

Seluruh isi dibangun langsung dari data database (context VInsight), jadi tidak
ada angka karangan. Hasilnya berbentuk sama dengan jawaban AI normal, ditambah
`"fallback": True` supaya UI menampilkan "Mode ringkas".
"""

MAX_ITEM = 3


def _rp(nilai):
    try:
        return "Rp " + f"{float(nilai):,.0f}".replace(",", ".")
    except (TypeError, ValueError):
        return "Rp 0"


def _persen(pecahan):
    """0.256 -> '25,6%' (support/confidence disimpan sebagai pecahan)."""
    try:
        return f"{float(pecahan) * 100:.1f}".replace(".", ",") + "%"
    except (TypeError, ValueError):
        return "-"


def _angka(nilai, desimal=2):
    try:
        return f"{float(nilai):.{desimal}f}".replace(".", ",")
    except (TypeError, ValueError):
        return "-"


def build_fallback_answer(context):
    bundling = (context.get("rekomendasi_bundling") or [])[:MAX_ITEM]
    promo = (context.get("rekomendasi_promo") or [])[:MAX_ITEM]

    facts, related, rec_ids = [], [], []
    bagian = []

    if bundling:
        baris = []
        for r in bundling:
            nama = [p.get("nama") for p in r.get("produk", []) if p.get("nama")]
            judul = " + ".join(nama) or "Bundling"
            baris.append(judul)
            facts.append(
                f"Bundling {judul}: harga bundle {_rp(r.get('harga_bundle'))}, "
                f"confidence {_persen(r.get('confidence'))}, lift {_angka(r.get('lift'))}"
            )
            related.extend(nama)
            if r.get("rekomendasi_id") is not None:
                rec_ids.append(str(r["rekomendasi_id"]))
        bagian.append("Bundling: " + "; ".join(baris))

    if promo:
        baris = []
        for r in promo:
            p = r.get("produk") or {}
            nama = p.get("nama")
            if not nama:
                continue
            baris.append(f"{nama} (diskon usulan {_angka(r.get('diskon_persen_usulan'), 1)}%)")
            facts.append(
                f"Promo {nama}: penjualan turun {_angka(r.get('penurunan_persen'), 1)}%, "
                f"harga setelah diskon {_rp(r.get('harga_setelah_diskon'))}"
            )
            related.append(nama)
            if r.get("rekomendasi_id") is not None:
                rec_ids.append(str(r["rekomendasi_id"]))
        if baris:
            bagian.append("Promo: " + "; ".join(baris))

    penjualan = context.get("penjualan") or {}
    if penjualan.get("jumlah_transaksi"):
        facts.append(
            f"Penjualan periode ini: {penjualan.get('jumlah_transaksi')} transaksi, "
            f"omzet {_rp(penjualan.get('omzet'))}, profit {_rp(penjualan.get('profit'))}"
        )

    if bagian:
        answer = "Rekomendasi teratas saat ini. " + ". ".join(bagian) + "."
    else:
        answer = (
            "Belum ada rekomendasi bundling atau promo yang tersimpan. "
            "Jalankan analisis dulu dari menu Analisis, lalu tanyakan lagi."
        )

    produk_katalog = (context.get("produk") or {}).get("items", [])
    return {
        "intent": "GENERAL_DATA_QUERY",
        "answer": answer,
        "facts": facts[:8],
        "related_products": list(dict.fromkeys(related)),
        "recommendation_ids": rec_ids,
        "confidence_note": "Mode ringkas: dibuat langsung dari data VInsight tanpa AI.",
        "fallback": True,
        "grounding": {
            "validated": True,
            "source": "database",
            "numbers_verified": True,
            "catalog_products": len(produk_katalog),
        },
    }
