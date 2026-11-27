"""Dated Yahoo market snapshots and transparent, editable enterprise DCFs.

Yahoo statements are vendor data.  The model deliberately keeps their dates,
units and assumptions beside every calculated result; it never asks an LLM to
invent a price, multiple or cash-flow forecast.
"""
from __future__ import annotations

from datetime import datetime, timezone
from math import isfinite
from statistics import median


SOURCE = "Yahoo Finance via yfinance (vendor data; verify against filings)"
METRICS = {
    "revenue": ("income", ("TotalRevenue",)),
    "operating_income": ("income", ("TotalOperatingIncomeAsReported", "OperatingIncome")),
    "net_income": ("income", ("NetIncomeCommonStockholders", "NetIncome")),
    "diluted_eps": ("income", ("DilutedEPS",)),
    "ebitda": ("income", ("EBITDA",)),
    "pretax_income": ("income", ("PretaxIncome",)),
    "tax_provision": ("income", ("TaxProvision",)),
    "depreciation_amortization": ("cashflow", ("DepreciationAndAmortization", "DepreciationAmortizationDepletion")),
    "operating_cash_flow": ("cashflow", ("OperatingCashFlow",)),
    "working_capital_cash_effect": ("cashflow", ("ChangeInWorkingCapital",)),
}


def number(value):
    try:
        result = float(value)
        return result if isfinite(result) else None
    except (TypeError, ValueError):
        return None


def statement_value(frame, period, names):
    if frame is None or period not in frame.columns:
        return None
    for name in names:
        if name in frame.index:
            value = number(frame.at[name, period])
            if value is not None:
                return value
    return None


def cash_capex(frame, period):
    """Include separately reported intangible purchases when provider capex omits them."""
    ppe = statement_value(frame, period, ("PurchaseOfPPE",))
    intangibles = statement_value(frame, period, ("PurchaseOfIntangibles",))
    provider = statement_value(frame, period, ("CapitalExpenditureReported", "CapitalExpenditure"))
    if ppe is not None:
        components = abs(ppe) + abs(intangibles or 0)
        # Some providers put intangibles inside reported capex; retain the
        # larger total only when the component reconciliation is clear.
        if provider is not None and abs(provider) > components * 1.01:
            return abs(provider), "Provider reported capital expenditure"
        return components, "Cash PPE purchases plus separate intangible purchases"
    if provider is not None:
        return abs(provider) + abs(intangibles or 0), "Provider capex plus separate intangible purchases"
    return None, "Capital expenditure unavailable"


def historical_rows(income, cashflow, balance):
    if income is None or cashflow is None or income.empty or cashflow.empty:
        return []
    periods = sorted(set(income.columns) & set(cashflow.columns), reverse=True)[:5]
    rows = []
    for period in periods:
        row = {"period_end": str(period)[:10]}
        for metric, (source, names) in METRICS.items():
            row[metric] = statement_value(income if source == "income" else cashflow, period, names)
        if row["revenue"] is None and row["operating_cash_flow"] is None:
            continue
        row["capex"], row["capex_basis"] = cash_capex(cashflow, period)
        ocf, capex = row["operating_cash_flow"], row["capex"]
        row["fcf_after_capex"] = ocf - capex if ocf is not None and capex is not None else None
        for metric, names in {
            "debt": ("TotalDebt",), "cash": ("CashCashEquivalentsAndShortTermInvestments", "CashAndCashEquivalents"),
            "minority_interest": ("MinorityInterest",), "preferred_equity": ("PreferredStockEquity",),
        }.items():
            row[metric] = statement_value(balance, period, names)
        tax, pretax = row["tax_provision"], row["pretax_income"]
        row["effective_tax_rate"] = max(0.0, min(0.4, tax / pretax)) if tax is not None and pretax and pretax > 0 else None
        required = (row["operating_income"], row["depreciation_amortization"], row["capex"], row["working_capital_cash_effect"], row["effective_tax_rate"])
        row["fcff"] = (row["operating_income"] * (1 - row["effective_tax_rate"]) + row["depreciation_amortization"] - row["capex"] + row["working_capital_cash_effect"]) if all(v is not None for v in required) else None
        rows.append(row)
    return rows


def _safe_call(fn, warnings, label):
    try:
        return fn()
    except Exception as exc:
        warnings.append(f"{label}: {str(exc)[:160]}")
        return None


def fetch_snapshot(ticker, factory=None):
    if factory is None:
        import yfinance as yf
        factory = yf.Ticker
    stock = factory(ticker)
    warnings = []
    info = _safe_call(stock.get_info, warnings, "Quote metadata") or {}
    if info.get("quoteType") != "EQUITY":
        raise ValueError("Yahoo did not identify an equity for " + ticker)
    from .quotes import MINOR_CURRENCIES, exchange_rate
    quote_currency = info.get("currency")
    financial_currency = info.get("financialCurrency")
    if not quote_currency or not financial_currency:
        raise ValueError("Quote or financial-statement currency is missing; valuation requires both")
    # Pence and other minor units: Yahoo quotes GBp/ZAc/ILA prices in hundredths.
    minor = 100 if quote_currency in MINOR_CURRENCIES else 1
    major_quote = MINOR_CURRENCIES.get(quote_currency, quote_currency)
    # Cross-listed or foreign-reporting issuers (PDD: USD quote, CNY statements; CXZ.AX: AUD quote, USD
    # statements) are valued in the reporting currency, using a dated FX close.
    fx_rate, fx_date, fx_pair = exchange_rate(major_quote, financial_currency, factory)
    currency = financial_currency
    daily = _safe_call(lambda: stock.history(period="5d", auto_adjust=False, timeout=15), warnings, "Recent price")
    if daily is None or daily.empty or "Close" not in daily or daily["Close"].dropna().empty:
        raise ValueError("No dated Yahoo closing price for " + ticker)
    closes = daily["Close"].dropna()
    quote_price = number(closes.iloc[-1])
    if quote_price is None or quote_price <= 0:
        raise ValueError("Invalid closing price for " + ticker)
    price = quote_price / minor * fx_rate
    price_date = str(closes.index[-1])[:10]
    income = _safe_call(lambda: stock.get_income_stmt(freq="yearly"), warnings, "Annual income statement")
    cashflow = _safe_call(lambda: stock.get_cashflow(freq="yearly"), warnings, "Annual cash-flow statement")
    balance = _safe_call(lambda: stock.get_balance_sheet(freq="yearly"), warnings, "Annual balance sheet")
    quarter_balance = _safe_call(lambda: stock.get_balance_sheet(freq="quarterly"), warnings, "Latest balance sheet")
    rows = historical_rows(income, cashflow, balance)
    if not rows:
        warnings.append("Annual income and cash-flow rows are unavailable")
    balance_date = None
    if quarter_balance is not None and not quarter_balance.empty:
        latest = max(quarter_balance.columns)
        balance_date = str(latest)[:10]
        debt = statement_value(quarter_balance, latest, ("TotalDebt",))
        current_borrowings = statement_value(quarter_balance, latest, ("CurrentDebt",))
        long_borrowings = statement_value(quarter_balance, latest, ("LongTermDebt",))
        borrowings = current_borrowings + long_borrowings if current_borrowings is not None and long_borrowings is not None else None
        lease_obligations = statement_value(quarter_balance, latest, ("CapitalLeaseObligations",))
        cash = statement_value(quarter_balance, latest, ("CashCashEquivalentsAndShortTermInvestments", "CashAndCashEquivalents"))
        minority = statement_value(quarter_balance, latest, ("MinorityInterest",))
        preferred = statement_value(quarter_balance, latest, ("PreferredStockEquity",))
    else:
        debt = cash = minority = preferred = borrowings = lease_obligations = None
    # Info is used only when the dated balance-sheet row is absent.
    debt = debt if debt is not None else number(info.get("totalDebt"))
    cash = cash if cash is not None else number(info.get("totalCash"))
    if minority is None and rows and rows[0].get("minority_interest") is not None:
        minority = rows[0]["minority_interest"]
        warnings.append("Minority interest uses the latest annual balance-sheet date, not the latest quarter")
    if preferred is None and rows and rows[0].get("preferred_equity") is not None:
        preferred = rows[0]["preferred_equity"]
        warnings.append("Preferred equity uses the latest annual balance-sheet date, not the latest quarter")
    shares = number(info.get("sharesOutstanding"))
    market_cap = number(info.get("marketCap"))
    if not shares or shares <= 0 or not market_cap or market_cap <= 0:
        raise ValueError("Shares outstanding or market capitalization unavailable")
    if fx_rate != 1 or minor != 1:
        # Yahoo's market cap is in the quote currency; restate it from the converted price.
        market_cap = price * shares
        warnings.append(f"Price and market cap converted from {quote_currency} to {financial_currency} at "
                        f"{fx_rate:.6g} ({fx_pair or 'minor unit'}, {fx_date or price_date})")
    if abs(price * shares / market_cap - 1) > 0.05:
        warnings.append("Last close × shares differs from Yahoo market capitalization by more than 5%")
    if debt is None or cash is None:
        warnings.append("Debt/cash bridge incomplete; EV and enterprise DCF unavailable")
    equity_bridge = (debt - cash + (minority or 0) + (preferred or 0)) if debt is not None and cash is not None else None
    history = _safe_call(lambda: stock.history(period="2y", interval="1mo", auto_adjust=False, timeout=15), warnings, "Price history")
    points = []
    if history is not None and not history.empty and "Close" in history:
        points = [{"date": str(day)[:10], "close": float(value) / minor * fx_rate} for day, value in history["Close"].dropna().items() if number(value) and value > 0]
    estimates = _safe_call(stock.get_earnings_estimate, warnings, "Analyst earnings estimates")
    consensus = []
    if estimates is not None and not estimates.empty:
        for period in ("0y", "+1y"):
            if period in estimates.index:
                estimate = estimates.loc[period]
                consensus.append({"period_label": period, "average_eps": number(estimate.get("avg")),
                                  "low_eps": number(estimate.get("low")), "high_eps": number(estimate.get("high")),
                                  "analysts": number(estimate.get("numberOfAnalysts")),
                                  "currency": estimate.get("currency") or currency})
    snapshot = {
        "ticker": ticker, "company": info.get("longName") or info.get("shortName") or ticker,
        "source": SOURCE, "source_url": "https://finance.yahoo.com/quote/" + ticker + "/",
        "retrieved_at": datetime.now(timezone.utc).isoformat(), "price_date": price_date,
        "price": price, "currency": currency, "financial_currency": financial_currency,
        "quote_price": quote_price, "quote_currency": quote_currency,
        "fx_rate": fx_rate, "fx_pair": fx_pair, "fx_date": fx_date,
        "shares_outstanding": shares, "market_cap": market_cap,
        "balance_date": balance_date, "debt": debt, "cash": cash,
        "borrowings": borrowings, "lease_obligations": lease_obligations,
        "minority_interest": minority, "preferred_equity": preferred,
        "equity_bridge": equity_bridge,
        "enterprise_value": market_cap + equity_bridge if equity_bridge is not None else None,
        "historical": rows, "price_history": points, "warnings": warnings,
        "vendor_market_ratios": {key:number(info.get(field)) for key,field in {
            "Trailing P/E (provider TTM)":"trailingPE", "Forward P/E (provider estimate)":"forwardPE",
            "Price / book":"priceToBook", "EV / EBITDA (provider TTM)":"enterpriseToEbitda",
        }.items()},
        "forward_eps": number(info.get("forwardEps")), "consensus": consensus,
        "basis": "Annual statements; latest available balance sheet; unadjusted daily-bar prices (current session may be incomplete)",
    }
    snapshot["ratios"] = ratios(snapshot)
    snapshot["dcf"] = dcf_cases(snapshot)
    snapshot["reverse_dcf"] = reverse_dcf(snapshot)
    return snapshot


def ratio(numerator, denominator):
    return numerator / denominator if numerator is not None and denominator is not None and denominator > 0 else None


def ratios(snapshot):
    latest = snapshot["historical"][0] if snapshot["historical"] else {}
    equity, ev = snapshot["market_cap"], snapshot["enterprise_value"]
    return {
        "P / annual earnings": ratio(equity, latest.get("net_income")),
        "P / annual FCF": ratio(equity, latest.get("fcf_after_capex")),
        "P / annual sales": ratio(equity, latest.get("revenue")),
        "EV / annual sales": ratio(ev, latest.get("revenue")),
        "EV / annual EBITDA": ratio(ev, latest.get("ebitda")),
        "EV / annual EBIT": ratio(ev, latest.get("operating_income")),
        "Annual FCF yield": ratio(latest.get("fcf_after_capex"), equity),
    }


def _median_ratio(rows, numerator, denominator):
    values = [row[numerator] / row[denominator] for row in rows[:3]
              if row.get(numerator) is not None and row.get(denominator) and row[denominator] > 0]
    return median(values) if len(values) >= 2 else None


# Approximate long-dated government bond yields by reporting currency (late 2026).
# Discount rate = risk-free + EQUITY_RISK_PREMIUM. Edit here when rates move.
RISK_FREE = {"USD": 0.043, "CAD": 0.034, "EUR": 0.027, "GBP": 0.045, "CHF": 0.008,
             "JPY": 0.015, "SEK": 0.025, "DKK": 0.025, "NOK": 0.039, "AUD": 0.043, "HKD": 0.040}
DEFAULT_RISK_FREE = 0.045
EQUITY_RISK_PREMIUM = 0.045   # roughly the market-implied premium in recent years
DEBT_SPREAD = 0.015           # pre-tax cost of debt = risk-free + spread
MIN_DISCOUNT = 0.065          # Base-case floor, e.g. for near-zero-rate currencies (JPY, CHF)
MIN_SPREAD = 0.04             # discount rate minus terminal growth, at least
FORECAST_YEARS = 10          # explicit forecast; growth fades to terminal over years 6-10
FADE_START = 5


def revenue_cagr(rows, max_years=4):
    """Revenue CAGR over up to `max_years` reported years (rows are newest first)."""
    revenues = [row.get("revenue") for row in rows[:max_years + 1]]
    revenues = [r for r in revenues if r is not None and r > 0]
    if len(revenues) < 3:
        return None
    span = len(revenues) - 1
    return (revenues[0] / revenues[-1]) ** (1 / span) - 1


def incremental_wc_ratio(rows):
    """Median working-capital cash effect per dollar of revenue *growth*.

    Working capital is absorbed as a business grows, so it scales with the
    change in revenue, not with total revenue. Negative = cash absorbed.
    """
    values = []
    for newer, older in zip(rows[:4], rows[1:5]):
        wc, now, before = newer.get("working_capital_cash_effect"), newer.get("revenue"), older.get("revenue")
        if wc is None or not now or not before or now - before <= 0.02 * before:
            continue  # flat or shrinking years say little about growth needs
        values.append(wc / (now - before))
    if len(values) < 2:
        return -0.10
    return max(-0.45, min(0.30, median(values)))


def risk_free_for(currency):
    return RISK_FREE.get((currency or "").upper(), DEFAULT_RISK_FREE)


def wacc_for(snapshot):
    """Market-weighted WACC: FCFF belongs to debt and equity holders, so it is
    discounted at their blended, after-tax required return."""
    rows = snapshot.get("historical") or []
    rf = risk_free_for(snapshot.get("financial_currency") or snapshot.get("currency"))
    cost_equity = rf + EQUITY_RISK_PREMIUM
    equity, debt = snapshot.get("market_cap") or 0, snapshot.get("debt") or 0
    tax = (rows[0].get("effective_tax_rate") if rows else None) or 0.21
    tax = min(max(tax, 0.0), 0.35)
    if equity <= 0:
        return cost_equity
    weight_debt = min(debt / (debt + equity), 0.6)
    return (1 - weight_debt) * cost_equity + weight_debt * (rf + DEBT_SPREAD) * (1 - tax)


def default_cases(snapshot):
    """Company-anchored starting scenarios (still not forecasts).

    Base growth is the company's own recent revenue CAGR (capped), margins start
    from the latest reported level, working capital scales with revenue growth,
    the discount rate follows the reporting currency, and growth fades to the
    terminal rate over a 10-year horizon. Bear and Bull move each lever a
    plausible step either way.
    """
    rows = snapshot.get("historical") or []
    latest = rows[0] if rows else {}
    margin = ratio(latest.get("operating_income"), latest.get("revenue"))
    capex = _median_ratio(rows, "capex", "revenue")
    if margin is None or capex is None:
        return {}
    history_growth = revenue_cagr(rows)
    base_growth = max(-0.05, min(0.12, history_growth if history_growth is not None else 0.03))
    wc = incremental_wc_ratio(rows)
    discount = wacc_for(snapshot)
    # Long-run growth can't sensibly exceed the currency's nominal rate for ever.
    rf = risk_free_for(snapshot.get("financial_currency") or snapshot.get("currency"))
    terminal = {"Bear": min(0.015, rf - 0.005), "Base": min(0.025, rf), "Bull": min(0.03, rf + 0.005)}
    common = {"wc_incremental_ratio": wc, "years": FORECAST_YEARS, "history_revenue_cagr": history_growth}
    discounts = {"Bear": discount + 0.01, "Base": discount, "Bull": discount - 0.0075}

    def guarded(name):
        # Guardrails: no case discounts below MIN_DISCOUNT, and the discount rate stays at
        # least MIN_SPREAD above terminal growth, so the terminal value can't explode.
        rate = max(MIN_DISCOUNT + {"Bear": 0.01, "Base": 0.0, "Bull": -0.0075}[name], discounts[name])
        growth = max(0.0, min(terminal[name], rate - MIN_SPREAD))
        return {"discount_rate": rate, "terminal_growth": growth}

    return {
        "Bear": {**common, "revenue_growth": max(-0.03, min(base_growth - 0.04, base_growth * 0.5)),
                 "target_ebit_margin": max(-0.10, margin - 0.02), "capex_ratio": capex + 0.005,
                 "wc_incremental_ratio": wc * 1.25 if wc < 0 else wc, **guarded("Bear")},
        "Base": {**common, "revenue_growth": base_growth, "target_ebit_margin": margin,
                 "capex_ratio": capex, **guarded("Base")},
        "Bull": {**common, "revenue_growth": min(0.18, base_growth + 0.03),
                 "target_ebit_margin": margin + 0.02, "capex_ratio": capex, **guarded("Bull")},
    }


def implied_growth(snapshot):
    """Revenue growth (years 1-5, then the usual fade) that makes the Base case equal today's price."""
    base = default_cases(snapshot).get("Base")
    price = snapshot.get("price")
    if not base or not price:
        return None
    def value(g):
        return dcf_cases(snapshot, {"Implied": {**base, "revenue_growth": g}})[0].get("value_per_share")
    low, high = -0.10, 0.40
    v_low, v_high = value(low), value(high)
    if v_low is None or v_high is None or not (v_low <= price <= v_high):
        return None
    for _ in range(50):
        mid = (low + high) / 2
        v = value(mid)
        if v is None or v < price:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def forward_multiples(snapshot, forecast, year=3):
    """P/E and EV/FCFF on the case's year-`year` forecast, at today's price and EV.

    Forward EPS scales the latest reported EPS by NOPAT growth, which keeps the
    interest and minority-interest share of profit at today's level.
    """
    rows = snapshot.get("historical") or []
    latest = rows[0] if rows else {}
    if len(forecast) < year:
        return None
    target = forecast[year - 1]
    price, ev = snapshot.get("price"), snapshot.get("enterprise_value")
    eps_now = latest.get("diluted_eps")
    if eps_now is None and latest.get("net_income") is not None and snapshot.get("shares_outstanding"):
        eps_now = latest["net_income"] / snapshot["shares_outstanding"]
    tax = latest.get("effective_tax_rate") or 0.21
    nopat_now = (latest.get("operating_income") or 0) * (1 - tax)
    eps = eps_now * target["nopat"] / nopat_now if eps_now and eps_now > 0 and nopat_now > 0 and target["nopat"] > 0 else None
    fcff = target["fcff"]
    return {"year": year, "eps": eps,
            "pe": price / eps if price and eps else None,
            "fcff": fcff,
            "ev_fcf": ev / fcff if ev and fcff and fcff > 0 else None}


def current_multiples(snapshot):
    rows = snapshot.get("historical") or []
    latest = rows[0] if rows else {}
    price, ev = snapshot.get("price"), snapshot.get("enterprise_value")
    eps = latest.get("diluted_eps")
    fcff = latest.get("fcff") or latest.get("fcf_after_capex")
    return {"pe": price / eps if price and eps and eps > 0 else None,
            "ev_fcf": ev / fcff if ev and fcff and fcff > 0 else None}


def dcf_cases(snapshot, assumptions=None):
    """Five-year revenue/EBIT/FCFF enterprise DCF with a dated equity bridge."""
    assumptions = assumptions if assumptions is not None else default_cases(snapshot)
    rows = snapshot.get("historical") or []
    latest = rows[0] if rows else {}
    reported_revenue = latest.get("revenue")
    reported_margin = ratio(latest.get("operating_income"), reported_revenue)
    reported_da_ratio = _median_ratio(rows, "depreciation_amortization", "revenue")
    tax_rates = [row["effective_tax_rate"] for row in rows[:3] if row.get("effective_tax_rate") is not None]
    reported_tax_rate = median(tax_rates) if len(tax_rates) >= 2 else None
    bridge = snapshot.get("equity_bridge")
    shares = snapshot.get("shares_outstanding")
    results = []
    for name, case in assumptions.items():
        revenue = number(case.get("starting_revenue")) if case.get("starting_revenue") is not None else reported_revenue
        starting_margin = number(case.get("starting_ebit_margin")) if case.get("starting_ebit_margin") is not None else reported_margin
        da_ratio = number(case.get("depreciation_ratio")) if case.get("depreciation_ratio") is not None else reported_da_ratio
        tax_rate = number(case.get("tax_rate")) if case.get("tax_rate") is not None else reported_tax_rate
        growth = number(case.get("revenue_growth")); discount = number(case.get("discount_rate")); terminal = number(case.get("terminal_growth"))
        target_margin = number(case.get("target_ebit_margin")); capex_ratio = number(case.get("capex_ratio"))
        # Working capital: per dollar of revenue growth (current) or, for older saved
        # scenarios, a share of total revenue (legacy `wc_cash_ratio`).
        wc_incremental = number(case.get("wc_incremental_ratio")) if case.get("wc_incremental_ratio") is not None else None
        wc_ratio = number(case.get("wc_cash_ratio")) if case.get("wc_cash_ratio") is not None else (0.0 if wc_incremental is not None else None)
        years = int(case.get("years") or 5)
        result = {"case": name, "revenue_growth": growth, "target_ebit_margin": target_margin,
                  "capex_ratio": capex_ratio, "wc_cash_ratio": wc_ratio, "wc_incremental_ratio": wc_incremental,
                  "years": years, "history_revenue_cagr": case.get("history_revenue_cagr"),
                  "discount_rate": discount, "terminal_growth": terminal,
                  "starting_revenue": revenue, "starting_ebit_margin": starting_margin,
                  "depreciation_ratio": da_ratio, "tax_rate": tax_rate,
                  "forecast": [], "terminal_value": None, "enterprise_value": None, "equity_value": None,
                  "value_per_share": None, "upside": None, "status": "unavailable"}
        if (not revenue or revenue <= 0 or starting_margin is None or da_ratio is None or tax_rate is None
            or bridge is None or not shares or not discount or terminal is None or growth is None
            or target_margin is None or capex_ratio is None or wc_ratio is None or capex_ratio < 0
            or discount <= terminal or growth <= -1 or not 0 <= tax_rate <= 1 or da_ratio < 0):
            result["reason"] = "Requires revenue, EBIT, D&A, tax, capex, working capital, debt/cash, shares and discount rate above terminal growth"
            results.append(result); continue
        pv = 0.0; sales = revenue
        ramp = min(5, years)
        for year in range(1, years + 1):
            # Explicit growth for the first five years, then a linear fade to terminal growth.
            if year <= FADE_START or years <= FADE_START:
                year_growth = growth
            else:
                year_growth = growth + (terminal - growth) * (year - FADE_START) / (years - FADE_START)
            previous = sales
            sales *= 1 + year_growth
            margin = starting_margin + (target_margin - starting_margin) * min(year, ramp) / ramp
            ebit = sales * margin
            # Do not assume an immediate cash tax refund on operating losses.
            nopat = ebit - max(ebit, 0) * tax_rate
            depreciation = sales * da_ratio
            capex = sales * capex_ratio
            working_capital = (sales - previous) * wc_incremental if wc_incremental is not None else sales * wc_ratio
            cash_flow = nopat + depreciation - capex + working_capital
            discounted = cash_flow / (1 + discount) ** year
            result["forecast"].append({"year": year, "revenue": sales, "ebit": ebit, "nopat": nopat,
                                       "depreciation_amortization": depreciation, "capex": capex,
                                       "working_capital_cash_effect": working_capital,
                                       "fcff": cash_flow, "present_value": discounted})
            pv += discounted
        result["forward"] = forward_multiples(snapshot, result["forecast"])
        if cash_flow <= 0:
            result["reason"] = f"Year-{years} FCFF is nonpositive; no conventional growing perpetuity calculated"
            results.append(result); continue
        terminal_value = cash_flow * (1 + terminal) / (discount - terminal)
        ev = pv + terminal_value / (1 + discount) ** years
        raw_equity = ev - bridge
        equity = max(0.0, raw_equity)
        result.update(terminal_value=terminal_value, enterprise_value=ev, equity_value=equity,
                      raw_equity_value=raw_equity, equity_floor_applied=raw_equity < 0,
                      value_per_share=equity / shares, upside=equity / snapshot["market_cap"] - 1,
                      status="illustrative", terminal_share=(terminal_value / (1 + discount) ** years) / ev)
        results.append(result)
    return results


def reverse_dcf(snapshot):
    """Solve for the year-five EBIT margin that equates base-case EV to price."""
    cases = default_cases(snapshot)
    if not cases or snapshot.get("market_cap") is None:
        return {"status": "unavailable", "reason": "Base operating inputs or price unavailable"}
    base = cases["Base"].copy()
    def equity_at(margin):
        scenario = {**base, "target_ebit_margin": margin}
        result = dcf_cases(snapshot, {"Price-implied": scenario})[0]
        return result["equity_value"]
    valid=[(margin/100,equity_at(margin/100)) for margin in range(-20,81)]
    valid=[(margin,value) for margin,value in valid if value is not None]
    if not valid:
        return {"status": "unavailable", "reason": "No positive terminal FCFF within the search range"}
    low, low_value=valid[0]
    high, high_value=valid[-1]
    price = snapshot["market_cap"]
    if not low_value <= price <= high_value:
        return {"status": "outside_range", "reason": "Price is outside the model's −20% to 80% year-five EBIT-margin search range",
                "assumptions": base}
    for _ in range(55):
        middle = (low + high) / 2
        value = equity_at(middle)
        if value is None or value < price:low = middle
        else:high = middle
    return {"status": "illustrative", "required_target_ebit_margin": (low + high) / 2,
            "current_ebit_margin": ratio(snapshot["historical"][0].get("operating_income"),snapshot["historical"][0].get("revenue")),
            "assumptions": base,
            "method": "Holds base revenue growth, capex, working capital, D&A, tax, WACC and terminal growth fixed; solves only year-five EBIT margin"}


def dcf_sensitivity(snapshot, case_name="Base", case=None):
    """Per-share value around one illustrative case, varying only WACC and terminal growth."""
    base = case if case is not None else default_cases(snapshot).get(case_name)
    if not base:
        return []
    rows = []
    for discount_offset in (-0.02, -0.01, 0.0, 0.01, 0.02):
        discount = base["discount_rate"] + discount_offset
        row = {"discount_rate": discount, "values": []}
        for growth_offset in (-0.01, -0.005, 0.0, 0.005, 0.01):
            growth = base["terminal_growth"] + growth_offset
            case = {**base, "discount_rate": discount, "terminal_growth": growth}
            value = dcf_cases(snapshot, {case_name: case})[0]["value_per_share"]
            row["values"].append({"terminal_growth": growth, "value_per_share": value})
        rows.append(row)
    return rows
