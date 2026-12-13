"""Full matrix of linked API observations, local-only digests and counts."""
import argparse,json
from collections import Counter
from hashlib import sha256
from pathlib import Path
import pymupdf
from reader.glyph_evidence import integrate
from math_engine.source import canonical,digest,require
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers
from verification.page_ir_matrix import GROUPS
PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d41_local/integration_plan.json"

def inputs(prior):
    plan=json.loads(PLAN.read_text())
    require(sha256(prior.read_bytes()).hexdigest()==plan["prior_sha256"],"Pinned R1D40 report drift")
    p=json.loads(prior.read_text())
    papers=eligible_papers(json.loads(CORPUS.read_text()))
    rows={(r["paper"],r["page"]):r for r in p["pages"]}
    require(p["complete"] and set(rows)=={(r[0],n) for r in papers for n in range(1,r[4]+1)} and len(rows)==316,"Prior roster drift")
    root=Path(__file__).resolve().parent.parent
    ctx=digest([PLAN.read_bytes().hex(),Path(__file__).read_bytes().hex(),(root/"reader/glyph_evidence.py").read_bytes().hex(),pymupdf.VersionBind,plan["prior_sha256"]])
    return papers,rows,ctx

def validate(row,old,ctx):
    require(row["context"]==ctx and row["paper"]==old["paper"] and row["page"]==old["page"] and row["pdf_sha256"]==old["pdf_sha256"] and row["prior_page_ir_sha256"]==old["page_ir_sha256"],"Checkpoint identity drift")
    c=Counter(row["counts"])
    require(all(c[k]==v for k,v in old["counts"].items()),"Prior adapter counts drift")
    require(c["all_trace"]==c["trace_glyph_occurrences"]==sum(c[k] for k in ("font_unique_exact","font_unique_subset","font_ambiguous","font_unmatched")),"Font roster drift")
    require(c["all_trace"]==sum(c["raw_link_"+k] for k in ("MUTUAL_UNIQUE","AMBIGUOUS","UNMATCHED")),"Trace link drift")
    require(c["raw_link_MUTUAL_UNIQUE"]==sum(c["unicode_"+k] for k in ("AGREE","DISAGREE","UNKNOWN"))==c["all_raw"]-c["raw_not_mutually_linked"],"Raw roster drift")
    require(c["all_paths"]==c["drawing_occurrences"]==sum(c["path_"+k] for k in ("POSITIVE_AREA","DEGENERATE_BOUNDS","INVALID_BOUNDS")),"Path roster drift")

def run(root,prior,out,group,limit):
    papers,old,ctx=inputs(prior)
    out.mkdir(parents=True,exist_ok=True)
    added=0
    for ident,name,version,role,count,size,sha in papers:
        if ident not in GROUPS[group]:continue
        path=root/name
        require(path.stat().st_size==size and sha256(path.read_bytes()).hexdigest()==sha,"PDF drift")
        with pymupdf.open(path) as doc:
            require(len(doc)==count,"Page roster drift")
            for page in doc:
                n=page.number+1
                p=old[(ident,n)]
                dest=out/f"{ident}-{n:04d}.json"
                if dest.exists():
                    validate(json.loads(dest.read_text()),p,ctx)
                    continue
                if added>=limit:break
                bundle=integrate(page,sha)
                require(bundle.page.id==p["page_ir_sha256"],"Old PageIR replay drift")
                row={"context":ctx,"paper":ident,"page":n,"pdf_sha256":sha,"prior_page_ir_sha256":bundle.page.id,"bundle_sha256":bundle.id,"counts":dict(bundle.counts)}
                validate(row,p,ctx)
                tmp=dest.with_suffix(".tmp")
                tmp.write_bytes(canonical(row))
                tmp.replace(dest)
                added+=1
        require(sha256(path.read_bytes()).hexdigest()==sha,"PDF changed")
        if added>=limit:break
    print(json.dumps({"group":group,"new_pages":added,"checkpoints":len(list(out.glob("*.json")))},sort_keys=True))

def merge(prior,out,report):
    papers,old,ctx=inputs(prior)
    rows=[]
    for p in sorted(out.glob("*.json")):
        row=json.loads(p.read_text())
        key=(row["paper"],row["page"])
        require(key in old and p.name==f"{key[0]}-{key[1]:04d}.json","Unknown checkpoint")
        validate(row,old[key],ctx)
        rows.append(row)
    require(len({(p["paper"],p["page"]) for p in rows})==len(rows),"Duplicate checkpoint")
    totals=Counter()
    groups={}
    for g,ids in GROUPS.items():
        c=Counter()
        for row in rows:
            if row["paper"] in ids:
                c["pages"]+=1
                c.update(row["counts"])
        totals.update(c)
        groups[g]=dict(c)
    result={"revision":"R1D41-EVIDENCE-INTEGRATION","context":ctx,"complete":len(rows)==316,"totals":dict(totals),"groups":groups,
            "page_evidence_sha256":digest(rows),"pages":rows,"old_page_ir_replay":"EXACT","structure_accuracy":"NOT_EVALUATED",
            "extraction_fidelity":"NOT_EVALUATED","semantic_ast":"NOT_EVALUATED","adoption":"BLOCKED","final_holdout":"NOT_EVALUATED",
            "external_acquisition":False,"raw_pdf_export":False,"source_text_export":False,"default_changed":False}
    with report.open("x") as f:json.dump(result,f,sort_keys=True,separators=(",",":"))
    print(json.dumps({k:v for k,v in result.items() if k!="pages"},sort_keys=True))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("prior",type=Path)
    p.add_argument("checkpoints",type=Path)
    p.add_argument("--group",choices=GROUPS)
    p.add_argument("--limit",type=int,default=12)
    p.add_argument("--merge",type=Path)
    a=p.parse_args()
    if a.merge:merge(a.prior,a.checkpoints,a.merge)
    else:run(a.root,a.prior,a.checkpoints,a.group,a.limit)

if __name__=="__main__":main()
