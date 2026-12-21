import hashlib
from decimal import Decimal

from flask import Flask

from blueprints.payment import (
    _valid_notification_signature,
    _amount_matches,
    _status_matches_payment,
    _is_paid_status,
)


def test_signature_valid_and_invalid():
    app = Flask(__name__)
    app.config["MIDTRANS_SIGNATURE_SECRET_KEY"] = "test-secret-only"

    data = {
        "order_id": "VINSIGHT-TEST001",
        "status_code": "200",
        "gross_amount": "59000.00",
    }

    raw = (
        data["order_id"]
        + data["status_code"]
        + data["gross_amount"]
        + app.config["MIDTRANS_SIGNATURE_SECRET_KEY"]
    )
    data["signature_key"] = hashlib.sha512(raw.encode()).hexdigest()

    with app.app_context():
        assert _valid_notification_signature(data) is True

        data["signature_key"] = "invalid"
        assert _valid_notification_signature(data) is False

        data["signature_key"] = ""
        assert _valid_notification_signature(data) is False

    print("signature valid/invalid OK")


def test_amount_matching():
    assert _amount_matches("59000.00", Decimal("59000.00"))
    assert not _amount_matches("59001.00", Decimal("59000.00"))
    assert not _amount_matches("invalid", Decimal("59000.00"))

    print("amount matching OK")


def test_status_matching():
    class FakePayment:
        order_id = "VINSIGHT-TEST001"
        gross_amount = Decimal("59000.00")

    payment = FakePayment()

    status = {
        "order_id": "VINSIGHT-TEST001",
        "gross_amount": "59000.00",
    }

    assert _status_matches_payment(status, payment)
    status["order_id"] = "ORDER-LAIN"
    assert not _status_matches_payment(status, payment)

    print("order ID dan status matching OK")


def test_paid_status():
    assert _is_paid_status({
        "status_code": "200",
        "transaction_status": "settlement",
    })

    assert _is_paid_status({
        "status_code": "200",
        "transaction_status": "capture",
        "fraud_status": "accept",
    })

    assert not _is_paid_status({
        "status_code": "201",
        "transaction_status": "settlement",
    })

    assert not _is_paid_status({
        "status_code": "200",
        "transaction_status": "capture",
        "fraud_status": "deny",
    })

    assert not _is_paid_status({
        "status_code": "200",
        "transaction_status": "capture",
        "fraud_status": None,
    })

    assert not _is_paid_status({
        "status_code": "200",
        "transaction_status": "capture",
        "fraud_status": "challenge",
    })

    assert not _is_paid_status({
        "status_code": "200",
        "transaction_status": "capture",
        "fraud_status": "unknown",
    })

    print("status pembayaran OK")


if __name__ == "__main__":
    test_signature_valid_and_invalid()
    test_amount_matching()
    test_status_matching()
    test_paid_status()
    print("SEMUA TES PAYMENT SECURITY LULUS")
