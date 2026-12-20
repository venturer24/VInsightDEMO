"""Perhitungan promo sadar-profit untuk VInsight.

Prinsip: setiap angka keluar dari rumus + data transaksi UMKM itu sendiri.
Tidak ada tebakan kenaikan penjualan. Kalau datanya belum cukup untuk
memprediksi, sistem hanya menampilkan SYARAT IMPAS dan membandingkannya
dengan penjualan periode sebelumnya (target realistis = "pulih ke level lama").

Modul ini tidak mengubah skema database.
"""
import math

import belajar  # satu-satunya sumber elastisitas, agar simulator & rekomendasi sepakat
from extensions import db
from models import Transaksi, TransaksiItem

KANDIDAT_DISKON = [0.05, 0.10, 0.15, 0.20, 0.25, 0.30]

STATUS_RUGI = "rugi"
STATUS_TIDAK_DISARANKAN = "tidak_disarankan"
STATUS_LAYAK = "layak"
STATUS_TERBUKTI = "terbukti"  # layak + prediksi dari histori promo sendiri

STATUS_LABEL = {
    STATUS_RUGI: "Jangan dipakai",
    STATUS_TIDAK_DISARANKAN: "Tidak disarankan",
    STATUS_LAYAK: "Perlu dicoba dulu",
    STATUS_TERBUKTI: "Kemungkinan untung",
}
# Di bawah jumlah promo terukur ini, status "terbukti" hanya indikasi awal.
MIN_PROMO_LABEL_PENUH = 6
LABEL_INDIKASI_AWAL = "Indikasi awal, data masih sedikit"


def label_status(status, n_total):
    """Label tampil untuk status promo; 'Kemungkinan untung' baru dipakai bila
    data cukup (>= MIN_PROMO_LABEL_PENUH promo terukur)."""
    if status == STATUS_TERBUKTI and (n_total or 0) < MIN_PROMO_LABEL_PENUH:
        return LABEL_INDIKASI_AWAL
    return STATUS_LABEL[status]


def badge_status(status, n_total):
    if status == STATUS_TERBUKTI and (n_total or 0) < MIN_PROMO_LABEL_PENUH:
        return "info"
    return STATUS_BADGE[status]


STATUS_BADGE = {
    STATUS_RUGI: "danger",
    STATUS_TIDAK_DISARANKAN: "danger",
    STATUS_LAYAK: "warning",
    STATUS_TERBUKTI: "success",
}


def evaluasi(harga_normal, hpp, harga_promo, qty_baru, qty_sebelumnya, elastisitas=None):
    """Evaluasi satu skenario diskon untuk satu produk.

    Semua qty = jumlah terjual dalam satu periode dengan panjang yang sama
    (periode terbaru vs periode sebelumnya, seperti analisis lambat laku).

    - Baseline (tanpa promo)  : qty_baru x margin_normal
    - Syarat impas            : qty promo >= qty_baru x margin_normal / margin_promo
    - Target realistis        : kembali ke qty_sebelumnya
    - Prediksi (opsional)     : qty_baru x (1 + elastisitas x diskon)
    """
    harga_normal = float(harga_normal)
    hpp = float(hpp)
    harga_promo = float(harga_promo)
    qty_baru = int(qty_baru or 0)
    qty_sebelumnya = int(qty_sebelumnya or 0)

    margin_normal = harga_normal - hpp
    margin_promo = harga_promo - hpp
    diskon = (harga_normal - harga_promo) / harga_normal if harga_normal else 0.0

    hasil = {
        "diskon_persen": diskon * 100,
        "margin_normal_unit": margin_normal,
        "margin_promo_unit": margin_promo,
        "qty_impas": None,
        "kenaikan_impas_persen": None,
        "target_pulih": qty_sebelumnya,
        "delta_profit_jika_pulih": None,
        "qty_prediksi": None,
        "delta_profit_prediksi": None,
        "status": STATUS_RUGI,
    }

    if margin_promo <= 0:
        return hasil

    # Baseline 0 (produk tidak laku sama sekali): satu unit terjual sudah menambah profit.
    qty_impas = max(1, math.ceil(qty_baru * margin_normal / margin_promo))
    hasil["qty_impas"] = qty_impas
    if qty_baru > 0:
        hasil["kenaikan_impas_persen"] = (qty_impas / qty_baru - 1) * 100

    profit_tanpa_promo = qty_baru * margin_normal
    hasil["delta_profit_jika_pulih"] = qty_sebelumnya * margin_promo - profit_tanpa_promo

    # Pulih ke level lama pun tidak menambah profit -> tidak ada gunanya diskon.
    if hasil["delta_profit_jika_pulih"] <= 0:
        hasil["status"] = STATUS_TIDAK_DISARANKAN
        return hasil

    hasil["status"] = STATUS_LAYAK
    if elastisitas is not None:
        qty_prediksi = round(belajar.ramal_qty(qty_baru, diskon, elastisitas))
        hasil["qty_prediksi"] = qty_prediksi
        hasil["delta_profit_prediksi"] = qty_prediksi * margin_promo - profit_tanpa_promo
        if qty_prediksi >= qty_impas and hasil["delta_profit_prediksi"] > 0:
            hasil["status"] = STATUS_TERBUKTI
        else:
            hasil["status"] = STATUS_TIDAK_DISARANKAN
    return hasil


def elastisitas_historis(umkm_id, produk_id=None):
    """Elastisitas dari promo SELESAI milik UMKM sendiri (lewat belajar.py).

    Mengembalikan (nilai, jumlah_sampel, cakupan) HANYA bila datanya cukup;
    kalau masih bertumpu pada asumsi umum, mengembalikan (None, n, None)
    sehingga rekomendasi tidak pernah dibangun di atas tebakan."""
    est = belajar.estimasi_elastisitas(umkm_id, produk_id)
    if not belajar.prediksi_berdasar_data(est):
        return None, est["n_total"], None
    if est["n_produk"] >= belajar.MIN_PROMO_PRODUK_PREDIKSI:
        return est["elastis"], est["n_produk"], "produk"
    return est["elastis"], est["n_total"], "umkm"


def usulkan_diskon(hitung_harga, harga_normal, hpp, qty_baru, qty_sebelumnya,
                   diskon_tier, elastisitas=None):
    """Pilih diskon berdasarkan hitungan, bukan tangga tetap.

    hitung_harga(diskon_0_1) -> harga final (sudah menghormati margin minimum
    dan pembulatan, mis. lewat _hitung_harga_diskon_produk di analisis.py).

    - Ada elastisitas: ambil diskon dengan delta profit prediksi tertinggi
      di antara yang memenuhi syarat impas.
    - Belum ada elastisitas: mulai dari diskon tangga lama, turunkan sampai
      syarat impas masih terkejar oleh target pulih; kalau tidak ada yang
      memenuhi -> tidak ada rekomendasi.
    Mengembalikan (harga_final, hasil_evaluasi) atau (None, None).
    """
    kandidat = sorted({round(d, 2) for d in KANDIDAT_DISKON + [round(diskon_tier, 2)]})
    skenario = []
    for d in kandidat:
        harga = hitung_harga(d)
        if harga >= float(harga_normal):
            continue  # diskon tertahan margin minimum / tidak ada ruang
        skenario.append((harga, evaluasi(harga_normal, hpp, harga, qty_baru, qty_sebelumnya, elastisitas)))

    # buang duplikat harga (akibat pembulatan / batas margin minimum)
    unik = {}
    for harga, ev in skenario:
        unik.setdefault(harga, ev)
    skenario = sorted(unik.items())

    if elastisitas is not None:
        layak = [(h, ev) for h, ev in skenario if ev["status"] == STATUS_TERBUKTI]
        if not layak:
            return None, None
        return max(layak, key=lambda x: x[1]["delta_profit_prediksi"])

    layak = [(h, ev) for h, ev in skenario
             if ev["status"] == STATUS_LAYAK and ev["diskon_persen"] <= diskon_tier * 100 + 0.01]
    if not layak:
        return None, None
    # diskon terbesar yang masih lolos syarat impas, tidak melebihi usulan tangga
    return max(layak, key=lambda x: x[1]["diskon_persen"])


def evaluasi_rekomendasi(rekom):
    """Evaluasi rekomendasi promo produk yang sudah tersimpan (untuk halaman detail)."""
    produk = rekom.produk
    elastisitas, n, cakupan = elastisitas_historis(rekom.umkm_id, rekom.produk_id)
    ev = evaluasi(
        produk.harga_jual, produk.hpp, rekom.harga_setelah_diskon,
        rekom.qty_periode_baru, rekom.qty_periode_sebelumnya, elastisitas,
    )
    ev["elastisitas"] = elastisitas
    ev["sampel"] = n
    ev["cakupan"] = cakupan
    n_total = belajar.estimasi_elastisitas(rekom.umkm_id, rekom.produk_id)["n_total"]
    ev["n_total"] = n_total
    ev["label"] = label_status(ev["status"], n_total)
    ev["badge"] = badge_status(ev["status"], n_total)
    return ev


# ============================================================================
# Bundling
# ============================================================================

BUNDLE_RUGI = "rugi"
BUNDLE_BUTUH_BUKTI = "butuh_bukti"
BUNDLE_LABEL = {
    BUNDLE_RUGI: "Jangan dipakai",
    BUNDLE_BUTUH_BUKTI: "Perlu dicoba dulu",
}
BUNDLE_BADGE = {BUNDLE_RUGI: "danger", BUNDLE_BUTUH_BUKTI: "warning"}


def hitung_transaksi_bersama(umkm_id, produk_ids, tanggal_awal=None, tanggal_akhir=None):
    """Jumlah transaksi milik UMKM yang memuat SEMUA produk dalam bundle.

    Tanpa tanggal: seluruh transaksi usaha (cakupan sama dengan analisis Apriori).
    Dengan tanggal_awal/tanggal_akhir (inklusif): hanya transaksi di rentang itu,
    dipakai untuk membandingkan periode sebelum vs sesudah promo.
    Untuk satu produk, hasilnya = jumlah transaksi yang memuat produk itu."""
    produk_ids = list(produk_ids)
    if not produk_ids:
        return 0
    query = (
        db.session.query(TransaksiItem.transaksi_id)
        .join(Transaksi, TransaksiItem.transaksi_id == Transaksi.id)
        .filter(Transaksi.umkm_id == umkm_id, TransaksiItem.produk_id.in_(produk_ids))
    )
    if tanggal_awal is not None:
        query = query.filter(Transaksi.tanggal >= tanggal_awal)
    if tanggal_akhir is not None:
        query = query.filter(Transaksi.tanggal <= tanggal_akhir)
    return (
        query.group_by(TransaksiItem.transaksi_id)
        .having(db.func.count(db.func.distinct(TransaksiItem.produk_id)) == len(set(produk_ids)))
        .count()
    )


def evaluasi_bundle(harga_normal, total_hpp, harga_bundle, n_bersama, margin_item_tambahan=None):
    """Hitungan profit bundle, murni dari harga, HPP, dan riwayat pembelian bersama.

    - Diskon bundle = harga_normal - harga_bundle (hilang di tiap bundle terjual).
    - Pembeli yang SUDAH membeli kombinasi ini (n_bersama) otomatis menikmati diskon,
      jadi profit berkurang n_bersama x diskon  (batas bawah / skenario terburuk).
    - Syarat impas: tambahan pembelian bundle harus menutup profit yang hilang.
      Berapa banyak yang dibutuhkan bergantung pada ASAL tambahan itu, jadi ada dua
      skenario:
        1) Pembeli BARU (tidak membeli apa pun dari bundle sebelumnya): tiap pembeli
           menambah profit sebesar margin_bundle  ->  diskon / margin_bundle.
        2) Pembeli LAMA yang menambah produk (sebelumnya hanya membeli sebagian
           bundle dengan harga normal): tiap pembeli hanya menambah profit sebesar
           margin_item_tambahan - diskon  ->  diskon / (margin_item_tambahan - diskon).
           Skenario ini butuh margin_item_tambahan (margin produk yang ditambahkan,
           yaitu produk consequent/terakhir pada bundle). Bila margin itu tidak
           lebih besar dari diskon, skenario ini tidak pernah impas.
      Kenyataannya biasanya campuran keduanya, jadi kebutuhan sebenarnya ada di
      antara kedua angka. Skenario 2 selalu >= skenario 1.
    Kenaikan penjualan bundle sengaja TIDAK diramal: belum ada data historis bundle
    yang cukup sebagai dasar.
    """
    harga_normal = float(harga_normal)
    total_hpp = float(total_hpp)
    harga_bundle = float(harga_bundle)
    n_bersama = int(n_bersama or 0)

    diskon_rp = max(harga_normal - harga_bundle, 0.0)
    margin_normal = harga_normal - total_hpp
    margin_bundle = harga_bundle - total_hpp

    hasil = {
        "harga_normal": harga_normal,
        "harga_bundle": harga_bundle,
        "diskon_rp": diskon_rp,
        "diskon_persen": (diskon_rp / harga_normal * 100) if harga_normal else 0.0,
        "margin_normal_unit": margin_normal,
        "margin_bundle_unit": margin_bundle,
        "n_bersama": n_bersama,
        # Skenario 1: tambahan = pembeli baru
        "kenaikan_impas_persen": None,
        "transaksi_tambahan_impas": None,
        # Skenario 2: tambahan = pembeli lama yang menambah produk
        "margin_tambahan_bersih_unit": None,
        "impas_tambah_mungkin": None,
        "kenaikan_impas_tambah_persen": None,
        "transaksi_tambahan_impas_tambah": None,
        "profit_hilang_maks": n_bersama * diskon_rp,
        "status": BUNDLE_BUTUH_BUKTI,
    }
    if margin_bundle <= 0:
        hasil["status"] = BUNDLE_RUGI
        return hasil

    hasil["kenaikan_impas_persen"] = diskon_rp / margin_bundle * 100
    hasil["transaksi_tambahan_impas"] = math.ceil(n_bersama * diskon_rp / margin_bundle)

    if margin_item_tambahan is not None:
        bersih = float(margin_item_tambahan) - diskon_rp
        hasil["margin_tambahan_bersih_unit"] = bersih
        hasil["impas_tambah_mungkin"] = bersih > 0
        if bersih > 0:
            hasil["kenaikan_impas_tambah_persen"] = diskon_rp / bersih * 100
            hasil["transaksi_tambahan_impas_tambah"] = math.ceil(n_bersama * diskon_rp / bersih)
    return hasil


def evaluasi_rekomendasi_bundle(rekom):
    """Evaluasi rekomendasi bundling tersimpan (kartu hasil & halaman detail)."""
    produk_list = rekom.produk_list
    # Produk terakhir = consequent hasil best-split Apriori: yang "ditambahkan" oleh
    # pembeli yang sudah membeli produk lainnya (lihat analisis._hitung_rules).
    tambahan = produk_list[-1]
    return evaluasi_bundle(
        sum(float(p.harga_jual) for p in produk_list),
        sum(float(p.hpp) for p in produk_list),
        rekom.harga_bundle,
        hitung_transaksi_bersama(rekom.umkm_id, [p.id for p in produk_list]),
        margin_item_tambahan=float(tambahan.harga_jual) - float(tambahan.hpp),
    )


# ============================================================================
# Pemeriksaan harga promo yang benar-benar dipakai (dicatat pengguna)
# ============================================================================

HARGA_RUGI = "rugi"
HARGA_DI_BAWAH_MARGIN = "di_bawah_margin"
HARGA_AMAN = "aman"
HARGA_LABEL = {
    HARGA_RUGI: "Di bawah modal",
    HARGA_DI_BAWAH_MARGIN: "Di bawah margin minimum",
    HARGA_AMAN: "Sesuai margin",
}
HARGA_BADGE = {HARGA_RUGI: "danger", HARGA_DI_BAWAH_MARGIN: "warning", HARGA_AMAN: "success"}

# Harga usulan sistem dibulatkan ke Rp500 terdekat (lihat analisis.py), jadi bisa
# turun sampai Rp250 di bawah harga minimum teoretis. Selisih sekecil itu tidak
# dianggap pelanggaran supaya usulan sistem sendiri tidak ikut ditandai.
PEMBULATAN_HARGA = 500
TOLERANSI_PEMBULATAN = PEMBULATAN_HARGA / 2


def periksa_harga_promo(harga_promo, total_hpp, margin_minimum_persen):
    """Bandingkan harga promo aktual dengan modal (HPP) dan margin minimum UMKM.

    total_hpp = HPP satu produk, atau jumlah HPP semua produk dalam satu paket.
    Mengembalikan None bila harga promo tidak dicatat."""
    if harga_promo is None:
        return None
    harga = float(harga_promo)
    hpp = float(total_hpp)
    margin_min = float(margin_minimum_persen or 0)

    harga_minimum = None
    if margin_min < 100:
        harga_minimum = hpp / (1 - margin_min / 100)
    harga_minimum_aman = (
        math.ceil(harga_minimum / PEMBULATAN_HARGA) * PEMBULATAN_HARGA
        if harga_minimum is not None else None
    )

    margin_persen = ((harga - hpp) / harga * 100) if harga > 0 else None

    if harga <= hpp:
        status = HARGA_RUGI
    elif harga_minimum is not None and harga + TOLERANSI_PEMBULATAN < harga_minimum:
        status = HARGA_DI_BAWAH_MARGIN
    else:
        status = HARGA_AMAN

    return {
        "status": status,
        "harga_promo": harga,
        "total_hpp": hpp,
        "margin_persen": margin_persen,
        "margin_minimum": margin_min,
        "harga_minimum": harga_minimum_aman,
    }
