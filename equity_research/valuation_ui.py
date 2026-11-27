"""Readable, dated valuation tables and charts for a saved investment memo."""
import pandas as pd
import streamlit as st

from . import valuation


def compact(value, currency, decimals=1):
    if value is None:
        return "—"
    magnitude = abs(value)
    scale, suffix = (1e12, "tn") if magnitude >= 1e12 else ((1e9, "bn") if magnitude >= 1e9 else ((1e6, "m") if magnitude >= 1e6 else (1, "")))
    return f"{currency} {value / scale:,.{decimals}f}{suffix}"


def render(snapshot, ticker):
    if not snapshot:
        st.warning("No dated market and financial snapshot is saved for this thesis.")
        return
    if snapshot.get('operating_dcf'):
        if snapshot.get('research_profile')=='agentic-v3' and snapshot['operating_dcf'].get('schema_version',2)<3:
            st.info('This saved memo uses the earlier five-period model. Run research again to apply the ten-period forward cash-generation model.')
        import re
        from .investment_memo import operating_model_markdown
        st.markdown(re.sub(r'(?<!\\)\$',r'\\$',operating_model_markdown(snapshot)))
        if snapshot.get('research_profile')=='agentic-v3':
            from .memo_viewer_ui import render_charts
            render_charts(snapshot,'valuation_'+ticker)
        return
    currency = snapshot["currency"]
    st.subheader("Market and valuation")
    st.caption(f"{snapshot['source']} · latest daily-bar price {snapshot['price_date']} · latest balance sheet {snapshot.get('balance_date') or 'date unavailable'} · retrieved {snapshot['retrieved_at'][:10]}. A current trading session may be incomplete. Financial statement figures below need filing reconciliation.")
    with st.container(horizontal=True):
        st.metric("Latest daily-bar price", compact(snapshot["price"], currency, 2), border=True)
        st.metric("Market capitalization", compact(snapshot["market_cap"], currency), border=True)
        st.metric("Simplified enterprise value", compact(snapshot.get("enterprise_value"), currency), border=True)
    if snapshot.get("warnings"):
        st.warning("; ".join(snapshot["warnings"][:4]))
    st.caption("Simplified equity bridge from the latest available balance sheet. Total debt can include finance leases; the borrowing and lease rows show the provider's available split.")
    st.dataframe([
        {"Component":"Borrowings", "Amount":compact(snapshot.get("borrowings"),currency)},
        {"Component":"Lease obligations", "Amount":compact(snapshot.get("lease_obligations"),currency)},
        {"Component":"Total debt used", "Amount":compact(snapshot.get("debt"),currency)},
        {"Component":"Cash used", "Amount":compact(snapshot.get("cash"),currency)},
        {"Component":"Minority interest used", "Amount":compact(snapshot.get("minority_interest"),currency)},
        {"Component":"Preferred equity used", "Amount":compact(snapshot.get("preferred_equity"),currency)},
    ],hide_index=True,alt=f"Debt, finance lease, cash and minority equity inputs for {ticker}")

    history = snapshot.get("price_history") or []
    if history:
        chart = pd.DataFrame(history)
        chart["date"] = pd.to_datetime(chart["date"])
        st.line_chart(chart, x="date", y="close", y_label=f"Closing price ({currency})", alt=f"Two-year monthly closing-price history for {ticker}")

    rows = snapshot.get("historical") or []
    if rows:
        scale = 1e9 if currency == "JPY" else 1e6
        unit = "¥bn" if currency == "JPY" else "$m" if currency == "USD" else f"{currency} millions"
        columns = [
            ("period_end", "Fiscal year end"), ("revenue", "Revenue"),
            ("operating_income", "EBIT"), ("ebitda", "EBITDA"),
            ("operating_cash_flow", "Operating cash flow"), ("capex", "Cash capex"),
            ("fcf_after_capex", "Cash flow after capex"), ("fcff", "Modeled FCFF"),
        ]
        display = []
        for row in rows:
            item = {label: (row[key] / scale if row.get(key) is not None and key != "period_end" else row.get(key)) for key, label in columns}
            display.append(item)
        st.caption(f"Annual financial history · {unit}. Cash flow after capex = reported operating cash flow less cash PPE and separate intangible purchases where available. Modeled FCFF = EBIT × (1 − effective tax rate) + D&A − capex + reported working-capital cash effect.")
        st.dataframe(pd.DataFrame(display).round(2), hide_index=True, alt=f"Annual revenue, earnings and cash-flow history for {ticker} in {unit}")
        chart = pd.DataFrame(reversed(display))
        st.line_chart(chart, x="Fiscal year end", y=["Revenue", "EBIT", "Cash flow after capex"], y_label=unit, alt=f"Annual revenue, EBIT and cash flow after capex for {ticker}")

    ratio_rows = []
    for name, value in snapshot.get("ratios", {}).items():
        label = f"{value * 100:.1f}%" if name.endswith("yield") and value is not None else (f"{value:.1f}×" if value is not None else "Unavailable")
        ratio_rows.append({"Measure": name, "Value": label, "Denominator": "Latest available annual statement"})
    st.caption("Price-based ratios use the dated market capitalization above. EV uses market cap plus latest vendor debt, minority/preferred equity where reported, less cash. Current price and latest annual denominator are different dates.")
    st.dataframe(ratio_rows, hide_index=True, alt=f"Current price-to-earnings, cash-flow, sales and enterprise-value ratios for {ticker}")
    vendor_ratios=[{"Provider measure":name,"Value":f"{value:.1f}×" if value is not None else "Unavailable"}
                   for name,value in snapshot.get("vendor_market_ratios",{}).items()]
    if vendor_ratios:
        st.caption("Yahoo's trailing and forward multiples use provider-defined denominators and may differ from the annual-statement ratios above. Forward figures are estimates, not reported results.")
        st.dataframe(vendor_ratios,hide_index=True,alt=f"Yahoo trailing and forward valuation ratios for {ticker}")
    if snapshot.get("consensus"):
        consensus=[]
        for row in snapshot["consensus"]:
            consensus.append({"Provider period":row["period_label"],"Average EPS":row["average_eps"],
                "Low EPS":row["low_eps"],"High EPS":row["high_eps"],"Analysts":row["analysts"],
                "Currency":row["currency"]})
        st.caption("Yahoo analyst EPS estimates: 0y is the provider's current-year bucket and +1y the following-year bucket; fiscal year labels and accounting adjustments require verification.")
        st.dataframe(consensus,hide_index=True,alt=f"Analyst current-year and next-year earnings estimate ranges for {ticker}")

    reverse=snapshot.get("reverse_dcf") or {}
    if reverse.get("status")=="illustrative":
        st.metric("Year-five EBIT margin implied by price under base assumptions",
                  f"{reverse['required_target_ebit_margin']:.1%}",
                  border=True)
        st.caption(f"Latest annual EBIT margin: {reverse['current_ebit_margin']:.1%}. This reverse DCF solves only the margin; it holds the example base revenue growth, capex, working-capital, tax, D&A, WACC and terminal growth fixed. It is a sensitivity, not a forecast of what investors actually expect.")
    elif reverse.get("status")=="outside_range":
        st.caption("Reverse DCF: with the example base revenue growth and cash-cost assumptions held fixed, the current price lies outside the tested year-five EBIT-margin range. Growth, capital intensity or discount assumptions must also change; this is not a statement about actual market expectations.")

    st.markdown("**Enterprise discounted cash flow**")
    st.caption("Archived five-year illustrative DCF. These saved scenario assumptions are shown for review. Run autonomous research to produce source-based assumptions and a new memo.")
    current = valuation.default_cases(snapshot)
    cases = snapshot.get("dcf") or valuation.dcf_cases(snapshot, current)
    if not cases:
        st.warning("No numerical scenarios are saved for this archived snapshot. Run autonomous research to generate them.")
        return
    scenario_rows = []
    for case in cases:
        scenario_rows.append({
            "Case": case["case"], "Revenue growth": f"{case['revenue_growth']:.1%}",
            "Year-five EBIT margin": f"{case['target_ebit_margin']:.1%}",
            "Capex / sales": f"{case['capex_ratio']:.1%}",
            "Working-capital cash effect / sales": f"{case['wc_cash_ratio']:.1%}",
            "Discount rate": f"{case['discount_rate']:.1%}", "Terminal growth": f"{case['terminal_growth']:.1%}",
            "Enterprise value": compact(case["enterprise_value"], currency),
            "Equity value": compact(case["equity_value"], currency),
            "Value per share": compact(case["value_per_share"], currency, 2),
            "Versus price": f"{case['upside']:+.1%}" if case["upside"] is not None else "Unavailable",
            "Terminal share of EV": f"{case['terminal_share']:.0%}" if case.get("terminal_share") is not None else "—",
        })
    st.dataframe(scenario_rows, hide_index=True, alt=f"Illustrative bear, base and bull enterprise DCF cases for {ticker}")
    values = [{"Case": c["case"], "Value per share": c["value_per_share"]} for c in cases if c["value_per_share"] is not None]
    if values:
        st.bar_chart(values, x="Case", y="Value per share", y_label=f"{currency} per share", alt=f"Illustrative DCF value per share by scenario for {ticker}")
    sensitivity = valuation.dcf_sensitivity(snapshot, case=current.get("Base"))
    if sensitivity:
        st.markdown("**Base-case discount rate and terminal growth sensitivity**")
        st.caption("Only WACC and terminal growth vary; all other archived base-case assumptions stay fixed. Values are illustrative per-share outputs.")
        headings = [f"{cell['terminal_growth']:.1%}" for cell in sensitivity[0]["values"]]
        sensitivity_rows = []
        for row in sensitivity:
            sensitivity_rows.append({"WACC": f"{row['discount_rate']:.1%}", **{
                heading: compact(cell["value_per_share"], currency, 2)
                for heading, cell in zip(headings, row["values"])
            }})
        st.dataframe(sensitivity_rows, hide_index=True, alt=f"DCF value per share for {ticker} across discount rates and terminal growth rates")
    for case in cases:
        if case["forecast"]:
            with st.expander(case["case"]+" annual forecast"):
                forecast=[]
                for year in case["forecast"]:
                    forecast.append({"Year": year["year"], "Revenue": compact(year["revenue"],currency),
                        "EBIT": compact(year["ebit"],currency), "NOPAT": compact(year["nopat"],currency),
                        "D&A": compact(year["depreciation_amortization"],currency),
                        "Capex": compact(year["capex"],currency),
                        "Working-capital cash effect": compact(year["working_capital_cash_effect"],currency),
                        "FCFF": compact(year["fcff"],currency)})
                st.dataframe(forecast,hide_index=True,alt=f"Five-year {case['case'].lower()} operating cash-flow forecast for {ticker}")
    st.caption("Enterprise DCF equity bridge: modeled enterprise value − latest debt + cash − minority/preferred equity where available, divided by current shares. This simplified bridge may omit lease, pension, investment-asset and other claims. It is a sensitivity, not a price target or investment recommendation.")
