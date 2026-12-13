"""Nonexclusive equation-label and body-anchor hypotheses over R1C-01/02."""
from collections import defaultdict
from dataclasses import dataclass, asdict
import re

from .inventory import build, verify, hash_native
from .spatial_graph import build_verified
from .structure_hypotheses import compose

LABEL=re.compile(r"\((?:[A-Za-z]\.)?[0-9]+(?:[.-][0-9]+)*[A-Za-z]?\)",re.ASCII)
WORD=re.compile(r"[A-Za-z]{3,}",re.ASCII)
MARKERS=frozenset("=≤≥≠≈≡+±∓×÷∑∫∂√∏→↔")


@dataclass(frozen=True)
class Label:
    id: str
    text: str
    node_ids: tuple
    glyph_refs: tuple
    bbox: tuple
    native_line: tuple
    supporting_edges: tuple
    neighboring_nodes: tuple
    wordlike_run_count: int
    rightmost_native_line: bool


@dataclass(frozen=True)
class Attachment:
    label_id: str
    anchor_kind: str
    anchor_id: str
    anchor_node_ids: tuple
    gap_over_size: float
    baseline_gap_over_size: float


@dataclass(frozen=True)
class LabelGraph:
    version: str
    inventory_sha256: str
    spatial_sha256: str
    structure_sha256: str
    labels: tuple
    attachments: tuple


def union(nodes):
    return (min(n.bbox[0] for n in nodes),min(n.bbox[1] for n in nodes),
            max(n.bbox[2] for n in nodes),max(n.bbox[3] for n in nodes))


def infer(inv,graph,structures):
    # Callers must supply the verified inventory and its unchanged derived graphs.
    if graph.inventory_sha256!=hash_native(asdict(inv)) or structures.graph_sha256!=hash_native(asdict(graph)):
        raise ValueError("Source graph mismatch")
    nodes={n.id:n for n in graph.nodes}
    glyphs={g.ref:g for g in inv.glyphs}
    runs=tuple(n for n in graph.nodes if n.kind=="SYMBOL_RUN")
    text={n.id:"".join(glyphs[r].char for r in n.refs) for n in runs}
    lines=defaultdict(list)
    for n in runs:
        lines[n.span_ref[:2]].append(n)
    adjacent={(e.kind,e.source,e.target) for e in graph.edges if e.kind=="RIGHT_NEAR"}
    raw=[]
    for line,ordered in sorted(lines.items()):
        for start in range(len(ordered)):
            members=[]
            support=[]
            for n in ordered[start:start+8]:
                if members:
                    key=("RIGHT_NEAR",members[-1].id,n.id)
                    if key not in adjacent:
                        break
                    support.append(key)
                members.append(n)
                value="".join(text[m.id] for m in members)
                if not LABEL.fullmatch(value):
                    continue
                ids=tuple(m.id for m in members)
                others=tuple(m for m in ordered if m.id not in ids)
                bbox=union(members)
                rightmost=all(m.bbox[2]<=bbox[2] for m in others)
                raw.append((value,ids,tuple(r for m in members for r in m.refs),
                            bbox,line,tuple(support),tuple(m.id for m in others),
                            sum(bool(WORD.fullmatch(text[m.id])) for m in others),rightmost))
    labels=tuple(Label("l:"+str(i),*v) for i,v in enumerate(sorted(raw,key=lambda v:(v[4],v[1]))))
    anchors=[]
    for n in runs:
        if any(c in MARKERS for c in text[n.id]):
            anchors.append(("RUN",n.id,(n.id,),n.bbox,n.size,n.baseline))
    for h in structures.hypotheses:
        ids=tuple(n for _,n in h.roles)
        sizes=[nodes[n].size for n in ids if nodes[n].size is not None]
        if sizes:
            anchors.append(("STRUCTURE",h.id,ids,h.bbox,max(sizes),None))
    attached=[]
    for label in labels:
        if not label.rightmost_native_line:
            continue
        members=[nodes[n] for n in label.node_ids]
        scale=max(n.size for n in members)
        baseline=sum(n.baseline for n in members)/len(members)
        for kind,ident,ids,bbox,size,base in anchors:
            if set(ids)&set(label.node_ids):
                continue
            unit=max(scale,size)
            gap=label.bbox[0]-bbox[2]
            if gap<1.5*unit:
                continue
            vertical=abs(baseline-base) if base is not None else max(0,bbox[1]-baseline,baseline-bbox[3])
            if vertical>.5*unit:
                continue
            attached.append(Attachment(label.id,kind,ident,ids,gap/unit,vertical/unit))
    return LabelGraph("R1C-03",hash_native(asdict(inv)),hash_native(asdict(graph)),
                      hash_native(asdict(structures)),labels,
                      tuple(sorted(attached,key=lambda a:(a.label_id,a.anchor_kind,a.anchor_id))))


def build_labels(detail,drawings,w,h):
    # Verify source once, using the same validated page frame as R1C-01.
    graph=build_verified(detail,drawings,w,h)
    inv=build(detail,drawings,w,h)
    verify(inv,detail,drawings,w,h)
    structures=compose(graph)
    return graph,structures,infer(inv,graph,structures)


def verify_labels(labels,graph,structures,detail,drawings,w,h):
    if (graph,structures,labels)!=build_labels(detail,drawings,w,h):
        raise ValueError("Equation label source or hypothesis drift")
    return True
