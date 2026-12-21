"""validate_and_normalize: grounding produk/ID dan verifikasi angka."""
import pytest

from ai.response_validator import validate_and_normalize

CONTEXT = {
    "produk": {"jumlah": 2, "items": [
        {"id": "a1", "nama": "Kopi", "harga_jual": 15000.0, "margin_persen": 40.0},
        {"id": "b2", "nama": "Roti", "harga_jual": 12500.0, "margin_persen": 44.0},
    ]},
    "penjualan": {"jumlah_transaksi": 120, "omzet": 4500000.0, "profit": 1350000.0},
    "rekomendasi_bundling": [{"rekomendasi_id": "r1", "produk": [{"nama": "Kopi"}, {"nama": "Roti"}],
                              "support": 0.256, "confidence": 0.62, "lift": 1.85, "harga_bundle": 25000.0}],
    "rekomendasi_promo": [],
}


def test_produk_dan_id_karangan_dibuang():
    hasil = validate_and_normalize({
        "answer": "Coba bundling.", "related_products": ["Kopi", "Es Krim Fiktif"],
        "recommendation_ids": ["r1", "id-palsu"],
    }, CONTEXT)
    assert hasil["related_products"] == ["Kopi"]
    assert hasil["recommendation_ids"] == ["r1"]


def test_jawaban_tanpa_answer_ditolak():
    with pytest.raises(ValueError):
        validate_and_normalize({"answer": "  "}, CONTEXT)


def test_angka_cocok_data_terverifikasi():
    hasil = validate_and_normalize({
        "answer": "ok",
        "facts": ["Harga bundle Rp 25.000, lift 1,85, confidence 62%", "Omzet Rp 4.500.000 dari 120 transaksi"],
    }, CONTEXT)
    assert hasil["grounding"]["numbers_verified"] is True
    assert hasil["grounding"]["numbers_unverified"] == []


def test_angka_tidak_cocok_ditandai():
    hasil = validate_and_normalize({"answer": "ok", "facts": ["Harga bundle Rp 27.000, lift 2,40"]}, CONTEXT)
    assert hasil["grounding"]["numbers_verified"] is False
    assert "Rp 27.000" in hasil["grounding"]["numbers_unverified"]
    assert "2,40" in hasil["grounding"]["numbers_unverified"]
