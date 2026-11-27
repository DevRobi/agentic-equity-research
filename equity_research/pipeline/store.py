"""Pipeline tables and small shared helpers."""
import json
import os
from datetime import datetime, timezone

SCHEMA = '''
CREATE TABLE IF NOT EXISTS pl_universe(ticker TEXT PRIMARY KEY, payload TEXT NOT NULL, imported_at TEXT,
    rule_status TEXT, rule_reason TEXT);
CREATE TABLE IF NOT EXISTS pl_triage(ticker TEXT PRIMARY KEY, verdict TEXT, lane TEXT, reason TEXT, model TEXT,
    created_at TEXT);
CREATE TABLE IF NOT EXISTS pl_identity(ticker TEXT PRIMARY KEY, payload TEXT NOT NULL, updated_at TEXT);
CREATE TABLE IF NOT EXISTS pl_financials(ticker TEXT, period_end TEXT, field TEXT, value REAL, currency TEXT,
    source TEXT, source_url TEXT, retrieved_at TEXT, PRIMARY KEY(ticker, period_end, field, source));
CREATE TABLE IF NOT EXISTS pl_quarterly(ticker TEXT, period_end TEXT, field TEXT, value REAL, currency TEXT,
    source TEXT, source_url TEXT, retrieved_at TEXT, PRIMARY KEY(ticker, period_end, field, source));
CREATE TABLE IF NOT EXISTS pl_prices(ticker TEXT, day TEXT, close REAL, adj_close REAL, volume REAL, currency TEXT,
    PRIMARY KEY(ticker, day));
CREATE TABLE IF NOT EXISTS pl_fin_status(ticker TEXT PRIMARY KEY, status TEXT, primary_source TEXT, checks TEXT,
    updated_at TEXT);
CREATE TABLE IF NOT EXISTS pl_scores(id INTEGER PRIMARY KEY, ticker TEXT, created_at TEXT, model TEXT,
    factpack_hash TEXT, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pl_short(id INTEGER PRIMARY KEY, ticker TEXT, created_at TEXT, model TEXT,
    score_id INTEGER, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pl_snapshots(id INTEGER PRIMARY KEY, ticker TEXT, created_at TEXT, rank INTEGER,
    price REAL, price_currency TEXT, value REAL, upside REAL, priority REAL, payload TEXT);
CREATE TABLE IF NOT EXISTS pl_events(id INTEGER PRIMARY KEY, created_at TEXT, stage TEXT, ticker TEXT,
    status TEXT, detail TEXT);
CREATE INDEX IF NOT EXISTS pl_scores_ticker ON pl_scores(ticker, id);
CREATE INDEX IF NOT EXISTS pl_snapshots_ticker ON pl_snapshots(ticker, created_at);
'''

MODELS = {  # per-pass model: the biggest lever on how many companies fit in a week
    'triage': ('EQUITY_RESEARCH_TRIAGE_MODEL', 'claude-sonnet-5-5'),
    'extract': ('EQUITY_RESEARCH_EXTRACT_MODEL', 'claude-sonnet-5-5'),
    'score': ('EQUITY_RESEARCH_SCORE_MODEL', 'claude-sonnet-5-5'),
    'short': ('EQUITY_RESEARCH_SHORT_MODEL', 'claude-opus-5-5'),
}


def model(stage):
    env, default = MODELS[stage]
    return os.environ.get(env, default)


def use_sec_contact(db):
    """SEC asks automated clients for a contact. Use SEC_USER_AGENT when set, else the saved research
    setting 'sec_contact' (entered by the user); it is sent only to sec.gov."""
    if os.environ.get('SEC_USER_AGENT'):
        return os.environ['SEC_USER_AGENT']
    try:
        row = db.execute("SELECT value FROM improvement_settings WHERE key='sec_contact'").fetchone()
    except Exception:
        row = None
    if row and '@' in (row[0] or ''):
        os.environ['SEC_USER_AGENT'] = 'EquityResearch ' + row[0]
    return os.environ.get('SEC_USER_AGENT', '')


def now():
    return datetime.now(timezone.utc).isoformat()


def initialize(db):
    db.executescript(SCHEMA)


def log(db, stage, ticker, status, detail=''):
    with db:
        db.execute('INSERT INTO pl_events(created_at,stage,ticker,status,detail) VALUES(?,?,?,?,?)',
                   (now(), stage, ticker, status, str(detail)[:1000]))


def universe(db, status=None):
    sql = 'SELECT ticker, payload, rule_status FROM pl_universe'
    rows = db.execute(sql + (' WHERE rule_status=?' if status else '') + ' ORDER BY ticker',
                      (status,) if status else ()).fetchall()
    return [{**json.loads(r['payload']), 'ticker': r['ticker'], 'rule_status': r['rule_status']} for r in rows]


def company(db, ticker):
    row = db.execute('SELECT payload FROM pl_universe WHERE ticker=?', (ticker,)).fetchone()
    return {**json.loads(row['payload']), 'ticker': ticker} if row else {'ticker': ticker}


def identity(db, ticker):
    row = db.execute('SELECT payload FROM pl_identity WHERE ticker=?', (ticker,)).fetchone()
    return json.loads(row['payload']) if row else {}


def survivors(db):
    """Companies that passed the rules and the AI triage."""
    return [r[0] for r in db.execute("""SELECT u.ticker FROM pl_universe u JOIN pl_triage t USING(ticker)
        WHERE u.rule_status='pass' AND t.verdict='yes' ORDER BY u.ticker""")]


def latest_score(db, ticker):
    row = db.execute('SELECT * FROM pl_scores WHERE ticker=? ORDER BY id DESC LIMIT 1', (ticker,)).fetchone()
    return {**json.loads(row['payload']), '_id': row['id'], '_created_at': row['created_at'],
            '_factpack_hash': row['factpack_hash']} if row else None


class Stop(RuntimeError):
    """Usage limit or login problem: stop the whole run; finished work is kept."""


def limit_error(exc):
    return getattr(exc, 'code', None) in (401, 402, 429)
