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
