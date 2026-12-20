"""Model tambahan untuk fitur "Makin Lama Makin Pintar" dan "Target & Kemajuan".

Dipisah dari models.py supaya perubahan ini tidak menyentuh model yang sudah
ada. Tabelnya dibuat otomatis oleh db.create_all() saat aplikasi start (tabel
baru, jadi tidak perlu ALTER TABLE). Pastikan modul ini di-import sebelum
create_all(): lihat app.py.

Catatan: sengaja TIDAK ada tabel "prediksi". Akurasi prediksi dihitung ulang
(replay) dari riwayat promo yang sudah ada -- lihat belajar.hitung_akurasi() --
sehingga langsung berlaku untuk data lama dan tidak perlu migrasi.
"""
from datetime import datetime
from uuid import uuid4

from extensions import db

JENIS_TARGET = ("omzet", "profit")


class TargetBulanan(db.Model):
    """Satu target per UMKM (cabang) per bulan, berjenis omzet ATAU profit."""

    __tablename__ = "target_bulanan"
    __table_args__ = (
        db.UniqueConstraint("umkm_id", "tahun", "bulan", name="uq_target_umkm_bulan"),
    )

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid4()))
    umkm_id = db.Column(
        db.String(36), db.ForeignKey("umkm.id", ondelete="CASCADE"), nullable=False, index=True
    )
    tahun = db.Column(db.Integer, nullable=False)
    bulan = db.Column(db.Integer, nullable=False)  # 1-12
    jenis = db.Column(db.String(10), nullable=False, default="omzet")  # omzet | profit
    nilai = db.Column(db.Numeric(14, 2), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
