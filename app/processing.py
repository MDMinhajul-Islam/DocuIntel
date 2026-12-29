"""Streaming, bounded extraction. Each yielded unit is independently checkpointed."""
import csv, io, subprocess, zipfile, re
from dataclasses import dataclass, field
from pathlib import Path
import fitz
from PIL import Image, ImageOps, ImageSequence
from openpyxl import load_workbook
import xlrd
from . import config as C

Image.MAX_IMAGE_PIXELS=C.MAX_PIXELS
SUPPORTED={".pdf",".jpg",".jpeg",".png",".tif",".tiff",".xlsx",".xls",".csv"}
@dataclass
class Unit:
    number:int
    location:str
    text:str
    method:str
    meta:dict=field(default_factory=dict)

def check_signature(path,ext):
    with open(path,"rb") as f: head=f.read(8192)
    signatures={".pdf":b"%PDF-", ".jpg":b"\xff\xd8\xff",".jpeg":b"\xff\xd8\xff",".png":b"\x89PNG\r\n\x1a\n",".xlsx":b"PK\x03\x04",".xls":b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"}
    if ext in signatures and not head.startswith(signatures[ext]): raise ValueError("File signature does not match extension")
    if ext in (".tif",".tiff") and head[:4] not in (b"II*\x00",b"MM\x00*"): raise ValueError("Invalid TIFF header")
    if ext==".csv" and b"\0" in head: raise ValueError("Binary content is not a supported CSV")
    if ext==".xlsx":
        with zipfile.ZipFile(path) as z:
            entries=z.infolist()
            if len(entries)>10000 or sum(i.file_size for i in entries)>500*1024*1024: raise ValueError("Spreadsheet archive exceeds safe expansion limits")
            if "xl/workbook.xml" not in z.namelist(): raise ValueError("Not an XLSX workbook")

def ocr(image):
    if image.width*image.height>C.MAX_PIXELS: raise ValueError("Image exceeds pixel limit")
    img=ImageOps.autocontrast(ImageOps.grayscale(ImageOps.exif_transpose(image)))
    if img.width<1200:
        factor=min(2,1200/img.width,(C.MAX_PIXELS/(img.width*img.height))**.5)
        img=img.resize((int(img.width*factor),int(img.height*factor)))
    def run(im,psm):
        b=io.BytesIO(); im.save(b,format="PNG")
        p=subprocess.run(["tesseract","stdin","stdout","-l",C.OCR_LANG,"--psm",str(psm)],input=b.getvalue(),capture_output=True,timeout=C.OCR_TIMEOUT)
        if p.returncode: raise RuntimeError("OCR engine failed; check language installation")
        return p.stdout.decode("utf-8",errors="replace").strip()
    text=run(img,6)
    if len(re.sub(r"\W","",text))<20:
        alternative=run(img,11)
        if len(alternative)>len(text): text=alternative
    return text

def pdf_units(path,skip):
    with fitz.open(path) as f:
        if f.needs_pass: raise ValueError("Password-protected PDF is unsupported")
        if not 0<len(f)<=C.MAX_PAGES: raise ValueError("PDF page count outside configured limit")
        count=len(f)
        for i in range(count):
            n=i+1
            if n in skip: continue
            page=f[i]
            text=page.get_text("text",sort=True).strip()
            method="digital"
            if len(re.sub(r"\W","",text))<35:
                scale=min(2.5,(C.MAX_PIXELS/max(page.rect.width*page.rect.height,1))**.5)
                pix=page.get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False,colorspace=fitz.csRGB)
                text=ocr(Image.frombytes("RGB",[pix.width,pix.height],pix.samples))
                method="ocr"
            yield count,Unit(n,f"Page {n}",text[:C.MAX_TEXT],method,{"truncated":len(text)>C.MAX_TEXT})

def image_units(path,skip):
    with Image.open(path) as im:
        count=getattr(im,"n_frames",1)
        if count>C.MAX_PAGES: raise ValueError("Too many image frames")
        for i,frame in enumerate(ImageSequence.Iterator(im),1):
            if i in skip: continue
            text=ocr(frame.copy())
            yield count,Unit(i,f"Frame {i}",text[:C.MAX_TEXT],"ocr",{"truncated":len(text)>C.MAX_TEXT})

def cell(v):
    if v is None: return ""
    if hasattr(v,"isoformat"): return v.isoformat()
    return str(v)[:4000]

def spreadsheet_rows(path,ext):
    if ext==".xlsx":
        wb=load_workbook(path,read_only=True,data_only=True,keep_links=False)
        try:
            for s in wb:
                yield s.title, s.iter_rows(values_only=True)
        finally: wb.close()
    elif ext==".xls":
        wb=xlrd.open_workbook(str(path),on_demand=True)
        try:
            for s in wb.sheets():
                def values(sheet):
                    for r in range(sheet.nrows):
                        yield [xlrd.xldate.xldate_as_datetime(c.value,wb.datemode) if c.ctype==xlrd.XL_CELL_DATE else c.value for c in sheet.row(r)]
                yield s.name,values(s)
        finally: wb.release_resources()
    else:
        with open(path,"r",encoding="utf-8-sig",newline="") as f:
            sample=f.read(8192); f.seek(0)
            try: dialect=csv.Sniffer().sniff(sample,delimiters=",;\t|")
            except csv.Error: dialect=csv.excel
            yield "CSV",csv.reader(f,dialect)

def sheet_units(path,ext,skip):
    num=0; row_count=0
    for sheet,iterator in spreadsheet_rows(path,ext):
        header=None
        for rn,row in enumerate(iterator,1):
            row_count+=1
            if row_count>C.MAX_ROWS: raise ValueError("Spreadsheet row limit exceeded")
            vals=[cell(v) for v in row]
            if not any(v.strip() for v in vals): continue
            if len(vals)>256: raise ValueError("Spreadsheet too wide (256 column limit)")
            if header is None:
                header=vals; continue
            num+=1
            if num in skip: continue
            pairs=[(header[i] if i<len(header) and header[i] else f"Column {i+1}",v) for i,v in enumerate(vals) if v!=""]
            text="\n".join(f"{k}: {v}" for k,v in pairs)
            yield 0,Unit(num,f"{sheet} · row {rn}",text[:C.MAX_TEXT],"spreadsheet",{"sheet":sheet,"row":rn,"truncated":len(text)>C.MAX_TEXT})
    if num==0: raise ValueError("No populated data rows found")

def iter_units(path,ext,skip=frozenset()):
    check_signature(path,ext)
    if ext==".pdf": yield from pdf_units(path,skip)
    elif ext in (".jpg",".jpeg",".png",".tif",".tiff"): yield from image_units(path,skip)
    else: yield from sheet_units(path,ext,skip)
