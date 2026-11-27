"""Versioned research, two opportunity types, and transparent human-review ranking."""
import hashlib
import json
from . import app

ASSESS='''Classify this researched company against TWO opportunities: a business
approaching material improvement before obvious earnings, and an extremely cheap
security with a credible shareholder-friendly path to realization. Return JSON
{opportunity_type:material_improvement|cheap_with_realization|both|neither,
rationale:string,value_capture:string,realization_path:string,capital_allocation:string,
no_improvement_judgment:string,downside_protection:supported|conditional|unsupported,
evidence_score:integer,realization_score:integer,governance_score:integer,
falsifiers:[string],note_ids:[string]}.
Scores are subjective evidence assessments from 0 to 5, never probabilities.
Use only supplied current notes, diligence, calculated scenarios and analyst debate.
The No improvement case and its IRR test downside resilience; they do not guarantee
principal protection. A loss-making failure case must not be called capital-safe.
Cheapness without credible realization is not sufficient; neither is valid. Prefer
smaller underfollowed names without excluding a strong larger-company case. Do not
copy target outcomes, later prices or user-authored issuer pitches. cite valid IDs.'''


def initialize(db):
    db.executescript('''
    CREATE TABLE IF NOT EXISTS research_versions(id TEXT PRIMARY KEY,ticker TEXT,as_of TEXT,created_at TEXT,profile TEXT,payload TEXT);
    CREATE INDEX IF NOT EXISTS research_versions_company ON research_versions(ticker,as_of,created_at);
    CREATE TABLE IF NOT EXISTS research_rankings(ticker TEXT PRIMARY KEY,version_id TEXT,created_at TEXT,payload TEXT);
    ''')


def validate_assessment(value,ids,market):
    if not isinstance(value,dict) or value.get('opportunity_type') not in ('material_improvement','cheap_with_realization','both','neither'):
        raise ValueError('Classify the two opportunity types or neither')
    for key in ('rationale','value_capture','realization_path','capital_allocation','no_improvement_judgment'):
        if not isinstance(value.get(key),str) or not value[key].strip():raise ValueError('Assessment requires '+key)
    if value.get('downside_protection') not in ('supported','conditional','unsupported'):raise ValueError('Assess downside protection explicitly')
    for key in ('evidence_score','realization_score','governance_score'):
        if type(value.get(key))!=int or not 0<=value[key]<=5:raise ValueError('Evidence scores must be integers from 0 to 5')
    if not value.get('note_ids') or any(ref not in ids for ref in value['note_ids']):raise ValueError('Assessment needs valid source note IDs')
    if not isinstance(value.get('falsifiers'),list) or not value['falsifiers']:raise ValueError('Assessment requires falsifiers')
    failure=market['no_improvement_case']
    if value['downside_protection']=='supported' and failure['value_per_share']<market['price']:
        raise ValueError('The no-improvement model value is below price; downside protection cannot be labeled supported by this valuation. Use conditional or unsupported and explain.')
    failure_return=next(row['annualized_irr'] for row in market['investment_returns'] if row['case']=='No improvement')
    if value['downside_protection']=='supported' and (failure_return is None or failure_return<0):
        raise ValueError('A negative or unestablished No improvement return does not support capital protection')
    return value


def ranking(assessment,market):
    cases={c['case']:c for c in market['dcf']}
    failure=market['no_improvement_case'];price=market['price']
    upside=cases['Base']['value_per_share']/price-1
    failure_gap=failure['value_per_share']/price-1
    score=30*assessment['evidence_score']/5+20*assessment['realization_score']/5+15*assessment['governance_score']/5
    score+=20*max(0,min(upside,1))+15*max(0,min(1+failure_gap,1))
    if assessment['opportunity_type']=='neither':score=0
    failure_irr=next(row['annualized_irr'] for row in market['investment_returns'] if row['case']=='No improvement')
    resilient=(assessment['downside_protection']=='supported' and failure_gap>=0 and failure_irr is not None and failure_irr>=0)
    return dict(ticker=market['ticker'],as_of=market['as_of'],opportunity_type=assessment['opportunity_type'],
        failure_resilience_demonstrated=resilient,
        research_priority=round(score,1),base_upside=upside,bull_upside=cases['Bull']['value_per_share']/price-1,
        bear_downside=cases['Bear']['value_per_share']/price-1,no_improvement_gap=failure_gap,
        downside_protection=assessment['downside_protection'],
        scenario_irrs={c['case']:c['annualized_irr'] for c in market['investment_returns']},
        assessment=assessment,
        score_basis='Failure-resilient cases rank first, conditional on their assumptions. Within that tier: 30% evidence, 20% realization, 15% governance, 20% base valuation upside (capped at 100%), 15% no-improvement value/price (capped at 1). Subjective prioritization, not expected return or success probability.')


def record(db,memo,ticker=None,created_at=None):
    initialize(db)
    serialized=json.dumps(memo,sort_keys=True,ensure_ascii=False)
    version=hashlib.sha256(serialized.encode()).hexdigest()
    ticker=(memo.get('valuation') or {}).get('ticker') or ticker
    if not ticker:raise ValueError('A research version requires an attributed ticker')
    with db:
        db.execute('INSERT OR IGNORE INTO research_versions VALUES(?,?,?,?,?,?)',
            (version,ticker,memo.get('as_of'),created_at or app.now(),memo.get('research_profile','legacy'),serialized))
        if memo.get('opportunity'):
            row=ranking(memo['opportunity'],memo['valuation'])
            db.execute('INSERT OR REPLACE INTO research_rankings VALUES(?,?,?,?)',(row['ticker'],version,app.now(),json.dumps(row)))
    return version


def ranked(db):
    initialize(db)
    return sorted((json.loads(r[0]) for r in db.execute('SELECT payload FROM research_rankings')),
        key=lambda row:(not row.get('failure_resilience_demonstrated',False),-row['research_priority'],-row['base_upside'],row['ticker']))
