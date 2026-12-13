"""Repair disconnected script hypotheses without expanding fraction/root scope."""
from collections import defaultdict
from statistics import median
from verification.layout_composition import compose,region,refs,membership
from verification.script_composition import normalize
from verification.algorithm_search.math_structure import glyph_role
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require

SCRIPTS={"SUPERSCRIPT","SUBSCRIPT","SCRIPT_LAYOUT"}
ROOTS=set("√∛∜")
def height(g):
    return g.bbox[3]-g.bbox[1]

def split_slot(values,gm,c):
    gs=sorted((gm[r] for r in refs(values)),key=lambda g:(g.bbox[0],g.ref))
    require(bool(gs),"Empty script slot")
    threshold=c["gap_height"]*median(height(g) for g in gs)
    groups=[]
    right=None
    for g in gs:
        if right is None or g.bbox[0]-right>threshold:
            groups.append([])
            right=g.bbox[2]
        groups[-1].append(g.ref)
        right=max(right,g.bbox[2])
    return groups

def script_slots(r):
    if r["kind"]=="SCRIPT_LAYOUT":
        return [("SUPERSCRIPT",r["slots"]["upper"]),("SUBSCRIPT",r["slots"]["lower"])]
    return [(r["kind"],r["slots"]["script"])]

def diagnose(r,gm,c):
    if r["kind"] not in SCRIPTS:
        return None
    base=tuple(r["slots"]["base"][0])
    parts=[{"kind":k,"fragments":split_slot(v,gm,c)} for k,v in script_slots(r)]
    return {"base_ref":base,"base_role":glyph_role(gm[base].text),"radical_base":gm[base].text in ROOTS,
            "disconnected":any(len(x["fragments"])>1 for x in parts),"slots":parts}

def anchors(part,kind,gm,c):
    members=refs(part)
    gs=[gm[r] for r in members]
    x=min(g.bbox[0] for g in gs)
    h=median(height(g) for g in gs)
    y=median(g.origin[1] for g in gs)
    out=[]
    for r,g in gm.items():
        if r in members or (glyph_role(g.text) not in ("symbol","digit","close") and g.text!="∂"):
            continue
        H=height(g)
        dy=(y-g.origin[1])*(1 if kind=="SUBSCRIPT" else -1)
        gap=x-g.bbox[2]
        if h<=c["size_ratio"]*H and c["min_shift"]*H<=dy<=c["max_shift"]*H and x>=g.bbox[0] and c["min_gap"]*H<=gap<=c["max_gap"]*H:
            out.append(r)
    same=[r for r in out if all(x[:2]==r[:2] for x in members)]
    return sorted(same or out)

def universe_of(old):
    def flatten(n):
        return [tuple(g) for s in n["slots"].values() for g in s["glyph_leaves"]]+[g for s in n["slots"].values() for c in s["children"] for g in flatten(c)]
    leaves=[g for n in old["forest"] for g in flatten(n)]+[tuple(g) for g in old["residual_glyph_refs"]]
    require(len(leaves)==len(set(leaves))==old["source_glyph_count"],"Prior leaf drift")
    return set(leaves)

def repair(old,glyphs,c):
    u=universe_of(old)
    prior=compose(u,old["regions"],old["evidence_only"])
    require(all(canonical(old[k])==canonical(v) for k,v in prior.items()),"Prior composition drift")
    before={r["id"] for r in old["regions"]}-set(old["unresolved_region_ids"])
    unresolved=set(old["unresolved_region_ids"])
    if not unresolved:
        return {"candidate_id":old["candidate_id"],"prior_sha256":digest(canonical(old)),"audit":[],"repairs":[],"rollback":False,
                "newly_retained_prior_ids":[],"retained_rebuilt_ids":[],"original_retained_count":len(before),**prior}
    require(u<=glyphs.keys(),"Missing native glyph")
    gm={r:glyphs[r] for r in u}
    by_id={r["id"]:r for r in old["regions"]}
    d={i:diagnose(by_id[i],gm,c) for i in sorted(unresolved)}
    audit=[]
    for a in old["conflicts"]:
        left,right=by_id[a["left"]],by_id[a["right"]]
        audit.append({**a,"left_kind":left["kind"],"right_kind":right["kind"],
                      "shared_refs":sorted(membership(left)&membership(right)),
                      "left_diagnosis":d[left["id"]],"right_diagnosis":d[right["id"]]})
    replacements={i for i,x in d.items() if x and (x["radical_base"] or x["disconnected"])}
    evidence=list(old["evidence_only"])
    kept=[r for r in old["regions"] if r["id"] not in replacements]
    def key(r):
        return canonical([r["kind"],r["slots"]])
    known={key(r):r for r in kept}
    new=[]
    repairs=[]
    for i in sorted(replacements):
        info=d[i]
        evidence.append({"kind":"SUPERSEDED_SCRIPT_HYPOTHESIS","original_region":by_id[i],"diagnosis":info})
        for s in info["slots"]:
            for part in s["fragments"]:
                options=anchors(part,s["kind"],gm,c)
                x={"old_region_id":i,"kind":s["kind"],"fragment_refs":part,"anchor_options":options,"new_region_id":None,
                   "status":"NO_LOCAL_ANCHOR" if not options else "AMBIGUOUS_ANCHOR" if len(options)>1 else "REBUILT"}
                if len(options)==1:
                    r=region(s["kind"],{"base":options,"script":part},{"repaired_from":i},u)
                    k=key(r)
                    if k not in known:
                        known[k]=r
                        new.append(r)
                    x["new_region_id"]=known[k]["id"]
                repairs.append(x)
    # Normalize rebuilt pairs only, so an unchanged retained region is never
    # silently replaced. Cross-group overlap is handled by the same composer.
    normalized,links,abstentions=normalize(u,new)
    after=compose(u,kept+normalized,evidence)
    retained={r["id"] for r in after["regions"]}-set(after["unresolved_region_ids"])
    rollback=not before<=retained
    final=prior if rollback else after
    actual={r["id"] for r in final["regions"]}-set(final["unresolved_region_ids"])
    require(before<=actual,"Previously retained region lost")
    return {"candidate_id":old["candidate_id"],"prior_sha256":digest(canonical(old)),"audit":audit,"repairs":repairs,
            "repair_normalization_links":links,"repair_normalization_abstentions":abstentions,"rollback":rollback,
            "attempted_lost_ids":sorted(before-retained),"newly_retained_prior_ids":sorted((actual&set(by_id))-before),
            "retained_rebuilt_ids":sorted(actual-set(by_id)),"original_retained_count":len(before),**final}
