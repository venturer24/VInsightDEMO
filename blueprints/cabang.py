from flask import Blueprint, render_template, redirect, url_for, flash, request
from flask_login import login_required, current_user

from extensions import db
from models import UMKM, UserUMKM, Produk
from paket_utils import BATAS_PRODUK_FREE

cabang_bp = Blueprint("cabang", __name__, url_prefix="/cabang")


@cabang_bp.route("/pindah/<umkm_id>", methods=["POST"])
@login_required
def pindah(umkm_id):
    """Pindah cabang aktif dari dropdown profile."""
    if not current_user.pilih_cabang(umkm_id):
        flash("Cabang tidak ditemukan atau Anda tidak punya akses ke cabang itu.", "danger")
        return redirect(url_for("dashboard.index"))

    flash(f"Sekarang Anda berada di {current_user.umkm.nama_usaha}.", "info")
    # Selalu ke dashboard: halaman detail (mis. /produk/<id>) milik cabang lama
    # akan 404 di cabang baru kalau user diarahkan balik ke halaman yang sama.
    return redirect(url_for("dashboard.index"))


@cabang_bp.route("/tambah", methods=["GET", "POST"])
@login_required
def tambah():
    """Buka cabang/toko baru. Hanya owner, dan hanya kalau toko yang sedang
    aktif berpaket Pro. Cabang baru dibuat dengan paket Free (dan data kosong)."""
    if current_user.role != "owner":
        flash("Hanya pemilik (owner) yang bisa menambah cabang.", "danger")
        return redirect(url_for("dashboard.index"))

    umkm_aktif = current_user.umkm
    if not umkm_aktif.is_pro:
        flash("Membuka cabang baru hanya tersedia untuk paket Pro. Upgrade dulu untuk menambah cabang.", "warning")
        return redirect(url_for("paket.index"))

    if request.method == "POST":
        nama_usaha = request.form.get("nama_usaha", "").strip()
        kategori = request.form.get("kategori", "").strip()
        margin_minimum = request.form.get("margin_minimum", "").strip()
        salin_produk = request.form.get("salin_produk") == "1"

        errors = []
        if not nama_usaha:
            errors.append("Nama cabang wajib diisi.")
        try:
            margin_val = float(margin_minimum) if margin_minimum else 0.0
        except ValueError:
            errors.append("Margin minimum harus berupa angka.")
            margin_val = 0.0

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template(
                "cabang_form.html",
                form=request.form,
                umkm=umkm_aktif,
                batas_produk_free=BATAS_PRODUK_FREE,
            )

        baru = UMKM(nama_usaha=nama_usaha, kategori=kategori, margin_minimum=margin_val, paket="free")
        db.session.add(baru)
        db.session.flush()
        db.session.add(UserUMKM(user_id=current_user.id, umkm_id=baru.id, role="owner"))

        pesan_salin = ""
        if salin_produk:
            sumber_query = Produk.query.filter_by(umkm_id=umkm_aktif.id).order_by(Produk.nama)
            total_sumber = sumber_query.count()
            # Cabang baru berpaket Free, jadi tunduk pada batas produk Free.
            for p in sumber_query.limit(BATAS_PRODUK_FREE).all():
                db.session.add(
                    Produk(
                        umkm_id=baru.id,
                        nama=p.nama,
                        kategori=p.kategori,
                        harga_jual=p.harga_jual,
                        hpp=p.hpp,
                    )
                )
            disalin = min(total_sumber, BATAS_PRODUK_FREE)
            pesan_salin = f" {disalin} produk disalin."
            if total_sumber > BATAS_PRODUK_FREE:
                pesan_salin += (
                    f" Hanya {BATAS_PRODUK_FREE} produk pertama yang disalin karena batas paket Free;"
                    " upgrade cabang ini ke Pro untuk menambah sisanya."
                )

        db.session.commit()

        current_user.pilih_cabang(baru.id)
        flash(f"Cabang {baru.nama_usaha} berhasil dibuat dengan paket Free.{pesan_salin}", "success")
        return redirect(url_for("dashboard.index"))

    return render_template(
        "cabang_form.html",
        batas_produk_free=BATAS_PRODUK_FREE,
        form={
            "kategori": umkm_aktif.kategori or "",
            "margin_minimum": umkm_aktif.margin_minimum,
            "salin_produk": "1",
        },
        umkm=umkm_aktif,
    )
