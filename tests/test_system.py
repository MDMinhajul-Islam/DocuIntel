from pathlib import Path
import json
from decimal import Decimal
import pytest
from app import db as D,config as C
from app.processing import iter_units,check_signature
from app.extraction import extract,decimal_value,date_value,identity
from app.validation import validate,compare
from app.worker import process
FIX=Path(__file__).resolve().parents[1]/"fixtures"
GROUND=json.loads((FIX/"ground_truth.json").read_text())

def submit(api,name):
    p=FIX/name
    with p.open("rb") as f:r=api.post("/api/documents/upload",files=[("files",(name,f,"application/octet-stream"))])
    assert r.status_code==202,r.text
    return r.json()["files"][0]
def work():
    j=D.claim("test-worker")
    assert j
    process(j)
    return j
def load(api,name):
    u=submit(api,name);assert u["status"]=="queued",u
    work()
    return api.get(f'/api/documents/{u["id"]}/results').json()

@pytest.mark.parametrize("name",["01_northstar_invoice.pdf","02_cedar_multipage.pdf","03_invoice_packet.pdf","04_scanned_invoice.png","05_low_quality_scan.jpg","06_multiframe.tiff","07_scanned_pdf.pdf","08_ledger.xlsx","09_import.csv","10_legacy.xls","11_missing_customer.pdf","14_receipt.pdf","15_hybrid_packet.pdf"])
def test_real_document_processing(name):
    from app.extraction import make_groups,FIELDS
    units=[dict(location=u.location,text=u.text,method=u.method,meta=u.meta) for _,u in iter_units(FIX/name,Path(name).suffix)]
    r=[extract(g)[0] for g in make_groups(units)]
    print(name,r)
    t=GROUND[name]["records"];assert len(r)==len(t)
    for a,b in zip(r,t):
        for k in FIELDS:assert a[k]==b[k],(name,k,a[k],b[k])
        assert len(a["line_items"])==len(b["line_items"])
        for i,j in zip(a["line_items"],b["line_items"]):
            for k in ("description","quantity","unit_price","amount"):assert i[k]==j[k],(name,k,i[k],j[k])

def test_corrupt_and_retry(api):
    x=load(api,"13_corrupt.pdf")
    d=x["document"];assert d["status"]=="failed"
    r=api.post(f'/api/documents/{d["id"]}/retry');assert r.status_code==202
    work();s=api.get(f'/api/documents/{d["id"]}/status').json()
    assert s["status"]=="failed" and len(s["history"])==2

def test_api_workflow(api):
    x=load(api,"01_northstar_invoice.pdf");d=x["document"];i=x["items"][0]
    assert d["status"]=="completed" and d["progress"]==100 and not i["issues"]
    assert api.get(f'/api/documents/{d["id"]}/preview').headers["content-type"]=="image/png"
    assert "Northstar" in api.get(f'/api/documents/{d["id"]}/source').json()["text"]
    assert api.get('/api/search',params={"q":"Northstar"}).json()["items"]
    assert api.get('/api/search',params={"q":"vendor Northstar","mode":"semantic"}).json()["items"]
    corrected=api.patch('/api/invoices/'+i["id"],json={"revision":1,"fields":{"total":"999"},"reason":"Test discrepancy"}).json()
    assert corrected["revision"]==2 and any(z["code"]=="total_mismatch" for z in corrected["issues"])
    assert api.patch('/api/invoices/'+i["id"],json={"revision":1,"fields":{"total":"550"},"reason":"stale correction"}).status_code==409
    assert api.patch('/api/invoices/'+i["id"],json={"revision":2,"fields":{"total":"NaN"},"reason":"bad numeric"}).status_code==422
    assert api.get(f'/api/documents/{d["id"]}/audit').json()[0]["action"]=="corrected"
    assert api.get("/api/documents",params={"review":True}).json()["total"]==1
    assert api.post(f'/api/documents/{d["id"]}/retry').status_code==409

def test_duplicate_reconciliation(api):
    a=load(api,"01_northstar_invoice.pdf");b=load(api,"08_ledger.xlsx")
    x=api.post('/api/reconciliation',json={"left_id":a["document"]["id"],"right_id":b["document"]["id"]}).json()
    assert x["counts"]["mismatch"]==1 and x["counts"]["unmatched"]==2
    assert any(i["field"]=="total" for p in x["items"] for i in p["differences"])
    r=api.get('/api/documents/'+a["document"]["id"]+'/results').json()["items"][0]
    assert any(i["code"]=="duplicate" for i in r["issues"])
    assert api.get('/api/reconciliation/'+x["id"]).status_code==200
    c=load(api,"12_duplicate_copy.pdf")
    x=api.post('/api/reconciliation',json={"left_id":a["document"]["id"],"right_id":c["document"]["id"]}).json()
    assert x["counts"]["matched"]==1

def test_upload_limits_and_auth(api,monkeypatch):
    assert api.get('/api/documents',headers={"Authorization":"Bearer not-token"}).status_code==401
    assert api.post('/api/documents/upload',files=[("files",("x.exe",b"payload"))]).json()["files"][0]["status"]=="rejected"
    assert api.post('/api/documents/upload',files=[("files",("fake.pdf",b"not a pdf"))]).json()["files"][0]["status"]=="rejected"
    monkeypatch.setattr(C,"MAX_BYTES",10)
    assert api.post('/api/documents/upload',files=[("files",("too-big.csv",b"a"*11))]).json()["files"][0]["status"]=="rejected"

def test_claim_atomic_and_checkpoint(api):
    from concurrent.futures import ThreadPoolExecutor
    x=submit(api,"02_cedar_multipage.pdf")
    with ThreadPoolExecutor(max_workers=2) as ex:
        claims=list(ex.map(D.claim,["worker1","worker2"]))
    assert sum(j is not None for j in claims)==1
    j=next(j for j in claims if j)
    units=list(iter_units(C.FILES/(x["id"]+".pdf"),".pdf"))
    u=units[0][1]
    with D.tx(True) as db:
        db.execute("INSERT INTO chunks(document_id,unit,location,method,text,meta) VALUES(?,?,?,?,?,?)",(x["id"],u.number,u.location,u.method,u.text,D.dumps(u.meta)))
        db.execute("UPDATE jobs SET lease_until=0 WHERE id=?",(j["id"],))
    new=D.claim("recovery")
    assert new["attempt"]==2
    process(new)
    result=api.get('/api/documents/'+x["id"]+'/results').json()
    assert result["document"]["status"]=="completed" and result["document"]["units"]==2
    assert len(result["items"])==1
    with D.tx() as db:assert db.execute("SELECT count(*) FROM chunks WHERE document_id=?",(x["id"],)).fetchone()[0]==2

def test_validation_uncertainty():
    assert decimal_value("1,234.50")=="1234.5"
    assert decimal_value("12,50") is None
    assert decimal_value("NaN") is None
    assert date_value("03/05/2026") is None
    assert date_value("31/05/2026")=="2026-05-31"
    doc={"location":"Page 1","text":"Invoice No: INV-001\nTotal: 100\nTotal: 200","method":"digital","meta":{}}
    f,e,i,m=extract([doc]);assert f["total"] is None and any(x["code"]=="conflicting_source" for x in i)
    f={"subtotal":"100","tax":"10","total":"120","line_items":[{"description":"Test","quantity":"2","unit_price":"30","amount":"50"}]}
    codes={i["code"] for i in validate(f)}
    assert {"total_mismatch","line_mismatch","subtotal_mismatch","missing"}<=codes

def test_llm_no_hallucination(monkeypatch):
    from app import extraction as E
    monkeypatch.setattr(C,"LLM_URL","https://example.invalid/v1")
    monkeypatch.setattr(C,"LLM_MODEL","test-model")
    class Fake:
        def raise_for_status(self):pass
        def json(self):return {"choices":[{"message":{"content":json.dumps({"supplier_name":"Fabricated Co","total":"900","evidence":{"supplier_name":{"location":"Page 1","quote":"Original Company"},"total":{"location":"Page 1","quote":"Purchase order 900"}}})}}]}
    monkeypatch.setattr(E.httpx,"post",lambda *a,**k:Fake())
    f,e,i,m=extract([{"location":"Page 1","text":"Original Company\nPurchase order 900","method":"digital","meta":{}}])
    assert f["supplier_name"] is None and f["total"] is None

def test_llm_failure_fallback(monkeypatch):
    from app import extraction as E
    monkeypatch.setattr(C,"LLM_URL","https://example.invalid/v1")
    monkeypatch.setattr(C,"LLM_MODEL","test-model")
    def fail(*a,**k):raise RuntimeError("private provider failure")
    monkeypatch.setattr(E.httpx,"post",fail)
    f,e,issues,m=extract([{"location":"Page 1","text":"Invoice No: X1","method":"digital","meta":{}}])
    assert f["invoice_number"]=="X1" and m=="rules" and issues[0]["code"]=="llm_unavailable"

def test_upload_requires_auth_before_body(api):
    response=api.post("/api/documents/upload",headers={"Authorization":"Bearer wrong"},files={"files":("bad.pdf",b"%PDF-1.7")})
    assert response.status_code==401

def test_mixed_pdf_page_routes():
    units=[u for _,u in iter_units(FIX/"15_hybrid_packet.pdf",".pdf")]
    assert [u.method for u in units]==["digital","ocr"]
