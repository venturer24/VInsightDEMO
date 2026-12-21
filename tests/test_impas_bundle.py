import sys, re, types, warnings, math
from pathlib import Path
import paket_utils as paket_asli
warnings.filterwarnings("ignore")
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
from profit_promo import evaluasi_bundle

# --- rumus: kasus Kopi Susu + Roti Bakar (normal 33.000, HPP 13.000, paket 29.500, 65 pembeli bersama)
e = evaluasi_bundle(33000, 13000, 29500, 65, margin_item_tambahan=9000)
assert e["diskon_rp"] == 3500 and e["margin_bundle_unit"] == 16500
assert e["transaksi_tambahan_impas"] == math.ceil(65*3500/16500) == 14           # pembeli baru
assert abs(e["kenaikan_impas_persen"] - 21.2) < 0.1
assert e["margin_tambahan_bersih_unit"] == 5500 and e["impas_tambah_mungkin"] is True
assert e["transaksi_tambahan_impas_tambah"] == math.ceil(65*3500/5500) == 42     # pembeli lama
assert abs(e["kenaikan_impas_tambah_persen"] - 63.6) < 0.1
assert e["transaksi_tambahan_impas_tambah"] >= e["transaksi_tambahan_impas"]
print("kasus contoh: baru", e["transaksi_tambahan_impas"], "| lama", e["transaksi_tambahan_impas_tambah"])

# --- verifikasi rumus lewat simulasi profit langsung (bukan lewat rumus yang sama)
D, Mb, madd, n = 3500, 16500, 9000, 65
def profit_delta_baru(x):   return x*Mb - n*D            # x pembeli baru beli paket
def profit_delta_lama(x):   return x*(Mb - (madd+0)) *1 - n*D  if False else x*(Mb - 11000) - n*D  # lama: sebelumnya beli kopi saja (margin 11.000)
assert profit_delta_baru(14) >= 0 > profit_delta_baru(13)
assert profit_delta_lama(42) >= 0 > profit_delta_lama(41)
print("batas impas cocok dengan hitungan profit langsung (14 / 42)")

# --- margin produk tambahan <= diskon -> tidak pernah impas
e = evaluasi_bundle(33000, 13000, 29500, 65, margin_item_tambahan=3000)
assert e["impas_tambah_mungkin"] is False and e["transaksi_tambahan_impas_tambah"] is None and e["kenaikan_impas_tambah_persen"] is None
assert e["transaksi_tambahan_impas"] == 14
# --- kompatibel mundur: tanpa parameter baru, hasil lama utuh
e = evaluasi_bundle(33000, 13000, 29500, 65)
assert e["transaksi_tambahan_impas"] == 14 and e["impas_tambah_mungkin"] is None and e["transaksi_tambahan_impas_tambah"] is None
# --- tanpa pembeli bersama, tanpa diskon, paket rugi
e = evaluasi_bundle(33000, 13000, 29500, 0, margin_item_tambahan=9000)
assert e["transaksi_tambahan_impas"] == 0 and e["transaksi_tambahan_impas_tambah"] == 0 and e["profit_hilang_maks"] == 0
e = evaluasi_bundle(33000, 13000, 33000, 65, margin_item_tambahan=9000)
assert e["diskon_rp"] == 0 and e["transaksi_tambahan_impas"] == 0 and e["transaksi_tambahan_impas_tambah"] == 0
e = evaluasi_bundle(33000, 13000, 12000, 65, margin_item_tambahan=9000)
assert e["status"] == "rugi" and e["transaksi_tambahan_impas_tambah"] is None
print("kasus tepi OK")

# --- tampilan: halaman detail + kartu hasil analisis
paket = types.ModuleType("paket_utils")
src = (PROJECT_ROOT / "blueprints" / "analisis.py").read_text(encoding="utf-8")
for n_ in [x.strip() for x in re.search(r"from paket_utils import \((.*?)\)", src, re.S).group(1).split(",") if x.strip()]:
    setattr(paket, n_, lambda *a, **k: (True, 99))
sys.modules["paket_utils"] = paket
from datetime import date, timedelta
from flask import Flask
from jinja2 import ChoiceLoader, FileSystemLoader
from extensions import db, login_manager
app = Flask(__name__); app.config.update(SECRET_KEY="x", SQLALCHEMY_DATABASE_URI="sqlite://", TESTING=True)
app.jinja_loader = ChoiceLoader([FileSystemLoader(str(PROJECT_ROOT / "templates"))])
app.jinja_env.globals["csrf_token"] = lambda: ""  # test-only: CSRF validation is not initialized here
db.init_app(app); login_manager.init_app(app)
@app.template_filter("rp")
def rp(v): return "Rp {:,.0f}".format(float(v or 0)).replace(",", ".")
@app.template_filter("idpersen")
def idp(v): return f"{float(v):.1f}%"
from models import *
from blueprints.rekomendasi import rekomendasi_bp
from blueprints.analisis import analisis_bp
from blueprints.promo import promo_bp
from blueprints.dashboard import dashboard_bp

# Pulihkan modul asli agar mock tidak bocor ke test lain.
sys.modules["paket_utils"] = paket_asli
for b in (rekomendasi_bp, analisis_bp, promo_bp, dashboard_bp): app.register_blueprint(b)

# Endpoint navigasi tiruan khusus test.
# Tidak memanggil fitur produksi atau mengakses database.
def _register_test_navigation_endpoints(app):
    endpoints = [
        ("produk.index", "/__test/produk"),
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

@login_manager.user_loader
def load(uid): return db.session.get(User, uid)
import html as _h
txt = lambda h: re.sub(r"\s+", " ", _h.unescape(re.sub(r"<[^>]+>", " ", h)))
with app.app_context():
    db.create_all()
    u = UMKM(nama_usaha="Uji", margin_minimum=30); db.session.add(u); db.session.flush()
    kopi = Produk(umkm_id=u.id, nama="Kopi Susu", harga_jual=18000, hpp=7000)
    roti = Produk(umkm_id=u.id, nama="Roti Bakar", harga_jual=15000, hpp=6000)
    db.session.add_all([kopi, roti]); db.session.flush()
    us = User(umkm_asal_id=u.id, nama="B", email="b@x.id"); us.set_password("x"); db.session.add(us); db.session.flush()
    db.session.add(UserUMKM(user_id=us.id, umkm_id=u.id, role="owner"))
    rek = RekomendasiBundling(umkm_id=u.id, support=0.2, confidence=0.6, lift=1.4, harga_bundle=29500, status="aktif")
    db.session.add(rek); db.session.flush()
    # urutan: antecedent Kopi, consequent Roti (terakhir)
    db.session.add_all([RekomendasiBundlingItem(rekom_id=rek.id, produk_id=kopi.id, urutan=0), RekomendasiBundlingItem(rekom_id=rek.id, produk_id=roti.id, urutan=1)])
    for i in range(65):
        t = Transaksi(umkm_id=u.id, tanggal=date.today()-timedelta(days=i % 30), total=0); db.session.add(t); db.session.flush()
        for p in (kopi, roti): db.session.add(TransaksiItem(transaksi_id=t.id, produk_id=p.id, qty=1, harga_satuan=p.harga_jual, subtotal=p.harga_jual))
    db.session.commit(); uid, rid = us.id, rek.id
c = app.test_client()
with c.session_transaction() as s:
    s["_user_id"] = uid; s["_fresh"] = True; s["analisis_bundling_hasil_ids"] = [rid]
t = txt(c.get(f"/rekomendasi/{rid}").get_data(as_text=True))
for frag in ["Pembeli baru", "minimal 14", "Pembeli lama yang menambah Roti Bakar", "minimal 42", "Rp 5.500", "dari yang sudah ada", "campuran keduanya"]:
    assert frag in t, frag
print("halaman detail OK:", re.search(r"Supaya tidak rugi.*?campuran keduanya", t).group(0)[:420], "...")
r = c.get("/analisis/hasil"); assert r.status_code == 200, r.status_code
t = txt(r.get_data(as_text=True)); assert "Butuh 14–42 tambahan pembeli paket" in t, t[t.find("Butuh")-20:t.find("Butuh")+200]
print("kartu hasil analisis OK:", re.search(r"Butuh 14.*?produk\)", t).group(0))
print("\nSEMUA TES IMPAS LULUS")
