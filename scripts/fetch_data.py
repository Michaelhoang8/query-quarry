"""Pin one public City of Calgary response; normal execution uses the retained copy.

Only permit characteristics are selected. Applicant names, addresses and coordinates
are deliberately absent from this query and therefore from the retained bytes.
"""

import csv
import gzip
import hashlib
import io
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
FIELDS = [
    "permitnum",
    "statuscurrent",
    "applieddate",
    "issueddate",
    "completeddate",
    "permittype",
    "permitclassgroup",
    "workclassgroup",
    "communitycode",
    "communityname",
    "housingunits",
    "estprojectcost",
    "totalsqft",
]
WHERE = "applieddate >= '2000-01-01T00:00:00' AND applieddate < '2026-01-01T00:00:00'"
QUERY = {
    "$select": ",".join(FIELDS),
    "$where": WHERE,
    "$order": "permitnum",
    "$limit": "600000",
}
URL = "https://data.calgary.ca/resource/c2es-76ed.csv?" + urlencode(QUERY)


def main():
    destination = ROOT / "data/calgary-permits.csv.gz"
    if destination.exists():
        raise SystemExit(
            "Pinned data already exists. Do not silently replace an experiment's source."
        )
    request = urllib.request.Request(
        URL, headers={"User-Agent": "Query-Quarry-public-data-snapshot/2.0"}
    )
    with urllib.request.urlopen(request, timeout=90) as response:
        raw = response.read(160_000_001)
        if len(raw) > 160_000_000:
            raise ValueError(
                "Public response exceeded the documented 160 MB source bound"
            )
        headers = {
            key: response.headers.get(key)
            for key in ["Content-Type", "ETag", "Last-Modified"]
        }
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if reader.fieldnames != FIELDS:
        raise ValueError(f"Source schema changed: {reader.fieldnames}")
    count = 0
    previous = None
    for row in reader:
        if not row["permitnum"] or (
            previous is not None and row["permitnum"] <= previous
        ):
            raise ValueError("Permit identifiers must be unique and strictly ordered")
        previous = row["permitnum"]
        count += 1
    if not 400_000 <= count < 600_000:
        raise ValueError(f"Unexpected or possibly capped row count: {count}")
    compressed = gzip.compress(raw, compresslevel=9, mtime=0)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(compressed)
    manifest = {
        "dataset": "City of Calgary Building Permits",
        "dataset_id": "c2es-76ed",
        "source_page": "https://data.calgary.ca/Business-and-Economic-Activity/Building-Permits/c2es-76ed",
        "source_url": URL,
        "query": QUERY,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat(),
        "headers": headers,
        "rows": count,
        "columns": FIELDS,
        "raw_bytes": len(raw),
        "raw_sha256": hashlib.sha256(raw).hexdigest(),
        "gzip_bytes": len(compressed),
        "gzip_sha256": hashlib.sha256(compressed).hexdigest(),
        "scope": "One projected response, all returned permits applied from 2000 through 2025; statuses are as published at retrieval, not historical status snapshots.",
        "license": "Open Government Licence – City of Calgary, version 2.1",
        "license_url": "https://data.calgary.ca/stories/s/Open-Calgary-Terms-of-Use/u45n-7awa",
        "attribution": "Contains information licensed under the Open Government Licence – City of Calgary.",
        "endorsement": "The City of Calgary does not endorse this independent project.",
    }
    (destination.parent / "source.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                key: manifest[key]
                for key in ["rows", "raw_bytes", "gzip_bytes", "raw_sha256"]
            }
        )
    )


if __name__ == "__main__":
    main()
