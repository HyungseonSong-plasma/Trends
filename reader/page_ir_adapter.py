"""PyMuPDF adapter only: consume existing APIs, never decode PDF syntax."""
from collections import Counter,defaultdict
from dataclasses import dataclass
from hashlib import sha256
from math import isfinite
from pathlib import Path
import pymupdf
from math_engine.source import (PageIR,SourceSnapshot,SourceRef,CoordinateFrame,Capability,EvidenceStatus,
    FontEvidence,GlyphEvidence,PaintEvidence,valid_box,digest,require)

VERSION="1.0"
@dataclass(frozen=True)
class AdapterResult:
    page: PageIR
    counts: tuple[tuple[str,int],...]

def _points(x):
    return tuple(float(v) for v in x)

def _path_geometry(items):
    # Numeric tagged stream: 1=line (4), 2=cubic (8), 3=rect (5
    # including winding), 4=quad (8). Unknown operations are not guessed.
    out=[]
    for it in items:
        k=it[0]
        if k=="l" and len(it)==3:
            out.extend((1,*_points(it[1]),*_points(it[2])))
        elif k=="c" and len(it)==5:
            out.extend((2,*(v for p in it[1:] for v in _points(p))))
        elif k=="re" and len(it)==3:
            out.extend((3,*_points(it[1]),float(it[2])))
        elif k=="qu" and len(it)==2:
            q=it[1]
            out.extend((4,*(v for p in (q.ul,q.ur,q.ll,q.lr) for v in _points(p))))
        else:
            return None
    return tuple(out) if all(isfinite(v) for v in out) else None

def _unicode(cp):
    return chr(cp) if isinstance(cp,int) and 0<=cp<=0x10ffff and not 0xd800<=cp<=0xdfff else None

def adapt(page,pdf_sha256):
    require(page.rotation==0,"Nonzero rotation not verified")
    trace=page.get_texttrace()
    font_rows=page.get_fonts(full=True)
    drawings=page.get_drawings()
    images=page.get_image_info()
    # Hash API observations used by this adapter; convert MuPDF geometry
    # objects to native numeric values, not repr/address-based identity.
    def plain(v):
        if isinstance(v,(pymupdf.Point,pymupdf.Rect,pymupdf.Quad,pymupdf.Matrix)):
            if isinstance(v,pymupdf.Quad):
                return [plain(p) for p in (v.ul,v.ur,v.ll,v.lr)]
            return list(v)
        if isinstance(v,dict):
            return {k:plain(x) for k,x in v.items()}
        if isinstance(v,(list,tuple)):
            return [plain(x) for x in v]
        return v
    frame=CoordinateFrame(float(page.rect.width),float(page.rect.height),_points(page.mediabox),
                          _points(page.cropbox),page.rotation,(1,0,0,1,0,0))
    snap=SourceSnapshot(pdf_sha256,page.number+1,"PyMuPDF.get_texttrace+get_fonts+get_drawings+get_image_info",
                        pymupdf.VersionBind+"/adapter-"+VERSION,digest(plain([frame.__dict__,trace,font_rows,drawings,images])))
    sid=snap.id
    def ref(k,i):
        return SourceRef(sid,k,str(i))
    caps=tuple(Capability(k,s,detail) for k,s,detail in (
        ("native_trace",EvidenceStatus.OBSERVED,"get_texttrace; includes backend text paint observations"),
        ("glyph_id",EvidenceStatus.OBSERVED,"backend-reported glyph index; not raw PDF character code"),
        ("unicode",EvidenceStatus.OBSERVED,"backend interpretation; not independently verified"),
        ("font_resources",EvidenceStatus.OBSERVED,"get_fonts full resource inventory"),
        ("font_link",EvidenceStatus.INFERRED,"unique exact name only; may be unavailable"),
        ("raw_character_code",EvidenceStatus.UNKNOWN,"not provided by selected API"),
        ("glyph_transform",EvidenceStatus.UNKNOWN,"full per-glyph transform not exposed by selected API"),
        ("font_program_and_cmap",EvidenceStatus.UNKNOWN,"not decoded or hashed in this revision"),
        ("paint_geometry",EvidenceStatus.OBSERVED,"get_drawings and get_image_info; unsupported/degenerate objects counted"),
        ("effective_visibility",EvidenceStatus.UNKNOWN,"no occlusion or clipping inference")))
    counts=Counter(font_resources=len(font_rows),trace_spans=len(trace),drawing_occurrences=len(drawings),image_occurrences=len(images))
    fonts=[]
    names=defaultdict(list)
    for i,row in enumerate(font_rows):
        xref,ext,typ,name,resource,encoding,*rest=row
        f=FontEvidence(ref("font",i),name or None,typ or None,encoding or None,None,None,
                       (f"get_fonts:{i}:xref={xref}:resource={resource}:referencer={rest[0] if rest else 'unknown'}",))
        fonts.append(f)
        names[name].append(f.ref)
    for key in ("trace_glyph_occurrences","rejected_glyph_geometry","glyphs","glyph_id_known","unicode_known","font_link_known","font_link_ambiguous","font_link_no_exact_name","font_size_known","unicode_replacement","rejected_drawing_geometry","unsupported_path_items","retained_drawings","rejected_image_geometry","retained_images"):
        counts[key]=0
    glyphs=[]
    order=0
    for si,s in enumerate(trace):
        options=names.get(s.get("font"),[])
        font=options[0] if len(options)==1 else None
        for ci,(cp,gid,origin,bbox) in enumerate(s["chars"]):
            counts["trace_glyph_occurrences"]+=1
            index=order
            order+=1
            box=_points(bbox)
            origin=_points(origin)
            if not valid_box(box) or len(origin)!=2 or not all(isfinite(x) for x in origin):
                counts["rejected_glyph_geometry"]+=1
                continue
            uni=_unicode(cp)
            gid=gid if isinstance(gid,int) and gid>=0 else None
            size=s.get("size")
            size=float(size) if size is not None and isfinite(size) and size>0 else None
            counts["glyphs"]+=1
            counts["glyph_id_known"]+=gid is not None
            counts["unicode_known"]+=uni is not None
            counts["font_link_known"]+=font is not None
            counts["font_link_ambiguous"]+=len(options)>1
            counts["font_link_no_exact_name"]+=not options
            counts["font_size_known"]+=size is not None
            counts["unicode_replacement"]+=uni=="\ufffd"
            glyphs.append(GlyphEvidence(ref("glyph",f"{si}:{ci}"),box,origin,uni,font,gid,None,size,None,index,
                (f"get_texttrace:{si}:{ci}:seqno={s.get('seqno')}:font={s.get('font')}:type={s.get('type')}",)))
    paints=[]
    for i,d in enumerate(drawings):
        box=_points(d["rect"])
        if not valid_box(box):
            counts["rejected_drawing_geometry"]+=1
            continue
        geometry=_path_geometry(d["items"])
        if geometry is None:
            counts["unsupported_path_items"]+=1
        paints.append(PaintEvidence(ref("paint",i),box,"PATH_TAGGED" if geometry is not None else "PATH_BBOX_ONLY",
            geometry or (),EvidenceStatus.UNKNOWN,(f"get_drawings:{i}:seqno={d.get('seqno')}:type={d.get('type')}",)))
        counts["retained_drawings"]+=1
    for i,d in enumerate(images):
        box=_points(d["bbox"])
        if not valid_box(box):
            counts["rejected_image_geometry"]+=1
            continue
        geometry=tuple(float(x) for x in d.get("transform",()))
        if not all(isfinite(x) for x in geometry):
            geometry=()
        paints.append(PaintEvidence(ref("image",i),box,"IMAGE_OCCURRENCE",geometry,EvidenceStatus.UNKNOWN,
                    (f"get_image_info:{i}:number={d.get('number')}:width={d.get('width')}:height={d.get('height')}",)))
        counts["retained_images"]+=1
    require(counts["trace_glyph_occurrences"]==len(glyphs)+counts["rejected_glyph_geometry"],"Trace inventory mismatch")
    require(len(drawings)==counts["retained_drawings"]+counts["rejected_drawing_geometry"],"Drawing inventory mismatch")
    require(len(images)==counts["retained_images"]+counts["rejected_image_geometry"],"Image inventory mismatch")
    warnings=tuple(k for k in ("rejected_glyph_geometry","rejected_drawing_geometry","rejected_image_geometry","unsupported_path_items","font_link_no_exact_name","font_link_ambiguous") if counts[k])
    ir=PageIR(snap,frame,caps,tuple(fonts),tuple(glyphs),tuple(paints),warnings)
    return AdapterResult(ir,tuple(sorted(counts.items())))

class MuPDFPageAdapter:
    """Temporary backend; production reader unchanged."""
    def read_page(self,path:Path,page:int)->PageIR:
        sha=sha256(path.read_bytes()).hexdigest()
        with pymupdf.open(path) as doc:
            require(doc.is_pdf and not doc.needs_pass and 1<=page<=len(doc),"Invalid PDF or page")
            out=adapt(doc[page-1],sha).page
        require(sha256(path.read_bytes()).hexdigest()==sha,"PDF changed")
        return out
