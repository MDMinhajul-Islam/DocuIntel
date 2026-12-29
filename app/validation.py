from decimal import Decimal
from .extraction import FIELDS, decimal_value, identity, normalize

def issue(code,field,message,severity="error"):
    return dict(code=code,field=field,message=message,severity=severity)
def validate(f):
    out=[]
    for k in FIELDS:
        if f.get(k) is None:out.append(issue("missing",k,f"{k.replace('_',' ').title()} missing or uncertain","warning"))
    def num(k,value):
        v=decimal_value(value)
        if value is not None and v is None:out.append(issue("invalid_number",k,f"Invalid numeric value for {k}"))
        return Decimal(v) if v is not None else None
    def different(a,b):return abs(a-b)>Decimal("0.01")
    sub,tax,total,discount,shipping=[num(k,f.get(k)) for k in ("subtotal","tax","total","discount","shipping")]
    for k,v in (("subtotal",sub),("tax",tax),("total",total),("discount",discount),("shipping",shipping)):
        if v is not None and v<0:out.append(issue("negative",k,f"Negative {k}; verify credit note or reversal","warning"))
    if None not in (sub,tax,total):
        expected=sub+tax-(discount or 0)+(shipping or 0)
        if different(expected,total):out.append(issue("total_mismatch","total",f"Printed total {total}; expected {expected}"))
    items=f.get("line_items") or []
    amounts=[]
    if not items:out.append(issue("missing_items","line_items","No line items extracted","warning"))
    for i,item in enumerate(items,1):
        q,p,a=[num(f"line_items.{i}.{k}",item.get(k)) for k in ("quantity","unit_price","amount")]
        if None in (q,p,a):out.append(issue("incomplete_item",f"line_items.{i}",f"Line {i}: quantity, unit price or amount missing","warning"))
        elif different(q*p,a):out.append(issue("line_mismatch",f"line_items.{i}",f"Line {i}: {q} × {p} = {q*p}, printed {a}"))
        if a is not None:amounts.append(a)
    if sub is not None and items and len(amounts)==len(items) and different(sum(amounts),sub):
        out.append(issue("subtotal_mismatch","subtotal",f"Line items sum to {sum(amounts)}, printed subtotal {sub}"))
    return out

def compare(left,right):
    """Conservative exact supplier + invoice number matching; never guess between duplicates."""
    from collections import defaultdict
    l,r=defaultdict(list),defaultdict(list)
    result=[]
    for side,index in ((left,l),(right,r)):
        for inv in side:
            key=identity(inv["fields"])
            if key:index[key].append(inv)
            else:result.append({"status":"unmatched","key":None,"left":inv["id"] if side is left else None,"right":inv["id"] if side is right else None,"differences":[{"field":"identity","message":"Missing supplier or invoice number"}]})
    for k in sorted(l.keys()|r.keys()):
        a,b=l[k],r[k]
        if len(a)>1 or len(b)>1:result.append({"status":"ambiguous","key":k,"left":None,"right":None,"differences":[{"field":"identity","message":f"{len(a)} left / {len(b)} right candidates"}]});continue
        if not a or not b:result.append({"status":"unmatched","key":k,"left":a[0]["id"] if a else None,"right":b[0]["id"] if b else None,"differences":[{"field":"identity","message":"Record not found on other side"}]});continue
        x,y=a[0],b[0];diff=[]
        for field in FIELDS:
            if field in {"invoice_number","supplier_name"}:continue
            u,v=x["fields"].get(field),y["fields"].get(field)
            if u is None or v is None:diff.append({"field":field,"left":u,"right":v,"message":"Missing value"});continue
            if field in {"subtotal","tax","total"}:
                same=abs(Decimal(u)-Decimal(v))<=Decimal("0.01")
            else:same=normalize(u)==normalize(v)
            if not same:diff.append({"field":field,"left":u,"right":v,"message":"Mismatch"})
        # compare line-item multiset if both sides have complete data;
        # spreadsheet summaries without line items remain explicit, not silently matched.
        def itemset(f):
            from collections import Counter
            return Counter((normalize(i.get("description")), *(Decimal(i[k]) if i.get(k) is not None else None for k in ("quantity","unit_price","amount"))) for i in f.get("line_items",[]))
        if not x["fields"].get("line_items") or not y["fields"].get("line_items"):
            diff.append({"field":"line_items","message":"Line items missing on one or both sides"})
        elif itemset(x["fields"])!=itemset(y["fields"]):
            diff.append({"field":"line_items","message":"Line item sets differ"})
        result.append({"status":"mismatch" if diff else "matched","key":k,"left":x["id"],"right":y["id"],"differences":diff})
    return result
