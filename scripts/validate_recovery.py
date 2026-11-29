"""Kill an owned live server during an actual query, then verify catalog recovery."""

import argparse
import concurrent.futures
import ctypes
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from quarry.catalog import EXAMPLES  # noqa: E402
from quarry.dataset import verify_prepared  # noqa: E402
from quarry.store import Store  # noqa: E402


def until(operation, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = operation()
        if value:
            return value
        time.sleep(0.02)
    raise TimeoutError("Expected bounded recovery state did not appear")


def alive(pid):
    if os.name == "nt":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel.GetExitCodeProcess.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_ulong),
        ]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        try:
            if not kernel.GetExitCodeProcess(handle, ctypes.byref(code)):
                raise OSError("Could not inspect owned worker process")
            return code.value == 259
        finally:
            kernel.CloseHandle(handle)
    # Orphaned children can briefly be zombies while awaiting their init reaper.
    status = Path(f"/proc/{pid}/stat")
    if status.exists() and status.read_text().split(")", 1)[1].strip().startswith("Z"):
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


class Server:
    def __init__(self, workspace, suffix):
        self.path = workspace / ("server-" + suffix + ".log")
        self.log = self.path.open("wb")
        self.process = subprocess.Popen(
            [sys.executable, "run.py", "--workspace", str(workspace), "--port", "0"],
            cwd=ROOT,
            stdout=self.log,
            stderr=subprocess.STDOUT,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )

        def ready():
            if self.process.poll() is not None:
                raise RuntimeError(self.path.read_text(errors="replace"))
            match = re.search(
                r"Query Quarry: http://127\.0\.0\.1:(\d+)",
                self.path.read_text(errors="replace"),
            )
            return int(match[1]) if match else None

        self.port = until(ready)
        self.workspace_id = self.call("GET", "/api/workspace")[1]["workspace_id"]

    def call(self, method, path, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=8)
        headers = {"Content-Type": "application/json"}
        if hasattr(self, "workspace_id"):
            headers["X-Quarry-Workspace"] = self.workspace_id
        try:
            connection.request(
                method, path, None if body is None else json.dumps(body), headers
            )
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def close(self):
        if self.process.poll() is None:
            self.process.kill()
            self.process.wait(timeout=10)
        self.log.close()


def run(dataset):
    manifest = verify_prepared(dataset)
    with tempfile.TemporaryDirectory(prefix="quarry-recovery-") as temporary:
        workspace = Path(temporary)
        shutil.copytree(dataset, workspace / "dataset")
        first = second = None
        try:
            first = Server(workspace, "first")
            heavy = {
                "kind": "read",
                "name": "Controlled process-kill query",
                "request_key": "crash-drill",
                "runs": 7,
                "indexes": [],
                "parameters": {},
                "sql": "SELECT SUM(a.cost_cents*b.cost_cents) AS total FROM permits a CROSS JOIN permits b CROSS JOIN permits c",
            }
            status, receipt = first.call("POST", "/api/experiments", heavy)
            assert status == 202
            job_id = receipt["id"]
            directory = workspace / "workers" / job_id
            phase = until(
                lambda: json.loads((directory / "phase.json").read_text())
                if (directory / "phase.json").exists()
                else None
            )
            child = json.loads((directory / "process.json").read_text())["pid"]
            assert phase["phase"] == "query" and alive(child)
            first.close()
            orphan_started = time.monotonic()
            until(lambda: not alive(child), timeout=10)
            orphan_exit_ms = (time.monotonic() - orphan_started) * 1000
            store = Store(workspace, manifest["source_sha256"])
            before = store.detail(job_id)
            assert before["status"] == "running" and before["result"] is None
            second = Server(workspace, "second")
            after = second.call("GET", "/api/experiments/" + job_id)[1]
            assert after["status"] == "interrupted" and after["result"] is None
            code, replay = second.call("POST", "/api/experiments", heavy)
            assert code == 200 and replay == {"id": job_id, "replayed": True}
            # A different explicit request runs successfully after recovery.
            sample = {key: value for key, value in EXAMPLES[0].items() if key != "id"}
            sample.update(runs=3, request_key="concurrent-after-recovery")
            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
                receipts = list(
                    pool.map(
                        lambda _: second.call("POST", "/api/experiments", sample),
                        range(12),
                    )
                )
            assert sorted(code for code, _ in receipts) == [200] * 11 + [202]
            ids = {body["id"] for _, body in receipts}
            assert len(ids) == 1
            next_id = ids.pop()

            def finished():
                value = second.call("GET", "/api/experiments/" + next_id)[1]
                return value if value["status"] not in {"running", "queued"} else None

            completed = until(finished)
            assert completed["status"] == "completed"
            assert all(
                value["verdict"] == "equal"
                for value in completed["result"]["comparisons"].values()
            )
            # Cancellation also fences publication while a real query is executing.
            cancel_request = {**heavy, "request_key": "cancel-drill"}
            cancel_id = second.call("POST", "/api/experiments", cancel_request)[1]["id"]
            cancel_dir = workspace / "workers" / cancel_id
            until(lambda: (cancel_dir / "phase.json").exists())
            cancel_child = json.loads((cancel_dir / "process.json").read_text())["pid"]
            code, cancelled = second.call(
                "POST", "/api/experiments/" + cancel_id + "/cancel", {}
            )
            assert code == 200 and cancelled["status"] == "cancelled"
            until(lambda: not alive(cancel_child))
            cancelled = second.call("GET", "/api/experiments/" + cancel_id)[1]
            assert cancelled["status"] == "cancelled" and cancelled["result"] is None
            for name, expected in manifest["files_sha256"].items():
                assert (
                    hashlib.sha256(
                        (workspace / "dataset" / name).read_bytes()
                    ).hexdigest()
                    == expected
                )
            return {
                "format": "quarry-recovery-v1",
                "passed": True,
                "source_sha256": manifest["source_sha256"],
                "kill_phase": phase,
                "pre_restart_status": before["status"],
                "post_restart_status": after["status"],
                "parent_death_worker_exit_observed_ms": orphan_exit_ms,
                "interrupted_request_replayed_without_new_job": True,
                "concurrent_requests": 12,
                "created_experiments": 1,
                "idempotent_replays": 11,
                "subsequent_query_equal_across_engines": True,
                "running_cancel_fenced_result": True,
                "source_database_hashes_unchanged": True,
                "scope": "Actual local process termination during the query phase. Parent stdin EOF stops its owned worker. This is not power-loss, filesystem corruption or hardware fsync testing.",
            }
        finally:
            if first:
                first.close()
            if second:
                second.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=ROOT / ".runtime/demo/dataset")
    parser.add_argument(
        "--output", type=Path, default=ROOT / "docs/validation/recovery.json"
    )
    args = parser.parse_args()
    result = run(args.dataset)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
