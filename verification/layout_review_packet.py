"""Local-only blind and comparison packets. Never commit generated source crops."""
import argparse,base64,html,json
from collections import defaultdict,Counter
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED
import pymupdf
from math_engine.source import canonical,digest,require,valid_box
from math_engine.layout_review import template,VERSION,CHECKS
from math_engine.forest_composition import leaves
from math_engine.packed_forest import frozen
from reader.glyph_evidence import integrate
from verification.full_local_corpus import PLAN as CORPUS,eligible_papers

PLAN=Path(__file__).resolve().parent/"rev04e05z_r1d44_fix04_local/review_plan.json"
STYLE="""body{font:15px/1.55 system-ui,sans-serif;max-width:1040px;margin:32px auto;padding:0 18px;color:#17212e;background:#fff}h1{font-size:28px}h2{font-size:21px;border-bottom:1px solid #ddd;padding-bottom:8px}section{border:1px solid #ddd;border-radius:10px;padding:18px;margin:24px 0;break-inside:avoid}img{max-width:100%;height:auto;border:1px solid #ddd}table{border-collapse:collapse;width:100%;font-size:13px}td,th{padding:6px 8px;border-bottom:1px solid #ddd;text-align:left}code{overflow-wrap:anywhere}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f4f6f8;padding:14px}small{color:#526171}.row{display:grid;grid-template-columns:1fr 1fr;gap:16px}.crop{position:relative;display:inline-block;max-width:100%}.crop svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}@media(max-width:700px){.row{grid-template-columns:1fr}}"""
def esc(s):return html.escape(str(s))
def page(title,body):
    return "<!doctype html><html lang='en'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>"+esc(title)+"</title><style>"+STYLE+"</style><h1>"+esc(title)+"</h1>"+body+"</html>"
def sha(p):return sha256(p.read_bytes()).hexdigest()
def json_file(p,obj):p.write_bytes(canonical(obj))
def crop(page,box,pad_x,pad_y,zoom):
    clip=pymupdf.Rect(max(0,box[0]-pad_x),max(0,box[1]-pad_y),min(page.rect.width,box[2]+pad_x),min(page.rect.height,box[3]+pad_y))
    require(valid_box(tuple(clip)),"Invalid crop")
    pix=page.get_pixmap(matrix=pymupdf.Matrix(zoom,zoom),clip=clip,alpha=False)
    require(pix.width>0 and pix.height>0,"Empty source crop")
    png=pix.tobytes("png")
    return png,{"clip":tuple(clip),"zoom":zoom,"pixel_origin":(pix.x,pix.y),"pixel_size":(pix.width,pix.height),"sha256":sha256(png).hexdigest()}
def union(boxes):
    return (min(b[0] for b in boxes),min(b[1] for b in boxes),max(b[2] for b in boxes),max(b[3] for b in boxes))
def overlay(asset,glyphs):
    w,h=asset["pixel_size"]
    ox,oy=asset["pixel_origin"]
    z=asset["zoom"]
    parts=[]
    for i,g in enumerate(glyphs,1):
        a,b,c,d=g["bbox"]
        x,y=a*z-ox,b*z-oy
        col=("#1559ad","#9b3d05","#006e62","#8a3cac")[(i-1)%4]
        parts.append(f"<rect x='{x:.2f}' y='{y:.2f}' width='{(c-a)*z:.2f}' height='{(d-b)*z:.2f}' fill='none' stroke='{col}' stroke-width='1.3'/><text x='{x:.2f}' y='{max(9,y-2):.2f}' fill='{col}' font-size='10' font-weight='bold'>{i}</text>")
    return f"<svg viewBox='0 0 {w} {h}'>"+"".join(parts)+"</svg>"
def pretty_tree(t,ids,depth=0):
    pre="  "*depth
    if t[0]=="LEAF":
        return pre+ids[t[1]]
    lines=[pre+t[1]]
    for name,items in t[2]:
        lines.append(pre+"  "+name+":")
        lines.extend(pretty_tree(i,ids,depth+2) for i in items)
    return "\n".join(lines)

def run(root,paths,out):
    plan=json.loads(PLAN.read_text())
    data={}
    for k,p in paths.items():
        require(sha(p)==plan["inputs"][k],"Pinned report drift: "+k)
        data[k]=json.loads(p.read_text())
    sources={r[0]:r for r in eligible_papers(json.loads(CORPUS.read_text()))}
    audit_pages={(p["cohort"],p["paper"],p["page"]):p for p in data["audit"]["pages"]}
    role_pages={(p["cohort"],p["paper"],p["page"]):p for p in data["role"]["pages"]}
    spatial={(p["paper"],p["page"]):p for p in data["spatial"]["pages"]}
    groups={}
    occurrences=0
    records=0
    for cohort in ("side","scope"):
        for p in data["composition"]["cohorts"][cohort]["pages"]:
            ident,n=p["paper"],p["page"]
            a=audit_pages[(cohort,ident,n)]
            q=role_pages[(cohort,ident,n)]
            for rec,ar,rr in zip(p["records"],a["records"],q["records"],strict=True):
                records+=1
                require(rec["candidate_id"]==ar["candidate_id"]==rr["candidate_id"] and rec["prior_forest_sha256"]==rr["prior_forest_sha256"] and ar["prior_packed_sha256"]==rr["prior_packed_sha256"],"Candidate drift")
                roots={h["id"]:frozen(h["tree"]) for h in rec["root_hypotheses"]}
                typed={(x["outer"],x["child"]):x for x in rr["relations"]}
                for row in ar["audit"]:
                    x,y=row["outer"],row["child"]
                    rel=typed[(x,y)]
                    require(digest(row)==rel["audit_sha256"] and digest(roots[x])==x and digest(roots[y])==y,"Relation drift")
                    new=[h for h in rr["new_hypotheses"] if h["alternative"]["alternative_id"]==rel["alternative_id"]]
                    require(len(new)==bool(rel["alternative_id"]),"Role alternative drift")
                    topologies={x:roots[x],y:roots[y]}
                    for h in new:
                        t=frozen(h["tree"])
                        require(digest(t)==h["id"] and leaves(t)==leaves(roots[x]),"Role source drift")
                        topologies[h["id"]]=t
                    key=(ident,n,x,y)
                    payload={"audit":row,"relation":rel,"topologies":topologies}
                    if key not in groups:
                        groups[key]={"payload":payload,"occurrences":[]}
                    require(canonical(groups[key]["payload"])==canonical(payload),"Duplicate case differs")
                    groups[key]["occurrences"].append({"candidate_id":rec["candidate_id"],"prior_forest_sha256":rec["prior_forest_sha256"],"refined_forest_sha256":rr["refined_forest_sha256"]})
                    occurrences+=1
    require(records==843 and occurrences==63 and len(groups)==17,"Review roster drift")
    dirs={k:out/k for k in ("blind","comparison")}
    for d in dirs.values():d.mkdir(parents=True,exist_ok=False)
    cases=[]
    comparisons=[]
    blind_sections=[]
    comparison_sections=[]
    # Stable neutral IDs; no label or priority derived from classifier.
    ordered=sorted(groups,key=lambda k:digest(k))
    ids={k:"C%02d"%(i+1) for i,k in enumerate(ordered)}
    bypage=defaultdict(list)
    for k in ordered:bypage[k[:2]].append(k)
    require(len(bypage)==3,"Source page roster drift")
    new_ids=set()
    for (ident,n),keys in sorted(bypage.items()):
        src=sources[ident]
        path=root/src[1]
        require(path.stat().st_size==src[5] and sha(path)==src[6],"Source PDF drift")
        with pymupdf.open(path) as doc:
            page_obj=doc[n-1]
            bundle=integrate(page_obj,src[6])
            require(bundle.id==spatial[(ident,n)]["bundle_sha256"],"Source bundle drift")
            raw={"R:"+g.id:g for g in bundle.raw}
            for k in keys:
                group=groups[k]
                payload=group["payload"]
                cid=ids[k]
                source_ids=sorted(payload["audit"]["source_ids"],key=lambda x:tuple(map(int,x[2:].split(":"))))
                require(set(source_ids)==leaves(payload["topologies"][k[2]]) and set(source_ids)<=raw.keys(),"Case source roster drift")
                glyphs=[{"source_id":v,"observed":raw[v].text,"bbox":raw[v].bbox,"origin":raw[v].origin,"size":raw[v].size,"font":raw[v].font} for v in source_ids]
                require(all(valid_box(g["bbox"]) for g in glyphs),"Invalid source geometry")
                box=union([g["bbox"] for g in glyphs])
                assets={}
                for tag,px,py,z in (("detail",5,5,6),("context",72,28,3)):
                    png,meta=crop(page_obj,box,px,py,z)
                    filename=cid+"_"+tag+".png"
                    (dirs["blind"]/filename).write_bytes(png)
                    assets[tag]={"file":filename,**meta}
                evidence=[cid+":detail",cid+":context"]+source_ids
                blind_case={"case_id":cid,"paper":ident,"page":n,"pdf_sha256":src[6],"bundle_sha256":bundle.id,"glyphs":glyphs,"assets":assets,"evidence_ids":evidence}
                cases.append(blind_case)
                labels={v:f"G{i} [{v}]" for i,v in enumerate(source_ids,1)}
                table="<table><thead><tr><th>Index / source ID</th><th>Observed character</th><th>Font</th><th>Origin / size (pt)</th></tr></thead><tbody>"
                for i,g in enumerate(glyphs,1):
                    table+=f"<tr><td>G{i} <code>{esc(g['source_id'])}</code></td><td>{esc(g['observed'])}</td><td>{esc(g['font'])}</td><td>{esc(tuple(round(v,3) for v in g['origin']))} / {g['size']:.3f}</td></tr>"
                table+="</tbody></table>"
                detail=assets["detail"]["file"]
                context=assets["context"]["file"]
                blind_sections.append((cid,f"<section><h2>{cid} · {ident} p.{n}</h2><p>Original context</p><img src='{context}'><div class='row'><div><p>Original detail</p><img src='{detail}'></div><div><p>Indexed API bounding boxes (not ground truth)</p><div class='crop'><img src='{detail}'>"+overlay(assets["detail"],glyphs)+"</div></div></div>"+table+"<p><small>Record an independent ordered structure or abstain in blind_response.json. Check surrounding scope and any ambiguous marks.</small></p></section>"))
                hypotheses=[]
                cards=[]
                for i,(tid,t) in enumerate(sorted(payload["topologies"].items()),1):
                    hid=f"{cid}-H{i}"
                    hypotheses.append({"hypothesis_id":hid,"topology_sha256":tid,"tree":t})
                    if tid not in k[2:]:new_ids.add((ident,n,tid))
                    cards.append(f"<h3>{hid}</h3><pre>{esc(pretty_tree(t,labels))}</pre>")
                comparisons.append({"case_id":cid,"blind_case_sha256":digest(blind_case),"hypothesis_ids":[h["hypothesis_id"] for h in hypotheses],"hypotheses":hypotheses,"occurrences":group["occurrences"],"evidence_ids":evidence+[h["hypothesis_id"] for h in hypotheses]})
                comparison_sections.append((cid,f"<section><h2>{cid} · {ident} p.{n}</h2><p>Refer to the locked blind-stage source evidence. The hypotheses are in deterministic hash order, not ranked.</p>"+"".join(cards)+"<p>Record extraction, attachment, scope, overlay role, and ambiguity checks with evidence IDs. A pair-local preference is not whole-equation admission.</p></section>"))
        require(sha(path)==src[6],"PDF changed")
    require(len(new_ids)==2,"Overlay topology roster drift")
    cases.sort(key=lambda x:x["case_id"])
    comparisons.sort(key=lambda x:x["case_id"])
    blind={"version":VERSION,"stage":"BLIND","revision":plan["revision"],"cases":cases}
    comp={"version":VERSION,"stage":"COMPARISON","revision":plan["revision"],"blind_manifest_sha256":digest(blind),"cases":comparisons}
    for tag,manifest,sections in (("blind",blind,blind_sections),("comparison",comp,comparison_sections)):
        d=dirs[tag]
        json_file(d/"manifest.json",manifest)
        json_file(d/"response_template.json",template(manifest))
        instructions=("Do not open the comparison packet before completing and locking this response. Rendered PDF excerpts and API observations are evidence, not labels." if tag=="blind" else "Open only after locking the blind response. Record its SHA-256 as blind_response_sha256. Preserve UNKNOWN when evidence is insufficient.")
        (d/"index.html").write_text(page("R1D44-FIX04 · "+tag.title()+" review",f"<p>{instructions}</p><p>Manifest SHA-256: <code>{digest(manifest)}</code></p>"+"".join(v for _,v in sorted(sections))),encoding="utf-8")
        zip_path=out/(tag+"_review.zip")
        with ZipFile(zip_path,"w",ZIP_DEFLATED) as z:
            for f in sorted(d.iterdir()):z.write(f,f.name)
    result={"revision":plan["revision"],"records":records,"distinct_cases":len(cases),"conflict_occurrences":occurrences,"distinct_overlay_topologies":len(new_ids),"source_pages":len(bypage),"rendered_crops":2*len(cases),"blind_manifest_sha256":digest(blind),"comparison_manifest_sha256":digest(comp),"blind_zip_sha256":sha(out/"blind_review.zip"),"comparison_zip_sha256":sha(out/"comparison_review.zip"),"independent_review":"NOT_EVALUATED","semantic_admission":"BLOCKED","source_text_export_to_repository":False,"raw_pdf_export_to_repository":False,"default_changed":False}
    json_file(out/"result.json",result)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    for k in ("role","audit","composition","spatial"):p.add_argument(k,type=Path)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    a.output.mkdir(parents=True,exist_ok=False)
    print(json.dumps(run(a.root,{k:getattr(a,k) for k in ("role","audit","composition","spatial")},a.output),sort_keys=True))
if __name__=="__main__":main()
