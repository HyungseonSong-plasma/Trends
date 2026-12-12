"""Replay frozen pilot evidence and prepare a blank, detector-independent review packet."""
import argparse
import json
from pathlib import Path
import pymupdf
import pyarrow.parquet as pq

from verification.doclaynet_pilot.science import run, FOLDER, load, need, pin

PLAN = FOLDER / "annotation_review_plan.json"
EVIDENCE = FOLDER / "science_ci_log_evidence.json"
PIN_FIELDS = ("row_index", "pdf_sha256", "annotation_sha256", "image_sha256",
              "coordinate_feasible", "formula_annotations", "reasons")


def packet(result, evidence):
    need(result["selection"] == evidence["summary"]["selection"], "Selection drift")
    pins = [{k: s[k] for k in PIN_FIELDS} for s in result["sample"]]
    need(pins == evidence["pins"], "Evidence replay mismatch")
    pages = []
    for s in result["sample"]:
        need(s["coordinate_feasible"], "Infeasible page")
        w, h = s["pdf_frame"]["width"], s["pdf_frame"]["height"]
        cw, ch = s["metadata"]["coco_width"], s["metadata"]["coco_height"]
        boxes = []
        for b in s["formula_boxes"]:
            x0, y0, x1, y1 = b["native_image_bbox"]
            boxes.append({"annotation_index": b["annotation_index"],
                          "native_image_bbox": [x0, y0, x1, y1],
                          "pdf_bbox_pt": [x0*w/cw, y0*h/ch, x1*w/cw, y1*h/ch],
                          "decision": "NOT_REVIEWED", "rationale": None})
        need(len(boxes) == s["formula_annotations"], "Annotation coverage mismatch")
        pages.append({"row_index": s["row_index"], "original_filename": s["metadata"]["original_filename"],
                      "pdf_sha256": s["pdf_sha256"], "annotation_sha256": s["annotation_sha256"],
                      "pdf_frame": s["pdf_frame"], "pass_a_display_regions_pdf_pt": None,
                      "pass_a_complete": False, "pass_b_formula_boxes": boxes,
                      "missing_display_regions_pdf_pt": None, "page_decision": "NOT_REVIEWED",
                      "reviewer_id": None, "independent_of_detector_and_gold_generation": None,
                      "review_notes": None})
    n = sum(len(p["pass_b_formula_boxes"]) for p in pages)
    need(len(pages) == 30 and n == 65, "Frozen review coverage drift")
    return {"revision": "REV-04E-05Z-R1D2-REVIEW", "plan_sha256": pin(PLAN),
            "source_evidence_sha256": pin(EVIDENCE), "replay": "PASS",
            "packet_coverage": "PASS", "pages": pages, "page_count": len(pages),
            "region_count": n, "reviewed_pages": 0, "reviewed_regions": 0,
            "independent_annotation_review": "NOT_EVALUATED",
            "benchmark_eligibility": "NOT_EVALUATED", "holdout_access": False,
            "detector_evaluation": "NOT_EVALUATED"}


def render_local(shard, report, target, phase):
    """Local only: generate unmarked or annotated images, never both automatically."""
    target.mkdir(parents=True, exist_ok=False)
    by_index = {p["row_index"]: p for p in report["pages"]}
    index = 0
    for batch in pq.ParquetFile(shard).iter_batches(batch_size=8, columns=["pdf"]):
        for row in batch.to_pylist():
            if index in by_index:
                info = by_index[index]
                import hashlib
                need(hashlib.sha256(row["pdf"]).hexdigest() == info["pdf_sha256"], "PDF replay drift")
                with pymupdf.open(stream=row["pdf"], filetype="pdf") as doc:
                    page = doc[0]
                    if phase == "overlay":
                        for b in info["pass_b_formula_boxes"]:
                            rect = pymupdf.Rect(*b["pdf_bbox_pt"])
                            page.draw_rect(rect, color=(1, 0, 0), width=0.7, overlay=True)
                            page.insert_text((rect.x0, max(8, rect.y0-2)), str(b["annotation_index"]),
                                             fontsize=7, color=(1, 0, 0), overlay=True)
                    page.get_pixmap(matrix=pymupdf.Matrix(2, 2), alpha=False).save(
                        target / f"row-{index:04d}.png")
            index += 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("temporary_root", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--local-render-dir", type=Path)
    parser.add_argument("--phase", choices=("blind", "overlay"))
    args = parser.parse_args()
    if bool(args.local_render_dir) != bool(args.phase):
        parser.error("Local render directory and phase must be supplied together")
    result = run(args.temporary_root)
    report = packet(result, load(EVIDENCE))
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(report, out, indent=2, sort_keys=True, allow_nan=False)
    if args.local_render_dir:
        render_local(args.temporary_root / "science.parquet", report, args.local_render_dir, args.phase)
    print(json.dumps({k:v for k,v in report.items() if k != "pages"}, sort_keys=True))


if __name__ == "__main__":
    main()
