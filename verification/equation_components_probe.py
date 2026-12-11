"""Frozen actual-corpus native component and missed-reference diagnostic."""
import argparse,json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from verification.reference_localization import ROOT,load,pin,need,match,summarize,iou
from verification.reference_review import inputs,normalize,intersection
from verification.equation_regression_trace import compact,line_features

PLAN=ROOT/'rev04e05n'/'evaluation_plan.json'
E=ROOT/'rev04e05e'/'result.json'
M=ROOT/'rev04e05m'/'result.json'
L=ROOT/'rev04e05l'/'result.json'

def trace_missed(ref,raw,record,w,h):
    from document.equation_detector import _lines
    from document.native_geometry import valid_bbox,center_inside
    box=tuple(v*(w if i%2==0 else h)/1000 for i,v in enumerate(ref['bbox']))
    eligible={l.ref for l in _lines(record['detail'],w,h)}
    labels={x['ordinal']:x for x in record['semantic']['blocks']}
    blocks=[{'ordinal':b.ordinal,'kind':labels[b.ordinal]['kind'],'reason':labels[b.ordinal]['reason'],
             'bbox':normalize(b.bbox,w,h)} for b in raw.blocks if valid_bbox(b.bbox) and intersection(b.bbox,box)>0]
    lines=[]
    for bi,b in enumerate(record['detail']['blocks']):
        for li,l in enumerate(b.get('lines',())):
            chars=[ch for s in l['spans'] for ch in s['chars'] if valid_bbox(ch['bbox']) and center_inside(box,ch['bbox'])]
            if not chars:continue
            f=line_features(l,eligible,(bi,li))
            f['glyph_centers_in_draft']=len(chars);f['nonblank_centers_in_draft']=sum(bool(ch['c'].strip()) for ch in chars)
            lines.append(f)
    return {'reference_id':ref['object_id'],'label':ref['label'],'reference_bbox':ref['bbox'],
        'raw_blocks':blocks,'native_lines':lines,
        'literal_label_line':any(ref['label'] is not None and x['label_only'] and x['label_suffix']==ref['label'] for x in lines),
        'math_marker_lines':sum(x['math_marker'] for x in lines),
        'glyph_centers':sum(x['glyph_centers_in_draft'] for x in lines)}

def evaluate(root):
    from reader.pdf_reader import PDFReader,horizontal_fragments
    from document.integrated_parser import IntegratedParser
    from document.evidence import canonical,digest
    from document.equation_components import reconstruct_equation_components
    manifest,pages=inputs();old=load(E)['diagnostic'];m=load(M)['diagnostic'];exports=load(L)['diagnostic']
    prior={p['id']:p for p in old['papers']}
    prior_rows={(r['paper'],r['page']):r for r in old['rows']}
    mrows={(r['paper'],r['page']):r for r in m['rows']}
    mdec={d['candidate_id']:d for d in m['decisions']}
    missed={ref for row in m['rows'] for ref in row['queue_after']['unmatched_references']}
    need(len(missed)==20,'Missed target drift')
    papers=[];rows=[];proposals=[];traces=[]
    for ident,name,role,count,size,sha in manifest['papers']:
        need(role in ('development','regression'),'Holdout forbidden')
        path=root/name;need(path.stat().st_size==size and pin(path)==sha,'PDF mismatch')
        parser=IntegratedParser();inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
        raw=tuple(p for p,_,_ in inp);need(len(raw)==count,'Page count mismatch')
        doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inp);conf=parser.configuration()
        source=lambda:digest(canonical([asdict(doc),[asdict(p) for p in raw],conf,asdict(e)]))
        before=source();need(before==prior[ident]['source_sha256'],'Source drift')
        args=doc,raw,conf,e;report=reconstruct_equation_components(*args);r=report.baseline
        need(report==reconstruct_equation_components(*args) and source()==before,'Mutation or nondeterminism')
        need(digest(canonical([asdict(o) for o in r.legacy]))==prior[ident]['performance']['legacy']['result_sha256'],'Legacy drift')
        need(digest(canonical(asdict(r.prototype)))==prior[ident]['performance']['prototype']['result_sha256'],'Prototype drift')
        need(list(r.table_sha256)==[x['export_sha256'] for x in exports['results'] if x['paper']==ident],'Table export drift')
        for d,o in zip(r.decisions,r.prototype.candidates,strict=True):
            actual={'paper':ident,'page':o.page,'candidate_id':f'{ident}-prototype-{d.candidate_index}',**asdict(d)}
            need(json.loads(canonical(actual))==mdec[actual['candidate_id']],'M decision drift')
        need([d.candidate_index for d in report.decisions]==list(range(len(r.prototype.candidates))),'Incomplete decisions')
        snap=e.verify(doc,raw,conf,_snapshot=True)
        by_page={p.number:(p,rec,s) for p,rec,s in zip(raw,snap.pages,snap.manifest['page_sha256'],strict=True)}
        for d in report.decisions:
            if d.proposal is None:continue
            q=d.proposal;o=r.prototype.candidates[q.candidate_index];l=r.legacy[q.legacy_index]
            p,rec,s=by_page[o.page];x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            og={g.ref for part in o.parts for g in part.glyphs};lg={g.ref for part in l.parts for g in part.glyphs}
            gs=[g for c in q.components for g in c.glyphs];ag={g.ref for g in gs}
            need(ag==lg and og<ag and len(gs)==len(ag),'Membership drift')
            need({ref for c in q.components for ref in c.added_refs}==ag-og,'Addition drift')
            for g in gs:
                bi,li,si,ci=g.ref;ch=rec['detail']['blocks'][bi]['lines'][li]['spans'][si]['chars'][ci]
                need((g.text,g.bbox,g.origin)==(ch['c'],tuple(ch['bbox']),tuple(ch['origin'])),'Native source drift')
            page=next((x for x in pages if x['id']==ident and x['page']==o.page),None)
            refs=[x for x in page['objects'] if x['kind']=='equation' and x['label']==q.label] if page else []
            bb=normalize(q.bbox,w,h);ob=normalize(o.bbox,w,h)
            proposals.append({'paper':ident,'page':o.page,'candidate_id':f'{ident}-prototype-{q.candidate_index}',
                'legacy_id':f'{ident}-equation-{q.legacy_index}','record_sha256':s,'label':q.label,
                'before_glyphs':len(og),'after_glyphs':len(ag),'before_bbox':ob,'after_bbox':bb,
                'components':[{'line_ref':c.line_ref,'role':c.role,'bbox':normalize(c.bbox,w,h),'glyph_refs':[g.ref for g in c.glyphs],'added_refs':c.added_refs} for c in q.components],
                'relations':[asdict(x) for x in q.relations],
                'same_label_reference_comparison':[{'reference_id':x['object_id'],'before_iou':iou(ob,x['bbox']),'after_iou':iou(bb,x['bbox'])} for x in refs]})
        papers.append({'id':ident,'pages':count,'decisions':dict(Counter(d.disposition for d in report.decisions))})
        for page in pages:
            if page['id']!=ident:continue
            n=page['page'];p,rec,s=by_page[n];x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            need(p.geometry.rotation==0 and [w,h]==page['visible_page_points'],'Frame mismatch')
            refs=[o for o in page['objects'] if o['kind']=='equation'];oldrow=prior_rows[ident,n]
            lc=[compact(o,i,ident,'legacy',p,rec,s,doc,w,h) for i,o in enumerate(r.legacy) if o.page==n]
            pc={i:compact(o,i,ident,'prototype',p,rec,s,doc,w,h) for i,o in enumerate(r.prototype.candidates) if o.page==n}
            need(lc==oldrow['legacy']['candidates'] and list(pc.values())==oldrow['prototype']['candidates'] and refs==oldrow['references'],'Stored fields drift')
            keep=[i for i in pc if r.decisions[i].disposition!='TABLE_CELL_REVIEW']
            queue=[i for i in keep if not r.decisions[i].legacy_conflicts]
            orig=[pc[i] for i in keep];new=[dict(pc[i],bbox=normalize(report.decisions[i].proposal.bbox,w,h)) if report.decisions[i].proposal else pc[i] for i in keep]
            pools={'context_before':orig,'component_if_replaced':new,'queue_after':lc+[pc[i] for i in queue]}
            row={'paper':ident,'page':n,**{k:match(refs,v) for k,v in pools.items()}}
            need(json.loads(canonical(row['queue_after']))==mrows[ident,n]['queue_after'],'M queue drift')
            rows.append(row)
            for ref in refs:
                if ref['object_id'] in missed:traces.append({'paper':ident,'page':n,**trace_missed(ref,p,rec,w,h)})
    need(len(rows)==21 and len(traces)==20 and {t['reference_id'] for t in traces}==missed,'Incomplete diagnostic')
    metrics={k:summarize({v:sum(r[k][v] for r in rows) for v in ('tp','fp','fn')}) for k in ('context_before','component_if_replaced','queue_after')}
    return {'approval':'NOT_EVALUATED','scope':'EXPOSED_DRAFT_REVIEW_ONLY','plan_sha256':pin(PLAN),'papers':papers,
            'proposals':proposals,'missed_trace':traces,'rows':rows,'metrics':metrics,'product_changed':False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=evaluate(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))
if __name__=='__main__':main()
