"""One compute child at a time; bounded queue, owned handles and fenced publication."""

import json
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from .dataset import ROOT
from .limits import DEFAULT_QUERY_SECONDS, query_budget

JOB_SECONDS = 90


class Manager:
    def __init__(self, workspace, store, query_seconds=DEFAULT_QUERY_SECONDS):
        self.query_seconds = query_budget(query_seconds)
        self.workspace = Path(workspace).resolve()
        self.store = store
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.recovered = store.recover()
        self.work = self.workspace / "workers"
        self.work.mkdir(exist_ok=True)
        # Parent-death stdin fencing makes old workers exit; retain crash leftovers
        # for inspection rather than deleting potentially open files at startup.
        self.thread = threading.Thread(
            target=self.loop, name="quarry-manager", daemon=True
        )
        self.thread.start()

    def close(self):
        self.stop.set()
        self.wake.set()
        self.thread.join(timeout=20)
        if self.thread.is_alive():
            raise RuntimeError("Experiment manager did not stop within 20 seconds")

    def loop(self):
        while not self.stop.is_set():
            job = self.store.claim()
            if job is None:
                self.wake.wait(0.2)
                self.wake.clear()
                continue
            self.execute(job)

    def execute(self, job):
        directory = self.work / job["id"]
        process = None
        log = None
        try:
            directory.mkdir()
            spec = {**job, "dataset": str(self.workspace / "dataset")}
            (directory / "input.json").write_text(json.dumps(spec), encoding="utf-8")
            log = (directory / "worker.log").open("wb")
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "quarry.worker",
                    "--input",
                    str(directory / "input.json"),
                    "--query-seconds",
                    str(self.query_seconds),
                ],
                cwd=ROOT,
                stdin=subprocess.PIPE,
                stdout=log,
                stderr=log,
                creationflags=subprocess.CREATE_NO_WINDOW
                if sys.platform == "win32"
                else 0,
            )
            (directory / "process.json").write_text(
                json.dumps({"pid": process.pid, "job": job["id"]}), encoding="utf-8"
            )
            deadline = time.monotonic() + JOB_SECONDS
            while process.poll() is None:
                state = self.store.detail(job["id"])["status"]
                if (
                    self.stop.is_set()
                    or state != "running"
                    or time.monotonic() > deadline
                ):
                    process.kill()
                    process.wait(timeout=10)
                    if self.stop.is_set():
                        self.store.finish(
                            job["id"],
                            "interrupted",
                            error="Server shutdown stopped the worker; no partial timing published",
                        )
                    elif state == "running":
                        self.store.finish(
                            job["id"],
                            "failed",
                            error=f"Worker exceeded {JOB_SECONDS}-second wall-clock limit",
                        )
                    return
                self.stop.wait(0.1)
            if process.returncode != 0:
                log.close()
                log = None
                tail = (
                    (directory / "worker.log")
                    .read_bytes()[-2000:]
                    .decode("utf-8", errors="replace")
                )
                raise RuntimeError(f"Worker exited {process.returncode}: {tail}")
            result_path = directory / "result.json"
            if result_path.stat().st_size > 8 * 1024 * 1024:
                raise ValueError("Worker artifact exceeds 8 MB")
            result = json.loads(result_path.read_text(encoding="utf-8"))
            if result["source"]["sha256"] != self.store.source_hash:
                raise ValueError("Worker source does not match accepted experiment")
            self.store.finish(job["id"], "completed", result=result)
        except Exception as error:
            self.store.finish(
                job["id"],
                "failed",
                error=f"{type(error).__name__}: {str(error)[:2500]}",
            )
        finally:
            if process is not None:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=10)
                if process.stdin:
                    process.stdin.close()
            if log:
                log.close()
            # Only this job's UUID directory, under our owned workspace.
            shutil.rmtree(directory, ignore_errors=True)
