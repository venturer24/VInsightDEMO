"""Pure business calculations. This module intentionally has no DB dependency."""

from decimal import Decimal, ROUND_HALF_UP
from math import ceil, isfinite


def _money(value):
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def calculate_case(*, price, hpp, monthly_units, fixed_costs,
                   discount_percent, sales_uplift_percent):
    """Return baseline vs scenario metrics from explicit user assumptions."""
    values = {
        "price": price,
        "hpp": hpp,
        "monthly_units": monthly_units,
        "fixed_costs": fixed_costs,
        "discount_percent": discount_percent,
        "sales_uplift_percent": sales_uplift_percent,
    }
    if any(isinstance(v, bool) or not isinstance(v, (int, float, Decimal)) for v in values.values()):
        raise ValueError("Semua input harus berupa angka.")
    if any(not isfinite(float(v)) for v in values.values()):
        raise ValueError("Semua input harus berupa angka yang valid.")
    if price <= 0 or hpp < 0 or monthly_units < 0 or fixed_costs < 0:
        raise ValueError("Harga harus positif; biaya dan jumlah penjualan tidak boleh negatif.")
    if hpp >= price:
        raise ValueError("HPP harus lebih kecil daripada harga jual.")
    if not 0 <= discount_percent <= 80:
        raise ValueError("Diskon harus berada di antara 0% dan 80%.")
    if not 0 <= sales_uplift_percent <= 300:
        raise ValueError("Kenaikan penjualan harus berada di antara 0% dan 300%.")

    p = Decimal(str(price))
    c = Decimal(str(hpp))
    q = Decimal(str(monthly_units))
    fixed = Decimal(str(fixed_costs))
    discount = Decimal(str(discount_percent)) / Decimal("100")
    uplift = Decimal(str(sales_uplift_percent)) / Decimal("100")

    baseline_revenue = p * q
    baseline_variable_cost = c * q
    baseline_profit = baseline_revenue - baseline_variable_cost - fixed
    scenario_price = p * (Decimal("1") - discount)
    scenario_units = q * (Decimal("1") + uplift)
    scenario_revenue = scenario_price * scenario_units
    scenario_variable_cost = c * scenario_units
    scenario_profit = scenario_revenue - scenario_variable_cost - fixed
    contribution = scenario_price - c

    def margin(profit, revenue):
        return (profit / revenue * Decimal("100")) if revenue else Decimal("0")

    break_even_units = (
        ceil(fixed / contribution) if contribution > 0 else None
    )
    delta = scenario_profit - baseline_profit
    if delta > 0:
        verdict = "positive"
        insight = "Dengan asumsi kenaikan penjualan yang dimasukkan, skenario menghasilkan laba lebih tinggi."
    elif delta < 0:
        verdict = "negative"
        insight = "Dengan asumsi yang dimasukkan, diskon menekan laba dibanding kondisi awal."
    else:
        verdict = "neutral"
        insight = "Dengan asumsi yang dimasukkan, laba skenario sama dengan kondisi awal."

    return {
        "baseline": {
            "revenue": _money(baseline_revenue),
            "variable_cost": _money(baseline_variable_cost),
            "profit": _money(baseline_profit),
            "margin": float(margin(baseline_profit, baseline_revenue)),
            "units": float(q),
        },
        "scenario": {
            "unit_price": _money(scenario_price),
            "revenue": _money(scenario_revenue),
            "variable_cost": _money(scenario_variable_cost),
            "profit": _money(scenario_profit),
            "margin": float(margin(scenario_profit, scenario_revenue)),
            "units": float(scenario_units),
            "break_even_units": break_even_units,
        },
        "delta_profit": _money(delta),
        "delta_profit_percent": (
            float(delta / abs(baseline_profit) * Decimal("100"))
            if baseline_profit else None
        ),
        "verdict": verdict,
        "insight": insight,
        "assumptions": {
            "discount_percent": float(discount_percent),
            "sales_uplift_percent": float(sales_uplift_percent),
        },
    }
