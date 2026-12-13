"""Synthetic-only, explicitly bound semantic conversion. No production entrypoint."""
from dataclasses import dataclass,replace
import re
from .source import SourceRef,digest,require,unique
from .semantic import SemanticAST,SemanticNode,ValidationReport,ValidationFinding,ValidationLayer,ValidationStatus
from .semantic_admission import require_admission
from .semantic_registry import REGISTRY,Vocabulary

VERSION="1.0"
INFIX={"+":"add","-":"subtract","−":"subtract","×":"multiply","*":"multiply","/":"divide","=":"equal"}
NUMBER=re.compile(r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)\Z")

@dataclass(frozen=True)
class TokenBinding:
    source: SourceRef
    kind: str
    observed: str
    value: str

@dataclass(frozen=True)
class NodeEvidence:
    node_id: str
    semantic_sources: tuple[SourceRef,...]
    syntax_sources: tuple[SourceRef,...]
    literal: str | None = None

@dataclass(frozen=True)
class SemanticResult:
    version: str
    fixture_id: str
    ast: SemanticAST
    registry_id: str
    vocabulary_id: str
    binding_sha256: str
    admission_sha256: str
    node_evidence: tuple[NodeEvidence,...]
    excluded_residual: tuple[SourceRef,...]
    validation: ValidationReport
    @property
    def id(self):return digest(self)

def synthetic_snapshot(fixture_id):
    require(isinstance(fixture_id,str) and fixture_id.startswith("synthetic:") and len(fixture_id)>10,"Synthetic fixture identity required")
    return digest(("SYNTHETIC_ONLY",fixture_id))

def interpret(*args,**kwargs):
    raise ValueError("Production semantic interpretation disabled; independent real review and integration required")

def interpret_synthetic(graph,forest,claim,bindings,vocabulary:Vocabulary,power_nodes=(),*,fixture_id):
    snapshot=synthetic_snapshot(fixture_id)
    forest.validate(graph)
    require(all(r.snapshot_id==snapshot for r in forest.universe),"Not synthetic fixture source")
    require_admission(forest,claim)
    alt=next(a for a in forest.alternatives if a.alternative_id==forest.selected_alternative_id)
    require(len(alt.roots)==1 and alt.roots[0].node_id is not None,"Single ordered layout root required")
    layouts={n.node_id:n for n in alt.nodes}
    symbols={s.id:s for s in vocabulary.symbols}
    quantities=dict(vocabulary.quantity_links)
    operators={o.id:o for o in REGISTRY.operators}
    bm={x.source:x for x in bindings}
    require(len(bm)==len(bindings) and set(bm)==set(forest.universe)-set(alt.residual),"Token bindings must cover exactly selected source leaves")
    require(unique(power_nodes) and set(power_nodes)<=layouts.keys(),"Invalid power classification")
    used_power=set()
    used=set()
    nodes={}
    proofs={}
    def take(ref,kind=None):
        require(ref in bm and ref not in used,"Missing or duplicate token binding")
        b=bm[ref]
        require(kind is None or b.kind==kind,"Unexpected token role")
        used.add(ref)
        return b
    def emit(kind,owner,children=(),operator=None,symbol=None,semantic=(),syntax=(),literal=None):
        if operator is not None:
            require(operator in operators and len(children)==operators[operator].arity,"Operator arity mismatch")
        if kind=="SYMBOL":
            require(symbol in symbols,"Unknown symbol")
        nid="ast:"+digest((owner,kind,children,operator,symbol,semantic,syntax,literal))
        require(nid not in nodes,"Duplicate semantic identity")
        nodes[nid]=SemanticNode(nid,kind,tuple(children),(owner,),operator,symbol,quantities.get(symbol))
        proofs[nid]=NodeEvidence(nid,tuple(semantic),tuple(syntax),literal)
        return nid
    def atom(item,owner):
        if item.node_id is not None:
            return layout(item.node_id)
        b=take(item.source)
        require(b.source.kind=="glyph","Non-glyph atom")
        if b.kind=="NUMBER":
            require(b.observed==b.value and NUMBER.fullmatch(b.value) is not None,"Invalid exact number literal")
            return emit("NUMBER",owner,semantic=(b.source,),literal=b.value)
        if b.kind=="SYMBOL":
            require(b.value in symbols and symbols[b.value].spelling==b.observed,"Symbol spelling/identity mismatch")
            return emit("SYMBOL",owner,symbol=b.value,semantic=(b.source,))
        raise ValueError("Unexpected atom token")
    def sequence(items,owner):
        # Pratt parser over explicit bound tokens; no implicit multiplication.
        pos=0
        def peek():
            if pos>=len(items) or items[pos].source is None:return None
            return bm[items[pos].source]
        def syntax(expected):
            nonlocal pos
            require(pos<len(items) and items[pos].source is not None,"Missing syntax token")
            b=take(items[pos].source,expected)
            require(b.source.kind=="glyph","Non-glyph syntax")
            pos+=1
            return b
        def expr(minimum=0):
            nonlocal pos
            require(pos<len(items),"Missing operand")
            b=peek()
            if b and b.kind=="OPERATOR" and b.observed in ("-","−") and b.value=="negate":
                op=syntax("OPERATOR")
                left=emit("OPERATOR",owner,(expr(operators["negate"].precedence),),"negate",semantic=(op.source,))
            elif b and b.kind=="LPAREN":
                opening=syntax("LPAREN")
                require(opening.observed==opening.value=="(","Invalid opening delimiter")
                left=expr(0)
                closing=syntax("RPAREN")
                require(closing.observed==closing.value==")","Invalid closing delimiter")
                proofs[left]=replace(proofs[left],syntax_sources=proofs[left].syntax_sources+(opening.source,closing.source))
            else:
                it=items[pos];pos+=1
                left=atom(it,owner)
            seen_equal=False
            while pos<len(items):
                b=peek()
                if b is None or b.kind!="OPERATOR":break
                op=INFIX.get(b.observed)
                require(op is not None and b.value==op,"Unsupported or inconsistent infix operator")
                definition=operators[op]
                if definition.precedence<minimum:break
                if op=="equal":
                    require(not seen_equal,"Chained equality unsupported")
                    seen_equal=True
                token=syntax("OPERATOR")
                right=expr(definition.precedence+1)
                left=emit("OPERATOR",owner,(left,right),op,semantic=(token.source,))
            return left
        result=expr()
        require(pos==len(items),"Unconsumed sequence; implicit multiplication or unsupported syntax")
        return result
    def marker(items,kind,observed=None):
        require(len(items)==1 and items[0].source is not None,"Single source marker required")
        b=take(items[0].source,kind)
        if observed is not None:require(b.observed==b.value==observed,"Unexpected layout marker")
        return b.source
    def layout(k):
        n=layouts[k]
        s={x.name:x.items for x in n.slots}
        if n.kind=="SEQUENCE_LAYOUT" and set(s)=={"items"}:
            return sequence(s["items"],k)
        if n.kind=="FRACTION_LAYOUT" and set(s)=={"numerator","denominator","rule"}:
            bar=marker(s["rule"],"FRACTION_RULE")
            require(bar.kind=="paint" and bm[bar].observed=="" and bm[bar].value=="fraction_rule","Fraction rule must be explicit paint syntax")
            return emit("OPERATOR",k,(sequence(s["numerator"],k),sequence(s["denominator"],k)),"divide",syntax=(bar,))
        if n.kind=="SCRIPT_LAYOUT" and set(s)=={"base","upper"}:
            require(k in power_nodes,"Upper script not explicitly classified as power")
            used_power.add(k)
            require(len(s["base"])==1,"Power base must be a single item")
            return emit("OPERATOR",k,(atom(s["base"][0],k),sequence(s["upper"],k)),"power")
        if n.kind=="SQUARE_ROOT_LAYOUT" and set(s)=={"operator","scope"}:
            root=marker(s["operator"],"ROOT","√")
            require(root.kind=="glyph","Root marker must be a glyph")
            return emit("OPERATOR",k,(sequence(s["scope"],k),),"sqrt",semantic=(root,))
        raise ValueError("Unsupported or unresolved layout: "+n.kind)
    root=layout(alt.roots[0].node_id)
    require(used==set(bm) and used_power==set(power_nodes),"Unused source binding or power classification")
    ast=SemanticAST(forest.id,alt.alternative_id,root,tuple(nodes[k] for k in sorted(nodes)))
    ast.validate(forest)
    evidence=tuple(proofs[k] for k in sorted(proofs))
    accounted=tuple(r for e in evidence for r in e.semantic_sources+e.syntax_sources)+alt.residual
    require(unique(accounted) and set(accounted)==set(forest.universe),"Semantic source accounting drift")
    require(set(proofs)==set(nodes),"Missing node evidence")
    review=ValidationReport(ast.id,VERSION,"synthetic-contract-validator",tuple(ValidationFinding(layer,ValidationStatus.PASS if layer==ValidationLayer.AST else ValidationStatus.NOT_EVALUATED,"synthetic AST ownership and arity" if layer==ValidationLayer.AST else "Not evaluated in synthetic conversion",("tree","arity","source_partition") if layer==ValidationLayer.AST else ()) for layer in ValidationLayer))
    return SemanticResult(VERSION,fixture_id,ast,REGISTRY.id,vocabulary.id,digest(tuple(sorted(bindings,key=lambda b:(b.source.snapshot_id,b.source.kind,b.source.local_id)))),digest(claim),evidence,alt.residual,review)

def expression_tree(result):
    """Lossless typed mathematical tree projection; no normalization or evaluation."""
    by={n.node_id:n for n in result.ast.nodes}
    proofs={p.node_id:p for p in result.node_evidence}
    def walk(k):
        n=by[k]
        if n.kind=="NUMBER":return ("NUMBER",proofs[k].literal)
        if n.kind=="SYMBOL":return ("SYMBOL",n.symbol_id,n.quantity_id)
        return ("OPERATOR",n.operator_id,tuple(walk(c) for c in n.operands))
    return walk(result.ast.root_id)
