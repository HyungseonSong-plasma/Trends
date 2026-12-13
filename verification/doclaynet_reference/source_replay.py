"""Reconcile the archived sample roster against immutable upstream rows."""
import hashlib
import json
from pathlib import Path
from verification.doclaynet_acquisition.runner import download
from verification.doclaynet_audit.runner import resolve, rows, require, bounds_diagnostics
from verification.doclaynet_alignment.runner import PLAN as SHARD_PLAN


def verify_sources(evidence,root):
    import pyarrow.parquet as pq
    plan=json.loads(SHARD_PLAN.read_text())
    root.mkdir(parents=True,exist_ok=False)
    wanted={}
    for sample in evidence["samples"]:
        key=(sample["shard"],sample["row"])
        require(key not in wanted,"Duplicate archived sample row")
        wanted[key]=sample
    facts={}
    for spec in plan["shards"]:
        path=spec["path"]
        local=root/Path(path).name
        size=download(resolve(plan["source"],spec),local,spec["sha256"],spec["bytes"])
        require(size==spec["bytes"],"Pinned shard byte count mismatch")
        for idx,row in enumerate(rows(pq.ParquetFile(local),["metadata","category_id","bboxes","segmentation","pdf_cells","pdf"])):
            key=(path,idx)
            if key not in wanted:
                continue
            m=row["metadata"]
            cats=row["category_id"]
            groups=row["pdf_cells"]
            require(len(cats)==len(groups)==len(row["bboxes"]),f"Source arrays differ: {key}")
            raw=row["pdf"]
            require(isinstance(raw,bytes) and bool(raw),f"Source PDF missing: {key}")
            facts[key]={"page_hash":m["page_hash"],"pdf_sha256":hashlib.sha256(raw).hexdigest(),
                        "category_ids":cats,"cell_counts":[len(g) for g in groups],
                        "document_category":m["doc_category"],"bounds_invalid":bool(bounds_diagnostics(row))}
        local.unlink()
    require(set(facts)==set(wanted),"Source sample roster mismatch")
    return facts
