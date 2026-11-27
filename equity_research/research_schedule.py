"""Opt-in durable source refresh and research cadence; no trading or messaging."""
import argparse
from datetime import datetime,timedelta,timezone
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import time
from . import app,document_research as research,improvement
from .credentials import research_key


def collect_daily(db,root,ticker):
    from . import agentic_profile,retrieval
    from .research_evidence import eligible
    gaps=research.collect_sources(db,root,ticker,None)
    retrieval.index(db,root,ticker)
    for doc in research.documents(db,ticker):
        if not eligible(doc['title'],doc['url']):continue
        if db.execute("SELECT 1 FROM document_notes WHERE document_id=? AND version=? AND status='complete'",(doc['id'],research.VERSION)).fetchone():continue
        if not research_key():
            gaps.append('Sources indexed; API key required to read new documents.');break
        try:research.read_document(db,root,ticker,doc,None,read_prompt=agentic_profile.prompts()['read'])
        except Exception as exc:
            gaps.append(doc['title']+': '+str(exc)[:300])
            if getattr(exc,'code',None) in (401,402,403,429):break
    research.save_note_file(db,root,ticker)
    return gaps


def initialize(db):
    research.initialize(db)
    db.executescript('''
    CREATE TABLE IF NOT EXISTS research_schedules(ticker TEXT PRIMARY KEY,enabled INTEGER,research_days INTEGER,next_collect TEXT,next_research TEXT,last_collect TEXT,last_research TEXT,last_error TEXT);
    CREATE INDEX IF NOT EXISTS research_schedule_due ON research_schedules(enabled,next_collect,next_research);
    ''')
    columns={row[1] for row in db.execute('PRAGMA table_info(research_schedules)')}
    for name in ('collect_lease_until','research_lease_until'):
        if name not in columns:db.execute('ALTER TABLE research_schedules ADD COLUMN '+name+' TEXT')
    db.commit()


def configure(db,tickers,research_days,enabled,now=None):
    initialize(db)
    if research_days not in (7,14,30):raise ValueError('Research interval must be 7, 14 or 30 days')
    now=now or app.now()
    with db:
        for ticker in dict.fromkeys(tickers):
            ticker=improvement.ticker(ticker)
            old=db.execute('SELECT * FROM research_schedules WHERE ticker=?',(ticker,)).fetchone()
            db.execute('INSERT OR REPLACE INTO research_schedules(ticker,enabled,research_days,next_collect,next_research,last_collect,last_research,last_error) VALUES(?,?,?,?,?,?,?,?)',
                (ticker,int(enabled),research_days,old['next_collect'] if old else now,old['next_research'] if old else now,
                 old['last_collect'] if old else None,old['last_research'] if old else None,None))


def run_due(db,root,now=None,*,collector=None,enqueue=None,limit=5):
    initialize(db);now=now or app.now();instant=datetime.fromisoformat(now)
    collector=collector or (lambda ticker:collect_daily(db,root,ticker))
    enqueue=enqueue or (lambda ticker:research.enqueue(db,[ticker]))
    rows=db.execute('''SELECT * FROM research_schedules WHERE enabled=1 AND
        ((next_collect<=? AND (collect_lease_until IS NULL OR collect_lease_until<=?)) OR
         (next_research<=? AND (research_lease_until IS NULL OR research_lease_until<=?)))
        ORDER BY min(next_collect,next_research),ticker LIMIT ?''',
        (now,now,now,now,limit)).fetchall();output=[]
    for row in rows:
        ticker=row['ticker'];errors=[];result=dict(ticker=ticker,collected=False,queued=False)
        # Expiring leases prevent simultaneous work and recover interrupted ticks.
        if row['next_collect']<=now:
            with db:claimed=db.execute('UPDATE research_schedules SET collect_lease_until=? WHERE ticker=? AND enabled=1 AND next_collect=? AND (collect_lease_until IS NULL OR collect_lease_until<=?)',
                ((instant+timedelta(hours=2)).isoformat(),ticker,row['next_collect'],now)).rowcount
            if claimed:
                try:
                    gaps=collector(ticker);result['collected']=True
                    if gaps:errors.extend(str(gap) for gap in gaps)
                    with db:db.execute('UPDATE research_schedules SET last_collect=?,next_collect=?,collect_lease_until=NULL WHERE ticker=?',(now,(instant+timedelta(days=1)).isoformat(),ticker))
                except Exception as exc:
                    errors.append(str(exc)[:500])
                    with db:db.execute('UPDATE research_schedules SET next_collect=?,collect_lease_until=NULL WHERE ticker=?',((instant+timedelta(hours=1)).isoformat(),ticker))
        if row['next_research']<=now:
            with db:claimed=db.execute('UPDATE research_schedules SET research_lease_until=? WHERE ticker=? AND enabled=1 AND next_research=? AND (research_lease_until IS NULL OR research_lease_until<=?)',
                ((instant+timedelta(hours=2)).isoformat(),ticker,row['next_research'],now)).rowcount
            if claimed:
                try:
                    enqueue(ticker);result['queued']=True
                    with db:db.execute('UPDATE research_schedules SET last_research=?,next_research=?,research_lease_until=NULL WHERE ticker=?',(now,(instant+timedelta(days=row['research_days'])).isoformat(),ticker))
                except Exception as exc:
                    errors.append(str(exc)[:500])
                    with db:db.execute('UPDATE research_schedules SET next_research=?,research_lease_until=NULL WHERE ticker=?',((instant+timedelta(hours=1)).isoformat(),ticker))
        with db:db.execute('UPDATE research_schedules SET last_error=? WHERE ticker=?',('; '.join(errors) or None,ticker))
        output.append(result)
    return output


def running(root):
    with (Path(root)/'.research-scheduler.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return True
    return False


def launch(root,key=None):
    env=os.environ.copy()
    if key:env['ANTHROPIC_API_KEY']=key
    with (Path(root)/'research-scheduler.log').open('a') as log:
        return subprocess.Popen([sys.executable,'-m','equity_research.research_schedule','--root',str(root)],
            cwd=Path(__file__).resolve().parents[1],env=env,stdout=log,stderr=log,start_new_session=True).pid


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--root',required=True);args=parser.parse_args()
    db=app.connect(args.root);initialize(db)
    try:
        with (Path(args.root)/'.research-scheduler.lock').open('a') as lock:
            try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:return
            while db.execute('SELECT 1 FROM research_schedules WHERE enabled=1 LIMIT 1').fetchone():
                def queue(ticker):
                    if not research_key():raise ValueError('Research API key is not configured; source collection remains available')
                    return research.enqueue(db,[ticker])
                run_due(db,args.root,enqueue=queue)
                if db.execute("SELECT 1 FROM document_research_jobs WHERE status='queued' LIMIT 1").fetchone() and True:  # launch() starts one worker per waiting company
                    research.launch(args.root)
                time.sleep(30)
    finally:db.close()


if __name__=='__main__':main()
