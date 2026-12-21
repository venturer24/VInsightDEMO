from waktu import hari_ini_wib
import csv
import io
from datetime import date

from flask import Blueprint, Response, render_template, request
from flask_login import login_required, current_user

import belajar
from models import Produk, RekomendasiPromoProduk

simulator_bp = Blueprint("simulator", __name__)

DISKON_MIN, DISKON_MAKS = 1.0, 90.0
HARI_MIN, HARI_MAKS = 1, 90
DISKON_DEFAULT = 10.0
HARI_DEFAULT = 7


def _angka(teks, default):
    try:
        return float(str(teks).replace(",", "."))
    except (TypeError, ValueError):
        return default


@simulator_bp.route("/simulator")
@login_required
def index():
    umkm = current_user.umkm
    produk_list = Produk.query.filter_by(umkm_id=umkm.id).order_by(Produk.nama.asc()).all()

    produk_id = request.args.get("produk_id", "")
    produk = next((p for p in produk_list if p.id == produk_id), None)

    diskon = _angka(request.args.get("diskon"), DISKON_DEFAULT)
    hari = int(_angka(request.args.get("hari"), HARI_DEFAULT))
    galat = None
    if not (DISKON_MIN <= diskon <= DISKON_MAKS):
        galat = f"Diskon harus di antara {DISKON_MIN:.0f}% dan {DISKON_MAKS:.0f}%."
    elif not (HARI_MIN <= hari <= HARI_MAKS):
        galat = f"Durasi promo harus di antara {HARI_MIN} dan {HARI_MAKS} hari."

    hasil = None
    if produk is not None and galat is None:
        hasil = belajar.simulasikan(umkm, produk, diskon, hari)

    # Usulan diskon sistem sebagai pilihan cepat (rekomendasi promo yang belum ditolak).
    usulan = {
        r.produk_id: float(r.diskon_persen_usulan or 0)
        for r in RekomendasiPromoProduk.query.filter(
            RekomendasiPromoProduk.umkm_id == umkm.id,
            RekomendasiPromoProduk.status != "ditolak",
        ).all()
    }

    return render_template(
        "simulator.html",
        produk_list=produk_list,
        produk_id=produk_id,
        diskon=diskon,
        hari=hari,
        galat=galat,
        hasil=hasil,
        usulan=usulan,
        akurasi=belajar.hitung_akurasi(umkm.id),
        profil=belajar.profil_pelanggan(umkm.id),
    )


def _aman_csv(nilai):
    """Cegah CSV injection: sel teks berawalan = + - @ dianggap rumus oleh Excel."""
    if isinstance(nilai, str) and nilai[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + nilai
    return nilai


@simulator_bp.route("/simulator/ekspor.csv")
@login_required
def ekspor():
    """Unduh seluruh data promo yang dipelajari VInsight (milik usaha aktif)."""
    buf = io.StringIO()
    tulis = csv.writer(buf)
    tulis.writerow(belajar.KOLOM_EKSPOR)
    for baris in belajar.baris_ekspor(current_user.umkm_id):
        tulis.writerow([_aman_csv(v) for v in baris])
    nama = f"vinsight-pembelajaran-{hari_ini_wib().isoformat()}.csv"
    return Response(
        "\ufeff" + buf.getvalue(),  # BOM supaya Excel membaca UTF-8 dengan benar
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{nama}"'},
    )
