import sys, os
from pathlib import Path
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
from datetime import date, timedelta
from flask import Flask
from jinja2 import ChoiceLoader, FileSystemLoader
from sqlalchemy import text, inspect
from extensions import db, login_manager

app = Flask(__name__)
app.config.update(SECRET_KEY="x", SQLALCHEMY_DATABASE_URI="sqlite://", WTF_CSRF_ENABLED=False, TESTING=True)
app.jinja_loader = ChoiceLoader([FileSystemLoader(str(PROJECT_ROOT / "templates"))])
app.jinja_env.globals["csrf_token"] = lambda: ""  # test-only: CSRF validation is not initialized here
db.init_app(app); login_manager.init_app(app)
@app.template_filter("rp")
def rp(v): return "Rp {:,.0f}".format(float(v or 0)).replace(",", ".")
@app.template_filter("idpersen")
def idp(v): return f"{float(v):.1f}%"

from models import *
from blueprints.promo import promo_bp
from blueprints.rekomendasi import rekomendasi_bp
from blueprints.dashboard import dashboard_bp
app.register_blueprint(promo_bp)
app.register_blueprint(rekomendasi_bp)
app.register_blueprint(dashboard_bp)

# Endpoint navigasi tiruan khusus test.
# Tidak memanggil fitur produksi atau mengakses database.
def _register_test_navigation_endpoints(app):
    endpoints = [
        ("produk.index", "/__test/produk"),
        ("analisis.index", "/__test/analisis"),
        ("analisis.promo_otomatis_index", "/__test/analisis/promo"),
        ("transaksi.index", "/__test/transaksi"),
        ("kasir.index", "/__test/kasir"),
        ("ai_insight.page", "/__test/ai"),
        ("business_case.index", "/__test/business-case"),
        ("paket.index", "/__test/paket"),
        ("cabang.pindah", "/__test/cabang/pindah/<umkm_id>"),
        ("cabang.tambah", "/__test/cabang/tambah"),
        ("auth.logout", "/__test/logout"),
    ]

    for endpoint, rule in endpoints:
        app.add_url_rule(
            rule,
            endpoint=endpoint,
            view_func=lambda **kwargs: "",
            methods=["GET", "POST"],
        )

_register_test_navigation_endpoints(app)

import app as appmod  # migration helper
@login_manager.user_loader
def load(uid): return db.session.get(User, uid)

with app.app_context():
    # --- 1. migrasi dari skema LAMA (tanpa kolom baru) ---
    db.create_all()
    with db.engine.begin() as c:
        for t in ("riwayat_promo", "riwayat_promo_produk"):
            for col in ("harga_promo", "transaksi_before", "transaksi_after"):
                c.execute(text(f"ALTER TABLE {t} DROP COLUMN {col}"))
    cols = {c["name"] for c in inspect(db.engine).get_columns("riwayat_promo")}
    assert "harga_promo" not in cols
    appmod._migrasi_riwayat_promo(); appmod._migrasi_riwayat_promo()  # idempoten
    for t in ("riwayat_promo", "riwayat_promo_produk"):
        cols = {c["name"] for c in inspect(db.engine).get_columns(t)}
        assert {"harga_promo", "transaksi_before", "transaksi_after"} <= cols, t
    print("migrasi OK (dua kali dijalankan)")

    # --- data ---
    u = UMKM(nama_usaha="Kedai Uji", margin_minimum=30); db.session.add(u); db.session.flush()
    kopi = Produk(umkm_id=u.id, nama="Kopi", harga_jual=10000, hpp=4000)
    roti = Produk(umkm_id=u.id, nama="Roti", harga_jual=8000, hpp=3000)
    db.session.add_all([kopi, roti]); db.session.flush()
    user = User(umkm_asal_id=u.id, nama="Budi", email="b@x.id"); user.set_password("x")
    db.session.add(user); db.session.flush()
    db.session.add(UserUMKM(user_id=user.id, umkm_id=u.id, role="owner"))
    rek = RekomendasiBundling(umkm_id=u.id, support=0.3, confidence=0.6, lift=1.5, harga_bundle=15000, status="aktif")
    db.session.add(rek); db.session.flush()
    db.session.add_all([RekomendasiBundlingItem(rekom_id=rek.id, produk_id=kopi.id, urutan=0),
                        RekomendasiBundlingItem(rekom_id=rek.id, produk_id=roti.id, urutan=1)])
    rp_ = RekomendasiPromoProduk(umkm_id=u.id, produk_id=roti.id, alasan="lambat_laku", hari_window=30,
        qty_periode_baru=5, qty_periode_sebelumnya=10, penurunan_persen=50, rata_rata_qty_produk_lain=8, diskon_persen_usulan=10,
        harga_setelah_diskon=7500, status="aktif")
    db.session.add(rp_)
    mulai = date.today() - timedelta(days=13)   # promo 7 hari lalu..hari ini? -> periode 14 hari berakhir hari ini
    selesai = date.today() - timedelta(days=7)  # sudah selesai: 7 hari
    mulai = selesai - timedelta(days=6)
    def trx(tgl, items):
        t = Transaksi(umkm_id=u.id, tanggal=tgl, total=0); db.session.add(t); db.session.flush()
        for p, q in items:
            db.session.add(TransaksiItem(transaksi_id=t.id, produk_id=p.id, qty=q, harga_satuan=p.harga_jual, subtotal=p.harga_jual*q))
    before = mulai - timedelta(days=3)
    trx(before, [(kopi,1),(roti,1)]); trx(before, [(kopi,1)]); trx(before, [(roti,2)])      # before: 1 bareng, 3 trx kopi/roti
    trx(mulai + timedelta(days=1), [(kopi,1),(roti,1)]); trx(mulai + timedelta(days=2), [(kopi,1),(roti,1)])
    trx(mulai + timedelta(days=3), [(kopi,2),(roti,1)]); trx(mulai + timedelta(days=4), [(roti,1)])
    db.session.commit()
    rid, rpid = rek.id, rp_.id
    mulai_s, selesai_s = mulai.isoformat(), selesai.isoformat()

    from profit_promo import hitung_transaksi_bersama, periksa_harga_promo
    awal_b = mulai - timedelta(days=7); akhir_b = mulai - timedelta(days=1)
    assert hitung_transaksi_bersama(u.id, [kopi.id, roti.id]) == 4
    assert hitung_transaksi_bersama(u.id, [kopi.id, roti.id], awal_b, akhir_b) == 1
    assert hitung_transaksi_bersama(u.id, [kopi.id, roti.id], mulai, selesai) == 3
    print("hitung_transaksi_bersama (tanpa & dengan tanggal) OK")

    # --- periksa_harga_promo ---
    assert periksa_harga_promo(None, 7000, 30) is None
    assert periksa_harga_promo(6500, 7000, 30)["status"] == "rugi"
    assert periksa_harga_promo(9500, 7000, 30)["status"] == "di_bawah_margin"   # min = 10000
    assert periksa_harga_promo(9800, 7000, 30)["status"] == "aman"              # dalam toleransi pembulatan Rp250
    assert periksa_harga_promo(15000, 7000, 30)["status"] == "aman"
    assert periksa_harga_promo(9500, 7000, 30)["harga_minimum"] == 10000
    print("periksa_harga_promo OK")

    from blueprints.promo import parse_harga
    assert parse_harga("15000") == 15000 and parse_harga("Rp 15.000") == 15000 and parse_harga("15.000,50") == 15000.5
    assert parse_harga("") is None and parse_harga("   ") is None
    for bad in ("abc", "-5", "nan"):
        try: parse_harga(bad); raise SystemExit("harus gagal: " + bad)
        except ValueError: pass
    print("parse_harga OK")

    uid = user.id

client = app.test_client()
with client.session_transaction() as s:
    s["_user_id"] = uid; s["_fresh"] = True

def post(url, data):
    r = client.post(url, data=data, follow_redirects=True); assert r.status_code == 200, (url, r.status_code); return r.get_data(as_text=True)

# bundling: harga di bawah margin minimum (min = 10.000 untuk HPP 7.000 @30%)
html = post(f"/rekomendasi/{rid}/promo/tambah", {"periode_mulai": mulai_s, "periode_selesai": selesai_s, "harga_promo": "9000"})
assert "vi-toast-warning" in html and "vi-toast-pesan" in html and "Peringatan: harga promo Rp 9.000" in html and "Rp 10.000" in html
assert "Di bawah margin minimum" in html
print("bundling: simpan + peringatan margin OK")
html = post(f"/rekomendasi/{rid}/promo/tambah", {"periode_mulai": mulai_s, "periode_selesai": selesai_s, "harga_promo": "6000"})
assert "vi-toast-danger" in html and "Peringatan" in html and "di bawah modal" in html
html = post(f"/rekomendasi/{rid}/promo/tambah", {"periode_mulai": mulai_s, "periode_selesai": selesai_s, "harga_promo": ""})
assert "vi-toast-success" in html and "vi-toast-warning" not in html
html = post(f"/rekomendasi/{rid}/promo/tambah", {"periode_mulai": mulai_s, "periode_selesai": selesai_s, "harga_promo": "abc"})
assert "vi-toast-danger" in html and "Harga promo tidak valid" in html
print("bundling: harga rugi / kosong / tidak valid OK")

with app.app_context():
    rows = RiwayatPromo.query.order_by(RiwayatPromo.created_at).all()
    assert len(rows) == 3, len(rows)
    r = rows[0]
    assert float(r.harga_promo) == 9000
    assert (r.transaksi_before, r.transaksi_after) == (1, 3), (r.transaksi_before, r.transaksi_after)
    assert abs(r.kenaikan_transaksi_persen - 200.0) < 1e-6
    assert rows[2].harga_promo is None
    print("bundling: transaksi before/after =", r.transaksi_before, "->", r.transaksi_after, f"(+{r.kenaikan_transaksi_persen:.0f}%)")

# detail page renders table columns
html = client.get(f"/rekomendasi/{rid}").get_data(as_text=True)
for frag in ("Harga Promo", "Transaksi", "Naik 200.0%", "Rp 9.000", "Harga Promo yang Dipakai", 'value="15000"'):
    assert frag in html, frag
print("bundling: halaman detail OK")

# promo produk
html = post(f"/rekomendasi/promo-produk/{rpid}/promo/tambah", {"periode_mulai": mulai_s, "periode_selesai": selesai_s, "harga_promo": "7500"})
assert "vi-toast-success" in html and "vi-toast-warning" not in html     # HPP 3000, min 4286 -> aman
html = post(f"/rekomendasi/promo-produk/{rpid}/promo/tambah", {"periode_mulai": mulai_s, "periode_selesai": selesai_s, "harga_promo": "4000"})
assert "vi-toast-warning" in html and "Peringatan: harga promo Rp 4.000" in html
with app.app_context():
    r = RiwayatPromoProduk.query.order_by(RiwayatPromoProduk.created_at).first()
    print("produk: qty", r.qty_before, "->", r.qty_after, "| transaksi", r.transaksi_before, "->", r.transaksi_after)
    assert (r.transaksi_before, r.transaksi_after) == (2, 4) and (r.qty_before, r.qty_after) == (3, 4)
html = client.get(f"/rekomendasi/promo-produk/{rpid}").get_data(as_text=True)
assert "Transaksi" in html and "Rp 7.500" in html and "Di bawah margin minimum" in html
print("produk: simpan + halaman detail OK")

# baris lama (NULL) -> tampil '-' lalu terisi via Hitung Ulang
with app.app_context():
    r = RiwayatPromo.query.first()
    r.transaksi_before = r.transaksi_after = r.harga_promo = None; db.session.commit(); old_id = r.id
html = client.get(f"/rekomendasi/{rid}").get_data(as_text=True)
assert "Error" not in html[:200]
post(f"/promo/{old_id}/hitung-ulang", {})
with app.app_context():
    r = db.session.get(RiwayatPromo, old_id)
    assert (r.transaksi_before, r.transaksi_after) == (1, 3) and r.harga_promo is None
print("baris lama NULL tidak error; Hitung Ulang mengisi transaksi OK")

# riwayat gabungan
html = client.get("/rekomendasi/riwayat").get_data(as_text=True)
assert "Δ Transaksi" in html and "Harga Promo" in html and "200.0%" in html
print("riwayat gabungan OK")

# impact tracking (konteks AI)
with app.app_context():
    from ai.impact_tracking import build_promo_impact_context
    ctx = build_promo_impact_context(u.id if False else db.session.query(UMKM).first().id)
    b = [i for i in ctx["items"] if i["jenis"] == "bundling"]
    pr = [i for i in ctx["items"] if i["jenis"] == "promo_produk"]
    statuses = sorted({i["status_harga"] for i in b})
    print("AI context bundling status_harga:", statuses, "| produk:", sorted({i["status_harga"] for i in pr}))
    assert statuses == ["rugi", "tidak_dicatat"], statuses
    assert sorted({i["status_harga"] for i in pr}) == ["aman", "di_bawah_margin"]
    x = next(i for i in b if i["harga_promo"] == 6000)
    assert x["perubahan_transaksi_persen"] == 200.0 and x["status_transaksi"] == "transaksi_naik"
    assert "kausal" in x["catatan"] and "dibeli satuan" in x["catatan"]
print("\nSEMUA TES LULUS")
