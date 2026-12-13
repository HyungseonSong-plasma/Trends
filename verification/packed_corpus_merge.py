"""Merge immutable FIX03 checkpoints, including empty candidate pages."""
import argparse,json
from pathlib import Path
from collections import Counter
import pymupdf
from math_engine.source import canonical,digest,require
from verification import packed_corpus_matrix as execution
from verification.page_ir_matrix import GROUPS

def count_page(row,prior):
    require(row["pdf_sha256"]==prior["pdf_sha256"] and row["base_candidate_evidence_sha256"]==prior["layout"]["candidate_evidence_sha256"],"Merged identity drift")
    records=row["candidates"]
    c=Counter(row["counts"])
    require(c["candidates"]==len(records)==prior["retained_count"],"Merged roster drift")
    require(len({r["candidate_id"] for r in records})==len(records),"Duplicate merged candidate")
    require(c["source_leaves"]==sum(r["source_leaves"] for r in records)==prior["layout"]["counts"].get("source_leaves",0),"Merged source count drift")
    require(c["factor_COMPLETE"]+c["factor_INCOMPLETE"]==len(records),"Factor status accounting")
    require(c["ast_blocked"]==len(records),"AST gate accounting")
    require(c["factor_COMPLETE"]==sum(r["status"]=="COMPLETE" for r in records),"Complete factor accounting")
    require(c["factor_INCOMPLETE"]==sum(r["status"]=="INCOMPLETE" for r in records),"Incomplete factor accounting")
    return c

def merge(matrix,output,ctx):
    total=Counter();groups={};rows=[]
    for group,ids in GROUPS.items():
        c=Counter()
        for prior in matrix["pages"]:
            ident,n=prior["paper"],prior["page"]
            if ident not in ids:continue
            path=output/f"{ident}-{n:04d}.json"
            if not path.exists():continue
            r=execution.read(path,ctx,(ident,n))
            c.update(count_page(r,prior));c["pages"]+=1
            rows.append({"paper":ident,"page":n,"counts":r["counts"],"checkpoint_sha256":digest(r)})
        groups[group]=dict(c);total.update(c)
    operators=execution.read(output/"operators.json",ctx,("OPERATOR",0))["counts"] if (output/"operators.json").exists() else None
    complete=total["pages"]==316 and total["candidates"]==40486
    if complete:
        require(total["source_leaves"]==2211885 and total["rollback_integrated"]==371 and total["slot_alternatives"]==1105 and total["attempt_alternatives"]==358,"Complete matrix denominator drift")
    return {"revision":"R1D46-FIX03-PACKED-MATRIX","context":ctx,"totals":dict(total),"groups":groups,"pages":rows,"operator_cohort":operators,"target_pages":316,"target_candidates":40486,"packed_complete":complete,"factor_search_incomplete":total["factor_INCOMPLETE"],"scope_completeness":"UNKNOWN","semantic_ast":"BLOCKED","structure_accuracy":"NOT_EVALUATED","default_changed":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("matrix",type=Path);p.add_argument("checkpoints",type=Path);p.add_argument("result",type=Path)
    a=p.parse_args()
    plan=json.loads(execution.PLAN.read_text())
    require(execution.sha(a.matrix)==plan["inputs"]["matrix"],"Pinned matrix drift")
    source=Path(execution.__file__).resolve().parent.parent
    code={str(f.relative_to(source)):execution.sha(f) for d in ("math_engine","reader") for f in (source/d).glob("*.py")}
    ctx=digest((plan,code,execution.sha(Path(execution.__file__)),pymupdf.VersionBind))
    result=merge(json.loads(a.matrix.read_text()),a.checkpoints,ctx)
    with a.result.open("xb") as f:f.write(canonical(result))
    print(json.dumps({k:v for k,v in result.items() if k!="pages"},sort_keys=True))
if __name__=="__main__":main()
