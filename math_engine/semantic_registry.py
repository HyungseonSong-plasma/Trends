"""Explicit versioned mathematical vocabulary. No evaluation or physical inference."""
from dataclasses import dataclass
from .source import digest,require,unique

@dataclass(frozen=True)
class Operator:
    id: str
    arity: int
    fixity: str
    precedence: int
    associativity: str

@dataclass(frozen=True)
class OperatorRegistry:
    version: str
    operators: tuple[Operator,...]
    def __post_init__(self):
        require(bool(self.version) and unique(tuple(o.id for o in self.operators)),"Invalid operator registry")
        require(all(o.id and o.arity in (1,2) and o.fixity in ("INFIX","PREFIX","LAYOUT") and o.precedence>=0 and o.associativity in ("LEFT","NONE","RIGHT") for o in self.operators),"Invalid operator")
    @property
    def id(self):return digest(self)

REGISTRY=OperatorRegistry("1.0",(
    Operator("equal",2,"INFIX",10,"NONE"),
    Operator("add",2,"INFIX",20,"LEFT"),
    Operator("subtract",2,"INFIX",20,"LEFT"),
    Operator("multiply",2,"INFIX",30,"LEFT"),
    Operator("divide",2,"INFIX",30,"LEFT"),
    Operator("negate",1,"PREFIX",40,"RIGHT"),
    Operator("power",2,"LAYOUT",50,"RIGHT"),
    Operator("sqrt",1,"LAYOUT",50,"NONE"),
))

@dataclass(frozen=True)
class Symbol:
    id: str
    scope: str
    spelling: str
    def __post_init__(self):
        require(bool(self.id and self.scope and self.spelling),"Missing symbol identity")

@dataclass(frozen=True)
class Quantity:
    id: str
    name: str
    unit_id: str | None = None
    def __post_init__(self):
        require(bool(self.id and self.name),"Missing quantity identity")

@dataclass(frozen=True)
class Vocabulary:
    symbols: tuple[Symbol,...]
    quantities: tuple[Quantity,...]
    # Explicit binding; no automatic inference from spelling.
    quantity_links: tuple[tuple[str,str],...]=()
    def __post_init__(self):
        s={x.id for x in self.symbols}
        q={x.id for x in self.quantities}
        require(len(s)==len(self.symbols) and len(q)==len(self.quantities),"Duplicate vocabulary identity")
        require(unique(tuple(x[0] for x in self.quantity_links)) and all(a in s and b in q for a,b in self.quantity_links),"Invalid quantity links")
    @property
    def id(self):return digest(self)
