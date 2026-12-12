"""Narrow Unicode label aliasing; original source glyphs and Q queue retained."""
import re
from dataclasses import dataclass,replace
from document.equation_detector import _LABEL
from document.equation_label_seeds import SeedDecision,_detect_verified,_page,_classify
from document.equation_containment import PreferredQueue,prefer_containing_seeds,_conflict,_object

VERSION='0.1.0-experimental'
_ALIAS=re.compile(r'\(([0-9]+[a-zA-Z]?∗)\)')
# Retain the exact old grammar (including its Unicode digit behavior).
class _UnionPattern:
    @staticmethod
    def fullmatch(text):
        return _LABEL.fullmatch(text) or _ALIAS.fullmatch(text)
_PATTERN=_UnionPattern()

def alias_label(text):
    m=_ALIAS.fullmatch(text.strip())
    return m[1].replace('∗','*') if m else None

@dataclass(frozen=True)
class AliasReport:
    baseline:PreferredQueue
    decisions:tuple[SeedDecision,...]
    version:str=VERSION

def _protect(decisions,original):
    # Classify against every original formed seed, but do not rewrite any
    # original decision or the Q preference queue.
    prior=original.baseline
    combined=_classify(prior.decisions+decisions,prior.baseline)
    out=[]
    for d in combined[len(prior.decisions):]:
        if d.disposition=='NEW_REVIEW' and any(_conflict(d.proposal,_object(prior,k)) for k in original.preferred):
            d=replace(d,disposition='PREFERRED_QUEUE_CONFLICT')
        out.append(d)
    return tuple(out)

def inspect_unicode_labels(document,raw_pages,configuration,evidence):
    snap=evidence.verify(document,raw_pages,configuration,_snapshot=True)
    original,tables=_detect_verified(document,raw_pages,snap)
    baseline=prefer_containing_seeds(original)
    decisions=tuple(d for raw,record,sha in zip(raw_pages,snap.pages,snap.manifest['page_sha256'],strict=True)
                    for d in _page(document,raw,record,sha,tables,_PATTERN,alias_only=True))
    return AliasReport(baseline,_protect(decisions,baseline))
