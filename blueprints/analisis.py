from waktu import hari_ini_wib
from datetime import date, datetime, timedelta

import pandas as pd
from flask import Blueprint, render_template, request, flash, redirect, url_for, session
from flask_login import login_required, current_user
from mlxtend.frequent_patterns import apriori

from extensions import db
from models import (
    Transaksi,
    TransaksiItem,
    Produk,
    RekomendasiBundling,
    RekomendasiBundlingItem,
    RekomendasiPromoProduk,
)
from profit_promo import (
    elastisitas_historis,
    usulkan_diskon,
    evaluasi_rekomendasi,
    evaluasi_rekomendasi_bundle,
    STATUS_LABEL,
    STATUS_BADGE,
    BUNDLE_LABEL,
    BUNDLE_BADGE,
)
from paket_utils import (
    bisa_jalankan_analisis_bundling,
    bisa_jalankan_analisis_promo,
    catat_analisis_bundling,
    catat_analisis_promo,
    sisa_kuota_analisis_bundling,
    sisa_kuota_analisis_promo,
)

analisis_bp = Blueprint("analisis", __name__)

# --- Preset "Sensitivitas" untuk analisis bundling ---------------------------
# Nilai asli (0-1) dipakai di mesin Apriori; yang ditampilkan ke pengguna
# selalu dalam bentuk persen (lihat template analisis_form.html).
DEFAULT_MIN_SUPPORT = 0.05
DEFAULT_MIN_CONFIDENCE = 0.3

SENSITIVITAS_PRESET = {
    "ketat": {"support": 0.08, "confidence": 0.50},
    "seimbang": {"support": DEFAULT_MIN_SUPPORT, "confidence": DEFAULT_MIN_CONFIDENCE},
    "longgar": {"support": 0.02, "confidence": 0.15},
}
SENSITIVITAS_DEFAULT = "seimbang"

DISKON_DEFAULT = 0.10  # 10% diskon dari harga normal sbg titik awal usulan

# Label kekuatan hubungan, diturunkan dari nilai lift.
LIFT_KUAT = 1.5
LIFT_SEDANG = 1.1

# Selisih (dalam poin persentase) di atas margin minimum UMKM yang masih
# dianggap "tipis"; di atas selisih ini dianggap "aman".
MARGIN_TIPIS_BUFFER = 3.0

# Minimal transaksi yang berisi >=2 produk berbeda, supaya analisis bundling
# punya cukup data untuk dipercaya.
MIN_TRANSAKSI_MULTI_PRODUK = 20

# Minimal total transaksi supaya analisis promosi otomatis punya cukup data
# pembanding antar periode.
MIN_TRANSAKSI_PROMO = 10

# --- Konfigurasi rekomendasi promosi otomatis (di luar bundling) ---
DEFAULT_HARI_WINDOW = 30  # panjang periode "baru-baru ini" vs "sebelumnya" (hari)
PILIHAN_HARI_WINDOW = (14, 30, 60)
DEFAULT_AMBANG_PENURUNAN = 0.30  # minimal turun 30% dibanding periode sebelumnya utk dianggap lambat laku
MIN_QTY_SEBELUMNYA = 1  # produk butuh histori penjualan di periode sebelumnya supaya ada pembanding

# Tingkatan diskon: (ambang penurunan minimal, diskon yg diusulkan, kunci tingkat urgensi).
# Dicek dari yg paling besar.
TIER_DISKON_LAMBAT_LAKU = [
    (1.0, 0.20, "tidak_laku"),   # tidak laku sama sekali di periode terbaru (qty 0)
    (0.5, 0.15, "turun_tajam"),  # turun >= 50%
    (0.0, 0.10, "turun_sedang"), # turun >= ambang minimal (default 30%)
]

TIER_LABEL = {
    "tidak_laku": "Tidak Laku Sama Sekali",
    "turun_tajam": "Turun Tajam",
    "turun_sedang": "Turun Sedang",
}
TIER_BADGE = {
    "tidak_laku": "danger",
    "turun_tajam": "warning",
    "turun_sedang": "secondary",
}


def _ambil_transaksi_items(umkm_id):
    """Ambil semua TransaksiItem milik UMKM ini (join lewat Transaksi utk isolasi data)."""
    return (
        db.session.query(TransaksiItem)
        .join(Transaksi, TransaksiItem.transaksi_id == Transaksi.id)
        .filter(Transaksi.umkm_id == umkm_id)
        .all()
    )


def _bangun_basket_df(items):
    """Preprocessing: ubah daftar item transaksi jadi tabel keranjang (basket) 0/1.
    Baris = 1 transaksi, kolom = produk_id, nilai True kalau produk itu ada di transaksi tsb."""
    baskets = {}
    for it in items:
        baskets.setdefault(it.transaksi_id, set()).add(it.produk_id)

    semua_produk_id = sorted({pid for s in baskets.values() for pid in s})
    if not semua_produk_id:
        return None

    data = [[pid in produk_set for pid in semua_produk_id] for produk_set in baskets.values()]
    return pd.DataFrame(data, columns=semua_produk_id)


def _kesiapan_data_bundling(umkm_id):
    """Ringkasan kesiapan data utk analisis bundling: jumlah transaksi, rentang
    tanggal, dan jumlah transaksi yang berisi >=2 produk berbeda (syarat
    sebenarnya supaya Apriori bisa menemukan pasangan produk)."""
    total_transaksi = Transaksi.query.filter_by(umkm_id=umkm_id).count()

    rentang = (
        db.session.query(db.func.min(Transaksi.tanggal), db.func.max(Transaksi.tanggal))
        .filter(Transaksi.umkm_id == umkm_id)
        .first()
    )
    tanggal_awal, tanggal_akhir = rentang if rentang else (None, None)

    sub = (
        db.session.query(
            TransaksiItem.transaksi_id.label("transaksi_id"),
            db.func.count(db.distinct(TransaksiItem.produk_id)).label("n_produk"),
        )
        .join(Transaksi, TransaksiItem.transaksi_id == Transaksi.id)
        .filter(Transaksi.umkm_id == umkm_id)
        .group_by(TransaksiItem.transaksi_id)
        .subquery()
    )
    jumlah_multi = (
        db.session.query(db.func.count()).select_from(sub).filter(sub.c.n_produk >= 2).scalar() or 0
    )

    siap = jumlah_multi >= MIN_TRANSAKSI_MULTI_PRODUK

    return {
        "total_transaksi": total_transaksi,
        "tanggal_awal": tanggal_awal,
        "tanggal_akhir": tanggal_akhir,
        "jumlah_multi": jumlah_multi,
        "minimal_multi": MIN_TRANSAKSI_MULTI_PRODUK,
        "siap": siap,
    }


def _kesiapan_data_promo(umkm_id):
    """Ringkasan kesiapan data utk analisis promosi otomatis: cukup sederhana,
    berbasis total transaksi dan rentang tanggal yang tercatat."""
    total_transaksi = Transaksi.query.filter_by(umkm_id=umkm_id).count()

    rentang = (
        db.session.query(db.func.min(Transaksi.tanggal), db.func.max(Transaksi.tanggal))
        .filter(Transaksi.umkm_id == umkm_id)
        .first()
    )
    tanggal_awal, tanggal_akhir = rentang if rentang else (None, None)

    siap = total_transaksi >= MIN_TRANSAKSI_PROMO

    return {
        "total_transaksi": total_transaksi,
        "tanggal_awal": tanggal_awal,
        "tanggal_akhir": tanggal_akhir,
        "minimal_transaksi": MIN_TRANSAKSI_PROMO,
        "siap": siap,
    }


def _ringkasan_terakhir_bundling(umkm_id):
    """Info analisis bundling terakhir kali dijalankan (utk ditampilkan di form)."""
    terakhir = (
        db.session.query(db.func.max(RekomendasiBundling.updated_at))
        .filter_by(umkm_id=umkm_id)
        .scalar()
    )
    if not terakhir:
        return None
    total = RekomendasiBundling.query.filter_by(umkm_id=umkm_id).count()
    pending = RekomendasiBundling.query.filter_by(umkm_id=umkm_id, status="pending").count()
    return {"waktu": terakhir, "total": total, "pending": pending}


def _ringkasan_terakhir_promo(umkm_id):
    """Info analisis promosi otomatis terakhir kali dijalankan (utk ditampilkan di form)."""
    terakhir = (
        db.session.query(db.func.max(RekomendasiPromoProduk.updated_at))
        .filter_by(umkm_id=umkm_id)
        .scalar()
    )
    if not terakhir:
        return None
    total = RekomendasiPromoProduk.query.filter_by(umkm_id=umkm_id).count()
    pending = RekomendasiPromoProduk.query.filter_by(umkm_id=umkm_id, status="pending").count()
    return {"waktu": terakhir, "total": total, "pending": pending}


def _label_kekuatan(lift):
    """Terjemahkan angka lift jadi label awam: Kuat / Sedang / Lemah."""
    lift = float(lift)
    if lift >= LIFT_KUAT:
        return "Kuat"
    if lift >= LIFT_SEDANG:
        return "Sedang"
    return "Lemah"


def _status_margin(margin_aktual, margin_minimum):
    """Aman kalau margin bundle/promosi cukup jauh di atas margin minimum
    UMKM; Tipis kalau nyaris pas di batas minimum."""
    selisih = float(margin_aktual) - float(margin_minimum)
    return "aman" if selisih > MARGIN_TIPIS_BUFFER else "tipis"


def _hitung_rules(df, min_support, min_confidence, ukuran_maks=2):
    """Jalankan Apriori (mlxtend) utk cari itemset frequent (ukuran 2..ukuran_maks),
    lalu hitung confidence & lift secara manual dari nilai support supaya tidak
    tergantung versi API association_rules() yang sering berubah antar rilis mlxtend.

    Untuk itemset berukuran k>2, confidence/lift dihitung dari "best split": semua
    kemungkinan pemisahan (k-1 produk) -> (1 produk) dicoba, dipilih arah dengan
    confidence tertinggi sebagai rule utama -- generalisasi dari logika pasangan
    A/B yang sudah ada, supaya perilaku ukuran=2 (default) persis sama seperti
    sebelumnya.
    """
    hasil = apriori(df, min_support=min_support, use_colnames=True, max_len=ukuran_maks)
    if hasil.empty:
        return []

    support_by_size = {}  # {ukuran_itemset: {frozenset(produk_ids): support}}
    for _, row in hasil.iterrows():
        itemset = frozenset(row["itemsets"])
        support_by_size.setdefault(len(itemset), {})[itemset] = row["support"]

    support_1 = {next(iter(k)): v for k, v in support_by_size.get(1, {}).items()}

    def support_of(subset):
        """Cari support subset produk manapun dari tabel hasil apriori (ukuran subset bisa 1..k-1)."""
        return support_by_size.get(len(subset), {}).get(frozenset(subset))

    rules = []
    for ukuran in range(2, ukuran_maks + 1):
        for itemset, sup_itemset in support_by_size.get(ukuran, {}).items():
            produk_ids = list(itemset)

            terbaik = None
            for i, consequent in enumerate(produk_ids):
                antecedent = frozenset(produk_ids[:i] + produk_ids[i + 1:])
                sup_antecedent = support_of(antecedent)
                sup_consequent = support_1.get(consequent)
                if not sup_antecedent or not sup_consequent:
                    continue

                confidence = sup_itemset / sup_antecedent
                lift = sup_itemset / (sup_antecedent * sup_consequent)

                if terbaik is None or confidence > terbaik["confidence"]:
                    # Urutan tampil: antecedent dulu, consequent (hasil best-split) di akhir.
                    urutan_produk = list(antecedent) + [consequent]
                    terbaik = {
                        "produk_ids": urutan_produk,
                        "support": sup_itemset,
                        "confidence": confidence,
                        "lift": lift,
                    }

            if terbaik and terbaik["confidence"] >= min_confidence:
                rules.append(terbaik)

    rules.sort(key=lambda r: r["lift"], reverse=True)
    return rules


def _hitung_harga_bundle(produk_list, margin_minimum_persen):
    """Usulkan harga bundle utk 2-4 produk: diskon dari harga normal, tapi tidak
    boleh membuat margin di bawah margin_minimum milik UMKM."""
    harga_normal = sum(float(p.harga_jual) for p in produk_list)
    total_hpp = sum(float(p.hpp) for p in produk_list)

    if margin_minimum_persen >= 100:
        harga_minimum_margin = harga_normal
    else:
        harga_minimum_margin = total_hpp / (1 - margin_minimum_persen / 100)

    harga_diskon = harga_normal * (1 - DISKON_DEFAULT)
    harga_bundle = max(harga_diskon, harga_minimum_margin)
    harga_bundle = min(harga_bundle, harga_normal)  # jangan lebih mahal dari beli satuan
    harga_bundle = round(harga_bundle / 500) * 500  # pembulatan ke Rp500 terdekat

    margin_aktual = ((harga_bundle - total_hpp) / harga_bundle * 100) if harga_bundle else 0
    return harga_bundle, margin_aktual


def _hitung_qty_per_produk(umkm_id, tanggal_awal, tanggal_akhir):
    """Total qty terjual per produk_id dalam rentang tanggal [awal, akhir] (inklusif)."""
    rows = (
        db.session.query(TransaksiItem.produk_id, db.func.sum(TransaksiItem.qty))
        .join(Transaksi, TransaksiItem.transaksi_id == Transaksi.id)
        .filter(
            Transaksi.umkm_id == umkm_id,
            Transaksi.tanggal >= tanggal_awal,
            Transaksi.tanggal <= tanggal_akhir,
        )
        .group_by(TransaksiItem.produk_id)
        .all()
    )
    return {produk_id: int(qty) for produk_id, qty in rows}


def _tentukan_diskon_lambat_laku(penurunan_persen):
    """Pilih persentase diskon & kunci tingkat urgensi berdasarkan seberapa
    besar penurunan penjualan (0-1)."""
    for ambang, diskon, tier in TIER_DISKON_LAMBAT_LAKU:
        if penurunan_persen >= ambang:
            return diskon, tier
    return TIER_DISKON_LAMBAT_LAKU[-1][1], TIER_DISKON_LAMBAT_LAKU[-1][2]


def _hitung_harga_diskon_produk(produk, diskon_persen, margin_minimum_persen):
    """Usulkan harga setelah diskon utk satu produk, tanpa membuat margin di bawah
    margin_minimum milik UMKM (logikanya sama dgn _hitung_harga_bundle, tapi 1 produk)."""
    harga_normal = float(produk.harga_jual)
    hpp = float(produk.hpp)

    if margin_minimum_persen >= 100:
        harga_minimum_margin = harga_normal
    else:
        harga_minimum_margin = hpp / (1 - margin_minimum_persen / 100)

    harga_diskon = harga_normal * (1 - diskon_persen)
    harga_final = max(harga_diskon, harga_minimum_margin)
    harga_final = min(harga_final, harga_normal)  # jangan lebih mahal dari harga normal
    harga_final = round(harga_final / 500) * 500  # pembulatan ke Rp500 terdekat
    harga_final = max(harga_final, 0)

    diskon_aktual_persen = ((harga_normal - harga_final) / harga_normal * 100) if harga_normal else 0
    margin_aktual = ((harga_final - hpp) / harga_final * 100) if harga_final else 0
    return harga_final, diskon_aktual_persen, margin_aktual


def _deteksi_produk_lambat_laku(umkm_id, hari_window, ambang_penurunan):
    """Bandingkan penjualan tiap produk pada periode 'baru-baru ini' vs periode
    'sebelumnya' (sama panjang, apple-to-apple, mengikuti pola before/after yang
    sudah dipakai di modul efektivitas promo).

    Produk ditandai lambat laku kalau:
    - punya histori penjualan di periode sebelumnya (ada baseline utk dibandingkan), DAN
    - penjualannya turun >= ambang_penurunan dibanding periode sebelumnya, DAN
    - qty di periode baru berada di bawah rata-rata qty produk lain pada periode yang sama
      (supaya bukan cuma menangkap 'musim sepi' yang dialami semua produk).
    """
    hari_ini = hari_ini_wib()
    tanggal_akhir_baru = hari_ini
    tanggal_awal_baru = hari_ini - timedelta(days=hari_window - 1)
    tanggal_akhir_sebelumnya = tanggal_awal_baru - timedelta(days=1)
    tanggal_awal_sebelumnya = tanggal_akhir_sebelumnya - timedelta(days=hari_window - 1)

    qty_baru = _hitung_qty_per_produk(umkm_id, tanggal_awal_baru, tanggal_akhir_baru)
    qty_sebelumnya = _hitung_qty_per_produk(umkm_id, tanggal_awal_sebelumnya, tanggal_akhir_sebelumnya)

    produk_list = Produk.query.filter_by(umkm_id=umkm_id).all()

    # Produk yg punya baseline (pernah terjual di periode sebelumnya) dipakai sbg
    # kelompok pembanding "wajar", supaya rata-ratanya tidak diseret turun oleh
    # produk yang memang baru/hampir tak pernah dijual sejak awal.
    produk_dgn_baseline = [p for p in produk_list if qty_sebelumnya.get(p.id, 0) >= MIN_QTY_SEBELUMNYA]
    if not produk_dgn_baseline:
        return [], tanggal_awal_baru, tanggal_akhir_baru, tanggal_awal_sebelumnya, tanggal_akhir_sebelumnya

    rata_rata_qty_baru = sum(qty_baru.get(p.id, 0) for p in produk_dgn_baseline) / len(produk_dgn_baseline)

    kandidat = []
    for p in produk_dgn_baseline:
        q_baru = qty_baru.get(p.id, 0)
        q_sebelum = qty_sebelumnya.get(p.id, 0)

        penurunan = (q_sebelum - q_baru) / q_sebelum

        if penurunan < ambang_penurunan:
            continue
        if q_baru > rata_rata_qty_baru:
            continue

        kandidat.append(
            {
                "produk": p,
                "qty_baru": q_baru,
                "qty_sebelumnya": q_sebelum,
                "rata_rata_qty_baru": rata_rata_qty_baru,
                "penurunan_persen": penurunan * 100,
            }
        )

    kandidat.sort(key=lambda k: k["penurunan_persen"], reverse=True)
    return kandidat, tanggal_awal_baru, tanggal_akhir_baru, tanggal_awal_sebelumnya, tanggal_akhir_sebelumnya


# ============================================================================
# Analisis Bundling
# ============================================================================

PILIHAN_UKURAN_BUNDLE = (2, 3, 4)
DEFAULT_UKURAN_BUNDLE_MAKS = 2


@analisis_bp.route("/analisis", methods=["GET"])
@login_required
def index():
    kesiapan = _kesiapan_data_bundling(current_user.umkm_id)
    ringkasan_terakhir = _ringkasan_terakhir_bundling(current_user.umkm_id)
    sisa_kuota_analisis = sisa_kuota_analisis_bundling(current_user.umkm)
    return render_template(
        "analisis_form.html",
        kesiapan=kesiapan,
        ringkasan_terakhir=ringkasan_terakhir,
        sensitivitas_preset=SENSITIVITAS_PRESET,
        sensitivitas_default=SENSITIVITAS_DEFAULT,
        kosong=request.args.get("kosong", ""),
        sisa_kuota_analisis=sisa_kuota_analisis,
        pilihan_ukuran_bundle=PILIHAN_UKURAN_BUNDLE,
        default_ukuran_bundle_maks=DEFAULT_UKURAN_BUNDLE_MAKS,
    )


@analisis_bp.route("/analisis/jalankan", methods=["POST"])
@login_required
def jalankan():
    try:
        min_support = float(request.form.get("min_support_persen", DEFAULT_MIN_SUPPORT * 100)) / 100
        min_confidence = float(request.form.get("min_confidence_persen", DEFAULT_MIN_CONFIDENCE * 100)) / 100
        ukuran_bundle_maks = int(request.form.get("ukuran_bundle_maks", DEFAULT_UKURAN_BUNDLE_MAKS))
    except ValueError:
        flash("Nilai sensitivitas harus berupa angka.", "danger")
        return redirect(url_for("analisis.index"))

    if not (0 < min_support <= 1) or not (0 < min_confidence <= 1):
        flash("Nilai sensitivitas (dalam persen) harus di antara 0 dan 100.", "danger")
        return redirect(url_for("analisis.index"))

    if ukuran_bundle_maks not in PILIHAN_UKURAN_BUNDLE:
        flash("Ukuran bundle tidak valid.", "danger")
        return redirect(url_for("analisis.index"))

    kesiapan = _kesiapan_data_bundling(current_user.umkm_id)
    if not kesiapan["siap"]:
        flash(
            f"Baru ada {kesiapan['jumlah_multi']} transaksi berisi 2 produk atau lebih, "
            f"minimal dibutuhkan {kesiapan['minimal_multi']}.",
            "warning",
        )
        return redirect(url_for("analisis.index"))

    boleh, sisa_kuota_analisis = bisa_jalankan_analisis_bundling(current_user.umkm)
    if not boleh:
        flash(
            "Kuota analisis bundling paket Free sudah habis bulan ini "
            f"(sisa {sisa_kuota_analisis}). Upgrade ke Pro untuk analisis tanpa batas.",
            "danger",
        )
        return redirect(url_for("analisis.index"))

    items = _ambil_transaksi_items(current_user.umkm_id)
    df = _bangun_basket_df(items)

    if df is None or len(df) < 2:
        flash(
            "Data transaksi belum cukup untuk dianalisis. Minimal butuh beberapa "
            "transaksi yang masing-masing berisi lebih dari 1 produk.",
            "warning",
        )
        return redirect(url_for("analisis.index"))

    rules = _hitung_rules(df, min_support, min_confidence, ukuran_maks=ukuran_bundle_maks)

    # Kuota dihitung sekali analisis benar-benar dijalankan (lolos semua
    # pengecekan kesiapan data di atas), tidak peduli hasilnya ketemu pola
    # atau tidak.
    catat_analisis_bundling(db, current_user.umkm_id)

    if not rules:
        db.session.commit()
        return redirect(url_for("analisis.index", kosong="pola"))

    produk_map = {p.id: p for p in Produk.query.filter_by(umkm_id=current_user.umkm_id).all()}
    umkm_margin_minimum = float(current_user.umkm.margin_minimum)

    # Peta rekomendasi lama (utk upsert), key = frozenset produk_id anggota bundle,
    # supaya bundle dgn anggota sama (urutan apapun) tetap dianggap "sudah ada".
    existing_map = {
        frozenset(r.produk_ids): r
        for r in RekomendasiBundling.query.filter_by(umkm_id=current_user.umkm_id).all()
    }

    id_hasil = []
    for r in rules:
        produk_list = [produk_map.get(pid) for pid in r["produk_ids"]]
        if not all(produk_list):
            continue

        harga_bundle, _margin_aktual = _hitung_harga_bundle(produk_list, umkm_margin_minimum)

        existing = existing_map.get(frozenset(r["produk_ids"]))

        if existing:
            existing.support = r["support"]
            existing.confidence = r["confidence"]
            existing.lift = r["lift"]
            existing.harga_bundle = harga_bundle
            # Susun ulang item sesuai urutan best-split terbaru (antecedent -> consequent).
            for it in list(existing.items):
                db.session.delete(it)
            db.session.flush()
            for urutan, pid in enumerate(r["produk_ids"]):
                db.session.add(RekomendasiBundlingItem(rekom_id=existing.id, produk_id=pid, urutan=urutan))
            rekom = existing
        else:
            rekom = RekomendasiBundling(
                umkm_id=current_user.umkm_id,
                support=r["support"],
                confidence=r["confidence"],
                lift=r["lift"],
                harga_bundle=harga_bundle,
                status="pending",
            )
            db.session.add(rekom)
            db.session.flush()  # supaya rekom.id terisi utk item & disimpan di session
            for urutan, pid in enumerate(r["produk_ids"]):
                db.session.add(RekomendasiBundlingItem(rekom_id=rekom.id, produk_id=pid, urutan=urutan))

        id_hasil.append(rekom.id)

    db.session.commit()

    # Pola Post/Redirect/Get: hasil disimpan di session, halaman hasil dibuka lewat GET
    # supaya refresh browser tidak memicu peringatan "kirim ulang formulir".
    session["analisis_bundling_hasil_ids"] = id_hasil
    flash(f"Analisis selesai: {len(id_hasil)} rekomendasi bundling disimpan/diperbarui.", "success")
    return redirect(url_for("analisis.hasil"))


@analisis_bp.route("/analisis/hasil", methods=["GET"])
@login_required
def hasil():
    id_hasil = session.get("analisis_bundling_hasil_ids")
    if not id_hasil:
        flash("Belum ada hasil analisis untuk ditampilkan. Jalankan analisis terlebih dahulu.", "warning")
        return redirect(url_for("analisis.index"))

    rekom_list = (
        RekomendasiBundling.query.filter(
            RekomendasiBundling.id.in_(id_hasil),
            RekomendasiBundling.umkm_id == current_user.umkm_id,
        )
        .order_by(RekomendasiBundling.lift.desc())
        .all()
    )

    umkm_margin_minimum = float(current_user.umkm.margin_minimum)

    hasil_kartu = []
    for rekom in rekom_list:
        produk_list = rekom.produk_list
        harga_normal = sum(float(p.harga_jual) for p in produk_list)
        total_hpp = sum(float(p.hpp) for p in produk_list)
        harga_bundle = float(rekom.harga_bundle)
        margin_aktual = ((harga_bundle - total_hpp) / harga_bundle * 100) if harga_bundle else 0

        ev_bundle = evaluasi_rekomendasi_bundle(rekom)

        hasil_kartu.append(
            {
                "rekom": rekom,
                "profit": ev_bundle,
                "profit_label": BUNDLE_LABEL[ev_bundle["status"]],
                "profit_badge": BUNDLE_BADGE[ev_bundle["status"]],
                "produk_list": produk_list,
                "harga_normal": harga_normal,
                "harga_bundle": harga_bundle,
                "hemat": max(harga_normal - harga_bundle, 0),
                "margin_aktual": margin_aktual,
                "margin_minimum": umkm_margin_minimum,
                "status_margin": _status_margin(margin_aktual, umkm_margin_minimum),
                "label_kekuatan": _label_kekuatan(rekom.lift),
            }
        )

    return render_template("analisis_hasil.html", hasil=hasil_kartu)


# ============================================================================
# Analisis Promosi Otomatis (produk lambat laku)
# ============================================================================

@analisis_bp.route("/analisis/promo-otomatis", methods=["GET"])
@login_required
def promo_otomatis_index():
    kesiapan = _kesiapan_data_promo(current_user.umkm_id)
    ringkasan_terakhir = _ringkasan_terakhir_promo(current_user.umkm_id)
    return render_template(
        "analisis_promo_form.html",
        kesiapan=kesiapan,
        ringkasan_terakhir=ringkasan_terakhir,
        default_hari_window=DEFAULT_HARI_WINDOW,
        pilihan_hari_window=PILIHAN_HARI_WINDOW,
        default_ambang_penurunan_persen=DEFAULT_AMBANG_PENURUNAN * 100,
        kosong=request.args.get("kosong", ""),
        sisa_kuota_promo=sisa_kuota_analisis_promo(current_user.umkm),
    )


@analisis_bp.route("/analisis/promo-otomatis/jalankan", methods=["POST"])
@login_required
def promo_otomatis_jalankan():
    try:
        hari_window = int(request.form.get("hari_window", DEFAULT_HARI_WINDOW))
        ambang_penurunan = float(
            request.form.get("ambang_penurunan_persen", DEFAULT_AMBANG_PENURUNAN * 100)
        ) / 100
    except ValueError:
        flash("Nilai periode/ambang penurunan harus berupa angka.", "danger")
        return redirect(url_for("analisis.promo_otomatis_index"))

    if hari_window < 7:
        flash("Periode analisis minimal 7 hari, supaya datanya cukup untuk dibandingkan.", "danger")
        return redirect(url_for("analisis.promo_otomatis_index"))

    if not (0 < ambang_penurunan < 1):
        flash("Ambang penurunan harus di antara 0% dan 100% (misal 30% untuk turun 30%).", "danger")
        return redirect(url_for("analisis.promo_otomatis_index"))

    boleh, sisa_kuota_promo = bisa_jalankan_analisis_promo(current_user.umkm)
    if not boleh:
        flash(
            "Kuota analisis promosi paket Free sudah habis bulan ini "
            f"(sisa {sisa_kuota_promo}). Upgrade ke Pro untuk analisis tanpa batas.",
            "danger",
        )
        return redirect(url_for("analisis.promo_otomatis_index"))

    kesiapan = _kesiapan_data_promo(current_user.umkm_id)
    if not kesiapan["siap"]:
        flash(
            f"Baru ada {kesiapan['total_transaksi']} transaksi tercatat, "
            f"minimal dibutuhkan {kesiapan['minimal_transaksi']}.",
            "warning",
        )
        return redirect(url_for("analisis.promo_otomatis_index"))

    (
        kandidat,
        tanggal_awal_baru,
        tanggal_akhir_baru,
        tanggal_awal_sebelumnya,
        tanggal_akhir_sebelumnya,
    ) = _deteksi_produk_lambat_laku(current_user.umkm_id, hari_window, ambang_penurunan)

    if not kandidat:
        return redirect(url_for("analisis.promo_otomatis_index", kosong="pola"))

    umkm_margin_minimum = float(current_user.umkm.margin_minimum)

    dilewati = 0
    id_hasil = []
    for k in kandidat:
        produk = k["produk"]
        penurunan_rasio = k["penurunan_persen"] / 100
        diskon_tier, tier = _tentukan_diskon_lambat_laku(penurunan_rasio)
        elastisitas, _n, _cakupan = elastisitas_historis(current_user.umkm_id, produk.id)

        # Diskon dipilih lewat hitungan profit (syarat impas), bukan tangga tetap.
        harga_final, ev = usulkan_diskon(
            lambda d, p=produk: _hitung_harga_diskon_produk(p, d, umkm_margin_minimum)[0],
            produk.harga_jual,
            produk.hpp,
            k["qty_baru"],
            k["qty_sebelumnya"],
            diskon_tier,
            elastisitas,
        )
        if harga_final is None:
            dilewati += 1  # diskon apa pun tidak menambah profit -> tidak direkomendasikan
            continue
        diskon_aktual_persen = ev["diskon_persen"]

        existing = RekomendasiPromoProduk.query.filter_by(
            umkm_id=current_user.umkm_id, produk_id=produk.id, alasan="lambat_laku"
        ).first()

        if existing:
            existing.hari_window = hari_window
            existing.qty_periode_baru = k["qty_baru"]
            existing.qty_periode_sebelumnya = k["qty_sebelumnya"]
            existing.rata_rata_qty_produk_lain = k["rata_rata_qty_baru"]
            existing.penurunan_persen = k["penurunan_persen"]
            existing.diskon_persen_usulan = diskon_aktual_persen
            existing.harga_setelah_diskon = harga_final
            rekom = existing
        else:
            rekom = RekomendasiPromoProduk(
                umkm_id=current_user.umkm_id,
                produk_id=produk.id,
                alasan="lambat_laku",
                hari_window=hari_window,
                qty_periode_baru=k["qty_baru"],
                qty_periode_sebelumnya=k["qty_sebelumnya"],
                rata_rata_qty_produk_lain=k["rata_rata_qty_baru"],
                penurunan_persen=k["penurunan_persen"],
                diskon_persen_usulan=diskon_aktual_persen,
                harga_setelah_diskon=harga_final,
                status="pending",
            )
            db.session.add(rekom)
            db.session.flush()

        id_hasil.append(rekom.id)

    if not id_hasil:
        db.session.rollback()
        flash(
            f"{dilewati} produk lambat laku terdeteksi, tetapi diskon apa pun akan "
            "menurunkan profit, jadi tidak ada promo yang direkomendasikan.",
            "info",
        )
        return redirect(url_for("analisis.promo_otomatis_index"))

    # Kuota hanya berkurang kalau analisis benar-benar menghasilkan rekomendasi
    # (satu commit dengan penyimpanan rekomendasinya).
    catat_analisis_promo(db, current_user.umkm_id)
    db.session.commit()

    session["analisis_promo_hasil"] = {
        "ids": id_hasil,
        "hari_window": hari_window,
        "tanggal_awal_baru": tanggal_awal_baru.isoformat(),
        "tanggal_akhir_baru": tanggal_akhir_baru.isoformat(),
        "tanggal_awal_sebelumnya": tanggal_awal_sebelumnya.isoformat(),
        "tanggal_akhir_sebelumnya": tanggal_akhir_sebelumnya.isoformat(),
    }
    flash(
        f"Analisis selesai: {len(id_hasil)} rekomendasi promosi produk lambat laku disimpan/diperbarui"
        + (f" ({dilewati} produk dilewati karena diskon akan merugikan)." if dilewati else "."),
        "success",
    )
    return redirect(url_for("analisis.promo_otomatis_hasil"))


@analisis_bp.route("/analisis/promo-otomatis/hasil", methods=["GET"])
@login_required
def promo_otomatis_hasil():
    data_sesi = session.get("analisis_promo_hasil")
    if not data_sesi:
        flash("Belum ada hasil analisis untuk ditampilkan. Jalankan analisis terlebih dahulu.", "warning")
        return redirect(url_for("analisis.promo_otomatis_index"))

    rekom_list = (
        RekomendasiPromoProduk.query.filter(
            RekomendasiPromoProduk.id.in_(data_sesi["ids"]),
            RekomendasiPromoProduk.umkm_id == current_user.umkm_id,
        )
        .order_by(RekomendasiPromoProduk.penurunan_persen.desc())
        .all()
    )

    umkm_margin_minimum = float(current_user.umkm.margin_minimum)

    hasil_kartu = []
    for rekom in rekom_list:
        produk = rekom.produk
        harga_final = float(rekom.harga_setelah_diskon)
        hpp = float(produk.hpp)
        margin_aktual = ((harga_final - hpp) / harga_final * 100) if harga_final else 0
        penurunan_rasio = float(rekom.penurunan_persen) / 100
        _diskon_terpilih, tier = _tentukan_diskon_lambat_laku(penurunan_rasio)

        ev_profit = evaluasi_rekomendasi(rekom)

        hasil_kartu.append(
            {
                "rekom": rekom,
                "produk": produk,
                "profit": ev_profit,
                "profit_label": ev_profit["label"],
                "profit_badge": ev_profit["badge"],
                "harga_final": harga_final,
                "margin_aktual": margin_aktual,
                "margin_minimum": umkm_margin_minimum,
                "status_margin": _status_margin(margin_aktual, umkm_margin_minimum),
                "tier": tier,
                "tier_label": TIER_LABEL[tier],
                "tier_badge": TIER_BADGE[tier],
            }
        )

    return render_template(
        "analisis_promo_hasil.html",
        hasil=hasil_kartu,
        hari_window=data_sesi["hari_window"],
        tanggal_awal_baru=date.fromisoformat(data_sesi["tanggal_awal_baru"]),
        tanggal_akhir_baru=date.fromisoformat(data_sesi["tanggal_akhir_baru"]),
        tanggal_awal_sebelumnya=date.fromisoformat(data_sesi["tanggal_awal_sebelumnya"]),
        tanggal_akhir_sebelumnya=date.fromisoformat(data_sesi["tanggal_akhir_sebelumnya"]),
    )
