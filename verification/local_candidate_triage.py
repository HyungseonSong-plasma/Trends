"""Source-only review priority and reversible direct redundancy suppression."""
from dataclasses import dataclass
from itertools import product
from collections import Counter
from verification.doclaynet_audit.runner import require
from verification.doclaynet_reference.runner import canonical,digest
from verification.recall_screening.screen import edges,matching
from verification.reference_localization import iou,valid_box

MATH={"relation","operator","bar","open","close","digit"}


def profiles(plan):
    s=plan["profiles"]
    out=[{"id":0,"iou":None,"glyph_jaccard":None,"ranking":"evidence","gate":"all"},
         {"id":1,"iou":None,"glyph_jaccard":None,"ranking":"evidence","gate":"math_or_label"}]
    for a,b,r,g in product(s["iou"],s["glyph_jaccard"],s["ranking"],s["gate"]):
        out.append({"id":len(out),"iou":a,"glyph_jaccard":b,"ranking":r,"gate":g})
    return out


@dataclass(frozen=True)
class Evidence:
    bits:int
    count:int
    prose:float
    math_fraction:float
    blocked:int
    explicit:bool
    gate:bool
    category:str


def features(page,qs):
    glyphs={}
    lines={}
    for l in page.lines:
        k=tuple(l.ref)
        require(k not in lines,"Duplicate line identity")
        lines[k]=l
        for g in l.features:
            ref=tuple(g.ref)
            require(ref not in glyphs,"Duplicate glyph identity")
            glyphs[ref]=g
    significant=[r for r,g in glyphs.items() if g.role!="space"]
    index={r:i for i,r in enumerate(significant)}
    out=[]
    for q in qs:
        refs={tuple(r) for r in q["glyph_refs"]}
        ls=[lines[tuple(r)] for r in q["line_refs"]]
        require(bool(refs) and bool(ls) and refs<=glyphs.keys() and len(refs)==len(q["glyph_refs"]),"Invalid proposal membership")
        require(len({l.ref for l in ls})==len(ls) and refs<=set().union(*(l.glyphs for l in ls)),"Invalid proposal line ownership")
        bits=0
        roles=Counter()
        for r in refs:
            if r in index:
                bits|=1<<index[r]
                roles[glyphs[r].role]+=1
        count=bits.bit_count()
        label=any(l.label is not None and (sig:={tuple(g.ref) for g in l.features if g.role!="space"}) and sig<=refs for l in ls)
        explicit=bool(roles["relation"] or roles["operator"] or label)
        gate=bool(explicit or roles["bar"])
        category="RELATION_OPERATOR_OR_LABEL" if explicit else "OTHER_MATH_SIGNAL" if any(roles[r] for r in MATH) else "NO_EXPLICIT_MATH_SIGNAL"
        out.append(Evidence(bits,count,sum(l.words for l in ls)/len(ls),
                            sum(roles[r] for r in MATH)/max(1,count),sum(l.blocked for l in ls),explicit,gate,category))
    return out


def rank(fs,mode):
    def key(i):
        f=fs[i]
        if mode=="evidence":
            return (not f.explicit,f.prose,-f.math_fraction,f.blocked,f.count,i)
        if mode=="compact":
            return (f.prose,f.count,not f.explicit,-f.math_fraction,f.blocked,i)
        raise ValueError("Unknown rank")
    return sorted(range(len(fs)),key=key)


def conflict_masks(qs,fs,ious,jaccards):
    """A sweep by x start, testing only positive-area geometric intersections."""
    masks={(a,b):[0]*len(qs) for a,b in product(ious,jaccards)}
    boxes=[q["bbox_1000"] for q in qs]
    require(all(valid_box(b) for b in boxes),"Invalid proposal box")
    order=sorted(range(len(qs)),key=lambda i:(boxes[i][0],i))
    active=[]
    min_iou=min(ious)
    min_j=min(jaccards)
    for i in order:
        a=boxes[i]
        active=[j for j in active if boxes[j][2]>a[0]]
        if fs[i].count:
            for j in active:
                b=boxes[j]
                if not fs[j].count or b[3]<=a[1] or a[3]<=b[1]:
                    continue
                common=(fs[i].bits&fs[j].bits).bit_count()
                if not common:
                    continue
                jac=common/(fs[i].count+fs[j].count-common)
                if jac<min_j:
                    continue
                v=iou(a,b)
                if v<min_iou:
                    continue
                for aa in ious:
                    if v<aa:
                        continue
                    for bb in jaccards:
                        if jac>=bb:
                            m=masks[aa,bb]
                            m[i]|=1<<j
                            m[j]|=1<<i
        active.append(i)
    return masks


def retain(order,gate_mask,conflicts=None):
    """Every suppressed item has a direct, retained representative."""
    if conflicts is None:
        return gate_mask,[]
    remaining=gate_mask
    kept=0
    links=[]
    for i in order:
        bit=1<<i
        if not remaining&bit:
            continue
        kept|=bit
        remaining&=~bit
        hit=remaining&conflicts[i]
        remaining&=~hit
        while hit:
            b=hit&-hit
            links.append([b.bit_length()-1,i])
            hit^=b
    require(not remaining and kept.bit_count()+len(links)==gate_mask.bit_count(),"Suppression accounting drift")
    return kept,sorted(links)


def assess_profiles(page,qs,refs,plan):
    require(len({q["candidate_id"] for q in qs})==len(qs),"Duplicate candidate identity")
    fs=features(page,qs)
    cs=profiles(plan)
    n=len(qs)
    all_mask=(1<<n)-1
    math_mask=sum(1<<i for i,f in enumerate(fs) if f.gate)
    es=edges([{"bbox":r["bbox_1000"]} for r in refs],[q["bbox_1000"] for q in qs])
    prior_covered,prior=matching(es,all_mask)
    prior_ids={refs[i]["region_id"] for i in prior.values()}
    masks=conflict_masks(qs,fs,plan["profiles"]["iou"],plan["profiles"]["glyph_jaccard"])
    ranks={r:rank(fs,r) for r in plan["profiles"]["ranking"]}
    rows=[]
    for c in cs:
        gate=all_mask if c["gate"]=="all" else math_mask
        conflicts=None if c["iou"] is None else masks[c["iou"],c["glyph_jaccard"]]
        kept,links=retain(ranks[c["ranking"]],gate,conflicts)
        covered,owners=matching(es,kept)
        ids={refs[i]["region_id"] for i in owners.values()}
        rows.append({"id":c["id"],"retained":kept.bit_count(),"gated_out":n-gate.bit_count(),
                     "suppressed":len(links),"kept_mask":hex(kept),"links":links,"covered":covered,
                     "matched":len(ids),"lost":sorted(prior_ids-ids),"matched_ids":sorted(ids)})
    return {"candidate_ids":[q["candidate_id"] for q in qs],"categories":dict(Counter(f.category for f in fs)),
            "category_by_candidate":[f.category for f in fs],"math_gate_mask":hex(math_mask),
            "baseline_candidates":n,"baseline_covered":prior_covered,"baseline_matched_ids":sorted(prior_ids),
            "trials":rows}


def select(cs,rows,expected):
    trials=[]
    for c in cs:
        values=[r["trials"][c["id"]] for r in rows]
        require(all(t["id"]==c["id"] for t in values),"Trial order drift")
        trials.append({"config":c,"retained":sum(t["retained"] for t in values),
                       "gated_out":sum(t["gated_out"] for t in values),"suppressed":sum(t["suppressed"] for t in values),
                       "covered":sum(t["covered"] for t in values),"matched":sum(t["matched"] for t in values),
                       "lost":sorted(i for t in values for i in t["lost"])})
    valid=[t for t in trials if t["covered"]==t["matched"]==expected and not t["lost"]]
    return min(valid,key=lambda t:(t["retained"],t["config"]["id"]),default=None),trials
