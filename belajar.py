"""Mesin "makin lama dipakai, makin pintar" + target bulanan.

Ide dasarnya sederhana dan bisa dijelaskan ke pemilik usaha:

* Setiap promo diskon produk yang sudah SELESAI dan terukur (qty sebelum vs
  sesudah, tersimpan di RiwayatPromoProduk) menghasilkan satu pengamatan
  "sensitivitas diskon": berapa % penjualan naik untuk tiap 1% diskon.
* Simulator memakai angka itu untuk meramal promo berikutnya. Awalnya hanya
  memakai asumsi umum (PRIOR); makin banyak promo terukur, makin besar bobot
  data milik usaha itu sendiri (shrinkage / rata-rata berbobot), dan makin
  kecil bobot asumsi.
* Akurasi dihitung jujur: tiap promo lama diramal ulang HANYA dengan promo
  yang selesai sebelum promo itu dimulai, lalu dibandingkan dengan hasil nyata.

Batasan yang sengaja diakui (ditampilkan juga di UI):
* Pengukuran "sebelum vs sesudah" belum memisahkan efek musim/hari raya.
* Besar diskon yang dipakai = diskon aktual dari harga promo yang dicatat
  pengguna (dibanding harga jual produk saat ini). Bila harga promo tidak
  dicatat, dipakai diskon yang diusulkan sistem.
* Hanya promo diskon produk tunggal yang dipakai untuk meramal. Bundling
  ditampilkan sebagai hasil terukur, belum diramal.
"""
from waktu import hari_ini_wib
from calendar import monthrange
from datetime import date, timedelta

from sqlalchemy import func

from extensions import db
from models import (
    Produk,
    RekomendasiPromoProduk,
    RiwayatPromoProduk,
    Transaksi,
    TransaksiItem,
)

# --- Parameter model ---------------------------------------------------------
PRIOR_ELASTISITAS = 1.5     # asumsi awal: tiap 1% diskon -> penjualan naik 1,5%
BOBOT_PRIOR = 2.0           # asumsi awal setara "2 promo imajiner"
BOBOT_PRODUK = 1.0          # seberapa cepat estimasi per produk menyimpang dari rata-rata usaha
MAKS_ELASTISITAS_OBS = 8.0  # batas atas satu pengamatan (cegah outlier merusak model)
MIN_ELASTISITAS_OBS = -1.0  # batas bawah: promo yang gagal (penjualan turun) ikut dipelajari
BATAS_KENAIKAN = 3.0        # ramalan kenaikan qty maksimal +300%
MIN_QTY_BASELINE = 3        # promo dengan qty sebelum < ini terlalu tipis untuk dipelajari
MIN_PROMO_AKURASI = 3       # tampilkan angka akurasi hanya bila >= 3 promo terukur
JENDELA_AKURASI = 10        # akurasi = rata-rata dari N promo terukur terakhir
HARI_BASELINE = 30          # basis laju penjualan harian untuk ramalan promo
HARI_SARAN_MAKS = 7         # saran target mengasumsikan promo maksimal 7 hari
MIN_PROMO_PRODUK_PREDIKSI = 2  # ramalan dianggap "berdasar data" bila >= 2 promo produk itu sendiri...
MIN_PROMO_USAHA_PREDIKSI = 3   # ...atau >= 3 promo terukur milik usaha (selain itu hanya asumsi umum)


# ============================================================================
# Pengamatan dari promo yang sudah terukur
# ============================================================================

def _diskon_promo(rw, rk):
    """Diskon (0..1) yang dipakai untuk satu promo, plus sumbernya.

    Utamakan diskon aktual dari harga promo yang dicatat pengguna:
        diskon = (harga_normal - harga_promo) / harga_normal
    Bila harga promo tidak dicatat (atau tidak masuk akal), pakai diskon usulan.
    """
    usulan = float(rk.diskon_persen_usulan or 0) / 100.0
    if rw.harga_promo:
        harga_normal = float(rk.produk.harga_jual or 0)
        if harga_normal > 0:
            aktual = (harga_normal - float(rw.harga_promo)) / harga_normal
            if 0 < aktual < 1:
                return aktual, "aktual"
    return usulan, "usulan"


def _observasi_produk(umkm_id, hari_ini=None):
    """Promo diskon produk yang sudah selesai & layak dipelajari, urut waktu."""
    hari_ini = hari_ini or hari_ini_wib()
    rows = (
        db.session.query(RiwayatPromoProduk, RekomendasiPromoProduk)
        .join(RekomendasiPromoProduk, RiwayatPromoProduk.rekomendasi_id == RekomendasiPromoProduk.id)
        .filter(
            RekomendasiPromoProduk.umkm_id == umkm_id,
            RiwayatPromoProduk.periode_selesai < hari_ini,
        )
        .order_by(RiwayatPromoProduk.periode_mulai.asc())
        .all()
    )
    hasil = []
    for rw, rk in rows:
        diskon, sumber_diskon = _diskon_promo(rw, rk)
        q_sebelum = int(rw.qty_before or 0)
        q_sesudah = int(rw.qty_after or 0)
        if diskon <= 0 or q_sebelum < MIN_QTY_BASELINE:
            continue
        kenaikan = q_sesudah / q_sebelum - 1.0
        # Boleh negatif: promo yang justru menurunkan penjualan juga harus terpelajari.
        elastis = max(MIN_ELASTISITAS_OBS, min(kenaikan / diskon, MAKS_ELASTISITAS_OBS))
        hasil.append(
            {
                "riwayat_id": rw.id,
                "produk_id": rk.produk_id,
                "mulai": rw.periode_mulai,
                "selesai": rw.periode_selesai,
                "diskon": diskon,
                "diskon_sumber": sumber_diskon,
                "qty_sebelum": q_sebelum,
                "qty_sesudah": q_sesudah,
                "elastis": elastis,
            }
        )
    return hasil


def _estimasi(observasi, produk_id=None):
    """Estimasi sensitivitas diskon (elastisitas) dgn shrinkage bertingkat:
    asumsi umum -> rata-rata usaha -> produk tertentu."""
    n_total = len(observasi)
    jumlah = sum(o["elastis"] for o in observasi)
    e_usaha = (PRIOR_ELASTISITAS * BOBOT_PRIOR + jumlah) / (BOBOT_PRIOR + n_total)

    if produk_id is None:
        return {
            "elastis": e_usaha,
            "n_produk": 0,
            "n_total": n_total,
            "sumber": "usaha" if n_total else "asumsi",
        }

    obs_p = [o for o in observasi if o["produk_id"] == produk_id]
    n_p = len(obs_p)
    e_produk = (e_usaha * BOBOT_PRODUK + sum(o["elastis"] for o in obs_p)) / (BOBOT_PRODUK + n_p)
    if n_p:
        sumber = "produk"
    elif n_total:
        sumber = "usaha"
    else:
        sumber = "asumsi"
    return {"elastis": e_produk, "n_produk": n_p, "n_total": n_total, "sumber": sumber}


def estimasi_elastisitas(umkm_id, produk_id=None, sebelum=None):
    """Estimasi saat ini. `sebelum` (date) membatasi hanya promo yang selesai
    sebelum tanggal itu -- dipakai untuk replay akurasi tanpa kebocoran data."""
    obs = _observasi_produk(umkm_id)
    if sebelum is not None:
        obs = [o for o in obs if o["selesai"] < sebelum]
    return _estimasi(obs, produk_id)


def prediksi_berdasar_data(est):
    """True bila ramalan memakai cukup promo terukur milik usaha sendiri.
    False = ramalan masih bertumpu pada asumsi umum (PRIOR), jadi tidak boleh
    dipakai untuk menyatakan sebuah promo \"pasti menambah profit\"."""
    return (
        est["n_produk"] >= MIN_PROMO_PRODUK_PREDIKSI
        or est["n_total"] >= MIN_PROMO_USAHA_PREDIKSI
    )


def ramal_qty(qty_dasar, diskon, elastis):
    """Ramalan qty selama promo: qty_dasar * (1 + elastis * diskon), dengan batas atas."""
    kenaikan = min(max(elastis * diskon, 0.0), BATAS_KENAIKAN)
    return qty_dasar * (1.0 + kenaikan)


# ============================================================================
# Akurasi prediksi (replay tanpa kebocoran)
# ============================================================================

def _skor(prediksi, aktual):
    """1 - |selisih| / nilai terbesar, dibatasi 0..1. Simetris & aman saat aktual = 0."""
    penyebut = max(prediksi, aktual, 1.0)
    return max(0.0, 1.0 - abs(prediksi - aktual) / penyebut)


def hitung_akurasi(umkm_id):
    """Akurasi ramalan qty untuk promo terukur terakhir.

    Tiap promo diramal ulang hanya dengan promo yang SELESAI SEBELUM promo itu
    mulai. Juga dikembalikan skor 'tebakan tanpa belajar' (anggap penjualan tidak
    berubah) sebagai pembanding, supaya angka akurasi tidak menyesatkan.
    """
    obs = _observasi_produk(umkm_id)
    n = len(obs)
    hasil = {
        "n_promo": n,
        "cukup": n >= MIN_PROMO_AKURASI,
        "min_promo": MIN_PROMO_AKURASI,
        "akurasi": None,
        "akurasi_tanpa_belajar": None,
        "tren": None,
    }
    if not hasil["cukup"]:
        return hasil

    skor_model, skor_naif = [], []
    for o in obs:
        sebelum = [x for x in obs if x["selesai"] < o["mulai"]]
        e = _estimasi(sebelum, o["produk_id"])["elastis"]
        pred = ramal_qty(o["qty_sebelum"], o["diskon"], e)
        skor_model.append(_skor(pred, o["qty_sesudah"]))
        skor_naif.append(_skor(o["qty_sebelum"], o["qty_sesudah"]))

    terakhir = skor_model[-JENDELA_AKURASI:]
    hasil["akurasi"] = sum(terakhir) / len(terakhir) * 100
    hasil["akurasi_tanpa_belajar"] = sum(skor_naif[-JENDELA_AKURASI:]) / len(terakhir) * 100
    if len(skor_model) >= 2 * MIN_PROMO_AKURASI:
        paruh = len(skor_model) // 2
        awal = sum(skor_model[:paruh]) / paruh * 100
        akhir = sum(skor_model[paruh:]) / (len(skor_model) - paruh) * 100
        hasil["tren"] = akhir - awal
    return hasil


# ============================================================================
# Simulasi ramalan promo (dipakai saran di kartu target)
# ============================================================================

def laju_harian(umkm_id, produk_id, hari_ini=None, hari=HARI_BASELINE):
    """Rata-rata qty terjual per hari untuk satu produk dalam N hari terakhir."""
    hari_ini = hari_ini or hari_ini_wib()
    awal = hari_ini - timedelta(days=hari - 1)
    total = (
        db.session.query(func.coalesce(func.sum(TransaksiItem.qty), 0))
        .join(Transaksi, TransaksiItem.transaksi_id == Transaksi.id)
        .filter(
            Transaksi.umkm_id == umkm_id,
            TransaksiItem.produk_id == produk_id,
            Transaksi.tanggal >= awal,
            Transaksi.tanggal <= hari_ini,
        )
        .scalar()
    )
    return float(total or 0) / hari


def simulasikan(umkm, produk, diskon_persen, hari, hari_ini=None):
    """Ramal hasil promo diskon satu produk. Return dict siap tampil.

    Semua uang dalam rupiah; qty dalam unit. `baseline` = tanpa promo,
    `promo` = dengan promo; `selisih_*` = promo - baseline.
    """
    diskon = diskon_persen / 100.0
    est = estimasi_elastisitas(umkm.id, produk.id)
    laju = laju_harian(umkm.id, produk.id, hari_ini)

    harga = float(produk.harga_jual)
    hpp = float(produk.hpp)
    harga_promo = harga * (1 - diskon)

    qty_base = laju * hari
    qty_promo = ramal_qty(qty_base, diskon, est["elastis"])

    omzet_base = qty_base * harga
    profit_base = qty_base * (harga - hpp)
    omzet_promo = qty_promo * harga_promo
    profit_promo = qty_promo * (harga_promo - hpp)

    margin_promo = ((harga_promo - hpp) / harga_promo * 100) if harga_promo > 0 else 0.0
    margin_min = float(umkm.margin_minimum or 0)

    # Berapa kenaikan qty minimal supaya profit tidak turun?
    laba_unit_base = harga - hpp
    laba_unit_promo = harga_promo - hpp
    if laba_unit_promo > 0 and laba_unit_base > 0:
        qty_impas_naik = (laba_unit_base / laba_unit_promo - 1) * 100
    else:
        qty_impas_naik = None

    # --- Profit-aware: semua dari rumus, bukan tebakan ---------------------
    dasar_data = prediksi_berdasar_data(est)
    margin_aman = margin_promo >= margin_min
    qty_impas = (qty_base * laba_unit_base / laba_unit_promo) if (laba_unit_promo > 0 and laba_unit_base > 0) else None

    # Batas diskon: di atas ini rugi per unit / melanggar margin minimum.
    diskon_maks_rugi = max((harga - hpp) / harga * 100, 0.0) if harga > 0 else 0.0
    if margin_min >= 100:
        diskon_maks_margin = 0.0
    else:
        harga_min = hpp / (1 - margin_min / 100)
        diskon_maks_margin = max((1 - harga_min / harga) * 100, 0.0) if harga > 0 else 0.0

    if laba_unit_promo <= 0:
        putusan = "rugi_unit"
    elif not dasar_data:
        putusan = "belum_terbukti"
    elif profit_promo - profit_base >= 0:
        putusan = "layak"
    else:
        putusan = "tidak_layak"

    # Diskon dengan profit ramalan tertinggi (hanya bila ramalan berdasar data
    # dan diskon tidak melanggar margin minimum).
    diskon_terbaik = None
    if dasar_data and qty_base > 0:
        for d in range(1, int(min(diskon_maks_margin, diskon_maks_rugi, 90.0)) + 1):
            h_d = harga * (1 - d / 100.0)
            profit_d = ramal_qty(qty_base, d / 100.0, est["elastis"]) * (h_d - hpp)
            if profit_d - profit_base > 0 and (
                diskon_terbaik is None or profit_d > diskon_terbaik["profit"]
            ):
                diskon_terbaik = {
                    "diskon_persen": d,
                    "profit": profit_d,
                    "selisih_profit": profit_d - profit_base,
                }

    return {
        "produk": produk,
        "diskon_persen": diskon_persen,
        "hari": hari,
        "elastis": est["elastis"],
        "sumber": est["sumber"],
        "n_produk": est["n_produk"],
        "n_total": est["n_total"],
        "ada_penjualan": laju > 0,
        "laju_harian": laju,
        "harga": harga,
        "harga_promo": harga_promo,
        "qty_base": qty_base,
        "qty_promo": qty_promo,
        "kenaikan_qty_persen": (qty_promo / qty_base - 1) * 100 if qty_base else 0.0,
        "omzet_base": omzet_base,
        "omzet_promo": omzet_promo,
        "profit_base": profit_base,
        "profit_promo": profit_promo,
        "selisih_omzet": omzet_promo - omzet_base,
        "selisih_profit": profit_promo - profit_base,
        "margin_promo": margin_promo,
        "margin_minimum": margin_min,
        "margin_aman": margin_aman,
        "qty_impas_naik_persen": qty_impas_naik,
        "qty_impas": qty_impas,
        "dasar_data": dasar_data,
        "putusan": putusan,
        "diskon_maks_rugi": diskon_maks_rugi,
        "diskon_maks_margin": diskon_maks_margin,
        "diskon_terbaik": diskon_terbaik,
    }


# ============================================================================
# Target bulanan
# ============================================================================

def target_bulan(umkm_id, tahun, bulan):
    from models_belajar import TargetBulanan

    return TargetBulanan.query.filter_by(umkm_id=umkm_id, tahun=tahun, bulan=bulan).first()


def target_terakhir(umkm_id):
    """Target bulan sebelumnya yang paling baru (untuk mengisi otomatis form bulan baru)."""
    from models_belajar import TargetBulanan

    return (
        TargetBulanan.query.filter_by(umkm_id=umkm_id)
        .order_by(TargetBulanan.tahun.desc(), TargetBulanan.bulan.desc())
        .first()
    )


def _realisasi_bulan(umkm_id, hari_ini):
    """Omzet & profit dari tanggal 1 sampai hari ini (agregasi di sisi database)."""
    awal = hari_ini.replace(day=1)
    omzet = (
        db.session.query(func.coalesce(func.sum(Transaksi.total), 0))
        .filter(Transaksi.umkm_id == umkm_id, Transaksi.tanggal >= awal, Transaksi.tanggal <= hari_ini)
        .scalar()
    )
    hpp = (
        db.session.query(func.coalesce(func.sum(TransaksiItem.qty * Produk.hpp), 0))
        .join(Transaksi, TransaksiItem.transaksi_id == Transaksi.id)
        .join(Produk, TransaksiItem.produk_id == Produk.id)
        .filter(Transaksi.umkm_id == umkm_id, Transaksi.tanggal >= awal, Transaksi.tanggal <= hari_ini)
        .scalar()
    )
    omzet, hpp = float(omzet or 0), float(hpp or 0)
    return {"omzet": omzet, "profit": omzet - hpp}


def saran_pengejar_target(umkm, jenis, kurang, sisa_hari, hari_ini=None):
    """Satu promo paling efektif untuk mengejar kekurangan target.

    Kandidat: rekomendasi promo diskon produk yang belum ditolak. Tiap kandidat
    disimulasikan (dengan model yang sudah belajar dari usaha ini) untuk
    min(7, sisa_hari) hari; yang margin-nya di bawah margin minimum dibuang;
    dipilih yang tambahan omzet/profitnya paling besar dan positif.
    """
    hari = max(1, min(HARI_SARAN_MAKS, sisa_hari))
    kandidat = RekomendasiPromoProduk.query.filter(
        RekomendasiPromoProduk.umkm_id == umkm.id,
        RekomendasiPromoProduk.status != "ditolak",
    ).all()

    terbaik = None
    for rk in kandidat:
        produk = rk.produk
        diskon = float(rk.diskon_persen_usulan or 0)
        if produk is None or diskon <= 0:
            continue
        sim = simulasikan(umkm, produk, diskon, hari, hari_ini)
        if not sim["ada_penjualan"] or not sim["margin_aman"]:
            continue
        # Profit-aware: saran hanya dari ramalan berdasar data usaha sendiri
        # (bukan asumsi umum) dan tidak boleh rugi per unit.
        if not sim["dasar_data"] or sim["putusan"] == "rugi_unit":
            continue
        # Target profit: promo harus benar-benar diperkirakan menambah profit.
        if jenis != "omzet" and sim["putusan"] != "layak":
            continue
        tambahan = sim["selisih_omzet"] if jenis == "omzet" else sim["selisih_profit"]
        if tambahan <= 0:
            continue
        if terbaik is None or tambahan > terbaik["tambahan"]:
            terbaik = {
                "rekom_id": rk.id,
                "produk": produk.nama,
                "diskon_persen": diskon,
                "hari": hari,
                "tambahan": tambahan,
                "selisih_profit": sim["selisih_profit"],
                "menutup_persen": min(tambahan / kurang * 100, 100) if kurang > 0 else 100,
                "sumber": sim["sumber"],
            }
    return terbaik


def bangun_target(umkm, hari_ini=None):
    """Data kartu 'Target & Kemajuan' di dashboard. None-safe: selalu mengembalikan dict."""
    hari_ini = hari_ini or hari_ini_wib()
    tahun, bulan = hari_ini.year, hari_ini.month
    tgt = target_bulan(umkm.id, tahun, bulan)
    terakhir = target_terakhir(umkm.id)

    dasar = {
        "ada": False,
        "jenis_default": terbaik_jenis(terakhir),
        "nilai_default": float(terakhir.nilai) if terakhir else None,
        "bulan": bulan,
        "tahun": tahun,
    }
    if tgt is None:
        return dasar

    jumlah_hari = monthrange(tahun, bulan)[1]
    hari_berjalan = hari_ini.day
    sisa_hari = jumlah_hari - hari_ini.day + 1  # termasuk hari ini

    real = _realisasi_bulan(umkm.id, hari_ini)[tgt.jenis]
    nilai = float(tgt.nilai)
    kurang = max(nilai - real, 0.0)
    rata_sekarang = real / hari_berjalan
    butuh_per_hari = kurang / sisa_hari if sisa_hari else kurang
    proyeksi = rata_sekarang * jumlah_hari

    if kurang <= 0:
        status = "tercapai"
    elif proyeksi >= nilai:
        status = "on_track"
    else:
        status = "perlu_dikejar"

    saran = None
    if kurang > 0:
        saran = saran_pengejar_target(umkm, tgt.jenis, kurang, sisa_hari, hari_ini)

    dasar.update(
        {
            "ada": True,
            "jenis": tgt.jenis,
            "target": nilai,
            "realisasi": real,
            "persen": min(real / nilai * 100, 100) if nilai else 0.0,
            "persen_asli": (real / nilai * 100) if nilai else 0.0,
            "kurang": kurang,
            "sisa_hari": sisa_hari,
            "butuh_per_hari": butuh_per_hari,
            "rata_sekarang": rata_sekarang,
            "proyeksi": proyeksi,
            "status": status,
            "saran": saran,
            "akurasi": hitung_akurasi(umkm.id),
        }
    )
    return dasar


def terbaik_jenis(terakhir):
    return terakhir.jenis if terakhir else "omzet"
