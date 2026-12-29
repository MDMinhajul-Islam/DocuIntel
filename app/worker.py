"""Separate process worker; run multiple copies on a single shared local volume."""
import argparse, logging, os, time, uuid, threading
from . import db as D, config as C
from .processing import iter_units
from .extraction import make_groups,extract,identity
from .validation import validate
log=logging.getLogger("docuintel.worker")

def process(j):
    docid=j["document_id"]
    with D.tx() as db:
        d=D.one(db,"SELECT * FROM documents WHERE id=?",(docid,))
        skip={r[0] for r in db.execute("SELECT unit FROM chunks WHERE document_id=?",(docid,))}
    path=C.FILES/(docid+d["ext"])
    stop=threading.Event()
    def renew():
        while not stop.wait(30):
            try:D.heartbeat(j)
            except Exception:return
    thread=threading.Thread(target=renew,daemon=True);thread.start()
    try:
        count=len(skip); total=d["units"]
        for units,u in iter_units(path,d["ext"],skip):
            count+=1;total=units or count
            with D.tx(True) as db:
                D.assert_lease(db,j)
                db.execute("INSERT OR IGNORE INTO chunks(document_id,unit,location,method,text,meta) VALUES(?,?,?,?,?,?)",(docid,u.number,u.location,u.method,u.text,D.dumps(u.meta)))
                db.execute("UPDATE documents SET progress=?,units=?,message=?,updated=? WHERE id=?",(min(65,round(65*count/units)) if units else 35,total,f"Read {count} units"+(f" / {units}" if units else ""),D.now(),docid))
        if count==0:raise ValueError("No document units extracted")
        D.heartbeat(j,"Extracting and validating invoice records",70,count)
        # Read in bounded pages (no long-lived read transaction while workers write).
        def chunks():
            last=0
            while True:
                with D.tx() as db: batch=D.rows(db,"SELECT * FROM chunks WHERE document_id=? AND unit>? ORDER BY unit LIMIT 20",(docid,last))
                if not batch:return
                for c in batch:
                    c["meta"]=D.loads(c["meta"]);last=c["unit"];yield c
        with D.tx(True) as db:
            D.assert_lease(db,j)
            db.execute("DELETE FROM invoices WHERE document_id=?",(docid,))
        n=0
        for group in make_groups(chunks()):
            n+=1
            f,e,extra,method=extract(group)
            issues=extra+validate(f)
            with D.tx(True) as db:
                D.assert_lease(db,j)
                db.execute("INSERT INTO invoices(id,document_id,ordinal,identity_key,fields,evidence,issues,method,locations) VALUES(?,?,?,?,?,?,?,?,?)",(D.uid(),docid,n,identity(f),D.dumps(f),D.dumps(e),D.dumps(issues),method,D.dumps([c["location"] for c in group])))
                db.execute("UPDATE documents SET progress=?,message=?,updated=? WHERE id=?",(70+min(29,int(29*group[-1]["unit"]/count)),f"Validated {n} record(s)",D.now(),docid))
        with D.tx(True) as db:
            D.assert_lease(db,j)
            db.execute("UPDATE jobs SET status='completed',finished=?,lease_until=NULL WHERE id=?",(D.now(),j["id"]))
            db.execute("UPDATE documents SET status='completed',progress=100,message=?,updated=? WHERE id=?",(f"{n} record(s) processed",D.now(),docid))
            D.audit(db,docid,"completed",{"records":n,"units":count})
    except Exception as exc:
        # Do not leak file contents, credentials or full exception traces to users.
        error=str(exc)[:240] if isinstance(exc,ValueError) else "Processing failed: "+type(exc).__name__
        log.warning("Job %s failed (%s)",j["id"],type(exc).__name__)
        with D.tx(True) as db:
            try:D.assert_lease(db,j)
            except RuntimeError:return
            db.execute("UPDATE jobs SET status='failed',finished=?,error=?,lease_until=NULL WHERE id=?",(D.now(),error,j["id"]))
            db.execute("UPDATE documents SET status='failed',error=?,message='Processing failed',updated=? WHERE id=?",(error,D.now(),docid))
            D.audit(db,docid,"failed",{"error":error})
    finally:stop.set();thread.join(timeout=1)
def run(once=False):
    D.init(); owner=f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
    while True:
        j=D.claim(owner)
        if j:process(j)
        elif once:return
        else:time.sleep(.5)
        if once:return
if __name__=="__main__":
    logging.basicConfig(level=logging.INFO)
    p=argparse.ArgumentParser();p.add_argument("--once",action="store_true")
    run(p.parse_args().once)
