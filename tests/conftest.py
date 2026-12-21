"""Fixture bersama. Tes memakai SQLite in-memory, bukan MySQL."""
import os

# Config.SECRET_KEY wajib ada; set sebelum modul aplikasi diimpor.
os.environ.setdefault("SECRET_KEY", "kunci-khusus-tes")

import pytest
from flask import Flask

from extensions import db


@pytest.fixture()
def app():
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY="kunci-khusus-tes",
        TESTING=True,
        SQLALCHEMY_DATABASE_URI="sqlite://",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    db.init_app(app)
    import models  # noqa: F401
    import models_belajar  # noqa: F401

    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


def buat_umkm(nama="Toko A", paket="free"):
    from models import UMKM

    umkm = UMKM(nama_usaha=nama, kategori="kuliner", margin_minimum=10, paket=paket)
    db.session.add(umkm)
    db.session.commit()
    return umkm


def buat_produk(umkm, nama="Kopi", harga=10000, hpp=6000):
    from models import Produk

    p = Produk(umkm_id=umkm.id, nama=nama, harga_jual=harga, hpp=hpp)
    db.session.add(p)
    db.session.commit()
    return p


def buat_transaksi(umkm, created_at=None):
    from models import Transaksi

    t = Transaksi(umkm_id=umkm.id, total=0)
    if created_at is not None:
        t.created_at = created_at
    db.session.add(t)
    return t
