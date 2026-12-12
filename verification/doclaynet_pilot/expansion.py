"""Full pinned science training shard: coordinate feasibility, not benchmark adoption."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import subprocess

import pyarrow.parquet as pq
from verification.doclaynet_pilot.science import FOLDER, PLAN as SCIENCE_PLAN, AUDIT_COLUMNS
from verification.doclaynet_pilot.runner import audit, load, need, pin, sha_file
from verification.doclaynet_discovery.scan import summarize

PLAN = FOLDER / "expansion_plan.json"
EVIDENCE = FOLDER / "science_ci_log_evidence.json"
IDENTITIES = FOLDER / "science_identity_preflight.json"
VISUAL = FOLDER / "annotation_review_pass_b_visual.json"
PIN_FIELDS = ("row_index", "pdf_sha256", "annotation_sha256", "image_sha256",
              "coordinate_feasible", "formula_annotations", "reasons")


def canonical_id(name):
    if not isinstance(name, str):
        return None
    match = re.fullmatch(r"(\d{4}\.\d{4,5})(?:v\d+)?(?:\.pdf)?", name, re.I)
    return match[1] if match else None


def duplicate_groups(records):
    """Mark all members, not just the later occurrence; preserve evidence."""
    marked = defaultdict(set)
    for field in ("page_hash", "pdf_sha256"):
        groups = defaultdict(list)
        for row in records:
            if row.get(field):
                groups[row[field]].append(row)
        for group in groups.values():
            if len(group) > 1:
                conflict = len({r.get("annotation_sha256") for r in group}) > 1
                for row in group:
                    marked[row["row_index"]].add("DUPLICATE_" + field.upper())
                    if conflict:
                        marked[row["row_index"]].add("DUPLICATE_ANNOTATION_CONFLICT")
    return marked


def verify_grouping_examples(plan, visual):
    for case in plan["evaluation_policy"]["grouping_regressions"]:
        row = next(r for r in visual["pages"] if r["row_index"] == case["row_index"])
        need(row["source_count"] == case["source_regions"], "Source region count drift")
        need(row["visual_count"] == case["visual_groups"], "Visual grouping count drift")
        source = [i for m in row["mapping"] for i in m["source_indices"]]
        groups = [g for m in row["mapping"] for g in m["visual_labels"]]
        need(len(set(source)) == len(source) == case["source_regions"], "Source mapping drift")
        need(len(set(groups)) == len(groups) == case["visual_groups"], "Visual mapping drift")
        need((len(source) < len(groups)) == (case["relation"] == "SOURCE_MERGE"),
             "Grouping direction drift")


def run(root):
    plan, science, evidence = load(PLAN), load(SCIENCE_PLAN), load(EVIDENCE)
    identities = load(IDENTITIES)
    known = {i for s in identities["sources"] for i in s["arxiv_ids"]}
    need(len(known) == 13, "Known manifest scope drift")
    verify_grouping_examples(plan, load(VISUAL))
    src = science["source"]
    need(src["path"] == "data/train-00024-of-00072.parquet" and src["class_id"] == 3,
         "Unexpected source scope")
    root.mkdir(parents=True, exist_ok=False)
    path = root / "science.parquet"
    url = f"https://huggingface.co/datasets/{src['dataset']}/resolve/{src['commit']}/{src['path']}"
    subprocess.run(["curl", "--fail", "--location", "--retry", "2", "--connect-timeout", "30",
                    "--max-time", "360", "--max-filesize", str(src["bytes"]), url, "-o", str(path)],
                   check=True)
    need(path.stat().st_size == src["bytes"] and sha_file(path) == src["sha256"], "Shard hash drift")
    parquet = pq.ParquetFile(path)
    metadata = [row for batch in parquet.iter_batches(batch_size=256, columns=["metadata", "category_id"])
                for row in batch.to_pylist()]
    counts = summarize(metadata)
    need(counts == evidence["summary"]["metadata_counts"], "Discovery metadata drift")
    need(len(metadata) == parquet.metadata.num_rows == 964, "Row count drift")
    pilot = {r["row_index"]: r for r in evidence["pins"]}
    records = []
    for batch in parquet.iter_batches(batch_size=8, columns=AUDIT_COLUMNS):
        for row in batch.to_pylist():
            index = len(records)
            m = row["metadata"]
            need(m == metadata[index]["metadata"] and row["category_id"] == metadata[index]["category_id"],
                 "Metadata order drift")
            result = audit(row, index)
            result["coordinate_feasible"] = result.pop("ready")
            if index in pilot:
                need({k: result[k] for k in PIN_FIELDS} == pilot[index], "Pilot evidence drift")
            record = {k: result[k] for k in PIN_FIELDS}
            name = m.get("original_filename")
            identity = canonical_id(name)
            record.update({"original_filename": name, "arxiv_id": identity, "page_hash": m.get("page_hash"),
                           "known_manifest_overlap": identity in known if identity else None,
                           "pdf_frame": result.get("pdf_frame"),
                           "native_chars": result.get("native_chars"),
                           "raster_alignment": result.get("raster_alignment"),
                           "box_modes": result["box_modes"],
                           "formula_boxes": []})
            if result["coordinate_feasible"]:
                w, h = result["pdf_frame"]["width"], result["pdf_frame"]["height"]
                cw, ch = m["coco_width"], m["coco_height"]
                for box in result["formula_boxes"]:
                    x0, y0, x1, y1 = box["native_image_bbox"]
                    record["formula_boxes"].append({**box, "pdf_bbox_pt":
                        [x0*w/cw, y0*h/ch, x1*w/cw, y1*h/ch]})
            records.append(record)
    need(len(records) == len(metadata) and set(pilot) <= {r["row_index"] for r in records},
         "Audit coverage drift")
    duplicates = duplicate_groups(records)
    for row in records:
        reasons = set(row["reasons"]) | duplicates[row["row_index"]]
        if not row["page_hash"]:
            reasons.add("PAGE_HASH_MISSING")
        if not row["arxiv_id"]:
            reasons.add("UNRESOLVED_SOURCE_ID")
        if row["known_manifest_overlap"]:
            reasons.add("KNOWN_MANIFEST_OVERLAP")
        row["pool_exclusion_reasons"] = sorted(reasons)
        row["provisional_coordinate_pool"] = row["coordinate_feasible"] and not reasons
    def totals(rows):
        return {"pages": len(rows),
                "formula_pages": sum(r["formula_annotations"] > 0 for r in rows),
                "no_formula_annotation_pages": sum(r["formula_annotations"] == 0 for r in rows),
                "source_formula_regions": sum(r["formula_annotations"] for r in rows),
                "distinct_source_names": len({r["original_filename"] for r in rows if r["original_filename"]}),
                "distinct_arxiv_ids": len({r["arxiv_id"] for r in rows if r["arxiv_id"]})}
    feasible = [r for r in records if r["coordinate_feasible"]]
    pool = [r for r in records if r["provisional_coordinate_pool"]]
    return {"revision": plan["revision"], "plan_sha256": pin(PLAN), "source": src,
            "shard_verified": True, "discovery_reproduced": True, "pilot_replay": "PASS",
            "grouping_regression": "PASS", "all_rows": totals(records),
            "coordinate_feasible": totals(feasible), "provisional_pool": totals(pool),
            "coordinate_failure_reasons": dict(Counter(x for r in records for x in r["reasons"])),
            "pool_exclusion_reasons": dict(Counter(x for r in records for x in r["pool_exclusion_reasons"])),
            "known_corpus_documents": len(known), "complete_corpus_overlap": "UNKNOWN",
            "rights_review": "PENDING", "independent_annotation_review": "PENDING",
            "benchmark_eligibility": "NOT_EVALUATED", "detector_evaluation": "NOT_EVALUATED",
            "equation_group_evaluation": "NOT_EVALUATED", "expression_evaluation": "NOT_EVALUATED",
            "holdout_access": False, "machine_learning": "DEFERRED", "records": records}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("temporary_root", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = run(args.temporary_root)
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(report, out, indent=2, sort_keys=True, allow_nan=False)
    print(json.dumps({k:v for k,v in report.items() if k != "records"}, sort_keys=True))


if __name__ == "__main__":
    main()
