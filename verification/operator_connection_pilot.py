"""Exact R1D33 replay and full 87-anchor connection evidence audit."""
import argparse
import json
from collections import Counter,defaultdict
from pathlib import Path
from reader.pdf_reader import PDFReader
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers
from verification.operator_layout_pilot import PLAN as OPERATOR,glyph_map
from verification.operator_scope_pilot import PLAN as SCOPE,run as replay_scope
from verification.operator_connection_graph import build
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require

PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d34_local/connection_plan.json"

def run(root,prior_path,operator_path):
    plan=json.loads(PLAN.read_text())
    require(digest(prior_path.read_bytes())==plan["prior_sha256"],"Scope report drift")
    require(digest(operator_path.read_bytes())==plan["operator_sha256"],"Operator report drift")
    prior=json.loads(prior_path.read_text())
    require(canonical(replay_scope(root,operator_path))==canonical(prior),"R1D33 exact replay drift")
    ops=json.loads(OPERATOR.read_text())["operators"]
    sc=json.loads(SCOPE.read_text())["geometry"]
    sources={r[0]:r for r in eligible_papers(json.loads(CORPUS.read_text()))}
    totals=Counter()
    by_family=defaultdict(Counter)
    pages=[]
    for page in prior["pages"]:
        ident,n=page["paper"],page["page"]
        r=sources[ident]
        path=root/r[1]
        require(path.stat().st_size==r[5] and digest(path.read_bytes())==r[6]==page["pdf_sha256"],"PDF identity drift")
        raw,detail=next((p,d) for p,d in PDFReader().pages_with_detail(path) if p.number==n)
        gm,w,h=glyph_map(raw,detail)
        bars=page["drawing_inventory"]["bars"]
        records=[]
        counts=Counter()
        for old in page["records"]:
            out=build(old,gm,bars,ops,plan["geometry"],sc)
            require(canonical(out)==canonical(build(old,gm,bars,ops,plan["geometry"],sc)),"Graph deterministic replay drift")
            a=tuple(out["anchor_ref"])
            target=next(o for o in out["operators"] if tuple(o["operator_ref"])==a)
            t=by_family[target["family"]]
            for c in (counts,t):
                c["anchors"]+=1
                c[target["diagnosis"]]+=1
                c["prior_resolved" if target["prior_status"]=="SCOPE_HYPOTHESIS" else "prior_unresolved"]+=1
                for evidence in target.get("differential_evidence",[]):
                    c[evidence["kind"]]+=1
            counts["node_occurrences"]+=len(out["nodes"])
            counts["edge_occurrences"]+=len(out["edges"])
            counts.update("edge_"+e["kind"] for e in out["edges"])
            records.append(out)
        require(digest(path.read_bytes())==r[6],"PDF changed during audit")
        totals.update(counts)
        pages.append({"paper":ident,"page":n,"pdf_sha256":r[6],"counts":dict(counts),"records":records})
    require(len(pages)==30 and totals["anchors"]==87 and totals["prior_unresolved"]==85 and totals["prior_resolved"]==2,"Anchor denominator drift")
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"source_replay":"EXACT",
            "inventory_pages_replayed":316,"operator_pages":len(pages),"totals":dict(totals),
            "by_family":{k:dict(v) for k,v in by_family.items()},"pages":pages,
            "scope":"SOURCE_ONLY_GRAPH_EVIDENCE","structure_accuracy":"NOT_EVALUATED","semantic_ast":"NOT_EVALUATED",
            "adoption":"BLOCKED","generalization":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED",
            "external_acquisition":False,"raw_pdf_export":False,"source_text_export":False,"default_changed":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for n in ("pdf_root","prior","operator"):
        p.add_argument(n,type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    result=run(a.pdf_root,a.prior,a.operator)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,sort_keys=True,separators=(",",":"),allow_nan=False)
    print(json.dumps({k:v for k,v in result.items() if k!="pages"},sort_keys=True))

if __name__=="__main__":
    main()
