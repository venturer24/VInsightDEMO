"""Mode Kasir Cepat: input transaksi lewat tombol produk besar + keranjang.

Halaman (/kasir) menampilkan semua produk UMKM aktif sebagai tombol (diurutkan
dari yang paling laku 30 hari terakhir). Ketuk produk = tambah 1 ke keranjang,
lalu satu tombol Simpan membuat SATU transaksi (source="manual").

Kasir Cepat adalah satu-satunya jalur input transaksi satuan (selain Import). Aturan yang berlaku:
- semua query terfilter current_user.umkm_id (cabang yang sedang aktif)
- produk_id dari klien selalu divalidasi milik UMKM yang login
- harga_satuan = snapshot harga efektif per unit saat transaksi dibuat (harga_jual,
  atau harga promo / harga bundling kalau rekomendasi berstatus "aktif")
- Bundling aktif (RekomendasiBundling) & promo produk aktif (RekomendasiPromoProduk)
  otomatis tampil di Kasir Cepat dan diterapkan. Harga SELALU dihitung ulang di
  server (_hitung_keranjang); hitungan di browser hanya untuk tampilan
- Kasir Cepat tidak dibatasi kuota paket (kuota Free hanya berlaku untuk import)
- uang_diterima WAJIB diisi dan divalidasi terhadap total hasil hitung ulang server;
  kembalian = uang_diterima - total. Setiap transaksi mendapat no_struk berurutan
  per cabang, dan struk bisa dicetak lewat transaksi.struk
"""

from waktu import hari_ini_wib
import math
import secrets
from datetime import date, datetime, time, timedelta

from eco_receipt import public_receipt_url
from flask import Blueprint, jsonify, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func
from sqlalchemy.exc import SQLAlchemyError

from extensions import db
from models import (
    Produk,
    RekomendasiBundling,
    RekomendasiPromoProduk,
    Transaksi,
    TransaksiItem,
)

kasir_bp = Blueprint("kasir", __name__)

HARI_TERLARIS = 30  # jendela hari untuk mengurutkan produk paling laku
MAKS_ITEM = 100  # batas jenis produk dalam satu keranjang
MAKS_QTY = 9999  # batas qty per produk (menangkap salah ketik)
MAKS_UANG = 1_000_000_000  # batas uang diterima (menangkap salah ketik)


def _produk_terurut(umkm_id):
    """Produk UMKM, paling laku (qty terjual 30 hari terakhir) di depan, lalu A-Z."""
    batas = hari_ini_wib() - timedelta(days=HARI_TERLARIS)
    terjual = (
        db.session.query(TransaksiItem.produk_id, func.sum(TransaksiItem.qty))
        .join(Transaksi, Transaksi.id == TransaksiItem.transaksi_id)
        .filter(Transaksi.umkm_id == umkm_id, Transaksi.tanggal >= batas)
        .group_by(TransaksiItem.produk_id)
        .all()
    )
    peta = {pid: int(jml or 0) for pid, jml in terjual}
    produk = Produk.query.filter_by(umkm_id=umkm_id).all()
    produk.sort(key=lambda p: (-peta.get(p.id, 0), (p.nama or "").lower()))
    return produk


def _bundling_aktif(umkm_id):
    """Bundling berstatus 'aktif' yang punya harga_bundle, siap dipakai kasir."""
    hasil = []
    rows = RekomendasiBundling.query.filter(
        RekomendasiBundling.umkm_id == umkm_id,
        RekomendasiBundling.status == "aktif",
        RekomendasiBundling.harga_bundle.isnot(None),
        RekomendasiBundling.harga_bundle > 0,
    ).all()
    for r in rows:
        ids = list(dict.fromkeys(r.produk_ids))  # unik, urutan tetap
        if len(ids) >= 2:
            hasil.append({"id": r.id, "produk_ids": ids, "harga": float(r.harga_bundle)})
    return hasil


def _promo_aktif(umkm_id):
    """{produk_id: harga promo} dari promo produk berstatus 'aktif'.
    Kalau satu produk punya beberapa promo aktif, yang terbaru dipakai."""
    peta = {}
    rows = (
        RekomendasiPromoProduk.query.filter(
            RekomendasiPromoProduk.umkm_id == umkm_id,
            RekomendasiPromoProduk.status == "aktif",
            RekomendasiPromoProduk.harga_setelah_diskon.isnot(None),
        )
        .order_by(RekomendasiPromoProduk.updated_at.asc())
        .all()
    )
    for r in rows:
        peta[r.produk_id] = float(r.harga_setelah_diskon)
    return peta


def _hitung_keranjang(qty, harga_normal, bundles, promo):
    """Terapkan bundling lalu promo ke keranjang.

    qty:          {produk_id: qty}
    harga_normal: {produk_id: harga_jual}
    Aturan: bundling dicoba dulu (yang paling hemat per paket didahulukan),
    tiap paket mengonsumsi 1 unit tiap anggota. Sisa unit memakai harga promo
    produk (kalau ada dan lebih murah), kalau tidak harga normal. Harga bundling
    dibagi ke anggota sebanding harga normalnya (anggota terakhir menyerap
    selisih pembulatan) sehingga jumlah subtotal = total.

    Return (subtotal {produk_id: float}, paket [{id, qty, total, hemat}], hemat_promo).
    """
    sisa = dict(qty)
    subtotal = {pid: 0.0 for pid in qty}
    kandidat = []
    for b in bundles:
        ids = b["produk_ids"]
        if not all(pid in harga_normal for pid in ids):
            continue
        normal = sum(harga_normal[pid] for pid in ids)
        hemat = normal - b["harga"]
        if hemat > 0:
            kandidat.append((hemat, normal, b))
    kandidat.sort(key=lambda k: (-k[0], k[2]["id"]))

    paket = []
    for hemat, normal, b in kandidat:
        ids = b["produk_ids"]
        n = min(sisa.get(pid, 0) for pid in ids)
        if n <= 0:
            continue
        for pid in ids:
            sisa[pid] -= n
        total_paket = round(b["harga"] * n, 2)
        belum = total_paket
        for i, pid in enumerate(ids):
            if i == len(ids) - 1:
                bagian = belum
            else:
                bagian = round(total_paket * harga_normal[pid] / normal, 2)
                belum = round(belum - bagian, 2)
            subtotal[pid] = round(subtotal[pid] + bagian, 2)
        paket.append({"id": b["id"], "qty": n, "total": total_paket, "hemat": round(hemat * n, 2)})

    hemat_promo = 0.0
    for pid, q in sisa.items():
        if q <= 0:
            continue
        normal = harga_normal[pid]
        harga = promo.get(pid)
        if harga is None or harga >= normal:
            harga = normal
        subtotal[pid] = round(subtotal[pid] + harga * q, 2)
        hemat_promo += (normal - harga) * q
    return subtotal, paket, round(hemat_promo, 2)


def _ringkasan_hari_ini(umkm_id):
    """Jumlah & omzet transaksi yang DIMASUKKAN hari ini (created_at)."""
    hari = hari_ini_wib()
    awal = datetime.combine(hari, time.min)
    akhir = datetime.combine(hari, time.max)
    jumlah, omzet = (
        db.session.query(func.count(Transaksi.id), func.coalesce(func.sum(Transaksi.total), 0))
        .filter(
            Transaksi.umkm_id == umkm_id,
            Transaksi.created_at >= awal,
            Transaksi.created_at <= akhir,
        )
        .one()
    )
    return {"jumlah": int(jumlah or 0), "omzet": float(omzet or 0)}


@kasir_bp.route("/kasir")
@login_required
def index():
    umkm = current_user.umkm
    produk = _produk_terurut(umkm.id)
    promo = _promo_aktif(umkm.id)
    data_produk = []
    for p in produk:
        harga = float(p.harga_jual or 0)
        harga_promo = promo.get(p.id)
        if harga_promo is not None and not (0 <= harga_promo < harga):
            harga_promo = None  # promo tidak lebih murah -> abaikan
        data_produk.append(
            {
                "id": p.id,
                "nama": p.nama,
                "kategori": p.kategori or "",
                "harga": harga,
                "harga_promo": harga_promo,
            }
        )
    ada = {p["id"] for p in data_produk}
    bundling = [b for b in _bundling_aktif(umkm.id) if all(i in ada for i in b["produk_ids"])]
    kategori = sorted({p["kategori"] for p in data_produk if p["kategori"]}, key=str.lower)
    return render_template(
        "kasir.html",
        produk_json=data_produk,
        bundling_json=bundling,
        kategori=kategori,
        ringkasan=_ringkasan_hari_ini(umkm.id),
        hari_ini=hari_ini_wib().isoformat(),
        umkm_id=umkm.id,
    )


def _galat(pesan, status=400, **extra):
    return jsonify(ok=False, pesan=pesan, **extra), status


@kasir_bp.route("/kasir/simpan", methods=["POST"])
@login_required
def simpan():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _galat("Data keranjang tidak valid.")

    umkm = current_user.umkm

    # 1) Tanggal
    try:
        tanggal = datetime.strptime(str(data.get("tanggal", "")).strip(), "%Y-%m-%d").date()
    except ValueError:
        return _galat("Tanggal transaksi tidak valid.")
    if tanggal > hari_ini_wib():
        return _galat("Tanggal transaksi tidak boleh di masa depan.")

    # 2) Item: gabungkan produk yang sama, validasi qty
    mentah = data.get("items")
    if not isinstance(mentah, list) or not mentah:
        return _galat("Keranjang masih kosong.")
    if len(mentah) > MAKS_ITEM:
        return _galat(f"Maksimal {MAKS_ITEM} jenis produk dalam satu transaksi.")

    qty_per_produk = {}
    for baris in mentah:
        if not isinstance(baris, dict):
            return _galat("Data keranjang tidak valid.")
        pid = str(baris.get("produk_id", "")).strip()
        try:
            qty = int(baris.get("qty"))
        except (TypeError, ValueError):
            return _galat("Qty harus berupa angka bulat.")
        if not pid or qty <= 0:
            return _galat("Qty setiap produk harus lebih dari 0.")
        if qty > MAKS_QTY:
            return _galat(f"Qty per produk maksimal {MAKS_QTY}.")
        qty_per_produk[pid] = qty_per_produk.get(pid, 0) + qty

    # 3) Produk wajib milik UMKM yang sedang login
    produk_map = {
        p.id: p
        for p in Produk.query.filter(
            Produk.umkm_id == umkm.id, Produk.id.in_(list(qty_per_produk))
        ).all()
    }
    if len(produk_map) != len(qty_per_produk):
        return _galat("Ada produk yang tidak valid atau sudah dihapus. Muat ulang halaman.")

    # 4) Harga efektif (bundling aktif + promo aktif), dihitung ulang di server
    harga_normal = {pid: float(p.harga_jual) for pid, p in produk_map.items()}
    promo = {k: v for k, v in _promo_aktif(umkm.id).items() if k in harga_normal}
    subtotal_map, paket, hemat_promo = _hitung_keranjang(
        qty_per_produk, harga_normal, _bundling_aktif(umkm.id), promo
    )
    hemat_total = round(sum(x["hemat"] for x in paket) + hemat_promo, 2)

    # 5) Uang diterima (wajib). Dibandingkan dengan total hasil hitung server;
    # toleransi 0,5 rupiah karena hitungan di browser dibulatkan ke rupiah penuh.
    total_server = round(sum(subtotal_map[pid] for pid in qty_per_produk), 2)
    mentah_uang = data.get("uang_diterima")
    if mentah_uang is None or mentah_uang == "":
        return _galat("Uang diterima wajib diisi.")
    if isinstance(mentah_uang, bool):
        return _galat("Uang diterima harus berupa angka.")
    try:
        uang_diterima = round(float(mentah_uang), 2)
    except (TypeError, ValueError):
        return _galat("Uang diterima harus berupa angka.")
    if not math.isfinite(uang_diterima) or uang_diterima < 0 or uang_diterima > MAKS_UANG:
        return _galat("Jumlah uang diterima tidak valid.")
    if uang_diterima < total_server - 0.5:
        kurang = round(total_server - uang_diterima)
        return _galat(
            f"Uang diterima kurang Rp {kurang:,.0f} dari total.".replace(",", ".")
        )

    # 6) Simpan satu transaksi
    try:
        terakhir = (
            db.session.query(func.max(Transaksi.no_struk))
            .filter(Transaksi.umkm_id == umkm.id)
            .scalar()
        ) or 0
        transaksi = Transaksi(
            umkm_id=umkm.id,
            tanggal=tanggal,
            source="manual",
            total=0,
            no_struk=terakhir + 1,
            uang_diterima=uang_diterima,
            total_hemat=hemat_total,
            # Token dibuat eksplisit agar setiap transaksi Kasir selalu punya
            # alamat EcoReceipt sebelum response JSON dikirim.
            receipt_token=secrets.token_urlsafe(24),
        )
        db.session.add(transaksi)
        total = 0.0
        for pid, qty in qty_per_produk.items():
            produk = produk_map[pid]
            subtotal = subtotal_map[pid]
            harga_satuan = round(subtotal / qty, 2)  # rata-rata harga efektif per unit
            db.session.add(
                TransaksiItem(
                    transaksi=transaksi,
                    produk_id=produk.id,
                    qty=qty,
                    harga_satuan=harga_satuan,
                    subtotal=subtotal,
                )
            )
            total += subtotal
        transaksi.total = total
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        return _galat("Transaksi gagal disimpan. Coba lagi.", status=500)

    return jsonify(
        ok=True,
        pesan="Transaksi tersimpan.",
        total=total,
        jumlah_item=sum(qty_per_produk.values()),
        hemat=hemat_total,
        uang_diterima=uang_diterima,
        kembalian=transaksi.kembalian,
        no_struk=transaksi.label_struk,
        detail_url=url_for("transaksi.detail", transaksi_id=transaksi.id),
        struk_url=url_for("transaksi.struk", transaksi_id=transaksi.id, cetak=1),
        struk_embed_url=url_for("transaksi.struk", transaksi_id=transaksi.id, embed=1),
        receipt_url=public_receipt_url(transaksi.receipt_token),
        ringkasan=_ringkasan_hari_ini(umkm.id),
    )
