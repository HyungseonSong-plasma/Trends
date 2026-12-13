"""Typed partial/competing relations and source-owned overlay-role hypotheses."""
from dataclasses import dataclass
from .source import canonical,digest,require
from .forest_composition import restore,leaves
from .packed_forest import frozen,linear,factors
from .scope_conflict_audit import audit,script_parts,supported_script,root_sequence,native_contiguous
from .recursive_scope import native_lines
from .layout import LayoutNode,LayoutSlot,LayoutItem,LayoutAlternative,ParseForest

@dataclass(frozen=True)
class HypothesisRelation:
    outer: str
    child: str
    kind: str
    source_ids: tuple[str,...]
    audit_sha256: str
    alternative_id: str | None = None

def overlay_tree(outer,child,row,raw,agreement,lines):
    if row["status"]!="OVERLAID_MARK_ORDER_AMBIGUITY" or not row["api_agreement_all"]:
        return None
    seq=root_sequence(outer)
    order=linear(child)
    marks=tuple(row["overlaid_marks"])
    if not seq or not order or not marks or len(set(marks))!=len(marks):
        return None
    m=set(marks)
    if not m<=set(seq) or m&leaves(child) or not leaves(outer)<=agreement:
        return None
    if any(raw[k].text!="¯" for k in m) or not script_parts(child) or not supported_script(child,raw):
        return None
    # Remove only the audited overlaid observations from the linear stream.
    # They remain separately owned in the new root, never silently discarded.
    if not any(m|set(order)<=set(line) and native_contiguous(order,{a:b for a,b in zip(clean,clean[1:])})
               for line in lines for clean in [tuple(k for k in line if k not in m)]):
        return None
    scope=tuple(k for k in seq if k not in m)
    matches=[i for i in range(len(scope)-len(order)+1) if scope[i:i+len(order)]==order]
    if len(matches)!=1:
        return None
    i=matches[0]
    items=tuple(("LEAF",k) for k in scope[:i])+(child,)+tuple(("LEAF",k) for k in scope[i+len(order):])
    new_scope=("NODE","SEQUENCE_LAYOUT",(("items",items),))
    slots=dict(outer[2])
    require("overlay_observations" not in slots,"Prior overlay slot unexpectedly present")
    slots["scope"]=(new_scope,)
    slots["overlay_observations"]=tuple(("LEAF",k) for k in seq if k in m)
    tree=("NODE",outer[1],tuple(sorted(slots.items())))
    require(leaves(tree)==leaves(outer),"Overlay role changed source membership")
    return tree

def refine(original,composition,packed,prior_audit,raw,agreement,lines=None):
    graph,forest=restore(original)
    require(original["candidate_id"]==composition["candidate_id"]==packed["candidate_id"]==prior_audit["candidate_id"],"Candidate identity drift")
    require(forest.id==composition["prior_forest_sha256"]==packed["prior_forest_sha256"] and graph.id==composition["prior_graph_sha256"],"Forest identity drift")
    require(digest(composition)==packed["prior_composition_sha256"] and digest(packed)==prior_audit["prior_packed_sha256"],"Prior report drift")
    require(not packed["new_hypotheses"] and forest.selected_alternative_id is None,"Unexpected prior selection or substitution")
    roots={h["id"]:frozen(h["tree"]) for h in composition["root_hypotheses"]}
    require(all(digest(t)==k for k,t in roots.items()),"Root hash drift")
    lines=native_lines(raw) if lines is None else lines
    audited=audit(composition,raw,agreement,lines)
    require(canonical(audited)==canonical(prior_audit["audit"]),"Source conflict audit replay drift")
    if audited:
        require(canonical(factors(roots))==canonical(packed["base_factors"]),"Base packed factor drift")
    refs={r.local_id:r for r in forest.universe}
    require(len(refs)==len(forest.universe),"Nonunique source IDs")
    relations=[]
    new={}
    for row in audited:
        a,b=row["outer"],row["child"]
        status=row["status"]
        kind={"PARTIAL_ORDERED_SLOT_PREFIX":"PARTIAL_PREFIX_SUPPORT","COMPETING_DIRECT_VS_NESTED_ATTACHMENT":"COMPETING_ATTACHMENT"}.get(status,"UNRESOLVED")
        alt_id=None
        if status=="OVERLAID_MARK_ORDER_AMBIGUITY":
            t=overlay_tree(roots[a],roots[b],row,raw,agreement,lines)
            kind="OVERLAY_ROLE_HYPOTHESIS" if t else "OVERLAY_SCOPE_UNRESOLVED"
            if t:
                key=digest(t)
                alt_id="role:"+key
                require(key not in roots,"New role duplicates original topology")
                if key not in new:
                    nodes=[]
                    used=set()
                    def convert(x):
                        if x[0]=="LEAF":
                            k=x[1]
                            require(k in refs and k not in used,"Invalid source ownership")
                            used.add(k)
                            return LayoutItem(source=refs[k])
                        n=LayoutNode("role:"+digest(x),x[1],tuple(LayoutSlot(name,tuple(convert(c) for c in items)) for name,items in x[2]),())
                        nodes.append(n)
                        return LayoutItem(node_id=n.node_id)
                    root=convert(t)
                    alt=LayoutAlternative(alt_id,tuple(nodes),(root,),tuple(refs[k] for k in sorted(set(refs)-used)),("UNRESOLVED_OVERLAY_ROLE_HYPOTHESIS",a,b,digest(row)))
                    alt.validate(forest.universe,{r.relation_id for r in graph.relations})
                    new[key]={"id":key,"tree":t,"alternative":alt,"outer":a,"child":b,"overlay_ids":tuple(row["overlaid_marks"]),"role_status":"UNRESOLVED_FUNCTION","scope_completeness":"UNKNOWN"}
        relations.append(HypothesisRelation(a,b,kind,tuple(row["source_ids"]),digest(row),alt_id))
    final=ParseForest(graph.id,forest.universe,forest.alternatives+tuple(new[k]["alternative"] for k in sorted(new)))
    final.validate(graph)
    require(final.alternatives[:len(forest.alternatives)]==forest.alternatives,"Prior layout changed")
    # Independent expanded view; previously packed choices remain pinned,
    # since maximal combinations may change when new roots are introduced.
    expanded=factors({**roots,**{k:v["tree"] for k,v in new.items()}}) if new else packed["expanded_factors"]
    return {"candidate_id":original["candidate_id"],"prior_forest_sha256":forest.id,"prior_packed_sha256":digest(packed),
            "source_leaves":len(refs),"original_alternatives":len(forest.alternatives),"relations":tuple(relations),
            "new_hypotheses":tuple(new[k] for k in sorted(new)),"expanded_factors":expanded,
            "refined_forest_sha256":final.id,"selected_alternative_id":None,"scope_completeness":"UNKNOWN","semantic_ast":"NOT_EVALUATED"}
