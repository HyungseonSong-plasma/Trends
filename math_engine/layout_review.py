"""Review intake validation. A valid submission is NOT an admission or proof of independence."""
from .source import digest,require,is_sha

VERSION="1.0"
STATUS={"PASS","FAIL","UNKNOWN","NOT_EVALUATED","NOT_APPLICABLE"}
CHECKS=("extraction","attachment","scope","overlay_role","ambiguity")
def roster(manifest):
    require(manifest["version"]==VERSION,"Review version drift")
    require(manifest["stage"] in ("BLIND","COMPARISON"),"Unknown stage")
    rows={c["case_id"]:c for c in manifest["cases"]}
    require(len(rows)==len(manifest["cases"]) and bool(rows),"Case roster invalid")
    return rows

def identity(manifest,response,stage):
    rows=roster(manifest)
    require(manifest["stage"]==stage and response["stage"]==stage and response["version"]==VERSION,"Response stage/version drift")
    require(response["manifest_sha256"]==digest(manifest),"Manifest mismatch")
    require(isinstance(response["reviewer"],str) and bool(response["reviewer"].strip()),"Missing reviewer")
    require(response["declaration"]=="INDEPENDENT_HUMAN_REVIEW","Actual review declaration required; synthetic not accepted")
    answers={a["case_id"]:a for a in response["answers"]}
    require(len(answers)==len(response["answers"]) and answers.keys()==rows.keys(),"Response roster mismatch")
    for k,a in answers.items():
        require(a["case_sha256"]==digest(rows[k]),"Case mismatch")
    return rows,answers

def evidence_list(e,allowed):
    require(isinstance(e,list) and len(e)==len(set(e)) and all(isinstance(x,str) for x in e) and set(e)<=allowed,"Unknown or duplicate evidence ID")

def validate_blind(manifest,response):
    rows,answers=identity(manifest,response,"BLIND")
    for k,a in answers.items():
        c=rows[k]
        require(a["status"] in ("PROPOSED","UNKNOWN","NOT_EVALUATED"),"Invalid blind status")
        evidence_list(a["evidence_ids"],set(c["evidence_ids"]))
        require(isinstance(a["notes"],str),"Missing notes")
        if a["status"]=="PROPOSED":
            require(isinstance(a["ordered_structure"],str) and bool(a["ordered_structure"].strip()) and bool(a["evidence_ids"]),"Missing independent structure/evidence")
        else:
            require(a["ordered_structure"] is None,"Abstention cannot assert structure")
    return digest(response)

def validate_comparison(blind_manifest,blind,manifest,response):
    blind_sha=validate_blind(blind_manifest,blind)
    rows,answers=identity(manifest,response,"COMPARISON")
    require(manifest["blind_manifest_sha256"]==digest(blind_manifest) and response["blind_response_sha256"]==blind_sha and response["reviewer"]==blind["reviewer"],"Blind response binding drift")
    require(rows.keys()==roster(blind_manifest).keys(),"Comparison case roster drift")
    for k,a in answers.items():
        c=rows[k]
        require(c["blind_case_sha256"]==digest(roster(blind_manifest)[k]),"Blind case binding drift")
        require(set(a["checks"])==set(CHECKS),"Incomplete dimensional review")
        for name,check in a["checks"].items():
            require(check["status"] in STATUS,"Invalid check status")
            evidence_list(check["evidence_ids"],set(c["evidence_ids"]))
            require(isinstance(check["notes"],str),"Missing check notes")
            if check["status"] in ("PASS","FAIL","NOT_APPLICABLE"):
                require(bool(check["evidence_ids"]) and bool(check["notes"].strip()),"Assessment requires evidence and rationale")
        require(a["decision"] in ("PREFER_HYPOTHESIS","REJECT_ALL","UNKNOWN","NOT_EVALUATED"),"Invalid decision")
        if a["decision"]=="PREFER_HYPOTHESIS":
            require(a["hypothesis_id"] in c["hypothesis_ids"] and a["checks"]["extraction"]["status"]=="PASS" and a["checks"]["attachment"]["status"]=="PASS" and a["checks"]["overlay_role"]["status"] in ("PASS","NOT_APPLICABLE") and a["checks"]["scope"]["status"]=="PASS" and a["checks"]["ambiguity"]["status"]=="PASS","Preference without required review")
        else:
            require(a["hypothesis_id"] is None,"Unselected decision has hypothesis")
        require(isinstance(a["notes"],str) and (a["decision"] in ("UNKNOWN","NOT_EVALUATED") or bool(a["notes"].strip())),"Missing decision rationale")
    # Review is pair-local, not an independent whole-equation ValidationReport.
    return {"status":"INTAKE_VALIDATED_ONLY","blind_response_sha256":blind_sha,"comparison_response_sha256":digest(response),"cases":len(rows),"semantic_admission":"BLOCKED","reviewer_authenticity":"NOT_VERIFIED"}

def template(manifest):
    stage=manifest["stage"]
    rows=roster(manifest)
    r={"version":VERSION,"stage":stage,"manifest_sha256":digest(manifest),"reviewer":"","declaration":None,"answers":[]}
    if stage=="COMPARISON":
        r["blind_response_sha256"]=None
    for k,c in sorted(rows.items()):
        a={"case_id":k,"case_sha256":digest(c),"notes":""}
        if stage=="BLIND":
            a.update(status="NOT_EVALUATED",ordered_structure=None,evidence_ids=[])
        else:
            a.update(decision="NOT_EVALUATED",hypothesis_id=None,checks={k:{"status":"NOT_EVALUATED","evidence_ids":[],"notes":""} for k in CHECKS})
        r["answers"].append(a)
    return r
