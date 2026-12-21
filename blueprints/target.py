from waktu import hari_ini_wib
from datetime import date

from flask import Blueprint, redirect, url_for, flash, request
from flask_login import login_required, current_user

from extensions import db
from models_belajar import TargetBulanan, JENIS_TARGET

target_bp = Blueprint("target", __name__)

NILAI_MAKS = 1_000_000_000_000  # Rp 1 triliun; di atas ini hampir pasti salah ketik


def _parse_rupiah(teks):
    """'Rp 10.000.000' / '10.000.000' / '10000000,50' -> float. None kalau tidak valid."""
    bersih = (teks or "").replace("Rp", "").replace("rp", "").replace(" ", "")
    bersih = bersih.replace(".", "").replace(",", ".")
    try:
        return float(bersih)
    except ValueError:
        return None


@target_bp.route("/target/simpan", methods=["POST"])
@login_required
def simpan():
    if current_user.role != "owner":
        flash("Hanya pemilik usaha yang dapat mengatur target.", "danger")
        return redirect(url_for("dashboard.index"))

    jenis = request.form.get("jenis", "")
    nilai = _parse_rupiah(request.form.get("nilai"))

    if jenis not in JENIS_TARGET:
        flash("Jenis target harus omzet atau profit.", "danger")
        return redirect(url_for("dashboard.index"))
    if nilai is None or nilai <= 0 or nilai > NILAI_MAKS:
        flash("Nilai target harus berupa angka lebih dari 0.", "danger")
        return redirect(url_for("dashboard.index"))

    hari_ini = hari_ini_wib()
    tgt = TargetBulanan.query.filter_by(
        umkm_id=current_user.umkm_id, tahun=hari_ini.year, bulan=hari_ini.month
    ).first()
    if tgt is None:
        tgt = TargetBulanan(
            umkm_id=current_user.umkm_id, tahun=hari_ini.year, bulan=hari_ini.month
        )
        db.session.add(tgt)
    tgt.jenis = jenis
    tgt.nilai = nilai
    db.session.commit()

    flash("Target bulan ini disimpan.", "success")
    return redirect(url_for("dashboard.index"))


@target_bp.route("/target/hapus", methods=["POST"])
@login_required
def hapus():
    if current_user.role != "owner":
        flash("Hanya pemilik usaha yang dapat mengatur target.", "danger")
        return redirect(url_for("dashboard.index"))

    hari_ini = hari_ini_wib()
    tgt = TargetBulanan.query.filter_by(
        umkm_id=current_user.umkm_id, tahun=hari_ini.year, bulan=hari_ini.month
    ).first()
    if tgt is not None:
        db.session.delete(tgt)
        db.session.commit()
        flash("Target bulan ini dihapus.", "success")
    return redirect(url_for("dashboard.index"))
