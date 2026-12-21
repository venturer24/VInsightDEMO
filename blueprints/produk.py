import os

import pandas as pd
from flask import Blueprint, render_template, redirect, url_for, flash, request, Response
from flask_login import login_required, current_user
from sqlalchemy import func, or_

from extensions import db
from models import Produk, RekomendasiBundlingItem, RekomendasiPromoProduk
from list_utils import args_bersih, baca_halaman, paginasi
from paket_utils import bisa_tambah_produk, sisa_kuota_produk

produk_bp = Blueprint("produk", __name__)

ALLOWED_EXT = {".csv", ".xlsx", ".xls"}
KOLOM_WAJIB = {"nama", "harga_jual", "hpp"}

# Kategori bawaan untuk dropdown Tambah/Edit Produk, supaya cabang baru yang
# belum punya produk tetap punya pilihan. Kategori yang sudah pernah dipakai
# (termasuk dari import CSV) otomatis ikut muncul di dropdown.
KATEGORI_BAWAAN = (
    "Makanan",
    "Minuman",
    "Snack",
    "Kue & Roti",
    "Kebutuhan Harian",
    "Fashion",
    "Kecantikan",
    "Elektronik",
)
# Nilai option "Lainnya…" di dropdown: memunculkan kolom teks kategori baru.
KATEGORI_LAINNYA = "__lainnya__"
PANJANG_KATEGORI_MAX = 100

# Parameter URL yang dipakai halaman daftar produk (untuk redirect setelah hapus)
FILTER_PRODUK = ("q", "sort", "kategori")
DEFAULT_SORT_PRODUK = "nama_asc"
SORT_PRODUK = {
    "nama_asc": ("Nama A-Z", (Produk.nama.asc(),)),
    "nama_desc": ("Nama Z-A", (Produk.nama.desc(),)),
    "terbaru": ("Terbaru", (Produk.created_at.desc(), Produk.nama.asc())),
    "terlama": ("Terlama", (Produk.created_at.asc(), Produk.nama.asc())),
}


def _daftar_kategori(umkm_id):
    """Kategori bawaan + kategori yang sudah dipakai produk cabang ini, tanpa
    duplikat (huruf besar/kecil dianggap sama; penulisan yang sudah ada di
    data dipakai lebih dulu), urut abjad."""
    dipakai = [
        k.strip()
        for (k,) in db.session.query(Produk.kategori)
        .filter(Produk.umkm_id == umkm_id, Produk.kategori.isnot(None), Produk.kategori != "")
        .distinct()
        .all()
        if k and k.strip()
    ]
    unik = {}
    for k in list(dipakai) + list(KATEGORI_BAWAAN):
        unik.setdefault(k.lower(), k)
    return sorted(unik.values(), key=str.lower)


def _kategori_dari_form(daftar_kategori, errors):
    """Baca kategori dari dropdown (+ kolom 'Lainnya'). Kosong = tanpa kategori."""
    pilihan = request.form.get("kategori_pilihan", "").strip()

    if pilihan == KATEGORI_LAINNYA:
        teks = " ".join(request.form.get("kategori_baru", "").split())
        if not teks:
            errors.append("Nama kategori baru wajib diisi kalau memilih Lainnya.")
            return ""
        if len(teks) > PANJANG_KATEGORI_MAX:
            errors.append(f"Nama kategori maksimal {PANJANG_KATEGORI_MAX} karakter.")
            return ""
        # Kalau sudah ada (beda huruf besar/kecil saja), pakai yang sudah ada.
        return next((k for k in daftar_kategori if k.lower() == teks.lower()), teks)

    if pilihan and pilihan not in daftar_kategori:
        errors.append("Kategori tidak valid. Pilih dari daftar atau gunakan Lainnya.")
        return ""
    return pilihan


@produk_bp.route("/produk")
@login_required
def index():
    q = request.args.get("q", "").strip()
    kategori = request.args.get("kategori", "").strip()
    sort = request.args.get("sort", DEFAULT_SORT_PRODUK)
    if sort not in SORT_PRODUK:
        sort = DEFAULT_SORT_PRODUK

    query = Produk.query.filter_by(umkm_id=current_user.umkm_id)
    if q:
        kata = q.lower()
        query = query.filter(
            or_(
                func.lower(Produk.nama).contains(kata, autoescape=True),
                func.lower(Produk.kategori).contains(kata, autoescape=True),
            )
        )
    if kategori:
        query = query.filter(Produk.kategori == kategori)
    query = query.order_by(*SORT_PRODUK[sort][1])

    pagination = paginasi(query, baca_halaman())

    # Daftar kategori unik milik UMKM ini untuk dropdown filter
    kategori_list = [
        k
        for (k,) in db.session.query(Produk.kategori)
        .filter(
            Produk.umkm_id == current_user.umkm_id,
            Produk.kategori.isnot(None),
            Produk.kategori != "",
        )
        .distinct()
        .order_by(Produk.kategori)
        .all()
    ]

    filter_args = {
        k: v
        for k, v in {
            "q": q,
            "kategori": kategori,
            "sort": sort if sort != DEFAULT_SORT_PRODUK else "",
        }.items()
        if v
    }

    return render_template(
        "produk_list.html",
        produk_list=pagination.items,
        pagination=pagination,
        q=q,
        kategori=kategori,
        sort=sort,
        sort_opsi={k: v[0] for k, v in SORT_PRODUK.items()},
        kategori_list=kategori_list,
        filter_args=filter_args,
        ada_filter=bool(filter_args),
        sisa_kuota_produk=sisa_kuota_produk(current_user.umkm),
    )


@produk_bp.route("/produk/tambah", methods=["GET", "POST"])
@login_required
def tambah():
    sisa_kuota = sisa_kuota_produk(current_user.umkm)
    kategori_list = _daftar_kategori(current_user.umkm_id)

    if request.method == "POST":
        boleh, sisa_kuota = bisa_tambah_produk(current_user.umkm, 1)
        if not boleh:
            flash(
                "Jumlah produk paket Free sudah mencapai batas maksimal "
                f"(sisa {sisa_kuota}). Upgrade ke Pro untuk produk tanpa batas.",
                "danger",
            )
            return render_template(
                "produk_form.html", form=request.form, mode="tambah", sisa_kuota=sisa_kuota,
                kategori_list=kategori_list, kategori_lainnya=KATEGORI_LAINNYA,
            )

        errors = []
        nama = request.form.get("nama", "").strip()
        kategori = _kategori_dari_form(kategori_list, errors)
        harga_jual_raw = request.form.get("harga_jual", "").strip()
        hpp_raw = request.form.get("hpp", "").strip()

        if not nama:
            errors.append("Nama produk wajib diisi.")

        harga_jual, hpp = None, None
        try:
            harga_jual = float(harga_jual_raw)
            if harga_jual < 0:
                errors.append("Harga jual tidak boleh negatif.")
        except ValueError:
            errors.append("Harga jual harus berupa angka.")

        try:
            hpp = float(hpp_raw)
            if hpp < 0:
                errors.append("HPP tidak boleh negatif.")
        except ValueError:
            errors.append("HPP harus berupa angka.")

        if not errors and harga_jual is not None and hpp is not None and hpp > harga_jual:
            errors.append("HPP tidak boleh lebih besar dari harga jual.")

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template(
                "produk_form.html", form=request.form, mode="tambah", sisa_kuota=sisa_kuota,
                kategori_list=kategori_list, kategori_lainnya=KATEGORI_LAINNYA,
            )

        produk = Produk(
            umkm_id=current_user.umkm_id,
            nama=nama,
            kategori=kategori,
            harga_jual=harga_jual,
            hpp=hpp,
        )
        db.session.add(produk)
        db.session.commit()
        flash("Produk berhasil ditambahkan.", "success")
        return redirect(url_for("produk.index"))

    return render_template(
        "produk_form.html", form={}, mode="tambah", sisa_kuota=sisa_kuota,
        kategori_list=kategori_list, kategori_lainnya=KATEGORI_LAINNYA,
    )


@produk_bp.route("/produk/<produk_id>/edit", methods=["GET", "POST"])
@login_required
def edit(produk_id):
    produk = Produk.query.filter_by(id=produk_id, umkm_id=current_user.umkm_id).first_or_404()
    kategori_list = _daftar_kategori(current_user.umkm_id)

    if request.method == "POST":
        errors = []
        nama = request.form.get("nama", "").strip()
        kategori = _kategori_dari_form(kategori_list, errors)
        harga_jual_raw = request.form.get("harga_jual", "").strip()
        hpp_raw = request.form.get("hpp", "").strip()

        if not nama:
            errors.append("Nama produk wajib diisi.")

        try:
            harga_jual = float(harga_jual_raw)
            if harga_jual < 0:
                errors.append("Harga jual tidak boleh negatif.")
        except ValueError:
            errors.append("Harga jual harus berupa angka.")
            harga_jual = None

        try:
            hpp = float(hpp_raw)
            if hpp < 0:
                errors.append("HPP tidak boleh negatif.")
        except ValueError:
            errors.append("HPP harus berupa angka.")
            hpp = None

        if not errors and hpp > harga_jual:
            errors.append("HPP tidak boleh lebih besar dari harga jual.")

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template(
                "produk_form.html", form=request.form, mode="edit", produk=produk,
                kategori_list=kategori_list, kategori_lainnya=KATEGORI_LAINNYA,
            )

        produk.nama = nama
        produk.kategori = kategori
        produk.harga_jual = harga_jual
        produk.hpp = hpp
        db.session.commit()
        flash("Produk berhasil diperbarui.", "success")
        return redirect(url_for("produk.index"))

    return render_template(
        "produk_form.html", form=produk.__dict__, mode="edit", produk=produk, sisa_kuota=None,
        kategori_list=kategori_list, kategori_lainnya=KATEGORI_LAINNYA,
    )


@produk_bp.route("/produk/<produk_id>/hapus", methods=["POST"])
@login_required
def hapus(produk_id):
    produk = Produk.query.filter_by(id=produk_id, umkm_id=current_user.umkm_id).first_or_404()

    if produk.transaksi_items:
        flash("Produk tidak bisa dihapus karena sudah dipakai di transaksi.", "danger")
        return redirect(url_for("produk.index", **args_bersih(FILTER_PRODUK + ("page",))))

    dipakai_bundling = (
        db.session.query(RekomendasiBundlingItem.id)
        .filter_by(produk_id=produk.id)
        .first()
    )
    if dipakai_bundling:
        flash(
            "Produk tidak bisa dihapus karena masih digunakan dalam rekomendasi bundling.",
            "danger",
        )
        return redirect(url_for("produk.index", **args_bersih(FILTER_PRODUK + ("page",))))

    dipakai_promo = (
        db.session.query(RekomendasiPromoProduk.id)
        .filter_by(produk_id=produk.id)
        .first()
    )
    if dipakai_promo:
        flash(
            "Produk tidak bisa dihapus karena masih digunakan dalam rekomendasi promo.",
            "danger",
        )
        return redirect(url_for("produk.index", **args_bersih(FILTER_PRODUK + ("page",))))

    db.session.delete(produk)
    db.session.commit()
    flash("Produk berhasil dihapus.", "success")
    return redirect(url_for("produk.index", **args_bersih(FILTER_PRODUK + ("page",))))


def _baca_file(file_storage, ext):
    if ext == ".csv":
        df = pd.read_csv(file_storage)
    else:
        df = pd.read_excel(file_storage)
    df.columns = [str(c).strip().lower() for c in df.columns]
    return df


@produk_bp.route("/produk/import", methods=["GET"])
@login_required
def import_form():
    return render_template(
        "produk_import_form.html", sisa_kuota=sisa_kuota_produk(current_user.umkm)
    )


@produk_bp.route("/produk/import/template.csv")
@login_required
def import_template():
    contoh = (
        "nama,kategori,harga_jual,hpp\n"
        "Nama Produk A,Kategori A,15000,9000\n"
        "Nama Produk B,Kategori B,25000,16000\n"
    )
    return Response(
        contoh,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=template_import_produk.csv"},
    )


@produk_bp.route("/produk/import", methods=["POST"])
@login_required
def import_proses():
    file = request.files.get("file")

    if not file or file.filename == "":
        flash("Pilih file Excel/CSV terlebih dahulu.", "danger")
        return redirect(url_for("produk.import_form"))

    _, ext = os.path.splitext(file.filename.lower())
    if ext not in ALLOWED_EXT:
        flash("Format file tidak didukung. Gunakan .csv, .xlsx, atau .xls.", "danger")
        return redirect(url_for("produk.import_form"))

    try:
        df = _baca_file(file, ext)
    except Exception as e:
        flash(f"Gagal membaca file: {e}", "danger")
        return redirect(url_for("produk.import_form"))

    if df.empty:
        flash("File tidak berisi data.", "warning")
        return redirect(url_for("produk.import_form"))

    kolom_hilang = KOLOM_WAJIB - set(df.columns)
    if kolom_hilang:
        flash(
            "Kolom wajib tidak ditemukan di file: " + ", ".join(sorted(kolom_hilang))
            + ". Kolom yang wajib ada: nama, harga_jual, hpp.",
            "danger",
        )
        return redirect(url_for("produk.import_form"))

    # Peta produk yang sudah ada milik UMKM ini, key = nama (lowercase, strip) utk upsert
    produk_existing = Produk.query.filter_by(umkm_id=current_user.umkm_id).all()
    produk_map = {p.nama.strip().lower(): p for p in produk_existing}

    baris_error = []
    rencana_update = []  # list of (existing_obj, kategori, harga_jual, hpp)
    rencana_baru = []    # list of dict siap jadi Produk baru
    nama_terpakai = set()  # cegah duplikat nama BARU dalam file yang sama

    # Tahap 1: validasi & susun rencana perubahan TANPA menyentuh session,
    # supaya kuota jumlah produk bisa dicek dulu sebelum ada yang disimpan
    # (kalau melebihi kuota, seluruh file ditolak, tidak ada yang "setengah
    # masuk" — sama seperti pola import transaksi).
    for idx, row in df.iterrows():
        no_baris = idx + 2  # +2: idx mulai 0, +1 baris header

        nama = str(row.get("nama", "")).strip()
        if not nama or nama.lower() == "nan":
            baris_error.append((no_baris, "Nama produk kosong."))
            continue

        kategori = str(row.get("kategori", "")).strip()
        if kategori.lower() == "nan":
            kategori = ""

        try:
            harga_jual = float(row.get("harga_jual"))
            if harga_jual < 0:
                baris_error.append((no_baris, f"Harga jual untuk '{nama}' tidak boleh negatif."))
                continue
        except (ValueError, TypeError):
            baris_error.append((no_baris, f"Harga jual untuk '{nama}' tidak valid."))
            continue

        try:
            hpp = float(row.get("hpp"))
            if hpp < 0:
                baris_error.append((no_baris, f"HPP untuk '{nama}' tidak boleh negatif."))
                continue
        except (ValueError, TypeError):
            baris_error.append((no_baris, f"HPP untuk '{nama}' tidak valid."))
            continue

        if hpp > harga_jual:
            baris_error.append((no_baris, f"HPP untuk '{nama}' tidak boleh lebih besar dari harga jual."))
            continue

        kunci = nama.lower()
        existing = produk_map.get(kunci)
        if existing:
            rencana_update.append((existing, kategori, harga_jual, hpp))
        elif kunci in nama_terpakai:
            # nama ini sudah direncanakan jadi produk baru dari baris sebelumnya
            # di file yang sama -> anggap baris ini update terhadap rencana itu
            for i, r in enumerate(rencana_baru):
                if r["nama"].strip().lower() == kunci:
                    rencana_baru[i] = {"nama": nama, "kategori": kategori, "harga_jual": harga_jual, "hpp": hpp}
                    break
        else:
            rencana_baru.append({"nama": nama, "kategori": kategori, "harga_jual": harga_jual, "hpp": hpp})
            nama_terpakai.add(kunci)

    # Kuota hanya dihitung dari produk BARU yang akan terbentuk; update produk
    # yang sudah ada tidak mengurangi kuota.
    boleh, sisa_kuota = bisa_tambah_produk(current_user.umkm, len(rencana_baru))
    if not boleh:
        flash(
            f"File ini akan menambahkan {len(rencana_baru)} produk baru, tetapi sisa kuota produk "
            f"paket Free Anda hanya {sisa_kuota}. Seluruh file tidak diproses. Upgrade ke Pro untuk "
            "produk tanpa batas, atau import file yang lebih kecil.",
            "danger",
        )
        return redirect(url_for("produk.import_form"))

    for existing, kategori, harga_jual, hpp in rencana_update:
        existing.kategori = kategori or existing.kategori
        existing.harga_jual = harga_jual
        existing.hpp = hpp

    for r in rencana_baru:
        db.session.add(
            Produk(
                umkm_id=current_user.umkm_id,
                nama=r["nama"],
                kategori=r["kategori"],
                harga_jual=r["harga_jual"],
                hpp=r["hpp"],
            )
        )

    jumlah_baru = len(rencana_baru)
    jumlah_update = len(rencana_update)
    db.session.commit()

    flash(
        f"Import selesai: {jumlah_baru} produk baru ditambahkan, {jumlah_update} produk diperbarui.",
        "success",
    )
    return render_template(
        "produk_import_result.html",
        total_baris=len(df),
        jumlah_baru=jumlah_baru,
        jumlah_update=jumlah_update,
        baris_error=baris_error,
    )
