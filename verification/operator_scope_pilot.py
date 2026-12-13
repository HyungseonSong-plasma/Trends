"""Full exposed operator anchor roster, replay and scope hypothesis audit."""
import argparse
import json
from pathlib import Path
from collections import Counter
from reader.pdf_reader import PDFReader
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers
from verification.native_structure_pilot import PLAN as STRUCTURE
from verification.operator_layout_pilot import PLAN as OPERATOR,glyph_map
from verification.operator_layout import identity,window
from verification.vector_fraction_pilot import PLAN as VECTOR
from verification.vector_fraction import read_drawings
from verification.operator_scope import analyze_scope
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require

PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d33_local/scope_plan.json"

def run(root,prior_path):
    plan=json.loads(PLAN.read_text())
    require(digest(prior_path.read_bytes())==plan["operator_report_sha256"],"Pinned report drift")
    prior=json.loads(prior_path.read_text())
    require(prior["plan_sha256"]==digest(OPERATOR.read_bytes()),"Operator plan drift")
    op=json.loads(OPERATOR.read_text())
    sc=json.loads(STRUCTURE.read_text())["geometry"]
    vc=json.loads(VECTOR.read_text())["geometry"]
    ops=op["operators"]
    inv={(p["paper"],p["page"]):p for p in prior["inventory_pages"]}
    old={(p["paper"],p["page"],tuple(w["anchor_ref"])):w for p in prior["source_windows"] for w in p["windows"]}
    seen=set()
    replayed=set()
    pages=[]
    total=Counter()
    families={}
    for ident,name,version,role,count,size,sha in eligible_papers(json.loads(CORPUS.read_text())):
        path=root/name
        require(path.stat().st_size==size and digest(path.read_bytes())==sha,"PDF identity drift")
        for raw,detail in PDFReader().pages_with_detail(path):
            n=raw.number
            key=(ident,n)
            gm,w,h=glyph_map(raw,detail)
            anchors=sorted((g for g in gm.values() if identity(g.text,ops)),key=lambda g:g.ref)
            inventory={"paper":ident,"page":n,"pdf_sha256":sha,"counts":dict(Counter(identity(g.text,ops) for g in anchors)),"native_glyph_count":len(gm)}
            require(key not in seen and canonical(inventory)==canonical(inv[key]),"Inventory replay drift")
            seen.add(key)
            if not anchors:
                continue
            page_id=digest(canonical([ident,n,sha]))
            drawing=read_drawings(path,n,w,h,page_id,vc)
            records=[]
            counts=Counter()
            for a in anchors:
                win=window(a,gm,page_id,w,h,ops,op["geometry"],sc)
                k=(*key,a.ref)
                if k in old:
                    require(canonical(win)==canonical(old[k]),"Prior window replay drift")
                    replayed.add(k)
                row=analyze_scope(win,gm,drawing["bars"],ops,plan["geometry"])
                require(canonical(row)==canonical(analyze_scope(win,gm,drawing["bars"],ops,plan["geometry"])),"Scope replay drift")
                matches=[r for r in row["operators"] if tuple(r["operator_ref"])==a.ref]
                require(len(matches)==1,"Anchor identity drift")
                target=matches[0]
                f=target["family"]
                family_counts=families.setdefault(f,Counter())
                for c in (counts,family_counts):
                    c["anchors"]+=1
                    c[target["status"]]+=1
                    c["scope_options"]+=len(target["scope_options"])
                    c["partial_layouts"]+=target["layout"] is not None
                records.append({"window":win,"scope":row})
            total.update(counts)
            pages.append({"paper":ident,"page":n,"pdf_sha256":sha,"counts":dict(counts),"drawing_inventory":drawing,"records":records})
        require(digest(path.read_bytes())==sha,"Source changed during analysis")
    require(seen==set(inv) and len(seen)==316,"Page inventory incomplete")
    require(replayed==set(old) and len(replayed)==7,"Prior window roster incomplete")
    require(len(pages)==30 and total["anchors"]==87,"Anchor denominator drift")
    return {"revision":plan["revision"],"plan_sha256":digest(PLAN.read_bytes()),"prior_report_sha256":plan["operator_report_sha256"],
            "inventory_replay":"EXACT","inventory_pages":len(seen),"prior_windows_replayed":len(replayed),
            "operator_pages":len(pages),"totals":dict(total),"by_family":{k:dict(v) for k,v in families.items()},"pages":pages,
            "scope":"SOURCE_ONLY_WINDOWS_NOT_DETECTOR_CANDIDATES","structure_accuracy":"NOT_EVALUATED",
            "semantic_ast":"NOT_EVALUATED","adoption":"BLOCKED","generalization":"NOT_EVALUATED","final_holdout":"NOT_EVALUATED",
            "raw_pdf_export":False,"source_text_export":False,"external_acquisition":False,"default_changed":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pdf_root",type=Path)
    p.add_argument("prior",type=Path)
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    result=run(a.pdf_root,a.prior)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(result,f,sort_keys=True,separators=(",",":"),allow_nan=False)
    print(json.dumps({k:v for k,v in result.items() if k!="pages"},sort_keys=True))

if __name__=="__main__":
    main()
