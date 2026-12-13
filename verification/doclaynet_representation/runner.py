"""Inspect source representation without correcting or promoting the original annotation."""
import argparse
import hashlib
import json
import logging
import re
from collections import Counter
from pathlib import Path

from verification.doclaynet_acquisition.runner import download
from verification.doclaynet_audit.runner import bounds_diagnostics,require,resolve,rows
from verification.doclaynet_alignment.runner import PLAN as SHARD_PLAN
from verification.doclaynet_characters.runner import compact
from verification.doclaynet_cross_engine.runner import inspect as previous_inspect,primary_data,alternative_bag,aggregate
from verification.doclaynet_cross_engine.pdfminer_adapter import extract

PLAN=Path(__file__).resolve().parents[1]/"rev04e05z_r1d12/source_plan.json"
COMMANDS={"alpha":"α","beta":"β","gamma":"γ","delta":"δ","epsilon":"ε","theta":"θ","lambda":"λ",
          "mu":"μ","nu":"ν","pi":"π","rho":"ρ","sigma":"σ","tau":"τ","phi":"φ","chi":"χ",
          "psi":"ψ","omega":"ω","Gamma":"Γ","Delta":"Δ","Theta":"Θ","Lambda":"Λ","Pi":"Π",
          "Sigma":"Σ","Phi":"Φ","Psi":"Ψ","Omega":"Ω","times":"×","cdot":"·","pm":"±",
          "leq":"≤","geq":"≥","neq":"≠","infty":"∞","partial":"∂","nabla":"∇"}
TOKEN=re.compile(r"\\([A-Za-z]+)|\\(.)|([{}_^\u0024])",re.DOTALL)


def wrapper(text):
    t=text.strip()
    for start,end,label in (("$$","$$","DOUBLE_DOLLAR"),("$","$","DOLLAR"),(r"\(",r"\)","ESCAPED_PAREN"),(r"\[",r"\]","ESCAPED_BRACKET")):
        if t.startswith(start) and t.endswith(end) and len(t)>len(start)+len(end):
            body=t[len(start):-len(end)]
            # Deliberately reject nested/multiple math wrappers rather than guess.
            if re.search(r"(?<!\\)\$|\\[()\[\]]",body):
                return None,t
            return label,body
    return None,t


def project(text):
    kind,body=wrapper(text)
    metrics=Counter(cells=1)
    metrics["control_words"]=len(re.findall(r"\\[A-Za-z]+",text))
    for name,char in (("dollar","$"),("open_brace","{"),("close_brace","}"),("underscore","_"),("caret","^")):
        metrics[name+"_occurrences"]=text.count(char)
    if kind is None:
        return compact(text),metrics
    metrics["wrapped_cells"]=1
    metrics["wrapper:"+kind]=1
    def replace(m):
        command,escaped,punctuation=m.groups()
        if command is not None:
            if command in COMMANDS:
                metrics["known_commands"]+=1
                return COMMANDS[command]
            metrics["unknown_commands"]+=1
            return m.group()
        if escaped is not None:
            return m.group()
        return "" if punctuation in "{}_^" else m.group()
    return compact(TOKEN.sub(replace,body)),metrics


def bag_delta(raw,projected,page):
    old=sum((raw-page).values())
    new=sum((projected-page).values())
    return {"raw_deficit":old,"projected_deficit":new,"deficit_reduction":max(0,old-new),
            "deficit_increase":max(0,new-old)}


def representation(group,a,b):
    raw=Counter()
    projected=Counter()
    counts=Counter()
    for cell in group:
        text=cell["text"]
        result,m=project(text)
        raw.update(compact(text))
        projected.update(result)
        counts.update(m)
    counts["raw_codepoints"]=sum(raw.values())
    counts["projected_codepoints"]=sum(projected.values())
    counts["removed_codepoints"]=sum((raw-projected).values())
    counts["added_codepoints"]=sum((projected-raw).values())
    require(counts["raw_codepoints"]-counts["removed_codepoints"]+counts["added_codepoints"]==counts["projected_codepoints"],"Projection accounting")
    return {"lexical":dict(counts),"primary":None if a is None else bag_delta(raw,projected,a),
            "alternative":None if b is None else bag_delta(raw,projected,b)}


def inspect(row):
    out=previous_inspect(row)
    prior,a,_=primary_data(row)
    b=None
    try:
        alt,glyphs=extract(row["pdf"])
        if alt["status"] in ("TEXT_AVAILABLE","NO_TEXT"):
            b=alternative_bag(glyphs)
    except Exception:
        pass
    require(len(out["regions"])==len(row["pdf_cells"]),"Region alignment mismatch")
    for record,group in zip(out["regions"],row["pdf_cells"]):
        rep=representation(group,a,b)
        require(rep["lexical"]["raw_codepoints"]==record["source_codepoints"],"Source count mismatch")
        for key in ("primary","alternative"):
            d=rep[key]
            require((None if d is None else d["raw_deficit"])==record[key+"_deficit"],"Parser replay mismatch")
        record["representation"]=rep
    return out


def representation_summary(records):
    totals={}
    for r in records:
        key=r["role"]+":"+r["pdf_cohort"]+":"+("formula" if r["category"]==3 else "other")
        c=totals.setdefault(key,Counter())
        c["regions"]+=1
        rep=r["representation"]
        c.update(rep["lexical"])
        c["wrapped_regions"]+=bool(rep["lexical"].get("wrapped_cells"))
        for engine in ("primary","alternative"):
            d=rep[engine]
            if d is not None:
                c[engine+"_evaluated_regions"]+=1
                for k,n in d.items():
                    c[engine+"_"+k]+=n
    for c in totals.values():
        require(c["wrapped_cells"]<=c["cells"],"Wrapper count exceeds cells")
        for engine in ("primary","alternative"):
            require(c[engine+"_raw_deficit"]-c[engine+"_deficit_reduction"]+c[engine+"_deficit_increase"]==c[engine+"_projected_deficit"],"Deficit accounting mismatch")
    return {k:dict(v) for k,v in totals.items()}


def run(root):
    import pyarrow.parquet as pq
    from importlib.metadata import version
    require(version("pdfminer.six")=="20260107","Alternative parser version mismatch")
    logging.getLogger("pdfminer").setLevel(logging.CRITICAL)
    plan=json.loads(PLAN.read_text())
    prev=json.loads(SHARD_PLAN.read_text())
    root.mkdir(parents=True,exist_ok=False)
    samples=[]
    records=[]
    counts=Counter()
    statuses=Counter()
    alternative_status=Counter()
    seen=set()
    shards=[]
    quarantine=[]
    for s,spec in enumerate(prev["shards"]):
        require(spec["path"].startswith("data/train-"),"Non-training data forbidden")
        path=root/Path(spec["path"]).name
        size=download(resolve(prev["source"],spec),path,spec["sha256"],spec["bytes"])
        require(size==spec["bytes"],"Byte count changed")
        parquet=pq.ParquetFile(path)
        roles={}
        for row in rows(parquet,["metadata","category_id"]):
            m=row["metadata"]
            if m["doc_category"]=="scientific_articles":
                roles.setdefault(m["page_hash"],set()).add(3 in row["category_id"])
        invalid=0
        for idx,row in enumerate(rows(parquet,["metadata","category_id","bboxes","segmentation","pdf_cells","pdf"])):
            m=row["metadata"]
            problems=bounds_diagnostics(row)
            invalid+=bool(problems)
            if problems:
                quarantine.append({"shard":spec["path"],"row":idx,"page_hash":m["page_hash"],
                                   "pdf_sha256":hashlib.sha256(row["pdf"]).hexdigest() if isinstance(row["pdf"],bytes) else None,
                                   "issues":problems,"status":"QUARANTINED_NOT_ADOPTED"})
            role="positive" if 3 in row["category_id"] else "negative"
            targets=[]
            if m["doc_category"]=="scientific_articles" and not problems and len(roles.get(m["page_hash"],()))==1 and m["page_hash"] not in seen and counts[role]<30:
                targets.append(role)
                seen.add(m["page_hash"])
                counts[role]+=1
            if s==0 and idx<40:
                targets.append("prior_shard_diagnostic")
            for target in targets:
                entry=inspect(row)
                statuses[entry["primary"]["status"]]+=1
                alternative_status[entry["alternative"]["status"]]+=1
                for r in entry.pop("regions"):
                    identity=[spec["path"],idx,m["page_hash"],r["region"]]
                    r.update(shard=spec["path"],row=idx,page_hash=m["page_hash"],role=target,
                             region_id=hashlib.sha256(json.dumps(identity,separators=(",",":")).encode()).hexdigest())
                    records.append(r)
                samples.append({"shard":spec["path"],"row":idx,"role":target,**entry})
        require(invalid==spec["expected_invalid_rows"],"Prior invalid row count changed")
        shards.append({"path":spec["path"],"sha256":spec["sha256"],"bytes_verified":size,"invalid_rows":invalid})
        path.unlink()
    require(counts=={"positive":30,"negative":30},"Prior sample count changed")
    require(statuses=={"DIAGNOSTIC_ONLY":93,"BLOCKED":7},"Prior PDF status changed")
    require(len(records)==945 and len({r["region_id"] for r in records})==945,"Prior region count/identity uniqueness")
    summary=aggregate(records)
    f=summary["positive:DIAGNOSTIC_ONLY:formula"]
    require(f["regions"]==84 and f["cells"]==3056 and f["primary_deficit"]==2656,"Primary formula replay changed")
    require(f["paired_common_deficit"]==2656 and f["paired_alternative_only_deficit"]==38,"R1D11 paired replay mismatch")
    require(len(quarantine)==39,"Quarantine count mismatch")
    representation=representation_summary(records)
    require(representation["positive:DIAGNOSTIC_ONLY:formula"]["raw_codepoints"]==7684,"Raw source denominator drift")
    return {"quarantine":quarantine,"representation_summary":representation,"revision":plan["revision"],"plan_sha256":hashlib.sha256(PLAN.read_bytes()).hexdigest(),
            "engine_versions":{"pymupdf":version("PyMuPDF"),"pdfminer.six":version("pdfminer.six")},
            "shards":shards,"samples":samples,"region_records":records,"summary":summary,
            "primary_status":dict(statuses),"alternative_status":dict(alternative_status),
            "prior_replay":"PASS_COUNTS_ONLY","adoption":"BLOCKED","detector_evaluation":"NOT_EVALUATED",
            "holdout":"NOT_EVALUATED","independent_review":"PENDING","rights":"PENDING","default_changed":False,
            "limitations":["Independent parser implementation, not independent gold.",
                           "Character bags do not establish glyph correspondence or semantic equivalence.",
                           "CID placeholders excluded from alternative counts, recorded separately.",
                           "Geometry comparison excludes crop-origin and unsupported pages; conditioned on annotation.",
                           "Lexical projection is not a TeX parser, cannot establish mathematical equivalence and is not a correction.",
                           "No archived per-page identity comparison; transitive dependency versions not frozen."]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("temporary_root",type=Path)
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    report=run(a.temporary_root)
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(report,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in report.items() if k not in ("samples","region_records","quarantine")},sort_keys=True,allow_nan=False))


if __name__=="__main__":
    main()
