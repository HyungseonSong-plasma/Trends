"""Replay frozen rollback graph/forest evidence and exact control dispatch."""
import argparse,json
from pathlib import Path
from hashlib import sha256
from collections import Counter
from zipfile import ZipFile
from math_engine.source import canonical,digest,require
from math_engine.slot_group_alternatives import refine
PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d46_fix02_local/slot_plan.json"
def run(rollback,matrix,checkpoints,output):
    plan=json.loads(PLAN.read_text())
    for k,p in (("rollback",rollback),("matrix",matrix),("checkpoints",checkpoints)):
        require(sha256(p.read_bytes()).hexdigest()==plan["inputs"][k],"Pinned input drift")
    m=json.loads(matrix.read_text())
    pages=[p for p in m["pages"] if p["layout"]["counts"].get("rollbacks",0)]
    require(len(pages)==9 and len(m["pages"])==316,"Page roster drift")
    totals=Counter();summaries=[];distinct=set();anchors=set()
    with ZipFile(rollback) as z,ZipFile(checkpoints) as cp:
        summary=json.loads(z.read("summary.json"))
        for p in pages:
            key=(p["paper"],p["page"]);fn=f"{key[0]}-{key[1]:04d}.json"
            x=json.loads(z.read(fn));row=x["row"]
            require(x["sha256"]==digest(row) and row["context"]==summary["context"] and (row["paper"],row["page"])==key and row["pdf_sha256"]==p["pdf_sha256"],"Rollback checkpoint drift")
            old=json.loads(cp.read("layout/"+fn));l=old["row"]
            require(old["row_sha256"]==digest(l) and old["context"]==m["context"] and (l["paper"],l["page"])==key and l["pdf_sha256"]==p["pdf_sha256"],"Original checkpoint drift")
            require(digest(l["candidates"])==l["candidate_evidence_sha256"]==p["layout"]["candidate_evidence_sha256"],"Candidate evidence drift")
            by={v["candidate_id"]:v for v in row["records"]}
            require(len(by)==len(row["records"])==p["layout"]["counts"]["rollbacks"],"Rollback roster drift")
            seen=set();c=Counter();records=[]
            for candidate in l["candidates"]:
                cid=candidate["candidate_id"]
                require(cid not in seen,"Duplicate candidate");seen.add(cid)
                r=by.get(cid);out=refine(r)
                c["candidate_dispatches"]+=1
                if r is None:
                    require(out is None,"Control changed")
                    c["unchanged_controls"]+=1;continue
                require(r["prior_result_sha256"]==candidate["layout_sha256"],"Prior candidate drift")
                require(canonical(out)==canonical(refine(r)),"Refinement replay drift")
                c.update(rollback_records=1,source_leaves=out["source_leaves"],prior_alternatives=len(out["prior_alternative_ids"]),novel_alternatives=len(out["new_alternatives"]),groups=len(out["groups"]),affected_slots=len(out["slots"]),covered_attachments=len(out["covered_attachment_ids"]),uncovered_attachments=len(out["uncovered_attachment_ids"]),covered_added=len(out["covered_added_ids"]),relevant_added=len(out["relevant_added_ids"]))
                c["records_with_novel"]+=bool(out["new_alternatives"])
                c["previously_no_attempt_with_novel"]+=r["status"]=="NO_DISTINCT_STRUCTURED_ATTEMPT" and bool(out["new_alternatives"])
                c["groups_with_new_attachment"]+=sum(bool(g["new_attachment_ids"]) for g in out["groups"])
                c["groups_with_competing_incoming"]+=sum(bool(g["competing_incoming_ids"]) for g in out["groups"])
                c["multi_seed_groups"]+=sum(len(g["ordered_targets"])>1 for g in out["groups"])
                c["limited_slots"]+=sum(s["status"]=="GROUP_LIMIT" for s in out["slots"])
                c.update("group_"+g["group_status"] for g in out["groups"])
                for g in out["groups"]:distinct.add((key,g["group_topology_sha256"]))
                for s in out["slots"]:anchors.add((key,s["base"]))
                records.append(out)
            require(by.keys()<=seen and len(seen)==p["retained_count"] and c["rollback_records"]==len(by),"Page dispatch drift")
            totals.update(c)
            page={"paper":key[0],"page":key[1],"counts":dict(c),"records":tuple(records)}
            path=output/fn
            with path.open("xb") as f:f.write(canonical({"sha256":digest(page),"row":page}))
            summaries.append({"paper":key[0],"page":key[1],"counts":dict(c),"sha256":digest(page)})
            print(json.dumps(summaries[-1],sort_keys=True),flush=True)
    require(totals["candidate_dispatches"]==4797 and totals["rollback_records"]==371 and totals["unchanged_controls"]==4426 and len(anchors)==58,"Denominator drift")
    result={"revision":plan["revision"],"plan_sha256":sha256(PLAN.read_bytes()).hexdigest(),"totals":dict(totals),"distinct_groups":len(distinct),"distinct_anchors":len(anchors),"pages":tuple(summaries),"other_pages_pinned":307,"source_partition":"EXACT_PER_ALTERNATIVE","selection":"NONE","scope_completeness":"UNKNOWN","structure_accuracy":"NOT_EVALUATED","semantic_ast":"BLOCKED","default_changed":False}
    with (output/"summary.json").open("xb") as f:f.write(canonical(result))
    return result
def main():
    p=argparse.ArgumentParser()
    for k in ("rollback","matrix","checkpoints","output"):p.add_argument(k,type=Path)
    a=p.parse_args();a.output.mkdir(parents=True,exist_ok=False)
    print(json.dumps(run(a.rollback,a.matrix,a.checkpoints,a.output),sort_keys=True))
if __name__=="__main__":main()
