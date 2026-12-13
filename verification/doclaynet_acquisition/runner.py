"""Audit a frozen, training-only DocLayNet shard without detector inference."""
import argparse
import hashlib
import json
import math
from collections import Counter
from pathlib import Path
from urllib.request import Request, urlopen

PLAN = Path(__file__).resolve().parents[1] / "rev04e05z_r1d2/acquisition_plan.json"


def need(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def download(url, destination, expected_sha, max_bytes):
    h = hashlib.sha256()
    count = 0
    with urlopen(Request(url, headers={"User-Agent": "Trends-benchmark/1.0"}), timeout=90) as response, destination.open("xb") as out:
        while True:
            block = response.read(1024 * 1024)
            if not block:
                break
            count += len(block)
            need(count <= max_bytes, "Shard exceeds frozen byte limit")
            h.update(block)
            out.write(block)
    need(h.hexdigest() == expected_sha, "Shard SHA256 mismatch")
    return count


def validate_boxes(row):
    m = row["metadata"]
    w, h = m["coco_width"], m["coco_height"]
    need(all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0 for v in (w, h)), "Invalid canvas")
    boxes, labels = row["bboxes"], row["category_id"]
    need(len(boxes) == len(labels), "Annotation arrays differ")
    need(isinstance(m["page_hash"], str) and bool(m["page_hash"]), "Missing page identity")
    for box, label in zip(boxes, labels):
        need(type(label) is int and 1 <= label <= 11, "Unknown category")
        need(len(box) == 4 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in box), "Invalid bbox")
        x, y, bw, bh = box
        need(x >= 0 and y >= 0 and bw > 0 and bh > 0 and x + bw <= w + 1e-6 and y + bh <= h + 1e-6, "BBox outside canvas")
    return w, h


def candidate_box(box, canvas, points):
    x, y, w, h = box
    sx, sy = points[0] / canvas[0], points[1] / canvas[1]
    return [x * sx, y * sy, (x + w) * sx, (y + h) * sy]


def select_rows(rows, limit):
    counts = Counter()
    selected = {}
    seen = {}
    invalid = []
    classes = Counter()
    categories = Counter()
    for index, row in enumerate(rows):
        counts["rows"] += 1
        try:
            validate_boxes(row)
            m = row["metadata"]
            key = m["page_hash"]
            categories[m["doc_category"]] += 1
            classes.update(row["category_id"])
            role = "formula_positive" if 3 in row["category_id"] else "formula_negative"
            counts[role + "_rows"] += 1
            if key in seen:
                counts["duplicate_page_rows"] += 1
                if seen[key] != role:
                    counts["duplicate_annotation_role_conflicts"] += 1
                continue
            seen[key] = role
            if counts[role + "_selected"] < limit:
                selected[index] = role
                counts[role + "_selected"] += 1
        except (ValueError, TypeError, KeyError) as exc:
            counts["invalid_rows"] += 1
            if len(invalid) < 100:
                invalid.append({"row": index, "error": str(exc)})
    return selected, {"counts": dict(counts), "class_counts": dict(classes), "document_categories": dict(categories), "invalid_examples": invalid}


def inspect_pdf(row, role, index):
    import pymupdf
    m = row["metadata"]
    raw = row["pdf"]
    record = {"row": index, "page_hash": m["page_hash"], "document": m["original_filename"], "page_no": m["page_no"], "role": role,
              "coordinate_alignment": "NOT_VERIFIED", "formula_bbox_count": row["category_id"].count(3)}
    try:
        need(isinstance(raw, bytes) and bool(raw), "Missing binary PDF")
        record["pdf_sha256"] = digest(raw)
        with pymupdf.open(stream=raw, filetype="pdf") as doc:
            need(doc.is_pdf and not doc.needs_pass and len(doc) == 1, "Expected readable single-page PDF")
            page = doc[0]
            record["page_points"] = [page.rect.width, page.rect.height]
            record["rotation"] = page.rotation
            need(page.rotation == 0, "Rotated PDF requires independent transform")
            need(abs(page.cropbox_position.x) < 1e-6 and abs(page.cropbox_position.y) < 1e-6, "Nonzero crop origin")
            need(abs(page.rect.width - m["original_width"]) <= 1 and abs(page.rect.height - m["original_height"]) <= 1, "Metadata/PDF size mismatch")
            chars = sum(len(s["chars"]) for b in page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES)["blocks"] for l in b.get("lines", []) for s in l["spans"])
            record["native_chars"] = chars
            need(chars > 0, "No native text layer")
            canvas = validate_boxes(row)
            record["candidate_formula_boxes_pt"] = [candidate_box(b, canvas, record["page_points"]) for b, c in zip(row["bboxes"], row["category_id"]) if c == 3]
            record["status"] = "CANDIDATE_TRANSFORM_ONLY"
    except (ValueError, TypeError, KeyError, RuntimeError) as exc:
        record.update(status="BLOCKED", reason=str(exc))
    return record


def run(root, plan):
    import pyarrow.parquet as pq
    source = plan["source"]
    spec, = source["shards"]
    need(spec["split"] == "train" and spec["path"].startswith("data/train-"), "Non-training acquisition forbidden")
    root.mkdir(parents=True, exist_ok=False)
    path = root / Path(spec["path"]).name
    url = f'https://huggingface.co/datasets/{source["dataset"]}/resolve/{source["revision"]}/{spec["path"]}'
    size = download(url, path, spec["sha256"], spec["max_bytes"])
    parquet = pq.ParquetFile(path)
    columns = ["metadata", "bboxes", "category_id"]
    def rows(fields):
        for batch in parquet.iter_batches(batch_size=16, columns=fields):
            yield from batch.to_pylist()
    selected, inventory = select_rows(rows(columns), plan["selection"]["max_each"])
    samples = []
    if selected:
        offset = 0
        for group in range(parquet.num_row_groups):
            count = parquet.metadata.row_group(group).num_rows
            local = [i for i in selected if offset <= i < offset + count]
            if local:
                for batch in parquet.iter_batches(batch_size=16, row_groups=[group], columns=columns + ["pdf"]):
                    for j, row in enumerate(batch.to_pylist()):
                        index = offset + j
                        if index in selected:
                            samples.append(inspect_pdf(row, selected[index], index))
                    offset += batch.num_rows
            else:
                offset += count
    need(len(samples) == len(selected), "Sample replay mismatch")
    blockers = []
    if inventory["counts"].get("invalid_rows", 0):
        blockers.append("ANNOTATION_SCHEMA_OR_BOUNDS_FAILURE")
    if not inventory["counts"].get("formula_positive_selected", 0):
        blockers.append("NO_FORMULA_POSITIVE_SAMPLE_IN_PINNED_SHARD")
    if not inventory["counts"].get("formula_negative_selected", 0):
        blockers.append("NO_FORMULA_NEGATIVE_SAMPLE_IN_PINNED_SHARD")
    if any(s["status"] == "BLOCKED" for s in samples):
        blockers.append("PDF_OR_GEOMETRY_FEASIBILITY_FAILURE")
    return {"revision": plan["revision"], "plan_sha256": digest(PLAN.read_bytes()), "source": source, "bytes_verified": size,
            "byte_acquisition": "PASS", "inventory": inventory, "samples": samples, "blockers": blockers,
            "coordinate_alignment": "NOT_VERIFIED", "adoption": "BLOCKED", "rights_review": "PENDING",
            "detector_evaluation": "NOT_EVALUATED", "final_holdout": "NOT_EVALUATED", "default_changed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("temporary_root", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = run(args.temporary_root, json.loads(PLAN.read_text()))
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, sort_keys=True, allow_nan=False)
    print(json.dumps({k: v for k, v in report.items() if k != "samples"}, sort_keys=True))


if __name__ == "__main__":
    main()
