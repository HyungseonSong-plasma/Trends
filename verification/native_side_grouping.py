"""Native-line composite side hypotheses, with explicit abstention and provenance."""
from collections import defaultdict
from statistics import median
from document.native_geometry import bounding_union
from verification.fraction_hierarchy import refset,center,height,script_edges,layout,leaves
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require


def group_side(hyp,side,gm,bar,c):
    groups=defaultdict(set)
    evidence=defaultdict(list)
    y=(bar[1]+bar[3])/2
    for i,a in enumerate(hyp["alternatives"]):
        refs=refset(a[side]["glyph_refs"])
        require(refs and refs<=gm.keys(),"Missing side source glyph")
        for r in refs:
            groups[r[:2]].add(r)
            evidence[r[:2]].append(i)
    out=[]
    for line,refs in sorted(groups.items()):
        gs=[gm[r] for r in sorted(refs)]
        h=median(height(g) for g in gs)
        margin=c["margin_height"]*h
        reasons=[]
        if not any(g.role in ("symbol","digit") for g in gs):
            reasons.append("NO_SYMBOL_OR_DIGIT")
        if not all((center(g)[1]<y if side=="numerator" else center(g)[1]>y) for g in gs):
            reasons.append("WRONG_BAR_SIDE")
        if not all(bar[0]-margin<=center(g)[0]<=bar[2]+margin for g in gs):
            reasons.append("OUTSIDE_BAR_SPAN")
        right=None
        for g in sorted(gs,key=lambda g:(g.bbox[0],g.ref)):
            if right is not None and g.bbox[0]-right>c["gap_height"]*h:
                reasons.append("DISCONNECTED_HORIZONTAL_GROUP")
                break
            right=g.bbox[2] if right is None else max(right,g.bbox[2])
        out.append({"native_line_ref":line,"glyph_refs":sorted(refs),"bbox":bounding_union([g.bbox for g in gs]),
                    "source_alternative_indices":sorted(set(evidence[line])),"excluded_reasons":reasons})
    valid=[g for g in out if not g["excluded_reasons"]]
    return {"groups":out,"selected_refs":valid[0]["glyph_refs"] if len(valid)==1 else None}


def build(graph,hypotheses,bars,glyphs,c):
    refs=refset([g for r in graph["runs"] for g in r["glyph_refs"]]+graph["space_refs"])
    require(refs<=glyphs.keys(),"Graph source drift")
    gm={r:glyphs[r] for r in refs}
    edges=script_edges(graph)
    rows=[]
    for h in hypotheses:
        b=bars[h["bar_id"]]
        require(b["status"]=="BAR_HYPOTHESIS","Excluded bar")
        sides={s:group_side(h,s,gm,b["bbox"],c) for s in ("numerator","denominator")}
        n,d=(sides[s]["selected_refs"] for s in ("numerator","denominator"))
        row={"hypothesis_id":h["id"],"bar_id":h["bar_id"],"sides":sides,"status":"AMBIGUOUS","layout":None}
        if n is not None and d is not None:
            ns,ds=refset(n),refset(d)
            if ns&ds:
                row["status"]="OWNERSHIP_CONFLICT"
            else:
                N,D=layout(ns,edges,gm),layout(ds,edges,gm)
                if N is not None and D is not None:
                    nl,dl=leaves(N),leaves(D)
                    require(len(nl)==len(set(nl)) and set(nl)==ns and len(dl)==len(set(dl)) and set(dl)==ds,"Leaf conservation drift")
                    row.update(status="COMPOSITE_LAYOUT_HYPOTHESIS",layout={"kind":"FRACTION_LAYOUT","bar_id":h["bar_id"],"numerator":N,"denominator":D})
                else:
                    row["status"]="OWNERSHIP_CONFLICT"
        rows.append(row)
    owners=defaultdict(list)
    for i,row in enumerate(rows):
        if row["layout"]:
            for r in leaves(row["layout"]["numerator"])+leaves(row["layout"]["denominator"]):
                owners[r].append(i)
    conflicts={i for ids in owners.values() if len(ids)>1 for i in ids}
    for i in conflicts:
        rows[i].update(status="FRACTION_OWNERSHIP_CONFLICT",layout=None)
    used=set()
    for row in rows:
        if row["layout"]:
            used.update(leaves(row["layout"]["numerator"])+leaves(row["layout"]["denominator"]))
    require(used<=refs,"Invented leaf")
    return {"candidate_id":graph["candidate_id"],"prior_graph_sha256":digest(canonical(graph)),"source_glyph_count":len(refs),
            "fractions":rows,"unassigned_glyph_refs":sorted(refs-used),"semantic_ast":"NOT_EVALUATED"}
