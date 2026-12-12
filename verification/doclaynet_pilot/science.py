"""Scientific training shard acquisition; coordinate feasibility, never inference."""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess

import pyarrow.parquet as pq

from verification.doclaynet_pilot.runner import FOLDER, audit, sha_file, load, pin, need
from verification.doclaynet_discovery.scan import summarize

PLAN = FOLDER / "science_pilot_plan.json"
COLUMNS = ["metadata", "category_id"]
AUDIT_COLUMNS = ["image", "bboxes", "category_id", "segmentation", "area", "metadata", "pdf"]


def select(rows, category, positives, negatives):
    """Positive pass first; one page per source name, no repeated page hashes."""
    chosen, names, hashes = [], set(), set()
    for is_positive, limit in ((True, positives), (False, negatives)):
        count = 0
        for index, row in enumerate(rows):
            if count >= limit:
                break
            m = row["metadata"]
            name, page_hash = m.get("original_filename"), m.get("page_hash")
            if (m["doc_category"] != category or (3 in row["category_id"]) != is_positive
                    or not name or not page_hash or name in names or page_hash in hashes):
                continue
            chosen.append({"row_index": index, "original_filename": name,
                           "page_hash": page_hash, "formula_annotation_present": is_positive})
            names.add(name)
            hashes.add(page_hash)
            count += 1
    return chosen


def run(root):
    plan = load(PLAN)
    src, sel = plan["source"], plan["selection"]
    need(src["path"].startswith("data/train-") and src["class_id"] == 3, "Unexpected scope")
    root.mkdir(parents=True, exist_ok=False)
    path = root / "science.parquet"
    url = f"https://huggingface.co/datasets/{src['dataset']}/resolve/{src['commit']}/{src['path']}"
    subprocess.run(["curl", "--fail", "--location", "--retry", "2", "--connect-timeout", "30",
                    "--max-time", "360", "--max-filesize", str(src["bytes"]), url, "-o", str(path)],
                   check=True)
    need(path.stat().st_size == src["bytes"] and sha_file(path) == src["sha256"], "Shard hash drift")
    parquet = pq.ParquetFile(path)
    rows = [row for batch in parquet.iter_batches(batch_size=256, columns=COLUMNS)
            for row in batch.to_pylist()]
    need(len(rows) == parquet.metadata.num_rows, "Row count drift")
    counts = summarize(rows)
    discovery = next(x for x in plan["discovery"]["report"]["reports"] if x["path"] == src["path"])
    for key, value in counts.items():
        need(value == discovery[key], "Discovery metadata drift: " + key)
    selected = select(rows, sel["category"], sel["positive_documents"],
                      sel["no_formula_annotation_documents"])
    by_index = {s["row_index"]: s for s in selected}
    inspected = {}
    index = 0
    for batch in parquet.iter_batches(batch_size=8, columns=AUDIT_COLUMNS):
        for row in batch.to_pylist():
            if index in by_index:
                s = by_index[index]
                m = row["metadata"]
                need(m["original_filename"] == s["original_filename"] and
                     m["page_hash"] == s["page_hash"] and
                     (3 in row["category_id"]) == s["formula_annotation_present"], "Selection drift")
                result = audit(row, index)
                result["coordinate_feasible"] = result.pop("ready")
                result["benchmark_eligibility"] = "PENDING_OVERLAP_RIGHTS_ANNOTATION_REVIEW"
                inspected[index] = result
            index += 1
    need(index == len(rows) and set(inspected) == set(by_index), "Audit coverage drift")
    sample = [inspected[s["row_index"]] for s in selected]
    feasible = [s for s in sample if s["coordinate_feasible"]]
    return {
        "revision": plan["revision"], "plan_sha256": pin(PLAN), "source": src,
        "shard_verified": True, "discovery_reproduced": True, "metadata_counts": counts,
        "selection": selected, "sample_count": len(sample),
        "selected_formula_pages": sum(s["formula_annotation_present"] for s in selected),
        "selected_no_formula_annotation_pages": sum(not s["formula_annotation_present"] for s in selected),
        "coordinate_feasible_pages": len(feasible),
        "coordinate_feasible_formula_pages": sum(s["formula_annotations"] > 0 for s in feasible),
        "coordinate_feasible_formula_regions": sum(s["formula_annotations"] for s in feasible),
        "failure_reasons": dict(Counter(r for s in sample for r in s["reasons"])),
        "sample": sample, "corpus_overlap": "NOT_EVALUATED",
        "rights_review": "PENDING", "independent_annotation_review": "PENDING",
        "benchmark_eligibility": "NOT_EVALUATED", "detector_evaluation": "NOT_EVALUATED",
        "holdout_access": False, "test_inference": False, "machine_learning": "DEFERRED",
        "default_changed": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("temporary_root", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.temporary_root)
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(result, out, indent=2, sort_keys=True, allow_nan=False)
    print(json.dumps({k: v for k, v in result.items() if k != "sample"}, sort_keys=True))
    print(json.dumps({"sample_pins": [
        {k: s[k] for k in ("row_index", "pdf_sha256", "annotation_sha256", "image_sha256",
                           "coordinate_feasible", "formula_annotations", "reasons")}
        for s in result["sample"]]}, sort_keys=True))


if __name__ == "__main__":
    main()
