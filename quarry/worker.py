"""Owned compute process. Loss of parent's stdin pipe aborts this worker."""

import argparse
import json
import os
import platform
import threading
from pathlib import Path

from .dataset import verify_prepared
from .execution import read_experiment, write_experiment
from . import execution
from .limits import DEFAULT_QUERY_SECONDS, query_budget


def parent_watch():
    while os.read(0, 1):
        pass
    # Parent process exited or explicitly released ownership. No catalog is open here.
    os._exit(77)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument(
        "--query-seconds", type=query_budget, default=DEFAULT_QUERY_SECONDS
    )
    args = parser.parse_args()
    # This owned process executes one job. The recorded measurement includes its
    # explicit budget; no environment override changes the browser's default.
    execution.QUERY_SECONDS = args.query_seconds
    threading.Thread(target=parent_watch, daemon=True).start()
    spec = json.loads(args.input.read_text(encoding="utf-8"))
    dataset = Path(spec["dataset"])
    manifest = verify_prepared(dataset)
    operation = (
        read_experiment if spec["request"]["kind"] == "read" else write_experiment
    )

    def phase(value):
        temporary = args.input.parent / "phase.tmp"
        temporary.write_text(json.dumps(value), encoding="utf-8")
        os.replace(temporary, args.input.parent / "phase.json")

    options = {"on_phase": phase} if spec["request"]["kind"] == "read" else {}
    result = operation(
        spec["request"],
        dataset,
        args.input.parent / "copies",
        spec["sequence"] - 1,
        **options,
    )
    result["source"] = {
        "sha256": manifest["source_sha256"],
        "canonical_sha256": manifest["canonical_sha256"],
        "rows": manifest["rows"],
    }
    result["host"] = {
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "logical_cpus": os.cpu_count(),
        "python": platform.python_version(),
    }
    target = args.input.parent / "result.json"
    temporary = target.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        json.dump(result, stream, ensure_ascii=False, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, target)


if __name__ == "__main__":
    main()
