"""H02: reference-free fusion of frozen region and graph hypotheses.

No ownership or semantic claim. Equal typed support is deduplicated;
different support and alternative roles remain separate.
"""
from collections import defaultdict,Counter
from dataclasses import dataclass
from document.native_geometry import bounding_union,valid_bbox
from verification.native_primitives.inventory import hash_native


@dataclass(frozen=True)
class Candidate:
    id: str
    glyph_refs: tuple
    stroke_refs: tuple
    bbox: tuple
    channels: tuple
    origins: tuple
    structures: tuple
    attachments: tuple
    lexical_labels: tuple
    crossing_structures: tuple
    crossing_attachments: tuple
    overlap_group: str
    group_size: int
    status: str


def components(graph,kinds):
    parent={n.id:n.id for n in graph.nodes}
    def root(x):
        while parent[x]!=x:
            parent[x]=parent[parent[x]]
            x=parent[x]
        return x
    for e in graph.edges:
        if kinds is not None and e.kind not in kinds:
            continue
        a,b=root(e.source),root(e.target)
        if a!=b:
            parent[max(a,b)]=min(a,b)
    groups=defaultdict(list)
    for n in graph.nodes:
        groups[root(n.id)].append(n.id)
    return tuple(sorted(tuple(sorted(v)) for v in groups.values()))


def fuse(page,inv,graph,structures,labels,old_pool,keys,screened):
    nodes={n.id:n for n in graph.nodes}
    glyphs={g.ref:g for g in inv.glyphs}
    raw={}
    def add(grefs,srefs,box,channel,origin):
        g=tuple(sorted(set(grefs)))
        s=tuple(sorted(set(srefs)))
        box=tuple(box)
        if not g or not valid_bbox(box) or not (0<=box[0]<box[2]<=page.width and 0<=box[1]<box[3]<=page.height):
            return
        if not set(g)<=glyphs.keys():
            raise ValueError("Unknown glyph reference")
        key=(g,s,box)
        rec=raw.setdefault(key,[set(),set()])
        rec[0].add(channel)
        rec[1].add(origin)
    def node_support(ids):
        chosen=[nodes[n] for n in sorted(set(ids))]
        g=tuple(sorted(r for n in chosen if n.kind=="SYMBOL_RUN" for r in n.refs))
        s=tuple(sorted(r for n in chosen if n.kind=="HORIZONTAL_STROKE" for r in n.refs))
        return g,s,bounding_union([n.bbox for n in chosen])
    def add_nodes(ids,channel,origin):
        if ids:
            g,s,box=node_support(ids)
            add(g,s,box,channel,origin)
    for i,key in enumerate(keys):
        add(key[0],(),key[1],"D3","d3:"+str(i))
        if i in screened:
            add(key[0],(),key[1],"D4","d3:"+str(i))
    for channel,kinds in (("RIGHT_COMPONENT",{"RIGHT_NEAR"}),("RELATION_COMPONENT",None)):
        for i,ids in enumerate(components(graph,kinds)):
            add_nodes(ids,channel,channel+":"+str(i))
    hs={h.id:h for h in structures.hypotheses}
    ls={l.id:l for l in labels.labels}
    for h in structures.hypotheses:
        add_nodes([n for _,n in h.roles],"COMPOSITE",h.id)
    for i,a in enumerate(labels.attachments):
        add_nodes((*ls[a.label_id].node_ids,*a.anchor_node_ids),"LABEL_ATTACHMENT","a:"+str(i))
    # Index relation support by exact typed primitive refs, including stroke IDs.
    # For legacy glyph-only regions, a stroke is never silently assigned; a
    # contained glyph projection with missing vector evidence stays crossing.
    support={}
    inverted=defaultdict(set)
    def put(kind,ident,ids):
        g,s,_=node_support(ids)
        refs=frozenset([("g",x) for x in g]+[("s",x) for x in s])
        key=(kind,ident)
        support[key]=refs
        for ref in refs:
            inverted[ref].add(key)
    for h in structures.hypotheses:
        put("structure",h.id,[n for _,n in h.roles])
    for i,a in enumerate(labels.attachments):
        put("attachment","a:"+str(i),(*ls[a.label_id].node_ids,*a.anchor_node_ids))
    for l in labels.labels:
        put("label",l.id,l.node_ids)
    ordered=sorted(raw)
    # Shared-glyph connected components are conflict *contexts*, not proof
    # of mutually exclusive expressions. Store compact groups, not O(N^2)
    # pairwise conflict edges. Different support remains distinct.
    parent=list(range(len(ordered)))
    owner={}
    def find(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    for i,(g,s,box) in enumerate(ordered):
        for ref in g:
            j=owner.setdefault(ref,i)
            a,b=find(i),find(j)
            if a!=b:
                parent[max(a,b)]=min(a,b)
    group_counts=Counter(find(i) for i in range(len(ordered)))
    output=[]
    for i,(g,s,box) in enumerate(ordered):
        typed=frozenset([("g",x) for x in g]+[("s",x) for x in s])
        touched=set()
        for ref in typed:
            touched.update(inverted.get(ref,()))
        contained=defaultdict(list)
        crossing=defaultdict(list)
        for key in sorted(touched):
            (contained if support[key]<=typed else crossing)[key[0]].append(key[1])
        channels,origins=raw[(g,s,box)]
        # Distinguish contained alternatives from a uniquely resolved AST.
        # Multiple structural role alternatives remain explicit, even if
        # they may represent legitimate nesting.
        status=("AMBIGUOUS" if group_counts[find(i)]>1 or len(contained["structure"])>1 or
                len(contained["attachment"])>1 else "UNKNOWN")
        output.append(Candidate("c:"+str(i),g,s,box,tuple(sorted(channels)),tuple(sorted(origins)),
                    tuple(contained["structure"]),tuple(contained["attachment"]),tuple(contained["label"]),
                    tuple(crossing["structure"]),tuple(crossing["attachment"]),
                    "g:"+str(find(i)),group_counts[find(i)],status))
    return tuple(output)


def verify(candidates,inv,graph,structures,labels):
    glyphs={g.ref for g in inv.glyphs}
    strokes={ref for n in graph.nodes if n.kind=="HORIZONTAL_STROKE" for ref in n.refs}
    hs={h.id:h for h in structures.hypotheses}
    ls={l.id:l for l in labels.labels}
    nodes={n.id:n for n in graph.nodes}
    group=Counter(c.overlap_group for c in candidates)
    seen=set()
    owners={}
    def typed(ids):
        return {("g" if nodes[n].kind=="SYMBOL_RUN" else "s",r)
                for n in ids for r in nodes[n].refs}
    support={h.id:typed([n for _,n in h.roles]) for h in hs.values()}
    attachments={"a:"+str(i):typed((*ls[a.label_id].node_ids,*a.anchor_node_ids))
                 for i,a in enumerate(labels.attachments)}
    lexical={l.id:typed(l.node_ids) for l in ls.values()}
    for i,c in enumerate(candidates):
        key=(c.glyph_refs,c.stroke_refs,c.bbox)
        if (key in seen or c.id!="c:"+str(i) or not c.glyph_refs or not set(c.glyph_refs)<=glyphs or
            not set(c.stroke_refs)<=strokes or c.status not in ("UNKNOWN","AMBIGUOUS") or
            c.group_size!=group[c.overlap_group]):
            raise ValueError("Candidate identity or support drift")
        seen.add(key)
        for ref in c.glyph_refs:
            if owners.setdefault(ref,c.overlap_group)!=c.overlap_group:
                raise ValueError("Shared glyph group drift")
        refs={("g",r) for r in c.glyph_refs}|{("s",r) for r in c.stroke_refs}
        for ids,mapping,inside in ((c.structures,support,True),(c.crossing_structures,support,False),
                                  (c.attachments,attachments,True),(c.crossing_attachments,attachments,False),
                                  (c.lexical_labels,lexical,True)):
            for ident in ids:
                relation=mapping[ident]
                if (inside and not relation<=refs) or (not inside and (not relation&refs or relation<=refs)):
                    raise ValueError("Relation support drift")
    return True


def snapshot(candidates):
    from dataclasses import asdict
    return hash_native([asdict(c) for c in candidates])
