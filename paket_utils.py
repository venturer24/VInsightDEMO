"""Helper untuk aturan batas paket Free vs Pro.

Pro selalu TANPA BATAS: semua fungsi `sisa_kuota_*` mengembalikan None untuk
paket Pro, dan semua fungsi `bisa_*` mengembalikan (True, None).

Batas paket Free (satu tempat untuk mengubah angkanya ada di konstanta di bawah):

- Produk: maksimal BATAS_PRODUK_FREE produk terdaftar (total, bukan per
  hari/bulan). Import produk yang meng-upsert (update produk yang sudah ada)
  tidak mengurangi kuota ini, hanya produk BARU yang dihitung. Toko Free yang
  sudah punya lebih banyak produk dari batas tidak dipangkas; hanya penambahan
  produk baru yang diblokir.
- Impor transaksi: maksimal BATAS_IMPOR_TRANSAKSI_BULANAN_FREE transaksi per
  bulan kalender WIB. Yang dihitung hanya transaksi hasil IMPORT file
  (Transaksi.source == "import"), dihitung dari jumlah transaksi yang
  terbentuk (hasil pengelompokan baris), bukan jumlah baris mentah. Input
  manual dan Kasir Cepat tidak dibatasi.
- Analisis bundling: maksimal BATAS_ANALISIS_BULANAN_FREE kali per bulan.
- Analisis promosi otomatis: maksimal BATAS_ANALISIS_PROMO_BULANAN_FREE kali
  per bulan. Tracking before/after promo tidak dibatasi.
- AI Insight: maksimal BATAS_AI_INSIGHT_BULANAN_FREE pertanyaan per bulan.
  Hanya jawaban AI yang benar-benar berhasil yang dihitung (mode ringkas /
  fallback karena AI gagal tidak mengurangi kuota).

Kuota analisis bundling, analisis promo, dan AI Insight dihitung dari tabel
`analisis_log` (kolom `jenis` membedakan ketiganya), jadi tidak perlu tabel baru.
"""

from functools import wraps

from flask import flash, redirect, url_for
from flask_login import current_user

from models import AnalisisLog, Produk, Transaksi
from waktu import awal_bulan_utc

BATAS_PRODUK_FREE = 30
BATAS_IMPOR_TRANSAKSI_BULANAN_FREE = 500
BATAS_ANALISIS_BULANAN_FREE = 3
BATAS_ANALISIS_PROMO_BULANAN_FREE = 5
BATAS_AI_INSIGHT_BULANAN_FREE = 10

JENIS_ANALISIS_BUNDLING = "bundling"
JENIS_ANALISIS_PROMO = "promo"
JENIS_AI_INSIGHT = "ai_insight"


def is_pro(umkm) -> bool:
    # Lewat properti model supaya masa aktif Pro (pro_sampai) ikut dicek.
    return umkm.is_pro


# ---------------------------------------------------------------------------
# Pembantu umum untuk kuota bulanan yang dihitung dari analisis_log
# ---------------------------------------------------------------------------

def _jumlah_log_bulan_ini(umkm_id, jenis) -> int:
    awal_bulan = awal_bulan_utc()  # awal bulan WIB, dalam UTC
    return AnalisisLog.query.filter(
        AnalisisLog.umkm_id == umkm_id,
        AnalisisLog.jenis == jenis,
        AnalisisLog.created_at >= awal_bulan,
    ).count()


def _sisa_kuota_log(umkm, jenis, batas):
    """None berarti tanpa batas (Pro). Untuk Free: sisa kuota (tidak negatif)."""
    if is_pro(umkm):
        return None
    return max(batas - _jumlah_log_bulan_ini(umkm.id, jenis), 0)


def _bisa(sisa):
    if sisa is None:
        return True, None
    return sisa > 0, sisa


# ---------------------------------------------------------------------------
# Kuota impor transaksi bulanan (hanya transaksi hasil import file)
# ---------------------------------------------------------------------------

def jumlah_transaksi_impor_bulan_ini(umkm_id) -> int:
    """Jumlah transaksi hasil IMPORT yang dibuat (created_at) bulan ini (WIB).
    Dihitung dari created_at, bukan tanggal transaksinya, supaya import data
    historis tetap memakai kuota bulan saat file diproses."""
    awal_bulan = awal_bulan_utc()
    return Transaksi.query.filter(
        Transaksi.umkm_id == umkm_id,
        Transaksi.source == "import",
        Transaksi.created_at >= awal_bulan,
    ).count()


def sisa_kuota_impor_transaksi(umkm):
    """None berarti tanpa batas (Pro)."""
    if is_pro(umkm):
        return None
    terpakai = jumlah_transaksi_impor_bulan_ini(umkm.id)
    return max(BATAS_IMPOR_TRANSAKSI_BULANAN_FREE - terpakai, 0)


def bisa_impor_transaksi(umkm, jumlah: int):
    """Cek apakah `jumlah` transaksi yang akan terbentuk dari file import
    masih muat di kuota bulan ini. Return (boleh: bool, sisa_kuota: int|None)."""
    sisa = sisa_kuota_impor_transaksi(umkm)
    if sisa is None:
        return True, None
    return jumlah <= sisa, sisa


# ---------------------------------------------------------------------------
# Kuota analisis bundling bulanan
# ---------------------------------------------------------------------------

def jumlah_analisis_bundling_bulan_ini(umkm_id) -> int:
    return _jumlah_log_bulan_ini(umkm_id, JENIS_ANALISIS_BUNDLING)


def sisa_kuota_analisis_bundling(umkm):
    """None berarti tanpa batas (Pro)."""
    return _sisa_kuota_log(umkm, JENIS_ANALISIS_BUNDLING, BATAS_ANALISIS_BULANAN_FREE)


def bisa_jalankan_analisis_bundling(umkm):
    return _bisa(sisa_kuota_analisis_bundling(umkm))


def catat_analisis_bundling(db, umkm_id):
    """Panggil ini SETELAH analisis bundling berhasil dijalankan (sukses
    menghasilkan/memperbarui rekomendasi), supaya kuota hanya berkurang untuk
    analisis yang benar-benar jalan."""
    db.session.add(AnalisisLog(umkm_id=umkm_id, jenis=JENIS_ANALISIS_BUNDLING))


# ---------------------------------------------------------------------------
# Kuota analisis promosi otomatis bulanan
# ---------------------------------------------------------------------------

def jumlah_analisis_promo_bulan_ini(umkm_id) -> int:
    return _jumlah_log_bulan_ini(umkm_id, JENIS_ANALISIS_PROMO)


def sisa_kuota_analisis_promo(umkm):
    """None berarti tanpa batas (Pro)."""
    return _sisa_kuota_log(umkm, JENIS_ANALISIS_PROMO, BATAS_ANALISIS_PROMO_BULANAN_FREE)


def bisa_jalankan_analisis_promo(umkm):
    return _bisa(sisa_kuota_analisis_promo(umkm))


def catat_analisis_promo(db, umkm_id):
    """Panggil SETELAH analisis promo benar-benar menghasilkan rekomendasi
    (satu transaksi database dengan penyimpanan rekomendasinya)."""
    db.session.add(AnalisisLog(umkm_id=umkm_id, jenis=JENIS_ANALISIS_PROMO))


# ---------------------------------------------------------------------------
# Kuota AI Insight bulanan
# ---------------------------------------------------------------------------

def jumlah_ai_insight_bulan_ini(umkm_id) -> int:
    return _jumlah_log_bulan_ini(umkm_id, JENIS_AI_INSIGHT)


def sisa_kuota_ai_insight(umkm):
    """None berarti tanpa batas (Pro)."""
    return _sisa_kuota_log(umkm, JENIS_AI_INSIGHT, BATAS_AI_INSIGHT_BULANAN_FREE)


def bisa_tanya_ai(umkm):
    return _bisa(sisa_kuota_ai_insight(umkm))


def catat_ai_insight(db, umkm_id):
    """Panggil SETELAH AI benar-benar menjawab (bukan mode ringkas/fallback).
    Tidak melakukan commit; pemanggil yang commit."""
    db.session.add(AnalisisLog(umkm_id=umkm_id, jenis=JENIS_AI_INSIGHT))


# ---------------------------------------------------------------------------
# Kuota jumlah produk (batas total, bukan per hari/bulan)
# ---------------------------------------------------------------------------

def jumlah_produk_terdaftar(umkm_id) -> int:
    return Produk.query.filter_by(umkm_id=umkm_id).count()


def sisa_kuota_produk(umkm):
    """None berarti tanpa batas (Pro)."""
    if is_pro(umkm):
        return None
    terpakai = jumlah_produk_terdaftar(umkm.id)
    return max(BATAS_PRODUK_FREE - terpakai, 0)


def bisa_tambah_produk(umkm, jumlah: int = 1):
    """Cek apakah `jumlah` produk BARU (bukan update produk yang sudah ada)
    masih muat di batas total produk. Return (boleh: bool, sisa: int|None)."""
    sisa = sisa_kuota_produk(umkm)
    if sisa is None:
        return True, None
    return jumlah <= sisa, sisa


# ---------------------------------------------------------------------------
# Decorator untuk fitur khusus Pro (dipakai kalau ada rute yang sepenuhnya
# hanya untuk paket Pro)
# ---------------------------------------------------------------------------

def pro_required(view_func):
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        if not is_pro(current_user.umkm):
            flash(
                "Fitur ini khusus paket Pro. Upgrade paket untuk mengaksesnya.",
                "warning",
            )
            return redirect(url_for("paket.index"))
        return view_func(*args, **kwargs)

    return wrapper
