# Query Quarry

Why is one database search instant and another one slow? Mostly it's how many pages it has to open.

**[How many pages did it turn?](pages/)** treats a real database like a very long book. Ask it one of six questions, add an index at the back, and watch which of its 17,976 pages light up.

![Adding an index and watching the pages it opens drop from thousands to a few dozen](docs/images/pages.webp)

Download [`pages/index.html`](pages/index.html) and open it. There's nothing to install.

The data is 475,418 real building permits, and the pages are the ones SQLite really read. For "what did people want to build in Beltline in the summer of 2019?":

| Index | Pages opened |
| --- | --- |
| None | 17,976 |
| By neighbourhood | 4,790 |
| By date | 228 |
| By neighbourhood, then date | 58 |

Indexes aren't free, though. With all five, adding 1,000 new permits means rewriting 3,777 pages instead of 42. The page plots all 32 mixes so you can look for a good trade.

## Write your own questions

There's also an app where you write SQL and it runs three ways: on SQLite with no indexes, on SQLite with the ones you pick, and on DuckDB. It shows the steps each one took, how long they took, and whether all three gave the same answer.

![One question run three ways, with times](docs/images/app.jpg)

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/seed_demo.py --workspace .runtime/demo
.venv/bin/python run.py --workspace .runtime/demo --port 8898
```

On Windows, use `.venv\Scripts\python.exe` instead. Then open <http://127.0.0.1:8898>. You need Python 3.12 or newer and about 1 GB of space.

Try the "Integer division difference" example. SQLite and DuckDB give different answers to the same question, and the app shows you which rows.

## How it's checked

- A separate script works out the answers straight from the original file, without using either database, and compares all of them.
- Another one kills the app in the middle of a run and checks that nothing half-finished gets saved.
- GitHub records every page again on each push, and they have to match.

```sh
python -m unittest discover -s tests
node --test tests/pages.test.mjs
```

<details>
<summary>Good to know</summary>

- Page counts start with nothing in memory. A busy database keeps many pages in memory, so real reads are often fewer.
- Times are from one computer, and the file may already be in memory. They aren't a ranking of databases.
- Your questions can only read. The app is made for one person on their own computer.
- Costs are the estimates on the permits, not what was really spent.

</details>

More: [how it works](docs/ARCHITECTURE.md), [the API](docs/API.md), [what was tested](docs/VALIDATION.md), [sources and licences](docs/PROVENANCE.md).

Contains information licensed under the Open Government Licence – City of Calgary.
