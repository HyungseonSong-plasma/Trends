"""Conservative fraction layout hypotheses; never an accepted semantic AST."""
from collections import defaultdict
from statistics import median
from document.native_geometry import bounding_union
from verification.doclaynet_reference.runner import canonical,digest
from verification.doclaynet_audit.runner import require

def refset(values):
    return {tuple(r) for r in values}

def center(g):
    b=g.bbox
    return ((b[0]+b[2])/2,(b[1]+b[3])/2)

def height(g):
    return g.bbox[3]-g.bbox[1]

def script_edges(graph):
    runs={r["id"]:refset(r["glyph_refs"]) for r in graph["runs"]}
    out=[]
    for h in graph["hypotheses"]:
        if h["kind"]!="SCRIPT" or h["status"]!="HYPOTHESIS" or len(h["alternatives"])!=1:
            continue
        a=h["alternatives"][0]
        base=tuple(a["base_glyph_ref"])
        members=runs[a["script_run"]]
        require(base in runs[a["base_run"]] and base not in members and members,"Invalid script ownership")
        out.append({"id":h["id"],"base":base,"kind":a["kind"],"members":members})
    return out

def expand(seed,edges,glyphs,bar,side,margin):
    refs=set(seed)
    provenance=[]
    y=(bar[1]+bar[3])/2
    changed=True
    while changed:
        changed=False
        for e in edges:
            if e["base"] not in refs or e["members"]<=refs or e["members"]&refs:
                continue
            gs=[glyphs[r] for r in e["members"]]
            m=margin*median(height(g) for g in gs)
            if not all(bar[0]-m<=center(g)[0]<=bar[2]+m and (center(g)[1]<y if side=="numerator" else center(g)[1]>y) for g in gs):
                continue
            refs.update(e["members"])
            provenance.append(e["id"])
            changed=True
    return refs,sorted(provenance)

def side_metrics(refs,glyphs,bar):
    gs=[glyphs[r] for r in refs]
    box=bounding_union([g.bbox for g in gs])
    width=bar[2]-bar[0]
    y=(bar[1]+bar[3])/2
    overlap=max(0,min(box[2],bar[2])-max(box[0],bar[0]))
    return [min(abs(center(g)[1]-y)/height(g) for g in gs),
            abs((box[0]+box[2]-bar[0]-bar[2])/2)/width,1-overlap/width]

def choose(options,margin):
    if len(options)==1:
        return options[0]
    def dominates(a,b):
        # All metrics are minimized; tie is not evidence of superiority.
        return all(x<=y+1e-12 for x,y in zip(a["metrics"],b["metrics"],strict=True)) and any(y-x>=margin for x,y in zip(a["metrics"],b["metrics"],strict=True))
    winners=[a for a in options if all(a is b or dominates(a,b) for b in options)]
    return winners[0] if len(winners)==1 else None

def sides(hyp,graph,glyphs,bar,c):
    edges=script_edges(graph)
    out={}
    for side in ("numerator","denominator"):
        groups={}
        for i,a in enumerate(hyp["alternatives"]):
            seed=refset(a[side]["glyph_refs"])
            require(seed and seed<=glyphs.keys(),"Missing side glyph")
            refs,provenance=expand(seed,edges,glyphs,bar,side,c["margin_height"])
            key=tuple(sorted(refs))
            row=groups.setdefault(key,{"glyph_refs":list(key),"sources":[],"metrics":side_metrics(refs,glyphs,bar)})
            row["sources"].append({"alternative_index":i,"seed_refs":sorted(seed),"script_hypothesis_ids":provenance})
        options=sorted(groups.values(),key=lambda a:(a["metrics"],a["glyph_refs"]))
        best=choose(options,c["dominance_margin"])
        out[side]={"options":options,"selected_refs":None if best is None else best["glyph_refs"]}
    return out

def layout(refs,edges,glyphs):
    """Only disjoint unique script ownership; preserve unsupported glyphs as leaves."""
    owner={}
    children=defaultdict(dict)
    for e in edges:
        if e["base"] not in refs or not e["members"]<=refs:
            continue
        if e["kind"] in children[e["base"]] or any(r in owner for r in e["members"]):
            return None
        children[e["base"]][e["kind"]]=e
        for r in e["members"]:
            owner[r]=e["base"]
    for r in owner:
        seen={r}
        p=r
        while p in owner:
            p=owner[p]
            if p in seen:
                return None
            seen.add(p)
    def ordered(values):
        return sorted(values,key=lambda r:(glyphs[r].bbox[0],glyphs[r].origin[1],r))
    def node(r):
        n={"kind":"GLYPH","ref":r}
        if r in children:
            n={"kind":"SCRIPT_LAYOUT","base":n,"attachments":[{"kind":k,"hypothesis_id":e["id"],
               "children":[node(x) for x in ordered(e["members"]) if owner.get(x)==r]} for k,e in sorted(children[r].items())]}
        return n
    return {"kind":"SEQUENCE_LAYOUT","children":[node(r) for r in ordered(refs-set(owner))]}

def leaves(node):
    if node["kind"]=="GLYPH":
        return [tuple(node["ref"])]
    if node["kind"]=="SCRIPT_LAYOUT":
        return leaves(node["base"])+[r for a in node["attachments"] for child in a["children"] for r in leaves(child)]
    return [r for child in node["children"] for r in leaves(child)]

def build(graph,hypotheses,bars,glyphs,c):
    refs=refset([g for run in graph["runs"] for g in run["glyph_refs"]]+graph["space_refs"])
    require(refs<=glyphs.keys(),"Graph glyph roster drift")
    gm={r:glyphs[r] for r in refs}
    edges=script_edges(graph)
    results=[]
    for h in hypotheses:
        b=bars[h["bar_id"]]
        require(b["status"]=="BAR_HYPOTHESIS","Excluded vector bar")
        ss=sides(h,graph,gm,b["bbox"],c)
        n,d=(ss[s]["selected_refs"] for s in ("numerator","denominator"))
        result={"hypothesis_id":h["id"],"bar_id":h["bar_id"],"sides":ss,"status":"AMBIGUOUS","layout":None}
        # Independently preferred sides must coexist in at least one original
        # alternative after expansion, not manufacture a new pair.
        if n is not None and d is not None and not refset(n)&refset(d):
            nn=next(a for a in ss["numerator"]["options"] if a["glyph_refs"]==n)
            dd=next(a for a in ss["denominator"]["options"] if a["glyph_refs"]==d)
            compatible={a["alternative_index"] for a in nn["sources"]}&{a["alternative_index"] for a in dd["sources"]}
            if compatible:
                N,D=layout(refset(n),edges,gm),layout(refset(d),edges,gm)
                if N is not None and D is not None:
                    result.update(status="PREFERRED_LAYOUT_HYPOTHESIS",layout={"kind":"FRACTION_LAYOUT","bar_id":h["bar_id"],"numerator":N,"denominator":D})
                else:
                    result["status"]="OWNERSHIP_CONFLICT"
            else:
                result["status"]="INCOMPATIBLE_PAIR"
        results.append(result)
    # Do not commit nested or competing fractions based on overlapping glyphs.
    selected=[r for r in results if r["layout"] is not None]
    ownership=defaultdict(list)
    for i,r in enumerate(selected):
        ns=leaves(r["layout"]["numerator"])
        ds=leaves(r["layout"]["denominator"])
        require(len(ns)==len(set(ns)) and len(ds)==len(set(ds)) and not set(ns)&set(ds),"Invalid layout leaves")
        require(set(ns)==refset(r["sides"]["numerator"]["selected_refs"]) and set(ds)==refset(r["sides"]["denominator"]["selected_refs"]),"Layout leaf drift")
        for g in ns+ds:
            ownership[g].append(i)
    conflict={i for ids in ownership.values() if len(ids)>1 for i in ids}
    for i in conflict:
        selected[i].update(status="FRACTION_OWNERSHIP_CONFLICT",layout=None)
    used=set()
    for r in results:
        if r["layout"]:
            used.update(leaves(r["layout"]["numerator"])+leaves(r["layout"]["denominator"]))
    residual=refs-used
    require(used|residual==refs and not used&residual,"Source accounting drift")
    return {"candidate_id":graph["candidate_id"],"prior_graph_sha256":digest(canonical(graph)),
            "source_glyph_count":len(refs),"fractions":results,"unassigned_glyph_refs":sorted(residual),
            "semantic_ast":"NOT_EVALUATED"}
