"""Preserve legacy region membership while projecting new spatial evidence."""
from collections import defaultdict,Counter
from .source import digest,require,valid_box

def raw_id(ref):
    return "R:"+":".join(str(i) for i in ref)

class FusionIndex:
    def __init__(self,inp,graph):
        inp.validate()
        require(graph["input_id"]==inp.bundle_id,"Graph input drift")
        self.inp=inp
        self.nodes={n.id:n for n in inp.observations}
        require(set(graph["nodes"])==set(self.nodes) and len(graph["nodes"])==len(self.nodes),"Graph roster drift")
        self.active=set(graph["active_nodes"])
        require(self.active=={n.id for n in inp.observations if n.active},"Active roster drift")
        self.trace_to_raw={}
        self.raw_to_trace={}
        self.raw_options=defaultdict(list)
        for t,rs,status,agreement in inp.raw_links:
            require(self.nodes[t].kind=="TRACE" and all(self.nodes[r].kind=="RAW" for r in rs),"Wrong observation kinds")
            for r in rs:
                self.raw_options[r].append((t,status,agreement))
            if status=="MUTUAL_UNIQUE":
                require(len(rs)==1 and rs[0] not in self.raw_to_trace and t not in self.trace_to_raw,"Nonunique mutual link")
                self.trace_to_raw[t]=rs[0]
                self.raw_to_trace[rs[0]]=(t,agreement)
        self.incident=defaultdict(set)
        for k,a,b in graph["edges"]:
            require(a in self.active and b in self.active and a!=b,"Invalid graph edge")
            e=(k,a,b)
            self.incident[a].add(e)
            self.incident[b].add(e)

    def fuse(self,candidate_id,bbox,raw_refs):
        require(bool(candidate_id) and valid_box(bbox) and all(0<=v<=1000 for v in bbox),"Invalid legacy region")
        refs=tuple(sorted(tuple(r) for r in raw_refs))
        require(bool(refs) and len(refs)==len(set(refs)),"Duplicate or empty legacy membership")
        owned={raw_id(r) for r in refs}
        require(all(r in self.nodes and self.nodes[r].kind=="RAW" for r in owned),"Missing raw observation")
        mapping=[]
        active_trace={}
        counts=Counter()
        for r in sorted(owned):
            link=self.raw_to_trace.get(r)
            if link is None:
                opts=tuple(sorted(self.raw_options[r]))
                status="AMBIGUOUS" if opts else "UNMATCHED"
                mapping.append({"raw":r,"status":status,"options":opts})
            else:
                t,agreement=link
                status="ACTIVE_MUTUAL" if t in self.active else "INACTIVE_MUTUAL"
                mapping.append({"raw":r,"status":status,"trace":t,"unicode_relation":agreement})
                counts["unicode_"+agreement]+=1
                if t in self.active:
                    active_trace[t]=r
            counts["mapping_"+status]+=1
        inc=set()
        for t in active_trace:
            inc.update(self.incident[t])
        paths=defaultdict(set)
        for k,a,b in inc:
            if k in ("ABOVE_RULE","BELOW_RULE") and self.nodes[a].kind=="PATH" and b in active_trace:
                paths[a].add(k)
        box=tuple(v*d/1000 for v,d in zip(bbox,(self.inp.width,self.inp.height,self.inp.width,self.inp.height)))
        included=set()
        path_evidence=[]
        for p,kinds in sorted(paths.items()):
            x0,y0,x1,y1=self.nodes[p].bbox
            # Small floating point allowance, not a geometry expansion.
            inside=box[0]-1e-6<=x0<=x1<=box[2]+1e-6 and box[1]-1e-6<=y0<=y1<=box[3]+1e-6
            eligible=inside and kinds=={"ABOVE_RULE","BELOW_RULE"}
            if eligible:
                included.add(p)
            path_evidence.append({"path":p,"internal_kinds":sorted(kinds),"inside":inside,"included":eligible})
        edges=[]
        boundary=[]
        def project(k):
            return active_trace.get(k,k if k in included else None)
        for k,a,b in sorted(inc):
            x,y=project(a),project(b)
            if x is not None and y is not None:
                require(x!=y,"Projected self edge")
                edges.append({"kind":k,"source":x,"target":y,"trace_edge":(k,a,b)})
            else:
                boundary.append((k,a,b))
        universe=owned|included
        require(all(e["source"] in universe and e["target"] in universe for e in edges),"Foreign projected endpoint")
        require(sum(counts["mapping_"+k] for k in ("ACTIVE_MUTUAL","INACTIVE_MUTUAL","AMBIGUOUS","UNMATCHED"))==len(refs),"Mapping accounting")
        # Connected components are diagnostic only, not new candidate boxes.
        parent={r:r for r in universe}
        def find(r):
            while parent[r]!=r:
                parent[r]=parent[parent[r]]
                r=parent[r]
            return r
        used=set()
        for e in edges:
            a,b=e["source"],e["target"]
            used.update((a,b))
            x,y=find(a),find(b)
            if x!=y:
                parent[max(x,y)]=min(x,y)
        counts.update(raw_leaves=len(refs),path_leaves=len(included),projected_edges=len(edges),boundary_edges=len(boundary),
                      incident_paths=len(paths),excluded_paths=len(paths)-len(included),connected_leaves=len(used),
                      isolated_leaves=len(universe-used),components=len({find(k) for k in used}))
        counts.update("edge_"+e["kind"] for e in edges)
        return {"candidate_id":candidate_id,"bbox_1000":bbox,"source_glyph_refs":refs,"source_glyph_sha256":digest(refs),
                "bundle_id":self.inp.bundle_id,"raw_mappings":mapping,"path_evidence":path_evidence,
                "layout_universe":sorted(universe),"projected_edges":edges,"boundary_edges":boundary,"counts":dict(counts),
                "semantic_ast":"NOT_EVALUATED","layout_status":"EVIDENCE_ONLY"}
