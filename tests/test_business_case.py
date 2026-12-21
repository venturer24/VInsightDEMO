from pathlib import Path

from business_case.calculations import calculate_case

TEMPLATES = str(Path(__file__).resolve().parents[1] / "templates")


def test_baseline_and_scenario_calculation_are_consistent():
    result = calculate_case(
        price=25000, hpp=10000, monthly_units=900, fixed_costs=3000000,
        discount_percent=10, sales_uplift_percent=20,
    )
    assert result["baseline"]["revenue"] == 22_500_000
    assert result["baseline"]["profit"] == 10_500_000
    assert result["scenario"]["revenue"] == 24_300_000
    assert result["scenario"]["profit"] == 10_500_000
    assert result["verdict"] == "neutral"


def test_higher_uplift_can_improve_profit():
    result = calculate_case(
        price=25000, hpp=10000, monthly_units=900, fixed_costs=3000000,
        discount_percent=10, sales_uplift_percent=30,
    )
    assert result["delta_profit"] > 0
    assert result["verdict"] == "positive"


def test_discount_without_uplift_reduces_profit():
    result = calculate_case(
        price=25000, hpp=10000, monthly_units=900, fixed_costs=3000000,
        discount_percent=10, sales_uplift_percent=0,
    )
    assert result["delta_profit"] < 0
    assert result["verdict"] == "negative"


def test_invalid_discount_is_rejected():
    import pytest
    with pytest.raises(ValueError):
        calculate_case(
            price=25000, hpp=10000, monthly_units=900, fixed_costs=3000000,
            discount_percent=90, sales_uplift_percent=20,
        )


def test_public_demo_route_does_not_need_database():
    from flask import Flask
    from blueprints.business_case import business_case_bp

    app = Flask(__name__, template_folder=TEMPLATES)
    app.register_blueprint(business_case_bp)
    response = app.test_client().get("/demo/business-case")
    assert response.status_code == 200
    assert b"DATA SIMULASI TERPISAH" in response.data
    assert b"Kedai Kopi Senja" in response.data
    assert b"10.500.000" in response.data


def test_public_demo_route_accepts_scenario_inputs():
    from flask import Flask
    from blueprints.business_case import business_case_bp

    app = Flask(__name__, template_folder=TEMPLATES)
    app.register_blueprint(business_case_bp)
    response = app.test_client().get(
        "/demo/business-case?price=30000&hpp=12000&monthly_units=500"
        "&fixed_costs=2000000&discount_percent=5&sales_uplift_percent=25"
    )
    assert response.status_code == 200
    assert b"Rp 28.500" in response.data


def test_public_demo_route_rejects_invalid_inputs_safely():
    from flask import Flask
    from blueprints.business_case import business_case_bp

    app = Flask(__name__, template_folder=TEMPLATES)
    app.register_blueprint(business_case_bp)
    response = app.test_client().get("/demo/business-case?discount_percent=95")
    assert response.status_code == 200
    assert b"Diskon harus berada" in response.data
