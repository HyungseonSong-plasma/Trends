"""Explicit experimental review queue. No default extraction change or scientific approval."""
from dataclasses import dataclass
from document.equation_components import _glyph_map
from document.equation_containment import QueueKey,_object,_conflict
from document.table_equation_context import _identity,_overlap
from document.equation_unicode_labels import _PATTERN
from document.equation_multiline_components import ComponentReconstructionReport,inspect_multiline_components

VERSION='0.1.0-experimental'

def membership(old,new):
    if _identity(old)!=_identity(new):return {'relation':'SOURCE_MISMATCH'}
    a,b=_glyph_map(old),_glyph_map(new)
    if a is None or b is None:return {'relation':'DUPLICATE_GLYPHS'}
    shared=a.keys()&b.keys();lost=a.keys()-b.keys();added=b.keys()-a.keys()
    drift={k for k in shared if a[k]!=b[k]}
    relation=('GLYPH_MISMATCH' if drift else 'GEOMETRY_ONLY' if not shared and _overlap(old.bbox,new.bbox)
        else 'DISJOINT' if not shared else 'EQUAL_MEMBERSHIP' if not lost and not added
        else 'STRICT_SUBSET' if not lost else 'NEW_IS_SUBSET' if not added else 'PARTIAL_OVERLAP')
    return {'relation':relation,'old_count':len(a),'new_count':len(b),'shared_count':len(shared),
        'lost_refs':tuple(sorted(lost)),'added_refs':tuple(sorted(added)),'mismatched_refs':tuple(sorted(drift)),
        'bbox_overlap':_overlap(old.bbox,new.bbox)}

def preference(new,owners,competing=False):
    # Each owner contains the actual source object, queue membership and table evidence.
    targets=[o for o in owners if o['preferred']]
    if competing:return 'COMPETING_SEED'
    if len(targets)!=1:return 'NONUNIQUE_TARGET'
    if any(o['table'] for o in owners):return 'TABLE_CONTEXT'
    if new.status!='REVIEW_ONLY' or any(o['object'].status not in ('PROVISIONAL','REVIEW_ONLY') or
            (o['key'].kind!='label-seed' and o['object'].status!='PROVISIONAL') or
            any(getattr(p,'mapping','MATCH_NONWHITESPACE')!='MATCH_NONWHITESPACE' for p in o['object'].parts)
            for o in owners):return 'TARGET_STATUS'
    if not new.label or any(o['object'].label not in (None,new.label) for o in owners):return 'LABEL_MISMATCH'
    labels=[p for p in new.parts if p.role=='LABEL']
    literal=_PATTERN.fullmatch(labels[0].text.strip()) if len(labels)==1 else None
    if not literal or literal[1].replace('∗','*')!=new.label:return 'INVALID_LABEL_PART'
    if any(o['membership']['relation']!='STRICT_SUBSET' for o in owners):return 'UNSAFE_SOURCE_RELATION'
    prior={g.ref for o in owners for p in o['object'].parts for g in p.glyphs}
    body={g.ref for p in new.parts if p.role=='BODY' for g in p.glyphs if g.text.strip()}
    if not body-prior:return 'NO_ADDED_BODY'
    return 'PREFERRED_REVIEW'

def inspect(report):
    q=report.baseline.baseline;m=q.baseline.baseline.baseline
    keys=[QueueKey('legacy',i) for i in range(len(m.legacy))]+[QueueKey('prototype',i) for i in range(len(m.prototype.candidates))]
    keys += [QueueKey('label-seed',i) for i,d in enumerate(q.baseline.decisions) if d.proposal is not None]
    output=[]
    for i,d in enumerate(report.decisions):
        new=d.proposal
        if new is None:continue
        owners=[]
        for k in keys:
            old=_object(q.baseline,k)
            if not _conflict(new,old):continue
            table=k.kind=='prototype' and bool(m.decisions[k.index].links)
            owners.append({'key':k,'object':old,'preferred':k in q.preferred,'table':table,'membership':membership(old,new)})
        status=preference(new,owners,bool(d.competing_labels) or d.disposition=='COMPETING_SEEDS')
        # Retain all source conflicts, including inactive hypotheses.
        output.append({'index':i,'page':d.page,'label':d.label,'s2_disposition':d.disposition,'status':status,
            'targets':tuple(o['key'] for o in owners if o['preferred']),
            'owners':[{**{k:v for k,v in o.items() if k!='object'},'label':o['object'].label,
                'status':o['object'].status} for o in owners]})
    accepted=[r for r in output if r['status']=='PREFERRED_REVIEW']
    for row in accepted:
        if any(other is not row and (set(row['targets'])&set(other['targets']) or
                _conflict(report.decisions[row['index']].proposal,report.decisions[other['index']].proposal))
                for other in accepted):row['status']='COMPETING_TRIAL'
    return output


@dataclass(frozen=True)
class QueuePreference:
    index:int
    target:QueueKey|None
    disposition:str
    added_refs:tuple[tuple[int,int,int,int],...]=()

@dataclass(frozen=True)
class EquationReviewQueue:
    baseline:ComponentReconstructionReport
    original:tuple[QueueKey,...]
    preferred:tuple[QueueKey,...]
    decisions:tuple[QueuePreference,...]
    version:str=VERSION

def select_review_queue(report):
    """One source-safe replacement at a time; no original object is deleted."""
    q=report.baseline.baseline
    rows=inspect(report)
    decisions=[]
    for row in rows:
        i=row['index'];status=row['status'];p=report.decisions[i].proposal
        target=row['targets'][0] if len(row['targets'])==1 else None
        added=()
        if status=='PREFERRED_REVIEW':
            # The diagnostic S3 did not treat R aliases as owners. Protect them
            # conservatively in this actual opt-in selection.
            if any(d.proposal is not None and _conflict(p,d.proposal) for d in report.baseline.decisions):
                status='ALIAS_CONFLICT'
            else:
                added=membership(_object(q.baseline,target),p)['added_refs']
        decisions.append(QueuePreference(i,target,status,added))
    substitutions={d.target:QueueKey('component',d.index) for d in decisions if d.disposition=='PREFERRED_REVIEW'}
    if len(substitutions)!=sum(d.disposition=='PREFERRED_REVIEW' for d in decisions):
        raise ValueError('Competing review queue target')
    preferred=tuple(substitutions.get(k,k) for k in q.preferred)
    if len(set(preferred))!=len(preferred):raise ValueError('Duplicate review queue key')
    return EquationReviewQueue(report,q.preferred,preferred,tuple(decisions))

def review_object(report,key):
    """Resolve a selected or original key without modifying source objects."""
    if key.kind=='component':
        obj=report.baseline.decisions[key.index].proposal
        if obj is None:raise ValueError('Missing review proposal')
        return obj
    return _object(report.baseline.baseline.baseline.baseline,key)

def inspect_equation_review_queue(document,raw_pages,configuration,evidence):
    return select_review_queue(inspect_multiline_components(document,raw_pages,configuration,evidence))
