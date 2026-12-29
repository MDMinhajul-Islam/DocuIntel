"""Keyword FTS and bounded latent semantic retrieval, with optional local encoder."""
import re
from . import db as D, config as C

def keyword(q,limit):
    terms=re.findall(r"[\w-]+",q)[:15]
    if not terms:return []
    query=" OR ".join('"'+x.replace('"','')+'"' for x in terms)
    with D.tx() as db:
        results=D.rows(db,"""SELECT c.document_id,c.location,substr(c.text,1,500) snippet,d.name,
           bm25(chunks_fts) score FROM chunks_fts JOIN chunks c ON c.id=chunks_fts.rowid
           JOIN documents d ON d.id=c.document_id WHERE chunks_fts MATCH ? AND d.status='completed'
           ORDER BY score LIMIT ?""",(query,limit))
        # Incorporate human corrections, which are separate from immutable source evidence.
        corrected=D.rows(db,"SELECT i.document_id,'Corrected record' location,substr(i.fields,1,500) snippet,d.name,0 score FROM invoices i JOIN documents d ON d.id=i.document_id WHERE d.status='completed' AND i.revision>1 AND instr(lower(i.fields),lower(?))>0 LIMIT ?",(q,limit))
    return (corrected+results)[:limit]
SYNONYMS=[{"supplier","vendor","seller","merchant"},{"customer","buyer","client","recipient"},{"tax","vat","gst"},{"shipping","freight","delivery"},{"total","payable","balance","due"},{"invoice","bill","receipt"},{"laptop","notebook","computer"},{"consulting","advisory"}]
def expanded(q):
    tokens=set(re.findall(r"\w+",q.casefold()))
    return q+" "+" ".join(sorted(set().union(*(g for g in SYNONYMS if tokens&g),set())-tokens))
def semantic(q,limit):
    # Local LSI: statistical latent factors, not an LLM or embedding API.
    import numpy as np
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.decomposition import TruncatedSVD
    from sklearn.preprocessing import normalize
    with D.tx() as db:
        corpus=D.rows(db,"""SELECT c.document_id,c.location,substr(c.text,1,12000) text,d.name
        FROM chunks c JOIN documents d ON d.id=c.document_id WHERE d.status='completed' AND length(c.text)>0
        ORDER BY c.id DESC LIMIT 5001""")
    truncated=len(corpus)>5000;corpus=corpus[:5000]
    if not corpus:return [],"local-lsi",truncated
    texts=[r["text"] for r in corpus]
    method="local-lsi"
    if C.EMBED_MODEL:
        # Requires locally provisioned model and optional dependency, no model download.
        from sentence_transformers import SentenceTransformer
        encoder=SentenceTransformer(C.EMBED_MODEL,local_files_only=True)
        matrix=encoder.encode(texts+[q],normalize_embeddings=True)
        scores=matrix[:-1]@matrix[-1]
        method="sentence-transformer"
    else:
        v=TfidfVectorizer(ngram_range=(1,2),max_features=16000,sublinear_tf=True)
        try:
            x=v.fit_transform(texts)
            query=v.transform([expanded(q)])
        except ValueError:return [],method,truncated
        k=min(64,x.shape[0]-1,x.shape[1]-1)
        direct=(x@query.T).toarray().ravel()
        if k>=2:
            lsi=TruncatedSVD(n_components=k,random_state=42)
            matrix=normalize(lsi.fit_transform(x))
            q_vector=normalize(lsi.transform(query))[0]
            latent=matrix@q_vector
            scores=.65*latent+.35*direct
        else:scores=direct
    out=[]
    for i in np.argsort(-scores)[:limit]:
        if scores[i]<=.025:continue
        r=corpus[int(i)]
        out.append({"document_id":r["document_id"],"location":r["location"],"name":r["name"],"snippet":r["text"][:500],"score":round(float(scores[i]),4)})
    return out,method,truncated
