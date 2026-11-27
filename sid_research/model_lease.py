"""Keep section claims alive while a model response has no client deadline."""
from contextlib import contextmanager,closing
from datetime import datetime,timedelta,timezone
import sqlite3,threading

@contextmanager
def keep_alive(db,chunk_ids):
    path=db.execute('PRAGMA database_list').fetchone()[2]
    stop=threading.Event()
    def renew():
        while not stop.wait(30):
            try:
                with closing(sqlite3.connect(path,timeout=5)) as connection:
                    lease=(datetime.now(timezone.utc)+timedelta(minutes=10)).isoformat()
                    connection.executemany("UPDATE disclosure_jobs SET lease_until=? WHERE chunk_id=? AND status='running'",[(lease,cid) for cid in chunk_ids])
                    connection.commit()
            except sqlite3.Error:
                # A brief database lock must not cancel an in-flight paid request.
                continue
    thread=None
    if path and chunk_ids:
        thread=threading.Thread(target=renew,daemon=True);thread.start()
    try:yield
    finally:
        stop.set()
        if thread:thread.join(timeout=1)
