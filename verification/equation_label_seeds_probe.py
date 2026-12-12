"""Exposed-corpus label seed diagnostic; no reference input to detector."""
import argparse,json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from verification.reference_localization import ROOT,load,pin,need,match,summarize
from verification.reference_review import inputs,normalize
from verification.equation_regression_trace import compact

PLAN=ROOT/'rev04e05o'/'evaluation_plan.json'
E=ROOT/'rev04e05e'/'result.json'
M=ROOT/'rev04e05m'/'result.json'
N=ROOT/'rev04e05n'/'result.json'
L=ROOT/'rev04e05l'/'result.json'

def evaluate(root):
    from reader.pdf_reader import PDFReader,horizontal_fragments
    from document.integrated_parser import IntegratedParser
    from document.evidence import canonical,digest
    from document.equation_label_seeds import detect_label_centered_seeds
    from document.equation_components import reconstruct_equation_components
    manifest,pages=inputs();old=load(E)['diagnostic'];m=load(M)['diagnostic'];n=load(N)['diagnostic'];exports=load(L)['diagnostic']
    prior={p['id']:p for p in old['papers']};mrows={(r['paper'],r['page']):r for r in m['rows']}
    mdec={d['candidate_id']:d for d in m['decisions']};npapers={p['id']:p for p in n['papers']}
    papers=[];rows=[];decisions=[]
    for ident,name,role,count,size,sha in manifest['papers']:
        need(role in ('development','regression'),'Holdout forbidden')
        path=root/name;need(path.stat().st_size==size and pin(path)==sha,'PDF mismatch')
        parser=IntegratedParser();inp=tuple((p,d,horizontal_fragments(d)) for p,d in PDFReader().pages_with_detail(path))
        raw=tuple(p for p,_,_ in inp);need(len(raw)==count,'Page count mismatch')
        doc,_,e=parser.parse('structure-'+ident,'raw-'+ident,raw,inp);conf=parser.configuration()
        source=lambda:digest(canonical([asdict(doc),[asdict(p) for p in raw],conf,asdict(e)]))
        before=source();need(before==prior[ident]['source_sha256'],'Source drift')
        args=doc,raw,conf,e;report=detect_label_centered_seeds(*args);r=report.baseline.baseline
        need(report==detect_label_centered_seeds(*args) and source()==before,'Mutation or nondeterminism')
        need(report.baseline==reconstruct_equation_components(*args),'N API drift')
        need(dict(Counter(d.disposition for d in report.baseline.decisions))==npapers[ident]['decisions'],'N decisions drift')
        need(digest(canonical([asdict(o) for o in r.legacy]))==prior[ident]['performance']['legacy']['result_sha256'],'Legacy drift')
        need(digest(canonical(asdict(r.prototype)))==prior[ident]['performance']['prototype']['result_sha256'],'D drift')
        need(list(r.table_sha256)==[x['export_sha256'] for x in exports['results'] if x['paper']==ident],'L drift')
        for d,o in zip(r.decisions,r.prototype.candidates,strict=True):
            actual={'paper':ident,'page':o.page,'candidate_id':f'{ident}-prototype-{d.candidate_index}',**asdict(d)}
            need(json.loads(canonical(actual))==mdec[actual['candidate_id']],'M decision drift')
        snap=e.verify(doc,raw,conf,_snapshot=True)
        by_page={p.number:(p,rec,s) for p,rec,s in zip(raw,snap.pages,snap.manifest['page_sha256'],strict=True)}
        candidates=[]
        for i,d in enumerate(report.decisions):
            p,rec,s=by_page[d.page];x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            q=d.proposal;cid=f'{ident}-label-seed-{i}'
            info={'paper':ident,'page':d.page,'candidate_id':cid,'label_ref':d.label_ref,'label':d.label,'disposition':d.disposition,
                  'neighborhood':d.neighborhood,'legacy_conflicts':d.legacy_conflicts,'prototype_conflicts':d.prototype_conflicts,
                  'competing_labels':d.competing_labels,'reviewed':any(x['id']==ident and x['page']==d.page for x in pages)}
            if q:
                refs=[g.ref for part in q.parts for g in part.glyphs]
                need(len(refs)==len(set(refs)) and q.record_sha256==s,'Source membership drift')
                for part in q.parts:
                    bi,li=part.line_ref;line=rec['detail']['blocks'][bi]['lines'][li]
                    need([g.ref for g in part.glyphs]==[(bi,li,si,ci) for si,sp in enumerate(line['spans']) for ci,_ in enumerate(sp['chars'])],'Native line coverage drift')
                    for g in part.glyphs:
                        bi,li,si,ci=g.ref;ch=rec['detail']['blocks'][bi]['lines'][li]['spans'][si]['chars'][ci]
                        need((g.text,g.bbox,g.origin)==(ch['c'],tuple(ch['bbox']),tuple(ch['origin'])),'Glyph drift')
                info.update({'bbox':normalize(q.bbox,w,h),'line_refs':[part.line_ref for part in q.parts],
                    'native_blocks':len({part.line_ref[0] for part in q.parts}),'glyph_count':len(refs),'record_sha256':s})
                if d.disposition=='NEW_REVIEW':candidates.append({'object_id':cid,'page':d.page,'bbox':info['bbox'],'label':d.label})
            decisions.append(info)
        papers.append({'id':ident,'pages':count,'dispositions':dict(Counter(d.disposition for d in report.decisions)),
                       'new_review':len(candidates)})
        for page in pages:
            if page['id']!=ident:continue
            k=page['page'];p,rec,s=by_page[k];x0,y0,x1,y1=p.geometry.cropbox;w=x1-x0;h=y1-y0
            need(p.geometry.rotation==0 and [w,h]==page['visible_page_points'],'Frame mismatch')
            refs=[o for o in page['objects'] if o['kind']=='equation']
            base=[compact(o,i,ident,'legacy',p,rec,s,doc,w,h) for i,o in enumerate(r.legacy) if o.page==k]
            base += [compact(o,i,ident,'prototype',p,rec,s,doc,w,h) for i,o in enumerate(r.prototype.candidates) if o.page==k and r.decisions[i].disposition!='TABLE_CELL_REVIEW' and not r.decisions[i].legacy_conflicts]
            extra=[o for o in candidates if o['page']==k]
            b=match(refs,base);a=match(refs,base+extra)
            need(json.loads(canonical(b))==mrows[ident,k]['queue_after'],'M queue drift')
            rmap={o['object_id']:o for o in refs};emap={o['object_id']:o for o in extra}
            rows.append({'paper':ident,'page':k,'before':b,'after':a,'new_candidates':extra,
                'new_matches':[dict(x,label_exact=rmap[x['reference_id']]['label']==emap[x['candidate_id']]['label']) for x in a['matches'] if x['candidate_id'] in emap]})
    need(len(rows)==21,'Scope drift')
    metrics={k:summarize({v:sum(r[k][v] for r in rows) for v in ('tp','fp','fn')}) for k in ('before','after')}
    before={x['reference_id'] for r in rows for x in r['before']['matches']};after={x['reference_id'] for r in rows for x in r['after']['matches']}
    return {'approval':'NOT_EVALUATED','scope':'EXPOSED_DRAFT_REVIEW_ONLY','plan_sha256':pin(PLAN),'papers':papers,
        'decisions':decisions,'metrics':metrics,'rows':rows,'recovered':sorted(after-before),'lost':sorted(before-after),'product_changed':False}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=evaluate(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps(r,sort_keys=True,allow_nan=False))
if __name__=='__main__':main()
