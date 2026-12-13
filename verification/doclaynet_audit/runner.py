"""Audit immutable training data; preserve invalid geometry and do not run a detector."""
import argparse
import hashlib
import io
import json
import math
import re
import unicodedata
from collections import Counter
from pathlib import Path
from urllib.request import Request, urlopen

from verification.doclaynet_acquisition.runner import download, candidate_box

PLAN = Path(__file__).resolve().parents[1] / "rev04e05z_r1d3/audit_plan.json"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def request(url, **headers):
    return urlopen(Request(url, headers={"User-Agent": "Trends-benchmark/1.0", **headers}), timeout=90)


def inventory(source):
    url = f'https://huggingface.co/api/datasets/{source["dataset"]}/tree/{source["revision"]}/data'
    with request(url) as response:
        rows = json.load(response)
        require(not response.headers.get("Link"), "Unexpected paginated tree; refusing incomplete inventory")
    specs = {}
    for item in rows:
        path = item.get("path", "")
        m = re.fullmatch(r"data/train-(\d{5})-of-00072\.parquet", path)
        if not m:
            continue
        lfs = item["lfs"]
        sha = lfs["oid"]
        require(re.fullmatch(r"[a-f0-9]{64}", sha), "Invalid upstream SHA256")
        require(item["size"] == lfs["size"] > 0, "Inconsistent shard size")
        specs[int(m[1])] = {"path": path, "sha256": sha, "bytes": item["size"]}
    require(set(specs) == set(range(source["train_shards"])), "Incomplete training inventory")
    return [specs[i] for i in sorted(specs)]


def resolve(source, spec):
    return f'https://huggingface.co/datasets/{source["dataset"]}/resolve/{source["revision"]}/{spec["path"]}'


class RangeReader(io.RawIOBase):
    """Strict HTTP byte-range reader with shared transfer budget."""
    def __init__(self, url, size, budget):
        self.url, self.size, self.budget, self.pos = url, size, budget, 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        start = {0: 0, 1: self.pos, 2: self.size}[whence]
        require(start + offset >= 0, "Negative seek")
        self.pos = start + offset
        return self.pos

    def read(self, n=-1):
        remaining = max(0, self.size - self.pos)
        n = remaining if n < 0 else min(n, remaining)
        if not n:
            return b""
        require(n <= self.budget[0], "Range scan budget exhausted")
        end = self.pos + n - 1
        with request(self.url, Range=f"bytes={self.pos}-{end}", **{"Accept-Encoding": "identity"}) as response:
            require(response.status == 206, "Server did not honor range")
            require(response.headers.get("Content-Range") == f"bytes {self.pos}-{end}/{self.size}", "Incorrect byte range")
            data = response.read(n + 1)
        require(len(data) == n, "Range length mismatch")
        self.pos += n
        self.budget[0] -= n
        return data

    def readinto(self, buf):
        data = self.read(len(buf))
        buf[:len(data)] = data
        return len(data)


def rows(parquet, columns):
    for batch in parquet.iter_batches(batch_size=16, columns=columns, use_threads=False):
        yield from batch.to_pylist()


def scan_rows(items):
    categories = Counter()
    positive, negative = set(), set()
    for row in items:
        m = row["metadata"]
        categories[m["doc_category"]] += 1
        if m["doc_category"] == "scientific_articles":
            (positive if 3 in row["category_id"] else negative).add(m["page_hash"])
    conflict = positive & negative
    return {"categories": dict(categories), "scientific_positive": len(positive - conflict),
            "scientific_negative": len(negative - conflict), "annotation_conflicts": len(conflict)}


def choose(scans, minimum):
    both = [s for s in scans if min(s["scientific_positive"], s["scientific_negative"]) >= minimum]
    if both:
        return [both[0]["path"]]
    positive = next((s["path"] for s in scans if s["scientific_positive"] >= minimum), None)
    negative = next((s["path"] for s in scans if s["scientific_negative"] >= minimum), None)
    return list(dict.fromkeys(p for p in (positive, negative) if p))


def overflow(box, width, height):
    x, y, w, h = box
    return [max(0.0, -x), max(0.0, -y), max(0.0, x+w-width), max(0.0, y+h-height)]


def polygon_bounds(segmentation):
    if not isinstance(segmentation, list) or not segmentation:
        return None
    parts = segmentation if isinstance(segmentation[0], list) else [segmentation]
    if any(not isinstance(p, list) or len(p) < 6 or len(p) % 2 for p in parts):
        return None
    values = [v for p in parts for v in p]
    if not all(isinstance(v, (float, int)) and math.isfinite(v) for v in values):
        return None
    xs, ys = values[::2], values[1::2]
    return [min(xs), min(ys), max(xs), max(ys)]


def bounds_diagnostics(row):
    m = row["metadata"]
    width, height = m["coco_width"], m["coco_height"]
    if not all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in (width, height)):
        return [{"kind": "INVALID_CANVAS"}]
    boxes, cats, segs = row["bboxes"], row["category_id"], row["segmentation"]
    if len(boxes) != len(cats) or len(segs) != len(boxes):
        return [{"kind": "ARRAY_LENGTH_MISMATCH"}]
    result = []
    for i, (box, cat, seg) in enumerate(zip(boxes, cats, segs)):
        if len(box) != 4 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in box) or box[2] <= 0 or box[3] <= 0 or not 1 <= cat <= 11:
            result.append({"kind": "INVALID_BOX_OR_CATEGORY", "index": i})
            continue
        edges = overflow(box, width, height)
        if max(edges) <= 1e-6:
            continue
        x,y,w,h = box
        bounds = polygon_bounds(seg)
        result.append({"kind": "OUTSIDE_CANVAS", "index": i, "category": cat, "raw_xywh": box,
                       "canvas": [width,height], "overflow_ltrb_order_left_top_right_bottom": edges,
                       "polygon_bounds": bounds,
                       "polygon_xywh_max_delta": None if bounds is None else max(abs(a-b) for a,b in zip(bounds,[x,y,x+w,y+h])),
                       "polygon_xyxy_max_delta": None if bounds is None else max(abs(a-b) for a,b in zip(bounds,box))})
    return result


def normalize(text):
    return unicodedata.normalize("NFKC", text).strip()


def anchor_evidence(row, words, points):
    m = row["metadata"]
    canvas = m["coco_width"], m["coco_height"]
    word_index = {}
    for word in words:
        key = normalize(word[4])
        if key:
            word_index.setdefault(key, []).append(word[:4])
    cell_counts = Counter(normalize(c["text"]) for group in row["pdf_cells"] for c in group)
    matched = Counter()
    for box, cat, group in zip(row["bboxes"], row["category_id"], row["pdf_cells"]):
        region = candidate_box(box, canvas, points)
        for c in group:
            key = normalize(c["text"])
            hits = word_index.get(key, [])
            if not key or len(key) < 2 or cell_counts[key] != 1 or len(hits) != 1:
                continue
            x0,y0,x1,y1 = hits[0]
            x,y = (x0+x1)/2, (y0+y1)/2
            kind = "formula" if cat == 3 else "other"
            matched[kind+"_anchors"] += 1
            if region[0] <= x <= region[2] and region[1] <= y <= region[3]:
                matched[kind+"_contained"] += 1
    return dict(matched)


def pdf_audit(row):
    import pymupdf
    m = row["metadata"]
    raw = row["pdf"]
    out = {"page_hash": m["page_hash"], "document_category": m["doc_category"],
           "formula_regions": row["category_id"].count(3), "alignment": "NOT_VERIFIED"}
    pymupdf.TOOLS.mupdf_warnings(reset=True)
    try:
        require(isinstance(raw, bytes) and raw, "Missing PDF")
        out["pdf_sha256"] = hashlib.sha256(raw).hexdigest()
        with pymupdf.open(stream=raw, filetype="pdf") as doc:
            require(doc.is_pdf and not doc.needs_pass and len(doc) == 1, "Not readable single-page PDF")
            p = doc[0]
            out.update(points=[p.rect.width,p.rect.height], rotation=p.rotation,
                       crop_origin=[p.cropbox_position.x,p.cropbox_position.y],
                       metadata_points=[m["original_width"],m["original_height"]])
            words = p.get_text("words")
            out["word_count"] = len(words)
            require(words and p.rotation == 0 and max(map(abs,out["crop_origin"])) < 1e-6, "Unsupported geometry or no text")
            require(max(abs(a-b) for a,b in zip(out["points"],out["metadata_points"])) <= 1, "Metadata/PDF size mismatch")
            require(len(row["pdf_cells"]) == len(row["bboxes"]) == len(row["category_id"]), "PDF cell arrays differ")
            out["anchors"] = anchor_evidence(row, words, out["points"])
            out["status"] = "DIAGNOSTIC_ONLY"
    except (ValueError, KeyError, TypeError, RuntimeError) as exc:
        out.update(status="BLOCKED",reason=str(exc))
    finally:
        out["mupdf_warnings"] = pymupdf.TOOLS.mupdf_warnings(reset=True)
    return out


def run(root, plan):
    import pyarrow.parquet as pq
    root.mkdir(parents=True, exist_ok=False)
    source, policy = plan["source"], plan["selection"]
    specs = inventory(source)
    budget = [policy["range_scan_budget_bytes"]]
    scans = []
    minimum = policy["minimum_each"]
    for spec in specs:
        with RangeReader(resolve(source,spec),spec["bytes"],budget) as stream:
            scan = scan_rows(rows(pq.ParquetFile(stream),["metadata","category_id"]))
        scans.append({**spec,**scan})
        print(json.dumps({"metadata_scan":scans[-1]},sort_keys=True),flush=True)
        if min(scan["scientific_positive"],scan["scientific_negative"]) >= minimum:
            break
    chosen = choose(scans,minimum)
    require(len(chosen) <= policy["max_full_science_shards"], "Science shard limit")
    targets = list(dict.fromkeys([specs[0]["path"],*chosen]))
    report = {"revision":plan["revision"],"plan_sha256":hashlib.sha256(PLAN.read_bytes()).hexdigest(),
              "source":source,"upstream_train_inventory":specs,"metadata_scans":scans,"scan_complete":len(scans)==len(specs),
              "range_bytes_read":policy["range_scan_budget_bytes"]-budget[0],"science_shards":chosen,
              "shards":[],"samples":[],"adoption":"BLOCKED","alignment":"NOT_VERIFIED","rights":"PENDING",
              "detector_evaluation":"NOT_EVALUATED","holdout":"NOT_EVALUATED","default_changed":False}
    counts=Counter()
    seen=set()
    for path in targets:
        spec=next(s for s in specs if s["path"]==path)
        local=root/Path(path).name
        require(spec["bytes"] <= policy["max_shard_bytes"],"Shard size limit")
        size=download(resolve(source,spec),local,spec["sha256"],policy["max_shard_bytes"])
        require(size==spec["bytes"],"Full shard size mismatch")
        parquet=pq.ParquetFile(local)
        shard={"path":path,"sha256":spec["sha256"],"bytes_verified":size,"invalid_rows":[],"counts":{}}
        n=Counter()
        # Identify annotation conflicts before selecting any PDF.
        roles={}
        for row in rows(parquet,["metadata","category_id"]):
            m=row["metadata"]
            if m["doc_category"]=="scientific_articles":
                roles.setdefault(m["page_hash"],set()).add(3 in row["category_id"])
        for index,row in enumerate(rows(parquet,["metadata","category_id","bboxes","segmentation","pdf_cells","pdf"])):
            n["rows"]+=1
            m=row["metadata"]
            problems=bounds_diagnostics(row)
            if problems:
                n["invalid_rows"]+=1
                shard["invalid_rows"].append({"row":index,"page_hash":m["page_hash"],"issues":problems})
            role="positive" if 3 in row["category_id"] else "negative"
            is_science=m["doc_category"]=="scientific_articles"
            if is_science and not problems and len(roles.get(m["page_hash"],()))==1 and m["page_hash"] not in seen and counts[role]<minimum:
                record=pdf_audit(row)
                report["samples"].append({"shard":path,"row":index,"role":role,**record})
                seen.add(m["page_hash"])
                counts[role]+=1
            if path==specs[0]["path"] and index<40:
                report["samples"].append({"shard":path,"row":index,"role":"prior_shard_diagnostic",**pdf_audit(row)})
        shard["counts"]=dict(n)
        report["shards"].append(shard)
        local.unlink()
    report["science_sample_counts"]=dict(counts)
    report["blockers"]=["INDEPENDENT_ALIGNMENT_AND_RIGHTS_REVIEW_REQUIRED"]
    if min(counts["positive"],counts["negative"])<minimum:
        report["blockers"].append("INSUFFICIENT_VALID_SCIENTIFIC_SAMPLES")
    if any(s["invalid_rows"] for s in report["shards"]):
        report["blockers"].append("SOURCE_GEOMETRY_EXCEPTIONS")
    if any(s["status"]=="BLOCKED" for s in report["samples"]):
        report["blockers"].append("PDF_FEASIBILITY_EXCEPTIONS")
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("temporary_root",type=Path)
    p.add_argument("--output",required=True,type=Path)
    a=p.parse_args()
    report=run(a.temporary_root,json.loads(PLAN.read_text()))
    with a.output.open("x",encoding="utf-8") as f:
        json.dump(report,f,sort_keys=True,indent=2,allow_nan=False)
    print(json.dumps({"science_shards":report["science_shards"],"science_sample_counts":report["science_sample_counts"],
                      "range_bytes_read":report["range_bytes_read"],"shards":[{k:v for k,v in s.items() if k!="invalid_rows"} for s in report["shards"]],
                      "sample_status":dict(Counter(s["status"] for s in report["samples"])),"blockers":report["blockers"]},sort_keys=True))


if __name__=="__main__":
    main()
