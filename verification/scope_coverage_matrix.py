"""Resume a read-only whole-corpus coverage audit from frozen R1D46 inputs."""
import argparse,json
from collections import Counter,defaultdict
from pathlib import Path
from time import monotonic
from zipfile import ZipFile
import pymupdf
from math_engine.source import canonical,digest,require
from math_engine.scope_coverage_audit import audit_page
from math_engine.evidence_fusion import FusionIndex
from math_engine.observation_graph import build
from math_engine.recursive_scope import rid
from reader.glyph_evidence import integrate
from reader.spatial_observation_bridge import bridge
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers
from verification.spatial_graph_matrix import PLAN as SPATIAL
from verification.page_ir_matrix import GROUPS
from verification.packed_corpus_matrix import PLAN as PACKED,sha,load,read,write
OPERATOR_PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d32_local/operator_plan.json"

def run_page(prior,src,args,cp,pinned,operators,rules):
    ident,n=prior["paper"],prior["page"]
    fn=f"{ident}-{n:04d}.json"
    t=load(cp,"triage/"+fn,args.matrix_context)
    l=load(cp,"layout/"+fn,args.matrix_context)
    require(digest(t)==l["triage_sha256"] and digest(l["candidates"])==l["candidate_evidence_sha256"]==prior["layout"]["candidate_evidence_sha256"],"Prior candidate evidence drift")
    require({k:v for k,v in t.items() if k!="retained"}=={k:v for k,v in prior.items() if k!="layout"},"Prior triage drift")
    path=args.root/src[1]
    pdf=src[6]
    require(path.stat().st_size==src[5] and sha(path)==pdf==prior["pdf_sha256"],"PDF identity drift")
    with pymupdf.open(path) as doc:
        bundle=integrate(doc[n-1],pdf)
        inp=bridge(bundle,rules)
        graph=build(inp,rules)
        require(inp.bundle_id==l["bundle_sha256"] and digest(graph)==l["graph_sha256"]==prior["layout"]["graph_sha256"],"Graph drift")
        raw={"R:"+g.id:g for g in bundle.raw}
        index=FusionIndex(inp,graph)
        def records():
            for q,old in zip(t["retained"],l["candidates"],strict=True):
                require(q["candidate_id"]==old["candidate_id"],"Candidate roster drift")
                fused=index.fuse(q["candidate_id"],q["bbox_1000"],q["glyph_refs"])
                require(digest(fused)==old["fused_sha256"],"Fusion replay drift")
                yield fused
        result=audit_page(raw,records(),operators,pinned)
    require(sha(path)==pdf and len(result["candidates"])==prior["retained_count"],"Page roster drift")
    return {"paper":ident,"page":n,"pdf_sha256":pdf,"base_candidate_evidence_sha256":l["candidate_evidence_sha256"],**result}

def merge(matrix,output,ctx):
    total=Counter(); groups={};rows=[]
    expected={(p["paper"],p["page"]):p for p in matrix["pages"]}
    require(len(expected)==len(matrix["pages"])==316,"Matrix roster drift")
    for group,ids in GROUPS.items():
        c=Counter()
        for key,prior in expected.items():
            ident,n=key
            if ident not in ids:continue
            path=output/f"{ident}-{n:04d}.json"
            if not path.exists():continue
            row=read(path,ctx,key)
            require(row["pdf_sha256"]==prior["pdf_sha256"] and row["base_candidate_evidence_sha256"]==prior["layout"]["candidate_evidence_sha256"],"Merge identity drift")
            require(len(row["candidates"])==row["counts"].get("candidates",0)==prior["retained_count"],"Merge candidate drift")
            require(len(row["anchors"])==row["counts"].get("page_operator_anchors",0),"Merge anchor drift")
            c.update(row["counts"]);c["pages"]+=1
            rows.append({"paper":ident,"page":n,"counts":row["counts"],"checkpoint_sha256":digest(row)})
        groups[group]=dict(c);total.update(c)
    complete=total["pages"]==316 and total["candidates"]==40486
    return {"revision":"R1D46-FIX04-SCOPE-COVERAGE","context":ctx,"totals":dict(total),"groups":groups,"pages":rows,
            "coverage_scan_complete":complete,"target_pages":316,"target_candidates":40486,
            "scope_completeness":"UNKNOWN","operator_operand_scope":"NOT_EVALUATED","semantic_ast":"BLOCKED",
            "structure_accuracy":"NOT_EVALUATED","default_changed":False}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("root","matrix","checkpoints","scope","output"):p.add_argument(k,type=Path)
    p.add_argument("--group",choices=GROUPS);p.add_argument("--paper")
    p.add_argument("--limit",type=int,default=4);p.add_argument("--seconds",type=int,default=22)
    p.add_argument("--merge",type=Path)
    a=p.parse_args()
    plan=json.loads(PACKED.read_text())
    for k in ("matrix","checkpoints","scope"):
        require(sha(getattr(a,k))==plan["inputs"][k],"Pinned input drift "+k)
    matrix=json.loads(a.matrix.read_text());a.matrix_context=matrix["context"]
    require(matrix["base_layout_complete"] and len(matrix["pages"])==316,"Matrix roster drift")
    sources={r[0]:r for r in eligible_papers(json.loads(CORPUS.read_text()))}
    rules=json.loads(SPATIAL.read_text())["rules"]
    operators=json.loads(OPERATOR_PLAN.read_text())["operators"]
    pinned=defaultdict(set)
    for page in json.loads(a.scope.read_text())["pages"]:
        for rec in page["records"]:
            for o in rec["operator_components"]:
                pinned[(page["paper"],page["page"])].add(rid(o["operator_ref"]))
    require(len(pinned)==30,"Frozen operator pages drift")
    source=Path(__file__).resolve().parent.parent
    code={str(f.relative_to(source)):sha(f) for d in ("math_engine","reader") for f in (source/d).glob("*.py")}
    ctx=digest((plan,code,sha(Path(__file__)),sha(CORPUS),sha(SPATIAL),sha(OPERATOR_PLAN),pymupdf.VersionBind))
    a.output.mkdir(parents=True,exist_ok=True)
    if a.merge:
        result=merge(matrix,a.output,ctx)
        with a.merge.open("xb") as f:f.write(canonical(result))
        print(json.dumps({k:v for k,v in result.items() if k!="pages"},sort_keys=True));return
    require(a.group is not None or a.paper in sources,"Group/paper required")
    require(a.limit>0 and a.seconds>0,"Invalid batch budget")
    start=monotonic();count=0
    with ZipFile(a.checkpoints) as cp:
        for prior in matrix["pages"]:
            key=(prior["paper"],prior["page"]);ident,n=key
            if a.paper and ident!=a.paper:continue
            if a.group and ident not in GROUPS[a.group]:continue
            path=a.output/f"{ident}-{n:04d}.json"
            if path.exists():read(path,ctx,key);continue
            if count>=a.limit or monotonic()-start>=a.seconds:return
            row=run_page(prior,sources[ident],a,cp,pinned[key],operators,rules)
            write(path,ctx,row);count+=1
            print(json.dumps({"paper":ident,"page":n,"counts":row["counts"]},sort_keys=True),flush=True)

if __name__=="__main__":main()
