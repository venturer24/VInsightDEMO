"""ramal_qty dan _estimasi (shrinkage) -- tanpa database."""
import belajar


def test_ramal_qty_rumus_dasar():
    assert abs(belajar.ramal_qty(10, 0.2, 1.5) - 13.0) < 1e-9


def test_ramal_qty_dibatasi_kenaikan_maksimal():
    # 8 x 100% = +800% dibatasi +300% -> 10 x 4 = 40
    assert abs(belajar.ramal_qty(10, 1.0, 8.0) - 40.0) < 1e-9


def test_estimasi_tanpa_data_memakai_asumsi():
    est = belajar._estimasi([])
    assert est["sumber"] == "asumsi"
    assert est["n_total"] == 0
    assert abs(est["elastis"] - belajar.PRIOR_ELASTISITAS) < 1e-9
    assert not belajar.prediksi_berdasar_data(est)


def test_estimasi_usaha_menyusut_ke_rata_rata_berbobot():
    obs = [{"produk_id": "P", "elastis": 3.0} for _ in range(4)]
    est = belajar._estimasi(obs)
    # (1,5 x 2 + 4 x 3,0) / (2 + 4) = 2,5 -> antara asumsi (1,5) dan data (3,0)
    assert abs(est["elastis"] - 2.5) < 1e-9
    assert est["sumber"] == "usaha"
    assert belajar.prediksi_berdasar_data(est)


def test_estimasi_produk_menyusut_ke_rata_rata_usaha():
    obs = [
        {"produk_id": "P", "elastis": 4.0}, {"produk_id": "P", "elastis": 4.0},
        {"produk_id": "Q", "elastis": 1.0}, {"produk_id": "Q", "elastis": 1.0},
    ]
    e_usaha = (1.5 * 2 + 10) / (2 + 4)             # 2,1667
    e_produk = (e_usaha * 1.0 + 8.0) / (1.0 + 2)   # 3,3889
    est = belajar._estimasi(obs, "P")
    assert est["sumber"] == "produk" and est["n_produk"] == 2
    assert abs(est["elastis"] - e_produk) < 1e-9
    assert e_usaha < est["elastis"] < 4.0
    # produk yang belum pernah dipromo jatuh ke rata-rata usaha
    est_baru = belajar._estimasi(obs, "Z")
    assert est_baru["sumber"] == "usaha"
    assert abs(est_baru["elastis"] - e_usaha) < 1e-9
