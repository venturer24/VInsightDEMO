import os
from datetime import datetime

import pandas as pd
from flask import Blueprint, render_template, request, flash, redirect, url_for, Response
from flask_login import login_required, current_user

from extensions import db
from models import Produk, Transaksi, TransaksiItem
from paket_utils import (
    BATAS_IMPOR_TRANSAKSI_BULANAN_FREE,
    bisa_impor_transaksi,
    sisa_kuota_impor_transaksi,
)

import_bp = Blueprint("import_data", __name__)

ALLOWED_EXT = {".csv", ".xlsx", ".xls"}
KOLOM_WAJIB = {"tanggal", "nama_produk", "qty"}
KOLOM_OPSIONAL = {"no_transaksi", "harga_satuan"}


def _baca_file(file_storage, ext):
    """Baca file upload jadi DataFrame pandas, kolom dinormalisasi (lower, strip)."""
    if ext == ".csv":
        df = pd.read_csv(file_storage)
    else:
        df = pd.read_excel(file_storage)
    df.columns = [str(c).strip().lower() for c in df.columns]
    return df


def _parse_tanggal(nilai):
    if isinstance(nilai, datetime):
        return nilai.date()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(str(nilai).strip(), fmt).date()
        except (ValueError, TypeError):
            continue
    # fallback: biarkan pandas/pyhton coba parse otomatis (misal dari Excel date serial)
    try:
        return pd.to_datetime(nilai).date()
    except Exception:
        return None


@import_bp.route("/import", methods=["GET"])
@login_required
def index():
    return render_template(
        "import_form.html",
        sisa_kuota=sisa_kuota_impor_transaksi(current_user.umkm),
        batas_impor=BATAS_IMPOR_TRANSAKSI_BULANAN_FREE,
    )


@import_bp.route("/import/template.csv")
@login_required
def download_template():
    contoh = (
        "tanggal,no_transaksi,nama_produk,qty,harga_satuan\n"
        "2026-09-01,TRX001,Nama Produk Anda,2,15000\n"
        "2026-09-01,TRX001,Produk Lain,1,25000\n"
        "2026-09-02,TRX002,Nama Produk Anda,3,15000\n"
    )
    return Response(
        contoh,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=template_import_vinsight.csv"},
    )


@import_bp.route("/import", methods=["POST"])
@login_required
def proses():
    file = request.files.get("file")

    if not file or file.filename == "":
        flash("Pilih file Excel/CSV terlebih dahulu.", "danger")
        return redirect(url_for("import_data.index"))

    _, ext = os.path.splitext(file.filename.lower())
    if ext not in ALLOWED_EXT:
        flash("Format file tidak didukung. Gunakan .csv, .xlsx, atau .xls.", "danger")
        return redirect(url_for("import_data.index"))

    try:
        df = _baca_file(file, ext)
    except Exception as e:
        flash(f"Gagal membaca file: {e}", "danger")
        return redirect(url_for("import_data.index"))

    if df.empty:
        flash("File tidak berisi data.", "warning")
        return redirect(url_for("import_data.index"))

    kolom_tersedia = set(df.columns)
    kolom_hilang = KOLOM_WAJIB - kolom_tersedia
    if kolom_hilang:
        flash(
            "Kolom wajib tidak ditemukan di file: " + ", ".join(sorted(kolom_hilang))
            + ". Kolom yang wajib ada: tanggal, nama_produk, qty.",
            "danger",
        )
        return redirect(url_for("import_data.index"))

    ada_no_transaksi = "no_transaksi" in kolom_tersedia
    ada_harga_override = "harga_satuan" in kolom_tersedia

    # Peta produk milik UMKM ini, key = nama produk (lowercase, strip) supaya matching case-insensitive
    produk_list = Produk.query.filter_by(umkm_id=current_user.umkm_id).all()
    produk_map = {p.nama.strip().lower(): p for p in produk_list}

    baris_error = []       # list of (nomor_baris, alasan)
    baris_duplikat = 0
    baris_valid = []       # list of dict siap diproses
    seen_rows = set()      # untuk deteksi duplikat exact-row dalam file yang sama

    for idx, row in df.iterrows():
        no_baris = idx + 2  # +2: idx mulai dari 0, + 1 baris header

        tanggal = _parse_tanggal(row.get("tanggal"))
        nama_produk_raw = str(row.get("nama_produk", "")).strip()
        qty_raw = row.get("qty")

        if tanggal is None:
            baris_error.append((no_baris, "Format tanggal tidak valid."))
            continue
        if not nama_produk_raw or nama_produk_raw.lower() == "nan":
            baris_error.append((no_baris, "Nama produk kosong."))
            continue

        try:
            qty = int(qty_raw)
            if qty <= 0:
                baris_error.append((no_baris, "Qty harus lebih besar dari 0."))
                continue
        except (ValueError, TypeError):
            baris_error.append((no_baris, "Qty tidak valid."))
            continue

        produk = produk_map.get(nama_produk_raw.lower())
        if produk is None:
            baris_error.append(
                (no_baris, f"Produk '{nama_produk_raw}' tidak ditemukan di data produk UMKM Anda.")
            )
            continue

        harga_satuan = float(produk.harga_jual)
        if ada_harga_override and str(row.get("harga_satuan", "")).strip() not in ("", "nan"):
            try:
                harga_satuan = float(row.get("harga_satuan"))
            except (ValueError, TypeError):
                baris_error.append((no_baris, "Harga satuan tidak valid, memakai harga jual produk saat ini."))

        no_transaksi = str(row.get("no_transaksi", "")).strip() if ada_no_transaksi else ""
        if not no_transaksi or no_transaksi.lower() == "nan":
            # Tanpa no_transaksi: kelompokkan per tanggal (asumsi 1 transaksi per hari)
            no_transaksi = f"__TGL__{tanggal.isoformat()}"

        row_key = (no_transaksi, produk.id, qty, harga_satuan)
        if row_key in seen_rows:
            baris_duplikat += 1
            continue
        seen_rows.add(row_key)

        baris_valid.append(
            {
                "no_transaksi": no_transaksi,
                "tanggal": tanggal,
                "produk": produk,
                "qty": qty,
                "harga_satuan": harga_satuan,
            }
        )

    if not baris_valid:
        flash("Tidak ada baris valid yang bisa diimport. Periksa detail error.", "danger")
        return render_template(
            "import_result.html",
            total_baris=len(df),
            jumlah_transaksi=0,
            jumlah_item=0,
            baris_error=baris_error,
            baris_duplikat=baris_duplikat,
        )

    # Kelompokkan baris valid menjadi transaksi berdasarkan no_transaksi
    grup = {}
    for r in baris_valid:
        grup.setdefault(r["no_transaksi"], []).append(r)

    # Kuota impor bulanan dicek di sini berdasarkan jumlah TRANSAKSI yang akan
    # terbentuk (jumlah grup), bukan jumlah baris mentah di file. Hanya
    # transaksi hasil import yang dihitung (input manual & Kasir Cepat tidak).
    # Kalau melebihi sisa kuota, seluruh file ditolak (tidak ada yang
    # disimpan sebagian) supaya tidak ada data yang "setengah masuk".
    boleh, sisa_kuota = bisa_impor_transaksi(current_user.umkm, len(grup))
    if not boleh:
        flash(
            f"File ini akan membuat {len(grup)} transaksi, tetapi sisa kuota impor bulan ini "
            f"untuk paket Free hanya {sisa_kuota} (maksimal {BATAS_IMPOR_TRANSAKSI_BULANAN_FREE} "
            "transaksi per bulan). Seluruh file tidak diproses. Upgrade ke Pro untuk impor "
            "tanpa batas, atau impor file yang lebih kecil.",
            "danger",
        )
        return redirect(url_for("import_data.index"))

    jumlah_transaksi = 0
    jumlah_item = 0
    try:
        for kode, items in grup.items():
            transaksi = Transaksi(
                umkm_id=current_user.umkm_id,
                tanggal=items[0]["tanggal"],
                source="import",
                total=0,
            )
            db.session.add(transaksi)

            total = 0
            for it in items:
                subtotal = it["harga_satuan"] * it["qty"]
                ti = TransaksiItem(
                    transaksi=transaksi,
                    produk_id=it["produk"].id,
                    qty=it["qty"],
                    harga_satuan=it["harga_satuan"],
                    subtotal=subtotal,
                )
                db.session.add(ti)
                total += subtotal
                jumlah_item += 1

            transaksi.total = total
            jumlah_transaksi += 1

        db.session.commit()
    except Exception as e:
        db.session.rollback()
        flash(f"Gagal menyimpan data ke database: {e}", "danger")
        return redirect(url_for("import_data.index"))

    flash(f"Import berhasil: {jumlah_transaksi} transaksi, {jumlah_item} item.", "success")
    return render_template(
        "import_result.html",
        total_baris=len(df),
        jumlah_transaksi=jumlah_transaksi,
        jumlah_item=jumlah_item,
        baris_error=baris_error,
        baris_duplikat=baris_duplikat,
    )
