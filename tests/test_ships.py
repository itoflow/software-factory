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
    assert ships.check(con, git, rows=True)[0].startswith("MERGED, NOT STAGED")
    assert tracker.get(con, "ship-staging-f")["state"] == "open"
    assert ships.main(["staged", "f", "--note", "walked feature on staging path"], cfg=cfg) == 0
    git.on_release.add("abc")
    out = ships.check(con, git, rows=True)
    assert "OWED NOW: turn on the flag" in out[0]
    assert tracker.get(con, "ship-staging-f")["state"] == "done"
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
    # Released without staging: owner owes staging first; launch row is deferred until staged
    assert "told builder: ship-staging-g" in out and tracker.find(con, "ship-owed-g") is None
    assert ships.main(["staged", "g", "--note", "verified on staging before launch"], cfg=cfg) == 0
    out = ships.check(con, git, rows=True)
    assert "told builder: ship-owed-g" in out
    assert tracker.get(con, "ship-owed-g")["owner"] == "builder"
    ships.check(con, git, rows=True)
    from factory import bus
    assert [m["text"][:10] for m in bus.inbox(cfg.db, "builder")] == ["SHIP CHECK", "SHIP CHECK"]


def test_ready_blocks_on_threads_drafts_and_checks():
    d = {"head": "abc", "draft": False, "merge": "CLEAN", "open_threads": 0, "checks": ["pass", "pass", "skipping"]}
    lines, ok = ships.ready_report("9", d)
    assert ok and lines[0] == "#9 head=abc draft=false merge=CLEAN unresolved_threads=0 checks: pass=2 skipping=1"
    lines, ok = ships.ready_report("9", {**d, "open_threads": 3, "checks": ["pass", "pending"]})
    assert not ok and "BLOCK: 3 unresolved review thread(s)" in lines and "BLOCK: checks still running" in lines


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
    for name in ("ready", "fetch", "pr", "released", "required", "job_log", "base_run"):
        assert callable(getattr(ships.Git, name, None)), name


BASE = {"head": "a", "base": "main", "draft": False, "merge": "CLEAN", "open_threads": 0, "checks": ["pass"]}


def test_ready_refuses_a_merged_or_closed_pull_request():
    lines, ok = ships.ready_report("4", {**BASE, "state": "MERGED"})
    assert not ok and "BLOCK: already merged: not a merge ask any more" in lines
    assert not ships.ready_report("4", {**BASE, "state": "CLOSED"})[1]


def test_ready_blocks_conflicts_and_a_merge_state_that_stays_unknown():
    assert "BLOCK: conflicts with the base branch" in ships.ready_report("4", {**BASE, "merge": "BLOCKED", "mergeable": "CONFLICTING"})[0]
    lines, ok = ships.ready_report("4", {**BASE, "merge": "UNKNOWN"})
    assert not ok and any(x.startswith("BLOCK: merge state unknown") for x in lines)


def test_ready_lets_through_only_failures_judged_inherited():
    d = {**BASE, "checks": ["pass", "fail"]}
    assert "BLOCK: checks failing" in ships.ready_report("4", d)[0]
    ok_line = "failed, not required by the queue, failing on the base too: lint (src/a.py)"
    lines, ok = ships.ready_report("4", {**d, "inherited": [(True, ok_line)]})
    assert ok and ok_line in lines
    lines, ok = ships.ready_report("4", {**d, "inherited": [(True, ok_line), (False, "BLOCK: x failed and names files this pull request changes: src/b.py")]})
    assert not ok


class GateGit(FakeGit):
    def __init__(self, ready):
        super().__init__()
        self.answers = ready

    def ready(self, n, patches=False, known=None):
        return self.answers.get(n)


def test_gate_pulls_a_merge_ask_that_no_longer_passes_and_closes_a_merged_one(cfg):
    con = ships.connect(cfg.db)
    tracker.add(con, "merge-41", "t", "Merge #41", tier=1, owner="builder")
    tracker.add(con, "m42", "t", "Queue #42 now", tier=1)
    tracker.add(con, "m43", "t", "Merge #43", tier=1)
    tracker.add(con, "m44", "t", "#44 merged last week; decide the follow-up", tier=1)
    let_through = "failed, not required by the queue, failing on the base too: lint (src/a.py)"
    git = GateGit({"41": {**BASE, "open_threads": 2}, "42": {**BASE, "checks": ["fail"], "inherited": [(True, let_through)]}})
    git.prs.update({"43": ("MERGED", "abc"), "44": ("MERGED", "def")})
    out = ships.gate(con, git, cfg)
    assert "PULLED merge-41 #41" in out and "PULLED m42 #42" in out and "DONE m43: #43 merged" in out
    assert tracker.get(con, "merge-41")["tier"] == 0 and tracker.get(con, "merge-41")["state"] == "waiting"
    assert tracker.get(con, "m43")["state"] == "done" and tracker.get(con, "m44")["state"] == "open"
    from factory import bus
    assert bus.inbox(cfg.db, "builder")[0]["text"].startswith("MERGE GATE: merge-41")
    tracker.set_fields(con, "m42", "t", {"tier": 1, "ask": "Merge #42. failed, not required by the queue, failing on the base too: lint"})
    assert "ok   m42 #42" in ships.gate(con, git, cfg)


def test_set_changes_an_existing_ship_and_refuses_an_unknown_one(cfg, capsys):
    assert ships.main(["add", "s1", "--title", "Export"], cfg=cfg) == 0
    assert ships.main(["set", "s1", "--prs", "12,14", "--after-release", "turn on the export flag"], cfg=cfg) == 0
    row = ships.connect(cfg.db).execute("SELECT prs, after_release, title FROM ships WHERE id='s1'").fetchone()
    assert tuple(row) == ("12,14", "turn on the export flag", "Export")
    assert ships.main(["set", "nope", "--prs", "1"], cfg=cfg) == 1
    assert ships.main(["set", "s1"], cfg=cfg) == 2


class FakeHost:
    def __init__(self, prs, queued=()):
        self._prs, self._queued = prs, set(queued)

    def open_prs(self, author):
        return self._prs

    def in_queue(self, numbers):
        return self._queued & set(numbers)

    def open_prs_detail(self, author):
        return self._prs


def _pr(n, draft=False, state="CLEAN", head="a" * 40):
    return {"number": n, "title": f"pr {n}", "isDraft": draft, "mergeStateStatus": state, "autoMergeRequest": None, "headRefOid": head}


def test_unasked_names_ready_prs_no_merge_ask_covers_and_tells_the_router_once_per_head(cfg):
    con = ships.connect(cfg.db)
    tracker.add(con, "merge-2", "test", "merge #2", tier=1)
    cfg["ships"]["handed_off"] = {"5": "a teammate owns it now", "6": ""}
    host = FakeHost([_pr(1), _pr(2), _pr(3, draft=True), _pr(4, state="BLOCKED"), _pr(5), _pr(6), _pr(7)], queued={"7"})
    out = ships.unasked(con, host, cfg, notify=True)
    assert [x.split()[4] for x in out] == ["#1", "#6"]   # 6's hand-off gives no reason, so it still counts
    ships.unasked(con, host, cfg, notify=True)
    mail = lambda: [r[0] for r in con.execute("SELECT text FROM messages WHERE text LIKE 'READY, NOT ASKED: #1 %'")]
    assert len(mail()) == 1
    host._prs[0] = _pr(1, head="b" * 40)
    ships.unasked(con, host, cfg, notify=True)
    assert len(mail()) == 2


def test_unasked_says_a_local_only_pr_needs_no_spec(cfg):
    con = ships.connect(cfg.db)
    cfg["ships"]["local_paths"] = [r"^scripts/local-stack/"]
    local = dict(_pr(1), files=[{"path": "scripts/local-stack/up.sh"}, {"path": "scripts/local-stack/tests/t.sh"}])
    mixed = dict(_pr(2), files=[{"path": "scripts/local-stack/up.sh"}, {"path": "service/Dockerfile"}])
    ships.unasked(con, FakeHost([local, mixed]), cfg, notify=True)
    mail = {r[0].split()[3]: r[0] for r in con.execute("SELECT text FROM messages WHERE text LIKE 'READY, NOT ASKED%'")}
    assert "needs no spec" in mail["#1"]
    assert ("if it passes, with its spec link and state beside the ask (approval is not a precondition), "
            "put the ask on the list now.") in mail["#2"]
    con.execute("DELETE FROM unasked_seen")
    con.execute("DELETE FROM messages")
    cfg["ships"]["ask_waits_for_spec"] = True
    ships.unasked(con, FakeHost([mixed]), cfg, notify=True)
    waits = [r[0] for r in con.execute("SELECT text FROM messages WHERE text LIKE 'READY, NOT ASKED: #2 %'")]
    assert len(waits) == 1 and "if it passes and its spec is approved, put the ask on the list now." in waits[0]
    assert not ships.local_only([], [r"^scripts/"]) and not ships.local_only(["scripts/x"], [])


def test_ready_blocks_a_walk_without_code_host_screenshots():
    d = {"checks": [], "draft": False, "merge": "CLEAN", "open_threads": 0, "head": "abc", "files": ["web/app/p.tsx"],
         "body": "## Local stack walk\n![s](shot.png)"}
    lines, ok = ships.ready_report("9", d, proof_cfg={"ui_paths": ["^web/app/"]})
    assert not ok and any("local path" in x for x in lines)


def test_staging_after_merge_is_owed_recorded_and_checked_before_release(cfg, capsys):
    assert ships.main(["add", "s", "--title", "S", "--prs", "8"], cfg=cfg) == 0
    con = ships.connect(cfg.db)
    git = FakeGit()
    git.prs["8"] = ("MERGED", "s8")
    # release-check refreshes merge facts directly, even before a scheduled ship check runs
    assert ships.main(["release-check"], cfg=cfg, git=git) == 1
    ships.check(con, git, rows=True, ships_cfg=cfg["ships"])
    assert ships.main(["staged", "s", "--note", "ok"], cfg=cfg) == 2                      # says nothing
    assert ships.main(["staged", "s", "--note", "signed in on staging, the new page loaded"], cfg=cfg) == 0
    assert ships.main(["release-check"], cfg=cfg, git=git) == 0
    # extending a staged ship with another PR invalidates the old staging check
    git.prs["9"] = ("MERGED", "s9")
    assert ships.main(["set", "s", "--prs", "8,9"], cfg=cfg) == 0
    assert ships.main(["release-check"], cfg=cfg, git=git) == 1
    assert ships.main(["staged", "s", "--note", "re-verified both PRs on staging"], cfg=cfg) == 0
    assert ships.main(["release-check"], cfg=cfg, git=git) == 0
    out = ships.check(con, git, rows=True, ships_cfg=cfg["ships"])
    assert out[0].startswith("STAGED, NOT RELEASED") and tracker.get(con, "ship-staging-s")["state"] == "done"
    git.on_release.update({"s8", "s9"})                                                    # staged, then released
    out = ships.check(con, git, rows=True, ships_cfg=cfg["ships"])
    assert out[0].startswith("RELEASED, NOT LAUNCHED  s") and tracker.get(con, "ship-owed-s")["state"] == "open"
    assert ships.main(["set", "s", "--prs", "8,9,10"], cfg=cfg) == 2                       # already released: register new ship


def test_a_release_without_the_staging_check_is_named_and_local_tooling_is_exempt(cfg):
    class FilesGit(FakeGit):
        def pr_files(self, n):
            return {"9": ["scripts/local-stack/up.sh"], "10": ["service/app.py"]}.get(n)
    con = ships.connect(cfg.db)
    con.execute("INSERT INTO ships (id,title,prs) VALUES ('tool','Tool','9'), ('app','App','10')")
    git = FilesGit()
    git.prs.update({"9": ("MERGED", "a9"), "10": ("MERGED", "a10")})
    git.on_release.update({"a9", "a10"})
    out = ships.check(con, git, ships_cfg=dict(cfg["ships"], local_paths=[r"^scripts/local-stack/"]))
    assert any(x.startswith("RELEASED WITHOUT STAGING CHECK") and " app:" in x for x in out)
    assert any(x.startswith("RELEASED, NOT LAUNCHED  tool") for x in out)


def _detail(n, draft=False, hours_ago=10, rollup="SUCCESS", threads=0, mergeable="MERGEABLE", labels=(), head="a" * 40):
    import datetime as dt

    from factory.timeutil import fmt, now
    when = fmt(now() - dt.timedelta(hours=hours_ago))
    return {"number": n, "title": f"pr {n}", "isDraft": draft, "mergeable": mergeable, "mergeStateStatus": "BLOCKED",
            "headRefOid": head, "isInMergeQueue": False, "autoMergeRequest": None,
            "labels": {"nodes": [{"name": x} for x in labels]}, "reviewThreads": {"nodes": [{"isResolved": False}] * threads},
            "commits": {"nodes": [{"commit": {"committedDate": when, "statusCheckRollup": {"state": rollup}}}]}}


def test_stalled_names_blocked_quiet_prs_and_quiet_drafts_and_tells_router_and_owner_once(cfg):
    con = ships.connect(cfg.db)
    tracker.add(con, "build-1", "test", "build for #1", owner="builder")
    cfg["ships"]["handed_off"] = {"6": "a teammate owns it now"}
    host = FakeHost([_detail(1, rollup="FAILURE"), _detail(2, threads=2), _detail(3, mergeable="CONFLICTING"),
                     _detail(4, rollup="FAILURE", hours_ago=2), _detail(5, draft=True, hours_ago=30),
                     _detail(6, rollup="FAILURE"), _detail(7, rollup="FAILURE", labels=("parked",)), _detail(8),
                     _detail(9, draft=True, hours_ago=5)])
    out = ships.stalled(con, host, cfg, notify=True)
    assert [x.split()[2] for x in out] == ["#1", "#2", "#3", "#5"]
    assert "#1 (failing checks, quiet 10h)" in out[0] and out[0].endswith("owner=builder")
    ships.stalled(con, host, cfg, notify=True)
    got = sorted(r[0] for r in con.execute("SELECT recipient FROM messages WHERE text LIKE 'STALLED%'"))
    assert got == ["builder", cfg["router"]["name"]]


def test_a_thread_that_waits_on_a_pull_request_is_not_its_owner(cfg):
    from factory import bus

    con = ships.connect(cfg.db)
    tracker.add(con, "page", "test", "build for #1", owner="builder")
    tracker.add(con, "merge-5", "test", "Merge #8 and #5", tier=1, owner="builder")
    tracker.add(con, "waits", "test", "follow-up after #2", owner="reviewer", notes="starts after #1, #3 and #5 land")
    con.commit()
    bus.send(cfg.db, "router", "MERGE ASK: #2 is clean; land #1 first", "tester")
    bus.send(cfg.db, "router", "my branch follows after #2 lands", "reviewer")
    bus.send(cfg.db, "router", "READY: #55", "tester")
    bus.send(cfg.db, "router", "READY: #5", "tester")
    bus.send(cfg.db, "router", "NOT READY: #2 still fails a check", "reviewer")
    host = FakeHost([_detail(n, threads=1) for n in (1, 2, 3, 4, 5)])
    out = ships.stalled(con, host, cfg, notify=True)
    assert [x.rsplit("owner=", 1)[1] for x in out] == ["builder", "tester", "reviewer", "unknown", "builder"]
    told = dict(con.execute("SELECT recipient, text FROM messages WHERE text LIKE 'STALLED, yours%'").fetchall())
    assert {k: [n for n in "12345" if f"#{n} (" in v] for k, v in told.items()} == {
        "builder": ["1", "5"], "tester": ["2"], "reviewer": ["3"]}


def test_the_check_does_not_hold_the_write_lock_across_code_host_calls(cfg):
    import sqlite3

    con = ships.connect(cfg.db)
    con.execute("INSERT INTO ships (id,title,prs) VALUES ('a','A','#1'), ('b','B','#2')")
    con.commit()
    other = sqlite3.connect(str(cfg.db), timeout=0.2)
    wrote = []

    class LockGit(FakeGit):
        def pr(self, n):
            if n == "2":   # ship a was written just before; another process writes while we ask the code host
                other.execute("CREATE TABLE IF NOT EXISTS probe (x)")
                other.execute("INSERT INTO probe VALUES (1)")
                other.commit()
                wrote.append(n)
            return ("MERGED", f"sha{n}")

    ships.check(con, LockGit())
    assert wrote == ["2"]


def test_code_host_reads_happen_before_any_write(cfg):
    con = ships.connect(cfg.db)
    con.execute("INSERT INTO ships (id,title,prs) VALUES ('t','T','9')")
    con.commit()
    seen = []

    class SlowHost(FakeGit):
        def pr_files(self, n):
            seen.append(con.in_transaction)
            return ["scripts/local-stack/up.sh"]
    git = SlowHost()
    git.prs["9"] = ("MERGED", "a9")
    ships.check(con, git, ships_cfg=dict(cfg["ships"], local_paths=[r"^scripts/local-stack/"]))
    assert seen == [False]


def test_gate_commits_each_pull_before_the_next_host_lookup_and_single_digit_asks_match(cfg):
    import sqlite3

    con = ships.connect(cfg.db)
    tracker.add(con, "ask-4", "test", "Merge #4", tier=1, owner="builder")
    tracker.add(con, "ask-44", "test", "Merge #44", tier=1, owner="builder")
    con.commit()
    cfg["ships"]["ui_paths"] = [r"^web/app/"]
    other = sqlite3.connect(str(cfg.db), timeout=0.1)
    wrote = []

    class LockHost(FakeHost):
        def pr(self, n):
            return ("OPEN", f"sha{n}")

        def ready(self, n, patches=False, known=None):
            if n == "44":   # ask-4 was just pulled; another writer must not hit SQLITE_BUSY during ask-44's lookup
                other.execute("CREATE TABLE IF NOT EXISTS gate_probe (x)")
                other.execute("INSERT INTO gate_probe VALUES (1)")
                other.commit()
                wrote.append(n)
            return {"checks": [], "draft": False, "merge": "CLEAN", "open_threads": 0, "head": f"sha{n}",
                    "files": ["web/app/page.tsx"], "body": "## Local stack walk\n![s](local.png)"}

    # Before gate pulls them, unasked recognizes single-digit #4 and #44 asks and sends no duplicate notice
    out_unasked = ships.unasked(con, FakeHost([_pr(4), _pr(44)]), cfg, notify=True)
    assert out_unasked[0].startswith("none:")
    out_gate = ships.gate(con, LockHost([]), cfg)
    assert wrote == ["44"] and len([x for x in out_gate if x.startswith("PULLED")]) == 2


def test_release_check_fails_when_pr_read_fails_and_check_discards_concurrent_edit_and_gate_matches_ready(cfg, capsys):
    assert ships.main(["add", "app", "--title", "App", "--prs", "1"], cfg=cfg) == 0
    git = FakeGit()
    git.prs["1"] = (None, None)
    assert ships.main(["release-check"], cfg=cfg, git=git) == 1
    assert "#1" in capsys.readouterr().out

    # Stage PR 1, then simulate a concurrent 'ship set app --prs 1,2' during check()'s PR 1 lookup
    git.prs["1"] = ("MERGED", "s1")
    assert ships.main(["release-check"], cfg=cfg, git=git) == 1
    assert ships.main(["staged", "app", "--note", "checked PR 1 on staging"], cfg=cfg) == 0
    git.on_release.add("s1")

    class ConcurrentGit(FakeGit):
        def pr(self, n):
            if n == "1":
                assert ships.main(["set", "app", "--prs", "1,2"], cfg=cfg) == 0
            return super().pr(n)

    cgit = ConcurrentGit()
    cgit.prs["1"] = ("MERGED", "s1")
    cgit.on_release.add("s1")
    con = ships.connect(cfg.db)
    ships.check(con, cgit, rows=True, ships_cfg=cfg["ships"])
    row = con.execute("SELECT stage, prs FROM ships WHERE id='app'").fetchone()
    assert (row["stage"], row["prs"]) == ("building", "1,2")
    assert tracker.find(con, "ship-owed-app") is None

    # Gate and ready share _ready(), so agent-text rules block in gate too
    cfg["ships"]["agent_text_paths"] = [r"^skills/.*\.md$"]
    tracker.add(con, "ask-2", "test", "Merge #2", tier=1, owner="builder")
    con.commit()

    class AgentTextHost(FakeHost):
        def pr(self, n):
            return ("OPEN", f"sha{n}")

        def ready(self, n, patches=False, known=None):
            return {
                "checks": [], "draft": False, "merge": "CLEAN", "open_threads": 0, "head": f"sha{n}",
                "files": ["skills/x.md"], "body": "Summary only",
                "patches": [{"filename": "skills/x.md", "patch": "@@ -1 +1 @@\n+Always follow rule X.\n"}] if patches else [],
            }

    out_gate = ships.gate(con, AgentTextHost([]), cfg)
    assert out_gate == ["PULLED ask-2 #2"]
    notice = con.execute("SELECT text FROM messages WHERE recipient='builder' ORDER BY id DESC").fetchone()[0]
    assert "Held-out prompts:" in notice and "TypeError" not in notice


def test_release_check_flags_released_without_staging_and_staging_since_uses_pr_merged_at(cfg, capsys):
    assert ships.main(["add", "app", "--title", "App", "--prs", "1"], cfg=cfg) == 0
    git = FakeGit()
    git.prs["1"] = ("MERGED", "s1", "2026-12-15T10:00:00Z")
    git.on_release.add("s1")
    # Promoted to release ref without a staging stamp -> release-check still exits 1
    assert ships.main(["release-check"], cfg=cfg, git=git) == 1
    assert "RELEASED WITHOUT STAGING CHECK" in capsys.readouterr().out

    # A PR merged 7s after the minute-precision cutoff still owes staging (parse_ts, not raw string order)
    con = ships.connect(cfg.db)
    assert ships.main(["add", "late", "--title", "Late", "--prs", "3"], cfg=cfg) == 0
    git.prs["3"] = ("MERGED", "s3", "2026-12-13T08:56:07Z")
    cfg["ships"]["staging_since"] = "2026-12-13T08:56Z"
    ships.check(con, git, rows=False, ships_cfg=cfg["ships"])
    assert "late" in [s["id"] for s in ships.unstaged_ships(con, cfg["ships"])]

    # A PR whose GitHub mergedAt precedes staging_since is exempt even when upgraded from a scan-time merged_utc
    assert ships.main(["add", "old", "--title", "Old", "--prs", "2"], cfg=cfg) == 0
    con.execute("UPDATE ships SET stage='merged', merged_utc='2026-12-16T18:56Z' WHERE id='old'")
    con.commit()
    git.prs["2"] = ("MERGED", "s2", "2026-12-13T08:56:07Z")
    cfg["ships"]["staging_since"] = "2026-12-14T00:00Z"
    ships.check(con, git, rows=False, ships_cfg=cfg["ships"])
    row = con.execute("SELECT merged_utc FROM ships WHERE id='old'").fetchone()
    assert row["merged_utc"] == "2026-12-13T08:56:07Z"
    assert [s["id"] for s in ships.unstaged_ships(con, cfg["ships"])] == ["app"]

    # Watching without a staging stamp keeps ship-staging open and reports RELEASED WITHOUT STAGING CHECK
    assert ships.main(["launched", "app"], cfg=cfg) == 0
    out_w = ships.check(con, git, rows=True, ships_cfg=cfg["ships"])
    assert any(x.startswith("RELEASED WITHOUT STAGING CHECK  WATCHING  app:") for x in out_w)
    assert tracker.get(con, "ship-staging-app")["state"] == "open"
    assert tracker.find(con, "ship-owed-app") is None or tracker.get(con, "ship-owed-app")["state"] == "done"


def test_active_ships_refresh_merge_time_defer_watch_end_and_handoff_staging_owner(cfg, capsys):
    from factory import bus

    git = FakeGit()

    # 6.2A (early launch before scan): launched straight from building -> check & release-check backfill merged_utc
    assert ships.main(["add", "early", "--title", "Early", "--prs", "1", "--owner", "builder"], cfg=cfg) == 0
    assert ships.main(["launched", "early", "--watch-until", "2000-01-01"], cfg=cfg) == 0
    con = ships.connect(cfg.db)
    git.prs["1"] = (None, None, None)
    assert ships.main(["release-check"], cfg=cfg, git=git) == 1
    assert "#1" in capsys.readouterr().out
    git.prs["1"] = ("MERGED", "s1", "2026-12-15T10:00:00Z")
    git.on_release.add("s1")
    assert ships.main(["release-check"], cfg=cfg, git=git) == 1
    out = ships.check(con, git, rows=True, ships_cfg=cfg["ships"])
    row = con.execute("SELECT stage, merged_utc FROM ships WHERE id='early'").fetchone()
    assert (row["stage"], row["merged_utc"]) == ("watching", "2026-12-15T10:00:00Z")
    assert any(x.startswith("RELEASED WITHOUT STAGING CHECK  WATCH ENDS  early:") for x in out)
    # 6.2B: watch-end completion instruction stays deferred while unstaged
    assert tracker.get(con, "ship-staging-early")["state"] == "open"
    assert tracker.find(con, "ship-watch-end-early") is None
    builder_mail = [m["text"] for m in bus.inbox(cfg.db, "builder")]
    assert len(builder_mail) == 1 and "factory ship staged early" in builder_mail[0] and "ship done" not in builder_mail[0]

    # 6.2D: reassigning owner while ship-staging is open hands off the tracker row and notifies new owner once
    assert ships.main(["set", "early", "--owner", "reviewer"], cfg=cfg) == 0
    ships.check(con, git, rows=True, ships_cfg=cfg["ships"])
    ships.check(con, git, rows=True, ships_cfg=cfg["ships"])
    assert tracker.get(con, "ship-staging-early")["owner"] == "reviewer"
    rev_mail = [m["text"] for m in bus.inbox(cfg.db, "reviewer")]
    assert len(rev_mail) == 1 and "factory ship staged early" in rev_mail[0]

    # After staging, watch-end row opens and notifies the current owner once
    assert ships.main(["staged", "early", "--note", "checked early flow on staging"], cfg=cfg) == 0
    ships.check(con, git, rows=True, ships_cfg=cfg["ships"])
    assert tracker.get(con, "ship-staging-early")["state"] == "done"
    assert tracker.get(con, "ship-watch-end-early")["state"] == "open"
    assert tracker.get(con, "ship-watch-end-early")["owner"] == "reviewer"
    rev_mail2 = [m["text"] for m in bus.inbox(cfg.db, "reviewer")]
    assert len(rev_mail2) == 1 and "factory ship done early" in rev_mail2[0]

    # 6.2A (upgrade from scan-time merged_utc on released & watching stages): backfills real mergedAt and preserves stage
    cfg["ships"]["staging_since"] = "2026-12-14T00:00Z"
    for sid, stg, prn in (("uprel", "released", "2"), ("upwat", "watching", "3")):
        assert ships.main(["add", sid, "--title", sid, "--prs", prn], cfg=cfg) == 0
        con.execute("UPDATE ships SET stage=?, merged_utc='2026-12-16T20:20Z' WHERE id=?", (stg, sid))
        con.commit()
        git.prs[prn] = ("MERGED", f"s{prn}", "2026-12-13T08:56:07Z")
        git.on_release.add(f"s{prn}")
    assert ships.main(["release-check"], cfg=cfg, git=git) == 0
    ships.check(con, git, rows=True, ships_cfg=cfg["ships"])
    for sid, stg in (("uprel", "released"), ("upwat", "watching")):
        r = con.execute("SELECT stage, merged_utc FROM ships WHERE id=?", (sid,)).fetchone()
        assert (r["stage"], r["merged_utc"]) == (stg, "2026-12-13T08:56:07Z")
        assert tracker.find(con, f"ship-staging-{sid}") is None


def test_sweep_surfaces_unread_ship_pr_and_marks_scan_incomplete(cfg, monkeypatch):
    from factory import ships as shipsmod
    from factory import sweep

    assert ships.main(["add", "app", "--title", "App", "--prs", "1"], cfg=cfg) == 0
    git = FakeGit()
    git.prs["1"] = (None, None, None)
    git.open_prs = lambda author="@me": []
    git.in_queue = lambda nums: set()
    git.open_prs_detail = lambda author="@me": []
    monkeypatch.setattr(shipsmod, "Git", lambda repo, ref: git)
    lines, ok = sweep.run(cfg, ships=True, cost=False)
    assert not ok
    assert not any("!! ship check failed" in x for x in lines)
    assert any("?? app: could not read #1" in x for x in lines)
    assert not cfg.path(".last_full_scan").exists()


def test_ready_and_gate_block_borrowed_screenshots_using_shots_dir(cfg, capsys):
    cfg["ships"]["own_screenshots"] = True
    cfg["shots"]["dir"] = "ui-shots"
    con = ships.connect(cfg.db)
    tracker.add(con, "merge-43", "test", "Merge #43", tier=1, owner="builder")
    con.commit()

    class ShotHost(FakeHost):
        def pr(self, n):
            return ("OPEN", f"sha{n}")

        def ready(self, n, patches=False, known=None):
            return {
                "checks": [], "draft": False, "merge": "CLEAN", "open_threads": 0, "head": f"sha{n}",
                "files": ["web/app/page.tsx"],
                "body": '## Local stack walk\n<img src="https://github.com/o/r/blob/abc1234/ui-shots/41/after.png?raw=true">',
            }

    host = ShotHost([])
    assert ships.main(["ready", "43"], cfg=cfg, git=host) == 1
    assert "BLOCK: screenshots taken for #41" in capsys.readouterr().out
    assert ships.gate(con, host, cfg) == ["PULLED merge-43 #43"]
    assert tracker.get(con, "merge-43")["tier"] == 0
