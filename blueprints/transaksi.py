from datetime import datetime, timedelta

from eco_receipt import public_receipt_url
from flask import Blueprint, abort, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user
from sqlalchemy import func
from sqlalchemy.orm import joinedload, selectinload

from extensions import db
from models import Produk, Transaksi, TransaksiItem
from list_utils import args_bersih, baca_halaman, paginasi

transaksi_bp = Blueprint("transaksi", __name__)


# Parameter URL yang dipakai halaman daftar transaksi (untuk redirect setelah hapus)
FILTER_TRANSAKSI = ("q", "sort", "sumber", "dari", "sampai")
DEFAULT_SORT_TRANSAKSI = "terbaru"
SORT_TRANSAKSI = {
    "terbaru": ("Terbaru", (Transaksi.tanggal.desc(), Transaksi.created_at.desc())),
    "terlama": ("Terlama", (Transaksi.tanggal.asc(), Transaksi.created_at.asc())),
    "total_desc": ("Total tertinggi", (Transaksi.total.desc(), Transaksi.tanggal.desc())),
    "total_asc": ("Total terendah", (Transaksi.total.asc(), Transaksi.tanggal.desc())),
}
SUMBER_VALID = ("manual", "import")


def _parse_tanggal(nilai):
    try:
        return datetime.strptime(nilai, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


@transaksi_bp.route("/transaksi")
@login_required
def index():
    q = request.args.get("q", "").strip()
    sort = request.args.get("sort", DEFAULT_SORT_TRANSAKSI)
    if sort not in SORT_TRANSAKSI:
        sort = DEFAULT_SORT_TRANSAKSI
    sumber = request.args.get("sumber", "")
    if sumber not in SUMBER_VALID:
        sumber = ""
    dari = _parse_tanggal(request.args.get("dari"))
    sampai = _parse_tanggal(request.args.get("sampai"))
    if dari and sampai and dari > sampai:
        dari, sampai = sampai, dari

    query = Transaksi.query.filter_by(umkm_id=current_user.umkm_id)
    if q:
        # Cari berdasarkan nama produk di item transaksi (EXISTS, jadi tidak dobel)
        query = query.filter(
            Transaksi.items.any(
                TransaksiItem.produk.has(
                    func.lower(Produk.nama).contains(q.lower(), autoescape=True)
                )
            )
        )
    if sumber:
        query = query.filter(Transaksi.source == sumber)
    if dari:
        query = query.filter(Transaksi.tanggal >= dari)
    if sampai:
        query = query.filter(Transaksi.tanggal <= sampai)

    query = query.options(
        selectinload(Transaksi.items).joinedload(TransaksiItem.produk)
    ).order_by(*SORT_TRANSAKSI[sort][1])

    pagination = paginasi(query, baca_halaman())

    dari_str = dari.isoformat() if dari else ""
    sampai_str = sampai.isoformat() if sampai else ""
    filter_args = {
        k: v
        for k, v in {
            "q": q,
            "sort": sort if sort != DEFAULT_SORT_TRANSAKSI else "",
            "sumber": sumber,
            "dari": dari_str,
            "sampai": sampai_str,
        }.items()
        if v
    }

    return render_template(
        "transaksi_list.html",
        transaksi_list=pagination.items,
        pagination=pagination,
        q=q,
        sort=sort,
        sort_opsi={k: v[0] for k, v in SORT_TRANSAKSI.items()},
        sumber=sumber,
        dari=dari_str,
        sampai=sampai_str,
        filter_args=filter_args,
        ada_filter=bool(filter_args),
    )


def _jam_wib(transaksi):
    """Jam input transaksi (created_at UTC -> WIB), mis. '14:05'."""
    if not transaksi.created_at:
        return ""
    return (transaksi.created_at + timedelta(hours=7)).strftime("%H:%M")


@transaksi_bp.route("/transaksi/<transaksi_id>")
@login_required
def detail(transaksi_id):
    transaksi = Transaksi.query.filter_by(
        id=transaksi_id, umkm_id=current_user.umkm_id
    ).first_or_404()
    return render_template(
        "transaksi_detail.html",
        transaksi=transaksi,
        umkm=current_user.umkm,
        jam=_jam_wib(transaksi),
    )


@transaksi_bp.route("/r/<receipt_token>")
def receipt_public(receipt_token):
    """EcoReceipt publik: pelanggan dapat melihat struk tanpa login."""
    transaksi = (
        Transaksi.query.filter_by(receipt_token=receipt_token, source="manual")
        .options(selectinload(Transaksi.items).joinedload(TransaksiItem.produk))
        .first_or_404()
    )
    return render_template(
        "struk_digital.html",
        transaksi=transaksi,
        umkm=transaksi.umkm,
        jam=_jam_wib(transaksi),
        receipt_url=public_receipt_url(transaksi.receipt_token),
    )


@transaksi_bp.route("/transaksi/<transaksi_id>/struk")
@login_required
def struk(transaksi_id):
    """Struk siap cetak (window.print). Hanya transaksi Kasir Cepat (source=manual);
    data HPP/profit sengaja TIDAK ditampilkan karena struk untuk pelanggan."""
    transaksi = (
        Transaksi.query.filter_by(id=transaksi_id, umkm_id=current_user.umkm_id)
        .options(selectinload(Transaksi.items).joinedload(TransaksiItem.produk))
        .first_or_404()
    )
    if transaksi.source != "manual":
        abort(404)
    return render_template(
        "struk.html",
        transaksi=transaksi,
        umkm=current_user.umkm,
        jam=_jam_wib(transaksi),
        receipt_url=public_receipt_url(transaksi.receipt_token),
        embed=request.args.get("embed") == "1",
        otomatis_cetak=request.args.get("cetak") == "1" and request.args.get("embed") != "1",
    )


@transaksi_bp.route("/transaksi/tambah")
@login_required
def tambah_dialihkan():
    """Halaman Tambah Transaksi Manual sudah dihapus; input transaksi lewat Kasir Cepat.
    Route ini hanya menjaga bookmark/tautan lama agar tidak menjadi 404."""
    return redirect(url_for("kasir.index"))


@transaksi_bp.route("/transaksi/<transaksi_id>/hapus", methods=["POST"])
@login_required
def hapus(transaksi_id):
    transaksi = Transaksi.query.filter_by(
        id=transaksi_id, umkm_id=current_user.umkm_id
    ).first_or_404()
    db.session.delete(transaksi)
    db.session.commit()
    flash("Transaksi berhasil dihapus.", "success")
    return redirect(url_for("transaksi.index", **args_bersih(FILTER_TRANSAKSI + ("page",))))
