from waktu import hari_ini_wib
from datetime import date, timedelta

from sqlalchemy import func

from extensions import db
from models import (
    Produk,
    Transaksi,
    TransaksiItem,
    RekomendasiBundling,
    RekomendasiPromoProduk,
)
from ai.impact_tracking import build_promo_impact_context


def _to_float(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _date_range(umkm_id, days=30):
    """Return available transaction range, capped by requested recent window."""
    max_date = db.session.query(func.max(Transaksi.tanggal)).filter(
        Transaksi.umkm_id == umkm_id
    ).scalar()
    if not max_date:
        return None, None
    start = max_date - timedelta(days=days - 1)
    min_date = db.session.query(func.min(Transaksi.tanggal)).filter(
        Transaksi.umkm_id == umkm_id,
        Transaksi.tanggal >= start,
        Transaksi.tanggal <= max_date,
    ).scalar()
    return min_date or start, max_date


def _product_context(umkm_id):
    products = Produk.query.filter_by(umkm_id=umkm_id).order_by(Produk.nama.asc()).all()
    return [
        {
            "id": p.id,
            "nama": p.nama,
            "kategori": p.kategori,
            "harga_jual": _to_float(p.harga_jual),
            "hpp": _to_float(p.hpp),
            "margin_persen": round(_to_float(p.margin_persen), 2),
        }
        for p in products
    ]


def _sales_summary(umkm_id, days=30):
    start, end = _date_range(umkm_id, days)
    if not start or not end:
        return {
            "periode": None,
            "jumlah_transaksi": 0,
            "total_qty": 0,
            "omzet": 0,
            "profit": 0,
        }

    transactions = Transaksi.query.filter(
        Transaksi.umkm_id == umkm_id,
        Transaksi.tanggal >= start,
        Transaksi.tanggal <= end,
    ).all()

    total_qty = (
        db.session.query(func.coalesce(func.sum(TransaksiItem.qty), 0))
        .join(Transaksi, TransaksiItem.transaksi_id == Transaksi.id)
        .filter(
            Transaksi.umkm_id == umkm_id,
            Transaksi.tanggal >= start,
            Transaksi.tanggal <= end,
        )
        .scalar()
        or 0
    )

    omzet = sum(_to_float(t.total) for t in transactions)
    profit = sum(_to_float(t.profit) for t in transactions)

    return {
        "periode": {
            "mulai": start.isoformat(),
            "selesai": end.isoformat(),
            "hari": days,
        },
        "jumlah_transaksi": len(transactions),
        "total_qty": int(total_qty),
        "omzet": round(omzet, 2),
        "profit": round(profit, 2),
        "margin_persen": round((profit / omzet * 100) if omzet else 0, 2),
    }


def _bundle_context(umkm_id, limit=20):
    recommendations = (
        RekomendasiBundling.query.filter_by(umkm_id=umkm_id)
        .order_by(RekomendasiBundling.lift.desc())
        .limit(limit)
        .all()
    )

    result = []
    for r in recommendations:
        products = r.produk_list
        harga_normal = sum(_to_float(p.harga_jual) for p in products)
        total_hpp = sum(_to_float(p.hpp) for p in products)
        harga_bundle = _to_float(r.harga_bundle)
        margin_bundle = ((harga_bundle - total_hpp) / harga_bundle * 100) if harga_bundle else 0

        result.append(
            {
                "rekomendasi_id": r.id,
                "produk": [
                    {
                        "id": p.id,
                        "nama": p.nama,
                        "harga_jual": _to_float(p.harga_jual),
                        "hpp": _to_float(p.hpp),
                        "margin_persen": round(_to_float(p.margin_persen), 2),
                    }
                    for p in products
                ],
                "support": _to_float(r.support),
                "confidence": _to_float(r.confidence),
                "lift": _to_float(r.lift),
                "harga_normal": round(harga_normal, 2),
                "harga_bundle": round(harga_bundle, 2),
                "margin_bundle_persen": round(margin_bundle, 2),
                "status": r.status,
            }
        )
    return result


def _promo_context(umkm_id, limit=20):
    recommendations = (
        RekomendasiPromoProduk.query.filter_by(umkm_id=umkm_id)
        .order_by(RekomendasiPromoProduk.penurunan_persen.desc())
        .limit(limit)
        .all()
    )

    result = []
    for r in recommendations:
        p = r.produk
        result.append(
            {
                "rekomendasi_id": r.id,
                "produk": {
                    "id": p.id,
                    "nama": p.nama,
                    "harga_jual": _to_float(p.harga_jual),
                    "hpp": _to_float(p.hpp),
                    "margin_persen": round(_to_float(p.margin_persen), 2),
                },
                "alasan": r.alasan,
                "hari_window": r.hari_window,
                "qty_periode_baru": r.qty_periode_baru,
                "qty_periode_sebelumnya": r.qty_periode_sebelumnya,
                "rata_rata_qty_produk_lain": _to_float(r.rata_rata_qty_produk_lain),
                "penurunan_persen": _to_float(r.penurunan_persen),
                "diskon_persen_usulan": _to_float(r.diskon_persen_usulan),
                "harga_setelah_diskon": _to_float(r.harga_setelah_diskon),
                "status": r.status,
            }
        )
    return result


def build_ai_context(umkm, days=30):
    """Build a safe, UMKM-scoped context for Langflow/Gemini.

    This function only reads existing VInsight data. It does not run Apriori,
    modify recommendations, or allow an LLM to query MySQL directly.
    """
    products = _product_context(umkm.id)
    return {
        "source": "VInsight",
        "schema_version": "1.1",
        "generated_at": hari_ini_wib().isoformat(),
        "umkm": {
            "id": umkm.id,
            "nama_usaha": umkm.nama_usaha,
            "kategori": umkm.kategori,
            "margin_minimum_persen": _to_float(umkm.margin_minimum),
            "paket": umkm.paket,
        },
        "produk": {
            "jumlah": len(products),
            "items": products,
        },
        "penjualan": _sales_summary(umkm.id, days=days),
        "rekomendasi_bundling": _bundle_context(umkm.id),
        "rekomendasi_promo": _promo_context(umkm.id),
        "efektivitas_promo": build_promo_impact_context(umkm.id),
        "aturan_ai": {
            "hanya_gunakan_data_yang_diberikan": True,
            "jangan_mengarang_angka": True,
            "jangan_mencampur_data_umkm": True,
            "produk_kandidat_hanya_dari_katalog_umkm": True,
        },
    }
