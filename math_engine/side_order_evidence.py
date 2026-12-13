"""Local native-line evidence for fraction sides, without scope expansion."""
from collections import defaultdict
from copy import deepcopy
from math import isfinite
from .source import canonical,digest,require,valid_box
from .recursive_layout import parse

def native_ref(key):
    require(key.startswith("R:"),"Not a raw glyph")
    return tuple(map(int,key[2:].split(":")))

def native_pairs(raw):
    lines=defaultdict(list)
    for key,g in raw.items():
        if g.text and g.text.strip():
            lines[native_ref(key)[:2]].append(key)
    return tuple((a,b) for line in sorted(lines) for a,b in zip(sorted(lines[line],key=native_ref),sorted(lines[line],key=native_ref)[1:]))

def eligible(a,b,raw):
    if native_ref(a)[:2]!=native_ref(b)[:2] or native_ref(a)[:3]==native_ref(b)[:3]:
        return None
    x,y=raw[a],raw[b]
    if not x.text or not (x.text.isalnum() or x.text in ")]}∂") or not y.text or not y.text.isalnum():
        return None
    if not all(g.size is not None and isfinite(g.size) and g.size>0 and valid_box(g.bbox) and len(g.origin)==2 and all(isfinite(v) for v in g.origin) for g in (x,y)):
        return None
    h=x.size
    dy=y.origin[1]-x.origin[1]
    gap=y.bbox[0]-x.bbox[2]
    if y.size<=.78*h and .12*h<=abs(dy)<=.9*h and y.origin[0]>=x.origin[0] and -.4*h<=gap<=.4*h:
        return "UPPER" if dy<0 else "LOWER"
    return None

def node_members(out):
    result={}
    for alt in out["forest"].alternatives:
        by={n.node_id:n for n in alt.nodes}
        def members(n):
            return frozenset(v for slot in n.slots for item in slot.items for v in (members(by[item.node_id]) if item.node_id else (item.source.local_id,)))
        for n in alt.nodes:
            result[(n.kind,n.node_id)]=members(n)
    return result

def improve(record,raw,pairs=None):
    prior=parse(record)
    before=node_members(prior)
    pairs=native_pairs(raw) if pairs is None else pairs
    agreement={m["raw"] for m in record["raw_mappings"] if m["status"]=="ACTIVE_MUTUAL" and m.get("unicode_relation")=="AGREE"}
    original=record["projected_edges"]
    existing_targets={e["target"] for e in original if e["kind"] in ("UPPER","LOWER")}
    sides=defaultdict(set)
    for e in original:
        if e["kind"] in ("ABOVE_RULE","BELOW_RULE"):
            sides[(e["source"],e["kind"])].add(e["target"])
    additions={}
    for (rule,side),seeds in sorted(sides.items()):
        require(seeds<=raw.keys(),"Missing original side geometry")
        for a,b in pairs:
            if a not in seeds or b not in seeds or a not in agreement or b not in agreement or b in existing_targets:
                continue
            k=eligible(a,b,raw)
            if k:
                key=(k,a,b)
                additions.setdefault(key,[]).append((rule,side))
    added=[{"kind":k,"source":a,"target":b,"evidence":{"method":"NATIVE_LINE_ADJACENT_SCRIPT","rule_sides":s,
        "base_size":raw[a].size,"target_size":raw[b].size,"baseline_delta":raw[b].origin[1]-raw[a].origin[1],
        "horizontal_gap":raw[b].bbox[0]-raw[a].bbox[2]}} for (k,a,b),s in sorted(additions.items())]
    augmented={**record,"projected_edges":[*original,*added]}
    attempt=parse(augmented) if added else prior
    after=node_members(attempt)
    lost=[k for k,v in sorted(before.items()) if after.get(k)!=v]
    final=prior if lost else attempt
    require(all(node_members(final).get(k)==v for k,v in before.items()),"Prior layout membership lost")
    return {"candidate_id":record["candidate_id"],"prior_parse_sha256":digest(prior),"prior_fusion_sha256":digest(record),
            "added_evidence":tuple(added),"rollback":bool(lost),"attempted_lost_nodes":tuple(lost),
            "scope_extent":"NOT_EVALUATED","result":final}
