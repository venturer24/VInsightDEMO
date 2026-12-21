"""evaluasi() di profit_promo: rugi, impas, layak, terbukti + label data tipis."""
import profit_promo as pp

HARGA, HPP = 10000, 6000  # margin normal Rp4.000/unit


def test_rugi_bila_harga_promo_di_bawah_modal():
    ev = pp.evaluasi(HARGA, HPP, harga_promo=5500, qty_baru=10, qty_sebelumnya=20)
    assert ev["status"] == pp.STATUS_RUGI
    assert ev["qty_impas"] is None


def test_impas_pulih_ke_level_lama_tidak_menambah_profit():
    # promo 20% -> margin Rp2.000; pulih ke 20 unit = 40.000 = profit tanpa promo (10 x 4.000)
    ev = pp.evaluasi(HARGA, HPP, harga_promo=8000, qty_baru=10, qty_sebelumnya=20)
    assert ev["qty_impas"] == 20
    assert ev["delta_profit_jika_pulih"] == 0
    assert ev["status"] == pp.STATUS_TIDAK_DISARANKAN


def test_layak_bila_pulih_menambah_profit():
    ev = pp.evaluasi(HARGA, HPP, harga_promo=8000, qty_baru=10, qty_sebelumnya=25)
    assert ev["delta_profit_jika_pulih"] == 10000
    assert ev["status"] == pp.STATUS_LAYAK
    assert abs(ev["kenaikan_impas_persen"] - 100.0) < 1e-6


def test_terbukti_bila_ramalan_melewati_syarat_impas():
    # elastisitas 6, diskon 20% -> qty 10 x 2,2 = 22 >= impas 20, profit +4.000
    ev = pp.evaluasi(HARGA, HPP, 8000, qty_baru=10, qty_sebelumnya=25, elastisitas=6.0)
    assert ev["qty_prediksi"] == 22
    assert ev["status"] == pp.STATUS_TERBUKTI


def test_tidak_disarankan_bila_ramalan_di_bawah_impas():
    ev = pp.evaluasi(HARGA, HPP, 8000, qty_baru=10, qty_sebelumnya=25, elastisitas=1.5)
    assert ev["status"] == pp.STATUS_TIDAK_DISARANKAN


def test_label_data_tipis_dan_label_penuh():
    assert pp.label_status(pp.STATUS_TERBUKTI, 3) == "Indikasi awal, data masih sedikit"
    assert pp.label_status(pp.STATUS_TERBUKTI, 5) == "Indikasi awal, data masih sedikit"
    assert pp.label_status(pp.STATUS_TERBUKTI, 6) == "Kemungkinan untung"
    # status lain tidak terpengaruh jumlah data
    assert pp.label_status(pp.STATUS_RUGI, 2) == "Jangan dipakai"
