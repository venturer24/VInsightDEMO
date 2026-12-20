import secrets
import uuid
from datetime import datetime, timedelta

from flask import g, session
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

from extensions import db, login_manager
from waktu import hari_ini_wib

# Berapa lama link reset password berlaku setelah diminta.
RESET_TOKEN_VALID_MINUTES = 30

# Kunci session untuk menyimpan cabang (UMKM) yang sedang aktif.
SESSION_CABANG_AKTIF = "active_umkm_id"


def gen_uuid():
    return str(uuid.uuid4())


class UMKM(db.Model):
    __tablename__ = "umkm"

    id = db.Column(db.String(36), primary_key=True, default=gen_uuid)
    nama_usaha = db.Column(db.String(150), nullable=False)
    kategori = db.Column(db.String(100))
    margin_minimum = db.Column(db.Numeric(5, 2), nullable=False, default=0)
    # Paket langganan. UMKM lama yang belum punya kolom ini di DB akan diisi
    # 'free' lewat ALTER TABLE (lihat migration.sql), sesuai default di sini.
    paket = db.Column(
        db.Enum("free", "pro", name="umkm_paket"),
        nullable=False,
        default="free",
        server_default="free",
    )
    # Batas akhir masa aktif paket Pro (UTC). NULL = tanpa batas (akun lama /
    # simulasi). Kalau sudah lewat, UMKM otomatis dianggap Free dan kolom
    # `paket` diturunkan ke 'free' (lihat turunkan_jika_kedaluwarsa()).
    pro_sampai = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    users = db.relationship("User", backref="umkm_asal", lazy=True, cascade="all, delete-orphan")
    produk_list = db.relationship("Produk", backref="umkm", lazy=True, cascade="all, delete-orphan")
    transaksi_list = db.relationship("Transaksi", backref="umkm", lazy=True, cascade="all, delete-orphan")
    rekomendasi_list = db.relationship(
        "RekomendasiBundling", backref="umkm", lazy=True, cascade="all, delete-orphan"
    )
    rekomendasi_promo_produk_list = db.relationship(
        "RekomendasiPromoProduk", backref="umkm", lazy=True, cascade="all, delete-orphan"
    )
    analisis_log_list = db.relationship(
        "AnalisisLog", backref="umkm", lazy=True, cascade="all, delete-orphan"
    )

    @property
    def is_pro(self):
        """True hanya kalau paket Pro dan masa aktifnya belum habis."""
        if self.paket != "pro":
            return False
        return self.pro_sampai is None or self.pro_sampai > datetime.utcnow()

    def turunkan_jika_kedaluwarsa(self):
        """Kembalikan paket ke Free kalau masa Pro sudah habis.

        Return True kalau paket berubah (pemanggil yang melakukan commit).
        """
        if (
            self.paket == "pro"
            and self.pro_sampai is not None
            and self.pro_sampai <= datetime.utcnow()
        ):
            self.paket = "free"
            return True
        return False

    def __repr__(self):
        return f"<UMKM {self.nama_usaha}>"


class Payment(db.Model):
    """Transaksi langganan VInsight melalui Midtrans."""
    __tablename__ = "payments"

    id = db.Column(db.String(36), primary_key=True, default=gen_uuid)
    umkm_id = db.Column(db.String(36), db.ForeignKey("umkm.id"), nullable=False, index=True)
    user_id = db.Column(db.String(36), db.ForeignKey("users.id"), nullable=False, index=True)
    order_id = db.Column(db.String(100), unique=True, nullable=False, index=True)
    paket = db.Column(db.String(30), nullable=False, default="pro")
    gross_amount = db.Column(db.Numeric(12, 2), nullable=False)
    transaction_status = db.Column(db.String(30), nullable=False, default="pending")
    fraud_status = db.Column(db.String(30))
    payment_type = db.Column(db.String(50))
    transaction_id = db.Column(db.String(100))
    snap_token = db.Column(db.String(255))
    snap_redirect_url = db.Column(db.Text)
    paid_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    umkm = db.relationship("UMKM", backref=db.backref("payments", lazy=True))
    user = db.relationship("User", backref=db.backref("payments", lazy=True))



class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.String(36), primary_key=True, default=gen_uuid)
    # UMKM/toko "asal" user ini (yang dibuat saat registrasi). Nama kolom di DB
    # tetap `umkm_id` & `role` supaya tidak perlu migrasi kolom. Untuk cabang
    # yang sedang dipakai, gunakan properti `umkm_id` / `umkm` / `role` di bawah
    # (mengikuti cabang aktif di session), bukan kolom asal ini.
    umkm_asal_id = db.Column("umkm_id", db.String(36), db.ForeignKey("umkm.id"), nullable=False)
    nama = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role_asal = db.Column("role", db.Enum("owner", "staff", name="user_role"), nullable=False, default="owner")
    # Dipakai untuk fitur lupa password: token acak + waktu kadaluarsanya.
    # Nullable karena user lama (sebelum fitur ini ada) belum punya nilai.
    reset_token = db.Column(db.String(100), nullable=True, index=True)
    reset_token_expires = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def generate_reset_token(self) -> str:
        """Buat token reset password baru (acak) dan simpan waktu kadaluarsanya."""
        token = secrets.token_urlsafe(32)
        self.reset_token = token
        self.reset_token_expires = datetime.utcnow() + timedelta(minutes=RESET_TOKEN_VALID_MINUTES)
        return token

    def reset_token_is_valid(self, token: str) -> bool:
        return bool(
            token
            and self.reset_token
            and self.reset_token_expires
            and secrets.compare_digest(self.reset_token, token)
            and datetime.utcnow() <= self.reset_token_expires
        )

    def clear_reset_token(self):
        self.reset_token = None
        self.reset_token_expires = None

    # ------------------------------------------------------------------
    # Multi-cabang: satu user bisa punya akses ke banyak UMKM (cabang/toko).
    # `umkm_id`, `umkm`, dan `role` selalu mengikuti cabang yang sedang aktif,
    # jadi seluruh blueprint yang memakai current_user.umkm_id / .umkm / .role
    # otomatis bekerja pada cabang aktif tanpa perlu diubah.
    # ------------------------------------------------------------------
    def _akses_aktif(self):
        """(umkm_id, role) cabang aktif. Cabang dari session hanya dipakai kalau
        user memang punya akses ke sana; kalau tidak, jatuh ke toko asal."""
        cache = getattr(g, "_akses_aktif", None)
        if cache is not None and cache[0] == self.id:
            return cache[1]

        hasil = None
        aktif_id = session.get(SESSION_CABANG_AKTIF)
        if aktif_id:
            akses = UserUMKM.query.filter_by(user_id=self.id, umkm_id=aktif_id).first()
            if akses:
                hasil = (akses.umkm_id, akses.role)
        if hasil is None:
            akses = UserUMKM.query.filter_by(user_id=self.id, umkm_id=self.umkm_asal_id).first()
            hasil = (akses.umkm_id, akses.role) if akses else (self.umkm_asal_id, self.role_asal)

        g._akses_aktif = (self.id, hasil)
        return hasil

    @property
    def umkm_id(self):
        return self._akses_aktif()[0]

    @property
    def umkm(self):
        return UMKM.query.get(self.umkm_id)

    @property
    def role(self):
        return self._akses_aktif()[1]

    def daftar_cabang(self):
        """Semua UMKM/cabang yang bisa diakses user ini, urut dari yang paling awal."""
        hasil = (
            UMKM.query.join(UserUMKM, UserUMKM.umkm_id == UMKM.id)
            .filter(UserUMKM.user_id == self.id)
            .order_by(UserUMKM.created_at, UMKM.nama_usaha)
            .all()
        )
        return hasil or [self.umkm_asal]

    def pilih_cabang(self, umkm_id) -> bool:
        """Pindah cabang aktif. False kalau user tidak punya akses ke cabang itu."""
        akses = UserUMKM.query.filter_by(user_id=self.id, umkm_id=umkm_id).first()
        if not akses:
            return False
        session[SESSION_CABANG_AKTIF] = umkm_id
        g.pop("_akses_aktif", None)
        return True

    def __repr__(self):
        return f"<User {self.email}>"


class UserUMKM(db.Model):
    """Hak akses user ke sebuah UMKM (cabang/toko), lengkap dengan role-nya di
    UMKM tersebut. Setiap cabang adalah record UMKM tersendiri dengan data dan
    paket (Free/Pro) sendiri."""

    __tablename__ = "user_umkm"
    __table_args__ = (db.UniqueConstraint("user_id", "umkm_id", name="uq_user_umkm"),)

    id = db.Column(db.String(36), primary_key=True, default=gen_uuid)
    user_id = db.Column(db.String(36), db.ForeignKey("users.id"), nullable=False, index=True)
    umkm_id = db.Column(db.String(36), db.ForeignKey("umkm.id"), nullable=False, index=True)
    role = db.Column(db.Enum("owner", "staff", name="user_umkm_role"), nullable=False, default="owner")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    user = db.relationship(
        "User", backref=db.backref("akses_list", lazy=True, cascade="all, delete-orphan")
    )
    umkm = db.relationship(
        "UMKM", backref=db.backref("akses_list", lazy=True, cascade="all, delete-orphan")
    )

    def __repr__(self):
        return f"<UserUMKM user={self.user_id} umkm={self.umkm_id} role={self.role}>"


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(user_id)


class Produk(db.Model):
    __tablename__ = "produk"

    id = db.Column(db.String(36), primary_key=True, default=gen_uuid)
    umkm_id = db.Column(db.String(36), db.ForeignKey("umkm.id"), nullable=False)
    nama = db.Column(db.String(150), nullable=False)
    kategori = db.Column(db.String(100))
    harga_jual = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    hpp = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    transaksi_items = db.relationship("TransaksiItem", backref="produk", lazy=True)

    @property
    def margin_persen(self):
        if not self.harga_jual:
            return 0
        return float((self.harga_jual - self.hpp) / self.harga_jual * 100)

    def __repr__(self):
        return f"<Produk {self.nama}>"


class Transaksi(db.Model):
    __tablename__ = "transaksi"

    id = db.Column(db.String(36), primary_key=True, default=gen_uuid)
    umkm_id = db.Column(db.String(36), db.ForeignKey("umkm.id"), nullable=False)
    tanggal = db.Column(db.Date, nullable=False, default=hari_ini_wib)
    source = db.Column(db.Enum("manual", "import", name="transaksi_source"), nullable=False, default="manual")
    total = db.Column(db.Numeric(12, 2), nullable=False, default=0)
    # Data struk (hanya terisi untuk transaksi Kasir Cepat; NULL untuk import / data lama).
    # no_struk berurutan per UMKM (cabang). uang_diterima wajib di Kasir Cepat; NULL hanya pada data lama.
    # total_hemat = total potongan bundling + promo saat transaksi dibuat (snapshot).
    no_struk = db.Column(db.Integer, nullable=True)
    # Token publik acak untuk EcoReceipt; tidak menampilkan ID database ke pelanggan.
    receipt_token = db.Column(db.String(48), unique=True, nullable=True, default=lambda: secrets.token_urlsafe(24))
    uang_diterima = db.Column(db.Numeric(12, 2), nullable=True)
    total_hemat = db.Column(db.Numeric(12, 2), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    items = db.relationship("TransaksiItem", backref="transaksi", lazy=True, cascade="all, delete-orphan")

    @property
    def kembalian(self):
        """Uang kembali; None kalau uang diterima tidak dicatat."""
        if self.uang_diterima is None:
            return None
        return max(0.0, float(self.uang_diterima) - float(self.total))

    @property
    def label_struk(self):
        """Nomor struk tampilan, mis. #00042. Transaksi lama tanpa nomor memakai potongan ID."""
        if self.no_struk:
            return f"#{self.no_struk:05d}"
        return "#" + (self.id or "")[:8].upper()

    @property
    def total_hpp(self):
        return sum(float(item.qty) * float(item.produk.hpp) for item in self.items)

    @property
    def profit(self):
        return float(self.total) - self.total_hpp

    @property
    def margin_persen(self):
        if not self.total:
            return 0
        return self.profit / float(self.total) * 100

    def hitung_ulang_total(self):
        self.total = sum((item.subtotal for item in self.items), start=0)

    def __repr__(self):
        return f"<Transaksi {self.id} - {self.tanggal}>"


class TransaksiItem(db.Model):
    __tablename__ = "transaksi_item"

    id = db.Column(db.String(36), primary_key=True, default=gen_uuid)
    transaksi_id = db.Column(db.String(36), db.ForeignKey("transaksi.id"), nullable=False)
    produk_id = db.Column(db.String(36), db.ForeignKey("produk.id"), nullable=False)
    qty = db.Column(db.Integer, nullable=False, default=1)
    # harga_satuan disnapshot saat transaksi dibuat, supaya perubahan harga_jual
    # produk di masa depan tidak mengubah riwayat transaksi lama.
    harga_satuan = db.Column(db.Numeric(12, 2), nullable=False)
    subtotal = db.Column(db.Numeric(12, 2), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def hitung_subtotal(self):
        self.subtotal = float(self.harga_satuan) * int(self.qty)

    def __repr__(self):
        return f"<TransaksiItem produk={self.produk_id} qty={self.qty}>"


class RekomendasiBundling(db.Model):
    __tablename__ = "rekomendasi_bundling"

    id = db.Column(db.String(36), primary_key=True, default=gen_uuid)
    umkm_id = db.Column(db.String(36), db.ForeignKey("umkm.id"), nullable=False)
    support = db.Column(db.Numeric(6, 4))
    confidence = db.Column(db.Numeric(6, 4))
    lift = db.Column(db.Numeric(6, 4))
    harga_bundle = db.Column(db.Numeric(12, 2))
    status = db.Column(
        db.Enum("pending", "aktif", "ditolak", name="rekomendasi_status"),
        nullable=False,
        default="pending",
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Produk anggota bundle (2-4 produk). Diurutkan lewat kolom `urutan` di
    # RekomendasiBundlingItem, produk consequent (hasil best-split confidence)
    # selalu disimpan terakhir -- lihat _hitung_rules() di blueprints/analisis.py.
    items = db.relationship(
        "RekomendasiBundlingItem",
        backref="rekomendasi",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="RekomendasiBundlingItem.urutan",
    )
    riwayat_promo = db.relationship(
        "RiwayatPromo", backref="rekomendasi", lazy=True, cascade="all, delete-orphan"
    )

    @property
    def produk_ids(self):
        """Daftar produk_id anggota bundle, urut sesuai `urutan`."""
        return [it.produk_id for it in self.items]

    @property
    def produk_list(self):
        """Daftar objek Produk anggota bundle, urut sesuai `urutan`."""
        return [it.produk for it in self.items]

    @property
    def nama_gabungan(self):
        """Nama produk digabung dgn ' + ', mis. 'Kopi + Gula + Susu'."""
        return " + ".join(p.nama for p in self.produk_list)

    def __repr__(self):
        return f"<RekomendasiBundling {self.nama_gabungan}>"


class RekomendasiBundlingItem(db.Model):
    """Anggota produk dari satu rekomendasi bundling (2-4 baris per rekomendasi)."""

    __tablename__ = "rekomendasi_bundling_item"

    id = db.Column(db.String(36), primary_key=True, default=gen_uuid)
    rekom_id = db.Column(db.String(36), db.ForeignKey("rekomendasi_bundling.id"), nullable=False)
    produk_id = db.Column(db.String(36), db.ForeignKey("produk.id"), nullable=False)
    # 0..n-1: urutan tampil produk dalam bundle. Produk hasil best-split
    # confidence (the "consequent") disimpan dengan urutan tertinggi.
    urutan = db.Column(db.Integer, nullable=False, default=0)

    produk = db.relationship("Produk")

    def __repr__(self):
        return f"<RekomendasiBundlingItem rekom={self.rekom_id} produk={self.produk_id}>"


class RiwayatPromo(db.Model):
    __tablename__ = "riwayat_promo"

    id = db.Column(db.String(36), primary_key=True, default=gen_uuid)
    rekomendasi_id = db.Column(db.String(36), db.ForeignKey("rekomendasi_bundling.id"), nullable=False)
    periode_mulai = db.Column(db.Date, nullable=False)
    periode_selesai = db.Column(db.Date, nullable=False)
    # Harga paket yang benar-benar dipakai pengguna saat promo (opsional).
    harga_promo = db.Column(db.Numeric(12, 2))
    # Jumlah transaksi yang memuat SEMUA produk paket (sebelum vs selama promo).
    transaksi_before = db.Column(db.Integer)
    transaksi_after = db.Column(db.Integer)
    omzet_before = db.Column(db.Numeric(12, 2))
    omzet_after = db.Column(db.Numeric(12, 2))
    profit_before = db.Column(db.Numeric(12, 2))
    profit_after = db.Column(db.Numeric(12, 2))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    @property
    def kenaikan_omzet_persen(self):
        if not self.omzet_before:
            return None
        return float((self.omzet_after - self.omzet_before) / self.omzet_before * 100)

    @property
    def kenaikan_profit_persen(self):
        if not self.profit_before:
            return None
        return float((self.profit_after - self.profit_before) / self.profit_before * 100)

    @property
    def kenaikan_transaksi_persen(self):
        if not self.transaksi_before or self.transaksi_after is None:
            return None
        return float((self.transaksi_after - self.transaksi_before) / self.transaksi_before * 100)

    def __repr__(self):
        return f"<RiwayatPromo rekomendasi={self.rekomendasi_id}>"


class RekomendasiPromoProduk(db.Model):
    """Rekomendasi promosi otomatis di luar bundling — misal diskon untuk
    satu produk yang penjualannya melambat dibanding periode sebelumnya
    dan/atau dibanding produk lain."""

    __tablename__ = "rekomendasi_promo_produk"

    id = db.Column(db.String(36), primary_key=True, default=gen_uuid)
    umkm_id = db.Column(db.String(36), db.ForeignKey("umkm.id"), nullable=False)
    produk_id = db.Column(db.String(36), db.ForeignKey("produk.id"), nullable=False)

    alasan = db.Column(
        db.Enum("lambat_laku", name="rekomendasi_promo_alasan"),
        nullable=False,
        default="lambat_laku",
    )
    hari_window = db.Column(db.Integer, nullable=False, default=30)
    qty_periode_baru = db.Column(db.Integer, nullable=False, default=0)
    qty_periode_sebelumnya = db.Column(db.Integer, nullable=False, default=0)
    rata_rata_qty_produk_lain = db.Column(db.Numeric(10, 2))
    penurunan_persen = db.Column(db.Numeric(6, 2))

    diskon_persen_usulan = db.Column(db.Numeric(5, 2))
    harga_setelah_diskon = db.Column(db.Numeric(12, 2))

    status = db.Column(
        db.Enum("pending", "aktif", "ditolak", name="rekomendasi_promo_status"),
        nullable=False,
        default="pending",
    )
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    produk = db.relationship("Produk")
    riwayat_promo = db.relationship(
        "RiwayatPromoProduk", backref="rekomendasi_produk", lazy=True, cascade="all, delete-orphan"
    )

    def __repr__(self):
        return f"<RekomendasiPromoProduk produk={self.produk_id} diskon={self.diskon_persen_usulan}%>"


class RiwayatPromoProduk(db.Model):
    """Riwayat efektivitas promo diskon produk tunggal (bukan bundling),
    dengan struktur before/after yang sama seperti RiwayatPromo."""

    __tablename__ = "riwayat_promo_produk"

    id = db.Column(db.String(36), primary_key=True, default=gen_uuid)
    rekomendasi_id = db.Column(db.String(36), db.ForeignKey("rekomendasi_promo_produk.id"), nullable=False)
    periode_mulai = db.Column(db.Date, nullable=False)
    periode_selesai = db.Column(db.Date, nullable=False)
    # Harga jual promo yang benar-benar dipakai pengguna (opsional).
    harga_promo = db.Column(db.Numeric(12, 2))
    # Jumlah transaksi yang memuat produk ini (sebelum vs selama promo).
    transaksi_before = db.Column(db.Integer)
    transaksi_after = db.Column(db.Integer)
    qty_before = db.Column(db.Integer)
    qty_after = db.Column(db.Integer)
    omzet_before = db.Column(db.Numeric(12, 2))
    omzet_after = db.Column(db.Numeric(12, 2))
    profit_before = db.Column(db.Numeric(12, 2))
    profit_after = db.Column(db.Numeric(12, 2))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    @property
    def kenaikan_qty_persen(self):
        if not self.qty_before:
            return None
        return float((self.qty_after - self.qty_before) / self.qty_before * 100)

    @property
    def kenaikan_omzet_persen(self):
        if not self.omzet_before:
            return None
        return float((self.omzet_after - self.omzet_before) / self.omzet_before * 100)

    @property
    def kenaikan_profit_persen(self):
        if not self.profit_before:
            return None
        return float((self.profit_after - self.profit_before) / self.profit_before * 100)

    @property
    def kenaikan_transaksi_persen(self):
        if not self.transaksi_before or self.transaksi_after is None:
            return None
        return float((self.transaksi_after - self.transaksi_before) / self.transaksi_before * 100)

    def __repr__(self):
        return f"<RiwayatPromoProduk rekomendasi={self.rekomendasi_id}>"


class AnalisisLog(db.Model):
    """Catatan setiap kali analisis dijalankan, dipakai khusus untuk menghitung
    kuota bulanan analisis bundling paket Free.

    Tidak pakai tabel rekomendasi_bundling untuk ini karena satu kali analisis
    bisa menghasilkan banyak baris rekomendasi (upsert per pasangan produk),
    jadi jumlah barisnya tidak sama dengan jumlah analisis yang dijalankan.
    """

    __tablename__ = "analisis_log"

    id = db.Column(db.String(36), primary_key=True, default=gen_uuid)
    umkm_id = db.Column(db.String(36), db.ForeignKey("umkm.id"), nullable=False)
    # 'bundling' utk sekarang; kolom dibuat generik (bukan boolean/khusus bundling)
    # supaya jenis analisis lain di masa depan bisa dicatat di tabel yang sama.
    jenis = db.Column(db.String(50), nullable=False, default="bundling")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def __repr__(self):
        return f"<AnalisisLog umkm={self.umkm_id} jenis={self.jenis}>"
