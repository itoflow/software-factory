"""realrun.py: every pull request touching production code names a real-data run, or carries a bus-verified waiver."""
import os
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from factory import bus, config, realrun, ships, tracker

ROOT = Path(__file__).resolve().parent.parent
PROD = ["src/export/catalog.py"]
ON = {"real_run": True}
GOOD_LINE = "Staging run on 500 live catalog items: 500 exported, row counts and checksums match source."


@pytest.fixture
def bus_db(tmp_path):
    db = tmp_path / "tracker.sqlite"
    con = bus.connect(db)
    con.execute("INSERT INTO messages (id, at_utc, sender, recipient, text) VALUES (10, '2026-12-28T00:00:00Z', 'Router', 'builder', '#42 may go without a real run: pure refactor')")
    con.execute("INSERT INTO messages (id, at_utc, sender, recipient, text) VALUES (11, '2026-12-28T00:01:00Z', 'architect', 'builder', '#42 needs no real run: dead helper removed')")
    con.execute("INSERT INTO messages (id, at_utc, sender, recipient, text) VALUES (12, '2026-12-28T00:02:00Z', 'builder', 'router', '#42 looks fine')")
    con.execute("INSERT INTO messages (id, at_utc, sender, recipient, text) VALUES (13, '2026-12-28T00:03:00Z', 'router', 'builder', 'about #420, not the smaller one')")
    con.commit()
    con.close()
    return db


def blocks(lines):
    return [x for x in lines if x.startswith("BLOCK: ")]


def test_off_by_default():
    assert realrun.check("42", PROD, "No real run here.", {}) == []
    assert realrun.check("42", PROD, "No real run here.", {"real_run": False}) == []


@pytest.mark.parametrize("body, want", [
    ("- No run on live catalog data: the local setup has none, so synthetic fixtures stood in for it.", "no 'Real run:' line"),
    ("Real run:\n" + GOOD_LINE, "no 'Real run:' line"),
    ("Real run: none, the local setup has no live data, so sample fixtures stood in for it.", "nobody who may"),
    ("**Real run:** not possible locally; the staging check after merge covers it.", "nobody who may"),
    ("- **Real run**: n/a, trivial rename with unit tests passing.", "nobody who may"),
    ("Real run: skipped until staging deploy.", "nobody who may"),
    ("Real run: cleared by router #999 (pure constant rename, no behaviour change)", "nobody who may"),
    ("Real run: local stack, passed.", "too short"),
])
def test_missing_short_or_self_exempted_real_run_blocks(bus_db, body, want):
    out = realrun.check("42", PROD, body, ON, db=bus_db)
    got = blocks(out)
    assert len(got) == 1 and want in got[0]


@pytest.mark.parametrize("prefix", ["Real run: ", "- **Real run:** ", "- **Real run**: ", "> Real run: "])
def test_a_real_run_passes_and_is_printed_for_the_reader(bus_db, prefix):
    out = realrun.check("42", PROD, f"Summary\n{prefix}{GOOD_LINE}\n", ON, db=bus_db)
    assert out == [f"REAL RUN, does it show what the title promises? {GOOD_LINE}"]


@pytest.mark.parametrize("clearers, by, ok", [
    ([], "router #10", True),
    ([], "architect #11", False),
    (["router", "architect"], "architect #11", True),
    ("router, architect", "architect #11", True),
    (["router", "architect"], "builder #12", False),
    (["router", "architect"], "router #13", False),     # #420 must not match #42
    (["router", "architect"], "router #99", False),     # missing message id
])
def test_only_an_allowed_clearer_with_a_bus_message_naming_the_pr_can_waive(bus_db, clearers, by, ok):
    cfg = {"real_run": True, "real_run_clearers": clearers}
    out = realrun.check("42", PROD, f"Real run: none, cleared by {by}", cfg, db=bus_db)
    assert out[0].startswith("REAL RUN,")
    assert (len(blocks(out)) == 0) is ok


def test_bare_cleared_by_line_also_verifies_against_the_bus(bus_db):
    assert blocks(realrun.check("42", PROD, "Real run: cleared by router #10", ON, db=bus_db)) == []
    assert blocks(realrun.check("42", PROD, "Real run: cleared by router #13", ON, db=bus_db))


def test_custom_router_name_is_the_default_clearer(tmp_path):
    db = tmp_path / "coord.sqlite"
    con = bus.connect(db)
    con.execute("INSERT INTO messages (id, at_utc, sender, recipient, text) VALUES (5, '2026-12-28T00:00:00Z', 'coordinator', 'builder', '#7 cleared')")
    con.commit()
    con.close()
    assert blocks(realrun.check("7", PROD, "Real run: none, cleared by coordinator #5", ON, db=db, router="coordinator")) == []
    assert blocks(realrun.check("7", PROD, "Real run: none, cleared by router #5", ON, db=db, router="coordinator"))


def test_bus_is_read_in_wal_mode_without_sidecars_and_with_special_path_chars(tmp_path):
    folder = tmp_path / "dir #1 ? space"
    folder.mkdir()
    db = folder / "w.sqlite"
    con = sqlite3.connect(db)
    con.execute("PRAGMA journal_mode=wal")
    con.execute("CREATE TABLE messages (id INTEGER, sender TEXT, text TEXT)")
    con.execute("INSERT INTO messages VALUES (10, 'router', '#42 may go')")
    con.commit()
    con.close()
    for suffix in ("-wal", "-shm"):
        Path(str(db) + suffix).unlink(missing_ok=True)
    assert realrun.cleared("none, cleared by router #10", "42", ("router",), db=db) is True
    assert realrun.cleared("none, cleared by router #10", "42", ("router",), db=tmp_path / "missing.sqlite") is False


def test_non_production_files_alone_need_no_real_run():
    assert realrun.check("42", ["docs/a.md", "tests/test_a.py", "db/migrations/1.sql", "uv.lock"], "", ON) == []
    assert realrun.check("42", ["src/helper.py"], "", {"real_run": True, "size": {"test_paths": r"^src/"}}) == []


def test_ship_ready_and_gate_enforce_real_run_and_verify_waivers_from_factory_toml(cfg, tmp_path, capsys):
    toml = tmp_path / "factory.toml"
    toml.write_text("[ships]\nreal_run = true\nreal_run_clearers = [\"router\", \"architect\"]\n")
    loaded = config.load(str(toml))
    assert loaded["ships"]["real_run"] is True and loaded["ships"]["real_run_clearers"] == ["router", "architect"]

    cfg["ships"]["real_run"] = True
    cfg["ships"]["real_run_clearers"] = ["router", "architect"]
    con = ships.connect(cfg.db)
    tracker.add(con, "merge-42", "test", "Merge #42", tier=1, owner="builder")
    con.commit()

    class Host:
        def __init__(self, body):
            self.body = body

        def pr(self, n):
            return ("OPEN", "abc1234")

        def ready(self, n, patches=False, known=None):
            return {
                "head": "abc1234", "base": "main", "draft": False, "merge": "CLEAN", "open_threads": 0,
                "checks": ["pass"], "files": ["src/export/catalog.py"], "title": "Export every catalog item",
                "body": self.body, "body_html": "<p>Exports every catalog item.</p>",
            }

    # Missing Real run -> ready exits 1, gate pulls the ask
    host = Host("Summary only, unit tests pass.")
    assert ships.main(["ready", "42"], cfg=cfg, git=host) == 1
    assert "BLOCK: no 'Real run:' line." in capsys.readouterr().out
    assert ships.gate(con, host, cfg) == ["PULLED merge-42 #42"]
    assert tracker.get(con, "merge-42")["tier"] == 0

    # Folded Real run works with ships.description too
    folded = f"Summary.\n\n<details><summary>For the checks</summary>\n\nReal run: {GOOD_LINE}\n</details>"
    host.body = folded
    tracker.set_fields(con, "merge-42", "test", {"tier": 1, "state": "open"})
    con.commit()
    assert ships.main(["ready", "42"], cfg=cfg, git=host) == 0
    assert f"REAL RUN, does it show what the title promises? {GOOD_LINE}" in capsys.readouterr().out
    assert ships.gate(con, host, cfg) == ["ok   merge-42 #42"]

    # Real run: none without a bus message blocks; once architect posts on the bus naming #42, it passes
    mid_other = bus.send(cfg.db, "builder", "#420 cleared", "architect")
    host.body = f"Real run: none, cleared by architect #{mid_other}"
    assert ships.main(["ready", "42"], cfg=cfg, git=host) == 1
    mid_ok = bus.send(cfg.db, "builder", "#42 cleared: pure constant move", "architect")
    host.body = f"Real run: none, cleared by architect #{mid_ok}"
    assert ships.main(["ready", "42"], cfg=cfg, git=host) == 0
    assert ships.gate(con, host, cfg) == ["ok   merge-42 #42"]


def test_stranger_switches_it_on_from_factory_toml_and_runs_cli(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "factory.toml").write_text(f"[ships]\nrepo = {str(tmp_path)!r}\nreal_run = true\n")
    body_file = tmp_path / "body.txt"
    body_file.write_text("Unit tests pass.")
    gh = tmp_path / "gh"
    gh.write_text(
        f"#!{sys.executable}\n"
        "import json, pathlib, sys\n"
        "a = sys.argv[1:]\n"
        "if a[:2] == ['repo', 'view']:\n"
        "    print('acme/widgets')\n"
        "elif a[:2] == ['api', 'graphql']:\n"
        f"    body = pathlib.Path({str(body_file)!r}).read_text()\n"
        "    print(json.dumps({'data': {'repository': {'pullRequest': {\n"
        "        'state': 'OPEN', 'title': 'Export catalog', 'body': body, 'bodyHTML': '<p>ok</p>',\n"
        "        'mergeable': 'MERGEABLE', 'headRefOid': 'a' * 40, 'baseRefName': 'main',\n"
        "        'isDraft': False, 'mergeStateStatus': 'CLEAN', 'reviewThreads': {'nodes': []}}}}}))\n"
        "elif a[:2] == ['pr', 'checks']:\n"
        "    print('[{\"name\": \"ci\", \"bucket\": \"pass\", \"link\": \"\"}]')\n"
        "elif a[0] == 'api' and '--paginate' in a:\n"
        "    print('src/export/catalog.py')\n"
    )
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    env = {**os.environ, "FACTORY_HOME": str(home), "FACTORY_PYTHON": sys.executable,
           "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    r1 = subprocess.run([str(ROOT / "bin" / "factory"), "ship", "ready", "42"], capture_output=True, text=True, env=env)
    assert r1.returncode == 1 and "BLOCK: no 'Real run:' line." in r1.stdout
    body_file.write_text(f"Summary.\n\nReal run: {GOOD_LINE}\n")
    r2 = subprocess.run([str(ROOT / "bin" / "factory"), "ship", "ready", "42"], capture_output=True, text=True, env=env)
    assert r2.returncode == 0 and f"REAL RUN, does it show what the title promises? {GOOD_LINE}" in r2.stdout
