"""Training-shard metadata discovery only; no image, PDF or detector access.

Prospective probe order is fixed before remote inspection. Counts are discovery
evidence, not byte verification or benchmark eligibility.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
from urllib.request import urlopen
import fsspec
import pyarrow.parquet as pq

DATASET = "docling-project/DocLayNet-v1.2"
REVISION = "6dace8e750c2f2dcd734dcf5936cc6ee1f890128"
PROBES = (12, 24, 36, 48, 60, 71)
CATEGORY = "scientific_articles"
FORMULA = 3

def path_for(index):
    if index not in PROBES:
        raise ValueError("Not a prospective training probe")
    return f"data/train-{index:05d}-of-00072.parquet"

def summarize(rows):
    categories, positive = Counter(), Counter()
    documents, positive_documents = set(), set()
    missing = 0
    for row in rows:
        m = row["metadata"]
        cat = m["doc_category"]
        has_formula = FORMULA in row["category_id"]
        categories[cat] += 1
        if has_formula:
            positive[cat] += 1
        if cat == CATEGORY:
            name = m.get("original_filename")
            if name:
                documents.add(name)
                if has_formula:
                    positive_documents.add(name)
            else:
                missing += 1
    return {"categories": dict(categories), "formula_pages_by_category": dict(positive),
            "scientific_document_names": len(documents),
            "scientific_formula_document_names": len(positive_documents),
            "scientific_missing_source_name": missing}

def probe(index, entries):
    path = path_for(index)
    entry = entries.get(path, {})
    lfs = entry.get("lfs") or {}
    url = f"https://huggingface.co/datasets/{DATASET}/resolve/{REVISION}/{path}"
    # HTTP range reads of parquet footer plus projected columns only.
    # If the server cannot support seekable range reads, fail rather than
    # falling back to downloading the entire shard.
    with fsspec.open(url, "rb", block_size=256*1024, cache_type="readahead") as stream:
        if not stream.seekable():
            raise RuntimeError("Remote file is not seekable")
        parquet = pq.ParquetFile(stream)
        rows = (row for batch in parquet.iter_batches(batch_size=256,
                columns=["metadata", "category_id"]) for row in batch.to_pylist())
        result = summarize(rows)
        if sum(result["categories"].values()) != parquet.metadata.num_rows:
            raise ValueError("Row-count mismatch")
    return {"index": index, "path": path, "upstream_sha256": lfs.get("oid"),
            "upstream_bytes": lfs.get("size", entry.get("size")),
            "metadata_status": "READ", **result, "full_bytes_verified": False}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    api = f"https://huggingface.co/api/datasets/{DATASET}/tree/{REVISION}/data"
    try:
        with urlopen(api, timeout=30) as response:
            entries = {x["path"]: x for x in json.load(response)}
        listing_status = "READ"
    except Exception as exc:
        entries = {}
        listing_status = type(exc).__name__
    reports = []
    for index in PROBES:
        try:
            item = probe(index, entries)
        except Exception as exc:
            item = {"index": index, "path": path_for(index), "metadata_status": "BLOCKED",
                    "error_type": type(exc).__name__, "error": str(exc)[:400]}
        reports.append(item)
        print(json.dumps(item, sort_keys=True), flush=True)
    candidates = [x["index"] for x in reports
                  if x.get("formula_pages_by_category", {}).get(CATEGORY, 0) > 0]
    result = {"dataset": DATASET, "revision": REVISION, "listing_status": listing_status,
              "scope": "OFFICIAL_TRAIN_METADATA_ONLY", "probe_order": PROBES,
              "reports": reports, "candidate_indices": candidates,
              "selected_for_acquisition": None, "full_bytes_verified": False,
              "detector_evaluation": "NOT_EVALUATED", "holdout_access": False,
              "benchmark_eligibility": "NOT_EVALUATED"}
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(result, out, indent=2, sort_keys=True, allow_nan=False)
    print(json.dumps(result, sort_keys=True))

if __name__ == "__main__":
    main()
