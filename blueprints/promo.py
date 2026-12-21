from waktu import hari_ini_wib
import re
from datetime import date, datetime, timedelta

from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user

from extensions import db
from models import (
    RekomendasiBundling,
    RiwayatPromo,
    RekomendasiPromoProduk,
    RiwayatPromoProduk,
    Transaksi,
    TransaksiItem,
)
import profit_promo

promo_bp = Blueprint("promo", __name__)


def _window_before(periode_mulai, periode_selesai):
    """Window 'before' = sepanjang durasi promo, tepat sebelum periode_mulai
    (apple-to-apple, bukan minggu ramai vs minggu sepi). Dipakai baik saat
    riwayat baru dibuat maupun saat dihitung ulang, supaya konsisten."""
    durasi_hari = (periode_selesai - periode_mulai).days + 1
    tanggal_akhir_before = periode_mulai - timedelta(days=1)
    tanggal_awal_before = tanggal_akhir_before - timedelta(days=durasi_hari - 1)
    return tanggal_awal_before, tanggal_akhir_before


def _hitung_qty(umkm_id, produk_ids, tanggal_awal, tanggal_akhir):
    """Total qty terjual utk produk_ids tertentu dalam rentang tanggal (inklusif)."""
    items = (
        db.session.query(TransaksiItem)
        .join(Transaksi, TransaksiItem.transaksi_id == Transaksi.id)
        .filter(
            Transaksi.umkm_id == umkm_id,
            Transaksi.tanggal >= tanggal_awal,
            Transaksi.tanggal <= tanggal_akhir,
            TransaksiItem.produk_id.in_(produk_ids),
        )
        .all()
    )
    return sum(it.qty for it in items)


def _hitung_omzet_profit(umkm_id, produk_ids, tanggal_awal, tanggal_akhir):
    """Hitung total omzet & profit dari item transaksi (produk tertentu, UMKM tertentu)
    dalam rentang tanggal [tanggal_awal, tanggal_akhir] (inklusif)."""
    items = (
        db.session.query(TransaksiItem)
        .join(Transaksi, TransaksiItem.transaksi_id == Transaksi.id)
        .filter(
            Transaksi.umkm_id == umkm_id,
            Transaksi.tanggal >= tanggal_awal,
            Transaksi.tanggal <= tanggal_akhir,
            TransaksiItem.produk_id.in_(produk_ids),
        )
        .all()
    )
    omzet = sum(float(it.subtotal) for it in items)
    profit = sum(float(it.subtotal) - (it.qty * float(it.produk.hpp)) for it in items)
    return omzet, profit


def hitung_metrik_bundle(umkm_id, produk_ids, periode_mulai, periode_selesai):
    """Metrik sebelum/sesudah promo bundling.

    - transaksi: jumlah transaksi yang memuat SEMUA produk paket.
    - omzet/profit: seluruh penjualan produk anggota paket (termasuk yang dibeli
      satuan), jadi dibaca sebagai gambaran umum produk-produk tersebut."""
    awal_b, akhir_b = _window_before(periode_mulai, periode_selesai)
    omzet_before, profit_before = _hitung_omzet_profit(umkm_id, produk_ids, awal_b, akhir_b)
    omzet_after, profit_after = _hitung_omzet_profit(umkm_id, produk_ids, periode_mulai, periode_selesai)
    return {
        "transaksi_before": profit_promo.hitung_transaksi_bersama(umkm_id, produk_ids, awal_b, akhir_b),
        "transaksi_after": profit_promo.hitung_transaksi_bersama(umkm_id, produk_ids, periode_mulai, periode_selesai),
        "omzet_before": omzet_before,
        "omzet_after": omzet_after,
        "profit_before": profit_before,
        "profit_after": profit_after,
    }


def hitung_metrik_produk(umkm_id, produk_id, periode_mulai, periode_selesai):
    """Metrik sebelum/sesudah promo produk tunggal (qty, transaksi, omzet, profit)."""
    produk_ids = [produk_id]
    awal_b, akhir_b = _window_before(periode_mulai, periode_selesai)
    metrik = hitung_metrik_bundle(umkm_id, produk_ids, periode_mulai, periode_selesai)
    metrik["qty_before"] = _hitung_qty(umkm_id, produk_ids, awal_b, akhir_b)
    metrik["qty_after"] = _hitung_qty(umkm_id, produk_ids, periode_mulai, periode_selesai)
    return metrik


def terapkan_metrik(riwayat, metrik):
    """Isi kolom riwayat dari dict metrik. True bila ada nilai yang berubah.
    Perbandingan toleran supaya Decimal dari DB vs float hasil hitung tidak
    dianggap berbeda."""
    berubah = False
    for kolom, nilai in metrik.items():
        lama = getattr(riwayat, kolom)
        if lama is None or abs(float(lama) - float(nilai)) > 0.005:
            setattr(riwayat, kolom, nilai)
            berubah = True
    return berubah


def parse_harga(teks):
    """Ubah input harga ('15000', 'Rp 15.000', '15.000,50') jadi float.
    Kosong -> None. Tidak valid atau negatif -> ValueError."""
    teks = (teks or "").strip()
    if not teks:
        return None
    teks = re.sub(r"(?i)rp\.?|\s", "", teks)
    if "," in teks:
        teks = teks.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", teks):
        teks = teks.replace(".", "")
    nilai = float(teks)
    if nilai != nilai or nilai < 0 or nilai > 9_999_999_999:
        raise ValueError("harga di luar batas")
    return nilai


def cek_harga_riwayat(riwayat_list, total_hpp, margin_minimum):
    """{riwayat.id: hasil periksa_harga_promo} untuk ditampilkan di tabel riwayat."""
    return {
        r.id: profit_promo.periksa_harga_promo(r.harga_promo, total_hpp, margin_minimum)
        for r in riwayat_list
    }


def _parse_periode_dan_harga(redirect_endpoint, rekom_id):
    """Baca periode & harga promo dari form. Mengembalikan
    (mulai, selesai, harga, None) atau (None, None, None, response_redirect)."""
    kembali = redirect(url_for(redirect_endpoint, rekom_id=rekom_id))
    try:
        mulai = datetime.strptime(request.form.get("periode_mulai", "").strip(), "%Y-%m-%d").date()
        selesai = datetime.strptime(request.form.get("periode_selesai", "").strip(), "%Y-%m-%d").date()
    except ValueError:
        flash("Tanggal periode mulai/selesai tidak valid.", "danger")
        return None, None, None, kembali
    if selesai < mulai:
        flash("Periode selesai tidak boleh sebelum periode mulai.", "danger")
        return None, None, None, kembali
    try:
        harga = parse_harga(request.form.get("harga_promo"))
    except ValueError:
        flash("Harga promo tidak valid. Isi dengan angka rupiah atau kosongkan.", "danger")
        return None, None, None, kembali
    return mulai, selesai, harga, None


def _flash_hasil_simpan(periode_selesai, harga, total_hpp):
    """Pesan setelah riwayat tersimpan, termasuk peringatan bila harga promo
    yang dicatat berada di bawah modal / margin minimum."""
    cek = profit_promo.periksa_harga_promo(harga, total_hpp, current_user.umkm.margin_minimum)
    if cek and cek["status"] == profit_promo.HARGA_RUGI:
        flash(
            f"Peringatan: harga promo Rp {cek['harga_promo']:,.0f} berada di bawah modal "
            f"(Rp {cek['total_hpp']:,.0f}), jadi setiap penjualan merugi.".replace(",", "."),
            "danger",
        )
    elif cek and cek["status"] == profit_promo.HARGA_DI_BAWAH_MARGIN:
        flash(
            f"Peringatan: harga promo Rp {cek['harga_promo']:,.0f} memberi margin "
            f"{cek['margin_persen']:.1f}%, di bawah margin minimum usaha Anda "
            f"({cek['margin_minimum']:.1f}%). Harga minimum yang masih aman: "
            f"Rp {cek['harga_minimum']:,.0f}.".replace(",", "."),
            "warning",
        )
    if periode_selesai > hari_ini_wib():
        flash(
            "Promo berhasil dicatat. Promonya masih berjalan, jadi hasilnya akan terus "
            "diperbarui otomatis setiap kali halaman ini dibuka, sampai periode promo selesai.",
            "info",
        )
    else:
        flash("Riwayat efektivitas promo berhasil disimpan.", "success")


@promo_bp.route("/rekomendasi/<rekom_id>/promo/tambah", methods=["POST"])
@login_required
def tambah(rekom_id):
    rekom = RekomendasiBundling.query.filter_by(
        id=rekom_id, umkm_id=current_user.umkm_id
    ).first_or_404()

    if rekom.status != "aktif":
        flash("Hanya rekomendasi dengan status 'aktif' yang bisa dicatat efektivitas promonya.", "warning")
        return redirect(url_for("rekomendasi.detail", rekom_id=rekom.id))

    periode_mulai, periode_selesai, harga_promo, galat = _parse_periode_dan_harga(
        "rekomendasi.detail", rekom.id
    )
    if galat:
        return galat

    metrik = hitung_metrik_bundle(
        current_user.umkm_id, rekom.produk_ids, periode_mulai, periode_selesai
    )
    riwayat = RiwayatPromo(
        rekomendasi_id=rekom.id,
        periode_mulai=periode_mulai,
        periode_selesai=periode_selesai,
        harga_promo=harga_promo,
        **metrik,
    )
    db.session.add(riwayat)
    db.session.commit()

    total_hpp = sum(float(p.hpp) for p in rekom.produk_list)
    _flash_hasil_simpan(periode_selesai, harga_promo, total_hpp)
    return redirect(url_for("rekomendasi.detail", rekom_id=rekom.id, updated=riwayat.id))


@promo_bp.route("/promo/<riwayat_id>/hitung-ulang", methods=["POST"])
@login_required
def hitung_ulang(riwayat_id):
    riwayat = (
        RiwayatPromo.query.join(
            RekomendasiBundling, RiwayatPromo.rekomendasi_id == RekomendasiBundling.id
        )
        .filter(
            RiwayatPromo.id == riwayat_id,
            RekomendasiBundling.umkm_id == current_user.umkm_id,
        )
        .first_or_404()
    )
    rekom = riwayat.rekomendasi
    terapkan_metrik(
        riwayat,
        hitung_metrik_bundle(
            current_user.umkm_id, rekom.produk_ids, riwayat.periode_mulai, riwayat.periode_selesai
        ),
    )
    db.session.commit()

    flash("Data 'setelah promo' berhasil dihitung ulang.", "success")
    return redirect(url_for("rekomendasi.detail", rekom_id=rekom.id, updated=riwayat.id))


@promo_bp.route("/promo/<riwayat_id>/hapus", methods=["POST"])
@login_required
def hapus(riwayat_id):
    riwayat = (
        RiwayatPromo.query.join(
            RekomendasiBundling, RiwayatPromo.rekomendasi_id == RekomendasiBundling.id
        )
        .filter(
            RiwayatPromo.id == riwayat_id,
            RekomendasiBundling.umkm_id == current_user.umkm_id,
        )
        .first_or_404()
    )
    rekom_id = riwayat.rekomendasi_id
    periode = (
        f"{riwayat.periode_mulai.strftime('%d-%m-%Y')} sampai "
        f"{riwayat.periode_selesai.strftime('%d-%m-%Y')}"
    )
    db.session.delete(riwayat)
    db.session.commit()

    flash(f"Catatan hasil promo periode {periode} sudah dihapus.", "success")
    return redirect(url_for("rekomendasi.detail", rekom_id=rekom_id))


# --- Efektivitas rekomendasi promosi otomatis (produk tunggal, di luar bundling) ---

@promo_bp.route("/rekomendasi/promo-produk/<rekom_id>/promo/tambah", methods=["POST"])
@login_required
def produk_tambah(rekom_id):
    rekom = RekomendasiPromoProduk.query.filter_by(
        id=rekom_id, umkm_id=current_user.umkm_id
    ).first_or_404()

    if rekom.status != "aktif":
        flash("Hanya rekomendasi dengan status 'aktif' yang bisa dicatat efektivitas promonya.", "warning")
        return redirect(url_for("rekomendasi.promo_produk_detail", rekom_id=rekom.id))

    periode_mulai, periode_selesai, harga_promo, galat = _parse_periode_dan_harga(
        "rekomendasi.promo_produk_detail", rekom.id
    )
    if galat:
        return galat

    metrik = hitung_metrik_produk(
        current_user.umkm_id, rekom.produk_id, periode_mulai, periode_selesai
    )
    riwayat = RiwayatPromoProduk(
        rekomendasi_id=rekom.id,
        periode_mulai=periode_mulai,
        periode_selesai=periode_selesai,
        harga_promo=harga_promo,
        **metrik,
    )
    db.session.add(riwayat)
    db.session.commit()

    _flash_hasil_simpan(periode_selesai, harga_promo, float(rekom.produk.hpp))
    return redirect(url_for("rekomendasi.promo_produk_detail", rekom_id=rekom.id, updated=riwayat.id))


@promo_bp.route("/promo-produk/<riwayat_id>/hitung-ulang", methods=["POST"])
@login_required
def produk_hitung_ulang(riwayat_id):
    riwayat = (
        RiwayatPromoProduk.query.join(
            RekomendasiPromoProduk, RiwayatPromoProduk.rekomendasi_id == RekomendasiPromoProduk.id
        )
        .filter(
            RiwayatPromoProduk.id == riwayat_id,
            RekomendasiPromoProduk.umkm_id == current_user.umkm_id,
        )
        .first_or_404()
    )
    rekom = riwayat.rekomendasi_produk
    terapkan_metrik(
        riwayat,
        hitung_metrik_produk(
            current_user.umkm_id, rekom.produk_id, riwayat.periode_mulai, riwayat.periode_selesai
        ),
    )
    db.session.commit()

    flash("Data 'setelah promo' berhasil dihitung ulang.", "success")
    return redirect(url_for("rekomendasi.promo_produk_detail", rekom_id=rekom.id, updated=riwayat.id))


@promo_bp.route("/promo-produk/<riwayat_id>/hapus", methods=["POST"])
@login_required
def produk_hapus(riwayat_id):
    riwayat = (
        RiwayatPromoProduk.query.join(
            RekomendasiPromoProduk, RiwayatPromoProduk.rekomendasi_id == RekomendasiPromoProduk.id
        )
        .filter(
            RiwayatPromoProduk.id == riwayat_id,
            RekomendasiPromoProduk.umkm_id == current_user.umkm_id,
        )
        .first_or_404()
    )
    rekom_id = riwayat.rekomendasi_id
    periode = (
        f"{riwayat.periode_mulai.strftime('%d-%m-%Y')} sampai "
        f"{riwayat.periode_selesai.strftime('%d-%m-%Y')}"
    )
    db.session.delete(riwayat)
    db.session.commit()

    flash(f"Catatan hasil promo periode {periode} sudah dihapus.", "success")
    return redirect(url_for("rekomendasi.promo_produk_detail", rekom_id=rekom_id))
