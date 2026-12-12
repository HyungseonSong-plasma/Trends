"""Experimental source-containment preferences, never deletion or promotion."""
from dataclasses import dataclass,replace
from document.equation_label_seeds import SeedReport,detect_label_centered_seeds
from document.table_equation_context import _identity,_refs,_overlap
from document.equation_components import _glyph_map

VERSION='0.1.0-experimental'
@dataclass(frozen=True)
class QueueKey:
    kind:str
    index:int

@dataclass(frozen=True)
class Preference:
    seed_index:int
    target:QueueKey|None
    disposition:str
    added_refs:tuple[tuple[int,int,int,int],...]=()

@dataclass(frozen=True)
class PreferredQueue:
    baseline:SeedReport
    original:tuple[QueueKey,...]
    preferred:tuple[QueueKey,...]
    decisions:tuple[Preference,...]
    version:str=VERSION

def _containment(old,new):
    if _identity(old)!=_identity(new):return 'SOURCE_MISMATCH',()
    if old.status!='PROVISIONAL':return 'TARGET_STATUS',()
    if new.label is None or (old.label is not None and old.label!=new.label):return 'LABEL_MISMATCH',()
    a,b=_glyph_map(old),_glyph_map(new)
    if a is None or b is None:return 'DUPLICATE_GLYPHS',()
    if not a or not a.keys()<b.keys() or any(a[k]!=b[k] for k in a):return 'NOT_STRICT_CONTAINMENT',()
    labels=[p for p in new.parts if p.role=='LABEL']
    if len(labels)!=1 or labels[0].text.strip()!=f'({new.label})':return 'INVALID_LABEL_PART',()
    added=b.keys()-a.keys()
    body={g.ref for p in new.parts if p.role=='BODY' for g in p.glyphs if g.text.strip()}
    if not added&body:return 'NO_ADDED_BODY',()
    return 'PREFERRED_REVIEW',tuple(sorted(added))

def _conflict(a,b):
    return _identity(a)==_identity(b) and (bool(_refs(a)&_refs(b)) or _overlap(a.bbox,b.bbox))

def _object(report,key):
    m=report.baseline.baseline
    if key.kind=='legacy':return m.legacy[key.index]
    if key.kind=='prototype':return m.prototype.candidates[key.index]
    if key.kind=='label-seed':return report.decisions[key.index].proposal
    raise ValueError('Unknown queue key')

def _preference(i,report,queue):
    d=report.decisions[i];p=d.proposal;m=report.baseline.baseline
    def no(reason,target=None):return Preference(i,target,reason)
    if p is None or d.disposition not in ('EXISTING_CONFLICT','COMPETING_SEEDS'):return no('NOT_CONFLICT_PROPOSAL')
    if d.competing_labels or d.disposition=='COMPETING_SEEDS':return no('COMPETING_SEED')
    targets=tuple(QueueKey('legacy',j) for j in d.legacy_conflicts)+tuple(QueueKey('prototype',j) for j in d.prototype_conflicts)
    if len(targets)!=1:return no('NONUNIQUE_CONFLICT')
    target=targets[0]
    if target not in queue:return no('TARGET_NOT_IN_QUEUE',target)
    if target.kind=='prototype' and m.decisions[target.index].links:return no('TABLE_CONTEXT',target)
    reason,added=_containment(_object(report,target),p)
    if reason!='PREFERRED_REVIEW':return no(reason,target)
    if any(k!=target and _conflict(p,_object(report,k)) for k in queue):return no('OTHER_QUEUE_CONFLICT',target)
    return Preference(i,target,reason,added)

def prefer_containing_seeds(report):
    m=report.baseline.baseline
    queue=tuple(QueueKey('legacy',i) for i in range(len(m.legacy)))+tuple(
        QueueKey('prototype',i) for i,d in enumerate(m.decisions) if not d.legacy_conflicts and d.disposition!='TABLE_CELL_REVIEW')+tuple(
        QueueKey('label-seed',i) for i,d in enumerate(report.decisions) if d.disposition=='NEW_REVIEW')
    decisions=tuple(_preference(i,report,queue) for i in range(len(report.decisions)))
    candidates=[d for d in decisions if d.disposition=='PREFERRED_REVIEW']
    conflicts={d.seed_index for d in candidates for q in candidates if d!=q and (
        d.target==q.target or _conflict(report.decisions[d.seed_index].proposal,report.decisions[q.seed_index].proposal))}
    decisions=tuple(replace(d,disposition='COMPETING_PREFERENCES') if d.seed_index in conflicts else d for d in decisions)
    substitutions={d.target:QueueKey('label-seed',d.seed_index) for d in decisions if d.disposition=='PREFERRED_REVIEW'}
    return PreferredQueue(report,queue,tuple(substitutions.get(k,k) for k in queue),decisions)

def reconcile_containing_equations(document,raw_pages,configuration,evidence):
    return prefer_containing_seeds(detect_label_centered_seeds(document,raw_pages,configuration,evidence))
