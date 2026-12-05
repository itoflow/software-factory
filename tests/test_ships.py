from factory import ships, tracker


class FakeGit:
    def __init__(self):
        self.prs, self.on_release = {}, set()

    def fetch(self):
        return True

    def pr(self, n):
        return self.prs.get(n, ("OPEN", None))

    def released(self, sha):
        return sha in self.on_release


def test_ship_moves_through_stages_and_owes_the_launch(cfg):
    con = ships.connect(cfg.db)
    con.execute("INSERT INTO ships (id,title,prs,after_release,watch) VALUES ('f','Feature','#12','turn on the flag','daily users')")
    git = FakeGit()
    assert ships.check(con, git, rows=True) == ["ships: nothing owed"]
    git.prs["12"] = ("MERGED", "abc")
    assert ships.check(con, git, rows=True)[0].startswith("MERGED, NOT RELEASED")
    git.on_release.add("abc")
    out = ships.check(con, git, rows=True)
    assert "OWED NOW: turn on the flag" in out[0]
    assert tracker.get(con, "ship-owed-f")["state"] == "open"
    con.execute("UPDATE ships SET stage='watching', watch_until='2000-01-01' WHERE id='f'")
    out = ships.check(con, git, rows=True)
    assert out[0].startswith("WATCH ENDS")
    assert tracker.get(con, "ship-owed-f")["state"] == "done"
    assert tracker.get(con, "ship-watch-end-f")["state"] == "open"


def test_cli_add_launched_done(cfg, capsys):
    assert ships.main(["add", "f", "--title", "F", "--prs", "1"], cfg=cfg) == 0
    assert ships.main(["launched", "f", "--watch-until", "2999-01-01"], cfg=cfg) == 0
    assert ships.main(["done", "f"], cfg=cfg) == 0
    assert ships.main(["done", "missing"], cfg=cfg) == 1


def test_watch_until_takes_a_relative_time(cfg):
    import datetime as dt

    from factory import tracker
    assert ships.main(["add", "g", "--title", "G"], cfg=cfg) == 0
    assert ships.main(["launched", "g", "--watch-until", "+7d"], cfg=cfg) == 0
    until = tracker.connect(cfg.db).execute("SELECT watch_until FROM ships WHERE id='g'").fetchone()[0]
    assert until == (dt.datetime.now(dt.UTC) + dt.timedelta(days=7)).date().isoformat()


def test_owner_gets_the_row_and_one_line(cfg):
    assert ships.main(["add", "g", "--title", "G", "--prs", "5", "--owner", "Builder", "--after-release", "turn it on"], cfg=cfg) == 0
    con = ships.connect(cfg.db)
    git = FakeGit()
    git.prs["5"] = ("MERGED", "s5")
    git.on_release.add("s5")
    out = ships.check(con, git, rows=True)
    assert "told builder: ship-owed-g" in out
    assert tracker.get(con, "ship-owed-g")["owner"] == "builder"
    ships.check(con, git, rows=True)
    from factory import bus
    assert [m["text"][:10] for m in bus.inbox(cfg.db, "builder")] == ["SHIP CHECK"]


def test_ready_blocks_on_threads_drafts_and_checks():
    d = {"head": "abc", "draft": False, "merge": "CLEAN", "open_threads": 0, "checks": ["pass", "pass", "skipping"]}
    lines, ok = ships.ready_report("9", d)
    assert ok and lines[0] == "#9 head=abc draft=false merge=CLEAN unresolved_threads=0 checks: pass=2 skipping=1"
    lines, ok = ships.ready_report("9", {**d, "open_threads": 3, "checks": ["pass", "pending"]})
    assert not ok and "BLOCK: 3 unresolved review thread(s)" in lines and "BLOCK: checks failing or still running" in lines


def test_ready_blocks_a_change_to_one_side_of_a_pair():
    pairs = [{"touch": "^old/", "need": "^new/", "line": "New:"}]
    d = {"head": "a", "draft": False, "merge": "CLEAN", "open_threads": 0, "checks": ["pass"],
         "files": ["old/agent.py", "README.md"], "body": "Fixes x."}
    lines, ok = ships.ready_report("3", d, pairs)
    assert not ok and lines[1].startswith("BLOCK: changes 1 file(s) matching '^old/'")
    assert ships.ready_report("3", {**d, "files": ["old/a.py", "new/a.py"]}, pairs)[1]
    assert ships.ready_report("3", {**d, "body": "Fixes x.\n\nNew: reads the same config, no change needed."}, pairs)[1]
    assert ships.ready_report("3", {**d, "files": ["docs/x.md"]}, pairs)[1]


def test_ready_blocks_a_stacked_pull_request_whose_tests_never_ran():
    d = {"head": "a", "base": "feature/layer-1", "draft": False, "merge": "CLEAN", "open_threads": 0,
         "checks": ["pass", "skipping", "skipping", "skipping", "skipping"]}
    lines, ok = ships.ready_report("7", d, ci_bases=["main", "develop"])
    assert not ok and lines[0].startswith("#7 base=feature/layer-1 ")
    assert lines[1].startswith("BLOCK: base is feature/layer-1, not main or develop")
    assert ships.ready_report("7", {**d, "base": "develop"}, ci_bases=["main", "develop"])[1]
    assert ships.ready_report("7", d, ci_bases=[])[1]


def test_git_answers_the_questions_ship_check_asks():
    # A refactor once left these methods inside a function after its return, so the real Git had none.
    for name in ("ready", "fetch", "pr", "released"):
        assert callable(getattr(ships.Git, name, None)), name
