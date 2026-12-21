from flask_wtf.csrf import CSRFProtect
from datetime import timedelta

from flask import Flask, jsonify, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import inspect, text
from uuid import uuid4

from config import Config
from extensions import db, limiter, login_manager


def _isi_akses_awal():
    """Pastikan setiap user punya hak akses (user_umkm) ke toko asalnya.

    Idempoten: hanya menambah baris yang belum ada, jadi aman dijalankan tiap
    aplikasi start dan otomatis menyusul data user lama sebelum fitur
    multi-cabang ada.
    """
    from models import User, UserUMKM

    sudah = {(a.user_id, a.umkm_id) for a in UserUMKM.query.all()}
    ditambah = False
    for u in User.query.all():
        if (u.id, u.umkm_asal_id) not in sudah:
            db.session.add(UserUMKM(user_id=u.id, umkm_id=u.umkm_asal_id, role=u.role_asal))
            ditambah = True
    if ditambah:
        db.session.commit()



def _migrasi_pro_sampai():
    """Tambah kolom masa aktif Pro secara portable (MySQL/PostgreSQL/SQLite).

    Data tanggal pembayaran dipindahkan lewat SQLAlchemy, bukan UPDATE JOIN
    khusus MySQL. Aman dijalankan berulang kali.
    """
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    if "umkm" not in tables:
        return

    columns = {c["name"] for c in inspector.get_columns("umkm")}
    if "pro_sampai" not in columns:
        tipe = db.DateTime().compile(dialect=db.engine.dialect)
        with db.engine.begin() as conn:
            conn.execute(text(f"ALTER TABLE umkm ADD COLUMN pro_sampai {tipe} NULL"))

    if "payments" not in tables:
        return

    # Tidak memakai JOIN UPDATE / DATE_ADD agar kompatibel dengan PostgreSQL.
    with db.engine.begin() as conn:
        pembayaran = conn.execute(text("""
            SELECT umkm_id, MAX(paid_at) AS terakhir_bayar
            FROM payments
            WHERE paid_at IS NOT NULL
            GROUP BY umkm_id
        """)).mappings().all()
        for row in pembayaran:
            terakhir = row["terakhir_bayar"]
            if terakhir is None:
                continue
            conn.execute(text("""
                UPDATE umkm
                SET pro_sampai = :pro_sampai
                WHERE id = :umkm_id
                  AND paket = 'pro'
                  AND pro_sampai IS NULL
            """), {
                "pro_sampai": terakhir + timedelta(days=30),
                "umkm_id": row["umkm_id"],
            })


def _migrasi_struk():
    """Tambah kolom struk lama satu per satu agar portable lintas dialect."""
    inspector = inspect(db.engine)
    if "transaksi" not in inspector.get_table_names():
        return
    ada = {c["name"] for c in inspector.get_columns("transaksi")}
    kolom_baru = {
        "no_struk": "INTEGER NULL",
        "uang_diterima": "NUMERIC(12,2) NULL",
        "total_hemat": "NUMERIC(12,2) NULL",
    }
    for nama, tipe in kolom_baru.items():
        if nama not in ada:
            with db.engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE transaksi ADD COLUMN {nama} {tipe}"))


def _migrasi_riwayat_promo():
    """Tambah kolom harga_promo, transaksi_before, transaksi_after ke tabel riwayat.

    create_all() tidak mengubah tabel yang sudah ada, jadi kolom baru ditambah di
    sini untuk database lama. Satu ALTER per kolom agar jalan di MySQL maupun
    SQLite. Aman dijalankan berulang kali; baris lama dibiarkan NULL dan terisi
    saat pengguna menekan "Hitung Ulang"."""
    inspector = inspect(db.engine)
    tables = inspector.get_table_names()
    kolom_baru = {
        "harga_promo": "DECIMAL(12,2) NULL",
        "transaksi_before": "INT NULL",
        "transaksi_after": "INT NULL",
    }
    for tabel in ("riwayat_promo", "riwayat_promo_produk"):
        if tabel not in tables:
            continue
        ada = {c["name"] for c in inspector.get_columns(tabel)}
        with db.engine.begin() as conn:
            for nama, tipe in kolom_baru.items():
                if nama not in ada:
                    conn.execute(text(f"ALTER TABLE {tabel} ADD COLUMN {nama} {tipe}"))


def _migrasi_bundling_multi_produk():
    """Migrasikan pasangan produk legacy ke tabel item dengan SQL portable.

    Kolom legacy dihapus hanya jika constraint dapat dilepas secara aman.
    Pada database baru (termasuk Neon) fungsi berhenti tanpa perubahan.
    """
    inspector = inspect(db.engine)
    tables = set(inspector.get_table_names())
    if "rekomendasi_bundling" not in tables:
        return

    from models import RekomendasiBundlingItem

    if "rekomendasi_bundling_item" not in tables:
        RekomendasiBundlingItem.__table__.create(bind=db.engine, checkfirst=True)

    inspector = inspect(db.engine)
    cols = {c["name"] for c in inspector.get_columns("rekomendasi_bundling")}
    legacy = {"produk_a_id", "produk_b_id"}
    if not legacy.issubset(cols):
        return

    with db.engine.begin() as conn:
        rows = conn.execute(text("""
            SELECT id, produk_a_id, produk_b_id
            FROM rekomendasi_bundling
            WHERE produk_a_id IS NOT NULL OR produk_b_id IS NOT NULL
        """)).mappings().all()

        for row in rows:
            for urutan, produk_id in enumerate((row["produk_a_id"], row["produk_b_id"])):
                if not produk_id:
                    continue
                exists = conn.execute(text("""
                    SELECT 1 FROM rekomendasi_bundling_item
                    WHERE rekom_id = :rekom_id AND produk_id = :produk_id
                    LIMIT 1
                """), {"rekom_id": row["id"], "produk_id": produk_id}).first()
                if not exists:
                    conn.execute(text("""
                        INSERT INTO rekomendasi_bundling_item
                            (id, rekom_id, produk_id, urutan)
                        VALUES (:id, :rekom_id, :produk_id, :urutan)
                    """), {
                        "id": str(uuid4()),
                        "rekom_id": row["id"],
                        "produk_id": produk_id,
                        "urutan": urutan,
                    })

        dialect = conn.dialect.name
        fks = inspect(db.engine).get_foreign_keys("rekomendasi_bundling")
        fk_names = [
            fk.get("name") for fk in fks
            if set(fk.get("constrained_columns") or []).intersection(legacy)
            and fk.get("name")
        ]

        # SQLite tidak mendukung DROP CONSTRAINT biasa. Pertahankan kolom legacy
        # di sana; PostgreSQL dan MySQL dapat melepas constraint secara eksplisit.
        if dialect == "postgresql":
            for name in fk_names:
                quoted = conn.dialect.identifier_preparer.quote(name)
                conn.execute(text(f"ALTER TABLE rekomendasi_bundling DROP CONSTRAINT {quoted}"))
        elif dialect == "mysql":
            for name in fk_names:
                quoted = conn.dialect.identifier_preparer.quote(name)
                conn.execute(text(f"ALTER TABLE rekomendasi_bundling DROP FOREIGN KEY {quoted}"))
        elif dialect == "sqlite" and fk_names:
            return

        # Pada PostgreSQL/MySQL kolom legacy dapat dihapus setelah FK dilepas.
        for col in sorted(legacy):
            quoted = conn.dialect.identifier_preparer.quote(col)
            conn.execute(text(f"ALTER TABLE rekomendasi_bundling DROP COLUMN {quoted}"))


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    csrf = CSRFProtect()
    csrf.init_app(app)
    limiter.init_app(app)

    db.init_app(app)
    login_manager.init_app(app)

    # Import model agar metadata SQLAlchemy terdaftar sebelum init-db
    import models  # noqa: F401
    import models_belajar  # noqa: F401

    from blueprints.auth import auth_bp
    from blueprints.produk import produk_bp
    from blueprints.transaksi import transaksi_bp
    from blueprints.kasir import kasir_bp
    from blueprints.dashboard import dashboard_bp
    from blueprints.import_data import import_bp
    from blueprints.analisis import analisis_bp
    from blueprints.rekomendasi import rekomendasi_bp
    from blueprints.promo import promo_bp
    from blueprints.paket import paket_bp
    from blueprints.cabang import cabang_bp
    from blueprints.payment import payment_bp, notification as midtrans_notification
    from blueprints.ai_insight import ai_bp
    from blueprints.target import target_bp
    from blueprints.business_case import business_case_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(produk_bp)
    app.register_blueprint(transaksi_bp)
    app.register_blueprint(kasir_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(import_bp)
    app.register_blueprint(analisis_bp)
    app.register_blueprint(rekomendasi_bp)
    app.register_blueprint(promo_bp)
    app.register_blueprint(paket_bp)
    app.register_blueprint(cabang_bp)
    app.register_blueprint(payment_bp)
    # Hanya webhook server-to-server yang dikecualikan; route pembayaran lain tetap CSRF-protected.
    csrf.exempt(midtrans_notification)
    app.register_blueprint(ai_bp)
    app.register_blueprint(target_bp)
    app.register_blueprint(business_case_bp)

    @app.template_filter("rp")
    def format_rupiah(nilai):
        """Format nominal ke gaya Indonesia: 10000 -> Rp 10.000."""
        try:
            nilai = float(nilai)
        except (TypeError, ValueError):
            return "Rp 0"
        # Python memakai koma sebagai pemisah ribuan; ubah menjadi titik
        # agar seluruh nominal VInsight konsisten dengan format Indonesia.
        return f"Rp {nilai:,.0f}".replace(",", ".")

    @app.template_filter("tglwib")
    def format_tgl_wib(nilai):
        """Waktu UTC di DB -> '30-10-2026 14:05 WIB' (UTC+7)."""
        if not nilai:
            return "-"
        return (nilai + timedelta(hours=7)).strftime("%d-%m-%Y %H:%M") + " WIB"


    @app.template_filter("idpersen")
    def format_persen(nilai, desimal=1):
        """Format angka jadi '12,3%' (desimal pakai koma, gaya Indonesia)."""
        try:
            nilai = float(nilai)
        except (TypeError, ValueError):
            nilai = 0.0
        teks = f"{nilai:.{desimal}f}".replace(".", ",")
        return f"{teks}%"

    @app.context_processor
    def inject_cabang():
        """Daftar cabang untuk dropdown profile di navbar (base.html)."""
        if current_user.is_authenticated:
            return {"daftar_cabang": current_user.daftar_cabang()}
        return {}

    @app.errorhandler(429)
    def terlalu_banyak_permintaan(e):
        """Batas permintaan terlampaui; untuk API AI balas JSON yang bisa dibaca UI."""
        if request.path.startswith("/api/ai/"):
            return jsonify({
                "ok": False,
                "error": "Terlalu banyak pertanyaan dalam waktu singkat. Tunggu sebentar lalu coba lagi.",
            }), 429
        return "Terlalu banyak permintaan. Coba lagi sebentar lagi.", 429

    @app.route("/healthz")
    def healthz():
        """Health check untuk deployment: cek aplikasi dan koneksi database."""
        try:
            db.session.execute(text("SELECT 1"))
            return jsonify({"status": "ok", "database": "connected"}), 200
        except Exception:
            db.session.rollback()
            app.logger.exception("Health check database gagal")
            return jsonify({"status": "degraded", "database": "unavailable"}), 503

    @app.route("/")
    def root():
        if current_user.is_authenticated:
            return redirect(url_for("produk.index"))
        from paket_utils import (
            BATAS_AI_INSIGHT_BULANAN_FREE,
            BATAS_ANALISIS_BULANAN_FREE,
            BATAS_ANALISIS_PROMO_BULANAN_FREE,
            BATAS_IMPOR_TRANSAKSI_BULANAN_FREE,
            BATAS_PRODUK_FREE,
        )

        def rupiah(n):
            return f"{int(n):,}".replace(",", ".")

        promo = app.config["MIDTRANS_PRO_PRICE"]
        normal = app.config["MIDTRANS_PRO_PRICE_NORMAL"]
        ada_diskon = promo < normal
        return render_template(
            "landing.html",
            ada_diskon=ada_diskon,
            harga_pro=rupiah(promo),
            harga_normal=rupiah(normal),
            hemat=rupiah(max(normal - promo, 0)),
            persen_diskon=round((normal - promo) * 100 / normal) if ada_diskon else 0,
            batas_produk=BATAS_PRODUK_FREE,
            batas_impor=BATAS_IMPOR_TRANSAKSI_BULANAN_FREE,
            batas_analisis=BATAS_ANALISIS_BULANAN_FREE,
            batas_analisis_promo=BATAS_ANALISIS_PROMO_BULANAN_FREE,
            batas_ai=BATAS_AI_INSIGHT_BULANAN_FREE,
        )

    @app.after_request
    def no_store_untuk_user_login(resp):
        """Cegah Back di HP menampilkan halaman cabang lama dari cache."""
        if current_user.is_authenticated:
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.cli.command("init-db")
    def init_db_command():
        """Inisialisasi database dan migrasi secara eksplisit."""
        with app.app_context():
            db.create_all()
            _migrasi_pro_sampai()
            _migrasi_struk()
            _migrasi_riwayat_promo()
            _migrasi_bundling_multi_produk()
            _isi_akses_awal()

        print("Inisialisasi database dan migrasi selesai.")

    # Startup web tidak menjalankan migrasi atau operasi tulis database.
    return app


# Objek aplikasi tingkat modul untuk deployment serverless seperti Vercel.
app = create_app()


if __name__ == "__main__":
    app.run(debug=False)
