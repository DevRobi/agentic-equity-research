"""Observable long requests without imposing a provider response timeout."""
from contextlib import contextmanager,closing
import sqlite3
import threading
from .app import now

@contextmanager
def heartbeat(db,ticker,stage):
    path=db.execute('PRAGMA database_list').fetchone()[2]
    start=now();stop=threading.Event()
    with db:db.execute('INSERT OR REPLACE INTO memo_requests VALUES(?,?,?,?,?)',(ticker,stage,start,start,'waiting'))
    def pulse():
        while not stop.wait(5):
            try:
                with closing(sqlite3.connect(path,timeout=2)) as connection:
                    with connection:connection.execute("UPDATE memo_requests SET heartbeat=? WHERE ticker=? AND started_at=?",(now(),ticker,start))
            except sqlite3.Error:pass
    thread=threading.Thread(target=pulse,daemon=True);thread.start()
    try:yield
    finally:
        stop.set();thread.join(timeout=3)
        with db:db.execute("UPDATE memo_requests SET status='returned',heartbeat=? WHERE ticker=? AND started_at=?",(now(),ticker,start))
