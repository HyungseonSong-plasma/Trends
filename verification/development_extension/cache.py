"""Prepare verified in-memory source features once per PDF; never persist article text."""
from dataclasses import asdict,replace
from document.equation_detector import _lines,_LABEL,_WORD,_FUNCTIONS
from document.equation_label_seeds import _detect_verified,_page
from document.equation_containment import QueueKey,prefer_containing_seeds,_object
from document.equation_unicode_labels import _PATTERN,_protect,AliasReport
from document.equation_multiline_components import ComponentReconstructionReport,component_neighborhood,VERSION
from document.equation_review_queue import select_review_queue,review_object
from document.evidence import canonical,digest
from document.table_equation_context import _refs
from document.integrated_parser import IntegratedParser
from reader.pdf_reader import PDFReader,horizontal_fragments
from verification.equation_residual_trace import page_context
from verification.reference_review import inputs,normalize
from verification.reference_localization import ROOT,load,pin,need,match
from verification.algorithm_search.search import Line,SourcePage
from verification.algorithm_search.math_structure import features

def prepare_new(root,*,include_structure=True):
    folder=ROOT/'rev04e05z_d1'
    manifest=load(folder/'manifest.json');pages=load(folder/'reference_draft.json')['pages']
    validate(manifest,pages)
    expected={}
    cache=[];refs={};pins=[];baseline={'tp':0,'fp':0,'fn':0}
    for ident,name,version,role,count,size,sha in manifest['papers']:
        path=root/name
        need(role in ('development','regression') and path.stat().st_size==size and pin(path)==sha,'Frozen PDF drift')
        parser=IntegratedParser();inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
        raw=tuple(p for p,_,_ in inp);need(len(raw)==count,'Page drift')
        doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inp);conf=parser.configuration()
        source=lambda:digest(canonical([asdict(doc),[asdict(p) for p in raw],conf,asdict(e)]))
        expected[ident]=source()
        snap=e.verify(doc,raw,conf,_snapshot=True)
        original,tables=_detect_verified(doc,raw,snap);q=prefer_containing_seeds(original)
        args=tuple(zip(raw,snap.pages,snap.manifest['page_sha256'],strict=True))
        aliases=tuple(d for p,rec,s in args for d in _page(doc,p,rec,s,tables,_PATTERN,alias_only=True))
        r=AliasReport(q,_protect(aliases,q))
        candidates=tuple(d for p,rec,s in args for d in _page(doc,p,rec,s,tables,_PATTERN,neighborhood=component_neighborhood))
        candidates=tuple(replace(d,proposal=replace(d.proposal,reason='bounded_component_graph',version=VERSION)) if d.proposal else d for d in candidates)
        review=select_review_queue(ComponentReconstructionReport(r,_protect(candidates,q)))
        m=original.baseline.baseline
        protected=[*m.legacy,*m.prototype.candidates]
        protected.extend(d.proposal for d in (*original.decisions,*r.decisions,*review.baseline.decisions) if d.proposal is not None)
        by_page={p.number:(p,rec,s) for p,rec,s in args}
        order={'legacy':0,'prototype':1,'label-seed':2}
        ordered=[k for _,k in sorted(zip(review.original,review.preferred,strict=True),key=lambda pair:(order[pair[0].kind],pair[0].index))]
        for page in pages:
            if page['id']!=ident:continue
            n=page['page'];p,rec,s=by_page[n];x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            need(p.geometry.rotation==0 and [w,h]==page['visible_page_points'],'Frame drift')
            lines=tuple(_lines(rec['detail'],w,h));blocked=page_context(doc,p,rec,s,tables,lines)
            compact=[]
            for l in lines:
                label=_PATTERN.fullmatch(l.text.strip());suffix=_LABEL.search(l.text)
                text=l.text[:suffix.start()] if suffix else l.text
                val=label or suffix
                compact.append(Line(l.ref,l.bbox,frozenset(g.ref for g in l.glyphs),
                    val[1].replace('∗','*') if val else None,bool(label),
                    sum(x.casefold() not in _FUNCTIONS for x in _WORD.findall(text)),
                    any(c in text for c in '=∑∫≤≥≠≈'),any(c in text for c in '=∑∫≤≥≠≈→↔√∂±×÷'),l.ref in blocked,features(l.glyphs) if include_structure else ()))
            base=[]
            for k in ordered:
                o=review_object(review,k)
                if o.page==n:base.append((f'{ident}-'+('equation' if k.kind=='legacy' else k.kind)+f'-{k.index}',tuple(normalize(o.bbox,w,h))))
            reference=[o for o in page['objects'] if o['kind']=='equation']
            result=match(reference,[{'object_id':i,'bbox':b} for i,b in base])
            for k in baseline:baseline[k]+=result[k]
            gutter=rec['semantic']['physical']['segmentation']['layout']['gutter']
            cache.append(SourcePage(ident,n,w,h,tuple(gutter) if gutter is not None else None,tuple(compact),
                tuple((o.bbox,frozenset(_refs(o))) for o in protected if o.page==n),tuple(base)))
            refs[ident,n]=reference
            pins.append({'paper':ident,'page':n,'record_sha256':s,'pdf_sha256':sha,'source_sha256':expected[ident]})
        need(source()==expected[ident] and pin(path)==sha,'Source changed')
    need(len(cache)==12 and baseline['tp']+baseline['fn']==36,'New reference scope drift')
    return tuple(cache),refs,pins,baseline

def validate(manifest,pages):
    from verification.reference_localization import valid_box
    need(manifest['role']=='development_only','Invalid corpus role')
    expected={r[0]:r for r in manifest['papers']}
    need(set(expected)=={'P010','P011','P012'} and len(manifest['papers'])==3,'New manifest drift')
    keys={(p['id'],p['page']) for p in pages}
    need(len(keys)==len(pages)==12,'Page scope drift')
    need(keys=={(i,int((r[4]-1)*q)+1) for i,r in expected.items() for q in (.2,.35,.5,.65)},'Selection drift')
    ids=set()
    for p in pages:
        need(p['sha256']==expected[p['id']][6] and p['coverage']=={'equation':'COMPLETE_DRAFT','table':'NOT_EVALUATED','figure':'NOT_EVALUATED'},'Annotation provenance drift')
        for o in p['objects']:
            need(o['kind']=='equation' and valid_box(o['bbox']) and o['object_id'] not in ids,'Invalid reference')
            ids.add(o['object_id'])
    need(len(ids)==36,'Reference count drift')
