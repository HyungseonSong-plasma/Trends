"""Official arXiv metadata-only rights preflight. Never grant rights automatically."""
import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1] / "rev04e05z_r1d2"
BASE = "af5b2e12c07d699e5d45366fd76aa73d4db4c5b7"
PLAN = ROOT / "rights_preflight_plan.json"
IDENTITIES = ROOT / "science_identity_preflight.json"


def local(tag):
    return tag.rsplit("}", 1)[-1]


def classify(uri):
    if not uri:
        return "UNKNOWN"
    if re.fullmatch(r"https?://creativecommons.org/(?:licenses/(?:by|by-sa|by-nc|by-nc-sa|by-nd|by-nc-nd)/[0-9.]+|publicdomain/zero/1.0)/?(?:legalcode)?/?", uri):
        return "EXPLICIT_CC_METADATA"
    if re.fullmatch(r"https?://arxiv.org/licenses/nonexclusive-distrib/1.0/(?:license.html)?", uri):
        return "ARXIV_DISTRIBUTION_ONLY"
    return "UNKNOWN"


def parse(raw, identity):
    root = ET.fromstring(raw)
    errors = [e.get("code") for e in root.iter() if local(e.tag) == "error"]
    if errors:
        raise ValueError("OAI error: " + str(errors))
    metadata = [e for e in root.iter() if local(e.tag) == "arXivRaw"]
    if len(metadata) != 1:
        raise ValueError("Unexpected metadata count")
    node = metadata[0]
    fields = {local(e.tag): (e.text or "").strip() for e in node}
    if fields.get("id") != identity:
        raise ValueError("Identity mismatch")
    licenses = sorted({(e.text or "").strip() for e in node.iter()
                       if local(e.tag) == "license" and (e.text or "").strip()})
    uri = licenses[0] if len(licenses) == 1 else None
    return {"license_uris": licenses, "license_metadata_status": classify(uri),
            "versions": [{"version": e.get("version"), "dates": [
                (d.text or "").strip() for d in e if local(d.tag) == "date"]}
                for e in node.iter() if local(e.tag) == "version"],
            "metadata_sha256": hashlib.sha256(raw).hexdigest(),
            "source_pdf_version": "UNKNOWN", "rights_decision": "PENDING"}


def inventory():
    paths = subprocess.check_output(["git", "ls-tree", "-r", "--name-only", BASE],
                                    text=True).splitlines()
    candidates = [p for p in paths if re.search(r"(manifest|corpus)", Path(p).name, re.I)]
    return {"baseline": BASE, "candidate_paths": candidates,
            "scope": "File names only; no holdout content read",
            "complete_corpus_overlap": "UNKNOWN"}


def run():
    plan = json.loads(PLAN.read_text())
    identities = json.loads(IDENTITIES.read_text())
    ids = sorted({x["arxiv_id"] for x in identities["selected"]})
    if len(ids) != 30 or not all(re.fullmatch(r"\d{4}\.\d{4,5}", i) for i in ids):
        raise ValueError("Pilot source identities drift")
    report = []
    stop = None
    for identity in ids:
        item = {"arxiv_id": identity, "source_pdf_version": "UNKNOWN", "rights_decision": "PENDING"}
        if stop:
            item.update({"status": "NOT_QUERIED", "reason": stop})
        else:
            query = urlencode({"verb": "GetRecord", "identifier": "oai:arXiv.org:" + identity,
                               "metadataPrefix": plan["metadata_prefix"]})
            url = plan["endpoint"] + "?" + query
            item["metadata_url"] = url
            try:
                with urlopen(Request(url, headers={"User-Agent": "Trends-R1D2 metadata preflight"}),
                             timeout=20) as response:
                    raw = response.read(2_000_000)
                item.update(parse(raw, identity))
                item["status"] = "READ"
            except HTTPError as exc:
                item.update({"status": "BLOCKED", "reason": "HTTP_" + str(exc.code)})
                if exc.code in (429, 503, 403):
                    stop = item["reason"]
            except Exception as exc:
                item.update({"status": "BLOCKED", "reason": type(exc).__name__ + ": " + str(exc)[:200]})
                if isinstance(exc, OSError):
                    stop = "NETWORK_FAILURE"
            time.sleep(3.5)
        report.append(item)
        print(json.dumps(item, sort_keys=True), flush=True)
    return {"revision": plan["revision"], "retrieved_at": datetime.now(timezone.utc).isoformat(),
            "records": report, "status_counts": dict(Counter(x["status"] for x in report)),
            "license_counts": dict(Counter(x.get("license_metadata_status", "UNKNOWN") for x in report)),
            "corpus_inventory": inventory(), "rights_review": "PENDING",
            "benchmark_eligibility": "NOT_EVALUATED", "detector_evaluation": "NOT_EVALUATED",
            "holdout_access": False}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    result = run()
    with a.output.open("x", encoding="utf-8") as out:
        json.dump(result, out, indent=2, sort_keys=True)
    print(json.dumps({k:v for k,v in result.items() if k != "records"}, sort_keys=True))


if __name__ == "__main__":
    main()
