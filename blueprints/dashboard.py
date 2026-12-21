from waktu import hari_ini_wib
from datetime import date, datetime, timedelta

from flask import Blueprint, render_template, request, flash, url_for
from flask_login import login_required, current_user
from sqlalchemy import func

import belajar
from extensions import db
from models import (
    Transaksi,
    TransaksiItem,
    Produk,
    RekomendasiBundling,
    RiwayatPromo,
    RekomendasiPromoProduk,
    RiwayatPromoProduk,
)

dashboard_bp = Blueprint("dashboard", __name__)

# Kunci -> label pilihan cepat. "custom" ditangani terpisah.
PERIODE_PILIHAN = [
    ("7", "7 hari"),
    ("30", "30 hari"),
    ("bulan_ini", "Bulan ini"),
    ("custom", "Kustom"),
]
BATAS_HARI_KUSTOM = 366
AMBANG_SEGERA_BERAKHIR = 7  # hari


def _parse_tanggal(teks):
    try:
        return datetime.strptime(teks, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _tentukan_periode(hari_ini):
    """Return (kunci_periode, mulai, selesai). Selesai inklusif."""
    kunci = request.args.get("periode", "30")

    if kunci == "custom":
        mulai = _parse_tanggal(request.args.get("dari"))
        selesai = _parse_tanggal(request.args.get("sampai"))
        if not mulai or not selesai:
            flash("Tanggal kustom tidak valid, ditampilkan 30 hari terakhir.", "warning")
        else:
            if mulai > selesai:
                mulai, selesai = selesai, mulai
            if (selesai - mulai).days + 1 > BATAS_HARI_KUSTOM:
                flash(f"Rentang maksimal {BATAS_HARI_KUSTOM} hari, ditampilkan 30 hari terakhir.", "warning")
            else:
                return "custom", mulai, selesai
        kunci = "30"

    if kunci == "7":
        return "7", hari_ini - timedelta(days=6), hari_ini
    if kunci == "bulan_ini":
        return "bulan_ini", hari_ini.replace(day=1), hari_ini
    return "30", hari_ini - timedelta(days=29), hari_ini


def _ringkasan(umkm_id, mulai, selesai):
    """Agregasi di sisi database (tanpa memuat semua transaksi ke memori)."""
    omzet, jumlah = (
        db.session.query(
            func.coalesce(func.sum(Transaksi.total), 0), func.count(Transaksi.id)
        )
        .filter(
            Transaksi.umkm_id == umkm_id,
            Transaksi.tanggal >= mulai,
            Transaksi.tanggal <= selesai,
        )
        .one()
    )
    hpp = (
        db.session.query(func.coalesce(func.sum(TransaksiItem.qty * Produk.hpp), 0))
        .join(Transaksi, TransaksiItem.transaksi_id == Transaksi.id)
        .join(Produk, TransaksiItem.produk_id == Produk.id)
        .filter(
            Transaksi.umkm_id == umkm_id,
            Transaksi.tanggal >= mulai,
            Transaksi.tanggal <= selesai,
        )
        .scalar()
    )
    omzet, hpp = float(omzet), float(hpp)
    profit = omzet - hpp
    return {
        "omzet": omzet,
        "hpp": hpp,
        "profit": profit,
        "margin": (profit / omzet * 100) if omzet else 0.0,
        "jumlah": int(jumlah),
        "rata_rata": (omzet / jumlah) if jumlah else 0.0,
    }


def _delta_persen(sekarang, sebelumnya):
    """Perubahan relatif dalam %. None kalau pembanding 0 (tidak bisa dibagi)."""
    if not sebelumnya:
        return None
    return (sekarang - sebelumnya) / abs(sebelumnya) * 100


BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]
AMBANG_STABIL = 0.5   # perubahan < 0,5% dianggap stabil


def _tgl(d):
    return f"{d.day} {BULAN[d.month - 1]}"


def _tgl_lengkap(d):
    return f"{d.day} {BULAN[d.month - 1]} {d.year}"


def _rp(x):
    return "Rp " + f"{x:,.0f}".replace(",", ".")


def _pct(v):
    return f"{abs(v):.1f}".replace(".", ",") + "%"


def _seri_per_hari(umkm_id, mulai, selesai):
    """Return {tanggal: [omzet, hpp]} dari agregasi SQL per hari."""
    hasil = {}
    for tgl, omzet in (
        db.session.query(Transaksi.tanggal, func.sum(Transaksi.total))
        .filter(Transaksi.umkm_id == umkm_id, Transaksi.tanggal >= mulai, Transaksi.tanggal <= selesai)
        .group_by(Transaksi.tanggal)
        .all()
    ):
        hasil[tgl] = [float(omzet or 0), 0.0]
    for tgl, hpp in (
        db.session.query(Transaksi.tanggal, func.sum(TransaksiItem.qty * Produk.hpp))
        .join(TransaksiItem, TransaksiItem.transaksi_id == Transaksi.id)
        .join(Produk, TransaksiItem.produk_id == Produk.id)
        .filter(Transaksi.umkm_id == umkm_id, Transaksi.tanggal >= mulai, Transaksi.tanggal <= selesai)
        .group_by(Transaksi.tanggal)
        .all()
    ):
        hasil.setdefault(tgl, [0.0, 0.0])[1] = float(hpp or 0)
    return hasil


def _arah(delta):
    if delta is None:
        return 0
    if abs(delta) < AMBANG_STABIL:
        return 0
    return 1 if delta > 0 else -1


def _frasa(nama, delta, sekarang, sebelumnya):
    """Kalimat perubahan, mis. 'omzet naik 12,5%'. Return (arah, teks)."""
    if delta is None:  # pembanding 0 -> tidak ada persen, pakai selisih mutlak
        arah = 1 if sekarang > sebelumnya else (-1 if sekarang < sebelumnya else 0)
        kata = {1: "naik", -1: "turun", 0: "stabil"}[arah]
        return arah, f"{nama} {kata}"
    arah = _arah(delta)
    if arah == 0:
        return 0, f"{nama} stabil"
    return arah, f"{nama} {'naik' if arah > 0 else 'turun'} {_pct(delta)}"


# (arah omzet, arah profit) -> (level, sambungan, penutup)
_POLA_HIGHLIGHT = {
    (1, 1): ("success", " dan ", " Tren Performa Positif."),
    (1, 0): ("primary", ", ", "."),
    (1, -1): ("warning", ", tapi ", " Margin Mengalami Penurunan."),
    (0, 1): ("success", ", ", "."),
    (0, 0): ("neutral", "", ""),
    (0, -1): ("warning", ", tapi ", "."),
    (-1, 1): ("primary", ", tapi ", " margin keuntungan meningkat."),
    (-1, 0): ("warning", ", ", "."),
    (-1, -1): ("danger", " dan ", " dibanding periode sebelumnya."),
}


def _bangun_highlight(kini, lalu, seri_kini, label_lalu):
    chips = []
    if seri_kini:
        tgl_terbaik, (omzet_terbaik, _) = max(seri_kini.items(), key=lambda kv: kv[1][0])
        if omzet_terbaik > 0:
            chips.append(
                f"Hari terbaik: {HARI[tgl_terbaik.weekday()]}, {_tgl(tgl_terbaik)} ({_rp(omzet_terbaik)})"
            )

    if kini["jumlah"] == 0:
        return {"level": "neutral", "judul": "Belum ada transaksi pada periode ini.",
                "sub": "Coba pilih periode yang lebih panjang atau tambahkan transaksi.", "chips": []}

    if lalu["jumlah"] == 0:
        return {
            "level": "primary",
            "judul": f"Omzet {_rp(kini['omzet'])} dari {kini['jumlah']} transaksi, profit {_rp(kini['profit'])}.",
            "sub": "Belum ada data periode sebelumnya sebagai pembanding.",
            "chips": chips,
        }

    d_omzet = _delta_persen(kini["omzet"], lalu["omzet"])
    d_profit = _delta_persen(kini["profit"], lalu["profit"])
    a_o, t_o = _frasa("omzet", d_omzet, kini["omzet"], lalu["omzet"])
    a_p, t_p = _frasa("profit", d_profit, kini["profit"], lalu["profit"])

    level, sambung, penutup = _POLA_HIGHLIGHT[(a_o, a_p)]
    if (a_o, a_p) == (0, 0):
        judul = "Performa stabil dibanding periode sebelumnya."
    else:
        judul = (t_o[0].upper() + t_o[1:]) + sambung + t_p + penutup

    selisih_margin = kini["margin"] - lalu["margin"]
    if abs(selisih_margin) >= 0.1:
        arah = "naik" if selisih_margin > 0 else "turun"
        chips.append(f"Margin {arah} {abs(selisih_margin):.1f} poin ke {kini['margin']:.1f}%".replace(".", ","))
    d_trx = _delta_persen(kini["jumlah"], lalu["jumlah"])
    if d_trx is not None and abs(d_trx) >= AMBANG_STABIL:
        chips.append(f"Transaksi {'naik' if d_trx > 0 else 'turun'} {_pct(d_trx)} ({kini['jumlah']} transaksi)")

    return {"level": level, "judul": judul, "sub": f"Dibandingkan dengan {label_lalu}.", "chips": chips[:3]}


TOP_N = 5


def _susun_top(baris, n=TOP_N):
    """baris: list dict {nama, qty, omzet, profit}. Return top-n per metrik + porsi + catatan."""
    hasil = {"ada_data": bool(baris), "catatan": None}
    for kunci in ("omzet", "profit", "qty"):
        total = sum(b[kunci] for b in baris)
        urut = sorted(baris, key=lambda b: b[kunci], reverse=True)[:n]
        hasil[kunci] = [
            {
                "nama": b["nama"],
                "nilai": b[kunci],
                "porsi": (b[kunci] / total * 100) if total > 0 else None,
            }
            for b in urut
        ]

    # Catatan yang paling berguna: produk terlaris belum tentu paling menguntungkan.
    if hasil["omzet"] and hasil["profit"]:
        top_omzet = hasil["omzet"][0]["nama"]
        top_profit = hasil["profit"][0]["nama"]
        if top_omzet != top_profit and len(baris) > 1:
            hasil["catatan"] = (
                f"{top_omzet} paling besar omzetnya, tetapi {top_profit} yang paling menguntungkan."
            )
    return hasil


def _top_produk(umkm_id, mulai, selesai):
    rows = (
        db.session.query(
            Produk.nama,
            func.sum(TransaksiItem.qty),
            func.sum(TransaksiItem.subtotal),
            func.sum(TransaksiItem.subtotal - TransaksiItem.qty * Produk.hpp),
        )
        .select_from(TransaksiItem)
        .join(Transaksi, TransaksiItem.transaksi_id == Transaksi.id)
        .join(Produk, TransaksiItem.produk_id == Produk.id)
        .filter(
            Transaksi.umkm_id == umkm_id,
            Transaksi.tanggal >= mulai,
            Transaksi.tanggal <= selesai,
        )
        .group_by(Produk.id, Produk.nama)
        .all()
    )
    baris = [
        {"nama": nama, "qty": int(qty or 0), "omzet": float(omzet or 0), "profit": float(profit or 0)}
        for nama, qty, omzet, profit in rows
    ]
    return _susun_top(baris)


def _bangun_kpi(kini, lalu):
    # naik_baik=False artinya kenaikan itu buruk (HPP): warna dibalik di template.
    return [
        {"label": "Total Omzet", "nilai": kini["omzet"], "fmt": "rp",
         "delta": _delta_persen(kini["omzet"], lalu["omzet"]), "naik_baik": True},
        {"label": "Total HPP", "nilai": kini["hpp"], "fmt": "rp",
         "delta": _delta_persen(kini["hpp"], lalu["hpp"]), "naik_baik": False},
        {"label": "Total Profit", "nilai": kini["profit"], "fmt": "rp",
         "delta": _delta_persen(kini["profit"], lalu["profit"]), "naik_baik": True},
        # Margin dibandingkan dalam poin persentase, bukan % relatif.
        {"label": "Margin", "nilai": kini["margin"], "fmt": "persen",
         "delta": (kini["margin"] - lalu["margin"]) if lalu["omzet"] else None,
         "delta_satuan": "poin", "naik_baik": True},
        {"label": "Jumlah Transaksi", "nilai": kini["jumlah"], "fmt": "angka",
         "delta": _delta_persen(kini["jumlah"], lalu["jumlah"]), "naik_baik": True},
        {"label": "Rata-rata / Transaksi", "nilai": kini["rata_rata"], "fmt": "rp",
         "delta": _delta_persen(kini["rata_rata"], lalu["rata_rata"]), "naik_baik": True},
    ]


def _bangun_perlu_tindakan(umkm_id, hari_ini):
    item = []

    n_bundling = RekomendasiBundling.query.filter_by(umkm_id=umkm_id, status="pending").count()
    if n_bundling:
        item.append({
            "level": "primary", "jumlah": n_bundling,
            "teks": "rekomendasi bundling menunggu keputusan",
            "url": url_for("rekomendasi.index", status="pending"), "aksi": "Tinjau",
        })

    n_promo = RekomendasiPromoProduk.query.filter_by(umkm_id=umkm_id, status="pending").count()
    if n_promo:
        item.append({
            "level": "warning", "jumlah": n_promo,
            "teks": "produk lambat laku disarankan diskon",
            "url": url_for("rekomendasi.promo_produk_index", status="pending"), "aksi": "Tinjau",
        })

    # Promo yang sedang berjalan (bundling + diskon produk), urut yang paling cepat berakhir.
    berjalan = []
    q_bundling = (
        RiwayatPromo.query.join(RekomendasiBundling, RiwayatPromo.rekomendasi_id == RekomendasiBundling.id)
        .filter(
            RekomendasiBundling.umkm_id == umkm_id,
            RiwayatPromo.periode_mulai <= hari_ini,
            RiwayatPromo.periode_selesai >= hari_ini,
        )
        .all()
    )
    for r in q_bundling:
        berjalan.append({
            "nama": r.rekomendasi.nama_gabungan,
            "selesai": r.periode_selesai,
            "url": url_for("rekomendasi.detail", rekom_id=r.rekomendasi_id),
        })
    q_produk = (
        RiwayatPromoProduk.query.join(
            RekomendasiPromoProduk, RiwayatPromoProduk.rekomendasi_id == RekomendasiPromoProduk.id
        )
        .filter(
            RekomendasiPromoProduk.umkm_id == umkm_id,
            RiwayatPromoProduk.periode_mulai <= hari_ini,
            RiwayatPromoProduk.periode_selesai >= hari_ini,
        )
        .all()
    )
    for r in q_produk:
        berjalan.append({
            "nama": f"Diskon {r.rekomendasi_produk.produk.nama}",
            "selesai": r.periode_selesai,
            "url": url_for("rekomendasi.promo_produk_detail", rekom_id=r.rekomendasi_id),
        })
    berjalan.sort(key=lambda x: x["selesai"])

    for p in berjalan:
        sisa = (p["selesai"] - hari_ini).days
        if sisa == 0:
            kapan = "berakhir hari ini"
        elif sisa <= AMBANG_SEGERA_BERAKHIR:
            kapan = f"berakhir {sisa} hari lagi"
        else:
            kapan = f"berjalan sampai {p['selesai'].strftime('%d-%m-%Y')}"
        item.append({
            "level": "danger" if sisa <= AMBANG_SEGERA_BERAKHIR else "info",
            "jumlah": None,
            "teks": f"Promo {p['nama']} {kapan}",
            "url": p["url"], "aksi": "Lihat",
        })

    return item


@dashboard_bp.route("/dashboard")
@login_required
def index():
    umkm_id = current_user.umkm_id
    hari_ini = hari_ini_wib()

    kunci, mulai, selesai = _tentukan_periode(hari_ini)
    panjang = (selesai - mulai).days + 1
    mulai_lalu = mulai - timedelta(days=panjang)
    selesai_lalu = mulai - timedelta(days=1)

    kini = _ringkasan(umkm_id, mulai, selesai)
    lalu = _ringkasan(umkm_id, mulai_lalu, selesai_lalu)

    seri_kini = _seri_per_hari(umkm_id, mulai, selesai)
    label_periode = f"{_tgl_lengkap(mulai)} – {_tgl_lengkap(selesai)}"
    label_lalu = f"{_tgl_lengkap(mulai_lalu)} – {_tgl_lengkap(selesai_lalu)}"

    return render_template(
        "dashboard.html",
        kpi=_bangun_kpi(kini, lalu),
        target=belajar.bangun_target(current_user.umkm, hari_ini),
        perlu_tindakan=_bangun_perlu_tindakan(umkm_id, hari_ini),
        periode_pilihan=PERIODE_PILIHAN,
        periode_aktif=kunci,
        mulai=mulai, selesai=selesai,
        label_periode=label_periode, label_lalu=label_lalu,
        highlight=_bangun_highlight(kini, lalu, seri_kini, label_lalu),
        top_produk=_top_produk(umkm_id, mulai, selesai),
        panjang_hari=panjang,
        ada_data_lalu=lalu["jumlah"] > 0,
    )
