"""Reference-free hypothesis enumeration; no candidate ownership or classification."""
from collections import defaultdict
from statistics import median
from document.native_geometry import bounding_union
from verification.algorithm_search.search import center,height,column,overlap

def line_groups(page):
    ordered=sorted(range(len(page.lines)),key=lambda i:(center(page.lines[i].bbox),page.lines[i].bbox[0],i))
    yield ordered
    if page.gutter is not None:
        for k in (0,1):
            yield [i for i in ordered if column(page.lines[i].bbox,page.gutter)==k]

def windows(seq,limit):
    for i in range(len(seq)):
        for j in range(i+1,min(len(seq),i+limit)+1):
            yield seq[i:j]

def bands(page,ids):
    if not ids:return []
    h=median(height(page.lines[i].bbox) for i in ids)
    out=[]
    for i in ids:
        if not out or center(page.lines[i].bbox)-center(page.lines[out[-1][0]].bbox)>.5*h:
            out.append([])
        out[-1].append(i)
    return out

class Pool:
    def __init__(self,page):
        self.page=page
        self.glyphs={}
        self.lines={}
        self.items={}
        for i,l in enumerate(page.lines):
            for g in l.features:
                if g.ref in self.glyphs:raise ValueError('Duplicate native glyph identity')
                self.glyphs[g.ref]=g;self.lines[g.ref]=i
            if set(g.ref for g in l.features)!=set(l.glyphs):raise ValueError('Native feature membership drift')
    def add(self,refs,stage,box=None,detector=None):
        refs=frozenset(refs)
        if not refs:return
        gs=[self.glyphs[r] for r in sorted(refs)]
        ids=tuple(sorted({self.lines[r] for r in refs}))
        if box is None:box=bounding_union([g.bbox for g in gs])
        box=tuple(box)
        if not (0<=box[0]<box[2]<=self.page.width and 0<=box[1]<box[3]<=self.page.height):
            return
        key=(tuple(sorted(refs)),box)
        if key not in self.items:
            self.items[key]={'stages':set(),'detectors':set(),'lines':ids}
        item=self.items[key];item['stages'].add(stage)
        if detector is not None:item['detectors'].add(detector)
    def add_lines(self,ids,stage):
        self.add((g for i in ids for g in self.page.lines[i].glyphs),stage)
    def add_raw(self,p,c):
        ids,box,refs=p
        if tuple(sorted(set(ids)))!=ids or not ids or any(i<0 or i>=len(self.page.lines) for i in ids):
            raise ValueError('Invalid raw native membership')
        ls=[self.page.lines[i] for i in ids]
        if refs!=frozenset(g for l in ls for g in l.glyphs) or box!=bounding_union([l.bbox for l in ls]):
            raise ValueError('Raw geometry or ownership drift')
        self.add(refs,'raw',box,c['id'])
    def expand(self):
        for seq in line_groups(self.page):
            for ids in windows(seq,24):self.add_lines(ids,'line')
            for group in windows(bands(self.page,seq),8):
                ids=[i for band in group for i in band]
                if len(ids)<=48:self.add_lines(ids,'band')
        for i,l in enumerate(self.page.lines):
            if l.label is None and not any(g.role in ('relation','operator','bar') for g in l.features):continue
            gs=sorted((g for g in l.features if g.role!='space'),key=lambda g:((g.bbox[0]+g.bbox[2])/2,g.ref))
            for subset in windows(gs,32):self.add((g.ref for g in subset),'glyph')
    def evidence(self,key):
        refs,box=key;item=self.items[key];ls=[self.page.lines[i] for i in item['lines']]
        return {'bbox':box,'glyph_refs':refs,'line_refs':[l.ref for l in ls],
            'stages':sorted(item['stages']),'detectors':sorted(item['detectors']),
            'blocked_context':any(l.blocked for l in ls),'label_count':sum(l.label is not None for l in ls),
            'cross_gutter':column(box,self.page.gutter)<0,
            'protected_overlap':any(overlap(box,b) or bool(set(refs)&g) for b,g in self.page.protected)}
