"""Prepare verified disk-backed SQLite and DuckDB copies of the pinned public data."""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quarry.dataset import prepare
from quarry.locking import WorkspaceLock

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", default=".runtime/workspace")
    args = parser.parse_args()
    with WorkspaceLock(args.workspace):
        print(json.dumps(prepare(args.workspace), indent=2))
