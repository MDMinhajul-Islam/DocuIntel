import sqlite3, json, time, uuid
from contextlib import contextmanager
from . import config as C

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, ext TEXT NOT NULL, digest TEXT NOT NULL,
 size INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'queued', progress INTEGER DEFAULT 0,
 units INTEGER DEFAULT 0, message TEXT DEFAULT 'Waiting for worker', error TEXT,
 created REAL NOT NULL, updated REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS docs_status ON documents(status, created);
CREATE INDEX IF NOT EXISTS docs_digest ON documents(digest);
CREATE TABLE IF NOT EXISTS jobs (
 id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id),
 status TEXT NOT NULL, attempt INTEGER NOT NULL, created REAL NOT NULL,
 started REAL, finished REAL, lease_until REAL, owner TEXT, error TEXT
);
CREATE INDEX IF NOT EXISTS job_queue ON jobs(status, created);
CREATE TABLE IF NOT EXISTS chunks (
 id INTEGER PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id),
 unit INTEGER NOT NULL, location TEXT NOT NULL, method TEXT NOT NULL,
 text TEXT NOT NULL, meta TEXT NOT NULL DEFAULT '{}', UNIQUE(document_id,unit)
);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, content='chunks', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
 INSERT INTO chunks_fts(rowid,text) VALUES(new.id,new.text); END;
CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
 INSERT INTO chunks_fts(chunks_fts,rowid,text) VALUES('delete',old.id,old.text); END;
CREATE TABLE IF NOT EXISTS invoices (
 id TEXT PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id),
 ordinal INTEGER NOT NULL, identity_key TEXT, fields TEXT NOT NULL, evidence TEXT NOT NULL,
 issues TEXT NOT NULL, method TEXT NOT NULL, locations TEXT NOT NULL,
 revision INTEGER NOT NULL DEFAULT 1, UNIQUE(document_id,ordinal)
);
CREATE INDEX IF NOT EXISTS inv_key ON invoices(identity_key);
CREATE TABLE IF NOT EXISTS audit (
 id INTEGER PRIMARY KEY, document_id TEXT NOT NULL REFERENCES documents(id),
 invoice_id TEXT, action TEXT NOT NULL, detail TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS reconciliations (
 id TEXT PRIMARY KEY, left_id TEXT NOT NULL REFERENCES documents(id),
 right_id TEXT NOT NULL REFERENCES documents(id), result TEXT NOT NULL, created REAL NOT NULL
);
"""
def connect():
    db=sqlite3.connect(C.DB, timeout=30)
    db.row_factory=sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=30000")
    return db

@contextmanager
def tx(immediate=False):
    db=connect()
    try:
        if immediate: db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally: db.close()

def init():
    with tx() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)

def uid(): return uuid.uuid4().hex
def now(): return time.time()
def dumps(data): return json.dumps(data,ensure_ascii=False,separators=(",",":"),default=str)
def loads(data): return json.loads(data)
def rows(db,sql,args=()): return [dict(r) for r in db.execute(sql,args)]
def one(db,sql,args=()):
    r=db.execute(sql,args).fetchone()
    return dict(r) if r else None

def audit(db,doc,action,detail,invoice=None):
    db.execute("INSERT INTO audit(document_id,invoice_id,action,detail,created) VALUES(?,?,?,?,?)",(doc,invoice,action,dumps(detail),now()))

def enqueue(db,doc):
    n=db.execute("SELECT COALESCE(MAX(attempt),0)+1 FROM jobs WHERE document_id=?",(doc,)).fetchone()[0]
    j=uid()
    db.execute("INSERT INTO jobs(id,document_id,status,attempt,created) VALUES(?,?,'queued',?,?)",(j,doc,n,now()))
    db.execute("UPDATE documents SET status='queued',error=NULL,message='Waiting for worker',updated=? WHERE id=?",(now(),doc))
    audit(db,doc,"queued",{"attempt":n})
    return j

def claim(owner):
    with tx(True) as db:
        expired=rows(db,"SELECT * FROM jobs WHERE status='running' AND lease_until<?",(now(),))
        for j in expired:
            db.execute("UPDATE jobs SET status='failed',finished=?,error='Worker lease expired' WHERE id=?",(now(),j["id"]))
            if j["attempt"]<3: enqueue(db,j["document_id"])
            else: db.execute("UPDATE documents SET status='failed',error='Worker lease expired',updated=? WHERE id=?",(now(),j["document_id"]))
        j=one(db,"SELECT * FROM jobs WHERE status='queued' ORDER BY created LIMIT 1")
        if not j: return None
        db.execute("UPDATE jobs SET status='running',owner=?,started=?,lease_until=? WHERE id=?",(owner,now(),now()+C.LEASE_SECONDS,j["id"]))
        db.execute("UPDATE documents SET status='processing',message='Reading document',updated=? WHERE id=?",(now(),j["document_id"]))
        j["owner"]=owner
        return j

def assert_lease(db,j):
    if not one(db,"SELECT id FROM jobs WHERE id=? AND owner=? AND status='running' AND lease_until>?",(j["id"],j["owner"],now())):
        raise RuntimeError("Job lease lost")

def heartbeat(j,message=None,progress=None,units=None):
    with tx(True) as db:
        assert_lease(db,j)
        db.execute("UPDATE jobs SET lease_until=? WHERE id=?",(now()+C.LEASE_SECONDS,j["id"]))
        if message is not None:
            db.execute("UPDATE documents SET message=?,progress=COALESCE(?,progress),units=COALESCE(?,units),updated=? WHERE id=?",(message,progress,units,now(),j["document_id"]))

def invoice_view(r):
    for k in ("fields","evidence","issues","locations"): r[k]=loads(r[k])
    return r
