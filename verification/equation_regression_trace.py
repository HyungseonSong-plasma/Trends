"""Trace frozen real-PDF regression and test source-conflict separation, not a detector."""
import argparse
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path
from verification.reference_localization import ROOT,load,pin,need,match,summarize,iou,valid_box
from verification.reference_review import inputs,normalize,intersection
from verification.equation_corpus_diagnostic import source_check

PLAN=ROOT/'rev04e05f'/'analysis_plan.json'
BASELINE=ROOT/'rev04e05e'/'result.json'

def glyph_refs(o):
    return {g.ref for p in o.parts for g in p.glyphs}

def conflicts(prototype,legacy):
    if prototype.page!=legacy.page:return ()
    reasons=[]
    if glyph_refs(prototype)&glyph_refs(legacy):reasons.append('SHARED_GLYPH')
    if intersection(prototype.bbox,legacy.bbox)>0:reasons.append('POSITIVE_AREA_OVERLAP')
    return tuple(reasons)

def separate(legacy,prototype):
    """Do not promote, merge or modify any candidate; partition review-only observations."""
    links={i:[{'legacy_index':j,'reasons':r} for j,l in enumerate(legacy) if (r:=conflicts(p,l))]
           for i,p in enumerate(prototype)}
    return [i for i,hits in links.items() if not hits],links

def fraction(a,b):
    return intersection(a,b)/((a[2]-a[0])*(a[3]-a[1]))

def line_features(line,eligible,ref):
    from document.equation_detector import _LABEL,_compact_math,_MARKERS,_WORD,_FUNCTIONS
    text=''.join(ch['c'] for s in line['spans'] for ch in s['chars'])
    label=_LABEL.search(text);body=text[:label.start()] if label else text
    return {'line_ref':ref,'eligible_native_line':ref in eligible,
            'label_suffix':label[1] if label else None,'label_only':bool(_LABEL.fullmatch(text.strip())),
            'compact_math':_compact_math(body),'math_marker':any(c in _MARKERS for c in body),
            'nonfunction_word_count':sum(w.casefold() not in _FUNCTIONS for w in _WORD.findall(body)),
            'glyph_count':sum(len(s['chars']) for s in line['spans'])}

def compact(o,i,ident,mode,raw,record,sha,doc,w,h):
    return {'object_id':f'{ident}-equation-{i}' if mode=='legacy' else f'{ident}-prototype-{i}',
            'page':o.page,'bbox':normalize(o.bbox,w,h),'label':o.label,'status':o.status,
            'reason':o.reason,'parts':len(o.parts),**source_check(o,raw,record,sha,doc,mode=='prototype')}

def evaluate(root):
    from document.evidence import canonical,digest
    from document.integrated_parser import IntegratedParser
    from document.equations import _extract_verified as extract_legacy
    from document.tables import _extract_verified as extract_tables
    from document.equation_context import assess_grouped_equations
    from document.equation_detector import _lines
    from reader.pdf_reader import PDFReader,horizontal_fragments
    old=load(BASELINE)['diagnostic'];manifest,pages=inputs()
    oldpapers={p['id']:p for p in old['papers']}
    oldrows={(r['paper'],r['page']):r for r in old['rows']}
    lost=[];unmatched=[];pool_rows=[];papers=[]
    for ident,name,role,count,size,sha in manifest['papers']:
        need(role in ('development','regression'),'Holdout forbidden')
        path=root/name;need(path.stat().st_size==size and pin(path)==sha,'PDF identity mismatch')
        parser=IntegratedParser();inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
        raw=tuple(p for p,_,_ in inp);need(len(raw)==count,'Page count drift')
        doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inp);conf=parser.configuration()
        source=lambda:digest(canonical([asdict(doc),[asdict(p) for p in raw],conf,asdict(e)]))
        need(source()==oldpapers[ident]['source_sha256'],'Source snapshot drift')
        snap=e.verify(doc,raw,conf,_snapshot=True)
        legacy=extract_legacy(doc,raw,snap);tables=extract_tables(doc,raw,snap)
        report=assess_grouped_equations(doc,raw,conf,e);prototype=report.candidates
        need(source()==oldpapers[ident]['source_sha256'],'Source mutation')
        need(digest(canonical([asdict(o) for o in legacy]))==oldpapers[ident]['performance']['legacy']['result_sha256'],'Legacy result hash drift')
        need(digest(canonical(asdict(report)))==oldpapers[ident]['performance']['prototype']['result_sha256'],'Prototype result hash drift')
        queue,links=separate(legacy,prototype)
        papers.append({'id':ident,'pages':count,'legacy':len(legacy),'prototype':len(prototype),
                       'review_queue':len(queue),'conflicting':len(prototype)-len(queue)})
        for page in pages:
            if page['id']!=ident:continue
            n=page['page'];prior=oldrows[ident,n]
            index=next(i for i,p in enumerate(raw) if p.number==n);p=raw[index];record=snap.pages[index];rs=snap.manifest['page_sha256'][index]
            x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            need(p.geometry.rotation==0 and [w,h]==page['visible_page_points'],'Reference frame mismatch')
            li={i:o for i,o in enumerate(legacy) if o.page==n};pi={i:o for i,o in enumerate(prototype) if o.page==n}
            lc={i:compact(o,i,ident,'legacy',p,record,rs,doc,w,h) for i,o in li.items()}
            pc={i:compact(o,i,ident,'prototype',p,record,rs,doc,w,h) for i,o in pi.items()}
            need(list(lc.values())==prior['legacy']['candidates'] and list(pc.values())==prior['prototype']['candidates'],'Candidate fields drift')
            refs=[o for o in page['objects'] if o['kind']=='equation']
            need(refs==prior['references'],'Reference drift')
            pool={'legacy':list(lc.values()),'naive_union':list(lc.values())+list(pc.values()),
                  'queue_if_promoted':list(lc.values())+[pc[i] for i in pi if i in queue]}
            pool_rows.append({'paper':ident,'page':n,**{k:match(refs,v) for k,v in pool.items()}})
            if not prior['transition']['lost'] and not prior['prototype']['unmatched_candidates']:continue
            lines={l.ref:l for l in _lines(record['detail'],w,h)}
            native={ (bi,lj):l for bi,b in enumerate(record['detail']['blocks']) for lj,l in enumerate(b.get('lines',()))}
            diagnostics=[a for a in report.abstentions if a.page==n]
            def diag(refs):
                return [{'reason':a.reason,'disposition':a.disposition,'line_refs':a.line_refs,
                         'evidence_line_refs':a.evidence_line_refs,'competing_labels':a.competing_labels}
                        for a in diagnostics if set(a.line_refs)&refs]
            def feature(ref):
                return line_features(native[ref],lines,ref)
            for rid in prior['transition']['lost']:
                ref=next(o for o in refs if o['object_id']==rid)
                m=next(m for m in prior['legacy']['matches'] if m['reference_id']==rid)
                j=next(j for j,c in lc.items() if c['object_id']==m['candidate_id']);o=li[j]
                g=glyph_refs(o);line_ids={r[:2] for r in g}
                overlaps=[]
                for i,q in pi.items():
                    shared=g&glyph_refs(q)
                    if shared or intersection(ref['bbox'],pc[i]['bbox'])>0:
                        overlaps.append({'candidate_id':pc[i]['object_id'],'label':q.label,
                            'iou':round(iou(ref['bbox'],pc[i]['bbox']),6),'shared_legacy_glyphs':len(shared),
                            'legacy_glyph_fraction':len(shared)/len(g) if g else None})
                present=g&{r for q in pi.values() for r in glyph_refs(q)}
                lost.append({'reference_id':rid,'paper':ident,'page':n,'label':ref['label'],'reference_bbox':ref['bbox'],
                    'legacy':lc[j],'legacy_iou':m['iou'],'legacy_glyphs':len(g),'glyphs_present_in_any_prototype':len(present),
                    'line_features':[feature(r) for r in sorted(line_ids)],
                    'candidate_intersections':overlaps,'diagnostics':diag(line_ids),'raw_sha256':record['raw_sha256'],
                    'category':'PARTIAL_OR_OVERLAPPING_CANDIDATE' if overlaps else 'NO_INTERSECTING_CANDIDATE'})
            for cid in prior['prototype']['unmatched_candidates']:
                i=next(i for i,c in pc.items() if c['object_id']==cid);o=pi[i];box=pc[i]['bbox'];g=glyph_refs(o);line_ids={q.line_ref for q in o.parts}
                draft_hits=[{'id':r['object_id'],'kind':r['kind'],'label':r['label'],
                             'fraction_of_candidate':fraction(box,r['bbox']),'iou':round(iou(box,r['bbox']),6)}
                            for r in page['objects'] if intersection(box,r['bbox'])>0]
                region_hits=[{'region_index':ri,'kind':r['kind'],'reason':r['reason'],
                              'fraction_of_candidate':fraction(o.bbox,r['bbox'])}
                             for ri,r in enumerate(record['semantic']['regions']) if valid_box(normalize(r['bbox'],w,h)) and intersection(o.bbox,r['bbox'])>0]
                table_hits=[{'region_index':t.region_index,'status':t.status,'glyph_overlap':len(g&{r for c in t.cells for r in c.glyph_refs}),
                             'fraction_of_candidate':fraction(o.bbox,t.bbox)}
                            for t in tables if t.page==n and intersection(o.bbox,t.bbox)>0]
                unmatched.append({'candidate_id':cid,'paper':ident,'page':n,'candidate':pc[i],
                    'draft_intersections':draft_hits,'semantic_region_intersections':region_hits,'table_source_intersections':table_hits,
                    'legacy_conflicts':[{'legacy_id':lc[x['legacy_index']]['object_id'],'reasons':x['reasons']} for x in links[i]],
                    'review_queue':i in queue,'line_features':[feature(r) for r in sorted(line_ids)],
                    'diagnostics':diag(line_ids),'raw_sha256':record['raw_sha256']})
    need(len(lost)==11 and {r['reference_id'] for r in lost}==set(old['transition']['lost']),'Lost trace incomplete')
    expected={i for r in old['rows'] for i in r['prototype']['unmatched_candidates']}
    need(len(unmatched)==len(expected)==26 and {r['candidate_id'] for r in unmatched}==expected,'Unmatched trace incomplete')
    metrics={k:summarize({v:sum(r[k][v] for r in pool_rows) for v in ('tp','fp','fn')}) for k in ('legacy','naive_union','queue_if_promoted')}
    need(metrics['legacy']=={k:old['metrics']['legacy'][k] for k in ('tp','fp','fn','precision','recall')},'Legacy metrics drift')
    return {'scope':'DRAFT_DIAGNOSTIC_ONLY','plan_sha256':pin(PLAN),'baseline_sha256':pin(BASELINE),
            'papers':papers,'lost':lost,'unmatched':unmatched,'pool_rows':pool_rows,'counterfactual_metrics':metrics,
            'lost_categories':dict(Counter(r['category'] for r in lost)),
            'unmatched_summary':{'draft_table_intersection':sum(any(x['kind']=='table' for x in r['draft_intersections']) for r in unmatched),
                                 'draft_equation_intersection':sum(any(x['kind']=='equation' for x in r['draft_intersections']) for r in unmatched),
                                 'table_source_intersection':sum(bool(r['table_source_intersections']) for r in unmatched),
                                 'legacy_conflict':sum(bool(r['legacy_conflicts']) for r in unmatched),
                                 'review_queue':sum(r['review_queue'] for r in unmatched)},
            'approval':'NOT_EVALUATED','external_review':'PENDING','product_changed':False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=evaluate(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))
if __name__=='__main__':main()
