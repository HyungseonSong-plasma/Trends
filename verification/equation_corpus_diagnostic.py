"""Exploratory actual-PDF comparison of frozen legacy and experimental detectors."""
import argparse
from collections import Counter
from dataclasses import asdict
import gc
import json
from pathlib import Path
from statistics import median
import time
from verification.reference_localization import ROOT, FOLDER, load,pin,need,match,summarize,validate
from verification.reference_expansion import EXPANSION,MANIFEST,validate_expansion

PLAN=ROOT/'rev04e05e'/'evaluation_plan.json'

def transition(before,after,refs):
    b={r['reference_id']:r for r in before['matches']}
    a={r['reference_id']:r for r in after['matches']}
    return {'recovered':sorted(a.keys()-b.keys()),'lost':sorted(b.keys()-a.keys()),
            'retained':sorted(a.keys()&b.keys()),'still_missed':sorted({r['object_id'] for r in refs}-a.keys()-b.keys())}

def label_counts(refs,candidates,matching):
    r={o['object_id']:o for o in refs};c={o['object_id']:o for o in candidates}
    return {'numbered_matches':sum(r[m['reference_id']]['label'] is not None for m in matching['matches']),
            'numbered_label_exact':sum(r[m['reference_id']]['label'] is not None and r[m['reference_id']]['label']==c[m['candidate_id']]['label'] for m in matching['matches'])}

def glyph_source(g,detail):
    try:
        bi,li,si,ci=g.ref
        if any(type(i) is not int or i<0 for i in g.ref):return False
        ch=detail['blocks'][bi]['lines'][li]['spans'][si]['chars'][ci]
        return g.text==ch['c'] and g.bbox==tuple(ch['bbox']) and g.origin==tuple(ch['origin'])
    except (IndexError,KeyError,TypeError,ValueError):return False

def source_check(o,raw,record,sha,doc,grouped):
    refs=[g.ref for p in o.parts for g in p.glyphs]
    binding=(o.raw_run_id==doc.raw_run_id and o.structure_run_id==doc.structure_run_id and o.page==raw.number
             and o.raw_sha256==record['raw_sha256'] and o.detail_sha256==record['detail_sha256'] and o.record_sha256==sha)
    glyphs=bool(refs) and len(refs)==len(set(refs)) and all(glyph_source(g,record['detail']) for p in o.parts for g in p.glyphs)
    if grouped:
        complete=True
        for p in o.parts:
            bi,li=p.line_ref;line=record['detail']['blocks'][bi]['lines'][li]
            expected=[(bi,li,si,ci) for si,s in enumerate(line['spans']) for ci,_ in enumerate(s['chars'])]
            complete &= [g.ref for g in p.glyphs]==expected and p.text==''.join(g.text for g in p.glyphs)
    else:
        complete=all(p.mapping=='MATCH_NONWHITESPACE' for p in o.parts)
    return {'binding':binding,'native_glyph_consistency':glyphs,'own_unit_coverage':bool(complete),'glyph_count':len(refs)}

def timing(functions,args,paper_index):
    timings={k:[] for k in functions};cpu={k:[] for k in functions};outputs={}
    from document.evidence import canonical,digest
    hashes={k:[] for k in functions}
    for i in range(3):
        order=list(functions)
        if (paper_index+i)%2:order.reverse()
        for k in order:
            gc.collect();t=time.perf_counter();c=time.process_time()
            o=functions[k](*args)
            cpu[k].append(time.process_time()-c);timings[k].append(time.perf_counter()-t)
            hashes[k].append(digest(canonical(asdict(o) if k=='prototype' else [asdict(x) for x in o])))
            outputs[k]=o
    need(all(len(set(v))==1 for v in hashes.values()),'Non-deterministic output')
    return outputs,{k:{'wall_seconds':timings[k],'cpu_seconds':cpu[k],'median_wall_seconds':median(timings[k]),'median_cpu_seconds':median(cpu[k]),'result_sha256':hashes[k][0]} for k in functions}

def evaluate(root):
    from document.evidence import canonical,digest
    from document.integrated_parser import IntegratedParser
    from document.equations import extract_equations
    from document.equation_context import assess_grouped_equations
    from reader.pdf_reader import PDFReader,horizontal_fragments
    manifest=load(MANIFEST);pilot=load(FOLDER/'reference_draft.json');expanded=load(EXPANSION/'reference_draft.json')
    validate(load(FOLDER/'annotation_plan.json'),pilot,manifest)
    validate_expansion(load(EXPANSION/'annotation_plan.json'),expanded,manifest,pilot)
    pages=sorted(pilot['pages']+expanded['pages'],key=lambda p:(p['id'],p['page']))
    old=load(EXPANSION/'result.json')['localization']
    oldrows={(r['paper'],r['page']):r for r in old['rows'] if r['kind']=='equation'}
    papers=[];rows=[]
    for index,(ident,name,role,count,size,sha) in enumerate(manifest['papers']):
        need(role in ('development','regression'),'Holdout forbidden')
        path=root/name;need(path.stat().st_size==size and pin(path)==sha,'Source mismatch')
        parser=IntegratedParser();inputs=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
        raw=tuple(p for p,_,_ in inputs);need(len(raw)==count,'Page count drift')
        doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inputs)
        args=doc,raw,parser.configuration(),e
        before=digest(canonical([asdict(doc),[asdict(p) for p in raw],args[2],asdict(e)]))
        outputs,perf=timing({'legacy':extract_equations,'prototype':assess_grouped_equations},args,index)
        need(before==digest(canonical([asdict(doc),[asdict(p) for p in raw],args[2],asdict(e)])),'Source mutation')
        results={'legacy':outputs['legacy'],'prototype':outputs['prototype'].candidates}
        snapshot=e.verify(doc,raw,args[2],_snapshot=True)
        records={p.number:(p,r,s) for p,r,s in zip(raw,snapshot.pages,snapshot.manifest['page_sha256'],strict=True)}
        compact={};checks={}
        for mode,objects in results.items():
            compact[mode]=[];checks[mode]=Counter();used=set()
            for i,o in enumerate(objects):
                p,r,s=records[o.page];ck=source_check(o,p,r,s,doc,mode=='prototype')
                need(ck['binding'],'Candidate source binding mismatch')
                checks[mode].update({k:int(v) for k,v in ck.items()})
                for part in o.parts:
                    for g in part.glyphs:
                        key=(o.page,g.ref)
                        if key in used:checks[mode]['reused_glyph_occurrences']+=1
                        used.add(key)
                x0,y0,x1,y1=p.geometry.cropbox;b=o.bbox
                compact[mode].append({'object_id':f'{ident}-equation-{i}' if mode=='legacy' else f'{ident}-prototype-{i}',
                    'page':o.page,'bbox':[1000*b[0]/(x1-x0),1000*b[1]/(y1-y0),1000*b[2]/(x1-x0),1000*b[3]/(y1-y0)],
                    'label':o.label,'status':o.status,'reason':o.reason,'parts':len(o.parts),**ck})
            checks[mode]['candidates']=len(objects)
        for p in pages:
            if p['id']!=ident:continue
            n=p['page'];raw_p=records[n][0];x0,y0,x1,y1=raw_p.geometry.cropbox
            need(raw_p.geometry.rotation==0 and [x1-x0,y1-y0]==p['visible_page_points'] and p['coverage']['equation']=='COMPLETE','Reference frame/scope mismatch')
            refs=[o for o in p['objects'] if o['kind']=='equation'];row={'paper':ident,'page':n,'references':refs}
            for mode in results:
                cand=[o for o in compact[mode] if o['page']==n]
                m=match(refs,cand)
                row[mode]={'candidates':cand,**m,**label_counts(refs,cand,m)}
            b=row['legacy'];prior=oldrows[ident,n]
            need([{k:o[k] for k in ('object_id','bbox','status')} for o in b['candidates']]==prior['candidates'] and all(b[k]==prior[k] for k in ('tp','fp','fn','matches','unmatched_references','unmatched_candidates')),'Legacy localization drift')
            row['transition']=transition(b,row['prototype'],refs);rows.append(row)
        abstentions=outputs['prototype'].abstentions
        papers.append({'id':ident,'filename':name,'pages':count,'pdf_sha256':sha,'source_sha256':before,
            'performance':perf,'source_checks':{k:dict(v) for k,v in checks.items()},
            'candidate_counts':{k:len(v) for k,v in results.items()},
            'diagnostic_counts':dict(Counter(a.disposition for a in abstentions)),
            'abstention_reasons':dict(Counter(a.reason for a in abstentions if a.status=='ABSTAINED'))})
    metrics={k:{**summarize({v:sum(r[k][v] for r in rows) for v in ('tp','fp','fn')}),
        **{v:sum(r[k][v] for r in rows) for v in ('numbered_matches','numbered_label_exact')}} for k in ('legacy','prototype')}
    need(all(metrics['legacy'][k]==old['metrics']['equation'][k] for k in ('tp','fp','fn','precision','recall')),'Frozen metric drift')
    return {'scope':'EXPLORATORY_DRAFT_DIAGNOSTIC','approval':'NOT_EVALUATED','external_review':'PENDING',
            'transcription_fidelity':'NOT_EVALUATED','plan_sha256':pin(PLAN),
            'reference_pins':[pin(FOLDER/'reference_draft.json'),pin(EXPANSION/'reference_draft.json')],
            'papers':papers,'reviewed_pages':len(rows),'total_pages':sum(p['pages'] for p in papers),'metrics':metrics,
            'transition':{k:[i for r in rows for i in r['transition'][k]] for k in ('recovered','lost','retained','still_missed')},'rows':rows}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=evaluate(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))

if __name__=='__main__':main()
