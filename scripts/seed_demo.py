"""Run all public-data examples into a new local catalog, without fabricated timing."""

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quarry.catalog import EXAMPLES
from quarry.dataset import ROOT, prepare
from quarry.locking import WorkspaceLock
from quarry.manager import Manager
from quarry.store import Store


def seed(workspace, output=None):
    workspace = Path(workspace)
    if (workspace / "experiments.sqlite").exists():
        raise ValueError("Demo catalog already exists; choose a new directory")
    with WorkspaceLock(workspace):
        manifest = prepare(workspace)
        store = Store(workspace, manifest["source_sha256"])
        manager = Manager(workspace, store)
        reports = []
        try:
            for example in EXAMPLES[1:] + EXAMPLES[:1]:
                body = {key: value for key, value in example.items() if key != "id"}
                body.update(runs=5, request_key="demo-" + example["id"])
                job_id, _ = store.enqueue(body)
                deadline = time.monotonic() + 100
                while store.detail(job_id)["status"] in {"queued", "running"}:
                    if time.monotonic() > deadline:
                        raise TimeoutError("Demo run did not finish")
                    time.sleep(0.1)
                report = store.detail(job_id)
                if report["status"] != "completed" or any(
                    variant["error"]
                    for variant in report["result"]["variants"].values()
                ):
                    raise AssertionError(json.dumps(report, indent=2))
                reports.append({"example": example["id"], **report})
                print(example["id"] + ": " + report["status"], flush=True)
        finally:
            manager.close()
        if output:
            path = Path(output)
            path.parent.mkdir(parents=True, exist_ok=True)
            files = sorted(
                [
                    *ROOT.glob("quarry/*.py"),
                    ROOT / "run.py",
                    ROOT / "scripts/seed_demo.py",
                ]
            )
            hashes = {
                str(file.relative_to(ROOT)).replace("\\", "/"): hashlib.sha256(
                    file.read_bytes()
                ).hexdigest()
                for file in files
            }
            path.write_text(
                json.dumps(
                    {
                        "format": "quarry-experiments-v2",
                        "implementation_sha256": hashes,
                        "dataset": manifest,
                        "experiments": reports,
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
                newline="\n",
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=ROOT / ".runtime" / "demo")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    seed(args.workspace, args.output)
