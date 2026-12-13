"""Retain mutually competing augmented parses without changing the baseline."""
from dataclasses import replace
from .source import digest,require,unique
from .layout import ParseForest
from .recursive_layout import parse
from .side_order_evidence import node_members

def node_topologies(out):
    result={}
    for alt in out["forest"].alternatives:
        by={n.node_id:n for n in alt.nodes}
        def item(i):
            if i.source is not None:return ("LEAF",i.source.local_id)
            return tree(by[i.node_id])
        def tree(n):
            return ("NODE",n.kind,tuple(sorted((s.name,tuple(item(i) for i in s.items)) for s in n.slots)))
        for n in alt.nodes:
            result[(n.kind,n.node_id)]=tree(n)
    return result

def topology(alt):
    by={n.node_id:n for n in alt.nodes}
    def walk(i):
        if i.source is not None:return ("LEAF",i.source.local_id)
        n=by[i.node_id]
        return ("NODE",n.kind,tuple(sorted((s.name,tuple(walk(c) for c in s.items)) for s in n.slots)))
    return tuple(sorted(digest(walk(i)) for i in alt.roots))

def retain_attempt(record,old):
    require(old["rollback"] and old["added_evidence"],"Expected rolled-back augmentation")
    require(old["candidate_id"]==record["candidate_id"] and old["prior_fusion_sha256"]==digest(record),"Fusion identity drift")
    prior=old["result"]
    require(old["prior_parse_sha256"]==digest(prior),"Rollback result differs from original")
    attempt=parse({**record,"projected_edges":[*record["projected_edges"],*old["added_evidence"]]})
    pg,ag=prior["graph"],attempt["graph"]
    pf,af=prior["forest"],attempt["forest"]
    require(pg.page_ir_id==ag.page_ir_id and pg.nodes==ag.nodes and pf.universe==af.universe,"Augmented universe drift")
    require(set(pg.relations)<=set(ag.relations) and pg.alternatives==ag.alternatives,"Augmented graph overwrites baseline")
    require(unique(tuple(r.relation_id for r in ag.relations)),"Duplicate relation identity")
    require(pf.selected_alternative_id is None and af.selected_alternative_id is None,"Unexpected selected layout")
    pf.validate(pg);af.validate(ag)
    before,after=node_members(prior),node_members(attempt)
    bt,at=node_topologies(prior),node_topologies(attempt)
    lost=tuple(k for k,v in sorted(before.items()) if after.get(k)!=v)
    require(lost==old["attempted_lost_nodes"],"Lost-node replay drift")
    changes=[]
    for k in lost:
        x,y=before[k],after.get(k)
        kind=("ABSENT" if y is None else "EXPANDED" if x<y else "CONTRACTED" if y<x else "OVERLAP_CHANGED" if x&y else "DISJOINT_CHANGED")
        changes.append({"node":k,"kind":kind,"before":tuple(sorted(x)),"after":tuple(sorted(y)) if y is not None else None,
                        "before_tree":bt[k],"after_tree":at.get(k)})
    equal_membership_changes=tuple({"node":k,"before_tree":bt[k],"after_tree":at[k]} for k in sorted(before.keys()&after.keys()) if before[k]==after[k] and bt[k]!=at[k])
    prior_signatures={topology(a) for a in pf.alternatives}
    added=[]
    for a in af.alternatives:
        sig=topology(a)
        if not a.roots or sig in prior_signatures:continue
        a=replace(a,alternative_id="augmentation:"+digest((ag.id,a)),evidence=a.evidence+("ROLLED_BACK_ATTEMPT_HYPOTHESIS",digest(old["added_evidence"])))
        added.append(a)
        prior_signatures.add(sig)
    final=ParseForest(ag.id,pf.universe,pf.alternatives+tuple(added))
    final.validate(ag)
    require(final.alternatives[:len(pf.alternatives)]==pf.alternatives,"Baseline alternative changed")
    require(final.selected_alternative_id is None,"Unexpected selection")
    fresh=tuple(r for r in ag.relations if r not in set(pg.relations))
    require(len(fresh)==len(old["added_evidence"]),"Added relation count drift")
    evidence_by_id={digest([record["candidate_id"],(e["kind"],e["source"],e["target"])]):e for e in old["added_evidence"]}
    require(set(evidence_by_id)=={r.relation_id for r in fresh},"Added evidence binding drift")
    return {"candidate_id":record["candidate_id"],"prior_result_sha256":digest(old),"prior_graph_sha256":pg.id,"prior_forest_sha256":pf.id,
            "attempt_graph_sha256":ag.id,"attempt_forest_sha256":af.id,"graph":ag,"forest":final,
            "changes":tuple(changes),"equal_membership_topology_changes":equal_membership_changes,
            "prior_unresolved":prior["unresolved"],"attempt_unresolved":attempt["unresolved"],
            "added_relation_evidence":tuple((k,evidence_by_id[k]) for k in sorted(evidence_by_id)),
            "prior_counts":prior["counts"],"attempt_counts":attempt["counts"],"novel_alternative_ids":tuple(a.alternative_id for a in added),
            "status":"ATTEMPT_RETAINED" if added else "NO_DISTINCT_STRUCTURED_ATTEMPT",
            "scope_completeness":"UNKNOWN","semantic_ast":"BLOCKED"}
