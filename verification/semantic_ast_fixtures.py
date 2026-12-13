"""Synthetic source/layout fixtures with explicit expected semantic trees."""
from dataclasses import replace
from math_engine.source import SourceRef
from math_engine.spatial import SpatialGraph
from math_engine.layout import LayoutNode,LayoutSlot,LayoutItem,LayoutAlternative,ParseForest
from math_engine.semantic import ValidationReport,ValidationFinding,ValidationLayer,ValidationStatus as S
from math_engine.semantic_admission import LayoutAdmission
from math_engine.semantic_registry import Vocabulary,Symbol,Quantity
from math_engine.semantic_interpreter import TokenBinding,synthetic_snapshot,interpret_synthetic,expression_tree

def T(kind,observed,value=None):return (kind,observed,observed if value is None else value)
def num(x):return T("NUMBER",str(x))
def sym(x):return T("SYMBOL",x,"s:"+x)
def op(x,v):return T("OPERATOR",x,v)
def seq(*items):return {"kind":"SEQUENCE_LAYOUT","slots":{"items":items}}
def power(base,*upper):return {"kind":"SCRIPT_LAYOUT","slots":{"base":(base,),"upper":upper},"power":True}
def frac(n,d):return {"kind":"FRACTION_LAYOUT","slots":{"numerator":n,"denominator":d,"rule":(T("FRACTION_RULE","","fraction_rule"),)}}
def root(*scope):return {"kind":"SQUARE_ROOT_LAYOUT","slots":{"operator":(T("ROOT","√"),),"scope":scope}}
def N(x):return ("NUMBER",str(x))
def V(x,q=None):return ("SYMBOL","s:"+x,q)
def O(x,*args):return ("OPERATOR",x,args)

def fixture(name,tree,quantity=False):
    fid="synthetic:"+name
    refs=[]
    nodes=[]
    bindings=[]
    powers=[]
    symbols={}
    def visit(t):
        if not isinstance(t,dict):
            k,observed,value=t
            ref=SourceRef(synthetic_snapshot(fid),"paint" if k=="FRACTION_RULE" else "glyph",str(len(refs)))
            refs.append(ref)
            bindings.append(TokenBinding(ref,k,observed,value))
            if k=="SYMBOL":symbols[value]=Symbol(value,"fixture-scope",observed)
            return LayoutItem(source=ref)
        nid="layout:"+str(len(nodes))
        # Reserve ID before recursive descent.
        index=len(nodes)
        nodes.append(None)
        slots=tuple(LayoutSlot(k,tuple(visit(v) for v in values)) for k,values in t["slots"].items())
        nodes[index]=LayoutNode(nid,t["kind"],slots)
        if t.get("power"):powers.append(nid)
        return LayoutItem(node_id=nid)
    item=visit(tree)
    graph=SpatialGraph(fid,tuple(refs),(),())
    alt=LayoutAlternative("fixture-selected",tuple(nodes),(item,),(),("synthetic fixture only",))
    forest=ParseForest(graph.id,tuple(refs),(alt,),alt.alternative_id)
    report=ValidationReport(forest.id,"fixture-v1","synthetic-fixture-only",tuple(ValidationFinding(k,S.PASS if k==ValidationLayer.STRUCTURE else S.NOT_EVALUATED,"synthetic assertion",("fixture expected layout",) if k==ValidationLayer.STRUCTURE else ()) for k in ValidationLayer))
    claim=LayoutAdmission(forest.id,alt.alternative_id,S.PASS,S.PASS,S.PASS,("fixture",),("fixture",),("fixture",),(),(),"SYNTHETIC_FIXTURE_NOT_HUMAN_REVIEW",report)
    q=(Quantity("q:x","fixture quantity","fixture-unit"),) if quantity else ()
    links=(("s:x","q:x"),) if quantity else ()
    vocab=Vocabulary(tuple(sorted(symbols.values(),key=lambda s:s.id)),q,links)
    return {"graph":graph,"forest":forest,"claim":claim,"bindings":tuple(bindings),"vocabulary":vocab,"power_nodes":tuple(powers),"fixture_id":fid}
def positives():
    x,y,z=sym("x"),sym("y"),sym("z")
    plus=op("+","add");minus=op("-","subtract");mul=op("×","multiply");div=op("/","divide");eq=op("=","equal")
    l,r=T("LPAREN","("),T("RPAREN",")")
    return (
        ("precedence",seq(x,plus,num(2),mul,y),O("add",V("x"),O("multiply",N(2),V("y"))),False),
        ("left_associativity",seq(x,minus,y,minus,z),O("subtract",O("subtract",V("x"),V("y")),V("z")),False),
        ("unary",seq(op("−","negate"),x,mul,y),O("multiply",O("negate",V("x")),V("y")),False),
        ("grouping",seq(l,x,plus,y,r,mul,z),O("multiply",O("add",V("x"),V("y")),V("z")),False),
        ("fraction",frac((x,plus,num(1)),(y,)),O("divide",O("add",V("x"),N(1)),V("y")),False),
        ("nested_fraction",frac((frac((x,),(y,)),),(z,)),O("divide",O("divide",V("x"),V("y")),V("z")),False),
        ("nested_power",power(sym("e"),op("−","negate"),power(sym("η"),num(2))),O("power",V("e"),O("negate",O("power",V("η"),N(2)))),False),
        ("sqrt",root(x,plus,num(1)),O("sqrt",O("add",V("x"),N(1))),False),
        ("equation",seq(x,eq,frac((num("2.50"),),(y,))),O("equal",V("x"),O("divide",N("2.50"),V("y"))),False),
        ("quantity",seq(x,plus,x),O("add",V("x","q:x"),V("x","q:x")),True),
        ("inline_divide",seq(x,div,y,mul,z),O("multiply",O("divide",V("x"),V("y")),V("z")),False),
        ("unary_power",seq(op("-","negate"),power(x,num(2))),O("negate",O("power",V("x"),N(2))),False),
        ("nested_groups",seq(l,l,x,r,r),V("x"),False),
        ("exact_number",seq(num(".50")),N(".50"),False),
    )
def negatives():
    x,y,z=sym("x"),sym("y"),sym("z")
    l,r=T("LPAREN","("),T("RPAREN",")")
    return (
        ("implicit_multiply",seq(x,y),"Unconsumed sequence"),
        ("trailing_operator",seq(x,op("+","add")),"Missing operand"),
        ("missing_paren",seq(l,x),"Missing syntax token"),
        ("chained_equality",seq(x,op("=","equal"),y,op("=","equal"),z),"Chained equality"),
        ("unclassified_power",{"kind":"SCRIPT_LAYOUT","slots":{"base":(x,),"upper":(num(2),)}},"Upper script not"),
        ("lower_script",{"kind":"SCRIPT_LAYOUT","slots":{"base":(x,),"lower":(y,)}},"Unsupported or unresolved layout"),
        ("overlay_root",{"kind":"SQUARE_ROOT_LAYOUT","slots":{"operator":(T("ROOT","√"),),"scope":(x,),"overlay_observations":(T("MARK","¯"),)}},"Unsupported or unresolved layout"),
        ("unknown_operator",seq(x,op("∗","multiply"),y),"Unsupported or inconsistent"),
        ("wrong_operator_id",seq(x,op("+","subtract"),y),"Unsupported or inconsistent"),
        ("invalid_number",seq(num("NaN")),"Invalid exact number"),
        ("integral",{"kind":"INTEGRAL_LAYOUT","slots":{"scope":(x,)}},"Unsupported or unresolved layout"),
        ("unmatched_closing",seq(x,r),"Unconsumed sequence"),
    )
