from contextlib import asynccontextmanager
from pathlib import Path
import asyncio, hashlib, hmac, io, os, re, time, threading
from collections import defaultdict, deque
from fastapi import FastAPI, UploadFile, File, Depends, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ConfigDict
import fitz
from PIL import Image
from . import db as D, config as C
from .processing import SUPPORTED,check_signature
from .extraction import FIELDS,convert,identity
from .validation import validate,issue,compare
from .search import keyword,semantic

@asynccontextmanager
async def lifespan(app):
    D.init();yield
app=FastAPI(title="DocuIntel API",version="1.0.0",lifespan=lifespan,docs_url="/api/docs",openapi_url="/api/openapi.json")
rate=defaultdict(deque); rate_lock=threading.Lock()
class UploadLimitMiddleware:
    """Cap ingress before multipart spooling, including chunked bodies."""
    def __init__(self,app): self.app=app
    async def __call__(self,scope,receive,send):
        if scope["type"]!="http" or scope.get("path")!="/api/documents/upload":
            return await self.app(scope,receive,send)
        # Configured per-file limit, 512 MiB total request ceiling.
        limit=min(512*1024*1024,30*C.MAX_BYTES+1024*1024)
        headers=dict(scope.get("headers",[]))
        if not hmac.compare_digest(headers.get(b"authorization",b""),("Bearer "+C.TOKEN).encode()):
            return await JSONResponse({"detail":"Invalid access token"},401,headers={"WWW-Authenticate":"Bearer"})(scope,receive,send)
        try:length=int(headers.get(b"content-length",b"0"))
        except ValueError:length=limit+1
        if length>limit:
            return await JSONResponse({"detail":"Batch exceeds upload size limit"},413)(scope,receive,send)
        seen=0
        async def bounded():
            nonlocal seen
            message=await receive()
            if message["type"]=="http.request":
                seen+=len(message.get("body",b""))
                if seen>limit:raise HTTPException(413,"Batch exceeds upload size limit")
            return message
        await self.app(scope,bounded,send)
app.add_middleware(UploadLimitMiddleware)
def auth(authorization:str|None=Header(default=None)):
    if not authorization or not hmac.compare_digest(authorization, "Bearer "+C.TOKEN):raise HTTPException(401,"Invalid access token",headers={"WWW-Authenticate":"Bearer"})
@app.middleware("http")
async def security(request:Request,call_next):
    if request.url.path.startswith("/api/"):
        ident=request.client.host if request.client else "unknown"
        with rate_lock:
            # Bound key count and enforce a per-IP process-local throttle.
            if len(rate)>5000:rate.clear()
            q=rate[ident];n=time.monotonic()
            while q and q[0]<n-60:q.popleft()
            if len(q)>=300:return JSONResponse({"detail":"Rate limit exceeded"},429,headers={"Retry-After":"60"})
            q.append(n)
    res=await call_next(request)
    res.headers["X-Content-Type-Options"]="nosniff"
    res.headers["Referrer-Policy"]="no-referrer"
    res.headers["X-Frame-Options"]="DENY"
    if request.url.path.startswith("/api/"):res.headers["Cache-Control"]="no-store"
    return res
def doc(db,id):
    d=D.one(db,"SELECT * FROM documents WHERE id=?",(id,))
    if not d:raise HTTPException(404,"Document not found")
    return d
def duplicate_issues(db,r):
    if not r["identity_key"]:return []
    n=db.execute("""SELECT COUNT(*) FROM invoices i JOIN documents d ON d.id=i.document_id
      WHERE i.identity_key=? AND i.id<>? AND d.status='completed'""",(r["identity_key"],r["id"])).fetchone()[0]
    return [issue("duplicate","invoice_number",f"{n} other record(s) share supplier and invoice number","warning")] if n else []
def inv(db,r):
    v=D.invoice_view(r)
    v["issues"]+=duplicate_issues(db,v)
    v["requires_review"]=bool(v["issues"])
    return v
def decorate(db,d):
    if d["status"]=="completed":
        stats=D.one(db,"""SELECT COUNT(*) records, COALESCE(SUM(CASE WHEN json_array_length(issues)>0 OR
          (identity_key IS NOT NULL AND EXISTS(SELECT 1 FROM invoices i2 JOIN documents d2 ON d2.id=i2.document_id
           WHERE i2.identity_key=i.identity_key AND i2.id<>i.id AND d2.status='completed')) THEN 1 ELSE 0 END),0) review
          FROM invoices i WHERE document_id=?""",(d["id"],))
        d.update(stats)
    else:d.update(records=0,review=0)
    return d
@app.get("/api/health")
def health():return {"status":"ok"}
@app.get("/api/session",dependencies=[Depends(auth)])
def session():return {"authenticated":True,"llm_configured":bool(C.LLM_URL and C.LLM_MODEL),"semantic_engine":"sentence-transformer" if C.EMBED_MODEL else "local-lsi"}
@app.post("/api/documents/upload",dependencies=[Depends(auth)],status_code=202)
async def upload(files:list[UploadFile]=File(...)):
    if not 1<=len(files)<=30:raise HTTPException(400,"Upload 1–30 files per request")
    results=[]
    for f in files:
        name=Path((f.filename or "unnamed").replace("\\","/")).name[:200]
        ext=Path(name).suffix.lower()
        did=D.uid(); path=C.FILES/(did+ext)
        try:
            if ext not in SUPPORTED:raise ValueError("Unsupported file type")
            h=hashlib.sha256();size=0
            with open(path,"xb") as dest:
                while block:=await f.read(1024*1024):
                    size+=len(block)
                    if size>C.MAX_BYTES:raise ValueError("File exceeds configured limit")
                    dest.write(block);h.update(block)
            if not size:raise ValueError("Empty file")
            await asyncio.to_thread(check_signature,path,ext)
            with D.tx(True) as db:
                db.execute("INSERT INTO documents(id,name,ext,digest,size,created,updated) VALUES(?,?,?,?,?,?,?)",(did,name,ext,h.hexdigest(),size,D.now(),D.now()))
                D.enqueue(db,did)
                existing=db.execute("SELECT COUNT(*) FROM documents WHERE digest=? AND id<>?",(h.hexdigest(),did)).fetchone()[0]
            results.append({"name":name,"id":did,"status":"queued","duplicate_file":bool(existing)})
        except Exception as e:
            path.unlink(missing_ok=True)
            results.append({"name":name,"status":"rejected","error":str(e) if isinstance(e,ValueError) else "Invalid or unreadable file"})
        finally:await f.close()
    return {"files":results}
@app.get("/api/documents",dependencies=[Depends(auth)])
def documents(status:str|None=None,q:str="",review:bool=False,limit:int=Query(50,ge=1,le=100),offset:int=Query(0,ge=0)):
    cond=["instr(lower(d.name), lower(?))>0" if q else "1=1"];args=[q] if q else []
    if status:cond.append("d.status=?");args.append(status)
    if review:cond.append("""d.status='completed' AND EXISTS (SELECT 1 FROM invoices i WHERE i.document_id=d.id AND
      (json_array_length(i.issues)>0 OR (i.identity_key IS NOT NULL AND EXISTS(SELECT 1 FROM invoices i2 JOIN documents d2 ON d2.id=i2.document_id WHERE i2.identity_key=i.identity_key AND i2.id<>i.id AND d2.status='completed'))))""")
    where=" AND ".join(cond)
    with D.tx() as db:
        n=db.execute("SELECT count(*) FROM documents d WHERE "+where,args).fetchone()[0]
        return {"total":n,"items":[decorate(db,d) for d in D.rows(db,"SELECT d.* FROM documents d WHERE "+where+" ORDER BY d.created DESC LIMIT ? OFFSET ?",[*args,limit,offset])]}
@app.get("/api/analytics",dependencies=[Depends(auth)])
def analytics():
    with D.tx() as db:
        counts={r["status"]:r["n"] for r in D.rows(db,"SELECT status,count(*) n FROM documents GROUP BY status")}
        rec=D.one(db,"""SELECT count(*) records, COALESCE(sum(CASE WHEN json_array_length(i.issues)>0 OR
        (i.identity_key IS NOT NULL AND EXISTS(SELECT 1 FROM invoices x JOIN documents dx ON dx.id=x.document_id WHERE x.identity_key=i.identity_key AND x.id<>i.id AND dx.status='completed')) THEN 1 ELSE 0 END),0) review FROM invoices i JOIN documents d ON d.id=i.document_id WHERE d.status='completed'""")
    return {"documents":sum(counts.values()),"completed":counts.get("completed",0),"failed":counts.get("failed",0),"active":counts.get("queued",0)+counts.get("processing",0),**rec}
@app.get("/api/documents/{id}/status",dependencies=[Depends(auth)])
def status(id:str):
    with D.tx() as db:
        d=decorate(db,doc(db,id));d["history"]=D.rows(db,"SELECT attempt,status,created,started,finished,error FROM jobs WHERE document_id=? ORDER BY attempt DESC",(id,));return d
@app.get("/api/documents/{id}/results",dependencies=[Depends(auth)])
def results(id:str,limit:int=Query(30,ge=1,le=100),offset:int=Query(0,ge=0)):
    with D.tx() as db:
        d=decorate(db,doc(db,id))
        items=[inv(db,r) for r in D.rows(db,"SELECT * FROM invoices WHERE document_id=? ORDER BY ordinal LIMIT ? OFFSET ?",(id,limit,offset))] if d["status"]=="completed" else []
        return {"document":d,"items":items}
@app.get("/api/documents/{id}/source",dependencies=[Depends(auth)])
def source(id:str,unit:int=Query(1,ge=1)):
    with D.tx() as db:
        doc(db,id);c=D.one(db,"SELECT unit,location,method,text,meta FROM chunks WHERE document_id=? AND unit=?",(id,unit))
        if not c:raise HTTPException(404,"Source unit not found")
        c["meta"]=D.loads(c["meta"]);return c
@app.get("/api/documents/{id}/units",dependencies=[Depends(auth)])
def units(id:str,limit:int=Query(100,ge=1,le=200),offset:int=Query(0,ge=0),location:str|None=None):
    with D.tx() as db:
        doc(db,id)
        if location:
            return {"items":D.rows(db,"SELECT unit,location,method FROM chunks WHERE document_id=? AND location=? LIMIT 1",(id,location))}
        return {"items":D.rows(db,"SELECT unit,location,method FROM chunks WHERE document_id=? ORDER BY unit LIMIT ? OFFSET ?",(id,limit,offset))}
@app.get("/api/documents/{id}/preview",dependencies=[Depends(auth)])
def preview(id:str,unit:int=Query(1,ge=1)):
    with D.tx() as db:d=doc(db,id)
    path=C.FILES/(id+d["ext"])
    try:
        if d["ext"]==".pdf":
            with fitz.open(path) as f:
                if unit>len(f):raise ValueError()
                page=f[unit-1]; scale=min(1.5,(2_000_000/max(1,page.rect.width*page.rect.height))**.5)
                content=page.get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False).tobytes("png")
        elif d["ext"] in (".png",".jpg",".jpeg",".tif",".tiff"):
            with Image.open(path) as f:
                f.seek(unit-1)
                if f.width*f.height>C.MAX_PIXELS:raise ValueError("Image too large")
                f.thumbnail((1500,1500));b=io.BytesIO();f.convert("RGB").save(b,"PNG");content=b.getvalue()
        else:raise HTTPException(404,"Spreadsheet preview available as extracted rows")
        return Response(content,media_type="image/png")
    except HTTPException:raise
    except Exception:raise HTTPException(422,"Unable to render source")
@app.post("/api/documents/{id}/retry",dependencies=[Depends(auth)],status_code=202)
def retry(id:str):
    with D.tx(True) as db:
        d=doc(db,id)
        if d["status"]!="failed":raise HTTPException(409,"Only failed documents may be retried")
        return {"job_id":D.enqueue(db,id)}
class LineItem(BaseModel):
    model_config=ConfigDict(extra="forbid")
    description:str|None=Field(default=None,max_length=500)
    quantity:str|None=None
    unit_price:str|None=None
    amount:str|None=None
class Correction(BaseModel):
    model_config=ConfigDict(extra="forbid")
    revision:int
    fields:dict[str,str|None]
    line_items:list[LineItem]|None=Field(default=None,max_length=500)
    reason:str=Field(min_length=3,max_length=500)
@app.patch("/api/invoices/{id}",dependencies=[Depends(auth)])
def correct(id:str,body:Correction):
    with D.tx(True) as db:
        r=D.one(db,"SELECT * FROM invoices WHERE id=?",(id,))
        if not r:raise HTTPException(404,"Record not found")
        if doc(db,r["document_id"])["status"]!="completed":raise HTTPException(409,"Processing incomplete")
        if r["revision"]!=body.revision:raise HTTPException(409,"Record changed; reload before saving")
        old=D.loads(r["fields"]); f=dict(old);e=D.loads(r["evidence"]); changes={}
        for k,v in body.fields.items():
            if k not in (*FIELDS,"discount","shipping"):raise HTTPException(422,"Unknown correction field")
            val=convert(k,v)
            if v is not None and v.strip() and val is None:raise HTTPException(422,f"Invalid format for {k}")
            if old.get(k)!=val:
                changes[k]={"from":old.get(k),"to":val}; f[k]=val
                e[k]={"location":"Manual correction","quote":body.reason,"previous_evidence":e.get(k)}
        if body.line_items is not None:
            items=[]
            for item in body.line_items:
                raw=item.model_dump(); converted={k:convert(k,v) for k,v in raw.items()}
                if any(v and converted[k] is None for k,v in raw.items()):raise HTTPException(422,"Invalid line item")
                items.append({**converted,"location":"Manual correction","quote":body.reason})
            old_items=[{k:i.get(k) for k in ("description","quantity","unit_price","amount")} for i in old.get("line_items",[])]
            if old_items!=[{k:i.get(k) for k in ("description","quantity","unit_price","amount")} for i in items]:
                changes["line_items"]={"from":old.get("line_items",[]),"to":items};f["line_items"]=items
        # Source quality warnings cannot be erased by correcting an unrelated field.
        keep=[x for x in D.loads(r["issues"]) if x["code"] in {"empty_source","truncated","segmentation_limit","llm_unavailable","llm_budget"} or (x["code"] in {"conflicting_source","llm_suggested"} and x["field"] not in changes)]
        if not changes: return inv(db,r)
        db.execute("UPDATE invoices SET fields=?,evidence=?,issues=?,identity_key=?,revision=revision+1 WHERE id=?",(D.dumps(f),D.dumps(e),D.dumps(keep+validate(f)),identity(f),id))
        D.audit(db,r["document_id"],"corrected",{"reason":body.reason,"changes":changes},id)
        return inv(db,D.one(db,"SELECT * FROM invoices WHERE id=?",(id,)))
@app.get("/api/documents/{id}/audit",dependencies=[Depends(auth)])
def audit(id:str,limit:int=Query(100,ge=1,le=200)):
    with D.tx() as db:
        doc(db,id);out=D.rows(db,"SELECT action,detail,created,invoice_id FROM audit WHERE document_id=? ORDER BY id DESC LIMIT ?",(id,limit))
        for r in out:r["detail"]=D.loads(r["detail"])
        return out
@app.get("/api/search",dependencies=[Depends(auth)])
def search(q:str=Query(min_length=1,max_length=200),mode:str="keyword",limit:int=Query(30,ge=1,le=100)):
    if mode=="keyword":return {"items":keyword(q,limit),"engine":"fts5","limited":False}
    if mode=="semantic":
        try:items,engine,limited=semantic(q,limit)
        except Exception:raise HTTPException(503,"Semantic engine unavailable; try keyword search")
        return {"items":items,"engine":engine,"limited":limited}
    raise HTTPException(422,"Unknown search mode")
class Reconcile(BaseModel):
    left_id:str
    right_id:str
@app.post("/api/reconciliation",dependencies=[Depends(auth)])
def reconcile(body:Reconcile):
    if body.left_id==body.right_id:raise HTTPException(422,"Select two different documents")
    with D.tx(True) as db:
        a,b=doc(db,body.left_id),doc(db,body.right_id)
        if a["status"]!="completed" or b["status"]!="completed":raise HTTPException(409,"Both documents must be processed")
        def read(id):return [D.invoice_view(r) for r in D.rows(db,"SELECT * FROM invoices WHERE document_id=?",(id,))]
        out=compare(read(body.left_id),read(body.right_id));rid=D.uid()
        db.execute("INSERT INTO reconciliations VALUES(?,?,?,?,?)",(rid,body.left_id,body.right_id,D.dumps(out),D.now()))
        return {"id":rid,"items":out,"counts":{s:sum(x["status"]==s for x in out) for s in ("matched","mismatch","unmatched","ambiguous")}}
@app.get("/api/reconciliation/{id}",dependencies=[Depends(auth)])
def reconciliation(id:str):
    with D.tx() as db:
        r=D.one(db,"SELECT * FROM reconciliations WHERE id=?",(id,))
        if not r:raise HTTPException(404,"Reconciliation not found")
        r["result"]=D.loads(r["result"]);return r
dist=Path(__file__).resolve().parent.parent/"frontend"/"dist"
if dist.exists():
    app.mount("/assets",StaticFiles(directory=dist/"assets"),name="assets")
    @app.get("/",include_in_schema=False)
    def index():return FileResponse(dist/"index.html")
