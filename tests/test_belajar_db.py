"""Pengamatan promo (elastisitas negatif & diskon aktual) -- butuh database."""
from datetime import date, timedelta

import belajar
from extensions import db
from models import RekomendasiPromoProduk, RiwayatPromoProduk
from tests.conftest import buat_produk, buat_umkm


def _promo(umkm, produk, qty_before, qty_after, usulan=10, harga_promo=None):
    rk = RekomendasiPromoProduk(
        umkm_id=umkm.id, produk_id=produk.id, qty_periode_baru=qty_before,
        qty_periode_sebelumnya=qty_before, diskon_persen_usulan=usulan,
        harga_setelah_diskon=9000,
    )
    db.session.add(rk)
    db.session.flush()
    selesai = date.today() - timedelta(days=30)
    rw = RiwayatPromoProduk(
        rekomendasi_id=rk.id, periode_mulai=selesai - timedelta(days=6), periode_selesai=selesai,
        qty_before=qty_before, qty_after=qty_after, harga_promo=harga_promo,
    )
    db.session.add(rw)
    db.session.commit()


def test_promo_gagal_ikut_dipelajari_sebagai_elastisitas_negatif(app):
    umkm = buat_umkm()
    p = buat_produk(umkm)
    _promo(umkm, p, qty_before=10, qty_after=5, usulan=20)  # penjualan turun 50%
    obs = belajar._observasi_produk(umkm.id, hari_ini=date.today())
    assert len(obs) == 1
    # -0,5 / 0,2 = -2,5 -> dibatasi ke batas bawah -1,0 (bukan dipaksa 0)
    assert obs[0]["elastis"] == belajar.MIN_ELASTISITAS_OBS == -1.0


def test_diskon_dihitung_dari_harga_promo_aktual_bila_ada(app):
    umkm = buat_umkm()
    p = buat_produk(umkm, harga=10000)
    _promo(umkm, p, 10, 15, usulan=10, harga_promo=8000)  # aktual 20%, usulan 10%
    obs = belajar._observasi_produk(umkm.id, hari_ini=date.today())
    assert abs(obs[0]["diskon"] - 0.20) < 1e-9
    assert obs[0]["diskon_sumber"] == "aktual"


def test_diskon_usulan_dipakai_bila_harga_promo_tidak_dicatat(app):
    umkm = buat_umkm()
    p = buat_produk(umkm)
    _promo(umkm, p, 10, 15, usulan=10, harga_promo=None)
    obs = belajar._observasi_produk(umkm.id, hari_ini=date.today())
    assert abs(obs[0]["diskon"] - 0.10) < 1e-9
    assert obs[0]["diskon_sumber"] == "usulan"
