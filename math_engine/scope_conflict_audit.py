"""Source-grounded containment diagnostics; never select or delete hypotheses."""
from .source import digest,require
from .forest_composition import leaves
from .packed_forest import frozen,linear
from .recursive_scope import attach,peer,native_lines,geometry

def script_parts(t):
    if t[0]!="NODE" or t[1]!="SCRIPT_LAYOUT":
        return None
    slots=dict(t[2])
    if set(slots) not in ({"base","upper"},{"base","lower"}) or len(slots["base"])!=1 or slots["base"][0][0]!="LEAF":
        return None
    k=next(k for k in slots if k!="base")
    return slots["base"][0][1],k,slots[k]

def native_contiguous(order,successor):
    return bool(order) and all(successor.get(a)==b for a,b in zip(order,order[1:]))

def supported_script(t,raw):
    p=script_parts(t)
    if p is None:
        return False
    a,kind,items=p
    order=linear(t)
    if not order or len(order)<2 or attach(raw[a],raw[order[1]])!=kind:
        return False
    prev=None
    first=order[1]
    for item in items:
        seq=linear(item)
        if not seq:
            return False
        if prev is not None and not peer(raw[first],raw[prev],raw[seq[0]]):
            return False
        if item[0]!="LEAF" and not supported_script(item,raw):
            return False
        prev=seq[-1]
    return True

def root_sequence(t):
    if t[0]!="NODE" or not t[1].endswith("ROOT_LAYOUT"):
        return None
    slots=dict(t[2])
    scope=slots.get("scope",())
    if len(scope)!=1 or scope[0][0]!="NODE" or scope[0][1]!="SEQUENCE_LAYOUT":
        return None
    items=dict(scope[0][2]).get("items",())
    return tuple(i[1] for i in items) if all(i[0]=="LEAF" for i in items) else None

def audit_pair(outer,child,raw,agreement,successor):
    all_ids=leaves(outer)
    require(leaves(child)<all_ids and all_ids<=raw.keys(),"Foreign containment evidence")
    result={"status":"UNRESOLVED_CONTAINMENT","source_ids":tuple(sorted(all_ids)),
            "api_agreement_all":all_ids<=agreement,"native_order":None,"outer_slot_order":None,
            "overlaid_marks":(),"skipped_leaves":(),"geometry_evidence":(),"selection":"NONE"}
    if not all(geometry(raw[k]) for k in all_ids):
        return result
    op,cp=script_parts(outer),script_parts(child)
    if op and cp and op[:2]==cp[:2]:
        order,small=linear(outer),linear(child)
        result["native_order"]=order
        if not order or not small or not all_ids<=agreement or not native_contiguous(order,successor) or not supported_script(outer,raw):
            return result
        result["geometry_evidence"]=tuple((k,raw[k].origin,raw[k].size,raw[k].bbox) for k in order)
        if op[2][:len(cp[2])]==cp[2] and len(cp[2])<len(op[2]):
            result["status"]="PARTIAL_ORDERED_SLOT_PREFIX"
        elif len(cp[2])==1 and cp[2][0][0]=="LEAF" and len(op[2])==1 and op[2][0][0]=="NODE":
            nested=script_parts(op[2][0])
            target=cp[2][0][1]
            if nested and target in leaves(op[2][0]) and target!=nested[0] and attach(raw[op[0]],raw[target])==cp[1]:
                result["status"]="COMPETING_DIRECT_VS_NESTED_ATTACHMENT"
                result["skipped_leaves"]=tuple(k for k in order if k not in leaves(child))
        return result
    seq=root_sequence(outer)
    if seq and cp:
        base=cp[0]
        if base not in seq:
            return result
        positions=[seq.index(k) for k in leaves(child) if k in seq]
        if len(positions)!=len(leaves(child)):
            return result
        middle=seq[min(positions):max(positions)+1]
        marks=[]
        g=raw[base]
        for k in middle:
            q=raw[k]
            if k not in leaves(child) and q.text=="¯" and k.split(":")[:3]==base.split(":")[:3] and min(g.bbox[2],q.bbox[2])>max(g.bbox[0],q.bbox[0]) and abs(g.origin[1]-q.origin[1])<=.12*min(g.size,q.size):
                marks.append(k)
        result["outer_slot_order"]=seq
        result["overlaid_marks"]=tuple(marks)
        result["geometry_evidence"]=tuple((k,raw[k].origin,raw[k].size,raw[k].bbox) for k in seq)
        if marks and all_ids<=agreement:
            result["status"]="OVERLAID_MARK_ORDER_AMBIGUITY"
        elif marks:
            result["status"]="OVERLAID_MARK_WITH_UNVERIFIED_API_LINK"
    return result

def audit(record,raw,agreement,lines=None):
    roots={h["id"]:frozen(h["tree"]) for h in record["root_hypotheses"]}
    require(all(digest(t)==k for k,t in roots.items()),"Root hash drift")
    successor={a:b for line in (native_lines(raw) if lines is None else lines) for a,b in zip(line,line[1:])}
    rows=[]
    for a,b,k in record["pair_audit"]:
        if k!="CONTAINMENT_WITHOUT_SUBTREE":
            continue
        x,y=(a,b) if leaves(roots[b])<leaves(roots[a]) else (b,a)
        rows.append({"outer":x,"child":y,**audit_pair(roots[x],roots[y],raw,agreement,successor)})
    return tuple(rows)
