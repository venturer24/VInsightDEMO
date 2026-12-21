import base64
import hashlib
import hmac
import uuid
from decimal import Decimal, InvalidOperation
from datetime import datetime, timedelta

import requests
from flask import Blueprint, current_app, jsonify, redirect, render_template, request, url_for, flash
from flask_login import current_user, login_required

from extensions import db
from models import Payment, UMKM

payment_bp = Blueprint("payment", __name__, url_prefix="/payment")

# Lama satu kali pembayaran Pro (sesuai item "VInsight Pro - 1 Bulan").
MASA_PRO_HARI = 30


def harga_pro_untuk(umkm):
    """Harga Pro per bulan untuk UMKM ini.

    Harga promo dikunci selama PRO_PROMO_BULAN bulan (dihitung sejak
    pembayaran Pro pertama yang berhasil). Setelah itu harga normal.
    Tanpa perubahan struktur database: diturunkan dari tabel payments.
    """
    cfg = current_app.config
    promo, normal = cfg["MIDTRANS_PRO_PRICE"], cfg["MIDTRANS_PRO_PRICE_NORMAL"]
    pertama = (
        Payment.query.filter(Payment.umkm_id == umkm.id, Payment.paid_at.isnot(None))
        .order_by(Payment.paid_at.asc())
        .first()
    )
    if not pertama:
        return promo, None
    batas = pertama.paid_at + timedelta(days=30 * cfg["PRO_PROMO_BULAN"])
    if datetime.utcnow() < batas:
        return promo, batas
    return normal, batas


def _midtrans_base_url():
    if current_app.config["MIDTRANS_IS_PRODUCTION"]:
        return "https://app.midtrans.com", "https://api.midtrans.com"
    return "https://app.sandbox.midtrans.com", "https://api.sandbox.midtrans.com"


def _auth_headers():
    key = current_app.config["MIDTRANS_SERVER_KEY"]
    token = base64.b64encode(f"{key}:".encode()).decode()
    return {"Authorization": f"Basic {token}", "Content-Type": "application/json", "Accept": "application/json"}


def _get_status(order_id):
    _, api_base = _midtrans_base_url()
    r = requests.get(f"{api_base}/v2/{order_id}/status", headers=_auth_headers(), timeout=20)
    r.raise_for_status()
    return r.json()


def _valid_notification_signature(data):
    secret = current_app.config.get("MIDTRANS_SIGNATURE_SECRET_KEY", "")
    if not secret:
        return False

    fields = (
        data.get("order_id"),
        data.get("status_code"),
        data.get("gross_amount"),
        data.get("signature_key"),
    )
    if not all(isinstance(value, str) and value for value in fields):
        return False

    order_id, status_code, gross_amount, received = fields
    raw = order_id + status_code + gross_amount + secret
    expected = hashlib.sha512(raw.encode("utf-8")).hexdigest()

    return hmac.compare_digest(expected.lower(), received.lower())


def _amount_matches(value, expected):
    try:
        return Decimal(str(value)).quantize(Decimal("0.01")) == Decimal(
            str(expected)
        ).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError, ValueError):
        return False


def _status_matches_payment(status, payment):
    return (
        status.get("order_id") == payment.order_id
        and _amount_matches(status.get("gross_amount"), payment.gross_amount)
    )


def _is_paid_status(status):
    tx_status = status.get("transaction_status")
    fraud_status = status.get("fraud_status")

    return (
        status.get("status_code") == "200"
        and (
            tx_status == "settlement"
            or (tx_status == "capture" and fraud_status == "accept")
        )
    )


def _activate_if_paid(payment, status, umkm):
    tx_status = status.get("transaction_status")
    fraud_status = status.get("fraud_status")

    payment.transaction_status = tx_status or payment.transaction_status
    payment.fraud_status = fraud_status
    payment.payment_type = status.get("payment_type") or payment.payment_type
    payment.transaction_id = status.get("transaction_id") or payment.transaction_id

    paid = _is_paid_status(status)

    if paid:
        sekarang = datetime.utcnow()

        # paid_at menjadi penanda agar satu order hanya memperpanjang Pro sekali.
        if payment.paid_at is None:
            payment.paid_at = sekarang
            mulai = (
                umkm.pro_sampai
                if umkm.pro_sampai and umkm.pro_sampai > sekarang
                else sekarang
            )
            umkm.pro_sampai = mulai + timedelta(days=MASA_PRO_HARI)

        if umkm.pro_sampai is None or umkm.pro_sampai > sekarang:
            umkm.paket = "pro"

    db.session.commit()
    return paid


@payment_bp.route("/create", methods=["POST"])
@login_required
def create():
    if current_user.role != "owner":
        flash("Hanya owner yang dapat berlangganan paket Pro.", "danger")
        return redirect(url_for("paket.index"))

    server_key = current_app.config["MIDTRANS_SERVER_KEY"]
    if not server_key or server_key.startswith("ISI_"):
        flash("Server Key Midtrans belum dikonfigurasi di file .env.", "danger")
        return redirect(url_for("paket.index"))


    umkm = current_user.umkm
    if umkm.is_pro:
        flash("UMKM Anda sudah menggunakan paket Pro.", "info")
        return redirect(url_for("paket.index"))


    amount, _ = harga_pro_untuk(umkm)
    order_id = f"VINSIGHT-{uuid.uuid4().hex[:20].upper()}"
    payment = Payment(
        umkm_id=umkm.id,
        user_id=current_user.id,
        order_id=order_id,
        paket="pro",
        gross_amount=amount,
    )
    db.session.add(payment)
    db.session.flush()

    payload = {
        "transaction_details": {"order_id": order_id, "gross_amount": amount},
        "item_details": [{"id": "VINSIGHT-PRO", "price": amount, "quantity": 1, "name": "VInsight Pro - 1 Bulan"}],
        "customer_details": {"first_name": current_user.nama, "email": current_user.email},
        "callbacks": {
            "finish": url_for("payment.finish", _external=True),
        },
    }

    try:
        snap_base, _ = _midtrans_base_url()
        r = requests.post(f"{snap_base}/snap/v1/transactions", json=payload, headers=_auth_headers(), timeout=20)
        data = r.json()
        if not r.ok:
            current_app.logger.error(
                "Midtrans transaction creation failed: HTTP %s; order_id=%s",
                r.status_code,
                order_id,
            )
            db.session.rollback()
            flash("Pembayaran belum dapat diproses. Silakan coba lagi beberapa saat.", "danger")
            return redirect(url_for("paket.index"))

        payment.snap_token = data.get("token")
        payment.snap_redirect_url = data.get("redirect_url")
        db.session.commit()
        return redirect(payment.snap_redirect_url)
    except requests.RequestException:
        db.session.rollback()
        current_app.logger.exception("Midtrans connection error")
        flash("Tidak dapat terhubung ke Midtrans Sandbox.", "danger")
        return redirect(url_for("paket.index"))


@payment_bp.route("/finish")
@login_required
def finish():
    order_id = request.args.get("order_id")
    if not order_id:
        flash("Transaksi tidak ditemukan.", "warning")
        return redirect(url_for("paket.index"))

    payment = Payment.query.filter_by(
        order_id=order_id,
        umkm_id=current_user.umkm_id,
    ).first()

    if not payment:
        flash("Transaksi tidak ditemukan untuk UMKM ini.", "danger")
        return redirect(url_for("paket.index"))

    try:
        status = _get_status(order_id)

        if not _status_matches_payment(status, payment):
            current_app.logger.warning(
                "Midtrans finish status mismatch: order_id=%s", order_id
            )
            flash("Status pembayaran belum dapat dicocokkan.", "warning")
        elif _is_paid_status(status):
            flash(
                "Midtrans mengonfirmasi pembayaran. "
                "Aktivasi Pro menunggu pemrosesan notifikasi pembayaran.",
                "info",
            )
        else:
            flash(
                f"Status pembayaran: {status.get('transaction_status', 'belum diketahui')}. "
                "Paket Pro belum diaktifkan.",
                "info",
            )

    except (requests.RequestException, ValueError):
        flash(
            "Status pembayaran belum dapat diverifikasi. "
            "Silakan periksa kembali halaman paket.",
            "warning",
        )

    return redirect(url_for("paket.index"))


@payment_bp.route("/notification", methods=["POST"])
def notification():
    """Webhook Midtrans dengan validasi signature dan status API."""
    data = request.get_json(silent=True) or {}

    if not _valid_notification_signature(data):
        if not current_app.config.get("MIDTRANS_SIGNATURE_SECRET_KEY"):
            return jsonify({"message": "notification verification is not configured"}), 503
        return jsonify({"message": "invalid notification signature"}), 403

    order_id = data.get("order_id")
    payment = Payment.query.filter_by(order_id=order_id).first()

    if not payment:
        return jsonify({"message": "payment not found"}), 404

    if not _amount_matches(data.get("gross_amount"), payment.gross_amount):
        return jsonify({"message": "notification amount mismatch"}), 400

    try:
        # Status dari API Midtrans menjadi sumber status transaksi.
        status = _get_status(order_id)
    except (requests.RequestException, ValueError):
        current_app.logger.exception("Midtrans status verification failed")
        return jsonify({"message": "status verification failed"}), 502

    if not _status_matches_payment(status, payment):
        current_app.logger.warning(
            "Midtrans API status mismatch: order_id=%s", order_id
        )
        return jsonify({"message": "verified status does not match payment"}), 409

    try:
        # Kunci payment dan UMKM untuk mencegah aktivasi bersamaan
        # memperpanjang masa Pro dua kali.
        payment = (
            Payment.query.filter_by(order_id=order_id)
            .with_for_update()
            .first()
        )

        if not payment:
            return jsonify({"message": "payment not found"}), 404

        umkm = (
            UMKM.query.filter_by(id=payment.umkm_id)
            .with_for_update()
            .first()
        )

        if not umkm:
            return jsonify({"message": "UMKM not found"}), 404

        _activate_if_paid(payment, status, umkm)

    except Exception:
        db.session.rollback()
        current_app.logger.exception("Midtrans notification processing failed")
        return jsonify({"message": "notification processing failed"}), 500

    return jsonify({"status": "ok"})


@payment_bp.route("/status/<order_id>")
@login_required
def status(order_id):
    payment = Payment.query.filter_by(order_id=order_id, umkm_id=current_user.umkm_id).first_or_404()
    return jsonify({
        "order_id": payment.order_id,
        "status": payment.transaction_status,
        "paid_at": payment.paid_at.isoformat() if payment.paid_at else None,
    })
