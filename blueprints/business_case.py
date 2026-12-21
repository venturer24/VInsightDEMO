"""Public, database-isolated Business Case Simulator demo."""

from flask import Blueprint, render_template, request

from business_case.data import DEMO_CASE
from business_case.calculations import calculate_case

business_case_bp = Blueprint("business_case", __name__)


def _read_number(name, default, cast=float):
    raw = request.args.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = cast(raw)
        if isinstance(value, bool):
            raise ValueError
        return value
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"Nilai {name.replace('_', ' ')} tidak valid.")


@business_case_bp.get("/demo/business-case")
def index():
    inputs = {
        "price": DEMO_CASE["price"],
        "hpp": DEMO_CASE["hpp"],
        "monthly_units": DEMO_CASE["monthly_units"],
        "fixed_costs": DEMO_CASE["fixed_costs"],
        "discount_percent": DEMO_CASE["discount_percent"],
        "sales_uplift_percent": DEMO_CASE["sales_uplift_percent"],
    }
    error = None
    try:
        inputs["price"] = _read_number("price", inputs["price"], int)
        inputs["hpp"] = _read_number("hpp", inputs["hpp"], int)
        inputs["monthly_units"] = _read_number("monthly_units", inputs["monthly_units"], int)
        inputs["fixed_costs"] = _read_number("fixed_costs", inputs["fixed_costs"], int)
        inputs["discount_percent"] = _read_number("discount_percent", inputs["discount_percent"], float)
        inputs["sales_uplift_percent"] = _read_number("sales_uplift_percent", inputs["sales_uplift_percent"], float)
        result = calculate_case(**inputs)
    except ValueError as exc:
        error = str(exc)
        result = calculate_case(
            price=DEMO_CASE["price"],
            hpp=DEMO_CASE["hpp"],
            monthly_units=DEMO_CASE["monthly_units"],
            fixed_costs=DEMO_CASE["fixed_costs"],
            discount_percent=DEMO_CASE["discount_percent"],
            sales_uplift_percent=DEMO_CASE["sales_uplift_percent"],
        )

    return render_template(
        "business_case/index.html",
        case=DEMO_CASE,
        inputs=inputs,
        result=result,
        error=error,
    )
