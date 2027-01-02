"""Code-host stacks: a real stack based on ci_bases is checked layer by layer; a loose branch stays blocked."""
import json
import os
import stat
import subprocess
import sys

import pytest

from factory import __main__ as cli
from factory import ships, tracker

FAKE_GH = r'''import json, os, sys
from pathlib import Path

state = json.loads(Path(os.environ["FAKE_GH_STATE"]).read_text())
log_path = os.environ.get("FAKE_GH_LOG")
args = sys.argv[1:]
if log_path:
    with open(log_path, "a") as fh:
        fh.write(json.dumps(args) + "\n")

if args[:2] == ["repo", "view"]:
    if state.get("slug_fail"):
        sys.exit(1)
    print("acme/widgets")
elif args[:3] == ["api", "--paginate", "repos/acme/widgets/stacks"]:
    if state.get("stacks_rc", 0):
        sys.exit(state["stacks_rc"])
    if "stacks_raw" in state:
        sys.stdout.write(state["stacks_raw"])
    else:
        print(json.dumps(state.get("stacks", [])))
elif args[:2] == ["pr", "list"]:
    prs = []
    for num, pr in state.get("prs", {}).items():
        if pr.get("state", "OPEN") == "OPEN":
            prs.append({
                "number": int(num),
                "title": pr.get("title", f"PR {num}"),
                "isDraft": pr.get("draft", False),
                "mergeStateStatus": pr.get("merge", "CLEAN"),
                "autoMergeRequest": None,
                "headRefOid": pr.get("head", "a" * 40),
                "files": [{"path": f} for f in pr.get("files", ["src/a.py"])],
            })
    print(json.dumps(prs))
elif args[:2] == ["api", "graphql"]:
    if any("isInMergeQueue" in a for a in args):
        print(json.dumps({"data": {"repository": {}}}))
        sys.exit(0)
    num = next(a.split("=", 1)[1] for a in args if a.startswith("p="))
    pr = state.get("prs", {}).get(num)
    if pr is None:
        sys.exit(1)
    print(json.dumps({"data": {"repository": {"pullRequest": {
        "state": pr.get("state", "OPEN"),
        "title": pr.get("title", f"PR {num}"),
        "body": pr.get("body", ""),
        "bodyHTML": pr.get("body_html", ""),
        "mergeable": pr.get("mergeable", "MERGEABLE"),
        "headRefOid": pr.get("head", "a" * 40),
        "baseRefName": pr.get("base", "main"),
        "isDraft": pr.get("draft", False),
        "mergeStateStatus": pr.get("merge", "CLEAN"),
        "reviewThreads": {"nodes": [{"isResolved": False}] * pr.get("open_threads", 0)},
    }}}}))
elif args[:2] == ["pr", "view"]:
    pr = state.get("prs", {}).get(args[2])
    if pr is None:
        sys.exit(1)
    print(json.dumps({"state": pr.get("state", "OPEN"), "mergeCommit": pr.get("mergeCommit"), "mergedAt": pr.get("mergedAt")}))
elif args[:2] == ["pr", "checks"]:
    pr = state.get("prs", {}).get(args[2], {})
    if pr.get("checks_err"):
        sys.stderr.write(pr["checks_err"])
    if pr.get("checks_rc", 0):
        if "checks_raw" in pr:
            sys.stdout.write(pr["checks_raw"])
        sys.exit(pr["checks_rc"])
    print(json.dumps(pr.get("checks", [{"name": "test", "bucket": "pass", "link": ""}])))
elif args[0] == "api" and "--paginate" in args and any(a.endswith("/files") for a in args):
    num = next(a for a in args if a.endswith("/files")).split("/")[-2]
    print("\n".join(state.get("prs", {}).get(num, {}).get("files", ["src/a.py"])))
elif args[0] == "api" and "/rules/branches/" in args[1]:
    branch = args[1].rsplit("/", 1)[1]
    print("\n".join(state.get("required", {}).get(branch, [])))
elif args[0] == "api" and args[1].startswith("repos/acme/widgets/commits?sha="):
    branch = args[1].split("sha=", 1)[1].split("&", 1)[0]
    for sha in state.get("base_commits", {}).get(branch, []):
        print(sha)
elif args[0] == "api" and "/check-runs" in args[1]:
    sha = args[1].split("/commits/", 1)[1].split("/", 1)[0]
    print(json.dumps({"check_runs": state.get("check_runs", {}).get(sha, [])}))
elif args[0] == "api" and "/actions/jobs/" in args[1]:
    jid = args[1].split("/jobs/", 1)[1].split("/", 1)[0]
    if jid in state.get("logs", {}):
        print(state["logs"][jid])
    else:
        sys.exit(1)
else:
    sys.stderr.write(f"unexpected gh call: {args}\n")
    sys.exit(9)
'''


def stack_obj(number, *prs, base="main", is_open=True):
    entries = []
    for p in prs:
        n, s = p[0], p[1]
        merged_at = p[2] if len(p) > 2 else None
        entries.append({"number": n, "state": s, "merged_at": merged_at})
    return {"number": number, "open": is_open, "base": {"ref": base}, "pull_requests": entries}


def run_cli(tmp_path, monkeypatch, state, argv, stacks_on=True, ci_bases='["main"]', extra_ships=""):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    if not gh.exists():
        gh.write_text(f"#!{sys.executable}\n" + FAKE_GH)
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    state_file = tmp_path / "state.json"
    state_file.write_text(json.dumps(state))
    log_file = tmp_path / "gh.log"
    if log_file.exists():
        log_file.unlink()
    repo = state.get("repo", str(tmp_path))
    cfg_file = home / "factory.toml"
    cfg_file.write_text(f"[ships]\nrepo = {repo!r}\nci_bases = {ci_bases}\nstacks = {'true' if stacks_on else 'false'}\n{extra_ships}\n")
    monkeypatch.setenv("FACTORY_HOME", str(home))
    monkeypatch.delenv("FACTORY_CONFIG", raising=False)
    monkeypatch.setenv("FACTORY_WHO", "test")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_GH_STATE", str(state_file))
    monkeypatch.setenv("FAKE_GH_LOG", str(log_file))
    rc = cli.main(argv)
    calls = [json.loads(ln) for ln in log_file.read_text().splitlines()] if log_file.exists() else []
    return rc, calls


def _three_layer_state():
    return {
        "stacks": [stack_obj(7, (1, "closed", "2027-01-01T00:00:00Z"), (2, "open"), (3, "open"), (4, "open"))],
        "prs": {
            "2": {"base": "main"},
            "3": {"base": "feat-2"},
            "4": {"base": "feat-3"},
        },
    }


def test_find_stack_skips_only_landed_layers_and_matches_stack_number():
    s = [
        stack_obj(7, (1, "closed", "2027-01-01T00:00:00Z"), (2, "open"), (3, "closed", None), (4, "open")),
        stack_obj(8, (9, "open"), base="feature"),
        stack_obj(9, (10, "open"), is_open=False),
        stack_obj(4, (11, "open")),
    ]
    got = ships.find_stack(s, "4", ["main"])
    assert got == {"number": "7", "base": "main", "prs": ["2"], "rest": ["3", "4"], "closed": "3"}
    assert ships.find_stack(s, "4", ["main"], by_stack=True) == {"number": "4", "base": "main", "prs": ["11"], "rest": [], "closed": ""}
    assert ships.find_stack(s, "11", ["main"], by_stack=True) == {}
    assert ships.find_stack(s, "1", ["main"]) == {}
    assert ships.find_stack(s, "9", ["main"]) == {}
    assert ships.find_stack(s, "10", ["main"]) == {}
    assert ships.find_stack(s, "9", [])["number"] == "8"


def test_paged_json_reads_back_to_back_arrays_and_rejects_objects():
    raw = json.dumps([{"title": "a][b"}]) + "\n" + json.dumps([{"title": "c"}])
    assert [x["title"] for x in ships.paged_json(raw)] == ["a][b", "c"]
    for bad in ("{}", '{"message":"not found"}', '"text"'):
        with pytest.raises(ValueError):
            ships.paged_json(bad)


def test_off_by_default(tmp_path, monkeypatch, capsys):
    state = _three_layer_state()
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "ready", "3"], stacks_on=False)
    out = capsys.readouterr().out
    assert rc == 1 and "BLOCK: base is feat-2, not main" in out, out
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"], stacks_on=False)
    assert rc == 2 and "stacks are off" in capsys.readouterr().out


def test_whole_ready_stack_gives_one_ask_reads_once_and_takes_stack_number_only(tmp_path, monkeypatch, capsys):
    rc, calls = run_cli(tmp_path, monkeypatch, _three_layer_state(), ["ship", "stack", "7"])
    out = capsys.readouterr().out
    assert rc == 0
    assert out.count("STACK 7, bottom first: #2 #3 #4, into main.") == 1
    assert "factory ship stack" not in out
    assert sum(c[:3] == ["api", "--paginate", "repos/acme/widgets/stacks"] for c in calls) == 1
    assert "MERGE ASK stack 7: #2, #3, #4. Merge the top one, #4; the ones below land with it, in order." in out
    rc, _ = run_cli(tmp_path, monkeypatch, _three_layer_state(), ["ship", "stack", "3"])
    assert rc == 2 and "no open stack #3" in capsys.readouterr().out


def test_unready_layer_cuts_the_ask_and_stops_above_it(tmp_path, monkeypatch, capsys):
    state = _three_layer_state()
    state["prs"]["3"]["draft"] = True
    rc, calls = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "NOT YET: #3 #4" in out
    assert "MERGE ASK stack 7: #2. Merge the top one, #2; the ones below land with it, in order." in out
    assert not any("p=4" in c for c in calls)


def test_nothing_ready_gives_no_ask(tmp_path, monkeypatch, capsys):
    state = _three_layer_state()
    state["prs"]["2"]["open_threads"] = 1
    rc, calls = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "MERGE ASK" not in out and "NOT YET: #2 #3 #4" in out
    assert not any("p=3" in c for c in calls)


def test_closed_unmerged_layer_blocks_itself_and_above_in_stack_ready_and_gate(tmp_path, monkeypatch, capsys):
    state = {
        "stacks": [stack_obj(7, (1, "closed", "2027-01-01T00:00:00Z"), (2, "open"), (3, "closed", None), (4, "open"))],
        "prs": {
            "2": {"base": "main"},
            "3": {"base": "feat-2", "state": "CLOSED"},
            "4": {"base": "feat-3", "merge": "BLOCKED"},
        },
    }
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"])
    out = capsys.readouterr().out
    assert rc == 1
    assert "NOT YET: #3 #4 (#3 closed without merging)" in out
    assert "MERGE ASK stack 7: #2. Merge the top one, #2; the ones below land with it, in order." in out
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "ready", "4"])
    assert rc == 1 and "BLOCK: stack 7 has #3 closed without merging below #4" in capsys.readouterr().out
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "ready", "2"])
    assert rc == 0
    capsys.readouterr()

    # Original three-layer ask put on the owner's list before #3 closed must be pulled by ship gate.
    ask = "MERGE ASK stack 7: #2, #3, #4. Merge the top one, #4; the ones below land with it, in order."
    con = ships.connect(tmp_path / "home" / "tracker.sqlite")
    tracker.add(con, "merge-stack-7", "test", "Merge stack 7", tier=1, owner="builder", ask=ask)
    con.commit()
    con.close()
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "gate"])
    out = capsys.readouterr().out
    assert rc == 0 and "PULLED merge-stack-7 #4" in out
    con = ships.connect(tmp_path / "home" / "tracker.sqlite")
    assert tracker.get(con, "merge-stack-7")["tier"] == 0
    con.close()

    # When the bottom unmerged layer itself is closed, ship stack emits no ask.
    bottom = {"stacks": [stack_obj(7, (2, "closed", None), (3, "open"))], "prs": {"2": {"state": "CLOSED"}, "3": {"base": "feat-2"}}}
    rc, _ = run_cli(tmp_path, monkeypatch, bottom, ["ship", "stack", "7"])
    out = capsys.readouterr().out
    assert rc == 1 and "MERGE ASK" not in out and "closed without merging" in out


@pytest.mark.parametrize("stacks", [
    [],
    [stack_obj(7, (3, "open"), base="feature")],
    [stack_obj(7, (3, "open"), is_open=False)],
])
def test_loose_branch_is_still_blocked(tmp_path, monkeypatch, capsys, stacks):
    state = {"stacks": stacks, "prs": {"3": {"base": "feat-2"}}}
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "ready", "3"])
    out = capsys.readouterr().out
    assert rc == 1 and "BLOCK: base is feat-2, not main" in out and "link the two as a stack" in out, out
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"])
    assert rc == 2 and "no open stack" in capsys.readouterr().out


@pytest.mark.parametrize("bad", [
    {"stacks_rc": 1},
    {"stacks_raw": "oops"},
    {"stacks_raw": ""},
    {"stacks_raw": '{"message":"unavailable"}'},
    {"stacks_raw": "{}"},
])
def test_unreachable_stacks_api_never_counts_as_ready(tmp_path, monkeypatch, capsys, bad):
    state = {**_three_layer_state(), **bad}
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "ready", "3"])
    out = capsys.readouterr().out
    assert rc == 1 and "BLOCK: not checked: the code host's stacks could not be read" in out
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"])
    assert rc == 2 and "stacks could not be read" in capsys.readouterr().out


def test_unreachable_layer_and_unreadable_checks_never_count_as_ready(tmp_path, monkeypatch, capsys):
    state = _three_layer_state()
    state["prs"]["3"].update({"checks_rc": 1, "checks_err": "error connecting to host\n"})
    rc, calls = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"])
    out = capsys.readouterr().out
    assert rc == 2 and "could not read pull request 3" in out and "NOT YET: #3 #4" in out
    assert not any("p=4" in c for c in calls)
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "ready", "3"])
    assert rc == 2
    capsys.readouterr()

    # A repo that genuinely has no checks exits 1 with "no checks reported" on stderr and keeps passing.
    state["prs"]["3"]["checks_err"] = "no checks reported on the 'feat-3' branch\n"
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"])
    assert rc == 0 and "MERGE ASK stack 7: #2, #3, #4." in capsys.readouterr().out

    # Gate leaves an existing ask on the list when the code host cannot be read.
    ask = "MERGE ASK stack 7: #2, #3, #4. Merge the top one, #4; the ones below land with it, in order."
    del state["prs"]["3"]
    con = ships.connect(tmp_path / "home" / "tracker.sqlite")
    tracker.add(con, "merge-stack-7", "test", "Merge stack 7", tier=1, owner="builder", ask=ask)
    con.commit()
    con.close()
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "gate"])
    assert rc == 0 and "?? merge-stack-7 #3: could not read it with gh; left on the list" in capsys.readouterr().out
    con = ships.connect(tmp_path / "home" / "tracker.sqlite")
    assert tracker.get(con, "merge-stack-7")["tier"] == 1
    con.close()


def test_inherited_failure_lines_are_carried_in_ask_and_kept_by_gate(tmp_path, monkeypatch, capsys):
    state = {
        "stacks": [stack_obj(7, (2, "open"), (3, "open"))],
        "prs": {
            "2": {"base": "main", "checks": [{"name": "test", "bucket": "pass", "link": ""}]},
            "3": {"base": "feat-2", "files": ["src/a.py"],
                  "checks": [{"name": "test", "bucket": "pass", "link": ""},
                             {"name": "lint", "bucket": "fail", "link": "https://example.invalid/job/11"}]},
        },
        "required": {"main": ["test"], "feat-2": []},
        "base_commits": {"main": ["m1"], "feat-2": ["f1"]},
        "check_runs": {
            "m1": [{"id": 21, "name": "lint", "status": "completed", "conclusion": "failure", "completed_at": "2027-01-01T00:00:00Z"}],
            "f1": [{"id": 22, "name": "lint", "status": "completed", "conclusion": "success", "completed_at": "2027-01-01T00:00:00Z"}],
        },
        "logs": {"11": "ERROR src/other.py:1 bad", "21": "ERROR src/other.py:1 bad"},
    }
    rc, calls = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"], extra_ships="required_checks_ran = true")
    out = capsys.readouterr().out
    assert rc == 0
    assert any(c[:2] == ["api", "repos/acme/widgets/rules/branches/main"] for c in calls)
    assert not any("feat-2" in " ".join(c) for c in calls)
    ask = next(ln for ln in out.splitlines() if ln.startswith("MERGE ASK stack 7:"))
    assert "failed, not required by the queue, failing on the base too: lint." in ask

    con = ships.connect(tmp_path / "home" / "tracker.sqlite")
    tracker.add(con, "merge-stack-7", "test", "Merge stack 7", tier=1, owner="builder", ask=ask)
    con.commit()
    con.close()
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "gate"], extra_ships="required_checks_ran = true")
    gate_out = capsys.readouterr().out
    assert rc == 0 and "ok   merge-stack-7 #2" in gate_out and "ok   merge-stack-7 #3" in gate_out
    con = ships.connect(tmp_path / "home" / "tracker.sqlite")
    assert tracker.get(con, "merge-stack-7")["tier"] == 1
    con.close()


def _conflict_repo(tmp_path, monkeypatch):
    def git(cwd, *args):
        subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)

    for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@t"), ("GIT_COMMITTER_NAME", "t"),
                 ("GIT_COMMITTER_EMAIL", "t@t"), ("GIT_CONFIG_GLOBAL", "/dev/null")):
        monkeypatch.setenv(k, v)
    origin, work = tmp_path / "origin", tmp_path / "work"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    (origin / "shared.txt").write_text("base\n")
    git(origin, "add", ".")
    git(origin, "commit", "-qm", "base")
    git(origin, "checkout", "-q", "-b", "feat-2")
    (origin / "two.txt").write_text("two\n")
    git(origin, "add", ".")
    git(origin, "commit", "-qm", "layer 2")
    git(origin, "update-ref", "refs/pull/2/head", "HEAD")
    git(origin, "checkout", "-q", "-b", "feat-3")
    (origin / "shared.txt").write_text("stack\n")
    git(origin, "add", ".")
    git(origin, "commit", "-qm", "layer 3")
    git(origin, "update-ref", "refs/pull/3/head", "HEAD")
    git(origin, "checkout", "-q", "main")
    (origin / "shared.txt").write_text("main moved\n")
    git(origin, "commit", "-qam", "main moved")
    git(tmp_path, "clone", "-q", str(origin), str(work))
    return str(work)


@pytest.mark.parametrize("ci_bases", ['["main"]', "[]"])
def test_mid_stack_layer_try_merge_runs_against_stack_base(tmp_path, monkeypatch, capsys, ci_bases):
    state = {
        "repo": _conflict_repo(tmp_path, monkeypatch),
        "stacks": [stack_obj(7, (2, "open"), (3, "open"))],
        "prs": {"2": {"base": "main"}, "3": {"base": "feat-2"}},
    }
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"], ci_bases=ci_bases, extra_ships="try_merge = true")
    out = capsys.readouterr().out
    assert rc == 1 and "BLOCK: conflicts with today's main: shared.txt" in out
    assert "MERGE ASK stack 7: #2. Merge the top one, #2;" in out


@pytest.mark.parametrize("ci_bases", ['["main"]', "[]"])
def test_auto_open_skips_upper_layer_stack_pr_and_points_to_ship_stack(tmp_path, monkeypatch, capsys, ci_bases):
    import datetime as dt

    from factory import bus
    from factory.timeutil import fmt_s, now

    state = {
        "stacks": [stack_obj(7, (2, "open"), (3, "open"), (4, "open"))],
        "prs": {
            "2": {"base": "main", "body": ""},
            "3": {"base": "feat-2", "body": "Real run: checked locally."},
            "4": {"base": "feat-3", "body": "Real run: checked locally."},
        },
    }
    extra = "real_run = true\nopen_unasked_after_hours = 1"
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"], ci_bases=ci_bases, extra_ships=extra)
    out = capsys.readouterr().out
    assert rc == 1 and "NOT YET: #2 #3 #4" in out and "MERGE ASK" not in out

    db = tmp_path / "home" / "tracker.sqlite"
    con = ships.connect(db)
    t = now()
    ships._state(con, "unasked_since", fmt_s(t - dt.timedelta(hours=3)))
    con.close()
    bus.send(db, "router", "MERGE ASK #4", "builder", at=t - dt.timedelta(hours=2))

    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "unasked", "--notify"], ci_bases=ci_bases, extra_ships=extra)
    out = capsys.readouterr().out
    assert rc == 0
    assert "OPENED ON THE OWNER'S LIST: #4" not in out
    assert "factory ship stack 7" in out
    con = ships.connect(db)
    assert tracker.find(con, "merge-4") is None
    assert any("factory ship stack 7" in m["text"] for m in bus.inbox(db, "router", peek=True))
    con.close()

    # The bottom layer targeting the stack base can still auto-open when it passes on its own.
    state["prs"]["2"]["body"] = "Real run: checked locally."
    bus.send(db, "router", "MERGE ASK #2", "builder", at=t - dt.timedelta(hours=2))
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "unasked", "--notify"], ci_bases=ci_bases, extra_ships=extra)
    out = capsys.readouterr().out
    assert rc == 0 and "OPENED ON THE OWNER'S LIST: #2" in out
    assert "OPENED ON THE OWNER'S LIST: #4" not in out
    con = ships.connect(db)
    assert tracker.find(con, "merge-2") is not None and tracker.find(con, "merge-4") is None
    con.close()


def test_gate_pulls_stack_ask_when_top_layer_closes_without_merging(tmp_path, monkeypatch, capsys):
    from factory import bus

    state = {
        "stacks": [stack_obj(7, (2, "open"), (3, "open"), (4, "closed", None))],
        "prs": {
            "2": {"base": "main"},
            "3": {"base": "feat-2"},
            "4": {"base": "feat-3", "state": "CLOSED"},
        },
    }
    ask = "MERGE ASK stack 7: #2, #3, #4. Merge the top one, #4; the ones below land with it, in order."
    (tmp_path / "home").mkdir(exist_ok=True)
    db = tmp_path / "home" / "tracker.sqlite"
    con = ships.connect(db)
    tracker.add(con, "merge-stack-7", "test", "Merge stack 7", tier=1, owner="builder", ask=ask)
    con.commit()
    con.close()

    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "gate"])
    out = capsys.readouterr().out
    assert rc == 0 and "PULLED merge-stack-7 #4" in out
    con = ships.connect(db)
    row = tracker.get(con, "merge-stack-7")
    assert row["tier"] == 0 and row["state"] == "waiting"
    event = con.execute("SELECT text FROM events WHERE item_id='merge-stack-7' ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    assert "closed, not open" in event
    assert any("MERGE GATE: merge-stack-7" in m["text"] and "#4" in m["text"] for m in bus.inbox(db, "builder", peek=True))
    con.close()


def test_gate_fetches_stacks_once_for_multi_layer_stack_ask(tmp_path, monkeypatch, capsys):
    state = {
        "stacks": [
            stack_obj(7, (1, "closed", "2027-01-01T00:00:00Z"), (2, "open"), (3, "open"), (4, "open")),
            stack_obj(8, (5, "open"), (6, "open")),
        ],
        "prs": {
            "2": {"base": "main"},
            "3": {"base": "feat-2"},
            "4": {"base": "feat-3"},
            "5": {"base": "main"},
            "6": {"base": "feat-5"},
        },
    }
    (tmp_path / "home").mkdir(exist_ok=True)
    db = tmp_path / "home" / "tracker.sqlite"
    con = ships.connect(db)
    tracker.add(con, "merge-stack-7", "test", "Merge stack 7", tier=1, owner="builder",
                ask="MERGE ASK stack 7: #2, #3, #4. Merge the top one, #4; the ones below land with it, in order.")
    tracker.add(con, "merge-stack-8", "test", "Merge stack 8", tier=1, owner="builder",
                ask="MERGE ASK stack 8: #5, #6. Merge the top one, #6; the ones below land with it, in order.")
    con.commit()
    con.close()

    rc, calls = run_cli(tmp_path, monkeypatch, state, ["ship", "gate"])
    out = capsys.readouterr().out
    assert rc == 0
    for line in ("ok   merge-stack-7 #2", "ok   merge-stack-7 #3", "ok   merge-stack-7 #4",
                 "ok   merge-stack-8 #5", "ok   merge-stack-8 #6"):
        assert line in out, out
    assert sum(c[:3] == ["api", "--paginate", "repos/acme/widgets/stacks"] for c in calls) == 1

    # Unreadable stacks API reads once and leaves the ask on the list with ??.
    rc, calls = run_cli(tmp_path, monkeypatch, {**state, "stacks_rc": 1}, ["ship", "gate"])
    out = capsys.readouterr().out
    assert rc == 0 and "?? merge-stack-7 stack 7: could not read stacks with gh; left on the list" in out
    assert sum(c[:3] == ["api", "--paginate", "repos/acme/widgets/stacks"] for c in calls) == 1
    con = ships.connect(db)
    assert tracker.get(con, "merge-stack-7")["tier"] == 1
    con.close()

    # Empty stack list pulls loose upper layers without reading required checks on the feature branch.
    rc, calls = run_cli(tmp_path, monkeypatch, {**state, "stacks": []}, ["ship", "gate"], extra_ships="required_checks_ran = true")
    out = capsys.readouterr().out
    assert rc == 0 and "PULLED merge-stack-7 #3" in out
    assert sum(c[:3] == ["api", "--paginate", "repos/acme/widgets/stacks"] for c in calls) == 1
    assert not any("rules/branches/feat-2" in " ".join(c) for c in calls)


def test_gate_pulls_stack_ask_when_bottom_merged_and_top_closed_without_merging(tmp_path, monkeypatch, capsys):
    state = {
        "stacks": [stack_obj(7, (2, "closed", "2027-01-01T00:00:00Z"), (3, "closed", None))],
        "prs": {
            "2": {"base": "main", "state": "MERGED"},
            "3": {"base": "feat-2", "state": "CLOSED"},
        },
    }
    ask = "MERGE ASK stack 7: #2, #3. Merge the top one, #3; the ones below land with it, in order."
    (tmp_path / "home").mkdir(exist_ok=True)
    db = tmp_path / "home" / "tracker.sqlite"
    con = ships.connect(db)
    tracker.add(con, "merge-stack-7", "test", "Merge stack 7", tier=1, owner="builder", ask=ask)
    con.commit()
    con.close()

    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "gate"])
    out = capsys.readouterr().out
    assert rc == 0 and "PULLED merge-stack-7 #3" in out and "DONE" not in out
    con = ships.connect(db)
    row = tracker.get(con, "merge-stack-7")
    assert row["tier"] == 0 and row["state"] == "waiting"
    con.close()


def test_gate_pulls_stack_ask_when_new_lower_layer_is_inserted(tmp_path, monkeypatch, capsys):
    state = {
        "stacks": [stack_obj(7, (2, "open"), (4, "open"), (3, "open"))],
        "prs": {
            "2": {"base": "main"},
            "4": {"base": "feat-2"},
            "3": {"base": "feat-4"},
        },
    }
    ask = "MERGE ASK stack 7: #2, #3. Merge the top one, #3; the ones below land with it, in order."
    (tmp_path / "home").mkdir(exist_ok=True)
    db = tmp_path / "home" / "tracker.sqlite"
    con = ships.connect(db)
    tracker.add(con, "merge-stack-7", "test", "Merge stack 7", tier=1, owner="builder", ask=ask)
    con.commit()
    con.close()

    rc, calls = run_cli(tmp_path, monkeypatch, state, ["ship", "gate"])
    out = capsys.readouterr().out
    assert rc == 0 and "PULLED merge-stack-7 #2" in out
    assert sum(c[:3] == ["api", "--paginate", "repos/acme/widgets/stacks"] for c in calls) == 1
    con = ships.connect(db)
    row = tracker.get(con, "merge-stack-7")
    assert row["tier"] == 0 and row["state"] == "waiting"
    event = con.execute("SELECT text FROM events WHERE item_id='merge-stack-7' ORDER BY rowid DESC LIMIT 1").fetchone()[0]
    assert "#4" in event and "factory ship stack 7" in event
    con.close()


def test_gate_caches_stacks_for_single_layer_ask_with_empty_ci_bases(tmp_path, monkeypatch, capsys):
    state = {
        "stacks": [
            stack_obj(7, (2, "open"), (3, "open")),
            stack_obj(8, (5, "open"), (6, "open")),
        ],
        "prs": {
            "2": {"base": "main"},
            "3": {"base": "feat-2"},
            "5": {"base": "main"},
            "6": {"base": "feat-5"},
        },
    }
    (tmp_path / "home").mkdir(exist_ok=True)
    db = tmp_path / "home" / "tracker.sqlite"
    con = ships.connect(db)
    tracker.add(con, "merge-stack-7", "test", "Merge stack 7", tier=1, owner="builder",
                ask="MERGE ASK stack 7: #2. Merge the top one, #2; the ones below land with it, in order.")
    tracker.add(con, "merge-stack-8", "test", "Merge stack 8", tier=1, owner="builder",
                ask="MERGE ASK stack 8: #5, #6. Merge the top one, #6; the ones below land with it, in order.")
    con.commit()
    con.close()

    rc, calls = run_cli(tmp_path, monkeypatch, state, ["ship", "gate"], ci_bases="[]")
    out = capsys.readouterr().out
    assert rc == 0 and "ok   merge-stack-7 #2" in out and "ok   merge-stack-8 #6" in out
    assert sum(c[:3] == ["api", "--paginate", "repos/acme/widgets/stacks"] for c in calls) == 1


@pytest.mark.parametrize("ci_bases", ['["main"]', "[]"])
def test_gate_pulls_draft_stack_ask_even_when_stacks_api_fails(tmp_path, monkeypatch, capsys, ci_bases):
    state = {
        "stacks_rc": 1,
        "prs": {
            "2": {"base": "main", "draft": True},
        },
    }
    ask = "MERGE ASK stack 7: #2. Merge the top one, #2; the ones below land with it, in order."
    (tmp_path / "home").mkdir(exist_ok=True)
    db = tmp_path / "home" / "tracker.sqlite"
    con = ships.connect(db)
    tracker.add(con, "merge-stack-7", "test", "Merge stack 7", tier=1, owner="builder", ask=ask)
    con.commit()
    con.close()

    rc, calls = run_cli(tmp_path, monkeypatch, state, ["ship", "gate"], ci_bases=ci_bases)
    out = capsys.readouterr().out
    assert rc == 0 and "PULLED merge-stack-7 #2" in out
    assert sum(c[:3] == ["api", "--paginate", "repos/acme/widgets/stacks"] for c in calls) == 1
    con = ships.connect(db)
    row = tracker.get(con, "merge-stack-7")
    assert row["tier"] == 0 and row["state"] == "waiting"
    con.close()


@pytest.mark.parametrize("ci_bases", ['["main"]', "[]"])
def test_gate_keeps_inherited_failure_ask_and_warns_on_healthy_one_layer_ask_when_stacks_api_fails(
    tmp_path, monkeypatch, capsys, ci_bases,
):
    state = {
        "stacks": [stack_obj(7, (2, "open"), (3, "open"))],
        "prs": {
            "2": {"base": "main", "checks": [{"name": "test", "bucket": "pass", "link": ""}]},
            "3": {"base": "feat-2", "files": ["src/a.py"],
                  "checks": [{"name": "test", "bucket": "pass", "link": ""},
                             {"name": "lint", "bucket": "fail", "link": "https://example.invalid/job/11"}]},
        },
        "required": {"main": ["test"], "feat-2": []},
        "base_commits": {"main": ["m1"], "feat-2": ["f1"]},
        "check_runs": {
            "m1": [{"id": 21, "name": "lint", "status": "completed", "conclusion": "failure", "completed_at": "2027-01-01T00:00:00Z"}],
            "f1": [{"id": 22, "name": "lint", "status": "completed", "conclusion": "success", "completed_at": "2027-01-01T00:00:00Z"}],
        },
        "logs": {"11": "ERROR src/other.py:1 bad", "21": "ERROR src/other.py:1 bad"},
    }
    rc, _ = run_cli(tmp_path, monkeypatch, state, ["ship", "stack", "7"], ci_bases=ci_bases, extra_ships="required_checks_ran = true")
    out = capsys.readouterr().out
    assert rc == 0
    ask = next(ln for ln in out.splitlines() if ln.startswith("MERGE ASK stack 7:"))

    db = tmp_path / "home" / "tracker.sqlite"
    con = ships.connect(db)
    tracker.add(con, "merge-stack-7", "test", "Merge stack 7", tier=1, owner="builder", ask=ask)
    tracker.add(con, "merge-stack-8", "test", "Merge stack 8", tier=1, owner="builder",
                ask="MERGE ASK stack 8: #2. Merge the top one, #2; the ones below land with it, in order.")
    con.commit()
    con.close()

    rc, calls = run_cli(tmp_path, monkeypatch, {**state, "stacks_rc": 1}, ["ship", "gate"],
                        ci_bases=ci_bases, extra_ships="required_checks_ran = true")
    gate_out = capsys.readouterr().out
    assert rc == 0
    assert "PULLED" not in gate_out
    assert "?? merge-stack-7 stack 7: could not read stacks with gh; left on the list" in gate_out
    assert "?? merge-stack-8 stack 8: could not read stacks with gh; left on the list" in gate_out
    assert sum(c[:3] == ["api", "--paginate", "repos/acme/widgets/stacks"] for c in calls) == 1
    con = ships.connect(db)
    assert tracker.get(con, "merge-stack-7")["tier"] == 1
    assert tracker.get(con, "merge-stack-8")["tier"] == 1
    con.close()
