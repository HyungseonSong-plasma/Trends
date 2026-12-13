"""Engine-neutral observation graph and source-only proposal generation."""
from dataclasses import dataclass
from collections import defaultdict
from math import floor,isfinite
from .source import digest,require,valid_box

ANCHORS=frozenset("=≤≥≠≈≡∑∏∫∮∬∭√∛∜∂±×÷→↔")
@dataclass(frozen=True)
class Observation:
    id: str
    kind: str
    bbox: tuple
    origin: tuple=()
    text: str | None=None
    size: float | None=None
    active: bool=False
    rule_y: float | None=None

@dataclass(frozen=True)
class GraphInput:
    bundle_id: str
    width: float
    height: float
    observations: tuple[Observation,...]
    # Links carry all alternative raw observations, even when ambiguous.
    raw_links: tuple[tuple,...]
    def validate(self):
        ids={n.id for n in self.observations}
        require(len(ids)==len(self.observations) and self.width>0 and self.height>0,"Invalid graph roster")
        require(all(a in ids and set(bs)<=ids for a,bs,_,_ in self.raw_links),"Foreign evidence link")
        require(all(not n.active or (n.kind=="TRACE" and valid_box(n.bbox) and len(n.origin)==2 and all(isfinite(x) for x in n.origin) and n.size is not None and n.size>0) or (n.kind=="PATH" and n.rule_y is not None) for n in self.observations),"Invalid active observation")

def height(n):
    return n.size

def center(n):
    return ((n.bbox[0]+n.bbox[2])/2,(n.bbox[1]+n.bbox[3])/2)

class Index:
    def __init__(self,nodes,cell):
        self.cell=cell
        self.grid=defaultdict(list)
        for n in nodes:
            self.grid[self.key(*n.origin)].append(n)
    def key(self,x,y):
        return floor(x/self.cell),floor(y/self.cell)
    def query(self,x0,y0,x1,y1):
        a,b=self.key(x0,y0)
        z,w=self.key(x1,y1)
        for i in range(a,z+1):
            for j in range(b,w+1):
                for n in self.grid.get((i,j),()):
                    x,y=n.origin
                    if x0<=x<=x1 and y0<=y<=y1:
                        yield n

def build(inp,c):
    inp.validate()
    glyphs=[n for n in inp.observations if n.active and n.kind=="TRACE"]
    bars=[n for n in inp.observations if n.active and n.kind=="PATH"]
    idx=Index(glyphs,c["cell_points"])
    max_h=max((height(n) for n in glyphs),default=1)
    edges=set()
    for a in glyphs:
        h=height(a)
        x,y=a.origin
        right=a.bbox[2]
        options=[]
        # Search bounded by glyph size and extent, not whole native line.
        for b in idx.query(x,y-c["baseline_tolerance"]*h,right+c["horizontal_max_gap_height"]*h+h*.25,y+c["baseline_tolerance"]*h):
            if b.id==a.id or b.origin[0]<=x:
                continue
            H=min(h,height(b))
            gap=b.bbox[0]-right
            if abs(b.origin[1]-y)<=c["baseline_tolerance"]*H and H/max(h,height(b))>=c["size_ratio"] and -.4*H<=gap<=c["horizontal_max_gap_height"]*H:
                options.append((max(0,gap)/H,b.id))
        if options:
            best=min(v for v,_ in options)
            edges.update(("HORIZONTAL",a.id,b) for v,b in options if v<=best+c["nearest_tie"])
        # A base is a small local anchor candidate, never an interpreted operator.
        if not a.text or not (a.text.isalnum() or a.text in ")]}∂"):
            continue
        for b in idx.query(x-.4*h,y-c["script_max_shift"]*h,right+c["script_gap_height"]*h+h*.25,y+c["script_max_shift"]*h):
            if a.id==b.id or height(b)>c["size_ratio"]*h:
                continue
            dy=b.origin[1]-y
            gap=b.bbox[0]-right
            if c["script_min_shift"]*h<=abs(dy)<=c["script_max_shift"]*h and -.4*h<=gap<=c["script_gap_height"]*h and b.bbox[0]>=a.bbox[0]:
                edges.add(("UPPER" if dy<0 else "LOWER",a.id,b.id))
    for a in bars:
        x0,_,x1,_=a.bbox
        y=a.rule_y
        above=[]
        below=[]
        for b in idx.query(x0-max_h*.25,y-2.5*max_h,x1+max_h*.25,y+2.5*max_h):
            x,cy=center(b)
            h=height(b)
            if not x0<=x<=x1:
                continue
            if cy<y and b.bbox[3]<=y+.35*h and max(0,y-b.bbox[3])<=c["bar_side_gap_height"]*h:
                above.append(b.id)
            elif cy>y and b.bbox[1]>=y-.35*h and max(0,b.bbox[1]-y)<=c["bar_side_gap_height"]*h:
                below.append(b.id)
        if above and below:
            edges.update(("ABOVE_RULE",a.id,b) for b in above)
            edges.update(("BELOW_RULE",a.id,b) for b in below)
    nodes=tuple(n.id for n in inp.observations)
    active={n.id for n in inp.observations if n.active}
    require(all(a!=b and a in active and b in active for _,a,b in edges),"Invalid graph edge")
    return {"input_id":inp.bundle_id,"nodes":nodes,"active_nodes":tuple(sorted(active)),"edges":tuple(sorted(edges))}

def proposals(inp,graph):
    gm={n.id:n for n in inp.observations if n.active}
    all_edges=graph["edges"]
    out={}
    for mode in ("HORIZONTAL","CONNECTED"):
        parent={k:k for k in gm}
        def find(k):
            while parent[k]!=k:
                parent[k]=parent[parent[k]]
                k=parent[k]
            return k
        for kind,a,b in all_edges:
            if mode=="HORIZONTAL" and kind!="HORIZONTAL":
                continue
            x,y=find(a),find(b)
            if x!=y:
                parent[max(x,y)]=min(x,y)
        groups=defaultdict(list)
        for k in gm:
            groups[find(k)].append(k)
        linked_rules={a for kind,a,b in all_edges if kind=="ABOVE_RULE"} if mode=="CONNECTED" else set()
        for ids in groups.values():
            if not any(gm[k].kind=="TRACE" and gm[k].text in ANCHORS or k in linked_rules for k in ids):
                continue
            if not any(gm[k].kind=="TRACE" for k in ids):
                continue
            key=tuple(sorted(ids))
            if key in out:
                out[key]["channels"].append(mode)
                continue
            bs=[gm[k].bbox for k in ids]
            box=[max(0,min(b[0] for b in bs)),max(0,min(b[1] for b in bs)),min(inp.width,max(b[2] for b in bs)),min(inp.height,max(b[3] for b in bs))]
            if not valid_box(box):
                continue
            normal=tuple(1000*v/d for v,d in zip(box,(inp.width,inp.height,inp.width,inp.height)))
            out[key]={"object_id":digest([inp.bundle_id,key]),"bbox":normal,"members":key,"channels":[mode]}
    return tuple(out[k] for k in sorted(out))
