"""Explain frozen G1 failures without changing rules or reference data."""
import argparse,json,time
from collections import Counter
from pathlib import Path
from dataclasses import asdict
from document.native_geometry import native_lines,valid_bbox,bounding_union,center_inside
from verification.reference_localization import ROOT,load,pin,need,match,iou
from verification.reference_review import normalize
from verification.generalization_check.cache import prepare_generalization
from verification.recall_screening.screen import generate,passes
from verification.ensemble_search.runner import pagekey
from reader.pdf_reader import PDFReader
import pymupdf

FOLDER=ROOT/'rev04e05z_r1'
G1=ROOT/'rev04e05z_g1'
PLAN=FOLDER/'audit_plan.json'
def failed(f,c):
    return tuple(sorted(k for k,v in c.items() if k!='id' and not passes(f,k,v)))
def minimal(sets):
    sets=set(map(frozenset,sets))
    return [sorted(s) for s in sorted(sets,key=lambda x:(len(x),sorted(x))) if not any(t<s for t in sets)]
def stroke_intersects(box,path_box):
    # Closed intersection retains zero-height/zero-width vector line paths.
    return max(box[0],path_box[0])<=min(box[2],path_box[2]) and max(box[1],path_box[1])<=min(box[3],path_box[3])
def geometry(page,ref,detail,strokes):
    b=ref['bbox'];w,h=page.width,page.height
    box=tuple(v*s/1000 for v,s in zip(b,(w,h,w,h)))
    membership={g.ref for l in page.lines for g in l.features}
    raw=[]
    for line,chars in native_lines(detail):
        for ident,c,bb in chars:
            if valid_bbox(bb) and c.get('c','').strip() and center_inside(box,bb):
                span=detail['blocks'][ident[0]]['lines'][ident[1]]['spans'][ident[2]]
                raw.append((ident,bb,span.get('font',''),span.get('size',0)))
    inside={r[0] for r in raw}
    touched=[l for l in page.lines if l.glyphs&inside]
    def score(bs):return iou(b,normalize(bounding_union(bs),w,h)) if bs else 0.
    def within(bb):return center_inside(box,bb)
    fonts=Counter((f,round(s,4)) for _,_,f,s in raw)
    return {'raw_inside_nonspace':len(raw),'retained_inside_nonspace':len(inside&membership),
        'omitted_refs':sorted(inside-membership),'inside_glyph_bbox_iou':score([r[1] for r in raw]),
        'full_member_line_bbox_iou':score([l.bbox for l in touched]),
        'member_lines':[{'ref':l.ref,'bbox':l.bbox,'inside_nonspace':len(l.glyphs&inside),
            'outside_nonspace':sum(g.role!='space' and not within(g.bbox) for g in l.features),
            'label':l.label,'words':l.words,'strict':l.strict,'extended':l.extended,'blocked':l.blocked} for l in touched],
        'font_sizes':[{'font':k[0],'size':k[1],'glyphs':n} for k,n in sorted(fonts.items())],
        'vector_paths_intersecting':sum(stroke_intersects(box,x) for x in strokes),
        'inside_glyph_refs':sorted(inside),'diagnostic_only':True}
def run(root):
    start=time.perf_counter();plan=load(PLAN);old=load(G1/'result.json');config=old['config']
    need(pin(G1/'reference_draft.json')==plan['frozen']['annotation_sha256'],'Annotation drift')
    pages,refs,pins,_=prepare_generalization(root)
    names={r[0]:r[1] for r in load(G1/'manifest.json')['papers']}
    expected=set(old['unmatched']['D4']);old_d3=set(old['unmatched']['D3'])
    need(len(expected)==23 and old_d3<=expected,'Miss scope drift')
    gates=sorted(k for k in config if k!='id')
    variants=['D3','D4']+gates
    totals={k:Counter() for k in variants};miss={k:[] for k in variants}
    paper={};rows=[];audit=[]
    for page in pages:
        k=pagekey(page);rs=refs[k];pool,keys,fs=generate(page)
        candidates=[{'object_id':str(i),'bbox':normalize(key[1],page.width,page.height)} for i,key in enumerate(keys)]
        failures=[failed(f,config) for f in fs]
        results={}
        for v in variants:
            cs=candidates if v=='D3' else [c for c,why in zip(candidates,failures,strict=True) if not why or (v!='D4' and why==(v,))]
            m=match(rs,cs)
            stats={'references':len(rs),'matched':m['tp'],'candidates':len(cs)}
            totals[v].update(stats);paper.setdefault(page.paper,{k:Counter() for k in variants})[v].update(stats)
            miss[v].extend(m['unmatched_references']);results[v]=m
        lost=[ref for ref in rs if ref['object_id'] in expected]
        if not lost:continue
        path=root/names[page.paper];detail=PDFReader().detailed_layout(path,page.page)
        with pymupdf.open(path) as doc:
            strokes=[tuple(d['rect']) for d in doc[page.page-1].get_drawings()]
        for ref in lost:
            ident=ref['object_id']
            scores=[iou(ref['bbox'],c['bbox']) for c in candidates]
            hit=[i for i,v in enumerate(scores) if v>=.5]
            best=max(range(len(scores)),key=lambda i:(scores[i],-i)) if scores else None
            retained=[i for i,why in enumerate(failures) if not why]
            best4=max(retained,key=lambda i:(scores[i],-i)) if retained else None
            sets=Counter(failures[i] for i in hit)
            audit.append({'reference_id':ident,'paper':page.paper,'page':page.page,'label':ref['label'],'reference_bbox':ref['bbox'],
                'stage':'GENERATION' if ident in old_d3 else 'SCREENING',
                'D3_best_iou':scores[best] if best is not None else 0.,'D4_best_iou':scores[best4] if best4 is not None else 0.,
                'D3_qualifying_candidates':len(hit),'D4_qualifying_candidates':sum(not failures[i] for i in hit),
                'rejected_gate_sets':[{'gates':list(s),'count':n} for s,n in sorted(sets.items())],
                'minimal_gate_removals':minimal(sets),'single_gate_match_recovery':[v for v in gates if ident not in results[v]['unmatched_references']],
                'best_D3_source':None if best is None else {**pool.evidence(keys[best]),'features':asdict(fs[best]),'failed':failures[best]},
                'geometry':geometry(page,ref,detail,strokes)})
    for v in ('D3','D4'):
        need(all(totals[v][k]==old['results'][v][k] for k in ('references','matched','candidates')),'G1 count drift')
        need(sorted(miss[v])==old['unmatched'][v],'G1 identity drift')
        for p in paper:need(all(paper[p][v][k]==old['paper_counts'][p][v][k] for k in ('references','matched','candidates')),'G1 paper drift')
    need(len(audit)==23,'Audit incomplete')
    unique=Counter()
    for a in audit:
        if a['stage']=='SCREENING':
            for x in a['minimal_gate_removals']:
                unique['+'.join(x)]+=1
    # Recheck original source bytes after the separate raw geometry reads.
    for p in load(G1/'manifest.json')['papers']:need(pin(root/p[1])==p[6],'Source drift')
    compact=[]
    for a in audit:
        g=a['geometry']
        compact.append({**{k:v for k,v in a.items() if k not in ('geometry','best_D3_source','rejected_gate_sets')},
            'geometry':{k:g[k] for k in ('raw_inside_nonspace','retained_inside_nonspace','inside_glyph_bbox_iou','full_member_line_bbox_iou','vector_paths_intersecting')},
            'member_line_count':len(g['member_lines']),'best_D3_features':a['best_D3_source']['features'] if a['best_D3_source'] else None})
    return {'revision':plan['revision'],'scope':'EXPOSED_G1_READ_ONLY_DIAGNOSTIC','plan_sha256':pin(PLAN),
        'annotation_sha256':pin(G1/'reference_draft.json'),'replay':True,'pages':len(pages),'references':172,'audited':len(audit),
        'results':totals,'minimal_removal_counts':unique,'unmatched':{v:sorted(a) for v,a in miss.items()},
        'counterfactuals':{v:{'recovered':sorted(expected-set(miss[v])),'lost_previously_matched':sorted(set(miss[v])-expected)} for v in gates},
        'audit_summary':compact,'audit':audit,'source_pins':pins,'elapsed_seconds':time.perf_counter()-start,
        'rule_tuning':False,'annotation_changed':False,'default_changed':False,'holdout':'NOT_EVALUATED','machine_learning':'DEFERRED'}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('pdf_root',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    r=run(a.pdf_root)
    with a.output.open('x',encoding='utf-8') as f:json.dump(r,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({k:v for k,v in r.items() if k not in ('audit','source_pins')},sort_keys=True))
if __name__=='__main__':main()
