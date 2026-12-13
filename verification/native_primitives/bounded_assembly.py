"""H03 bounded region assembly over existing source-linked graph.

All records are alternatives. No reference input, semantic interpretation,
or ownership selection. Constants are prospective and fixed.
"""
from bisect import bisect_left,bisect_right
from collections import defaultdict
from dataclasses import dataclass
from document.native_geometry import bounding_union,valid_bbox
from verification.algorithm_search.search import column

MARKERS=frozenset("=+-−±∓×÷/≤≥≠≈≡∑∫∂√∏→↔^")
CHANNELS=("LOCAL","FRACTION","SCRIPT","LABEL","MULTILINE")


@dataclass(frozen=True)
class Region:
    id:str
    glyph_refs:tuple
    stroke_refs:tuple
    bbox:tuple
    channels:tuple
    origins:tuple
    node_ids:tuple
    status:str="UNKNOWN"


def induced(ids,adjacency):
    remaining=set(ids)
    groups=[]
    while remaining:
        first=min(remaining)
        remaining.remove(first)
        group={first}
        stack=[first]
        while stack:
            x=stack.pop()
            neighbors=remaining.intersection(adjacency.get(x,()))
            remaining.difference_update(neighbors)
            group.update(neighbors)
            stack.extend(sorted(neighbors))
        groups.append(tuple(sorted(group)))
    return tuple(sorted(groups))


def assemble(page,inv,graph,structures,labels):
    nodes={n.id:n for n in graph.nodes}
    glyphs={g.ref:g for g in inv.glyphs}
    runs={n.id for n in graph.nodes if n.kind=="SYMBOL_RUN"}
    text={i:"".join(glyphs[r].char for r in nodes[i].refs) for i in runs}
    adj=defaultdict(set)
    above,below=defaultdict(set),defaultdict(set)
    for e in graph.edges:
        if e.kind=="RIGHT_NEAR":
            adj[e.source].add(e.target)
            adj[e.target].add(e.source)
        elif e.kind=="ABOVE_STROKE":
            above[e.target].add(e.source)
        elif e.kind=="BELOW_STROKE":
            below[e.target].add(e.source)
    line_groups=defaultdict(set)
    for i in runs:
        line_groups[nodes[i].span_ref[:2]].add(i)
    row_groups=tuple(sorted(group for ids in line_groups.values() for group in induced(ids,adj)))
    by_node={n:row for row in row_groups for n in row}
    structural={n for h in structures.hypotheses for _,n in h.roles if n in runs}
    label_nodes={n for l in labels.labels for n in l.node_ids}
    def eligible(ids):
        return (any(n in structural or n in label_nodes or MARKERS.intersection(text[n]) for n in ids)
                or all(len(text[n])<=2 for n in ids))
    def geometry(ids):
        return bounding_union([nodes[n].bbox for n in ids])
    raw={}
    def add(ids,channel,origin):
        ids=tuple(sorted(set(ids)))
        chosen=[nodes[n] for n in ids]
        g=tuple(sorted({r for n in chosen if n.kind=="SYMBOL_RUN" for r in n.refs}))
        s=tuple(sorted({r for n in chosen if n.kind=="HORIZONTAL_STROKE" for r in n.refs}))
        if not g:
            return
        box=geometry(ids)
        if not valid_bbox(box) or not (0<=box[0]<box[2]<=page.width and 0<=box[1]<box[3]<=page.height):
            return
        key=(g,s,box)
        rec=raw.setdefault(key,[set(),set(),set()])
        rec[0].add(channel)
        rec[1].add(origin)
        rec[2].update(ids)
    row_info=[]
    for i,row in enumerate(row_groups):
        ordered=tuple(sorted(row,key=lambda n:(nodes[n].bbox[0],nodes[n].bbox[2],n)))
        if eligible(ordered):
            add(ordered,"LOCAL","row:"+str(i))
            box=geometry(ordered)
            row_info.append((i,ordered,box,max(nodes[n].size for n in ordered),column(box,page.gutter)))
        for start in range(len(ordered)):
            for end in range(start+1,min(len(ordered),start+8)+1):
                ids=ordered[start:end]
                if eligible(ids):
                    add(ids,"LOCAL","window:%d:%d:%d"%(i,start,end))
    for stroke in sorted(above.keys()&below.keys()):
        upper=induced(above[stroke],adj)
        lower=induced(below[stroke],adj)
        for i,u in enumerate(upper):
            for j,l in enumerate(lower):
                if not set(u)&set(l):
                    add((*u,stroke,*l),"FRACTION","%s:%d:%d"%(stroke,i,j))
        if not above[stroke]&below[stroke]:
            add((*above[stroke],stroke,*below[stroke]),"FRACTION",stroke+":all")
    for h in structures.hypotheses:
        if h.kind not in ("SCRIPT","DUAL_SCRIPT"):
            continue
        roles=dict(h.roles)
        add((*by_node[roles["base"]],*(n for _,n in h.roles)),"SCRIPT",h.id)
    ls={l.id:l for l in labels.labels}
    for i,a in enumerate(labels.attachments):
        expanded=set(ls[a.label_id].node_ids)
        for n in a.anchor_node_ids:
            expanded.update(by_node.get(n,(n,)))
        add(expanded,"LABEL","a:"+str(i))
    # Directional, bounded nearest-row chains. The native gutter is respected;
    # multiple equally plausible alternatives remain in the LOCAL pool.
    # A chain is not a final multiline equation.
    by_column=defaultdict(list)
    for row in row_info:
        if row[4]>=0:
            by_column[row[4]].append(row)
    successor={}
    for rows in by_column.values():
        ordered=sorted(rows,key=lambda x:(x[2][1],x[0]))
        tops=[x[2][1] for x in ordered]
        max_size=max(x[3] for x in ordered)
        for row in ordered:
            i,_,box,size,col=row
            lo=bisect_left(tops,box[3])
            hi=bisect_right(tops,box[3]+1.5*max(size,max_size))
            choices=[]
            for other in ordered[lo:hi]:
                j,_,b,fs,c=other
                if j==i:
                    continue
                gap=b[1]-box[3]
                overlap=max(0,min(box[2],b[2])-max(box[0],b[0]))
                narrow=min(box[2]-box[0],b[2]-b[0])
                if 0<=gap<=1.5*max(size,fs) and narrow>0 and overlap>=.25*narrow:
                    choices.append((gap,-overlap,j,other))
            if choices:
                successor[i]=min(choices,key=lambda x:x[:3])[3]
    for seed in row_info:
        chosen=[seed]
        for _ in range(7):
            nxt=successor.get(chosen[-1][0])
            if nxt is None or nxt[0] in {x[0] for x in chosen}:
                break
            chosen.append(nxt)
            add((n for _,row,_,_,_ in chosen for n in row),"MULTILINE",
                "chain:"+":".join(str(x[0]) for x in chosen))
    out=[]
    for i,(key,rec) in enumerate(sorted(raw.items())):
        g,s,box=key
        channels,origins,ids=rec
        out.append(Region("a:"+str(i),g,s,box,tuple(sorted(channels)),tuple(sorted(origins)),tuple(sorted(ids))))
    return tuple(out)


def verify(regions,inv,graph):
    nodes={n.id:n for n in graph.nodes}
    glyphs={g.ref for g in inv.glyphs}
    seen=set()
    for i,r in enumerate(regions):
        key=(r.glyph_refs,r.stroke_refs,r.bbox)
        members=[nodes[n] for n in r.node_ids]
        g=tuple(sorted({ref for n in members if n.kind=="SYMBOL_RUN" for ref in n.refs}))
        s=tuple(sorted({ref for n in members if n.kind=="HORIZONTAL_STROKE" for ref in n.refs}))
        if (r.id!="a:"+str(i) or key in seen or not g or not set(g)<=glyphs or
            (g,s)!=(r.glyph_refs,r.stroke_refs) or r.bbox!=bounding_union([n.bbox for n in members]) or
            not r.channels or not set(r.channels)<=set(CHANNELS) or r.status!="UNKNOWN"):
            raise ValueError("Assembly source or identity drift")
        seen.add(key)
    return True
