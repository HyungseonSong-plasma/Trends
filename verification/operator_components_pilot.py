"""Reproduce full connection audit and construct bounded component records."""
import argparse
import json
from pathlib import Path
from collections import Counter,defaultdict
from reader.pdf_reader import PDFReader
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers
from verification.operator_layout_pilot import PLAN as OPERATOR,glyph_map
from verification.operator_connection_pilot import run as replay
from verification.operator_components import build
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require

PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d35_local/components_plan.json"

def run(root,connection_path,scope_path,operator_path):
    plan=json.loads(PLAN.read_text())
    for p,k in ((connection_path,"connection_sha256"),(scope_path,"scope_sha256"),(operator_path,"operator_sha256")):
        require(digest(p.read_bytes())==plan[k],"Pinned report drift")
    connection=json.loads(connection_path.read_text())
    scope=json.loads(scope_path.read_text())
    require(canonical(replay(root,scope_path,operator_path))==canonical(connection),"Prior graph replay drift")
    operators=json.loads(OPERATOR.read_text())["operators"]
    sources={r[0]:r for r in eligible_papers(json.loads(CORPUS.read_text()))}
    totals=Counter()
    families=defaultdict(Counter)
    pages=[]
    for page,prior in zip(connection["pages"],scope["pages"],strict=True):
        ident,n=page["paper"],page["page"]
        require((ident,n)==(prior["paper"],prior["page"]),"Page identity drift")
        r=sources[ident]
        path=root/r[1]
        require(path.stat().st_size==r[5] and digest(path.read_bytes())==r[6]==page["pdf_sha256"]==prior["pdf_sha256"],"PDF drift")
        raw,detail=next((p,d) for p,d in PDFReader().pages_with_detail(path) if p.number==n)
        gm,_,_=glyph_map(raw,detail)
        rows=[]
        counts=Counter()
        for rec,old in zip(page["records"],prior["records"],strict=True):
            out=build(rec,old,gm,operators)
            require(canonical(out)==canonical(build(rec,old,gm,operators)),"Component replay drift")
            a=tuple(out["anchor_ref"])
            target=next(o for o in out["operators"] if tuple(o["operator_ref"])==a)
            for c in (counts,families[target["family"]]):
                c["anchors"]+=1
                c[target["scope_status"]]+=1
                c["verified_prefix_components"]+=sum(e["status"]=="FULL_NATIVE_ADJACENCY" for e in target["differential_components"])
                c["nonempty_fragments"]+=sum(bool(f["glyph_refs"]) for f in target["operand_fragments"])
                for f in target["operand_fragments"]:
                    c["stop_"+f["stop_reason"]]+=1
            counts["glyph_occurrences"]+=len(out["source_glyph_refs"])
            counts["omitted_native_edges"]+=len(out["omitted_native_edge_ids"])
            counts.update("root_overlap_"+r["membership_relation"] for r in out["root_overlap_evidence"])
            rows.append(out)
        require(digest(path.read_bytes())==r[6],"Source changed")
        totals.update(counts)
        pages.append({"paper":ident,"page":n,"pdf_sha256":r[6],"counts":dict(counts),"records":rows})
    require(len(pages)==30 and totals["anchors"]==87 and totals["glyph_occurrences"]==2662,"Pilot denominator drift")
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"source_replay":"EXACT",
            "inventory_pages_replayed":316,"operator_pages":len(pages),"totals":dict(totals),"by_family":{k:dict(v) for k,v in families.items()},
            "pages":pages,"scope":"SOURCE_ONLY_COMPONENT_EVIDENCE","structure_accuracy":"NOT_EVALUATED",
            "semantic_ast":"NOT_EVALUATED","adoption":"BLOCKED","generalization":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED",
            "external_acquisition":False,"raw_pdf_export":False,"source_text_export":False,"default_changed":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("pdf_root","connection","scope","operator"):
        p.add_argument(n,type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    result=run(a.pdf_root,a.connection,a.scope,a.operator)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,sort_keys=True,separators=(",",":"),allow_nan=False)
    print(json.dumps({k:v for k,v in result.items() if k!="pages"},sort_keys=True))

if __name__=="__main__":
    main()
