"""Read-only promo/bundle impact tracking for AI and UI.

This module never decides whether a promotion succeeded. It only calculates
comparisons from recorded before/after values and labels the result as a
measured change, not causal proof.
"""
from extensions import db
import profit_promo
from models import (
    UMKM,
    RiwayatPromo,
    RiwayatPromoProduk,
    RekomendasiBundling,
    RekomendasiPromoProduk,
)
from ai.impact_metrics import percentage_change, descriptive_status


CATATAN_KAUSAL = "Perubahan sebelum/sesudah bukan bukti kausal bahwa promo menyebabkan perubahan."
CATATAN_BUNDLE = (
    "Jumlah transaksi menghitung transaksi yang memuat semua produk paket; omzet dan "
    "profit mencakup seluruh penjualan produk anggota paket, termasuk yang dibeli satuan."
)


def _harga_item(riwayat, total_hpp, margin_minimum):
    """Harga promo yang dicatat pengguna + hasil pemeriksaan terhadap modal/margin."""
    cek = profit_promo.periksa_harga_promo(riwayat.harga_promo, total_hpp, margin_minimum)
    return {
        "harga_promo": float(riwayat.harga_promo) if riwayat.harga_promo is not None else None,
        "status_harga": cek["status"] if cek else "tidak_dicatat",
        "margin_harga_promo_persen": round(cek["margin_persen"], 2) if cek and cek["margin_persen"] is not None else None,
    }


def _transaksi_item(riwayat):
    delta = percentage_change(riwayat.transaksi_before, riwayat.transaksi_after)
    return {
        "transaksi_before": riwayat.transaksi_before,
        "transaksi_after": riwayat.transaksi_after,
        "perubahan_transaksi_persen": delta,
        "status_transaksi": descriptive_status(delta, "transaksi"),
    }


def _bundle_item(riwayat, margin_minimum):
    r = riwayat.rekomendasi
    omzet_delta = percentage_change(riwayat.omzet_before, riwayat.omzet_after)
    profit_delta = percentage_change(riwayat.profit_before, riwayat.profit_after)
    return {
        "jenis": "bundling",
        "riwayat_id": riwayat.id,
        "rekomendasi_id": r.id,
        "produk": [p.nama for p in r.produk_list],
        "periode": {
            "mulai": riwayat.periode_mulai.isoformat(),
            "selesai": riwayat.periode_selesai.isoformat(),
        },
        "omzet_before": float(riwayat.omzet_before or 0),
        "omzet_after": float(riwayat.omzet_after or 0),
        "profit_before": float(riwayat.profit_before or 0),
        "profit_after": float(riwayat.profit_after or 0),
        "perubahan_omzet_persen": omzet_delta,
        "perubahan_profit_persen": profit_delta,
        "status_omzet": descriptive_status(omzet_delta, "omzet"),
        "status_profit": descriptive_status(profit_delta, "profit"),
        **_transaksi_item(riwayat),
        **_harga_item(riwayat, sum(float(p.hpp) for p in r.produk_list), margin_minimum),
        "catatan": CATATAN_KAUSAL + " " + CATATAN_BUNDLE,
    }


def _product_item(riwayat, margin_minimum):
    r = riwayat.rekomendasi_produk
    qty_delta = percentage_change(riwayat.qty_before, riwayat.qty_after)
    omzet_delta = percentage_change(riwayat.omzet_before, riwayat.omzet_after)
    profit_delta = percentage_change(riwayat.profit_before, riwayat.profit_after)
    return {
        "jenis": "promo_produk",
        "riwayat_id": riwayat.id,
        "rekomendasi_id": r.id,
        "produk": [r.produk.nama],
        "periode": {
            "mulai": riwayat.periode_mulai.isoformat(),
            "selesai": riwayat.periode_selesai.isoformat(),
        },
        "qty_before": int(riwayat.qty_before or 0),
        "qty_after": int(riwayat.qty_after or 0),
        "omzet_before": float(riwayat.omzet_before or 0),
        "omzet_after": float(riwayat.omzet_after or 0),
        "profit_before": float(riwayat.profit_before or 0),
        "profit_after": float(riwayat.profit_after or 0),
        "perubahan_qty_persen": qty_delta,
        "perubahan_omzet_persen": omzet_delta,
        "perubahan_profit_persen": profit_delta,
        "status_qty": descriptive_status(qty_delta, "qty"),
        "status_omzet": descriptive_status(omzet_delta, "omzet"),
        "status_profit": descriptive_status(profit_delta, "profit"),
        **_transaksi_item(riwayat),
        **_harga_item(riwayat, float(r.produk.hpp), margin_minimum),
        "catatan": CATATAN_KAUSAL,
    }


def build_promo_impact_context(umkm_id, limit=20):
    bundle_history = (
        RiwayatPromo.query.join(RekomendasiBundling)
        .filter(RekomendasiBundling.umkm_id == umkm_id)
        .order_by(RiwayatPromo.created_at.desc())
        .limit(limit)
        .all()
    )
    product_history = (
        RiwayatPromoProduk.query.join(RekomendasiPromoProduk)
        .filter(RekomendasiPromoProduk.umkm_id == umkm_id)
        .order_by(RiwayatPromoProduk.created_at.desc())
        .limit(limit)
        .all()
    )
    umkm = db.session.get(UMKM, umkm_id)
    margin_minimum = float(umkm.margin_minimum) if umkm is not None else 0.0
    items = (
        [_bundle_item(x, margin_minimum) for x in bundle_history]
        + [_product_item(x, margin_minimum) for x in product_history]
    )
    items.sort(key=lambda x: x["periode"]["selesai"], reverse=True)
    return {
        "jumlah_riwayat": len(items),
        "items": items[:limit],
        "aturan_interpretasi": {
            "gunakan_sebagai_perbandingan_deskriptif": True,
            "jangan_menyatakan_kausalitas": True,
            "jangan_mengklaim_promo_pasti_berhasil": True,
            "profit_dan_omzet_harus_dibaca_terpisah": True,
            "jumlah_transaksi_dibaca_bersama_omzet_dan_profit": True,
            "harga_promo_di_bawah_margin_harus_disebut": True,
        },
    }
