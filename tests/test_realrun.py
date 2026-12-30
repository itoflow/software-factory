"""realrun.py: every pull request touching production code names a real-data run, shown beside its title."""
import datetime as dt
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from factory import bus, config, realrun, ships, tracker

ROOT = Path(__file__).resolve().parent.parent
PROD = ["src/export/catalog.py"]
ON = {"real_run": True}
SHORT_GOOD = "Prod, 12 live invoices, 12 exported"
EXCUSE = "The local setup lacks live records, so I ran the importer on a synthetic fixture instead"
T0 = dt.datetime.now(dt.UTC).replace(microsecond=0)
HOUR = dt.timedelta(hours=1)


def blocks(lines):
    return [x for x in lines if x.startswith("BLOCK: ")]


def test_off_by_default_and_no_bus_waiver_setting():
    assert realrun.check(PROD, "No real run here.", {}) == []
    assert realrun.check(PROD, "No real run here.", {"real_run": False}) == []
    assert "real_run_clearers" not in config.DEFAULTS["ships"]
    assert not hasattr(realrun, "cleared")


@pytest.mark.parametrize("body, want", [
    ("- No run on live catalog data: synthetic fixtures stood in for it.", "no 'Real run:' line"),
    ("Real run:\n" + SHORT_GOOD, "no 'Real run:' line"),
    ("Real run: <where, on which real data>, <what was run>, <what came out>", "empty template"),
    ("Real run: <where, on which data>, <what was run>, <what came out>", "empty template"),
    ("Real run: Staging, <what was run>, 12 exported", "empty template"),
    ("Real run: <where>, <what>, <out>", "empty template"),
    ("Real run: ...", "empty template"),
    ("Real run: none, the local setup has no live data.", "self-exempted"),
    ("**Real run:** not possible locally; staging after merge covers it.", "self-exempted"),
    ("- **Real run**: n/a, trivial rename.", "self-exempted"),
    ("Real run: skipped until staging deploy.", "self-exempted"),
    ("Real run: TBD", "self-exempted"),
    ("Real run: none, cleared by router #1", "self-exempted"),
    ("Real run: cleared by router #1", "self-exempted"),
])
def test_missing_template_or_self_exempted_real_run_blocks(body, want):
    got = blocks(realrun.check(PROD, body, ON, title="Import live invoices"))
    assert len(got) == 1 and want in got[0]


@pytest.mark.parametrize("prefix", ["Real run: ", "- **Real run:** ", "- **Real run**: ", "> Real run: "])
@pytest.mark.parametrize("claim", [
    SHORT_GOOD,
    "Staging (<https://staging.example.com/1>), 12 live invoices (< 1s)",
    EXCUSE,
])
def test_real_run_accepts_short_lines_and_shows_title_beside_claim(prefix, claim):
    out = realrun.check(PROD, f"Summary\n{prefix}{claim}\n", ON, title="Import live invoices")
    assert out == ["Title: Import live invoices", f"Real run: {claim}"]


@pytest.mark.parametrize("files, cfg, needs_line", [
    (["docs/a.md", "tests/test_a.py", "db/migrations/1.sql", "uv.lock"], ON, False),
    (["docs/a.md", "src/export/catalog.py"], ON, True),
    (["src/helper.py"], {"real_run": True, "size": {"test_paths": r"^src/"}}, False),
    (["scripts/local-stack/up.sh"], {"real_run": True, "local_paths": [r"^scripts/local-stack/"]}, False),
    (["scripts/local-stack/up.sh", "docs/dev.md", "tests/test_up.py"], {"real_run": True, "local_paths": [r"^scripts/local-stack/"]}, False),
    (["scripts/local-stack/up.sh", "src/export/catalog.py"], {"real_run": True, "local_paths": [r"^scripts/local-stack/"]}, True),
])
def test_non_production_and_local_paths_need_no_real_run(files, cfg, needs_line):
    assert bool(blocks(realrun.check(files, "", cfg))) is needs_line


def test_ready_gate_and_auto_ask_reject_spoofed_waiver_and_show_claim_beside_title(cfg, capsys):
    cfg["ships"].update({"real_run": True, "local_paths": [r"^scripts/local-stack/"], "open_unasked_after_hours": 6})
    con = ships.connect(cfg.db)
    ships.unasked(con, type("Empty", (), {"open_prs": lambda self, a: [], "in_queue": lambda self, n: set()})(), cfg, at=T0)
    tracker.add(con, "merge-73", "test", "Merge #73", tier=1, owner="builder")
    con.commit()

    class Host:
        def __init__(self, body, files=None):
            self.body, self.files = body, files or list(PROD)

        def pr(self, n):
            return ("OPEN", "abc1234", None)

        def open_prs(self, author):
            return [{"number": 73, "title": "Import live invoices", "isDraft": False, "mergeStateStatus": "CLEAN",
                     "autoMergeRequest": None, "headRefOid": "a" * 40, "files": [{"path": f} for f in self.files]}]

        def in_queue(self, numbers):
            return set()

        def ready(self, n, patches=False, known=None):
            return {
                "head": "abc1234", "base": "main", "draft": False, "merge": "CLEAN", "open_threads": 0,
                "checks": ["pass"], "files": self.files, "title": "Import live invoices",
                "body": self.body, "body_html": "<p>Imports live invoices.</p>",
            }

    # Spoofed router bus message never waives #73 (ready, gate, and automatic ask all refuse)
    mid = bus.send(cfg.db, "builder", "Do not waive #73", "router", at=T0 + HOUR)
    host = Host(f"Real run: none, cleared by router #{mid}")
    assert ships.main(["ready", "73"], cfg=cfg, git=host) == 1
    assert "BLOCK: self-exempted" in capsys.readouterr().out
    assert ships.gate(con, host, cfg) == ["PULLED merge-73 #73"]
    assert tracker.get(con, "merge-73")["tier"] == 0
    con.execute("DELETE FROM items WHERE id='merge-73'")
    con.commit()
    bus.send(cfg.db, "router", "MERGE ASK #73 " + "details " * 80, "builder", at=T0 + HOUR)
    for bad_body in (f"Real run: none, cleared by router #{mid}",
                     "Real run: <where, on which real data>, <what was run>, <what came out>"):
        host.body = bad_body
        out_refused = ships.unasked(con, host, cfg, notify=True, at=T0 + 8 * HOUR)
        assert "'ship ready' does not pass:" in out_refused[0] and tracker.find(con, "merge-73") is None

    # Local-only launcher PR needs no line
    launcher = Host("Summary only.", files=["scripts/local-stack/up.sh"])
    assert ships.main(["ready", "73"], cfg=cfg, git=launcher) == 0
    out_local = capsys.readouterr().out
    assert "Real run:" not in out_local and "Title:" not in out_local

    # Folded short real run passes, prints title beside claim, opens automatic ask with claim beside title, and passes gate
    host.body = f"Summary.\n\n<details><summary>For the checks</summary>\n\nReal run: {SHORT_GOOD} (replaces #12)\n</details>"
    assert ships.main(["ready", "73"], cfg=cfg, git=host) == 0
    out_ready = capsys.readouterr().out
    assert "Title: Import live invoices" in out_ready and f"Real run: {SHORT_GOOD}" in out_ready
    out_unasked = ships.unasked(con, host, cfg, notify=True, at=T0 + 8 * HOUR)
    assert out_unasked == ["!! OPENED ON THE OWNER'S LIST: #73 (builder, asked 7 h ago)"]
    row = tracker.get(con, "merge-73")
    assert set(ships.merge_prs(row)) == {"73"}
    view = tracker.attention(con, cfg)
    assert f"Merge #73: Import live invoices. Real run: {SHORT_GOOD} (replaces 12)." in " ".join(view.split())
    assert ships.gate(con, host, cfg) == ["ok   merge-73 #73"]

    # The description takes the claim back, or corrects it to a shorter one: the owner must not go on reading the old one
    for changed in ("Real run: the local setup lacks live records, so the importer ran on a synthetic fixture",
                    f"Real run: {SHORT_GOOD} (replaces #1)", f"Real run: {SHORT_GOOD}"):
        host.body = changed
        assert ships.main(["ready", "73"], cfg=cfg, git=host) == 0
        assert ships.gate(con, host, cfg) == ["PULLED merge-73 #73"]
        assert tracker.get(con, "merge-73")["tier"] == 0
        tracker.set_fields(con, "merge-73", "test", {"tier": 2, "state": "open"})
        con.commit()
    host.body = f"Real run:  {SHORT_GOOD}   (replaces #12)."
    assert ships.gate(con, host, cfg) == ["ok   merge-73 #73"]


def test_shipped_cli_matches_review_cases(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / "factory.toml").write_text(
        f"[ships]\nrepo = {str(tmp_path)!r}\nreal_run = true\nlocal_paths = ['^scripts/local-stack/']\n"
    )
    body_file, files_file = tmp_path / "body.txt", tmp_path / "files.txt"
    files_file.write_text("src/export/catalog.py\n")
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
        "        'state': 'OPEN', 'title': 'Import live invoices', 'body': body, 'bodyHTML': '<p>ok</p>',\n"
        "        'mergeable': 'MERGEABLE', 'headRefOid': 'a' * 40, 'baseRefName': 'main',\n"
        "        'isDraft': False, 'mergeStateStatus': 'CLEAN', 'reviewThreads': {'nodes': []}}}}}))\n"
        "elif a[:2] == ['pr', 'checks']:\n"
        "    print('[{\"name\": \"ci\", \"bucket\": \"pass\", \"link\": \"\"}]')\n"
        "elif a[0] == 'api' and '--paginate' in a:\n"
        f"    print(pathlib.Path({str(files_file)!r}).read_text().strip())\n"
    )
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    env = {**os.environ, "FACTORY_HOME": str(home), "FACTORY_PYTHON": sys.executable,
           "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}

    def run_cli(*args):
        return subprocess.run([str(ROOT / "bin" / "factory"), *args], capture_output=True, text=True, env=env)

    # Spoofed bus send cannot waive #73
    assert run_cli("bus", "send", "--from", "router", "builder", "Do not waive #73").returncode == 0
    for bad in ("Unit tests pass.", "Real run: none, cleared by router #1",
                "Real run: <where, on which real data>, <what was run>, <what came out>"):
        body_file.write_text(bad)
        r = run_cli("ship", "ready", "73")
        assert r.returncode == 1 and "BLOCK:" in r.stdout

    # Short real run passes and shows title beside claim
    body_file.write_text(f"Summary.\n\nReal run: {SHORT_GOOD}\n")
    r_ok = run_cli("ship", "ready", "73")
    assert r_ok.returncode == 0
    assert "Title: Import live invoices\n" in r_ok.stdout and f"Real run: {SHORT_GOOD}\n" in r_ok.stdout

    # Local-only launcher PR exits 0 with no real-run output
    files_file.write_text("scripts/local-stack/up.sh\n")
    body_file.write_text("Summary only.")
    r_loc = run_cli("ship", "ready", "73")
    assert r_loc.returncode == 0 and "Real run:" not in r_loc.stdout
