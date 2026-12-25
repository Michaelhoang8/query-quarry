"""Ask a real SQLite database six questions with every mix of five indexes, and write down each page it opens.

A thin layer sits between SQLite and the file and notes every read. Every question starts with nothing in memory, so
what's counted is what the database really had to open.

pip install apsw==3.55.0.0
python -m pages.record           # record everything again
python -m pages.record --check   # record, and compare with the saved pages
"""

import csv
import gzip
import itertools
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

import apsw

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
PAGE, NEW = 4096, 1000
COLUMNS = "number, status, applied, issued, completed, kind, class, work, code, area, units, cost, size"
INDEXES = {
    "number": "number",
    "area": "area",
    "area_date": "area, applied",
    "date": "applied",
    "cost": "cost",
}
QUESTIONS = {
    "one": ("Find permit BP2019-04567", "select * from permits where number = 'BP2019-04567'"),
    "summer": ("What did people want to build in Beltline in the summer of 2019?", "select * from permits where area = 'BELTLINE' and applied between '2019-06-01' and '2019-08-31'"),
    "top": ("What are the ten most expensive projects?", "select * from permits order by cost desc limit 10"),
    "total": ("How much has been spent in Beltline in all?", "select sum(cost) from permits where area = 'BELTLINE'"),
    "years": ("How many permits were there each year?", "select substr(applied, 1, 4) as year, count(*) from permits group by year"),
    "xmas": ("Who applied on Christmas Day?", "select number, area from permits where substr(applied, 6) = '12-25'"),
}
seen = {"read": set(), "write": set()}


class Watched(apsw.VFSFile):
    def __init__(self, name, flags):
        super().__init__("", name, flags)
        self.main = not str(name.filename() if hasattr(name, "filename") else name).endswith(("-journal", "-wal"))

    def xRead(self, amount, offset):
        if self.main and amount >= 512:
            seen["read"].add(offset // PAGE)
        return super().xRead(amount, offset)

    def xWrite(self, data, offset):
        if self.main:
            seen["write"].add(offset // PAGE)
        return super().xWrite(data, offset)


class Watcher(apsw.VFS):
    def __init__(self):
        super().__init__("watched", "")

    def xOpen(self, name, flags):
        return Watched(name, flags)


def rows():
    with gzip.open(ROOT / "data/calgary-permits.csv.gz", "rt", encoding="utf-8", newline="") as file:
        for r in csv.DictReader(file):
            day = lambda k: r[k][:10] or None  # noqa: E731
            number = lambda k: float(r[k]) if r[k] else None  # noqa: E731
            yield (r["permitnum"], r["statuscurrent"], day("applieddate"), day("issueddate"), day("completeddate"), r["permittype"], r["permitclassgroup"],
                   r["workclassgroup"], r["communitycode"], r["communityname"], number("housingunits"), number("estprojectcost"), number("totalsqft"))


def fill(path, data):
    db = apsw.Connection(str(path))
    db.execute(f"pragma page_size = {PAGE}; create table permits ({COLUMNS})")
    with db:
        db.executemany(f"insert into permits values ({','.join('?' * 13)})", data)
        for name, columns in INDEXES.items():
            db.execute(f"create index by_{name} on permits ({columns})")
    db.execute("vacuum")
    db.execute("analyze")
    db.close()


def keep(source, target, names):
    """The same file with only some of the indexes. The pages of the others stay where they were, but nothing uses them."""
    target.write_bytes(source.read_bytes())
    db = apsw.Connection(str(target))
    for name in INDEXES:
        if name not in names:
            db.execute(f"drop index by_{name}")
    db.close()


def ranges(pages):
    """[start, length, gap to the next start, length...] keeps thousands of pages short."""
    out, last = [], 0
    for _, group in itertools.groupby(enumerate(sorted(pages)), lambda x: x[1] - x[0]):
        run = [p for _, p in group]
        out += [run[0] - last, len(run)]
        last = run[0]
    return out


def main():
    watcher = Watcher()
    data = list(rows())
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        full, short, work = folder / "full.db", folder / "short.db", folder / "work.db"
        fill(full, data)
        fill(short, data[:-NEW])
        db = apsw.Connection(str(full))
        owner = {}
        for name, page in db.execute("select name, pageno from dbstat"):
            owner.setdefault(name, []).append(page - 1)
        total = db.execute("pragma page_count").fetchall()[0][0]
        answers = {key: [list(row) for row in db.execute(sql)][:400] for key, (_, sql) in QUESTIONS.items()}
        db.close()
        out = {
            "pages": total, "rows": len(data), "owner": {k.removeprefix("by_"): ranges(v) for k, v in owner.items() if k == "permits" or k.startswith("by_")},
            "questions": {k: {"text": t, "sql": s, "rows": len(answers[k])} for k, (t, s) in QUESTIONS.items()}, "traces": [], "runs": {}, "adding": {},
        }
        known = {}
        for bits in itertools.product("01", repeat=len(INDEXES)):
            mix = "".join(bits)
            names = [n for n, b in zip(INDEXES, bits) if b == "1"]
            keep(full, work, names)
            for key, (_, sql) in QUESTIONS.items():
                times = []
                for turn in range(5):
                    db = apsw.Connection(str(work), vfs="watched", flags=apsw.SQLITE_OPEN_READONLY)
                    db.execute("pragma cache_size = 100000; select count(*) from sqlite_schema").fetchall()
                    plan = [row[3] for row in db.execute("explain query plan " + sql)]
                    seen["read"].clear()
                    before = time.perf_counter()
                    got = [list(row) for row in db.execute(sql)]
                    times.append((time.perf_counter() - before) * 1000)
                    db.close()
                assert sorted(map(str, got[:400])) == sorted(map(str, answers[key])) or key == "top", (mix, key)
                trace = (tuple(ranges(seen["read"])), "; ".join(plan), key)
                if trace not in known:
                    known[trace] = len(out["traces"])
                    out["traces"].append({"read": len(seen["read"]), "plan": trace[1], "at": list(trace[0]), "ms": round(statistics.median(times), 2)})
                out["runs"].setdefault(key, {})[mix] = known[trace]
            keep(short, work, names)
            db = apsw.Connection(str(work), vfs="watched")
            db.execute("pragma cache_size = 100000")
            seen["write"].clear()
            with db:
                db.executemany(f"insert into permits values ({','.join('?' * 13)})", data[-NEW:])
            db.close()
            out["adding"][mix] = len(seen["write"])
        if "--check" in sys.argv:
            saved = json.loads((HERE / "recorded.json").read_text(encoding="utf-8"))
            for side in (saved, out):
                for t in side["traces"]:
                    del t["ms"]
            if json.loads(json.dumps(out)) != saved:
                raise SystemExit("The pages it opened aren't the ones on record")
            print("Every page matches")
            return
        (HERE / "recorded.json").write_text(json.dumps(out, separators=(",", ":")) + "\n", encoding="utf-8")
        for key in QUESTIONS:
            print(key, out["questions"][key]["rows"], sorted({(out["traces"][i]["read"], out["traces"][i]["plan"], out["traces"][i]["ms"]) for i in out["runs"][key].values()}))
        print(out["adding"], total, {k: sum(v[1::2]) for k, v in out["owner"].items()})
    del watcher


if __name__ == "__main__":
    main()
