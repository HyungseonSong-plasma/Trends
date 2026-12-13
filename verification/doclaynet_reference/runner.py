"""Create a review manifest from the exact prior evidence archive; never approve gold."""
import argparse
import hashlib
import json
import zipfile
from collections import Counter,defaultdict
from datetime import datetime
from pathlib import Path

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d13/reference_plan.json"
STATES={"PASS","FAIL","UNKNOWN","NOT_EVALUATED"}


def require(ok,message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()


def load_archive(path,plan):
    spec=plan["source_artifact"]
    data=path.read_bytes()
    require(digest(data)==spec["sha256"],"Archive digest mismatch")
    with zipfile.ZipFile(path) as archive:
        require(archive.namelist().count(spec["member"])==1,"Evidence member missing or ambiguous")
        info=archive.getinfo(spec["member"])
        require(info.file_size<50_000_000,"Evidence size exceeds bound")
        evidence=json.loads(archive.read(info))
    require(evidence["revision"]==spec["expected_revision"],"Prior revision mismatch")
    return evidence


def page_id(shard,row,page_hash):
    return digest(canonical([shard,row,page_hash]))


def build_manifest(evidence,plan,source_facts):
    expected=plan["expected"]
    records=evidence["region_records"]
    samples=evidence["samples"]
    quarantine=evidence["quarantine"]
    require(evidence["adoption"]=="BLOCKED" and evidence["default_changed"] is False,"Prior evidence state changed")
    require(len(records)==expected["regions"],"Region count changed")
    require(len(quarantine)==expected["quarantined_rows"],"Quarantine count changed")
    require(len({(q["shard"],q["row"]) for q in quarantine})==len(quarantine),"Duplicate quarantine row")
    blocked_keys={(q["shard"],q["row"]) for q in quarantine}
    by_page=defaultdict(list)
    ids=set()
    for r in records:
        identity=[r["shard"],r["row"],r["page_hash"],r["region"]]
        rid=digest(json.dumps(identity,separators=(",",":")).encode())
        require(r["region_id"]==rid and rid not in ids,"Region ID invalid or duplicate")
        ids.add(rid)
        by_page[(r["shard"],r["row"])].append(r)
    formula=[r for r in records if r["category"]==3 and r["role"]=="positive"]
    require(len(formula)==expected["formula_regions"] and sum(r["cells"] for r in formula)==expected["formula_cells"],"Formula count changed")
    require(sum(r["primary_deficit"] for r in formula)==expected["primary_deficit"],"Prior deficit changed")
    pages=[]
    regions=[]
    seen=set()
    empty_pages=[]
    source_audit=[]
    for sample in samples:
        key=(sample["shard"],sample["row"])
        require(key not in seen,"Duplicate sample row")
        seen.add(key)
        source=sample["primary"]
        h=source["page_hash"]
        require(key in source_facts,f"Missing upstream source row: {key}")
        fact=source_facts[key]
        require(h==fact["page_hash"],f"Archive/source page hash mismatch: {key}")
        require(source.get("pdf_sha256")==fact["pdf_sha256"],f"Archive/source PDF digest mismatch: {key}")
        rows=by_page.get(key,[])
        require(all(r["page_hash"]==h for r in rows),f"Region page hash mismatch: {key}")
        require(all(r["role"]==sample["role"] for r in rows),f"Region role mismatch: {key}")
        require(len(rows)==len(fact["category_ids"]),f"Region count differs from source: {key}, archive={len(rows)}, source={len(fact['category_ids'])}")
        require(sorted(r["region"] for r in rows)==list(range(len(rows))),f"Region indices incomplete: {key}")
        require(all(r["category"]==fact["category_ids"][r["region"]] and r["cells"]==fact["cell_counts"][r["region"]] for r in rows),f"Source annotation mismatch: {key}")
        require(source["formula_regions"]==fact["category_ids"].count(3),f"Source formula count mismatch: {key}")
        require((key in blocked_keys)==fact["bounds_invalid"],f"Quarantine/source mismatch: {key}")
        source_audit.append({"shard":key[0],"row":key[1],"page_hash":h,"role":sample["role"],"region_count":len(rows),"status":"PASS"})
        if not rows:
            empty_pages.append({"shard":key[0],"row":key[1],"page_hash":h,"role":sample["role"],"status":"SOURCE_CONFIRMED_ZERO_REGIONS"})
            print(json.dumps({"zero_region_source_verified":empty_pages[-1]},sort_keys=True),flush=True)
        if sample["role"] not in ("positive","negative"):
            continue
        require(key not in blocked_keys,"Invalid row entered scientific review")
        require(fact["document_category"]=="scientific_articles",f"Scientific category mismatch: {key}")
        require(source["status"]=="DIAGNOSTIC_ONLY","Scientific page geometry unavailable")
        fs=[r for r in rows if r["category"]==3]
        require(bool(fs)==(sample["role"]=="positive"),"Scientific page class mismatch")
        pid=page_id(*key,h)
        pages.append({"page_id":pid,"shard":key[0],"row":key[1],"page_hash":h,
                      "pdf_sha256":source.get("pdf_sha256"),"role":sample["role"],
                      "formula_region_ids":[r["region_id"] for r in fs],
                      "source_identity":"NOT_EVALUATED","full_page_completeness":"NOT_EVALUATED"})
        for r in fs:
            regions.append({"region_id":r["region_id"],"page_id":pid,"region_index":r["region"],
                            "category":3,"geometry":"NOT_EVALUATED","semantic":"NOT_EVALUATED"})
    require(set(by_page)<=seen,"Unlinked region rows")
    require(seen==set(source_facts),"Unlinked source sample rows")
    require(len(seen)==100,"Sample count changed")
    require(Counter(p["role"] for p in pages)=={"positive":expected["positive_pages"],"negative":expected["negative_pages"]},"Scientific sample count changed")
    require(len(regions)==len(formula),"Formula review coverage mismatch")
    return {"revision":plan["revision"],"source_artifact":plan["source_artifact"],"scope":"DEVELOPMENT_ONLY",
            "pages":pages,"regions":regions,"quarantined_rows":quarantine,
            "source_roster_audit":source_audit,"source_confirmed_empty_pages":empty_pages,
            "rights":"NOT_EVALUATED","semantic_reference":"NOT_EVALUATED","adoption":"BLOCKED"}


def review_template(manifest):
    return {"manifest_sha256":digest(canonical(manifest)),"reviewer_id":"","independent_declaration":False,
            "reviewed_at":"","rights":{"decision":"NOT_EVALUATED","evidence_locator":"","scope":""},
            "pages":[{"page_id":p["page_id"],"source_identity":"NOT_EVALUATED","full_page_completeness":"NOT_EVALUATED","evidence_locator":""} for p in manifest["pages"]],
            "regions":[{"region_id":r["region_id"],"geometry":"NOT_EVALUATED","evidence_locator":""} for r in manifest["regions"]]}


def validate_records(records,expected,id_key,fields):
    require(isinstance(records,list),"Review records must be a list")
    ids=[r[id_key] for r in records]
    require(len(ids)==len(set(ids)) and set(ids)==set(expected),"Review identifiers missing, unknown or duplicate")
    status=Counter()
    for r in records:
        for field in fields:
            decision=r[field]
            require(decision in STATES,"Invalid review decision")
            if decision!="NOT_EVALUATED":
                require(isinstance(r.get("evidence_locator"),str) and r["evidence_locator"].strip(),"Review evidence locator required")
            status[field+":"+decision]+=1
    return status


def assess(manifest,review):
    require(review["manifest_sha256"]==digest(canonical(manifest)),"Review manifest digest mismatch")
    pages=validate_records(review["pages"],[p["page_id"] for p in manifest["pages"]],"page_id",("source_identity","full_page_completeness"))
    regions=validate_records(review["regions"],[r["region_id"] for r in manifest["regions"]],"region_id",("geometry",))
    rights=review["rights"]
    require(rights["decision"] in STATES,"Invalid rights status")
    if rights["decision"]!="NOT_EVALUATED":
        require(all(isinstance(rights.get(k),str) and rights[k].strip() for k in ("scope","evidence_locator")),"Rights scope/evidence required")
    any_review=any(not k.endswith(":NOT_EVALUATED") for k in list(pages)+list(regions)) or rights["decision"]!="NOT_EVALUATED"
    if any_review:
        require(isinstance(review["reviewer_id"],str) and review["reviewer_id"].strip(),"Reviewer ID required")
        require(review["independent_declaration"] is True,"Independent declaration required")
        stamp=datetime.fromisoformat(review["reviewed_at"])
        require(stamp.tzinfo is not None,"Review timestamp timezone required")
    all_pass=(pages["source_identity:PASS"]==len(manifest["pages"])
              and pages["full_page_completeness:PASS"]==len(manifest["pages"])
              and regions["geometry:PASS"]==len(manifest["regions"])
              and rights["decision"]=="PASS")
    return {"structural_review":"ALL_REQUIRED_DECLARATIONS_PASS" if all_pass else "INCOMPLETE_OR_NONPASS",
            "page_decisions":dict(pages),"region_decisions":dict(regions),"rights_declaration":rights["decision"],
            "reviewer_authentication":"NOT_EVALUATED","independent_evidence_verification":"NOT_EVALUATED",
            "geometry_development_reference":"BLOCKED_PENDING_INDEPENDENT_APPROVAL",
            "semantic_reference":"BLOCKED","final_holdout":"NOT_EVALUATED","detector_evaluation":"NOT_EVALUATED",
            "adoption":"BLOCKED","default_changed":False}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("--output-dir",type=Path,required=True)
    p.add_argument("--review",type=Path)
    p.add_argument("--source-root",type=Path,required=True)
    a=p.parse_args()
    plan=json.loads(PLAN.read_text())
    evidence=load_archive(a.archive,plan)
    from .source_replay import verify_sources
    manifest=build_manifest(evidence,plan,verify_sources(evidence,a.source_root))
    review=json.loads(a.review.read_text()) if a.review else review_template(manifest)
    result=assess(manifest,review)
    a.output_dir.mkdir(parents=True,exist_ok=False)
    for name,value in (("reference-manifest.json",manifest),("review-template.json",review_template(manifest)),("gate-result.json",result)):
        (a.output_dir/name).write_text(json.dumps(value,sort_keys=True,indent=2,allow_nan=False)+"\n")
    print(json.dumps({"manifest_sha256":digest(canonical(manifest)),"pages":len(manifest["pages"]),
                      "regions":len(manifest["regions"]),"quarantined_rows":len(manifest["quarantined_rows"]),
                      "source_roster_verified":len(manifest["source_roster_audit"]),
                      "source_confirmed_empty_pages":manifest["source_confirmed_empty_pages"],**result},sort_keys=True))


if __name__=="__main__":
    main()
