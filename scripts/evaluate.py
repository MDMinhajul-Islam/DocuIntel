"""Measure the running API plus worker on local synthetic labeled data. No fabricated results."""
import os, sys, time, json, tempfile, platform, statistics, resource
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.generate_fixtures import stress
def run():
    with tempfile.TemporaryDirectory() as temp:
        os.environ["DOCUINTEL_DATA"]=temp
        os.environ["DOCUINTEL_TOKEN"]="evaluation-only"
        os.environ["LLM_URL"]=""
        os.environ["EMBED_MODEL"]=""
        from fastapi.testclient import TestClient
        from app.main import app
        from app import db as D
        from app.worker import process
        from app.extraction import FIELDS
        truth=json.loads((ROOT/"fixtures/ground_truth.json").read_text())
        report={"dataset":"Synthetic, development corpus; not independent real-world holdout","environment":{"python":platform.python_version(),"platform":platform.platform(),"machine":platform.machine(),"logical_cpus":os.cpu_count(),"engine":"local rules + Tesseract OCR"},"documents":[]}
        scalar_correct=scalar_count=item_correct=item_count=missing_correct=missing_count=0
        expected_records=actual_records=matched_records=0
        with TestClient(app,headers={"Authorization":"Bearer evaluation-only"}) as api:
            def job(path):
                start=time.perf_counter()
                with path.open("rb") as f:
                    x=api.post("/api/documents/upload",files={"files":(path.name,f,"application/octet-stream")}).json()["files"][0]
                upload_seconds=time.perf_counter()-start
                if x["status"]!="queued":return x,[],upload_seconds,upload_seconds
                j=D.claim("evaluation");process(j)
                elapsed=time.perf_counter()-start
                d=api.get(f'/api/documents/{x["id"]}/status').json()
                with D.tx() as db:
                    items=[D.invoice_view(r) for r in D.rows(db,"SELECT * FROM invoices WHERE document_id=? ORDER BY ordinal",(x["id"],))] if d["status"]=="completed" else []
                return d,items,elapsed,upload_seconds
            for name,t in truth.items():
                d,items,elapsed,upload_time=job(ROOT/"fixtures"/name)
                expected=t["records"];sc=st=ic=it=0; misses=[]
                expected_records+=len(expected);actual_records+=len(items)
                # Pair in source order; missing/extra records are separately reported.
                matched_records+=sum(1 for a,b in zip(items,expected) if a["fields"]["invoice_number"]==b["invoice_number"])
                for idx,target in enumerate(expected):
                    actual=items[idx]["fields"] if idx<len(items) else {}
                    for k in FIELDS:
                        ok=k in actual and actual[k]==target[k]
                        sc+=ok;st+=1
                        if target[k] is None:missing_count+=1;missing_correct+=ok
                        if not ok:misses.append({"record":idx+1,"field":k,"expected":target[k],"actual":actual.get(k)})
                    for j,li in enumerate(target["line_items"]):
                        ai=(actual.get("line_items") or [])
                        for k,v in li.items():
                            ok=j<len(ai) and ai[j].get(k)==v
                            ic+=ok;it+=1
                            if not ok:misses.append({"record":idx+1,"field":f"line_items.{j+1}.{k}","expected":v,"actual":ai[j].get(k) if j<len(ai) else None})
                scalar_correct+=sc;scalar_count+=st;item_correct+=ic;item_count+=it
                report["documents"].append({"filename":name,"status":d["status"],"expected_status":t["expected_status"],"seconds":round(elapsed,4),"upload_seconds":round(upload_time,4),"units":d.get("units",0),"expected_records":len(expected),"actual_records":len(items),"scalar_correct":sc,"scalar_count":st,"item_correct":ic,"item_count":it,"misses":misses})
                print(name,d["status"],round(elapsed,3),f"fields {sc}/{st}",f"items {ic}/{it}",flush=True)
            n=len(truth);success=sum(r["status"]=="completed" for r in report["documents"]);failed=n-success
            times=[r["seconds"] for r in report["documents"] if r["status"]=="completed"]
            report["summary"]={"documents":n,"completed":success,"failed":failed,"document_success_rate":success/n,"document_failure_rate":failed/n,"expected_outcomes":sum(r["status"]==r["expected_status"] for r in report["documents"]),"scalar_exact_accuracy":scalar_correct/scalar_count,"scalar_correct":scalar_correct,"scalar_count":scalar_count,"line_item_exact_accuracy":item_correct/item_count,"line_item_correct":item_correct,"line_item_count":item_count,"explicit_null_correct":missing_correct,"explicit_null_count":missing_count,"expected_records":expected_records,"actual_records":actual_records,"matched_invoice_ids":matched_records,"mean_success_seconds":statistics.mean(times),"median_success_seconds":statistics.median(times),"total_seconds":sum(r["seconds"] for r in report["documents"])}
            searches=[]
            for mode,q in [("keyword","Northstar"),("semantic","laptop computer docking station")]:
                start=time.perf_counter();res=api.get("/api/search",params={"mode":mode,"q":q}).json()
                searches.append({"mode":mode,"query":q,"seconds":round(time.perf_counter()-start,4),"results":len(res.get("items",[])),"top_filename":res["items"][0]["name"] if res.get("items") else None})
            report["search_smoke"]=searches
            p=Path(temp)/"stress_1000.pdf";stress(p)
            d,items,elapsed,upload_time=job(p)
            report["stress"]={"pages":1000,"status":d["status"],"actual_units":d.get("units"),"actual_records":len(items),"invoice_id_correct":sum(i["fields"]["invoice_number"]==f"BULK-{n+1:05}" for n,i in enumerate(items)),"elapsed_seconds":round(elapsed,4),"upload_seconds":round(upload_time,4),"pages_per_second":round(1000/elapsed,2),"peak_process_rss_mib":round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,2),"scope":"One worker, generated digital-only 1000-page PDF; no OCR or LLM; RSS is process high-water including generator/tests/search."}
            print("STRESS",report["stress"],flush=True)
        return report
if __name__=="__main__":
    r=run();(ROOT/"docs/evaluation.json").write_text(json.dumps(r,indent=2));print(json.dumps(r["summary"],indent=2))
