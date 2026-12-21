"""Kuota paket Free (batas bulanan WIB) dan isolasi data antar UMKM."""
from datetime import datetime

import paket_utils
from ai.context_builder import build_ai_context
from extensions import db
from tests.conftest import buat_produk, buat_transaksi, buat_umkm


def _buat_transaksi_impor(umkm, jumlah, created_at=None):
    from models import Transaksi

    for _ in range(jumlah):
        t = Transaksi(umkm_id=umkm.id, total=0, source="import")
        if created_at is not None:
            t.created_at = created_at
        db.session.add(t)
    db.session.commit()


def _catat_log(umkm, jenis, jumlah, created_at=None):
    from models import AnalisisLog

    for _ in range(jumlah):
        log = AnalisisLog(umkm_id=umkm.id, jenis=jenis)
        if created_at is not None:
            log.created_at = created_at
        db.session.add(log)
    db.session.commit()


def test_batas_free_sesuai_tabel_paket():
    assert paket_utils.BATAS_PRODUK_FREE == 30
    assert paket_utils.BATAS_IMPOR_TRANSAKSI_BULANAN_FREE == 500
    assert paket_utils.BATAS_ANALISIS_BULANAN_FREE == 3
    assert paket_utils.BATAS_ANALISIS_PROMO_BULANAN_FREE == 5
    assert paket_utils.BATAS_AI_INSIGHT_BULANAN_FREE == 10


def test_kuota_impor_free_habis_setelah_500_transaksi_impor_bulan_ini(app):
    umkm = buat_umkm(paket="free")
    _buat_transaksi_impor(umkm, paket_utils.BATAS_IMPOR_TRANSAKSI_BULANAN_FREE)
    assert paket_utils.sisa_kuota_impor_transaksi(umkm) == 0
    assert paket_utils.bisa_impor_transaksi(umkm, 1) == (False, 0)


def test_impor_ditolak_kalau_melebihi_sisa_tapi_muat_kalau_pas(app):
    umkm = buat_umkm(paket="free")
    _buat_transaksi_impor(umkm, 495)
    assert paket_utils.bisa_impor_transaksi(umkm, 5) == (True, 5)
    assert paket_utils.bisa_impor_transaksi(umkm, 6) == (False, 5)


def test_input_manual_dan_kasir_tidak_memakai_kuota_impor(app):
    umkm = buat_umkm(paket="free")
    for _ in range(600):
        buat_transaksi(umkm)  # source default "manual"
    db.session.commit()
    assert paket_utils.jumlah_transaksi_impor_bulan_ini(umkm.id) == 0
    assert paket_utils.sisa_kuota_impor_transaksi(umkm) == 500


def test_kuota_impor_reset_bulan_baru_wib(app):
    umkm = buat_umkm(paket="free")
    # Transaksi impor dari bulan lalu tidak dihitung.
    _buat_transaksi_impor(umkm, 10, created_at=datetime(2000, 1, 15, 3, 0))
    assert paket_utils.jumlah_transaksi_impor_bulan_ini(umkm.id) == 0


def test_pro_tanpa_batas_semua_fitur(app):
    umkm = buat_umkm(paket="pro")
    assert paket_utils.sisa_kuota_produk(umkm) is None
    assert paket_utils.sisa_kuota_impor_transaksi(umkm) is None
    assert paket_utils.bisa_impor_transaksi(umkm, 10_000) == (True, None)
    assert paket_utils.sisa_kuota_analisis_bundling(umkm) is None
    assert paket_utils.sisa_kuota_analisis_promo(umkm) is None
    assert paket_utils.bisa_jalankan_analisis_promo(umkm) == (True, None)
    assert paket_utils.sisa_kuota_ai_insight(umkm) is None
    assert paket_utils.bisa_tanya_ai(umkm) == (True, None)


def test_kuota_analisis_promo_5_per_bulan(app):
    umkm = buat_umkm(paket="free")
    _catat_log(umkm, paket_utils.JENIS_ANALISIS_PROMO, 4)
    assert paket_utils.bisa_jalankan_analisis_promo(umkm) == (True, 1)
    _catat_log(umkm, paket_utils.JENIS_ANALISIS_PROMO, 1)
    assert paket_utils.bisa_jalankan_analisis_promo(umkm) == (False, 0)


def test_kuota_ai_insight_10_per_bulan(app):
    umkm = buat_umkm(paket="free")
    _catat_log(umkm, paket_utils.JENIS_AI_INSIGHT, 9)
    assert paket_utils.bisa_tanya_ai(umkm) == (True, 1)
    _catat_log(umkm, paket_utils.JENIS_AI_INSIGHT, 1)
    assert paket_utils.bisa_tanya_ai(umkm) == (False, 0)


def test_kuota_log_tidak_tercampur_antar_jenis_dan_umkm(app):
    a, b = buat_umkm("Toko A"), buat_umkm("Toko B")
    _catat_log(a, paket_utils.JENIS_ANALISIS_PROMO, 5)
    _catat_log(a, paket_utils.JENIS_AI_INSIGHT, 2)
    _catat_log(b, paket_utils.JENIS_AI_INSIGHT, 7)
    # Analisis promo A habis, tapi bundling A dan AI A tidak ikut terpengaruh.
    assert paket_utils.sisa_kuota_analisis_promo(a) == 0
    assert paket_utils.sisa_kuota_analisis_bundling(a) == 3
    assert paket_utils.sisa_kuota_ai_insight(a) == 8
    assert paket_utils.sisa_kuota_ai_insight(b) == 3


def test_kuota_log_bulan_lalu_tidak_dihitung(app):
    umkm = buat_umkm(paket="free")
    _catat_log(umkm, paket_utils.JENIS_AI_INSIGHT, 10, created_at=datetime(2000, 1, 15, 3, 0))
    assert paket_utils.sisa_kuota_ai_insight(umkm) == 10


def test_kuota_produk_free_30_dan_produk_lama_tidak_dipangkas(app):
    umkm = buat_umkm(paket="free")
    for i in range(35):  # toko lama yang sudah melebihi batas baru
        buat_produk(umkm, nama=f"P{i}")
    assert paket_utils.jumlah_produk_terdaftar(umkm.id) == 35  # data tetap ada
    assert paket_utils.sisa_kuota_produk(umkm) == 0
    assert paket_utils.bisa_tambah_produk(umkm, 1) == (False, 0)


def test_kuota_tidak_tercampur_antar_umkm(app):
    a, b = buat_umkm("Toko A"), buat_umkm("Toko B")
    _buat_transaksi_impor(a, 7)
    _buat_transaksi_impor(b, 1)
    assert paket_utils.jumlah_transaksi_impor_bulan_ini(a.id) == 7
    assert paket_utils.jumlah_transaksi_impor_bulan_ini(b.id) == 1


def test_context_ai_hanya_berisi_data_umkm_sendiri(app):
    a, b = buat_umkm("Toko A"), buat_umkm("Toko B")
    buat_produk(a, nama="Produk Rahasia A")
    buat_produk(b, nama="Produk Rahasia B")
    ctx_a = build_ai_context(a)
    nama_a = {p["nama"] for p in ctx_a["produk"]["items"]}
    assert nama_a == {"Produk Rahasia A"}
    assert "Produk Rahasia B" not in str(ctx_a)
    assert "Toko B" not in str(ctx_a)
