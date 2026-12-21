from flask import Blueprint, render_template, redirect, url_for, flash, request, session, abort
from flask_login import login_user, logout_user, login_required, current_user

from extensions import db
from models import UMKM, User, UserUMKM, SESSION_CABANG_AKTIF

auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("produk.index"))

    if request.method == "POST":
        nama_usaha = request.form.get("nama_usaha", "").strip()
        kategori = request.form.get("kategori", "").strip()
        margin_minimum = request.form.get("margin_minimum", "0").strip()
        nama = request.form.get("nama", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        password_confirm = request.form.get("password_confirm", "")

        errors = []
        if not nama_usaha:
            errors.append("Nama usaha wajib diisi.")
        if not nama:
            errors.append("Nama pemilik wajib diisi.")
        if not email:
            errors.append("Email wajib diisi.")
        elif User.query.filter_by(email=email).first():
            errors.append("Email sudah terdaftar. Gunakan email lain.")
        if len(password) < 6:
            errors.append("Password minimal 6 karakter.")
        if password != password_confirm:
            errors.append("Konfirmasi password tidak cocok.")
        try:
            margin_minimum_val = float(margin_minimum) if margin_minimum else 0.0
        except ValueError:
            errors.append("Margin minimum harus berupa angka.")
            margin_minimum_val = 0.0

        if errors:
            for e in errors:
                flash(e, "danger")
            return render_template("register.html", form=request.form)

        umkm = UMKM(nama_usaha=nama_usaha, kategori=kategori, margin_minimum=margin_minimum_val)
        db.session.add(umkm)

        user = User(umkm_asal=umkm, nama=nama, email=email, role_asal="owner")
        user.set_password(password)
        db.session.add(user)

        # Hak akses ke toko pertama (cabang lain ditambah lewat menu Tambah Cabang).
        db.session.add(UserUMKM(user=user, umkm=umkm, role="owner"))

        db.session.commit()

        flash("Registrasi berhasil. Silakan login.", "success")
        return redirect(url_for("auth.login"))

    # Nama usaha bisa dikirim dari halaman sambutan (di-escape otomatis oleh Jinja).
    form_awal = {"nama_usaha": request.args.get("nama_usaha", "").strip()[:100]}
    return render_template("register.html", form=form_awal)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("produk.index"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        user = User.query.filter_by(email=email).first()
        if user and user.check_password(password):
            session.pop(SESSION_CABANG_AKTIF, None)  # mulai dari toko asal
            login_user(user)
            flash(f"Selamat datang, {user.nama}!", "success")
            nxt = request.args.get("next", "")
            if not (nxt.startswith("/") and not nxt.startswith("//")):
                nxt = None
            return redirect(nxt or url_for("produk.index", intro="1"))

        flash("Email atau password salah.", "danger")

    return render_template("login.html")


@auth_bp.route("/logout")
@login_required
def logout():
    logout_user()
    session.pop(SESSION_CABANG_AKTIF, None)
    flash("Anda telah logout.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    """Reset password via email belum tersedia pada build publik."""
    abort(404)


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    """Endpoint reset password dinonaktifkan sampai SMTP siap."""
    abort(404)
