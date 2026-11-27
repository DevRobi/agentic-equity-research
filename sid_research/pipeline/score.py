"""Stage 7a (pass 1 score), 7b (deep research queue) and 7c (short-seller pass).

The model picks assumptions; Python does the math. Every evidence quote must appear verbatim in the
fact pack, or it is dropped and confidence is capped.
"""
import json

from .. import llm
from . import factpack, store

YEARS = 5
SCORE_KEYS = ('business_quality', 'improvement_evidence', 'cheapness', 'balance_sheet', 'governance', 'information_quality')
CASE = {'type': 'object', 'additionalProperties': False,
        'required': ['revenue_cagr', 'fcf_margin', 'exit_ev_to_fcf', 'probability', 'story'],
        'properties': {'revenue_cagr': {'type': 'number'}, 'fcf_margin': {'type': 'number'},
                       'exit_ev_to_fcf': {'type': 'number'}, 'probability': {'type': 'number'},
                       'story': {'type': 'string'}}}
QUOTE = {'type': 'object', 'additionalProperties': False, 'required': ['claim', 'quote'],
         'properties': {'claim': {'type': 'string'}, 'quote': {'type': 'string'}}}
SCHEMA = {'type': 'object', 'additionalProperties': False,
          'required': ['lane', 'scores', 'variant_view', 'thesis', 'key_debates', 'what_must_go_right', 'red_flags',
                       'key_risks', 'catalysts', 'kill_criteria', 'evidence', 'cases', 'discount_rate', 'confidence'],
          'properties': {
              'lane': {'type': 'string', 'enum': ['improvement', 'cheap', 'both', 'neither']},
              'scores': {'type': 'object', 'additionalProperties': False, 'required': list(SCORE_KEYS),
                         'properties': {k: {'type': 'integer'} for k in SCORE_KEYS}},
              'variant_view': {'type': 'string'}, 'thesis': {'type': 'string'}, 'what_must_go_right': {'type': 'string'},
              'key_debates': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False,
                              'required': ['question', 'bull', 'bear', 'settles_it'],
                              'properties': {'question': {'type': 'string'}, 'bull': {'type': 'string'},
                                             'bear': {'type': 'string'}, 'settles_it': {'type': 'string'}}}},
              'catalysts': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False,
                            'required': ['event', 'expected'], 'properties': {'event': {'type': 'string'},
                                                                              'expected': {'type': 'string'}}}},
              'kill_criteria': {'type': 'array', 'items': {'type': 'string'}},
              'red_flags': {'type': 'array', 'items': {'type': 'string'}},
              'key_risks': {'type': 'array', 'items': {'type': 'string'}},
              'evidence': {'type': 'array', 'items': QUOTE},
              'cases': {'type': 'object', 'additionalProperties': False, 'required': ['bear', 'base', 'bull'],
                        'properties': {'bear': CASE, 'base': CASE, 'bull': CASE}},
              'discount_rate': {'type': 'number'}, 'confidence': {'type': 'number'}}}

SYSTEM = f"""You are a senior buy-side analyst writing the first-pass view on a company from a fact pack built
from its filings (five fiscal years, eight quarters, latest balance sheet, prices, documents and excerpts).
Write as well as the best Value Investors Club ideas: specific, numerate, skeptical, and only from the evidence.
You look for (a) material business improvement before it is obvious in earnings and (b) extreme cheapness with a
credible way for value to be realized.

variant_view: two or three sentences: what today's price implies, what the evidence says instead, and why the
market could be wrong (or why it is right).
thesis: 250-400 words in plain paragraphs. Build the numbers from drivers: segment or program revenue as units x
price where the pack allows, incremental margin from reported periods (change in operating profit / change in
revenue between named periods), fixed-cost base and breakeven revenue, cash conversion, balance sheet and
dilution. Use the latest quarters and trailing twelve months, not stale years. Every number carries its unit,
currency and period. Write currency as "USD 12.3m" or "12.3m USD", never with a dollar sign.
key_debates: the two to four questions that decide the outcome, each with the bull reading, the bear reading and
the observable fact that would settle it.
catalysts: dated events (filings, contract decisions, regulatory dates, product launches) with the expected timing.
kill_criteria: observable facts that would make the thesis wrong.
Score each of {', '.join(SCORE_KEYS)} from 0 (very poor) to 5 (excellent). cheapness is price versus normalized
cash generation. information_quality is how well the pack supports a judgment.

Valuation: bear, base and bull over {YEARS} years: revenue_cagr (decimal, e.g. 0.08), fcf_margin in year {YEARS}
(decimal of revenue), exit_ev_to_fcf multiple, probability, and a story of one or two sentences naming the drivers.
The three probabilities MUST sum to exactly 1.00 (for example 0.25 / 0.50 / 0.25). Base revenue is the latest
fiscal year; code computes per-share values. Calibrate margins and multiples to the reported history and to what
comparable businesses earn and trade at; justify departures in the story. discount_rate: decimal, usually
0.09-0.14, higher for small, illiquid, levered or uncertain companies.

evidence: 4-8 items; each quote must be copied character for character from the fact pack (a table row, a line
or an excerpt sentence) and support its claim. red_flags: concrete items such as customer concentration, going
concern, dilution, related-party dealings, restatements, weak cash conversion. confidence: 0-1, how well the
fact pack supports your view. Never invent numbers or facts."""

SHORT_SCHEMA = {'type': 'object', 'additionalProperties': False,
                'required': ['verdict', 'bear_thesis', 'issues', 'permanent_loss_probability'],
                'properties': {'verdict': {'type': 'string', 'enum': ['ok', 'downgrade', 'veto']},
                               'bear_thesis': {'type': 'string'},
                               'issues': {'type': 'array', 'items': QUOTE},
                               'permanent_loss_probability': {'type': 'number'}}}
SHORT_SYSTEM = """You are a short seller reviewing a long idea. Find the strongest reasons it loses money: accounting
quality, cash conversion, customer or supplier dependence, dilution, governance, competition, cyclicality, a
value trap with no catalyst, or numbers in the bull case the history does not support. Each issue must quote the
fact pack verbatim. verdict: veto (do not spend time on this), downgrade (real problems, still worth a look) or
ok. permanent_loss_probability: 0-1. Be concrete; do not repeat generic risks."""


def _norm(text):
    return ' '.join(str(text).replace('**', '').split())


def verified(items, pack):
    haystack = _norm(pack)
    good, bad = [], []
    for item in items or []:
        quote = _norm(item.get('quote', ''))
        (good if len(quote) >= 12 and quote in haystack else bad).append(item)
    return good, bad


def clamp(value, low, high):
    return max(low, min(high, float(value)))


def value_cases(cases, meta, discount_rate):
    """Per-share value today for each case, in the reporting currency. Transparent and reproducible:
    revenue grows at the case CAGR, FCF = revenue x margin, cumulative FCF is retained or returned, exit at
    EV/FCF in year 5, plus today's net cash, divided by today's shares, discounted at the discount rate."""
    periods, rows, market = meta['periods'], meta['rows'], meta.get('market') or {}
    if not periods or not market:
        return None
    latest = rows[periods[-1]]
    revenue, shares = latest.get('revenue'), market.get('shares_outstanding')
    if not revenue or revenue <= 0 or not shares:
        return None
    rate = clamp(discount_rate, 0.06, 0.25)
    net_cash = market.get('net_cash') or 0
    out, total_p = {}, sum(clamp(c.get('probability', 0), 0, 1) for c in cases.values()) or 1
    for name, c in cases.items():
        g, m, x = clamp(c['revenue_cagr'], -0.5, 1.0), clamp(c['fcf_margin'], -1.0, 0.8), clamp(c['exit_ev_to_fcf'], 0, 60)
        fcf = [revenue * (1 + g) ** y * m for y in range(1, YEARS + 1)]
        exit_ev = max(fcf[-1] * x, 0)
        equity = exit_ev + net_cash + sum(fcf)
        value = max(equity, 0) / shares / (1 + rate) ** YEARS
        out[name] = {'revenue_cagr': g, 'fcf_margin': m, 'exit_ev_to_fcf': x,
                     'probability': clamp(c.get('probability', 0), 0, 1) / total_p,
                     'fcf_year5': fcf[-1], 'value_per_share': value, 'story': c.get('story', '')}
    expected = sum(c['probability'] * c['value_per_share'] for c in out.values())
    price = market.get('price_reporting')
    return {'cases': out, 'expected_value': expected, 'price': price, 'currency': market.get('reporting_currency'),
            'upside': (expected / price - 1) if price else None,
            'bear_upside': (out['bear']['value_per_share'] / price - 1) if price and 'bear' in out else None,
            'discount_rate': rate, 'base_revenue': revenue, 'shares': shares, 'net_cash': net_cash,
            'base_period': periods[-1]}


def priority(result, data_status=None):
    """Ranking score, ordered mainly by expected upside (which already weights the bear case).
    Confidence and quality scale it; a deep bear case, red flags and unchecked data subtract a little.
    Not an expected return."""
    v = result.get('valuation') or {}
    if v.get('upside') is None:
        return -1.0
    s = result['scores']
    quality = (s['business_quality'] + s['balance_sheet'] + s['governance']) / 15
    upside = max(min(v['upside'], 3.0), -1.0)
    score = upside * (0.5 + 0.5 * result['confidence']) * (0.75 + 0.5 * quality)
    score += 0.15 * min(v.get('bear_upside') or 0, 0)
    score -= min(0.02 * len(result.get('red_flags') or []), 0.1)
    if (data_status or result.get('data_status')) == 'needs_review':
        score -= 0.1
    return round(score, 4)


def score_company(db, ticker, complete=None, force=False, factory=None):
    complete = complete or llm.complete
    pack, meta, digest = factpack.build(db, ticker, factory)
    last = store.latest_score(db, ticker)
    if last and last['_factpack_hash'] == digest and not force:
        return last, 'unchanged'
    result = complete({'model': store.model('score'), 'system': SYSTEM, 'max_tokens': 6000,
                       'messages': [{'role': 'user', 'content': pack}], 'json_schema': SCHEMA})
    from ..model_json import parse
    data, _ = parse(result.text)
    good, bad = verified(data.get('evidence'), pack)
    data['evidence'], data['rejected_evidence'] = good, bad
    data['confidence'] = clamp(data.get('confidence', 0), 0, 1)
    if len(good) < 2:
        data['confidence'] = min(data['confidence'], 0.3)
    for k in SCORE_KEYS:
        data['scores'][k] = int(clamp(data['scores'].get(k, 0), 0, 5))
    total = sum(clamp(c.get('probability', 0), 0, 1) for c in data['cases'].values())
    if abs(total - 1) > 0.01:
        data.setdefault('red_flags', []).append(f'Model case probabilities summed to {100 * total:.0f}%; rescaled to 100%.')
    data['valuation'] = value_cases(data['cases'], meta, data.get('discount_rate', 0.11))
    data['data_status'] = meta['data_status']
    data['priority'] = priority(data)
    data['factpack'] = pack
    with db:
        db.execute('INSERT INTO pl_scores(ticker,created_at,model,factpack_hash,payload) VALUES(?,?,?,?,?)',
                   (ticker, store.now(), result.model, digest, json.dumps(data, default=str)))
    return data, 'scored'


def run(db, tickers=None, complete=None, progress=print, force=False):
    tickers = tickers or store.survivors(db)
    done = 0
    for t in tickers:
        try:
            data, state = score_company(db, t, complete, force)
        except llm.LLMError as exc:
            if store.limit_error(exc):
                raise store.Stop(str(exc)) from exc
            store.log(db, 'score', t, 'error', exc)
            progress(f'{t}: score failed ({exc})')
            continue
        except Exception as exc:
            store.log(db, 'score', t, 'error', exc)
            progress(f'{t}: score failed ({str(exc)[:120]})')
            continue
        done += state == 'scored'
        v = data.get('valuation') or {}
        upside = f"{v['upside']:+.0%}" if v.get('upside') is not None else 'n/a'
        progress(f"{t}: {state} · priority {data['priority']:.2f} · upside {upside} · confidence {data['confidence']:.2f}")
    return done


# ---------- 7b: deep research for the top names (existing agentic-v3 worker) ----------

def deep(db, root, top_fraction=0.15, minimum=1, request_limit=12, launch=True, progress=print, tickers=None):
    """Queue the full agentic-v3 research (document reading, diligence, Bear/Base/Bull/No-improvement DCFs,
    analyst challenges, ranked memo) for the best-ranked names, or for the tickers given."""
    from .. import document_research
    if tickers:
        picked = list(tickers)
    else:
        ranked = rank_rows(db)
        eligible = [r for r in ranked if r.get('short_verdict') != 'veto']
        count = max(minimum, int(len(ranked) * top_fraction)) if eligible else 0
        picked = [r['ticker'] for r in eligible[:count]]
    if not picked:
        return []
    ids = document_research.enqueue(db, picked, 'agentic-v3')
    if launch:
        document_research.launch(root)  # one worker per company; busy companies are skipped
    progress(f"deep research (agentic-v3) queued: {', '.join(picked)}")
    return list(zip(picked, ids))


# ---------- 7c: short-seller pass ----------

def short_company(db, ticker, complete=None):
    complete = complete or llm.complete
    score = store.latest_score(db, ticker)
    if not score:
        return None
    pack = score['factpack']
    memo = db.execute("SELECT result AS payload FROM investment_memos WHERE ticker=?", (ticker,)).fetchone() \
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='investment_memos'").fetchone() else None
    long_case = {k: score.get(k) for k in ('thesis', 'what_must_go_right', 'cases', 'scores')}
    content = pack + '\n\n## Long case under review\n' + json.dumps(long_case, default=str)[:6000]
    if memo:
        content += '\n\n## Deep research memo (summary)\n' + str(memo['payload'])[:8000]
    result = complete({'model': store.model('short'), 'system': SHORT_SYSTEM, 'max_tokens': 4000,
                       'messages': [{'role': 'user', 'content': content}], 'json_schema': SHORT_SCHEMA})
    from ..model_json import parse
    data, _ = parse(result.text)
    good, bad = verified(data.get('issues'), pack + (str(memo['payload']) if memo else ''))
    data['issues'], data['rejected_issues'] = good, bad
    if data.get('verdict') == 'veto' and not good:
        data['verdict'] = 'downgrade'  # a veto needs at least one verified issue
    with db:
        db.execute('INSERT INTO pl_short(ticker,created_at,model,score_id,payload) VALUES(?,?,?,?,?)',
                   (ticker, store.now(), result.model, score['_id'], json.dumps(data)))
    return data


def short(db, top=30, complete=None, progress=print, tickers=None):
    ranked = rank_rows(db)[:top]  # the best-ranked names, even when every priority is negative
    if tickers:
        ranked = [r for r in ranked if r['ticker'] in set(tickers)]
    for r in ranked:
        existing = db.execute('SELECT score_id FROM pl_short WHERE ticker=? ORDER BY id DESC LIMIT 1', (r['ticker'],)).fetchone()
        if existing and existing['score_id'] == r['score_id']:
            continue
        try:
            data = short_company(db, r['ticker'], complete)
        except llm.LLMError as exc:
            if store.limit_error(exc):
                raise store.Stop(str(exc)) from exc
            progress(f"{r['ticker']}: short pass failed ({exc})")
            continue
        progress(f"{r['ticker']}: short pass {data['verdict']} · loss probability {data['permanent_loss_probability']:.0%}")
    return len(ranked)


def rank_rows(db):
    """Latest score per survivor, adjusted by the short-seller verdict, sorted best first."""
    rows = []
    for t in store.survivors(db):
        s = store.latest_score(db, t)
        if not s:
            continue
        sh = db.execute('SELECT payload, score_id FROM pl_short WHERE ticker=? ORDER BY id DESC LIMIT 1', (t,)).fetchone()
        verdict = json.loads(sh['payload']) if sh and sh['score_id'] == s['_id'] else None
        fin = db.execute('SELECT status FROM pl_fin_status WHERE ticker=?', (t,)).fetchone()
        s['data_status'] = fin['status'] if fin else s.get('data_status')
        p = priority(s)
        if verdict:
            # The short seller's loss probability scales the penalty, so names it reviews differ by how bad
            # the case against them is, not just by the verdict label. A veto sends the name to the bottom.
            loss = clamp(verdict.get('permanent_loss_probability') or 0, 0, 1)
            p -= (0.5 if verdict.get('verdict') == 'downgrade' else 0.25) * loss
            if verdict.get('verdict') == 'veto':
                p = min(p, -1.0)
        deep_row = db.execute('SELECT payload, created_at FROM research_rankings WHERE ticker=?', (t,)).fetchone() \
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='research_rankings'").fetchone() else None
        deep_rank = json.loads(deep_row['payload']) if deep_row else None
        rows.append({'deep': {'priority': deep_rank.get('research_priority'), 'base_upside': deep_rank.get('base_upside'),
                              'bear_downside': deep_rank.get('bear_downside'), 'as_of': deep_rank.get('as_of'),
                              'opportunity_type': deep_rank.get('opportunity_type')} if deep_rank else None,
                     'ticker': t, 'score_id': s['_id'], 'scored_at': s['_created_at'], 'priority': round(p, 4),
                     'pass1_priority': s['priority'], 'lane': s.get('lane'), 'confidence': s.get('confidence'),
                     'scores': s.get('scores'), 'valuation': s.get('valuation'), 'thesis': s.get('thesis'),
                     'red_flags': s.get('red_flags'), 'data_status': s.get('data_status'),
                     'short_verdict': verdict.get('verdict') if verdict else None,
                     'short_thesis': verdict.get('bear_thesis') if verdict else None,
                     'loss_probability': verdict.get('permanent_loss_probability') if verdict else None})
    return sorted(rows, key=lambda r: -r['priority'])
