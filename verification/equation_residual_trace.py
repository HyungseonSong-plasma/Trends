"""Read-only replay of O and source-level trace of residual draft discrepancies."""
import argparse,json,re
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from document.equation_detector import _lines,_LABEL,_intersection
from document.equation_context import _context
from document.equation_label_seeds import _body_allowed,_gap,_cy,_MARKERS,_neighborhood
from document.native_geometry import valid_bbox,center_inside,bounding_union
from document.table_equation_context import _reconcile_with_tables,_source_identity,_refs
from verification.reference_localization import ROOT,load,pin,need,match,summarize,iou
from verification.reference_review import inputs,normalize,intersection
from verification.equation_regression_trace import compact,line_features
from verification.equation_label_seeds_probe import evaluate as replay

PLAN=ROOT/'rev04e05p'/'analysis_plan.json'
O=ROOT/'rev04e05o'/'result.json'
E=ROOT/'rev04e05e'/'result.json'

def label_piece(text):
    t=text.strip()
    return t if 0<len(t)<=16 and re.fullmatch(r'[()0-9*∗⁎⋆†‡a-zA-Z\s]+',t) and not re.search(r'[a-zA-Z]{2}',t) else None

def gate_trace(label,labels,lines,blocked,gutter,label_pattern=_LABEL):
    """Independent trace of the fixed O gates, checked against the actual routine."""
    b=label.bbox;h=b[3]-b[1];cy=_cy(b);left=max(0,b[0]-30*h);gutter_conflict=False
    if gutter is not None:
        if b[2]<=gutter[0]:pass
        elif b[0]>=gutter[1]:left=max(left,gutter[1])
        else:gutter_conflict=True
    lo,hi=cy-1.6*h,cy+1.6*h;ties=[]
    for other in labels:
        if other.ref==label.ref or abs(other.bbox[0]-b[0])>h:continue
        oy=_cy(other.bbox)
        if oy==cy:ties.append(other.ref)
        elif oy<cy:lo=max(lo,(oy+cy)/2)
        else:hi=min(hi,(oy+cy)/2)
    gates={}
    eligible={}
    for l in lines:
        if l.ref==label.ref:continue
        x=left<=l.bbox[0]<l.bbox[2]<=b[0]+.1*h;y=lo<_cy(l.bbox)<hi
        flags=[]
        if not x:flags.append('HORIZONTAL_WINDOW')
        if not y:flags.append('VERTICAL_WINDOW')
        if l.ref in blocked:flags.append('CONTEXT')
        if not _body_allowed(l,label_pattern):flags.append('LEXICAL_OR_LABEL')
        direct=_gap(l.bbox,b,0)<=10*h and _gap(l.bbox,b,1)<=.75*h
        gates[l.ref]={'in_window':x and y,'exclusions':flags,'direct_edge':direct,'marker':any(c in _MARKERS for c in l.text)}
        if not flags:eligible[l.ref]=l
    reached={r for r in eligible if gates[r]['direct_edge']}
    # Breadth-first closure with fixed geometry; do not widen the search.
    frontier=list(reached)
    while frontier:
        q=eligible[frontier.pop()]
        for r,l in eligible.items():
            if r not in reached and _gap(l.bbox,q.bbox,0)<=4*h and _gap(l.bbox,q.bbox,1)<=.75*h:
                reached.add(r);frontier.append(r)
    box=bounding_union([label.bbox]+[eligible[r].bbox for r in reached])
    blockers=[l.ref for l in lines if l.ref!=label.ref and l.ref not in reached and _intersection(box,l.bbox)>0]
    status=('GUTTER_CONFLICT' if gutter_conflict else 'COMPETING_LABEL_BAND' if ties else
            'NO_MATH_SEED' if not any(gates[r]['marker'] for r in reached) else
            'INTERVENING_OR_EXCLUDED_LINE' if blockers else 'PROPOSED')
    for r,g in gates.items():g['reachable']=r in reached
    actual,near,group=_neighborhood(label,labels,lines,blocked,gutter,label_pattern)
    need(status==actual,'Gate trace disposition mismatch')
    if status not in ('GUTTER_CONFLICT','COMPETING_LABEL_BAND'):
        need(set(near)=={r for r,g in gates.items() if g['in_window']},'Window trace mismatch')
    if group:need({l.ref for l in group}==reached|{label.ref},'Closure mismatch')
    return status,gates,tuple(sorted(reached)),tuple(sorted(blockers))

def page_context(doc,raw,record,sha,tables,lines):
    reasons={r:[hit[0] for hit in hits] for r,hits in _context(lines,raw,record).items()}
    kinds={l['ordinal']:l['kind'] for l in record['semantic']['blocks']}
    exclusion=[b for b in raw.blocks if kinds[b.ordinal] in ('caption','paragraph','section') and valid_bbox(b.bbox)]
    identity=(doc.raw_run_id,doc.structure_run_id,raw.number,record['raw_sha256'],record['detail_sha256'],sha)
    table_refs=set()
    for _,t in tables:
        if _source_identity(t['source'])!=identity:continue
        pieces=[p for row in t['rows'] for cell in row['cells'] for p in cell['pieces']]+[x['piece'] for x in t['headers']+t['groups']]
        table_refs.update(tuple(g['ref']) for p in pieces for g in p['glyphs'])
    for l in lines:
        hits=['RAW_'+kinds[b.ordinal].upper() for b in exclusion if _intersection(l.bbox,b.bbox)>0]
        if any(g.ref in table_refs for g in l.glyphs):hits.append('TABLE_GLYPH_OWNERSHIP')
        if hits:reasons.setdefault(l.ref,[]).extend(hits)
    return {r:sorted(set(v)) for r,v in reasons.items()}

def evaluate(root):
    from reader.pdf_reader import PDFReader,horizontal_fragments
    from document.integrated_parser import IntegratedParser
    from document.evidence import canonical,digest
    frozen=load(O)['diagnostic'];fresh=replay(root)
    need(json.loads(canonical(fresh))==frozen,'Exact O replay drift')
    manifest,pages=inputs();old=load(E)['diagnostic'];sources={p['id']:p['source_sha256'] for p in old['papers']}
    rows={(r['paper'],r['page']):r for r in frozen['rows']}
    old_decisions={(r['paper'],r['page'],tuple(r['label_ref'])):r for r in frozen['decisions']}
    missed=[];unmatched=[];alternatives=[]
    for ident,name,role,count,size,sha in manifest['papers']:
        target=[p for p in pages if p['id']==ident and (rows[ident,p['page']]['after']['fn'] or rows[ident,p['page']]['after']['fp'])]
        if not target:continue
        path=root/name;need(role in ('development','regression') and path.stat().st_size==size and pin(path)==sha,'Source mismatch')
        parser=IntegratedParser();inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
        raw=tuple(p for p,_,_ in inp);need(len(raw)==count,'Page drift')
        doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inp);conf=parser.configuration()
        source=lambda:digest(canonical([asdict(doc),[asdict(p) for p in raw],conf,asdict(e)]))
        need(source()==sources[ident],'Source drift')
        snap=e.verify(doc,raw,conf,_snapshot=True);m,tables=_reconcile_with_tables(doc,raw,snap)
        for page in target:
            n=page['page'];i=next(i for i,p in enumerate(raw) if p.number==n);p=raw[i];rec=snap.pages[i];s=snap.manifest['page_sha256'][i]
            x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            need(p.geometry.rotation==0 and [w,h]==page['visible_page_points'],'Frame mismatch')
            refs=[r for r in page['objects'] if r['kind']=='equation'];prior=rows[ident,n]
            pool={};objects={}
            for mode,seq in [('legacy',m.legacy),('prototype',m.prototype.candidates)]:
                for j,o in enumerate(seq):
                    if o.page!=n:continue
                    if mode=='prototype' and (m.decisions[j].legacy_conflicts or m.decisions[j].disposition=='TABLE_CELL_REVIEW'):continue
                    a=compact(o,j,ident,mode,p,rec,s,doc,w,h);pool[a['object_id']]=a;objects[a['object_id']]=o
            pool.update((x['object_id'],x) for x in prior['new_candidates'])
            need(match(refs,list(pool.values()))==prior['after'],'Queue drift')
            lines=tuple(_lines(rec['detail'],w,h));eligible={l.ref:l for l in lines}
            labels=tuple(l for l in lines if _LABEL.fullmatch(l.text.strip()))
            reasons=page_context(doc,p,rec,s,tables,lines)
            gutter=rec['semantic']['physical']['segmentation']['layout']['gutter']
            def box_points(b):return tuple(v*(w if j%2==0 else h)/1000 for j,v in enumerate(b))
            for ref in refs:
                if ref['object_id'] not in prior['after']['unmatched_references']:continue
                box=box_points(ref['bbox']);line_info=[]
                for bi,b in enumerate(rec['detail']['blocks']):
                    for li,l in enumerate(b.get('lines',())):
                        r=(bi,li);chars=[ch for sp in l['spans'] for ch in sp['chars'] if valid_bbox(ch['bbox']) and center_inside(box,ch['bbox'])]
                        if not chars:continue
                        f=line_features(l,eligible,r);allchars=[ch for sp in l['spans'] for ch in sp['chars']]
                        f.update({'centers':len(chars),'nonblank_centers':sum(bool(ch['c'].strip()) for ch in chars),
                                  'bbox':normalize(bounding_union([ch['bbox'] for ch in allchars if valid_bbox(ch['bbox'])]),w,h),
                                  'label_piece':label_piece(''.join(ch['c'] for ch in allchars)),
                                  'context_reasons':reasons.get(r,[])})
                        line_info.append(f)
                rids={x['line_ref'] for x in line_info}
                exact=[l for l in labels if l.ref in rids and _LABEL.fullmatch(l.text.strip())[1]==ref['label']]
                traces=[]
                for label in exact:
                    d=old_decisions[ident,n,label.ref]
                    status,gates,reached,blockers=gate_trace(label,labels,lines,reasons,gutter)
                    need(label.ref in reasons and d['disposition']=='CONTEXT_BLOCKED' or status==d['disposition'] or status=='PROPOSED' and d['disposition'] in ('EXISTING_CONFLICT','COMPETING_SEEDS','NEW_REVIEW'),'Stored decision drift')
                    traces.append({'decision':d,'gate_status':status,'reached':reached,'blockers':blockers,
                        'reference_line_gates':[{'line_ref':r,**gates[r]} for r in sorted(rids) if r in gates],
                        'proposal_iou':iou(d['bbox'],ref['bbox']) if 'bbox' in d else None})
                overlaps=[{'candidate_id':k,'label':a['label'],'iou':iou(a['bbox'],ref['bbox'])} for k,a in pool.items() if intersection(a['bbox'],ref['bbox'])>0]
                missed.append({'paper':ident,'page':n,'reference_id':ref['object_id'],'label':ref['label'],'reference_bbox':ref['bbox'],
                    'record_sha256':s,'native_lines':line_info,'label_traces':traces,'overlapping_queue':overlaps})
            for cid in prior['after']['unmatched_candidates']:
                need(cid in objects,'Unexpected new unmatched seed')
                a=pool[cid];o=objects[cid];gs=_refs(o)
                hits=[]
                for ref in page['objects']:
                    rb=box_points(ref['bbox']);shared=sum(center_inside(rb,g.bbox) for pt in o.parts for g in pt.glyphs)
                    if intersection(a['bbox'],ref['bbox'])>0 or shared:
                        hits.append({'reference_id':ref['object_id'],'kind':ref['kind'],'label':ref['label'],'iou':iou(a['bbox'],ref['bbox']),
                                     'glyph_centers':shared,'same_label':o.label is not None and o.label==ref['label']})
                unmatched.append({'paper':ident,'page':n,'candidate_id':cid,'candidate':a,'record_sha256':s,
                    'glyph_refs':sorted(gs),'draft_hits':hits,'source_line_refs':sorted({g[:2] for g in gs})})
            for d in frozen['decisions']:
                if d['paper']!=ident or d['page']!=n or d['disposition']!='EXISTING_CONFLICT':continue
                # Only a unique existing queue conflict, no competing seed.
                conflicts=[f'{ident}-equation-{j}' for j in d['legacy_conflicts']]+[f'{ident}-prototype-{j}' for j in d['prototype_conflicts']]
                if len(conflicts)!=1 or conflicts[0] not in pool or d['competing_labels']:continue
                old_id=conflicts[0];replacement={'object_id':d['candidate_id'],'bbox':d['bbox'],'label':d['label']}
                if any(k!=old_id and intersection(x['bbox'],replacement['bbox'])>0 for k,x in pool.items()):continue
                after=match(refs,[x for k,x in pool.items() if k!=old_id]+[replacement])
                before_ids={x['reference_id'] for x in prior['after']['matches']};after_ids={x['reference_id'] for x in after['matches']}
                alternatives.append({'paper':ident,'page':n,'old_id':old_id,'new_id':d['candidate_id'],'old_label':pool[old_id]['label'],'new_label':d['label'],
                    'before':prior['after'],'after':after,'recovered':sorted(after_ids-before_ids),'lost':sorted(before_ids-after_ids),
                    'old_bbox':pool[old_id]['bbox'],'new_bbox':d['bbox']})
        need(source()==sources[ident],'Source mutation')
    expected_m={r for row in frozen['rows'] for r in row['after']['unmatched_references']}
    expected_u={r for row in frozen['rows'] for r in row['after']['unmatched_candidates']}
    need(len(missed)==17 and {x['reference_id'] for x in missed}==expected_m,'Missed trace incomplete')
    need(len(unmatched)==11 and {x['candidate_id'] for x in unmatched}==expected_u,'Unmatched trace incomplete')
    return {'approval':'NOT_EVALUATED','scope':'READ_ONLY_EXPOSED_DRAFT','plan_sha256':pin(PLAN),'baseline_sha256':pin(O),
        'exact_o_replay':'PASS','metrics':fresh['metrics']['after'],'missed':missed,'unmatched':unmatched,'replacement_diagnostics':alternatives,'product_changed':False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=evaluate(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))
if __name__=='__main__':main()
