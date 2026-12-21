from waktu import hari_ini_wib
from datetime import date

from flask import Blueprint, render_template, redirect, url_for, flash, request
from sqlalchemy import inspect, text
from uuid import uuid4
from flask_login import login_required, current_user

from extensions import db
from models import RekomendasiBundling, RekomendasiBundlingItem, RiwayatPromo, RekomendasiPromoProduk, RiwayatPromoProduk
import profit_promo
from blueprints.promo import (
    hitung_metrik_bundle,
    hitung_metrik_produk,
    terapkan_metrik,
    cek_harga_riwayat,
)

rekomendasi_bp = Blueprint("rekomendasi", __name__)

STATUS_VALID = ("pending", "aktif", "ditolak")


def _redirect_setelah_status(default_endpoint):
    """Kembali ke halaman asal (misalnya kartu hasil analisis) kalau formulir
    mengirim 'next' berupa path lokal yang valid; kalau tidak, kembali ke
    halaman daftar rekomendasi seperti biasa."""
    tujuan = request.form.get("next")
    if tujuan and tujuan.startswith("/") and not tujuan.startswith("//"):
        return redirect(tujuan)
    return redirect(url_for(default_endpoint))


@rekomendasi_bp.route("/rekomendasi")
@login_required
def index():
    status_filter = request.args.get("status", "")
    query = RekomendasiBundling.query.filter_by(umkm_id=current_user.umkm_id)
    if status_filter in STATUS_VALID:
        query = query.filter_by(status=status_filter)
    daftar = query.order_by(RekomendasiBundling.lift.desc()).all()
    return render_template("rekomendasi_list.html", daftar=daftar, status_filter=status_filter)


@rekomendasi_bp.route("/rekomendasi/<rekom_id>")
@login_required
def detail(rekom_id):
    rekom = RekomendasiBundling.query.filter_by(
        id=rekom_id, umkm_id=current_user.umkm_id
    ).first_or_404()
    riwayat_list = (
        RiwayatPromo.query.filter_by(rekomendasi_id=rekom.id)
        .order_by(RiwayatPromo.periode_mulai.desc())
        .all()
    )
    total_hpp = sum(float(p.hpp) for p in rekom.produk_list)
    return render_template(
        "rekomendasi_detail.html",
        rekom=rekom,
        riwayat_list=riwayat_list,
        hari_ini=hari_ini_wib(),
        harga_usulan=rekom.harga_bundle,
        cek_harga=cek_harga_riwayat(riwayat_list, total_hpp, current_user.umkm.margin_minimum),
        harga_label=profit_promo.HARGA_LABEL,
        harga_badge=profit_promo.HARGA_BADGE,
        profit=profit_promo.evaluasi_rekomendasi_bundle(rekom),
        profit_label=profit_promo.BUNDLE_LABEL,
        profit_badge=profit_promo.BUNDLE_BADGE,
    )


@rekomendasi_bp.route("/rekomendasi/<rekom_id>/status", methods=["POST"])
@login_required
def ubah_status(rekom_id):
    rekom = RekomendasiBundling.query.filter_by(
        id=rekom_id, umkm_id=current_user.umkm_id
    ).first_or_404()

    status_baru = request.form.get("status")
    if status_baru not in STATUS_VALID:
        flash("Status tidak valid.", "danger")
        return _redirect_setelah_status("rekomendasi.index")

    rekom.status = status_baru
    db.session.commit()
    flash("Status rekomendasi diperbarui.", "success")
    return _redirect_setelah_status("rekomendasi.index")


# --- Rekomendasi promosi otomatis di luar bundling (mis. diskon produk lambat laku) ---

@rekomendasi_bp.route("/rekomendasi/promo-produk")
@login_required
def promo_produk_index():
    status_filter = request.args.get("status", "")
    query = RekomendasiPromoProduk.query.filter_by(umkm_id=current_user.umkm_id)
    if status_filter in STATUS_VALID:
        query = query.filter_by(status=status_filter)
    daftar = query.order_by(RekomendasiPromoProduk.penurunan_persen.desc()).all()
    return render_template(
        "rekomendasi_promo_list.html", daftar=daftar, status_filter=status_filter
    )


@rekomendasi_bp.route("/rekomendasi/promo-produk/<rekom_id>")
@login_required
def promo_produk_detail(rekom_id):
    rekom = RekomendasiPromoProduk.query.filter_by(
        id=rekom_id, umkm_id=current_user.umkm_id
    ).first_or_404()
    riwayat_list = (
        RiwayatPromoProduk.query.filter_by(rekomendasi_id=rekom.id)
        .order_by(RiwayatPromoProduk.periode_mulai.desc())
        .all()
    )
    return render_template(
        "rekomendasi_promo_detail.html",
        rekom=rekom,
        riwayat_list=riwayat_list,
        hari_ini=hari_ini_wib(),
        harga_usulan=rekom.harga_setelah_diskon,
        cek_harga=cek_harga_riwayat(
            riwayat_list, float(rekom.produk.hpp), current_user.umkm.margin_minimum
        ),
        harga_label=profit_promo.HARGA_LABEL,
        harga_badge=profit_promo.HARGA_BADGE,
        profit=profit_promo.evaluasi_rekomendasi(rekom),
        profit_label=profit_promo.STATUS_LABEL,
        profit_badge=profit_promo.STATUS_BADGE,
    )


@rekomendasi_bp.route("/rekomendasi/promo-produk/<rekom_id>/status", methods=["POST"])
@login_required
def promo_produk_ubah_status(rekom_id):
    rekom = RekomendasiPromoProduk.query.filter_by(
        id=rekom_id, umkm_id=current_user.umkm_id
    ).first_or_404()

    status_baru = request.form.get("status")
    if status_baru not in STATUS_VALID:
        flash("Status tidak valid.", "danger")
        return _redirect_setelah_status("rekomendasi.promo_produk_index")

    rekom.status = status_baru
    db.session.commit()
    flash("Status rekomendasi promosi diperbarui.", "success")
    return _redirect_setelah_status("rekomendasi.promo_produk_index")


# --- Riwayat gabungan: efektivitas promo bundling + promosi produk tunggal ---

JENIS_VALID = ("bundling", "promosi")


@rekomendasi_bp.route("/rekomendasi/riwayat")
@login_required
def riwayat_index():
    jenis_filter = request.args.get("jenis", "")
    hari_ini = hari_ini_wib()

    baris = []

    if jenis_filter in ("", "bundling"):
        riwayat_bundling = (
            RiwayatPromo.query.join(
                RekomendasiBundling, RiwayatPromo.rekomendasi_id == RekomendasiBundling.id
            )
            .filter(RekomendasiBundling.umkm_id == current_user.umkm_id)
            .all()
        )
        for r in riwayat_bundling:
            rekom = r.rekomendasi
            baris.append(
                {
                    "jenis": "bundling",
                    "jenis_label": "Bundling",
                    "nama_item": rekom.nama_gabungan,
                    "periode_mulai": r.periode_mulai,
                    "periode_selesai": r.periode_selesai,
                    "omzet_before": r.omzet_before,
                    "omzet_after": r.omzet_after,
                    "kenaikan_omzet_persen": r.kenaikan_omzet_persen,
                    "profit_before": r.profit_before,
                    "profit_after": r.profit_after,
                    "kenaikan_profit_persen": r.kenaikan_profit_persen,
                    "harga_promo": r.harga_promo,
                    "kenaikan_transaksi_persen": r.kenaikan_transaksi_persen,
                    "detail_url": url_for("rekomendasi.detail", rekom_id=rekom.id),
                    "berjalan": r.periode_selesai > hari_ini,
                }
            )

    if jenis_filter in ("", "promosi"):
        riwayat_promosi = (
            RiwayatPromoProduk.query.join(
                RekomendasiPromoProduk, RiwayatPromoProduk.rekomendasi_id == RekomendasiPromoProduk.id
            )
            .filter(RekomendasiPromoProduk.umkm_id == current_user.umkm_id)
            .all()
        )
        for r in riwayat_promosi:
            rekom = r.rekomendasi_produk
            baris.append(
                {
                    "jenis": "promosi",
                    "jenis_label": "Promosi",
                    "nama_item": rekom.produk.nama,
                    "periode_mulai": r.periode_mulai,
                    "periode_selesai": r.periode_selesai,
                    "omzet_before": r.omzet_before,
                    "omzet_after": r.omzet_after,
                    "kenaikan_omzet_persen": r.kenaikan_omzet_persen,
                    "profit_before": r.profit_before,
                    "profit_after": r.profit_after,
                    "kenaikan_profit_persen": r.kenaikan_profit_persen,
                    "harga_promo": r.harga_promo,
                    "kenaikan_transaksi_persen": r.kenaikan_transaksi_persen,
                    "detail_url": url_for("rekomendasi.promo_produk_detail", rekom_id=rekom.id),
                    "berjalan": r.periode_selesai > hari_ini,
                }
            )

    baris.sort(key=lambda b: b["periode_mulai"], reverse=True)

    return render_template("rekomendasi_riwayat_list.html", baris=baris, jenis_filter=jenis_filter)
