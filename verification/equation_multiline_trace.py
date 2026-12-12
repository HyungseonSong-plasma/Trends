"""S1: source-bound residual component trace; no candidate or default changes."""
import argparse,json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from document.equation_detector import _lines,_LABEL
from document.equation_label_seeds import _cy,_gap,_MARKERS
from document.equation_unicode_labels import inspect_unicode_labels,_PATTERN
from document.equation_containment import _object
from document.native_geometry import valid_bbox,center_inside
from verification.equation_residual_trace import gate_trace,page_context
from verification.equation_regression_trace import compact,line_features
from verification.reference_localization import ROOT,load,pin,need,match
from verification.reference_review import inputs,normalize

PLAN=ROOT/'rev04e05s'/'evaluation_plan.json'
Q=ROOT/'rev04e05q'/'result.json'
R=ROOT/'rev04e05r'/'result.json'
E=ROOT/'rev04e05e'/'result.json'

def separation(label,labels,line):
    """Decompose fixed vertical band into radius and nearest same-column labels."""
    b=label.bbox;h=b[3]-b[1];cy=_cy(b);y=_cy(line.bbox)
    neighbors=[other for other in labels if other.ref!=label.ref and abs(other.bbox[0]-b[0])<=h]
    upper=max(((_cy(o.bbox)+cy)/2,o.ref) for o in neighbors if _cy(o.bbox)<cy) if any(_cy(o.bbox)<cy for o in neighbors) else None
    lower=min(((_cy(o.bbox)+cy)/2,o.ref) for o in neighbors if _cy(o.bbox)>cy) if any(_cy(o.bbox)>cy for o in neighbors) else None
    ties=sorted(o.ref for o in neighbors if _cy(o.bbox)==cy)
    flags=[]
    if not cy-1.6*h<y<cy+1.6*h:flags.append('FIXED_RADIUS')
    if upper and y<=upper[0]:flags.append('UPPER_LABEL_SEPARATOR')
    if lower and y>=lower[0]:flags.append('LOWER_LABEL_SEPARATOR')
    if ties:flags.append('TIED_LABEL_BAND')
    return {'flags':flags,'upper':upper,'lower':lower,'ties':ties,
        'center_delta_heights':(y-cy)/h,'horizontal_gap_heights':_gap(line.bbox,b,0)/h,
        'vertical_gap_heights':_gap(line.bbox,b,1)/h}

def trace_label(label,labels,lines,reasons,gutter,selected_refs):
    # No reference bbox used to establish neighborhood or graph.
    pattern=_LABEL if _LABEL.fullmatch(label.text.strip()) else _PATTERN
    labels=tuple(l for l in labels if pattern.fullmatch(l.text.strip()))
    status,gates,reached,blockers=gate_trace(label,labels,lines,reasons,gutter,pattern)
    rows=[]
    for l in lines:
        if l.ref==label.ref or (l.ref not in selected_refs and l.ref not in blockers):continue
        g=gates[l.ref]
        rows.append({'line_ref':l.ref,'gate':g,'separation':separation(label,labels,l),
            'context_reasons':reasons.get(l.ref,[]),'union_blocker':l.ref in blockers})
    return {'label_ref':label.ref,'grammar':'ORDINARY' if _LABEL.fullmatch(label.text.strip()) else 'ALIAS',
        'status':'CONTEXT_BLOCKED' if label.ref in reasons else status,
        'geometry_status':status,'label_context':reasons.get(label.ref,[]),
        'reached':reached,'union_blockers':blockers,'lines':rows}

def evaluate(root):
    from document.evidence import canonical,digest
    from document.integrated_parser import IntegratedParser
    from document.table_equation_context import _reconcile_with_tables
    from reader.pdf_reader import PDFReader,horizontal_fragments
    q=load(Q)['diagnostic'];r=load(R)['diagnostic'];old=load(E)['diagnostic']
    manifest,pages=inputs();sources={p['id']:p['source_sha256'] for p in old['papers']}
    frozen={(x['paper'],x['page']):x['after'] for x in q['rows']}
    alias={(x['paper'],x['page'],tuple(x['label_ref'])):x for x in r['decisions']}
    seen_alias=set();rows=[];seen_pages=set()
    for ident,name,role,count,size,sha in manifest['papers']:
        path=root/name;need(role in ('regression','development') and path.stat().st_size==size and pin(path)==sha,'PDF identity drift')
        parser=IntegratedParser();inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
        raw=tuple(p for p,_,_ in inp);need(len(raw)==count,'Page drift')
        doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inp);conf=parser.configuration()
        source=lambda:digest(canonical([asdict(doc),[asdict(p) for p in raw],conf,asdict(e)]))
        need(source()==sources[ident],'Source drift')
        report=inspect_unicode_labels(doc,raw,conf,e)
        snap=e.verify(doc,raw,conf,_snapshot=True);_,tables=_reconcile_with_tables(doc,raw,snap)
        by_page={p.number:(p,rec,s) for p,rec,s in zip(raw,snap.pages,snap.manifest['page_sha256'],strict=True)}
        for d in report.decisions:
            key=(ident,d.page,d.label_ref);a=alias[key];seen_alias.add(key)
            need((d.label,d.disposition)==(a['label'],a['disposition']),'R alias disposition drift')
            need(json.loads(canonical(d.neighborhood))==a['neighborhood'],'R alias neighborhood drift')
            if d.proposal:
                p,_,_=by_page[d.page];x0,y0,x1,y1=p.geometry.cropbox
                need(normalize(d.proposal.bbox,x1-x0,y1-y0)==a['bbox'],'R alias bbox drift')
                need(sum(len(x.glyphs) for x in d.proposal.parts)==a['glyph_count'],'R alias glyph count drift')
        for page in pages:
            if page['id']!=ident:continue
            n=page['page'];p,rec,s=by_page[n];seen_pages.add((ident,n))
            x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            need(p.geometry.rotation==0 and [w,h]==page['visible_page_points'],'Frame drift')
            refs=[o for o in page['objects'] if o['kind']=='equation'];base=[]
            for k in sorted(report.baseline.preferred,key=lambda k:({'legacy':0,'prototype':1,'label-seed':2}[k.kind],k.index)):
                o=_object(report.baseline.baseline,k)
                if o.page!=n:continue
                base.append({'object_id':f'{ident}-label-seed-{k.index}','page':n,'bbox':normalize(o.bbox,w,h),'label':o.label} if k.kind=='label-seed'
                    else compact(o,k.index,ident,k.kind,p,rec,s,doc,w,h))
            before=frozen[ident,n];need(json.loads(canonical(match(refs,base)))==before,'Q queue drift')
            if not before['fn']:continue
            lines=tuple(_lines(rec['detail'],w,h));native={l.ref:l for l in lines}
            labels=tuple(l for l in lines if _PATTERN.fullmatch(l.text.strip()))
            reasons=page_context(doc,p,rec,s,tables,lines);gutter=rec['semantic']['physical']['segmentation']['layout']['gutter']
            for ref in refs:
                if ref['object_id'] not in before['unmatched_references']:continue
                box=tuple(v*(w if j%2==0 else h)/1000 for j,v in enumerate(ref['bbox']))
                selected=[];features=[]
                for bi,b in enumerate(rec['detail']['blocks']):
                    for li,l in enumerate(b.get('lines',())):
                        lr=(bi,li);chars=[ch for sp in l['spans'] for ch in sp['chars'] if valid_bbox(ch['bbox']) and center_inside(box,ch['bbox'])]
                        if not chars:continue
                        selected.append(lr)
                        feature=line_features(l,native,lr)
                        feature.update({'centers':len(chars),'nonblank_centers':sum(bool(ch['c'].strip()) for ch in chars),
                            'context_reasons':reasons.get(lr,[]),'bbox':native[lr].bbox if lr in native else None})
                        features.append(feature)
                matching=[l for l in labels if ref['label'] is not None and _PATTERN.fullmatch(l.text.strip())[1].replace('∗','*')==ref['label']]
                traces=[trace_label(l,labels,lines,reasons,gutter,set(selected)) for l in matching]
                previous={d.label_ref:d for d in (*report.baseline.baseline.decisions,*report.decisions) if d.page==n}
                for t in traces:
                    d=previous[t['label_ref']]
                    expected='PROPOSED' if d.proposal is not None else d.disposition
                    need(t['status']==expected,'Actual seed disposition drift')
                    if d.proposal is not None:
                        need(set(t['reached'])=={x.line_ref for x in d.proposal.parts if x.role=='BODY'},'Actual seed components drift')
                    t['prior_disposition']=d.disposition
                rows.append({'paper':ident,'page':n,'reference_id':ref['object_id'],'label':ref['label'],
                    'record_sha256':s,'native_lines':features,'label_traces':traces,
                    'label_state':'UNNUMBERED' if ref['label'] is None else 'ABSENT' if not matching else 'UNIQUE' if len(matching)==1 else 'AMBIGUOUS'})
        need(source()==sources[ident],'Source changed')
    need(seen_alias==set(alias) and seen_pages==set(frozen),'Scope drift')
    expected={x for v in frozen.values() for x in v['unmatched_references']}
    need(len(rows)==15 and {x['reference_id'] for x in rows}==expected,'Residual inventory drift')
    exclusions=Counter();separators=Counter();statuses=Counter()
    for row in rows:
        for t in row['label_traces']:
            statuses[t['status']]+=1
            for line in t['lines']:
                exclusions.update(line['gate']['exclusions']);separators.update(line['separation']['flags'])
    return {'revision':'REV-04E-05S1','approval':'NOT_EVALUATED','scope':'EXPOSED_DRAFT_DIAGNOSTIC',
        'plan_sha256':pin(PLAN),'q_sha256':pin(Q),'r_sha256':pin(R),'q_metrics':q['metrics']['after'],
        'r_metrics':r['metrics']['after'],'preferred_queue':'Q','alias_decisions_replayed':len(seen_alias),
        'draft_pages_replayed':len(seen_pages),'missed':rows,'label_states':dict(Counter(x['label_state'] for x in rows)),
        'trace_statuses':dict(statuses),'line_exclusions':dict(exclusions),'separator_flags':dict(separators),
        'default_changed':False,'product_changed':False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=evaluate(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,indent=2,sort_keys=True,allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k!='missed'},sort_keys=True))
if __name__=='__main__':main()
