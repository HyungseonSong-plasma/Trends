"""Whole-page exact native operator inventory and candidate-level recursive script audit.

Diagnostic only: no new candidates, accepted scopes, or semantic trees.
"""
from collections import Counter, defaultdict
from time import perf_counter_ns
from .source import digest, require
from .recursive_scope import native_lines, native_nested
from .side_order_evidence import native_ref

def page_inventory(raw, operators):
    return {k: operators[g.text] for k,g in sorted(raw.items())
            if isinstance(g.text,str) and len(g.text)==1 and g.text in operators}

def audit_page(raw, records, operators, pinned_anchors=()):
    """records yields exact, replay-checked fusion records; pinned anchors are source refs."""
    anchors=page_inventory(raw,operators)
    pinned=set(pinned_anchors)
    require(pinned<=anchors.keys(),"Frozen operator anchor identity drift")
    lines=native_lines(raw)
    by_line={native_ref(line[0])[:2]:line for line in lines}
    owners=defaultdict(list)
    rows=[]
    seen=set()
    counts=Counter()
    for record in records:
        cid=record["candidate_id"]
        require(cid not in seen,"Duplicate candidate")
        seen.add(cid)
        u=set(record["layout_universe"])
        raw_ids={k for k in u if k.startswith("R:")}
        require(raw_ids<=raw.keys(),"Unknown native leaf")
        mapping={m["raw"]:m for m in record["raw_mappings"]}
        require(len(mapping)==len(record["raw_mappings"]) and mapping.keys()==raw_ids,"Mapping roster drift")
        agreement={k for k,m in mapping.items() if m["status"]=="ACTIVE_MUTUAL" and m.get("unicode_relation")=="AGREE"}
        for k in sorted(raw_ids & anchors.keys()):
            owners[k].append(cid)
        local=tuple(by_line[k] for k in sorted({native_ref(r)[:2] for r in raw_ids}) if k in by_line)
        start=perf_counter_ns()
        trees,abstentions=native_nested(raw,u,agreement,local)
        elapsed=perf_counter_ns()-start
        counts.update(candidates=1,raw_leaf_observations=len(raw_ids),nested_hypotheses=len(trees),
                      native_extent_abstentions=len(abstentions),parser_ns=elapsed,
                      candidates_with_nested=bool(trees),candidates_with_abstentions=bool(abstentions))
        rows.append({"candidate_id":cid,"fusion_sha256":digest(record),
                     "nested_hypothesis_sha256":digest(trees),"nested_hypotheses":len(trees),
                     "native_extent_abstentions":abstentions,"parser_ns":elapsed})
    inventory=[]
    for k,kind in anchors.items():
        cids=tuple(owners[k])
        counts.update(page_operator_anchors=1,candidate_operator_occurrences=len(cids))
        counts["operator_"+kind]+=1
        counts["covered_operator_anchors" if cids else "uncovered_operator_anchors"]+=1
        counts["frozen_window_anchors" if k in pinned else "outside_frozen_window_anchors"]+=1
        if kind.endswith("ROOT"):
            counts["root_anchors"]+=1
        inventory.append({"anchor":k,"kind":kind,"candidate_ids":cids,
                          "frozen_anchor":k in pinned,"scope_status":"NOT_EVALUATED"})
    require(counts["covered_operator_anchors"]+counts["uncovered_operator_anchors"]==len(anchors),"Anchor accounting")
    require(counts["frozen_window_anchors"]+counts["outside_frozen_window_anchors"]==len(anchors),"Cohort accounting")
    return {"counts":dict(counts),"anchors":inventory,"candidates":rows,
            "scope_completeness":"UNKNOWN","semantic_ast":"BLOCKED","structure_accuracy":"NOT_EVALUATED"}
