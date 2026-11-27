"""Altair charts for a saved valuation: scenario value vs price and the forecast FCFF paths."""
import altair as alt
import pandas as pd
import streamlit as st

from . import memo_report as report


def ink():
    """Text/rule color matching the active Streamlit theme (Altair text marks default to black)."""
    try:
        dark = st.context.theme.type == 'dark'
    except Exception:
        dark = False
    return '#f0efec' if dark else '#0b0b0b'


def scenario_chart(valuation, text_color='#0b0b0b'):
    """Horizontal bars of value per share by case, with the dated price as a dashed rule."""
    rows = [r for r in report.scenario_rows(valuation) if r['value_per_share'] is not None]
    if not rows:
        return None
    currency = valuation.get('currency', '')
    frame = pd.DataFrame(rows)
    frame['label'] = [f"{currency} {r['value_per_share']:,.2f} ({report.pct(r['upside'])})" + (' · equity<0, floored' if r['floored_at_zero'] else '') for r in rows]
    order = [c for c in report.CASE_ORDER if c in set(frame['case'])] + sorted(set(frame['case']) - set(report.CASE_ORDER))
    color = alt.Color('case:N', scale=alt.Scale(domain=order, range=[report.CASE_COLORS.get(c, '#6250d6') for c in order]), legend=None)
    base = alt.Chart(frame).encode(y=alt.Y('case:N', sort=order, title=None))
    bars = base.mark_bar(cornerRadiusEnd=4, height=26).encode(
        x=alt.X('value_per_share:Q', title=f'Value per share ({currency})'), color=color,
        tooltip=[alt.Tooltip('case:N', title='Case'), alt.Tooltip('label:N', title='Value (vs price)'),
                 alt.Tooltip('discount_rate:Q', format='.1%', title='Discount rate'),
                 alt.Tooltip('first_positive_fcff_year:N', title='First positive FCFF')])
    text = base.mark_text(align='left', dx=6, color=text_color).encode(x='value_per_share:Q', text='label:N')
    layers = [bars, text]
    price = valuation.get('price')
    if price:
        rule = alt.Chart(pd.DataFrame([{'price': price, 'label': f'Price {currency} {price:,.2f}'}]))
        layers += [rule.mark_rule(strokeDash=[5, 4], strokeWidth=1.5, color=text_color).encode(x='price:Q', tooltip=['label:N']),
                   rule.mark_text(align='left', dx=4, dy=-8, baseline='bottom', color=text_color).encode(x='price:Q', y=alt.value(0), text='label:N')]
    return alt.layer(*layers).properties(height=60 + 42 * len(rows))


def fcff_chart(valuation, text_color='#0b0b0b'):
    rows = report.fcff_rows(valuation)
    if not rows:
        return None
    currency = valuation.get('currency', '')
    frame = pd.DataFrame(rows)
    frame['fcff_m'] = frame['fcff'] / 1e6
    order = [c for c in report.CASE_ORDER if c in set(frame['case'])] + sorted(set(frame['case']) - set(report.CASE_ORDER))
    color = alt.Color('case:N', scale=alt.Scale(domain=order, range=[report.CASE_COLORS.get(c, '#6250d6') for c in order]), title='Case')
    lines = alt.Chart(frame).mark_line(point=alt.OverlayMarkDef(size=40), strokeWidth=2).encode(
        x=alt.X('year:O', title=None), y=alt.Y('fcff_m:Q', title=f'FCFF ({currency} m)'), color=color,
        tooltip=[alt.Tooltip('case:N', title='Case'), alt.Tooltip('year:O', title='Year'), alt.Tooltip('fcff_m:Q', format=',.1f', title=f'FCFF ({currency} m)')])
    zero = alt.Chart(pd.DataFrame([{'y': 0}])).mark_rule(strokeWidth=1, opacity=0.6, color=text_color).encode(y='y:Q')
    return alt.layer(zero, lines).properties(height=300)


def render_charts(valuation, key):
    """Scenario value vs price and FCFF path, side by side when both exist."""
    left, right = st.columns(2)
    color = ink()
    chart = scenario_chart(valuation, color)
    with left:
        st.markdown('**Value per share vs. price**')
        if chart is None:
            st.caption('No scenario produced a numerical value per share.')
        else:
            st.altair_chart(chart, key='scen_' + key)
    path = fcff_chart(valuation, color)
    with right:
        st.markdown('**Forecast free cash flow to the firm**')
        if path is None:
            st.caption('No forecast path saved.')
        else:
            st.altair_chart(path, key='fcff_' + key)
