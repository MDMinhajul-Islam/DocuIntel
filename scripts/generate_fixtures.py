"""Reproducible synthetic evaluation set. Ground truth authored independently of parser output."""
from pathlib import Path
import json, csv, random, io
import fitz
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from openpyxl import Workbook
import xlwt
ROOT=Path(__file__).resolve().parents[1]/"fixtures"
FONT="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
def record(n,supplier,customer,desc,qty,price,tax, currency="USD",total=None):
    sub=qty*price
    return {"invoice_number":n,"invoice_date":"2026-11-18","supplier_name":supplier,"customer_name":customer,"subtotal":str(sub),"tax":str(tax),"total":str(sub+tax if total is None else total),"currency":currency,"line_items":[{"description":desc,"quantity":str(qty),"unit_price":str(price),"amount":str(sub)}]}
def lines(f,style=0,omit=()):
    labels=[("invoice_number","Invoice number" if style==0 else "Invoice No."),("invoice_date","Invoice date" if style==0 else "Date"),("supplier_name","Supplier" if style==0 else "Vendor"),("customer_name","Customer" if style==0 else "Bill to"),("currency","Currency")]
    h=["INVOICE"]+[f"{l}: {f[k]}" for k,l in labels if k not in omit]
    items=["Description | Qty | Unit Price | Amount"]+[" | ".join(i[k] for k in ("description","quantity","unit_price","amount")) for i in f["line_items"]]
    totals=[f"{l}: {f[k]}" for k,l in (("subtotal","Subtotal"),("tax","Tax"),("total","Grand total")) if k not in omit]
    return h,items,totals
def page(d,lines):
    p=d.new_page(width=595,height=842)
    p.draw_rect(fitz.Rect(42,38,553,100),color=(.14,.23,.4),fill=(.94,.96,.99))
    y=77
    for j,t in enumerate(lines):
        p.insert_text((55,y),t,fontsize=18 if j==0 else 12,fontname="hebo" if j==0 else "helv",color=(.12,.18,.29))
        y+=33 if j==0 else 25
    return p
def pdf(path,records,style=0,split=False,omit=()):
    d=fitz.open()
    for f in records:
        h,i,t=lines(f,style,omit)
        if split:page(d,h);page(d,["CONTINUATION",*i,*t])
        else:page(d,h+[""]+i+[""]+t)
    d.save(path);d.close()
def raster(f,poor=False,style=0):
    h,i,t=lines(f,style)
    img=Image.new("RGB",(1550,1850),(250,250,247));draw=ImageDraw.Draw(img); font=ImageFont.truetype(FONT,42);title=ImageFont.truetype(FONT,72)
    y=75
    for j,l in enumerate(h+[""]+i+[""]+t):
        draw.text((78,y),l,fill=(30,42,58),font=title if j==0 else font)
        y+=100 if j==0 else 80
    if poor:
        img=img.resize((950,1134)).filter(ImageFilter.GaussianBlur(.7)).rotate(1,fillcolor=(235,235,230))
    return img
HEAD=["Invoice number","Invoice date","Supplier","Customer","Currency","Subtotal","Tax","Total","Description","Quantity","Unit price","Line amount"]
def row(f):
    return [f[k] for k in ("invoice_number","invoice_date","supplier_name","customer_name","currency","subtotal","tax","total")]+[f["line_items"][0][k] for k in ("description","quantity","unit_price","amount")]
def save_xlsx(path,groups):
    w=Workbook();w.remove(w.active)
    for sheet,records in groups:
        s=w.create_sheet(sheet);s.append(HEAD)
        for f in records:s.append(row(f))
    w.save(path)
def generate(out=ROOT):
    out.mkdir(parents=True,exist_ok=True)
    a=record("INV-1042","Northstar Office Supply","Horizon Finance","Office chairs",4,125,50)
    b=record("INV-1043","Cedar Technology","Horizon Finance","Network switches",3,240,72)
    c=record("INV-1044","Atlas Logistics","Horizon Finance","Delivery service",5,60,30)
    d=record("INV-1045","Harbor Consulting","Maple Holdings","Advisory services",2,450,90)
    e=record("INV-1046","Orion Systems","Maple Holdings","Laptop docking stations",6,110,66)
    f=record("INV-1047","Summit Paper","Horizon Finance","Paper boxes",8,40,32)
    g=record("INV-1048","Bluebird Digital","Maple Holdings","Software licenses",2,250,50)
    h=record("INV-1049","Crescent Services","Horizon Finance","Cleaning supplies",7,35,25)
    k=record("INV-1050","Meridian Supplies","Maple Holdings","Display units",3,120,36)
    truth={}
    def mark(name,records):truth[name]={"records":records,"expected_status":"completed"}
    pdf(out/"01_northstar_invoice.pdf",[a]);mark("01_northstar_invoice.pdf",[a])
    pdf(out/"02_cedar_multipage.pdf",[b],style=1,split=True);mark("02_cedar_multipage.pdf",[b])
    pdf(out/"03_invoice_packet.pdf",[c,d],style=1);mark("03_invoice_packet.pdf",[c,d])
    raster(e).save(out/"04_scanned_invoice.png");mark("04_scanned_invoice.png",[e])
    raster(f,True).save(out/"05_low_quality_scan.jpg",quality=50);mark("05_low_quality_scan.jpg",[f])
    img1,img2=raster(g),raster(h)
    img1.save(out/"06_multiframe.tiff",save_all=True,append_images=[img2],compression="tiff_deflate");mark("06_multiframe.tiff",[g,h])
    scan=fitz.open()
    for img in [raster(k)]:
        p=scan.new_page(width=595,height=710);buf=io.BytesIO();img.save(buf,format="PNG");p.insert_image(p.rect,stream=buf.getvalue())
    scan.save(out/"07_scanned_pdf.pdf",deflate=True);scan.close();mark("07_scanned_pdf.pdf",[k])
    bad=dict(a,total="575")
    save_xlsx(out/"08_ledger.xlsx",[("November",[bad,b]),("December",[c])]);mark("08_ledger.xlsx",[bad,b,c])
    with open(out/"09_import.csv","w",newline="",encoding="utf-8") as handle:
        w=csv.writer(handle);w.writerow(HEAD);w.writerow(row(d))
    mark("09_import.csv",[d])
    w=xlwt.Workbook();s=w.add_sheet("Legacy ledger")
    for col,val in enumerate(HEAD):s.write(0,col,val)
    for col,val in enumerate(row(e)):s.write(1,col,val)
    w.save(str(out/"10_legacy.xls"));mark("10_legacy.xls",[e])
    pdf(out/"11_missing_customer.pdf",[h],omit=("customer_name",))
    mark("11_missing_customer.pdf",[{**h,"customer_name":None}])
    pdf(out/"12_duplicate_copy.pdf",[a]);mark("12_duplicate_copy.pdf",[a])
    receipt=record("RCPT-209","Clover Stationery","Unknown","Pen packs",2,12,2)
    h1,i1,t1=lines(receipt,omit=("customer_name",))
    h1[0]="RECEIPT"; h1[1]=h1[1].replace("Invoice number","Receipt number");h1[3]=h1[3].replace("Supplier","Merchant")
    receipt_doc=fitz.open();page(receipt_doc,h1+i1+t1);receipt_doc.save(out/"14_receipt.pdf");receipt_doc.close()
    mark("14_receipt.pdf",[{**receipt,"customer_name":None}])
    mixed=fitz.open();page(mixed,sum((list(x) for x in lines(c)),[]))
    pix=raster(d);buf=io.BytesIO();pix.save(buf,format="PNG")
    pp=mixed.new_page(width=595,height=710);pp.insert_image(pp.rect,stream=buf.getvalue())
    mixed.save(out/"15_hybrid_packet.pdf",deflate=True);mixed.close();mark("15_hybrid_packet.pdf",[c,d])
    (out/"13_corrupt.pdf").write_bytes(b"%PDF-1.7\nnot a real PDF")
    truth["13_corrupt.pdf"]={"records":[],"expected_status":"failed"}
    (out/"ground_truth.json").write_text(json.dumps(truth,indent=2))
    return truth
def stress(path,n=1000):
    d=fitz.open()
    for i in range(n):
        f=record(f"BULK-{i+1:05}","Stress Test Vendor","Test Buyer","Document service",2,10,2)
        page(d,sum((list(x) for x in lines(f)),[]))
    d.save(path,deflate=True);d.close()
if __name__=="__main__":generate()
