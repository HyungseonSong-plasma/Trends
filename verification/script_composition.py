"""Normalize compatible upper/lower scripts before strict layout composition."""
from collections import defaultdict
from verification.layout_composition import compose,region,refs,membership
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require

def normalize(universe,regions):
    by_base=defaultdict(list)
    for r in regions:
        if r["kind"] in ("SUPERSCRIPT","SUBSCRIPT"):
            require(set(r["slots"])=={"base","script"},"Invalid script slots")
            base=refs(r["slots"]["base"])
            if len(base)==1:
                by_base[next(iter(base))].append(r)
    replaced=set()
    merged=[]
    links=[]
    abstentions=[]
    for base,rs in sorted(by_base.items()):
        upper=[r for r in rs if r["kind"]=="SUPERSCRIPT"]
        lower=[r for r in rs if r["kind"]=="SUBSCRIPT"]
        if not upper or not lower:
            continue
        if len(upper)!=1 or len(lower)!=1:
            abstentions.append({"base":base,"reason":"COMPETING_SCRIPT_REGIONS","original_ids":sorted(r["id"] for r in rs)})
            continue
        u,l=upper[0],lower[0]
        a,z=refs(u["slots"]["script"]),refs(l["slots"]["script"])
        if a&z:
            abstentions.append({"base":base,"reason":"SHARED_SCRIPT_GLYPHS","original_ids":sorted([u["id"],l["id"]])})
            continue
        ids=sorted([u["id"],l["id"]])
        m=region("SCRIPT_LAYOUT",{"base":[base],"upper":a,"lower":z},
                 {"original_ids":ids,"upper_provenance":u["provenance"],"lower_provenance":l["provenance"]},universe)
        require(membership(m)==membership(u)|membership(l),"Normalization membership drift")
        merged.append(m)
        replaced.update(ids)
        links.append({"merged_id":m["id"],"original_ids":ids})
    out=[r for r in regions if r["id"] not in replaced]+merged
    require(len(out)+len(links)==len(regions),"Normalization accounting drift")
    return out,links,abstentions

def replay(old):
    # Recover the complete source inventory from the old forest plus residual.
    def leaves(n):
        return [tuple(g) for s in n["slots"].values() for g in s["glyph_leaves"]]+[g for s in n["slots"].values() for c in s["children"] for g in leaves(c)]
    source=[g for n in old["forest"] for g in leaves(n)]+[tuple(g) for g in old["residual_glyph_refs"]]
    universe=set(source)
    require(len(source)==len(universe)==old["source_glyph_count"],"Prior leaf roster drift")
    prior=compose(universe,old["regions"],old["evidence_only"])
    require(all(canonical(old[k])==canonical(v) for k,v in prior.items()),"Prior composition replay drift")
    normalized,links,abstentions=normalize(universe,old["regions"])
    after=compose(universe,normalized,old["evidence_only"])
    rejected=set(after["unresolved_region_ids"])
    originals={r["id"] for r in old["regions"]}
    represented={r["id"] for r in normalized if r["id"] in originals and r["id"] not in rejected}
    represented.update(i for l in links if l["merged_id"] not in rejected for i in l["original_ids"])
    before=originals-set(old["unresolved_region_ids"])
    require(represented<=originals,"Invented original region")
    return {"candidate_id":old["candidate_id"],"source_graph_sha256":old["source_graph_sha256"],
            "prior_record_sha256":digest(canonical(old)),"original_regions":old["regions"],
            "original_unresolved_region_ids":old["unresolved_region_ids"],"normalization_links":links,
            "normalization_abstentions":abstentions,"represented_original_ids":sorted(represented),
            "recovered_original_ids":sorted(represented-before),"lost_original_ids":sorted(before-represented),
            **after}
